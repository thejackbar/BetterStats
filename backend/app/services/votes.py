"""BetterSelect — vote collection: eligibility, voting state and counting.

The Brownlow-style engine behind /votes (admin) and /public/votes (player
link). Everything here is DERIVED ON READ from raw ballots + the club's
current VoteSettings — no stored weekly results, no stored season points — so
changing the ballot shape, counting method or tie policy mid-season restates
the whole season consistently (same philosophy as BetterFees' derived
match-day allocation).

Eligibility is the SYNCED SCORECARD, per direct instruction: a fixture is
votable only once its game has landed in `games`, and the votable/voter list
is who actually played — the union of game_appearances + per-innings stat
rows, org-scoped through players.organisation_id (never trust a shared
game's rows without that scope, see the cross-club leak notes in CLAUDE.md).

``Fixture.id`` is NOT the real upstream match GUID for a synced fixture —
``routers/fixtures.py::sync_fixtures`` mints a random ``uuid4()`` for the row
and stores the actual Grassroots match id in ``Fixture.playhq_id`` instead
(so two clubs playing each other keep separate fixture rows even though they
share one ``games.id``). ``games.id`` and a live Grassroots lookup are both
keyed on that real match id, so anything here that cross-references either
one must go through ``match_ref_id()``, never bare ``fixture.id``.
"""
from __future__ import annotations

import logging
import re
import uuid
from datetime import date, timedelta
from typing import Optional

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import Fixture, VoteBallot, VoteFixtureOverride, VoteMedal, VoteNudge

logger = logging.getLogger(__name__)

DEFAULT_BALLOT = [3, 2, 1]
VOTER_MODES = {"players", "captain"}
# A team can also be on "chosen": only the people the club listed for that team
# vote (``vote_medals.grade_vote_counters``). Not a medal-wide default, since the
# list is per team, and not a football mode, so ``VOTER_MODES`` stays as it was.
# Fixture statuses that are not a game: never votable (see ``fixture_vote_state``).
NOT_A_GAME_STATUSES = ("BYE", "CANCELLED")
TEAM_VOTER_MODES = VOTER_MODES | {"chosen"}
MAX_CHOSEN_VOTERS = 12
# A team's voting settings are keyed by its grade NAME. Two of a club's teams can
# play the same grade (Applecross 8th and 10th XI in One Day Grade 6 Black), and
# the name cannot tell them apart, so each is keyed "<grade name>::<team id>".
TEAM_KEY_SEP = "::"
MAX_TEAM_KEY = 160
# How a medal weights its grades: not at all, from fixture counts against the
# top grade, or by hand. A multiplier outside this range is a typo, not a plan.
WEIGHT_MODES = ("off", "auto", "manual")
MIN_WEIGHT, MAX_WEIGHT = 0.01, 10.0
COUNTING_METHODS = {"rank", "tally"}
TIE_POLICIES = {"share", "countback"}
MAX_POSITIONS = 10

# Where the votable list comes from. 'scorecard' is the truth of who played but
# only exists after the weekly sync; the other two are available on the night.
ELIGIBILITY_SOURCES = ("scorecard", "lineup", "playhq")
SOURCE_LABELS = {
    "scorecard": "Match scorecard",
    "lineup": "BetterSelect XI",
    "playhq": "Play.Cricket team list",
}


# ─── Medals ──────────────────────────────────────────────────────────────────
# A club counts votes towards one medal or several ("Club Champion", "Colts
# Medal"), each with its own ballot shape, voter mode, counting method and
# public link. Before migration 267 a club had exactly one implicit medal, held
# as the singleton `vote_settings` row; that row is now its first VoteMedal and
# nothing reads vote_settings.

DEFAULT_MEDAL_NAME = "Club Champion"
MAX_MEDAL_NAME = 80


async def list_medals(db: AsyncSession, org_id) -> list[VoteMedal]:
    """The club's medals in its own order. The club's first medal is the one
    every unscoped read (a bare leaderboard link, an old bookmark) falls back
    to, so ordering is load-bearing, not just presentation."""
    res = await db.execute(
        select(VoteMedal)
        .where(VoteMedal.organisation_id == org_id)
        .order_by(VoteMedal.position, VoteMedal.created_at)
    )
    return list(res.scalars().all())


async def get_medal(db: AsyncSession, org_id, medal_id) -> Optional[VoteMedal]:
    """One medal, scoped to the club — a medal id arriving from a browser must
    never resolve against another club's row."""
    if not medal_id:
        return None
    try:
        mid = uuid.UUID(str(medal_id))
    except (TypeError, ValueError):
        return None
    res = await db.execute(
        select(VoteMedal).where(VoteMedal.id == mid, VoteMedal.organisation_id == org_id)
    )
    return res.scalar_one_or_none()


async def medal_by_token(db: AsyncSession, token: str) -> Optional[VoteMedal]:
    """The medal a public voting link opens. The token is the medal's own, and
    a club's pre-267 club-wide token was carried onto its first medal, so a
    link already shared with players still lands somewhere real."""
    if not token:
        return None
    res = await db.execute(select(VoteMedal).where(VoteMedal.link_token == token))
    return res.scalar_one_or_none()


async def resolve_medal(db: AsyncSession, org_id, medal_id=None) -> Optional[VoteMedal]:
    """The medal a request means: the one it named, else the club's first.

    Falling back rather than 404-ing is what keeps every pre-medals caller —
    a saved link to /admin/betterselect/votes, the awards-night URL — landing
    on the club's original count instead of an error.
    """
    if medal_id:
        return await get_medal(db, org_id, medal_id)
    medals = await list_medals(db, org_id)
    return medals[0] if medals else None


async def ensure_default_medal(db: AsyncSession, org_id) -> VoteMedal:
    """The club's first medal, created on demand.

    A club that has never voted has no row at all — migration 267 only
    backfilled clubs that already had settings or ballots. Rather than make
    every screen cope with "no medal", the first write (turning voting on,
    entering a paper ballot) mints one. Does not commit; the caller's own
    transaction owns it.
    """
    medals = await list_medals(db, org_id)
    if medals:
        return medals[0]
    medal = VoteMedal(organisation_id=org_id, name=DEFAULT_MEDAL_NAME, position=0)
    db.add(medal)
    await db.flush()
    return medal


def clean_medal_name(raw) -> str:
    name = (raw or "").strip()
    return name[:MAX_MEDAL_NAME] or DEFAULT_MEDAL_NAME


def clean_grade_ids(raw) -> list[str]:
    """The grades a medal counts, as a de-duplicated list of uuid strings.

    An EMPTY list means every grade — that is what a club's only medal means
    before anyone has thought about grades. Junk is dropped rather than stored,
    since a value that is not a uuid can never match a fixture's grade and
    would silently narrow the medal to nothing.
    """
    out: list[str] = []
    seen: set[str] = set()
    for g in (raw or []):
        try:
            gid = str(uuid.UUID(str(g)))
        except (TypeError, ValueError):
            continue
        if gid not in seen:
            seen.add(gid)
            out.append(gid)
    return out


async def medal_grade_ids(db: AsyncSession, org_id, medal: Optional[VoteMedal]) -> Optional[set[str]]:
    """Every grade id this medal counts, or None meaning "all of them".

    A medal is configured by ticking concrete grades, but ``grades`` rows are
    PER SEASON — next season's "Colts" is a different id from this season's. A
    medal that matched on the stored ids alone would therefore stop counting
    the day the new season's grades are created, silently, mid-season-rollover.

    So the stored ids are expanded through their NAMES to every grade of that
    name in the club. That is what makes a medal a standing award rather than a
    one-season one, and it is why the picker offers each grade name once rather
    than once per season.

    A stored id that no longer resolves (its grade was deleted) contributes
    nothing, leaving the medal counting only its remaining grades — never
    silently widening back to everything.
    """
    picked = clean_grade_ids(medal.grade_ids if medal else None)
    if not medal or not picked:
        return None
    res = await db.execute(
        text(
            """
            SELECT sibling.id
            FROM grades picked
            JOIN seasons ps ON ps.id = picked.season_id AND ps.organisation_id = :org
            JOIN grades sibling ON sibling.name = picked.name
            JOIN seasons ss ON ss.id = sibling.season_id AND ss.organisation_id = :org
            WHERE picked.id = ANY(:ids)
            """
        ),
        {"ids": [uuid.UUID(g) for g in picked], "org": org_id},
    )
    return {str(r[0]) for r in res.fetchall()}


def medal_covers(allowed: Optional[set[str]], grade_id) -> bool:
    """Does this medal count a fixture in this grade? ``allowed`` is what
    ``medal_grade_ids`` returned — None means every grade.

    A fixture whose grade can't be resolved at all (``effective_grade_ids``
    found neither a fixture grade nor a synced game) is counted only by an
    all-grades medal: a row we cannot place must not be swept into a
    grade-restricted count.
    """
    if allowed is None:
        return True
    return bool(grade_id) and str(grade_id) in allowed


_ACTIVE_GRADES_SQL = """
    SELECT gr.id, gr.name, s.year, gr.display_order
    FROM grades gr
    JOIN seasons s ON s.id = gr.season_id
    WHERE s.organisation_id = :org
      AND s.year = (
          SELECT MAX(s2.year) FROM seasons s2
          WHERE s2.organisation_id = :org
            AND EXISTS (SELECT 1 FROM grades g2 WHERE g2.season_id = s2.id)
      )
"""


async def club_grade_options(db: AsyncSession, org_id) -> list[dict]:
    """The teams a medal can be scoped to: each ACTIVE grade name once.

    Active means the grades of the club's most recent season year that has any
    grades. A club that has played for a decade has a decade of per-season
    "Colts" rows, and a grade that stopped being played years ago has no
    business in a picker for this year's medal. Year rather than a single season
    row, because a club with a winter and a summer competition has two seasons
    in the same year and both are current. Falls back a year at a time when the
    newest season has no grades yet (between a season starting and its first
    sync), so the picker is never empty for a club that has grades at all.

    Each name carries its newest row's id as the value to store, and the
    server expands that through the name (``medal_grade_ids``)."""
    res = await db.execute(
        text(
            "SELECT DISTINCT ON (a.name) a.name, a.id, a.display_order FROM ("
            + _ACTIVE_GRADES_SQL
            + ") a ORDER BY a.name, a.year DESC NULLS LAST"
        ),
        {"org": org_id},
    )
    return [
        {"id": str(gid), "name": name, "display_order": order}
        for name, gid, order in res.fetchall()
    ]


async def medal_grade_pairs(db: AsyncSession, org_id, medals: list[VoteMedal]) -> dict[str, list[dict]]:
    """medal id → the stored grades it counts as ``{id, name}``, de-duplicated by
    name, so a screen can show and re-tick a medal's selection even when the
    stored id belongs to an older season's grade row than the picker offers."""
    ids: set[str] = set()
    for m in medals:
        ids.update(clean_grade_ids(m.grade_ids))
    if not ids:
        return {}
    res = await db.execute(
        text(
            "SELECT gr.id, gr.name FROM grades gr "
            "JOIN seasons s ON s.id = gr.season_id AND s.organisation_id = :org "
            "WHERE gr.id = ANY(:ids)"
        ),
        {"org": org_id, "ids": [uuid.UUID(g) for g in ids]},
    )
    name_by_id = {str(gid): name for gid, name in res.fetchall()}
    out: dict[str, list[dict]] = {}
    for m in medals:
        seen, rows = set(), []
        for gid in clean_grade_ids(m.grade_ids):
            nm = name_by_id.get(gid)
            if nm and nm not in seen:
                seen.add(nm)
                rows.append({"id": gid, "name": nm})
        out[str(m.id)] = rows
    return out


async def medal_grade_names(db: AsyncSession, org_id, medals: list[VoteMedal]) -> dict[str, list[str]]:
    """medal id → the grade NAMES it counts."""
    pairs = await medal_grade_pairs(db, org_id, medals)
    return {mid: [r["name"] for r in rows] for mid, rows in pairs.items()}


def clean_grade_voter_modes(raw) -> dict[str, str]:
    """A per-team voter mode map, with anything unusable dropped: a non-string
    or blank team name, and any value that is not a known mode. A dropped entry
    falls back to the medal's own mode, which is the safe direction (the team
    follows the club default) rather than guessing what was meant."""
    out: dict[str, str] = {}
    if not isinstance(raw, dict):
        return out
    for name, mode in raw.items():
        if not isinstance(name, str):
            continue
        key = name.strip()[:MAX_TEAM_KEY]
        if key and mode in TEAM_VOTER_MODES:
            out[key] = mode
    return out


def clean_grade_vote_counters(raw) -> dict[str, list[str]]:
    """The people chosen to vote for each team (team name to a list of player
    ids), with anything unusable dropped: a blank team name, an id that is not a
    uuid, a repeat, and anything past ``MAX_CHOSEN_VOTERS``. A single id is read
    as a list of one (the shape this column had in its first release). A team
    left with nobody is dropped; a team on 'chosen' with nobody chosen lets
    nobody vote, which fails closed."""
    out: dict[str, list[str]] = {}
    if not isinstance(raw, dict):
        return out
    for name, ids in raw.items():
        if not isinstance(name, str):
            continue
        key = name.strip()[:MAX_TEAM_KEY]
        if isinstance(ids, str):
            ids = [ids]
        if not key or not isinstance(ids, (list, tuple)):
            continue
        clean: list[str] = []
        for pid in ids:
            try:
                pid = str(uuid.UUID(pid)) if isinstance(pid, str) else None
            except ValueError:
                pid = None
            if pid and pid not in clean:
                clean.append(pid)
        if clean:
            out[key] = clean[:MAX_CHOSEN_VOTERS]
    return out


async def shared_grade_teams(db: AsyncSession, org_id) -> dict[str, list[dict]]:
    """Grade NAME -> the club's teams that play it this season, for the grades
    more than one of the club's active teams play. Every other grade is left out,
    and its team is keyed by the grade name as ever.

    Read from where this season's fixtures sit (``fixtures.team_id``), because
    that is what tells the teams apart when the grade cannot: sync puts a fixture
    on a team by its own name ("Applecross 10th XI") as well as by its grade. Each
    entry is ``{id, key, name}``, ``key`` being what the team's settings are stored
    under."""
    rows = (await db.execute(
        text(
            "SELECT DISTINCT g.name, t.id, COALESCE(NULLIF(t.short_name, ''), t.name), COALESCE(t.sequence, 0) "
            "FROM fixtures f "
            "JOIN grades g ON g.id = f.grade_id "
            "JOIN teams t ON t.id = f.team_id AND t.organisation_id = :org AND COALESCE(t.is_active, true) "
            "WHERE f.organisation_id = :org "
            "AND f.grade_id IN (SELECT a.id FROM (" + _ACTIVE_GRADES_SQL + ") a)"
        ),
        {"org": org_id},
    )).fetchall()
    by_grade: dict[str, list[tuple]] = {}
    for grade_name, tid, label, seq in rows:
        by_grade.setdefault(grade_name, []).append((seq, label, str(tid)))
    return {
        name: [{"id": tid, "key": f"{name}{TEAM_KEY_SEP}{tid}", "name": label}
               for _seq, label, tid in sorted(found)]
        for name, found in by_grade.items() if len(found) > 1
    }


def team_setting_key(shared: dict, grade_name: Optional[str], team_id) -> Optional[str]:
    """What a game's team's voting settings are stored under: its grade name, or
    "<grade name>::<team id>" when another of the club's teams plays that grade."""
    if grade_name and team_id:
        for t in shared.get(grade_name, ()):
            if t["id"] == str(team_id):
                return t["key"]
    return grade_name


def team_vote_setting(cfg: dict, shared: dict, grade_name: Optional[str], team_id) -> tuple[str, list[str]]:
    """Who votes on a game in this team, and the people chosen when that is
    'chosen': the team's own setting, else the medal's mode with nobody chosen.

    A setting saved under the bare grade name before the grade's teams were told
    apart still applies to them until the club sets each one (the settings screen
    and the next save split it per team, see ``split_legacy_team_settings``)."""
    modes = cfg.get("grade_voter_modes") or {}
    key = team_setting_key(shared, grade_name, team_id)
    if key not in modes and team_id:
        # A team that changed grade keeps its own setting. It was stored under
        # "<old grade>::<team id>" while two teams shared that grade, and the new
        # grade is keyed by its bare name, so the team's own entry is found by
        # its id. Without this the people chosen for a moved team lose the right
        # to vote for it.
        suffix = f"{TEAM_KEY_SEP}{team_id}"
        own = next((k for k in modes if k.endswith(suffix)), None)
        if own is not None:
            key = own
    if key not in modes and grade_name in modes:
        key = grade_name
    mode = modes.get(key)
    if mode not in TEAM_VOTER_MODES:
        return cfg["voter_mode"], []
    chosen = list((cfg.get("grade_vote_counters") or {}).get(key) or []) if mode == "chosen" else []
    return mode, chosen


def split_legacy_team_settings(modes: dict, counters: dict, shared: dict) -> tuple[dict, dict]:
    """Copies of a medal's per-team voter modes and chosen people with any entry
    stored under the name of a grade that more than one of the club's teams play
    handed to each of those teams under its own key. Nothing else changes, and
    running it again changes nothing. Until this ran, one entry covered every team
    in the grade, so each team gets the same setting it had and the club can then
    change them one at a time."""
    modes, counters = dict(modes), dict(counters)
    for name, teams in shared.items():
        mode, ids = modes.pop(name, None), counters.pop(name, None)
        for t in teams:
            if mode is not None:
                modes.setdefault(t["key"], mode)
            if ids:
                counters.setdefault(t["key"], list(ids))
    return modes, counters


async def team_options(db: AsyncSession, org_id, shared: Optional[dict] = None) -> list[dict]:
    """The teams a medal's per-team settings are offered for: each active grade
    once, or once per team where several of the club's teams play it. ``key`` is
    what the settings are stored under, ``grade_name`` is what the medal's grade
    ticks are matched on, ``name`` is what the screen shows."""
    shared = await shared_grade_teams(db, org_id) if shared is None else shared
    out: list[dict] = []
    for g in await club_grade_options(db, org_id):
        teams = shared.get(g["name"])
        if not teams:
            out.append({"key": g["name"], "grade_name": g["name"], "name": g["name"]})
            continue
        out.extend(
            {"key": t["key"], "grade_name": g["name"], "name": f"{g['name']} · {t['name']}"}
            for t in teams
        )
    return out


async def cfg_for_fixture(db: AsyncSession, cfg: dict, fixture: Fixture, shared: Optional[dict] = None) -> dict:
    """``cfg`` with ``voter_mode`` resolved for this fixture's team, and
    ``vote_chosen`` (a list of player ids) set when that team is on 'chosen'. A
    copy, so the medal's own config is untouched. Costs nothing when no team has
    its own setting, which is every club until one is set. Read
    ``cfg.get("vote_chosen")``: a config that never went through here has no
    such key. A caller resolving many fixtures passes ``shared`` (from
    ``shared_grade_teams``) so it is read once."""
    if not cfg.get("grade_voter_modes"):
        return cfg
    gid = (await effective_grade_ids(db, [fixture])).get(str(fixture.id))
    name = None
    if gid:
        name = (await db.execute(
            text("SELECT name FROM grades WHERE id = :id"), {"id": gid},
        )).scalar_one_or_none()
    if shared is None:
        shared = await shared_grade_teams(db, fixture.organisation_id)
    voter_mode, chosen = team_vote_setting(cfg, shared, name, fixture.team_id)
    return {**cfg, "voter_mode": voter_mode, "vote_chosen": chosen}


async def chosen_fixture_ids(db: AsyncSession, cfg: dict, player_id, fixtures: list[Fixture]) -> set[uuid.UUID]:
    """``Fixture.id``s among ``fixtures`` whose team is on 'chosen' and lists
    this player. They need not be in the side, so the player's own-games lookups
    never find these. One grade read for the lot, and nothing at all when this
    player is on nobody's list."""
    pid = str(player_id)
    if not fixtures or not any(pid in ids for ids in (cfg.get("grade_vote_counters") or {}).values()):
        return set()
    grade_by_fixture = await effective_grade_ids(db, fixtures)
    gids = list(set(grade_by_fixture.values()))
    if not gids:
        return set()
    rows = (await db.execute(
        text("SELECT id, name FROM grades WHERE id = ANY(CAST(:ids AS uuid[]))"), {"ids": gids},
    )).fetchall()
    name_by_gid = {gid: nm for gid, nm in rows}
    shared = await shared_grade_teams(db, fixtures[0].organisation_id)
    out: set[uuid.UUID] = set()
    for f in fixtures:
        nm = name_by_gid.get(grade_by_fixture.get(str(f.id)))
        mode, chosen = team_vote_setting(cfg, shared, nm, f.team_id)
        if mode == "chosen" and pid in chosen:
            out.add(f.id)
    return out


def clean_grade_weighting(raw) -> dict:
    """A medal's grade weighting with anything unusable dropped. Unknown mode
    reads as 'off' (no weighting), the safe direction, and a manual multiplier
    that is not a number in range is dropped so that grade counts at 1."""
    raw = raw if isinstance(raw, dict) else {}
    mode = raw.get("mode") if raw.get("mode") in WEIGHT_MODES else "off"
    manual: dict[str, float] = {}
    if isinstance(raw.get("manual"), dict):
        for name, w in raw["manual"].items():
            if not isinstance(name, str) or isinstance(w, bool):
                continue
            try:
                w = float(w)
            except (TypeError, ValueError):
                continue
            key = name.strip()[:120]
            if key and MIN_WEIGHT <= w <= MAX_WEIGHT:
                manual[key] = round(w, 2)
    return {"mode": mode, "manual": manual}




async def count_games_by_grade_name(
    db: AsyncSession, fixtures: list[Fixture], grade_by_fixture: dict,
) -> tuple[dict[str, int], dict[str, int]]:
    """``(games, order)`` keyed by grade NAME for one set of fixtures.

    ``games`` is how many fixtures each grade has, byes and cancelled games
    left out, and it counts the whole schedule rather than only games already
    played: a grade's season length is what it is in round 1, not by how far
    through it is. ``order`` is the club's own team order (``display_order``),
    for the grades that have one."""
    gids = {g for g in grade_by_fixture.values() if g}
    if not gids:
        return {}, {}
    res = await db.execute(
        text("SELECT id, name, display_order FROM grades WHERE id = ANY(:ids)"),
        {"ids": list(gids)},
    )
    name_of: dict[str, str] = {}
    order: dict[str, int] = {}
    for gid, name, disp in res.fetchall():
        name_of[str(gid)] = name
        if disp is not None:
            order[name] = min(disp, order.get(name, disp))
    games: dict[str, int] = {}
    for f in fixtures:
        if (f.status or "").upper() in NOT_A_GAME_STATUSES or (f.home_away or "").upper() == "BYE":
            continue
        gid = grade_by_fixture.get(str(f.id))
        name = name_of.get(str(gid)) if gid else None
        if name:
            games[name] = games.get(name, 0) + 1
    return games, order


def pick_top_grade(games: dict[str, int], order: dict[str, int], scope: Optional[set[str]]) -> Optional[str]:
    """The grade auto-weighting measures everything against: first in the
    club's own team order, else the grade with the most games, among the grades
    this medal counts that have any games."""
    candidates = [n for n, g in games.items() if g > 0 and (not scope or n in scope)]
    if not candidates:
        return None
    return min(candidates, key=lambda n: (order.get(n, 10 ** 9), -games[n], n))


def auto_weights(games: dict[str, int], top: Optional[str]) -> dict[str, float]:
    """Top grade's games over each grade's games, so a vote in a shorter season
    is worth more and the grades come out level on points per game played. A
    grade with no games has no season to correct for and counts at 1."""
    if not top or games.get(top, 0) <= 0:
        return {}
    return {n: games[top] / g for n, g in games.items() if g > 0}


async def resolve_grade_weights(
    db: AsyncSession, org_id, cfg: dict, medal: Optional[VoteMedal], year: int,
    fixtures: Optional[list[Fixture]] = None, grade_by_fixture: Optional[dict] = None,
    want_games: bool = False,
) -> dict:
    """What each grade's votes are multiplied by under this medal.

    ``{"mode", "weights" (grade name -> multiplier, absent = 1), "top_grade",
    "games"}``. 'off' (every club until it opts in) costs nothing, and 'manual'
    only reads the fixtures when the caller wants the game counts for display.
    Pass ``fixtures``/``grade_by_fixture`` when the caller already loaded the
    season's fixtures, as the leaderboard has."""
    gw = cfg.get("grade_weighting") or {"mode": "off", "manual": {}}
    mode = gw.get("mode", "off")
    out = {"mode": mode, "weights": {}, "top_grade": None, "games": {}}
    if mode == "off":
        return out
    if mode == "manual" and not want_games:
        out["weights"] = dict(gw.get("manual") or {})
        return out

    if fixtures is None:
        start, end = season_window(year)
        fixtures = list((await db.execute(
            select(Fixture).where(
                Fixture.organisation_id == org_id,
                Fixture.played_on.is_not(None),
                Fixture.played_on >= start,
                Fixture.played_on <= end,
            )
        )).scalars().all())
    if grade_by_fixture is None:
        grade_by_fixture = await effective_grade_ids(db, fixtures)
    allowed = await medal_grade_ids(db, org_id, medal)
    scoped = [f for f in fixtures if medal_covers(allowed, grade_by_fixture.get(str(f.id)))]
    games, order = await count_games_by_grade_name(db, scoped, grade_by_fixture)
    out["games"] = games
    if mode == "manual":
        out["weights"] = dict(gw.get("manual") or {})
        return out
    out["top_grade"] = pick_top_grade(games, order, None)
    out["weights"] = auto_weights(games, out["top_grade"])
    return out


async def fixture_weight(db: AsyncSession, org_id, cfg: dict, medal: Optional[VoteMedal], fixture: Fixture) -> float:
    """The multiplier on one fixture's points (1 when the medal is unweighted
    or the fixture's grade cannot be placed)."""
    if cfg["grade_weighting"]["mode"] == "off" or not fixture.played_on:
        return 1.0
    gid = (await effective_grade_ids(db, [fixture])).get(str(fixture.id))
    if not gid:
        return 1.0
    name = (await db.execute(text("SELECT name FROM grades WHERE id = :id"), {"id": gid})).scalar_one_or_none()
    info = await resolve_grade_weights(db, org_id, cfg, medal, season_year_for(fixture.played_on))
    return info["weights"].get(name, 1.0)


def weighted_points(awarded: dict, weight: float) -> dict:
    """A fixture's awarded points times its grade's weight, to 2 places. A
    weight of exactly 1 returns the points untouched, so an unweighted medal
    keeps whole-number points."""
    if weight == 1:
        return awarded
    return {pid: round(v * weight, 2) for pid, v in awarded.items()}


def clean_ballot_values(raw) -> list[int]:
    """Sanitise a configured ballot: positive ints, best-first (non-increasing),
    at most MAX_POSITIONS. Falls back to 3-2-1 when nothing usable remains."""
    vals: list[int] = []
    for v in (raw or []):
        try:
            n = int(v)
        except (TypeError, ValueError):
            continue
        if n > 0:
            vals.append(n)
    vals = sorted(vals, reverse=True)[:MAX_POSITIONS]
    return vals or list(DEFAULT_BALLOT)


def effective_config(s: Optional[VoteMedal]) -> dict:
    """One medal's voting config with defaults applied — usable whether or not
    the medal exists yet, so a club that has never voted still renders."""
    return {
        "medal_id": str(s.id) if s else None,
        "medal_name": (s.name if s and s.name else DEFAULT_MEDAL_NAME),
        "grade_ids": clean_grade_ids(s.grade_ids if s else None),
        "enabled": bool(s.enabled) if s else False,
        "require_pin": bool(s.require_pin) if s else True,
        "voter_mode": (s.voter_mode if s and s.voter_mode in VOTER_MODES else "players"),
        "grade_voter_modes": clean_grade_voter_modes(getattr(s, "grade_voter_modes", None) if s else None),
        "grade_vote_counters": clean_grade_vote_counters(getattr(s, "grade_vote_counters", None) if s else None),
        "grade_weighting": clean_grade_weighting(getattr(s, "grade_weighting", None) if s else None),
        "ballot_values": clean_ballot_values(s.ballot_values if s else None),
        "counting_method": (s.counting_method if s and s.counting_method in COUNTING_METHODS else "rank"),
        "tie_policy": (s.tie_policy if s and s.tie_policy in TIE_POLICIES else "countback"),
        "allow_self_vote": bool(s.allow_self_vote) if s else False,
        "allow_non_participants": bool(s.allow_non_participants) if s else False,
        "auto_close_days": int(s.auto_close_days) if s and s.auto_close_days else 7,
        "eligibility_source": (
            s.eligibility_source
            if s and getattr(s, "eligibility_source", None) in ELIGIBILITY_SOURCES
            else "scorecard"
        ),
    }


# ─── Eligibility (who played) ────────────────────────────────────────────────

def match_ref_id(fixture: Fixture):
    """The real upstream match/game GUID for a fixture.

    A synced ('grassroots', and any future 'playhq') fixture keeps a random,
    resync-stable ``uuid4()`` as its own PK and stores the actual Grassroots
    match id in ``playhq_id`` (see ``routers/fixtures.py::sync_fixtures``) —
    that's what ``games.id`` and a live Grassroots lookup are keyed on, not
    the Fixture PK. A manual fixture has no upstream match at all, so its own
    id is used, which correctly never matches a real game.
    """
    if fixture.playhq_id:
        try:
            return uuid.UUID(fixture.playhq_id)
        except ValueError:
            return fixture.playhq_id
    return fixture.id


async def game_exists(db: AsyncSession, game_id) -> bool:
    """Has this game synced? ``game_id`` must be the real match GUID
    (``match_ref_id(fixture)``), not the Fixture PK."""
    res = await db.execute(text("SELECT 1 FROM games WHERE id = :gid LIMIT 1"), {"gid": game_id})
    return res.first() is not None


async def eligible_players(db: AsyncSession, org_id, game_id) -> list[dict]:
    """Who played in this game, from the synced scorecard: the union of
    appearances and every per-innings stat table, so a game whose sync predates
    game_appearances still resolves. Org-scoped through players so a shared
    game (both clubs synced) never leaks the opposition into our list."""
    res = await db.execute(
        text(
            """
            SELECT p.id, COALESCE(p.display_name_override, p.name) AS name,
                   BOOL_OR(src.is_captain) AS is_captain
            FROM (
                SELECT player_id, false AS is_captain FROM game_appearances WHERE game_id = :gid
                -- The captain from v_game_roles, so one the club typed wins over the card's flag.
                UNION ALL SELECT player_id, is_captain FROM v_game_roles WHERE game_id = :gid
                UNION ALL SELECT player_id, false FROM batting_innings WHERE game_id = :gid
                UNION ALL SELECT player_id, false FROM bowling_spells WHERE game_id = :gid
                UNION ALL SELECT player_id, false FROM fielding_stats WHERE game_id = :gid
            ) src
            JOIN players p ON p.id = src.player_id
            WHERE p.organisation_id = :org
            GROUP BY p.id, COALESCE(p.display_name_override, p.name)
            ORDER BY 2
            """
        ),
        {"gid": game_id, "org": org_id},
    )
    players = [
        {"id": str(pid), "name": name, "is_captain": bool(cap)}
        for pid, name, cap in res.fetchall()
    ]
    if players and not any(p["is_captain"] for p in players):
        # Older synced games may lack the captain flag — fall back to the saved
        # BetterSelect lineup's captain for captain-only voting.
        lu = await db.execute(
            text(
                "SELECT player_id FROM fixture_lineups "
                "WHERE fixture_id = :fid AND is_captain = true"
            ),
            {"fid": game_id},
        )
        captain_ids = {str(r[0]) for r in lu.fetchall()}
        for p in players:
            if p["id"] in captain_ids:
                p["is_captain"] = True
    return players


def _fmt_overs(v) -> str:
    """4.0 -> "4", 3.4 -> "3.4": a whole number of overs reads without the ".0"."""
    if v is None:
        return ""
    f = float(v)
    return str(int(f)) if f == int(f) else f"{f:.1f}"


async def match_stat_lines(db: AsyncSession, org_id, game_id, player_ids: list) -> dict[str, str]:
    """One short line per player of what they did in this game, to help a voter
    choose: "45* (32) · 2/18 (4 ov) · 2 ct". Batting is runs (not out starred) and
    balls, bowling is wickets/runs and overs, fielding is catches, stumpings and
    run outs. A two innings game lists each innings in order.

    Read from the synced scorecard tables the votable list itself comes from, so
    a manual game (never votable) has nothing here. Scoped through
    ``players.organisation_id`` (a shared game holds the opposition's rows too),
    and a player hidden from the public pages gets no line, the same test the
    ballot applies to a photo. A player who is on the game's list but has no
    batting, bowling or fielding row reads "Did not bat or bowl" so a missing
    line is never mistaken for a missing figure. A game with no batting or bowling
    rows is unscored and gets no lines. Keyed by player id string; an id with no
    entry means no line to show."""
    if not player_ids or not isinstance(game_id, uuid.UUID):
        return {}
    ids = [uuid.UUID(str(i)) for i in player_ids]
    args = {"gid": game_id, "org": org_id, "ids": ids}
    # A game with no batting or bowling rows at all is not scored yet (or never will be):
    # no line, rather than "Did not bat or bowl" against everyone.
    if (await db.execute(text(
        "SELECT 1 FROM batting_innings WHERE game_id = :gid UNION ALL "
        "SELECT 1 FROM bowling_spells WHERE game_id = :gid LIMIT 1"), {"gid": game_id})).first() is None:
        return {}
    visible = (
        "JOIN players p ON p.id = t.player_id AND p.organisation_id = :org "
        "AND COALESCE(p.is_public, true) AND p.privacy_hidden_at IS NULL"
    )
    bat = (await db.execute(text(
        "SELECT t.player_id, t.runs, t.balls, t.not_out FROM batting_innings t " + visible +
        " WHERE t.game_id = :gid AND t.player_id = ANY(CAST(:ids AS uuid[]))"
        " AND COALESCE(t.did_not_bat, false) = false AND t.runs IS NOT NULL"
        " ORDER BY t.innings_number, t.id"), args)).fetchall()
    bowl = (await db.execute(text(
        "SELECT t.player_id, t.wickets, t.runs, t.overs FROM bowling_spells t " + visible +
        " WHERE t.game_id = :gid AND t.player_id = ANY(CAST(:ids AS uuid[]))"
        " AND t.overs IS NOT NULL ORDER BY t.innings_number, t.id"), args)).fetchall()
    field = (await db.execute(text(
        "SELECT t.player_id, SUM(COALESCE(t.catches, 0) + COALESCE(t.catches_wk, 0)), "
        "SUM(COALESCE(t.stumpings, 0)), SUM(COALESCE(t.run_outs, 0)) FROM fielding_stats t " + visible +
        " WHERE t.game_id = :gid AND t.player_id = ANY(CAST(:ids AS uuid[])) GROUP BY t.player_id"), args)).fetchall()
    shown = {r[0] for r in (await db.execute(text(
        "SELECT p.id FROM players p WHERE p.organisation_id = :org AND p.id = ANY(CAST(:ids AS uuid[])) "
        "AND COALESCE(p.is_public, true) AND p.privacy_hidden_at IS NULL"), args)).fetchall()}

    batting: dict = {}
    for pid, runs, balls, not_out in bat:
        batting.setdefault(pid, []).append(
            f"{runs}{'*' if not_out else ''}" + (f" ({balls})" if balls is not None else ""))
    bowling: dict = {}
    for pid, wkts, runs, overs in bowl:
        bowling.setdefault(pid, []).append(f"{wkts or 0}/{runs or 0} ({_fmt_overs(overs)} ov)")
    fielding: dict = {}
    for pid, ct, st, ro in field:
        bits = [f"{n} {lab}" for n, lab in ((ct, "ct"), (st, "st"), (ro, "ro")) if n]
        if bits:
            fielding[pid] = ", ".join(bits)

    out: dict[str, str] = {}
    for pid in shown:
        parts = []
        if pid in batting:
            parts.append(", ".join(batting[pid]))
        if pid in bowling:
            parts.append(", ".join(bowling[pid]))
        if pid in fielding:
            parts.append(fielding[pid])
        out[str(pid)] = " · ".join(parts) if parts else "Did not bat or bowl"
    return out


async def lineup_players(db: AsyncSession, org_id, fixture_id) -> list[dict]:
    """The XI saved in BetterSelect selection for this fixture, in batting
    order. Org-scoped through players like every other votable list."""
    res = await db.execute(
        text(
            """
            SELECT p.id, COALESCE(p.display_name_override, p.name) AS name, fl.is_captain
            FROM fixture_lineups fl
            JOIN players p ON p.id = fl.player_id
            WHERE fl.fixture_id = :fid AND p.organisation_id = :org
            ORDER BY fl.batting_order NULLS LAST, 2
            """
        ),
        {"fid": fixture_id, "org": org_id},
    )
    return [
        {"id": str(pid), "name": name, "is_captain": bool(cap)}
        for pid, name, cap in res.fetchall()
    ]


async def eligible_from_source(db: AsyncSession, club, fixture, source: str) -> tuple[list[dict], list[str]]:
    """``(players, unmatched)`` for one source.

    ``unmatched`` only ever comes from the Play.Cricket team list — a published
    name we hold no player row for (a genuine fill-in, or a junior whose name CA
    redacts). It's surfaced rather than silently dropped so an admin can see why
    the votable list is short. Votes still can't be cast for them: a ballot pick
    is a real player FK.
    """
    if source == "lineup":
        # BetterSelect XIs are keyed on the Fixture's own PK, not the real
        # match id — that mapping is self-consistent regardless of playhq_id.
        return await lineup_players(db, club.id, fixture.id), []
    game_id = match_ref_id(fixture)
    if source == "playhq":
        from app.services.lineups import our_lineup_players
        try:
            return await our_lineup_players(db, club, str(game_id), home_away=fixture.home_away)
        except Exception:
            # A live upstream fetch must never take the vote page down.
            logger.warning("vote eligibility: Play.Cricket lineup fetch failed for %s", fixture.id)
            return [], []
    if await game_exists(db, game_id):
        return await eligible_players(db, club.id, game_id), []
    return [], []


async def scorecard_voter_counts(db: AsyncSession, org_id, game_ids: list) -> dict[str, int]:
    """Batch version of ``eligible_players``' count only — one query for a
    whole page of fixtures instead of one per row. Keyed on the game id
    (``match_ref_id(fixture)``, stringified)."""
    if not game_ids:
        return {}
    res = await db.execute(
        text(
            """
            SELECT src.gid, COUNT(DISTINCT p.id)
            FROM (
                SELECT game_id AS gid, player_id FROM game_appearances WHERE game_id = ANY(:ids)
                UNION ALL SELECT game_id, player_id FROM batting_innings WHERE game_id = ANY(:ids)
                UNION ALL SELECT game_id, player_id FROM bowling_spells WHERE game_id = ANY(:ids)
                UNION ALL SELECT game_id, player_id FROM fielding_stats WHERE game_id = ANY(:ids)
            ) src
            JOIN players p ON p.id = src.player_id AND p.organisation_id = :org
            GROUP BY src.gid
            """
        ),
        {"ids": game_ids, "org": org_id},
    )
    return {str(gid): n for gid, n in res.fetchall()}


async def lineup_voter_counts(db: AsyncSession, org_id, fixture_ids: list) -> dict[str, int]:
    """Batch version of ``lineup_players``' count only. Keyed on fixture id."""
    if not fixture_ids:
        return {}
    res = await db.execute(
        text(
            "SELECT fixture_id, COUNT(DISTINCT player_id) FROM fixture_lineups "
            "WHERE organisation_id = :org AND fixture_id = ANY(:ids) GROUP BY fixture_id"
        ),
        {"org": org_id, "ids": fixture_ids},
    )
    return {str(fid): n for fid, n in res.fetchall()}


async def player_ballot_counts(db: AsyncSession, org_id, fixture_ids: list, medal_id=None) -> dict[str, int]:
    """Distinct PLAYER voters per fixture (excludes non-player/supporter
    ballots) — the denominator side of "outstanding" is player voters only.

    Scoped to one medal: a player who voted for the Colts Medal has not voted
    for the Club Champion, and counting them as done would hide them from the
    chase list for a count they still owe a ballot to."""
    if not fixture_ids:
        return {}
    res = await db.execute(
        text(
            # CAST is load-bearing: asyncpg infers a bound parameter's type
            # from how it is used, and a bare `:medal IS NULL` gives it nothing
            # to work from — it raises AmbiguousParameterError at execute time
            # rather than returning a wrong answer. Same trap anywhere an
            # optional filter is expressed as "param IS NULL OR col = param".
            "SELECT fixture_id, COUNT(DISTINCT voter_player_id) FROM vote_ballots "
            "WHERE organisation_id = :org AND fixture_id = ANY(:ids) AND voter_player_id IS NOT NULL "
            "AND (CAST(:medal AS uuid) IS NULL OR medal_id = CAST(:medal AS uuid)) "
            "GROUP BY fixture_id"
        ),
        {"org": org_id, "ids": fixture_ids, "medal": medal_id},
    )
    return {str(fid): n for fid, n in res.fetchall()}


def voters_expected_for(source: str, match_id, fixture_id, scorecard_counts: dict, lineup_counts: dict) -> int:
    """The eligible-voter count for one fixture, from whichever batch count
    map matches its resolved source. 'playhq' has no batch form — it needs a
    live per-fixture Play.Cricket fetch, which the fixtures LIST view
    deliberately avoids (see the 'ready' cheap-readiness comment in the
    router) — so it reads 0 there; the fixture detail view (one fixture, one
    live fetch is fine) resolves it properly via resolve_eligibility."""
    if source == "scorecard":
        return scorecard_counts.get(str(match_id), 0)
    if source == "lineup":
        return lineup_counts.get(str(fixture_id), 0)
    return 0


async def voters_for_game(db: AsyncSession, org_id, fx_cfg: dict, eligible: list[dict]) -> list[dict]:
    """The people owed a ballot on one game: the team list, except on a team set
    to 'chosen', where it is the people listed for that team, in the order they
    were listed. ``fx_cfg`` is the config through ``cfg_for_fixture``. A chosen
    person's name is read from the club's players, so a removed player shows as
    'Unknown player' rather than disappearing."""
    if fx_cfg.get("voter_mode") != "chosen":
        return eligible
    ids = list(fx_cfg.get("vote_chosen") or [])
    names = await player_names(db, org_id, set(ids)) if ids else {}
    return [{"id": pid, "name": names.get(pid, "Unknown player")} for pid in ids]


async def outstanding_voters(db: AsyncSession, org_id, eligible: list[dict], ballots: list[VoteBallot]) -> list[dict]:
    """Eligible players who haven't voted yet, with enough contact info for
    the hub's chase panel and the nudge endpoint. ``channel`` is 'email' when
    the player has an address on file, else 'none' — this codebase has no
    SMS/WhatsApp sending integration (BetterComms is email-only), so a nudge
    can only ever be an email reminder."""
    voted_pids = {str(b.voter_player_id) for b in ballots if b.voter_player_id}
    missing = [p for p in eligible if p["id"] not in voted_pids]
    if not missing:
        return []
    ids = [uuid.UUID(p["id"]) for p in missing]
    res = await db.execute(
        text("SELECT id, photo_url, email FROM players WHERE organisation_id = :org AND id = ANY(:ids)"),
        {"org": org_id, "ids": ids},
    )
    info = {str(pid): {"photo_url": photo, "email": email} for pid, photo, email in res.fetchall()}
    out = []
    for p in missing:
        ci = info.get(p["id"], {})
        out.append({
            "id": p["id"],
            "name": p["name"],
            "photo_url": ci.get("photo_url"),
            "email": ci.get("email"),
            "channel": "email" if ci.get("email") else "none",
        })
    return out


NUDGE_COOLDOWN_HOURS = 24


async def recently_nudged(db: AsyncSession, medal_id, fixture_id, player_ids: list) -> set[str]:
    """Player ids nudged for this fixture's medal within the cooldown window.

    Per medal, not per fixture: two medals over one fixture are two ballots
    the player genuinely owes, so a reminder about one must not suppress the
    reminder about the other."""
    if not player_ids:
        return set()
    res = await db.execute(
        text(
            "SELECT DISTINCT player_id FROM vote_nudges "
            "WHERE medal_id = :mid AND fixture_id = :fid AND player_id = ANY(:pids) "
            "AND sent_at > now() - make_interval(hours => :hrs)"
        ),
        {"mid": medal_id, "fid": fixture_id, "pids": player_ids, "hrs": NUDGE_COOLDOWN_HOURS},
    )
    return {str(r[0]) for r in res.fetchall()}


async def send_nudge(db: AsyncSession, club, medal: VoteMedal, fixture: Fixture, player: dict,
                     link_token: Optional[str]) -> tuple[bool, Optional[str]]:
    """Email one outstanding voter a reminder, deep-linked straight to this
    fixture's ballot. Returns (sent, failure_reason); never raises — a
    provider hiccup on one player shouldn't fail the whole nudge batch."""
    from app.config.settings import settings
    from app.services import email_service

    email = player.get("email")
    if not email:
        return False, "no_contact"

    link = f"{settings.public_base_url}/vote/{link_token}?fixture={fixture.id}" if link_token else None
    opponent = fixture.opponent_name or fixture.label or "TBC"
    # The medal is named in the reminder because a club running several counts
    # will send several reminders about the same match, and "cast your vote"
    # twice with nothing to tell them apart reads as a duplicate email.
    award = medal.name if medal and medal.name else DEFAULT_MEDAL_NAME
    subject = f"{round_label_for(fixture)} v {opponent} — {award} votes"
    first = (player.get("name") or "").split(" ")[0] or "there"
    body_html = (
        f"<p>Hi {first},</p>"
        f"<p><strong>{award}</strong> votes are still open for "
        f"<strong>{round_label_for(fixture)} v {opponent}</strong>. "
        f"It takes about 30 seconds, and you don't need to log in.</p>"
        + (f'<p><a href="{link}">Cast your vote</a></p>' if link else "")
    )
    body_text = (
        f"Hi {first},\n\n{award} votes are still open for "
        f"{round_label_for(fixture)} v {opponent}.\n"
    ) + (link or "")
    try:
        msg = email_service.EmailMessage(
            to_email=email, to_name=player.get("name"), subject=subject,
            html=body_html, text=body_text,
            from_email=settings.email_from_address, from_name=club.name or settings.email_from_name,
            reply_to=settings.email_reply_to,
        )
        result = await email_service.get_email_provider().send(msg)
    except Exception:
        logger.exception("vote nudge send failed for player %s / fixture %s", player.get("id"), fixture.id)
        return False, "send_failed"
    if not result.ok:
        return False, "send_failed"
    db.add(VoteNudge(
        organisation_id=club.id, medal_id=medal.id, fixture_id=fixture.id,
        player_id=uuid.UUID(player["id"]),
    ))
    return True, None


def effective_source(cfg: dict, override: Optional[str]) -> str:
    """The fixture's own source override, else the club default."""
    if override in ELIGIBILITY_SOURCES:
        return override
    return cfg.get("eligibility_source") or "scorecard"


async def resolve_eligibility(
    db: AsyncSession, club, fixture, cfg: dict, override: Optional[str] = None,
    *, check_all: bool = False,
) -> dict:
    """Who can be voted for, and where that list came from.

    Uses the fixture's chosen source. When that source has nothing yet (no XI
    saved, team list not published, scorecard not synced) it falls back to the
    first other source that does, rather than leaving a club unable to vote —
    and says so via ``used``/``fell_back`` so the admin page can show which list
    is actually in play.

    ``check_all=True`` also counts the sources not in use, so the admin can see
    what switching would give them. It costs a live upstream call, so the public
    ballot page leaves it off.
    """
    requested = effective_source(cfg, override)
    order = [requested] + [s for s in ELIGIBILITY_SOURCES if s != requested]

    players: list[dict] = []
    unmatched: list[str] = []
    used: Optional[str] = None
    counts: dict[str, Optional[int]] = {}

    for src in order:
        # Without check_all we stop at the first source that yields a list, so
        # a fallback source (and its live Play.Cricket fetch) is only ever paid
        # for when the chosen one is genuinely empty.
        if players and not check_all:
            break
        found, unres = await eligible_from_source(db, club, fixture, src)
        counts[src] = len(found)
        if found and used is None:
            players, unmatched, used = found, unres, src

    return {
        "requested": requested,
        "used": used,
        "fell_back": bool(used and used != requested),
        "players": players,
        "unmatched": unmatched,
        "counts": counts,
        "labels": SOURCE_LABELS,
    }


# ─── Voting state ────────────────────────────────────────────────────────────

def fixture_close_date(fixture: Fixture, cfg: dict) -> Optional[date]:
    """Last day votes are accepted (inclusive): match end + auto_close_days."""
    end = fixture.end_on or fixture.played_on
    if not end:
        return None
    return end + timedelta(days=int(cfg["auto_close_days"]))


def fixture_vote_state(fixture: Fixture, cfg: dict, override: Optional[str], ready: bool,
                       today: Optional[date] = None) -> str:
    """One of: 'upcoming' (not played yet), 'awaiting_team' (played, but no
    votable list from the club's chosen source yet — an unsynced scorecard, an
    unsaved XI, an unpublished team list), 'open', 'closed' (auto-close passed),
    'locked' (admin lock), 'cancelled' (Cricket Australia no longer has the
    game: a team moved grade, a washout, a bye). A manual lock/reopen always wins
    over the auto window, and a deliberate reopen is the one thing that brings a
    cancelled game back.

    A cancelled row is kept, not deleted, when the club had picked an XI or
    collected votes on it (``fixtures_reconcile``), and the saved XI alone made
    it look ready. Without this state it stayed open under its OLD grade and
    opponent, and a player on the moved team was offered it instead of their
    real game."""
    today = today or date.today()
    if (fixture.status or "").upper() in NOT_A_GAME_STATUSES and override != "reopened":
        return "cancelled"
    start = fixture.played_on
    if start and start > today:
        return "upcoming"
    if not ready:
        return "awaiting_team"
    if override == "locked":
        return "locked"
    if override == "reopened":
        return "open"
    close = fixture_close_date(fixture, cfg)
    if close and today > close:
        return "closed"
    return "open"


async def get_override(db: AsyncSession, medal_id, fixture_id) -> Optional[VoteFixtureOverride]:
    """This medal's override row for the fixture (lock/reopen status and/or an
    eligibility source), or None. Callers read ``.status`` /
    ``.eligibility_source``. Per medal since 267 — locking the Colts count on a
    match must not lock the Club Champion count on the same match."""
    res = await db.execute(
        select(VoteFixtureOverride).where(
            VoteFixtureOverride.medal_id == medal_id,
            VoteFixtureOverride.fixture_id == fixture_id,
        )
    )
    return res.scalar_one_or_none()


async def overrides_by_fixture(db: AsyncSession, medal_id, fixture_ids: list) -> dict[str, VoteFixtureOverride]:
    """One medal's override rows for a page of fixtures, keyed on fixture id."""
    if not fixture_ids:
        return {}
    res = await db.execute(
        select(VoteFixtureOverride).where(
            VoteFixtureOverride.medal_id == medal_id,
            VoteFixtureOverride.fixture_id.in_(fixture_ids),
        )
    )
    return {str(o.fixture_id): o for o in res.scalars().all()}


# ─── Counting ────────────────────────────────────────────────────────────────

def tally_ballots(ballots: list[VoteBallot], values: list[int]) -> dict[str, dict]:
    """Raw weekly totals per votable player.

    Returns {player_id: {"raw": int, "counts": [n at values[0], n at values[1], …]}}.
    A pick's value comes from its POSITION against the current config; picks at
    positions beyond the configured ballot (config shrank after votes came in)
    score nothing.
    """
    totals: dict[str, dict] = {}
    for b in ballots:
        for pick in b.picks:
            idx = (pick.position or 0) - 1
            if idx < 0 or idx >= len(values):
                continue
            pid = str(pick.player_id)
            t = totals.setdefault(pid, {"raw": 0, "counts": [0] * len(values)})
            t["raw"] += values[idx]
            t["counts"][idx] += 1
    return totals


def award_weekly_points(totals: dict[str, dict], cfg: dict) -> dict[str, int]:
    """Turn a fixture's raw totals into season points under the club's config.

    'tally'  — season points ARE the raw vote total (10 voters all giving a
               player their 3 = 30 points).
    'rank'   — Brownlow conversion: the week's top vote-getter earns
               ballot_values[0], second earns ballot_values[1], and so on.
               Ties under 'share' all take the value of the best position they
               tie for (standard competition ranking — the next value(s) are
               consumed). Under 'countback' a tie is broken by who received
               more of the highest ballot value, then the next value, etc.;
               only a dead heat after every countback still shares.
    """
    values = cfg["ballot_values"]
    if cfg["counting_method"] == "tally":
        return {pid: t["raw"] for pid, t in totals.items() if t["raw"] > 0}

    contenders = [(pid, t) for pid, t in totals.items() if t["raw"] > 0]
    if cfg["tie_policy"] == "countback":
        def key(item):
            return (item[1]["raw"], *item[1]["counts"])
    else:
        def key(item):
            return (item[1]["raw"],)

    contenders.sort(key=key, reverse=True)
    awarded: dict[str, int] = {}
    consumed = 0
    i = 0
    while i < len(contenders) and consumed < len(values):
        group = [contenders[i]]
        while i + len(group) < len(contenders) and key(contenders[i + len(group)]) == key(contenders[i]):
            group.append(contenders[i + len(group)])
        value = values[consumed]
        for pid, _t in group:
            awarded[pid] = value
        consumed += len(group)
        i += len(group)
    return awarded


# ─── Season / rounds ─────────────────────────────────────────────────────────

def season_year_for(d: Optional[date]) -> Optional[int]:
    """AU season year: Jul→Jun. October 2025 and February 2026 are both season
    2025 ("Summer 2025/26")."""
    if not d:
        return None
    return d.year if d.month >= 7 else d.year - 1


def season_window(year: int) -> tuple[date, date]:
    return date(year, 7, 1), date(year + 1, 6, 30)


def season_label(year: int) -> str:
    return f"{year}/{str((year + 1) % 100).zfill(2)}"


def round_key_for(fixture: Fixture) -> str:
    r = (fixture.round or "").strip()
    if r:
        return r.lower()
    if fixture.played_on:
        return fixture.played_on.isoformat()
    return "unscheduled"


def round_label_for(fixture: Fixture) -> str:
    r = (fixture.round or "").strip()
    if r:
        # Fixture rounds sync as bare numbers or "Round N" — display uniformly.
        return r if not r.isdigit() else f"Round {r}"
    if fixture.played_on:
        return fixture.played_on.strftime("%d %b %Y")
    return "Unscheduled"


def round_short_for(label: str) -> str:
    """A compact round tag for the race chart's x-axis — "Round 8" -> "R8",
    anything without a number (a final, an unscheduled date) -> unchanged."""
    n = _round_numeric(label)
    return f"R{n}" if n is not None else (label or "")


def _round_numeric(label: str) -> Optional[int]:
    m = re.search(r"(\d+)", label or "")
    return int(m.group(1)) if m else None


def round_sort_key(label: str, played_on: Optional[date]) -> tuple:
    """Earliest-first sort key for a round, robust to several grades sharing
    one match date (ordinary Saturday club cricket). Date is the primary
    signal; when several rounds tie on date (different grades, same weekend)
    a numeric label ("Round 13") needs numeric comparison, not string
    comparison ("Round 10" < "Round 7" alphabetically) — a non-numeric label
    (a final) sorts after every numbered round. Reverse the result for a
    most-recent-first list."""
    n = _round_numeric(label)
    return (played_on or date.min, n if n is not None else 10**6, label or "")


async def effective_grade_ids(db: AsyncSession, fixtures: list[Fixture]) -> dict[str, uuid.UUID]:
    """``fixture.id`` (str) → its effective grade id.

    ``routers/fixtures.py::sync_fixtures`` never populates ``Fixture.grade_id``
    at all (it only auto-attributes ``team_id``, BetterSelect's own team
    concept) — so every auto-synced fixture reads NULL there, even long after
    it's played, starving any grade/team filter of options. The separate
    game-level sync IS correct and sets ``games.grade_id``, so this falls back
    to that (via ``match_ref_id``) for any fixture whose own column is unset.
    """
    out: dict[str, uuid.UUID] = {}
    missing = [f for f in fixtures if not f.grade_id]
    if missing:
        match_ids = [match_ref_id(f) for f in missing]
        res = await db.execute(
            text("SELECT id, grade_id FROM games WHERE id = ANY(:ids) AND grade_id IS NOT NULL"),
            {"ids": match_ids},
        )
        game_grade = {str(gid): grade_id for gid, grade_id in res.fetchall()}
        for f in missing:
            gid = game_grade.get(str(match_ref_id(f)))
            if gid:
                out[str(f.id)] = gid
    for f in fixtures:
        if f.grade_id:
            out[str(f.id)] = f.grade_id
    return out


async def load_ballots_by_fixture(db: AsyncSession, org_id, fixture_ids: list, medal_id=None) -> dict:
    """One medal's ballots (picks eager-loaded) for a set of fixtures, grouped
    by fixture id (string keys). ``medal_id=None`` reads every medal's, which
    only the player-merge and cleanup paths want — a count must always name
    its medal or it would add two awards' ballots into one total."""
    if not fixture_ids:
        return {}
    conds = [
        VoteBallot.organisation_id == org_id,
        VoteBallot.fixture_id.in_(fixture_ids),
    ]
    if medal_id is not None:
        conds.append(VoteBallot.medal_id == medal_id)
    res = await db.execute(select(VoteBallot).where(*conds))
    grouped: dict[str, list[VoteBallot]] = {}
    for b in res.scalars().all():
        grouped.setdefault(str(b.fixture_id), []).append(b)
    return grouped


async def player_names(db: AsyncSession, org_id, player_ids: set[str]) -> dict[str, str]:
    if not player_ids:
        return {}
    ids = [uuid.UUID(p) for p in player_ids]
    res = await db.execute(
        text(
            "SELECT id, COALESCE(display_name_override, name) FROM players "
            "WHERE organisation_id = :org AND id = ANY(:ids)"
        ),
        {"org": org_id, "ids": ids},
    )
    return {str(pid): name for pid, name in res.fetchall()}


async def player_photos(db: AsyncSession, org_id, player_ids: set[str]) -> dict[str, str]:
    """player id -> photo URL, for the players that have one. Admin screens only:
    the public ballot applies its own is_public / privacy_hidden_at test (see
    public_votes) before it puts a face on an unauthenticated page."""
    if not player_ids:
        return {}
    res = await db.execute(
        text(
            "SELECT id, photo_url FROM players "
            "WHERE organisation_id = :org AND id = ANY(:ids) "
            "AND photo_url IS NOT NULL AND photo_url <> ''"
        ),
        {"org": org_id, "ids": [uuid.UUID(p) for p in player_ids]},
    )
    return {str(pid): url for pid, url in res.fetchall()}


async def build_leaderboard(
    db: AsyncSession,
    org_id,
    cfg: dict,
    year: int,
    grade_id: Optional[str] = None,
    through_round: Optional[str] = None,
    medal: Optional[VoteMedal] = None,
) -> dict:
    """The Brownlow board: every round (a distinct fixture.round label, or the
    match date when no round is set) in chronological order, each fixture's
    weekly result, and cumulative standings THROUGH a chosen round — so in week
    8 you can replay what the count looked like after week 3.

    ONE medal's count. Two restrictions follow from that and both matter: only
    that medal's ballots are loaded, and only fixtures in the grades the medal
    counts are on the board. Without the second, a club whose Colts Medal is
    restricted to the junior grades would still show every senior round on the
    board with a nil result, which reads as "nobody voted" rather than "this
    match isn't part of this count".

    grade_id narrows further, to one grade within the medal's own set; without
    it the board covers everything the medal counts.
    """
    start, end = season_window(year)
    q = (
        select(Fixture)
        .where(
            Fixture.organisation_id == org_id,
            Fixture.played_on.is_not(None),
            Fixture.played_on >= start,
            Fixture.played_on <= end,
        )
        .order_by(Fixture.played_on.asc())
    )
    all_fixtures = (await db.execute(q)).scalars().all()
    # sync_fixtures never populated Fixture.grade_id (see effective_grade_ids'
    # own docstring) — resolve every fixture's grade before filtering, or a
    # grade_id filter would silently match nothing.
    grade_by_fixture = await effective_grade_ids(db, all_fixtures)
    allowed = await medal_grade_ids(db, org_id, medal)
    fixtures = [f for f in all_fixtures if medal_covers(allowed, grade_by_fixture.get(str(f.id)))]
    if grade_id:
        fixtures = [f for f in fixtures if str(grade_by_fixture.get(str(f.id))) == grade_id]

    ballots_by_fx = await load_ballots_by_fixture(
        db, org_id, [f.id for f in fixtures], medal.id if medal else None
    )
    # Only fixtures that actually collected votes appear on the board.
    voted = [f for f in fixtures if ballots_by_fx.get(str(f.id))]

    # Grade names for the fixture chips.
    grade_ids = {grade_by_fixture.get(str(f.id)) for f in voted if grade_by_fixture.get(str(f.id))}
    grade_names: dict[str, str] = {}
    if grade_ids:
        res = await db.execute(
            text("SELECT id, name FROM grades WHERE id = ANY(:ids)"),
            {"ids": list(grade_ids)},
        )
        grade_names = {str(gid): name for gid, name in res.fetchall()}

    # Group into rounds, ordered by each round's earliest date — a numeric
    # round label ("Round 13") sorts numerically (round_sort_key), since
    # several grades often share a match date (ordinary Saturday cricket) and
    # a plain string sort would put "Round 10" before "Round 7".
    rounds: list[dict] = []
    by_key: dict[str, dict] = {}
    for f in voted:
        key = round_key_for(f)
        rd = by_key.get(key)
        if not rd:
            rd = {"key": key, "label": round_label_for(f), "date": f.played_on, "fixtures": []}
            by_key[key] = rd
            rounds.append(rd)
        rd["date"] = min(rd["date"], f.played_on)
        rd["fixtures"].append(f)
    rounds.sort(key=lambda r: round_sort_key(r["label"], r["date"]))

    # Grades with a different season length are weighted so a vote means the
    # same per game played. 'off' reads nothing; the fixtures are already loaded.
    weighting = await resolve_grade_weights(
        db, org_id, cfg, medal, year, fixtures=all_fixtures, grade_by_fixture=grade_by_fixture,
    )
    values = cfg["ballot_values"]
    cumulative: dict[str, dict] = {}
    grade_by_pid: dict[str, Optional[str]] = {}
    all_pids: set[str] = set()
    out_rounds: list[dict] = []
    # A running-total history per player, one entry per COUNTED round —
    # movement/form/cumulative below are all derived from this, not stored.
    history: dict[str, list[int]] = {}
    rank_snapshots: list[dict[str, int]] = []  # one {player_id: rank} per counted round
    counted_round_count = 0
    cutoff_hit = False
    for rd in rounds:
        fixtures_out = []
        for f in rd["fixtures"]:
            totals = tally_ballots(ballots_by_fx.get(str(f.id), []), values)
            eff_gid = grade_by_fixture.get(str(f.id))
            weight = weighting["weights"].get(grade_names.get(str(eff_gid)), 1.0) if eff_gid else 1.0
            awarded = weighted_points(award_weekly_points(totals, cfg), weight)
            results = []
            for pid, t in totals.items():
                results.append({
                    "player_id": pid,
                    "raw": t["raw"],
                    "counts": t["counts"],
                    "points": awarded.get(pid, 0),
                })
                all_pids.add(pid)
            results.sort(key=lambda r: (-r["points"], -r["raw"]))
            fixtures_out.append({
                "id": str(f.id),
                "opponent": f.opponent_name or f.label,
                "grade_id": str(eff_gid) if eff_gid else None,
                "grade": grade_names.get(str(eff_gid)) if eff_gid else None,
                "weight": round(weight, 2),
                "date": f.played_on.isoformat() if f.played_on else None,
                "ballots": len(ballots_by_fx.get(str(f.id), [])),
                "results": results,
            })
            if not cutoff_hit:
                for r in results:
                    c = cumulative.setdefault(r["player_id"], {
                        "points": 0, "raw": 0, "counts": [0] * len(values), "rounds": 0,
                    })
                    c["points"] = round(c["points"] + r["points"], 2)
                    c["raw"] += r["raw"]
                    for i2, n in enumerate(r["counts"]):
                        if i2 < len(c["counts"]):
                            c["counts"][i2] += n
                    if r["points"] > 0 or r["raw"] > 0:
                        c["rounds"] += 1
                    # Most-recently-played grade — a reasonable single tag for
                    # a player who turns out for more than one grade.
                    if eff_gid:
                        grade_by_pid[r["player_id"]] = str(eff_gid)
        out_rounds.append({
            "key": rd["key"],
            "label": rd["label"],
            "short": round_short_for(rd["label"]),
            "date": rd["date"].isoformat(),
            "fixtures": fixtures_out,
            "counted": not cutoff_hit,
        })
        if not cutoff_hit:
            counted_round_count += 1
            # Snapshot this round's running total (for the race chart) and
            # rank (for next-round's movement) for every player on the board
            # so far — including those who didn't score this particular round.
            for pid in cumulative:
                history.setdefault(pid, []).append(cumulative[pid]["points"])
            ranked = sorted(cumulative.keys(), key=lambda p: (-cumulative[p]["points"], -cumulative[p]["raw"]))
            rank_snapshots.append({pid: i + 1 for i, pid in enumerate(ranked)})
        if through_round is not None and rd["key"] == through_round:
            cutoff_hit = True

    # Left-pad each player's history to the full counted-round length — a
    # player who first scored in round k had an implicit 0 total before that.
    for pid, h in history.items():
        if len(h) < counted_round_count:
            history[pid] = [0] * (counted_round_count - len(h)) + h

    movement: dict[str, int] = {}
    if len(rank_snapshots) >= 2:
        cur_ranks, prev_ranks = rank_snapshots[-1], rank_snapshots[-2]
        for pid, r in cur_ranks.items():
            movement[pid] = (prev_ranks[pid] - r) if pid in prev_ranks else 0

    names = await player_names(db, org_id, all_pids)
    photos = await player_photos(db, org_id, all_pids)
    grade_short_names = {gid: _grade_short(name) for gid, name in grade_names.items()}
    standings = []
    for pid, c in cumulative.items():
        h = history.get(pid, [])
        # Weekly deltas from the cumulative history — cumulative only ever
        # grows, so a plain diff recovers each round's own contribution
        # without a second pass over the fixtures.
        weekly = [round(h[i] - (h[i - 1] if i > 0 else 0), 2) for i in range(len(h))]
        gid = grade_by_pid.get(pid)
        standings.append({
            "player_id": pid,
            "name": names.get(pid, "Unknown"),
            "photo_url": photos.get(pid),
            "points": c["points"],
            "raw": c["raw"],
            "counts": c["counts"],
            "rounds": c["rounds"],
            "grade": grade_names.get(gid) if gid else None,
            "grade_short": grade_short_names.get(gid) if gid else None,
            "movement": movement.get(pid, 0),
            "form": weekly[-5:],
            "cumulative": h,
            "round_gain": weekly[-1] if weekly else 0,
        })
    standings.sort(key=lambda s: (-s["points"], -s["raw"], s["name"]))
    for i, s in enumerate(standings):
        s["tied"] = bool(i > 0 and s["points"] == standings[i - 1]["points"] and s["raw"] == standings[i - 1]["raw"])

    # "What just happened" — the last COUNTED round's own results, for the
    # race card and awards-night reveal caption.
    last_round = None
    counted_out = [r for r in out_rounds if r["counted"]]
    if counted_out:
        lr = counted_out[-1]
        opponents = ", ".join(f"vs {fx['opponent'] or 'TBC'}" for fx in lr["fixtures"])
        lr_results = []
        for fx in lr["fixtures"]:
            for r in fx["results"]:
                if r["points"] > 0:
                    lr_results.append({
                        "player_id": r["player_id"], "name": names.get(r["player_id"], "Unknown"),
                        "photo_url": photos.get(r["player_id"]), "points": r["points"],
                    })
        lr_results.sort(key=lambda r: -r["points"])
        last_round = {"label": lr["label"], "fixture": opponents, "results": lr_results}

    return {
        "year": year,
        "medal_id": str(medal.id) if medal else None,
        "medal_name": medal.name if medal else cfg.get("medal_name"),
        "ballot_values": values,
        "counting_method": cfg["counting_method"],
        "tie_policy": cfg["tie_policy"],
        # Which lens the points are under, so a screen can say so.
        "weighting": {
            "mode": weighting["mode"],
            "top_grade": weighting["top_grade"],
            "weights": {k: round(v, 2) for k, v in weighting["weights"].items()},
        },
        "rounds": out_rounds,
        "standings": standings,
        "through_round": through_round if cutoff_hit else None,
        "last_round": last_round,
    }


def _grade_short(name: str) -> str:
    """A compact grade tag for a leaderboard row — "1st Grade" -> "1st",
    "PSWL South" -> "PSWL", anything unmatched -> its first word."""
    m = re.match(r"^(\d+(?:st|nd|rd|th))\b", name or "", re.IGNORECASE)
    if m:
        return m.group(1)
    return (name or "").split(" ")[0][:8] or "—"
