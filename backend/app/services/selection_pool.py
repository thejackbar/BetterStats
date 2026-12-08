"""Shared BetterSelect selection-pool assembly.

Extracted from ``routers/selection.py`` so BetterIQ's selection analysis can
reuse the **exact** eligibility model — recency wall, women's/men's gender wall,
squad tier (same-XI / promotion / drop-down) and per-date availability — instead
of re-deriving it and drifting (which produced ghosts like a women's player or a
years-dormant name appearing as a "promote" suggestion for a men's 2nd XI).

``routers/selection`` delegates ``GET /selection/{fixture_id}`` to
``assemble_selection`` here; BetterIQ calls the same function.
"""
from __future__ import annotations

import re

from datetime import date, timedelta

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.natural_order import natural_key
from app.models.db import FixtureLineup, Grade, Player, Season, Team
from app.routers.availability import DEFAULT_DORMANCY_MONTHS, months_ago, resolve_period_statuses
from app.auth.modules import org_has_module
from app.services import dormancy, player_age, selection_clash, selection_rules, squad_sides
from app.services.fixture_days import SHARES_A_DAY_SQL, combine_status, fixture_days
from app.services.side_size import effective_min
from app.services.grade_labels import grade_is_women, org_grade_category_sets

# Autofill scoring constants ─────────────────────────────────────────────────
# Window for "recent form" — last N batting innings & bowling spells per player.
RECENT_FORM_GAMES = 4
RECENT_FORM_WEIGHT = 0.6
SEASON_FORM_WEIGHT = 0.4
# A wicket is worth ~25 runs in cricket's standard equivalence.
WICKET_RUN_EQUIV = 25.0
# Hard activity wall for autofill eligibility (12-month cutoff).
AUTOFILL_RECENCY_MONTHS = 12
# How far back "has been at training" looks. Three weeks covers a normal
# Tuesday/Thursday nets programme plus one missed week, which is the question a
# selector is actually asking — not "has this person ever attended".
TRAINING_WINDOW_DAYS = 21



def _is_male(gender) -> bool:
    return str(gender or "").strip().lower() in ("male", "m", "man", "men", "boy")



async def _owing_player_ids(session: AsyncSession, club) -> set[str] | None:
    """Players who still owe the club money, or None when we can't tell.

    Reads BetterFees' own balance rather than a second idea of it: a balance
    is derived, never stored, so anything asking "who owes" has to run the
    same calculation the Accounts screen runs or the two start disagreeing.
    None (not an empty set) when the club doesn't hold BetterFees or has no
    season to price against — the difference matters, because "nobody owes"
    and "we have no way of knowing" should not look the same on the board.
    """
    if not org_has_module(club, "fees"):
        return None
    from app.services import fees as fees_svc

    season_id = (await session.execute(
        select(Season.id).where(Season.organisation_id == club.id)
        .order_by(Season.year.desc().nullslast(), Season.name.desc()).limit(1)
    )).scalar_one_or_none()
    if not season_id:
        return None
    try:
        return {str(pid) for pid in await fees_svc.owing_player_ids(session, club.id, season_id)}
    except Exception:
        # A fees calculation that falls over must not take the whole
        # selection board down with it — the filter degrades to "we can't
        # tell", which is what the override is there for.
        return None


async def _trained_player_ids(session: AsyncSession, club, as_of: date) -> set[str] | None:
    """Players who turned up to nets inside the window ending ``as_of``.

    Net Manager records a check-in per session (``net_attendance``); a row's
    existence IS the attendance. Guests carry no player_id and are skipped by
    the join. None when the club has run no sessions in range at all, so a
    club that doesn't use Net Manager gets "we can't tell" rather than a
    board saying nobody has trained.
    """
    rows = (await session.execute(
        text(
            "SELECT DISTINCT na.player_id FROM net_attendance na "
            "JOIN net_sessions ns ON ns.id = na.session_id "
            "WHERE na.organisation_id = :org AND na.player_id IS NOT NULL "
            "AND ns.session_date <= :as_of AND ns.session_date >= :since"
        ),
        {"org": club.id, "as_of": as_of, "since": as_of - timedelta(days=TRAINING_WINDOW_DAYS)},
    )).fetchall()
    any_session = (await session.execute(
        text(
            "SELECT 1 FROM net_sessions WHERE organisation_id = :org "
            "AND session_date <= :as_of AND session_date >= :since LIMIT 1"
        ),
        {"org": club.id, "as_of": as_of, "since": as_of - timedelta(days=TRAINING_WINDOW_DAYS)},
    )).first()
    if not any_session:
        return None
    return {str(r[0]) for r in rows}


def _flag_maps(players, owing_ids: set[str] | None, trained_ids: set[str] | None
               ) -> tuple[dict[str, bool | None], dict[str, bool | None]]:
    """Per player: are they square with the club, and have they been training.

    The player's own override wins outright, else what the module says, else
    None for "we can't tell" — which the board shows as no badge rather than
    guessing. Built here rather than in the pool loop because the rules engine
    is handed the same two maps: a rule and the badge beside it must never
    disagree about the same player.
    """
    financial: dict[str, bool | None] = {}
    trained: dict[str, bool | None] = {}
    for p in players:
        pid = str(p.id)
        if p.is_financial_override is not None:
            financial[pid] = bool(p.is_financial_override)
        elif owing_ids is not None:
            financial[pid] = pid not in owing_ids
        else:
            financial[pid] = None
        if p.trained_override is not None:
            trained[pid] = bool(p.trained_override)
        elif trained_ids is not None:
            trained[pid] = pid in trained_ids
        else:
            trained[pid] = None
    return financial, trained


async def rule_context(db: AsyncSession, club, fx, players=None):
    """The club's association rules judged for a fixture, with the fees and
    training answers resolved exactly as the board resolves them.

    The save path calls this rather than rebuilding the whole pool: it needs
    the same verdict on the same players, not the form scores and squad tiers
    that go with it.
    """
    if players is None:
        players = (await db.execute(
            select(Player).where(Player.organisation_id == club.id, Player.is_player.is_(True))
        )).scalars().all()
    owing_ids = await _owing_player_ids(db, club)
    trained_ids = await _trained_player_ids(db, club, fx.played_on or date.today())
    financial, trained = _flag_maps(players, owing_ids, trained_ids)
    return await selection_rules.evaluate(
        db, club, fx, players, financial=financial, trained=trained
    )


async def club_rule_context(db: AsyncSession, club, players=None):
    """The club's rules as they stand with no particular match in mind, for the
    roster and availability screens. Same fees/training resolution as the
    board, so a player reads the same on every screen."""
    if players is None:
        players = (await db.execute(
            select(Player).where(Player.organisation_id == club.id, Player.is_player.is_(True))
        )).scalars().all()
    owing_ids = await _owing_player_ids(db, club)
    trained_ids = await _trained_player_ids(db, club, date.today())
    financial, trained = _flag_maps(players, owing_ids, trained_ids)
    return await selection_rules.evaluate_club_wide(
        db, club, players, financial=financial, trained=trained
    )


def _compute_score(skill_positions: list[str] | None,
                   recent_bat: dict | None,
                   recent_bowl: dict | None,
                   season: dict | None) -> float:
    """Composite form score: 60% last-4 innings + 40% season-to-date, with the
    underlying stat chosen by role. Output is on the runs-per-innings scale."""
    skills = {s.upper() for s in (skill_positions or []) if s}

    bat_recent = 0.0
    if recent_bat and recent_bat.get("innings"):
        bat_recent = float(recent_bat["total_runs"] or 0) / recent_bat["innings"]
    bat_season = float(season["batting_average"]) if (season and season.get("batting_average") is not None) else 0.0
    bat_score = RECENT_FORM_WEIGHT * bat_recent + SEASON_FORM_WEIGHT * bat_season

    bowl_recent = 0.0
    if recent_bowl and recent_bowl.get("innings"):
        bowl_recent = (float(recent_bowl["total_wickets"] or 0) / recent_bowl["innings"]) * WICKET_RUN_EQUIV
    bowl_season = 0.0
    if season and season.get("wickets") and season.get("bowling_innings"):
        bowl_season = (float(season["wickets"]) / float(season["bowling_innings"])) * WICKET_RUN_EQUIV
    bowl_score = RECENT_FORM_WEIGHT * bowl_recent + SEASON_FORM_WEIGHT * bowl_season

    is_bowler_only = "BWL" in skills and not (skills & {"BAT", "WKT", "ALL"})
    if is_bowler_only:
        return bowl_score
    if "ALL" in skills or ("BWL" in skills and skills & {"BAT", "WKT"}):
        return (bat_score + bowl_score) / 2.0
    return bat_score


def _tier_for(fx_seq: int | None, sq_seq) -> int | None:
    """Tier 1 = same XI, 2 = one grade below (promotion), 3 = one grade above
    (drop-down). None = too far / unranked — excluded from autofill.

    ``sq_seq`` is the squad's XI number, or the set of them when the squad covers
    several teams (a 1st-and-2nd XI squad is tier 1 for either, and one below the
    2nd XI is the next squad's 3rd)."""
    if not fx_seq or not sq_seq:
        return None
    ranks = set(sq_seq) if isinstance(sq_seq, (set, frozenset, list, tuple)) else {sq_seq}
    ranks.discard(0)
    if fx_seq in ranks:
        return 1
    if fx_seq + 1 in ranks:
        return 2
    if fx_seq - 1 in ranks:
        return 3
    return None


def _pool_rank(open_seq: int | None, tier: int | None, drop_in: bool, squad_match: bool = False) -> int:
    """Where a player sorts on the board's default (Squad order).

    First everyone who says they are available and is named nowhere that day,
    from any squad, the highest squad first (``open_seq`` is their best squad's
    sequence, 1st XI = 1). Then, as before: the fixture's own squad (1000),
    players from the squad above named in no XI that day who have not said no
    (1001), the squad below (1002), the rest of the squad above (1003), everyone
    else (1099). The browser applies the same order (selectionMeta.poolRank)."""
    if open_seq is not None:
        return open_seq
    if squad_match:
        return 1000
    if tier == 1:
        return 1001
    if drop_in:
        return 1002
    if tier in (2, 3):
        return 1002 + tier
    return 1099


_AVAIL_RANK = {"AVAILABLE": 0, "MAYBE": 1, "NO_RESPONSE": 2, "UNAVAILABLE": 3}


def _is_half(days) -> bool:
    """Plainly available one weekend of a two-day game and plainly unavailable the
    other, either way round (lib/availability.halfStatus HALF_W1 / HALF_W2)."""
    if not days or len(days) < 2:
        return False
    a, b = days[0].get("status"), days[1].get("status")
    return (a, b) in (("AVAILABLE", "UNAVAILABLE"), ("UNAVAILABLE", "AVAILABLE"))


def pool_sort_key(e: dict) -> tuple:
    """The pool's default order: first the half-available players still open to
    pick (``half_open``: free one weekend of a two-day game, so the selector has to
    decide), then the rank bucket, then availability (half-available first, then
    Available, Maybe, no response, Unavailable), then form score, then name. The
    availability step is the same rule as lib/availability `availSortRank`, used by
    every screen that sorts on an answer; the browser mirrors this function in
    AdminSelection's `cmp` (selectionMeta.poolRank)."""
    return (
        not e.get("half_open"),
        _pool_rank(e["open_seq"], e["tier"], bool(e["drop_in_from"]), bool(e["squad_match"])),
        -1 if _is_half(e.get("availability_days")) else _AVAIL_RANK.get(e["availability"], 9),
        -(e["score"] or 0.0),
        (e["display_name"] or "").lower(),
    )


def _squad_order(teams: dict[str, tuple[str, int]]) -> dict[str, int]:
    """Each live squad's place in the club's hierarchy, 1 = highest.

    Ranked squads go by `sequence`; squads that share a sequence (every side
    named like "OD3 Gold" is guessed to the same unranked default) are told apart
    the way every squad list does it: by name with numbers read as numbers, so
    OD2 is above OD10. `teams` is {team_id: (name, sequence)}."""
    def key(item):
        tid, (name, seq) = item
        return (
            not (seq or 0) > 0, seq or 0,
            natural_key(name),
            tid,
        )
    return {tid: i + 1 for i, (tid, _) in enumerate(sorted(teams.items(), key=key))}


def _open_seq(
    squad_ranks: list[int], *, has_date: bool, picked_elsewhere: bool, in_lineup: bool,
    available: bool, eligible: bool,
) -> int | None:
    """The place of the player's highest squad (1 = top of the club) when they
    are an open pick for THIS fixture: marked available, in no XI and in no other
    side's draft that day, and eligible (right side of the gender wall, not
    inactive). None when they are not an open pick or we cannot say (no fixture
    date, no squad)."""
    if not has_date or not eligible or not available or picked_elsewhere or in_lineup:
        return None
    return min(squad_ranks) if squad_ranks else None


def _ordered_squads(names, active_teams: dict) -> list[str]:
    """A player's squad names, top squad first.

    ``squads[0]`` is the tag on the pool card, so it has to be the player's
    headline squad (lowest positive sequence, an unranked one last), not
    whichever name sorts first in the alphabet. Names are compared in the same
    case-insensitive way the squad lookup was built with.
    """
    rank = {}
    for nm, seq in active_teams.values():
        key = nm.lower()
        r = (0 if (seq or 0) > 0 else 1, seq or 0)
        if key not in rank or r < rank[key]:
            rank[key] = r
    return sorted(names, key=lambda n: (rank.get(n.lower(), (2, 0)), natural_key(n)))


def _drop_in_from(
    tier: int | None, above_name: str | None, *, has_date: bool, picked_elsewhere: bool,
    in_lineup: bool, available: bool, eligible: bool,
) -> str | None:
    """The name of the squad above, when this player is a natural pick for THIS
    fixture because that squad has not taken them: they are one grade up (tier
    3, never the fixture's own squad), named in no XI that day, and neither
    marked out nor barred, and in no other side's draft either. None when we cannot tell (no fixture date), which is
    silence rather than a guess."""
    if tier != 3 or not above_name or not has_date or not eligible:
        return None
    if picked_elsewhere or in_lineup or not available:
        return None
    return above_name


def _clash_blocks(this_seq: int | None, other_seqs: list[int | None]) -> bool:
    """Whether a same-date selection elsewhere blocks picking the player here.

    A higher grade (strictly lower team sequence — 1st XI = 1, 2nd XI = 2 …)
    takes precedence over a lower one, so a clash is *overridable* — the player
    can be called up — only when THIS fixture outranks every other XI they're
    named in. If our own rank is unknown, or any clashing XI is the same/a
    higher grade (or its rank is unknown), the pick stays blocked."""
    if not other_seqs:
        return False
    if not this_seq:
        return True
    return any((not s) or this_seq >= s for s in other_seqs)


async def _recent_batting_form(db: AsyncSession, org_id) -> dict[str, dict]:
    """Per-player last-N batting innings: {total_runs, innings, series}. Excludes
    DNB/absent so a no-show doesn't drag the average down. ``series`` is the
    per-innings runs ordered oldest→newest (so a sparkline reads left→right)."""
    rows = await db.execute(
        text(
            """
            WITH ranked AS (
                SELECT ba.player_id, COALESCE(ba.runs, 0) AS runs,
                       ROW_NUMBER() OVER (PARTITION BY ba.player_id ORDER BY g.played_at DESC NULLS LAST) AS rn
                FROM batting_innings ba
                JOIN games g ON ba.game_id = g.id
                JOIN players p ON ba.player_id = p.id
                WHERE p.organisation_id = :org
                  AND COALESCE(ba.did_not_bat, false) = false
                  AND (ba.dismissal_type IS NULL
                       OR LOWER(ba.dismissal_type) NOT IN ('absent', 'did not bat', 'dnb'))
                  AND g.played_at IS NOT NULL
            )
            SELECT player_id, SUM(runs)::float AS total_runs, COUNT(*)::int AS innings,
                   array_agg(runs ORDER BY rn DESC) AS series
            FROM ranked WHERE rn <= :n GROUP BY player_id
            """
        ),
        {"org": org_id, "n": RECENT_FORM_GAMES},
    )
    return {
        str(pid): {"total_runs": runs, "innings": inns, "series": [int(x) for x in (series or [])]}
        for pid, runs, inns, series in rows.fetchall()
    }


async def _recent_bowling_form(db: AsyncSession, org_id) -> dict[str, dict]:
    """Per-player last-N bowling spells: {total_wickets, innings, series}. ``series``
    is the per-spell wickets ordered oldest→newest."""
    rows = await db.execute(
        text(
            """
            WITH ranked AS (
                SELECT bs.player_id, COALESCE(bs.wickets, 0) AS wickets,
                       ROW_NUMBER() OVER (PARTITION BY bs.player_id ORDER BY g.played_at DESC NULLS LAST) AS rn
                FROM bowling_spells bs
                JOIN games g ON bs.game_id = g.id
                JOIN players p ON bs.player_id = p.id
                WHERE p.organisation_id = :org
                  AND g.played_at IS NOT NULL
            )
            SELECT player_id, SUM(wickets)::float AS total_wickets, COUNT(*)::int AS innings,
                   array_agg(wickets ORDER BY rn DESC) AS series
            FROM ranked WHERE rn <= :n GROUP BY player_id
            """
        ),
        {"org": org_id, "n": RECENT_FORM_GAMES},
    )
    return {
        str(pid): {"total_wickets": wkts, "innings": inns, "series": [int(x) for x in (series or [])]}
        for pid, wkts, inns, series in rows.fetchall()
    }


def _is_bowler_only(skills: set[str]) -> bool:
    return "BWL" in skills and not (skills & {"BAT", "WKT", "ALL"})


def _recent_level(skills: set[str], recent_bat: dict | None, recent_bowl: dict | None) -> tuple[float | None, bool]:
    """Recent-only composite on the runs-per-innings scale + whether a sample
    exists. Mirrors the role weighting in ``_compute_score`` but recent-only."""
    bat_inn = (recent_bat or {}).get("innings") or 0
    bowl_inn = (recent_bowl or {}).get("innings") or 0
    bat = (float(recent_bat["total_runs"]) / bat_inn) if bat_inn else None
    bowl = ((float(recent_bowl["total_wickets"]) / bowl_inn) * WICKET_RUN_EQUIV) if bowl_inn else None
    if _is_bowler_only(skills):
        return bowl, bowl is not None
    if "ALL" in skills or ("BWL" in skills and skills & {"BAT", "WKT"}):
        vals = [v for v in (bat, bowl) if v is not None]
        return (sum(vals) / len(vals) if vals else None), bool(vals)
    return bat, bat is not None


def _season_level(skills: set[str], season: dict | None) -> float | None:
    """Season baseline on the same runs-per-innings scale (for the form trend)."""
    if not season:
        return None
    bat = float(season["batting_average"]) if season.get("batting_average") is not None else None
    bowl = None
    if season.get("wickets") and season.get("bowling_innings"):
        bowl = (float(season["wickets"]) / float(season["bowling_innings"])) * WICKET_RUN_EQUIV
    if _is_bowler_only(skills):
        return bowl
    if "ALL" in skills or ("BWL" in skills and skills & {"BAT", "WKT"}):
        vals = [v for v in (bat, bowl) if v is not None]
        return sum(vals) / len(vals) if vals else None
    return bat


def _form_word(level: float | None, baseline: float | None, has_recent: bool) -> str | None:
    """A quiet form bucket blending the recent level with its trend vs the
    season baseline. None when there's no recent sample to judge from."""
    if not has_recent or level is None:
        return None
    rising = baseline is not None and level >= baseline + 8
    falling = baseline is not None and level <= baseline - 10
    if level >= 40:
        return "warm" if falling else "hot"
    if level >= 26:
        return "hot" if (rising and level >= 34) else "warm"
    if level >= 16:
        return "warm" if rising else "steady"
    if level >= 8:
        return "steady" if rising else "quiet"
    return "quiet" if rising else "cold"


def _recent_series(skills: set[str], recent_bat: dict | None, recent_bowl: dict | None) -> list[int]:
    """The role-appropriate last-4 series for the sparkline (bat runs for
    bat-led/all-rounders, spell wickets for bowler-only; bat as a fallback)."""
    if _is_bowler_only(skills):
        return list((recent_bowl or {}).get("series") or [])
    bat = list((recent_bat or {}).get("series") or [])
    return bat if bat else list((recent_bowl or {}).get("series") or [])


async def _latest_season_stats(db: AsyncSession, org_id) -> dict[str, dict]:
    """Per-player most-recent season's aggregate stats."""
    rows = await db.execute(
        text(
            """
            SELECT DISTINCT ON (pss.player_id)
                pss.player_id,
                pss.batting_average, pss.runs, pss.batting_innings,
                pss.wickets, pss.bowling_innings
            FROM player_season_stats pss
            JOIN seasons s ON pss.season_id = s.id
            JOIN players p ON pss.player_id = p.id
            -- Scope to this org's seasons. Without it, a dual-club player
            -- (shared CA participant GUID) could resolve their "latest season"
            -- form snapshot to another club's season (see migration 060).
            WHERE p.organisation_id = :org AND s.organisation_id = :org
            ORDER BY pss.player_id, s.year DESC NULLS LAST
            """
        ),
        {"org": org_id},
    )
    out: dict[str, dict] = {}
    for pid, bavg, runs, batt_inn, wkts, bowl_inn in rows.fetchall():
        out[str(pid)] = {
            "batting_average": bavg, "runs": runs, "batting_innings": batt_inn,
            "wickets": wkts, "bowling_innings": bowl_inn,
        }
    return out


def side_size(club, team=None) -> int:
    """Players in a side's XI (0 = no limit): the team's own number when it has
    one, else the club's default, else 11. A club runs 12-a-side seconds next
    to 11-a-side firsts, so this is judged per team, never once for the club."""
    own = getattr(team, "default_team_size", None) if team is not None else None
    if own is not None:
        return own
    club_size = getattr(club, "default_team_size", None)
    return club_size if club_size is not None else 11


# Whiteboard only: how many days inside the "Played within" edge a player is still sent,
# so a boundary-day or timezone difference between server and browser can never hide
# someone the screen would have shown.
POOL_TRIM_MARGIN_DAYS = 3


def pool_trim_cutoff(years, today: date | None = None) -> date | None:
    """The date before which a player's last game is far enough back that the
    screens' "Played within N years" window hides them, or None when the window
    does not trim (0 = any time, -1 = this season, nothing set).

    It sits POOL_TRIM_MARGIN_DAYS earlier than the window's own edge, so it only
    ever removes someone the browser would hide anyway."""
    try:
        n = int(years)
    except (TypeError, ValueError):
        return None
    if n < 1:
        return None
    today = today or date.today()
    try:
        edge = today.replace(year=today.year - n)
    except ValueError:  # 29 February, N years back is not a date
        edge = date(today.year - n, 3, 1)
    return edge - timedelta(days=POOL_TRIM_MARGIN_DAYS)


class PoolContext:
    """What `assemble_selection` reads that is the same for every fixture of a club.

    Built once by `build_pool_context`. These are the expensive reads (a scan of the club's
    whole history for each of last played, the squads, recent batting and bowling form and the
    latest season figures), so a screen that shows several teams at once builds this once and
    hands it to each fixture, instead of paying for it per team."""

    def __init__(self, **kw):
        self.__dict__.update(kw)
        self._trained: dict = {}

    async def trained_for(self, db, club, as_of):
        if as_of not in self._trained:
            self._trained[as_of] = await _trained_player_ids(db, club, as_of)
        return self._trained[as_of]


async def build_pool_context(db: AsyncSession, club) -> PoolContext:
    # Moved here unchanged from assemble_selection.
    months = club.dormancy_months if club.dormancy_months else DEFAULT_DORMANCY_MONTHS
    cutoff = months_ago(date.today(), months)

    # last_played per player (recency).
    last_played: dict[str, date] = {}
    lp_res = await db.execute(
        text(
            "SELECT ga.player_id, MAX(g.played_at) FROM game_appearances ga "
            "JOIN games g ON ga.game_id = g.id "
            "JOIN players p ON ga.player_id = p.id "
            "WHERE p.organisation_id = :org GROUP BY ga.player_id"
        ),
        {"org": club.id},
    )
    for pid, lp in lp_res.fetchall():
        last_played[str(pid)] = lp

    # The club's live squads. A squad the club switched off (teams.is_active
    # false) is hidden from the Squads board and the Teams list, so it must not
    # reach the pool either: its members' tier, gender wall, squad tag and the
    # Squad filter all read from here. Memberships to it are kept (switching
    # it back on restores them); they are just not read.
    team_res = await db.execute(
        text(
            "SELECT id, name, COALESCE(sequence, 0) FROM teams "
            "WHERE organisation_id = :org AND is_active IS NOT FALSE "
            "AND name IS NOT NULL AND name <> ''"
        ),
        {"org": club.id},
    )
    active_teams = {str(tid): (nm.strip(), seq) for tid, nm, seq in team_res.fetchall()}
    active_by_name = {nm.lower(): nm for nm, _ in active_teams.values()}

    # Squads: manual membership unioned with recent appearance team-names.
    squads: dict[str, set] = {}
    sq_res = await db.execute(
        text(
            "SELECT DISTINCT ga.player_id, ga.team_name FROM game_appearances ga "
            "JOIN games g ON ga.game_id = g.id "
            "JOIN players p ON ga.player_id = p.id "
            "WHERE p.organisation_id = :org AND ga.team_name IS NOT NULL "
            "AND ga.team_name <> '' AND g.played_at >= :cutoff"
        ),
        {"org": club.id, "cutoff": cutoff},
    )
    for pid, name in sq_res.fetchall():
        nm = name.strip()
        if active_teams:
            # A club that has built its squads sees only those. Every other
            # team name a scorecard ever carried (a sponsor spelling, an old
            # name, a side a player guested for) is history, not a squad, and
            # listed here it made one player look like they belonged to four.
            nm = active_by_name.get(nm.lower())
            if nm is None:
                continue
        squads.setdefault(str(pid), set()).add(nm)
    # A player's actual squad MEMBERSHIPS, by team id — team_members is
    # authoritative and a player can sit in several squads at once. This drives
    # the tier / gender wall / squad-match below: a fringe player genuinely in
    # the 2nd XI squad is an exact match when the 2nd XI is picked, and still a
    # drop-down for the 1st XI. (The `squads` set above is NAMES for display and
    # includes appearance history; this is ids for eligibility.)
    player_squad_ids: dict[str, set] = {}
    psid_res = await db.execute(
        text("SELECT player_id, team_id FROM team_members WHERE organisation_id = :org"),
        {"org": club.id},
    )
    for pid, tid in psid_res.fetchall():
        if str(tid) not in active_teams:
            continue
        player_squad_ids.setdefault(str(pid), set()).add(str(tid))
        squads.setdefault(str(pid), set()).add(active_teams[str(tid)][0])

    sq_sides = await squad_sides.load(db, club.id)
    pl_res = await db.execute(
        select(Player).where(Player.organisation_id == club.id, Player.is_player.is_(True))
    )
    players = pl_res.scalars().all()
    grade_categories = await org_grade_category_sets(db, club.id)

    # Per-squad-team metadata: sequence + women's-grade flag.
    squad_meta: dict[str, tuple] = {}
    sq_meta_res = await db.execute(
        select(Team.id, Team.sequence, Grade.fee_format, Team.short_name, Team.name, Grade.name)
        .select_from(Team)
        .outerjoin(Grade, Team.grade_id == Grade.id)
        .where(Team.organisation_id == club.id)
    )
    squad_label: dict[str, str] = {}
    for tid, seq, fee, short, nm, grade_nm in sq_meta_res.fetchall():
        if str(tid) not in active_teams:
            continue
        sq_info = sq_sides.squads.get(str(tid))
        women = grade_is_women(fee, grade_nm or nm, grade_categories)
        if sq_info is not None and sq_info.multi:
            # Judged by every team the squad covers, not only the first.
            women = any(grade_is_women(None, sd.grade_name, grade_categories) for sd in sq_info.sides) or women
        ranks = sq_info.ranks if sq_info is not None else frozenset()
        squad_meta[str(tid)] = ((min(ranks) if ranks else (seq or 0)), women, ranks or frozenset(([seq] if seq else [])))
        squad_label[str(tid)] = short or nm or ""

    squad_place = _squad_order(active_teams)

    # The two module-derived selection flags. Both can come back None — "we
    # can't tell" — in which case only a per-player override answers, which is
    # exactly the club that runs neither module ticking a box by hand.
    owing_ids = await _owing_player_ids(db, club)

    recent_bat = await _recent_batting_form(db, club.id)
    recent_bowl = await _recent_bowling_form(db, club.id)
    season_stats = await _latest_season_stats(db, club.id)

    autofill_cutoff = months_ago(date.today(), AUTOFILL_RECENCY_MONTHS)

    return PoolContext(
        months=months, cutoff=cutoff, last_played=last_played, active_teams=active_teams,
        active_by_name=active_by_name, squads=squads, player_squad_ids=player_squad_ids,
        sq_sides=sq_sides, players=players, grade_categories=grade_categories,
        squad_meta=squad_meta, squad_label=squad_label, squad_place=squad_place,
        owing_ids=owing_ids, recent_bat=recent_bat, recent_bowl=recent_bowl,
        season_stats=season_stats, autofill_cutoff=autofill_cutoff,
    )


async def assemble_selection(db: AsyncSession, club, fx, *, trim_years=None, ctx=None) -> dict:
    """A fixture's lineup + the pickable pool with per-date availability,
    recency, squad tier, gender wall and a composite form score per player.

    Identical to the data BetterSelect's selection board is built from.

    ``trim_years`` (the Selection Whiteboard only; everything else leaves it off and
    reads the whole pool, BetterIQ included) leaves out players whose last game is
    outside the club's "Played within" window. Kept whatever their last game: anyone
    in this side's XI or draft, and anyone in another side's XI or draft that day (a
    drag between teams needs them in both pools). What was left out is summarised in
    ``pool_trimmed`` so the screen's gender, squad and juniors controls read as they
    did with everyone in. A typed search asks again without it.
    """
    # Existing lineup for this fixture.
    lu_res = await db.execute(select(FixtureLineup).where(FixtureLineup.fixture_id == fx.id))
    lineup_rows = lu_res.scalars().all()
    lineup = {str(r.player_id): r for r in lineup_rows}

    # Everything below that does not depend on the fixture (who played when, the squads, the
    # players, the grade categories, the form figures, who owes) is read once, by
    # build_pool_context. A caller with several fixtures (the Whiteboard) passes the same `ctx`
    # to each, so those reads are not repeated per team. Without one it is built here, so every
    # other caller reads exactly what it always did.
    ctx = ctx or await build_pool_context(db, club)
    months, cutoff, last_played = ctx.months, ctx.cutoff, ctx.last_played
    active_teams = ctx.active_teams
    squads, player_squad_ids = ctx.squads, ctx.player_squad_ids
    sq_sides, players, grade_categories = ctx.sq_sides, ctx.players, ctx.grade_categories
    squad_meta, squad_label, squad_place = ctx.squad_meta, ctx.squad_label, ctx.squad_place
    owing_ids, recent_bat, recent_bowl, season_stats = ctx.owing_ids, ctx.recent_bat, ctx.recent_bowl, ctx.season_stats
    autofill_cutoff = ctx.autofill_cutoff
    # Nets attendance is read as at the fixture's date, so it is kept per date, not per club.
    trained_ids = await ctx.trained_for(db, club, fx.played_on or date.today())


    # Availability for each day this fixture is played on (explicit answer wins;
    # period fallback). A two-day game reads both days and the player's status is
    # the least favourable of them, so a player free in week 1 and away in week 2
    # is not offered as available. `avail_days` keeps each day for the card.
    avail: dict[str, str] = {}
    avail_reason: dict[str, str] = {}
    avail_days: dict[str, list[dict]] = {}
    days = fixture_days(fx.played_on, getattr(fx, "end_on", None))
    if days:
        per_day: dict[date, dict[str, str]] = {d: {} for d in days}
        av_res = await db.execute(
            text(
                "SELECT player_id, avail_date, status FROM player_availability "
                "WHERE organisation_id = :org AND avail_date = ANY(CAST(:ds AS date[]))"
            ),
            {"org": club.id, "ds": days},
        )
        for pid, d, status in av_res.fetchall():
            per_day[d][str(pid)] = status
        period_map = await resolve_period_statuses(db, club.id, days)
        for d in days:
            for pid, info in period_map.get(d.isoformat(), {}).items():
                if pid not in per_day[d]:
                    per_day[d][pid] = info["status"]
                    if info.get("reason"):
                        avail_reason.setdefault(pid, info["reason"])
        for pid in {p for m in per_day.values() for p in m}:
            statuses = [per_day[d].get(pid, "NO_RESPONSE") for d in days]
            avail[pid] = combine_status(statuses)
            if len(days) > 1:
                avail_days[pid] = [
                    {"date": d.isoformat(), "status": per_day[d].get(pid, "NO_RESPONSE")} for d in days
                ]

    # Players already selected for ANOTHER fixture on the same date (clash). We
    # also keep each clashing XI's team sequence so the pool can flag whether
    # THIS fixture outranks it (a higher grade can call the player up) or not.
    clash: dict[str, list] = {}
    clash_seqs: dict[str, list] = {}
    # Squads and the teams they cover: the other fixture's name and XI number below,
    # this fixture's further on.
    # Per clashing XI, the fixture id + this player's batting slot there, so the
    # board can cascade a bumped player down into a called-up player's vacated
    # slot in the lower team (see routers/selection save).
    clash_detail: dict[str, list] = {}
    # Same-date selections that do not clash in time: pickable, flagged only.
    also_in: dict[str, list] = {}
    if fx.played_on:
        cl_res = await db.execute(
            text(
                "SELECT fl.player_id, COALESCE(t.name, f.label, f.opponent_name) AS where_, t.sequence AS seq, "
                "fl.fixture_id AS fid, fl.batting_order AS bo, f.team_id AS tid, f.grade_id AS gid, f.side_key AS skey "
                "FROM fixture_lineups fl "
                "JOIN fixtures f ON fl.fixture_id = f.id "
                "LEFT JOIN teams t ON f.team_id = t.id "
                "WHERE fl.organisation_id = :org AND f.id <> :fid "
                "AND " + SHARES_A_DAY_SQL
            ),
            {"org": club.id, "fid": fx.id, "ds": days},
        )
        cl_rows = cl_res.fetchall()
        # A same-date selection that can be played alongside this game (back to
        # back, or junior against senior) is not a clash: the pick is allowed
        # and the card flags it. See services/selection_clash.py.
        playable = await selection_clash.compatible_fixtures(
            db, club.id, fx, {r[3] for r in cl_rows}
        )
        for pid, where_, seq, other_fid, bo, other_tid, other_gid, other_skey in cl_rows:
            # The other fixture's team, called what its squad calls it ("2nd XI")
            # and ranked by its own XI number, not its squad's.
            where_ = sq_sides.name(other_tid, other_gid, other_skey) if other_tid and sq_sides.name(other_tid, other_gid, other_skey) else where_
            seq = sq_sides.rank(other_tid, other_gid, other_skey) or seq
            verdict = playable.get(str(other_fid))
            if verdict:
                also_in.setdefault(str(pid), []).append({
                    "fixture_id": str(other_fid),
                    "team_name": where_ or "another fixture",
                    "start_time": verdict.get("start_time"),
                    "gap_minutes": verdict.get("gap_minutes"),
                    "tight": verdict.get("tight", False),
                    "reason": verdict.get("reason"),
                    "text": selection_clash.flag_text(where_ or "another fixture", verdict),
                })
                continue
            clash.setdefault(str(pid), []).append(where_ or "another fixture")
            clash_seqs.setdefault(str(pid), []).append(seq)
            clash_detail.setdefault(str(pid), []).append({
                "fixture_id": str(other_fid),
                "team_name": where_ or "another fixture",
                "seq": seq,
                "batting_order": bo,
            })

    # Players in ANOTHER fixture's unconfirmed draft that day. A draft is working
    # state, so it never blocks a pick (that is the confirmed XI's job above); it
    # only stops us calling someone "not picked" when another selector has
    # already put them in a side. Silent if there is no fixture date.
    in_other_draft: dict[str, list] = {}
    if fx.played_on:
        dr_res = await db.execute(
            text(
                "SELECT x.pid, COALESCE(t.short_name, t.name, f.label, f.opponent_name) "
                "FROM selection_drafts d "
                "JOIN fixtures f ON f.id = d.fixture_id "
                "LEFT JOIN teams t ON t.id = f.team_id "
                "CROSS JOIN LATERAL jsonb_array_elements_text("
                "  CASE WHEN jsonb_typeof(d.draft->'slots') = 'array' THEN d.draft->'slots' "
                "       ELSE '[]'::jsonb END) AS x(pid) "
                "WHERE d.organisation_id = :org AND " + SHARES_A_DAY_SQL + " AND f.id <> :fid "
                "AND x.pid IS NOT NULL"
            ),
            {"org": club.id, "fid": fx.id, "ds": days},
        )
        for pid_, where_ in dr_res.fetchall():
            names_ = in_other_draft.setdefault(str(pid_), [])
            if (where_ or "another fixture") not in names_:
                names_.append(where_ or "another fixture")


    # Fixture's team sequence + grade gender, for autofill tier + gender wall.
    # Also capture the team/grade display names + seniority so the selection
    # board can show (and switch between) which of our teams is being picked.
    fx_team_seq: int | None = None
    fx_team_name: str | None = None
    fx_team_obj = None
    # A squad can cover several teams (1st and 2nd XI in one pool): the fixture's
    # own team, its XI number and its name come from its grade within the squad.
    if fx.team_id:
        fx_team_obj = await db.get(Team, fx.team_id)
        if fx_team_obj:
            fx_team_name = fx_team_obj.short_name or fx_team_obj.name
            if (fx_team_obj.sequence or 0) > 0:
                fx_team_seq = fx_team_obj.sequence
    fx_team_seq = sq_sides.rank(fx.team_id, fx.grade_id, fx.side_key) or fx_team_seq
    fx_team_name = sq_sides.name(fx.team_id, fx.grade_id, fx.side_key) or fx_team_name
    fx_squad_name = sq_sides.squad_name(fx.team_id, fx.grade_id, fx.side_key)
    locked_by_name = None
    if fx.locked_at is not None and fx.locked_by:
        locked_by_name = (await db.execute(
            text("SELECT COALESCE(NULLIF(display_name, ''), NULLIF(TRIM(CONCAT(first_name, ' ', last_name)), ''), username) "
                 "FROM users WHERE id = :u"),
            {"u": fx.locked_by},
        )).scalar()
    fx_is_women = False
    fx_grade_name: str | None = None
    # Women's-ness is the BetterFees override OR what Manage Grades says the
    # grade is (its category), so a club that classified "Women's B Grade" there
    # gets the gender wall without also setting a fee format. A fixture with no
    # grade of its own reads the grade of its team.
    junior_squad: dict[str, bool] = {}   # squad name (lowercase) -> junior, filled as names are met

    def _is_junior(names, cache) -> bool:
        names = [n for n in names if n]
        if not names:
            return False
        for n in names:
            key = n.lower()
            if key not in cache:
                cache[key] = squad_sides.squad_is_junior(sq_sides, grade_categories, n)
        return all(cache[n.lower()] for n in names)
    fx_grade_id = fx.grade_id or (fx_team_obj.grade_id if fx_team_obj else None)
    if fx_grade_id:
        fx_grade_obj = await db.get(Grade, fx_grade_id)
        if fx_grade_obj:
            fx_is_women = grade_is_women(fx_grade_obj.fee_format, fx_grade_obj.name, grade_categories)
            fx_grade_name = fx_grade_obj.display_name_override or fx_grade_obj.name
    elif fx_team_obj:
        fx_is_women = grade_is_women(None, fx_team_obj.name, grade_categories)


    _fixture_team_id = str(fx.team_id) if fx.team_id else None

    financial_by_id, trained_by_id = _flag_maps(players, owing_ids, trained_ids)
    # "Registered for the season", where the club records it (Accounts screen).
    registered_by_id = await selection_rules.registered_for_fixture(db, club.id, fx)
    _cfg_month = selection_rules.club_config(club)["season_start_month"]
    _ref_day = fx.played_on or date.today()
    season_start = selection_rules.season_window(
        selection_rules.season_year_for(_ref_day, _cfg_month), _cfg_month)[0]

    # The club's own association rules, judged against this fixture. A club
    # that has written none gets an empty context and everything below reads
    # exactly as it did before rules existed.
    rules = await selection_rules.evaluate(
        db, club, fx, players, financial=financial_by_id, trained=trained_by_id
    )
    rule_cfg = selection_rules.club_config(club)
    # An age rule moves the age on the card to the date the COMPETITION counts
    # it on — a player is the same age all season under a 1 September cutoff,
    # and that is the number a selector is checking against the handbook. With
    # no age rule it stays today's age. The club's display setting still gates
    # it either way, server-side (services/player_age.visible_age).
    age_at = rules.age_as_at if any(r["kind"] == "age" for r in rules.rules) else None

    trim_edge = pool_trim_cutoff(trim_years)
    keep_always: set[str] = set()
    omitted = {"count": 0, "ids": [], "genders": set(), "squads": set(), "junior_ids": []}
    if trim_edge is not None:
        keep_always = set(lineup) | set(clash) | set(also_in) | set(in_other_draft)
        own = (await db.execute(
            text("SELECT draft FROM selection_drafts WHERE fixture_id = :fid AND organisation_id = :org"),
            {"fid": fx.id, "org": club.id},
        )).scalar()
        if isinstance(own, dict):
            keep_always.update(str(v) for v in (own.get("slots") or []) if v)
            keep_always.update(str(own[k]) for k in ("captain_id", "wicket_keeper_id") if own.get(k))
            for d in own.get("demotions") or []:
                if isinstance(d, dict):
                    keep_always.update(str(d[k]) for k in ("player_id", "callup_id") if d.get(k))

    pool = []
    for p in players:
        pid = str(p.id)
        lp = last_played.get(pid)
        if trim_edge is not None and lp is not None and pid not in keep_always:
            # The date the screen judges: the later of their last game and the day
            # the club cleared them as dormant (ui.jsx recencyOf).
            back = p.dormancy_cleared_on
            if (back if back and back > lp else lp) < trim_edge:
                omitted["count"] += 1
                if p.status != "inactive":
                    sq_names = _ordered_squads(squads.get(pid, ()), active_teams)
                    omitted["ids"].append(pid)
                    omitted["genders"].add(p.gender)
                    omitted["squads"].update(sq_names)
                    if _is_junior(squads.get(pid, ()), junior_squad):
                        omitted["junior_ids"].append(pid)
                continue
        dormant = dormancy.is_dormant(lp, p.dormancy_cleared_on, cutoff)
        manual_inactive = p.status == "inactive"
        sq_tid = str(p.squad_team_id) if p.squad_team_id else None
        if sq_tid and sq_tid not in active_teams:
            sq_tid = None  # their primary squad has been switched off
        # Every squad the player is in (team_members), with the derived primary
        # folded in for any legacy row that was never mirrored.
        my_squads = set(player_squad_ids.get(pid, set()))
        if sq_tid:
            my_squads.add(sq_tid)

        # They match this fixture's squad if they are literally in it. The tier
        # and gender wall are judged across ALL their squads, best fit for this
        # fixture — only squads whose grade women-ness matches the fixture can
        # supply a tier, so a men's-squad-only player gets none for a women's
        # fixture (gender_ok then False).
        squad_match = bool(_fixture_team_id and _fixture_team_id in my_squads)
        gender_squads = [s for s in my_squads if squad_meta.get(s, (0, False, frozenset()))[1] == fx_is_women]
        gender_ok = bool(gender_squads)
        # A player the club has recorded as male never fills a women's side,
        # whatever squad a mislinked team put them in.
        if fx_is_women and _is_male(p.gender):
            gender_ok = False
            gender_squads = []
        tier_squad: str | None = None
        if fx_team_seq:
            tier = None
            for s in gender_squads:
                t = _tier_for(fx_team_seq, squad_meta.get(s, (0, False, frozenset()))[2])
                if t is not None and (tier is None or t < tier):
                    tier, tier_squad = t, s
        else:
            tier = 1 if (squad_match and gender_ok) else None
        recent_ok = bool(lp) and lp >= autofill_cutoff
        # A player the squad above has not picked that day is the obvious first
        # call for the grade below, so say so (and sort them first).
        drop_in_from = _drop_in_from(
            tier, squad_label.get(tier_squad or ""),
            has_date=bool(fx.played_on),
            picked_elsewhere=bool(clash.get(pid) or also_in.get(pid) or in_other_draft.get(pid)),
            in_lineup=pid in lineup,
            available=avail.get(pid) != "UNAVAILABLE",
            eligible=gender_ok and not manual_inactive,
        )
        open_seq = _open_seq(
            [squad_place[s] for s in gender_squads if s in squad_place],
            has_date=bool(fx.played_on),
            picked_elsewhere=bool(clash.get(pid) or also_in.get(pid) or in_other_draft.get(pid)),
            in_lineup=pid in lineup,
            available=avail.get(pid) == "AVAILABLE",
            eligible=gender_ok and not manual_inactive,
        )
        # Free one weekend of a two-day game only: nearly a yes, and the selector has
        # to decide, so the pool leads with them. Same conditions as an open pick.
        half_open = bool(
            fx.played_on and gender_ok and not manual_inactive
            and pid not in lineup
            and not (clash.get(pid) or also_in.get(pid) or in_other_draft.get(pid))
            and _is_half(avail_days.get(pid))
        )
        rb, rw, ss = recent_bat.get(pid), recent_bowl.get(pid), season_stats.get(pid)
        score = _compute_score(p.skill_positions, rb, rw, ss)

        # Quiet form indicator: a last-4 sparkline series + a trend-aware word
        # (recent level vs season baseline). Frontend renders the bars + word;
        # if the series is empty it shows the word alone (or nothing if None).
        skills_set = {s.upper() for s in (p.skill_positions or []) if s}
        rlevel, has_recent = _recent_level(skills_set, rb, rw)
        form_word = _form_word(rlevel, _season_level(skills_set, ss), has_recent)
        recent_series = _recent_series(skills_set, rb, rw)

        financial = financial_by_id.get(pid)
        trained = trained_by_id.get(pid)

        # What the club's own rules say about this player for THIS fixture.
        # `rule_state` is the worst of them, which is what a filter and a card
        # border key on; the flags themselves carry the wording.
        rule_flags = rules.player_flags.get(pid, [])
        rule_notes = rules.player_notes.get(pid, [])
        rule_state = (
            "block" if any(f["severity"] == "block" for f in rule_flags)
            else "warn" if any(f["severity"] == "warn" for f in rule_flags)
            else "ok"
        )

        pool.append({
            "id": pid,
            "display_name": p.display_name,
            "player_role": p.player_role,
            "skill_positions": p.skill_positions or [],
            # A player marked inactive is not in a squad, whatever a legacy
            # team_members row or their old appearances still say. Eligibility
            # (tier, gender wall) is left as computed so BetterIQ still judges
            # a saved pick of them the way it always has.
            "squads": [] if manual_inactive else _ordered_squads(squads.get(pid, ()), active_teams),
            # Every squad this player is in is a junior side (Year 4, Under 13): the board hides them unless the
            # club shows juniors. A senior who also plays or coaches in a junior squad is not junior; a player
            # in no squad is not junior (nothing says so).
            "is_junior": _is_junior(squads.get(pid, ()), junior_squad),
            "squad_team_id": None if manual_inactive else sq_tid,
            "availability": avail.get(pid, "NO_RESPONSE"),
            "availability_reason": avail_reason.get(pid),
            # Two-day game only: [{date, status}] per day, in order. Absent for a
            # one-day game, where `availability` already says it all.
            "availability_days": avail_days.get(pid) or ([
                {"date": d.isoformat(), "status": "NO_RESPONSE"} for d in days
            ] if len(days) > 1 else None),
            "last_played": lp.isoformat() if lp else None,
            "photo_url": p.photo_url,
            "batting_hand": p.batting_hand,
            "bowling_action": p.bowling_action,
            "bowling_type": p.bowling_type,
            "is_opening_batsman": p.is_opening_batsman,
            "gender": p.gender,
            # Sent so the board can count an overseas cap filling up as the XI
            # is built — the one rule whose answer depends on who ELSE is in.
            # The server re-counts it on save; the browser's copy is for show.
            "is_overseas": p.is_overseas,
            # Age, never the date of birth, and None unless the club has
            # turned it on (and this player is inside whatever age it
            # restricted the display to) — see services/player_age.py. The
            # case it was built for is bowling workload: a selector needs to
            # know the quick they are about to bowl into the ground is 14.
            "age": player_age.visible_age(p.date_of_birth, club, as_of=age_at),
            "is_dormant": dormant and not manual_inactive,
            "dormancy_cleared_on": p.dormancy_cleared_on.isoformat() if p.dormancy_cleared_on else None,
            "is_inactive": manual_inactive,
            "is_current": not manual_inactive and not dormant,
            "selected": pid in lineup,
            "clash": clash.get(pid, []),
            "clash_detail": clash_detail.get(pid, []),
            "also_in": also_in.get(pid, []),
            "clash_blocks": _clash_blocks(fx_team_seq, clash_seqs.get(pid, [])),
            "squad_match": squad_match and not manual_inactive,
            "tier": tier,
            # Marked available, named in no XI or draft that day: the sequence of
            # their highest squad (999 = squad has no rank), else None. This is
            # what the default order puts first.
            "open_seq": open_seq,
            "half_open": half_open,
            # The squad above that has not picked this player today, or None.
            "drop_in_from": drop_in_from,
            # Other sides' UNCONFIRMED drafts that name this player that day.
            # A flag only: it never blocks a pick, the confirmed XIs do that.
            "in_draft_of": in_other_draft.get(pid, []),
            "gender_ok": gender_ok,
            "recent_ok": recent_ok,
            "score": round(score, 2),
            "form": form_word,
            "recent": recent_series,
            # True = paid up, False = owes the club money, None = unknown.
            # Deliberately NOT folded into autofill_eligible: whether an
            # unpaid player can be picked is a club's own call, and plenty
            # would rather see the flag and decide than have autofill quietly
            # leave someone out.
            # Withheld entirely when the club has switched the badge off,
            # rather than sent and drawn conditionally — the same call
            # player_age.visible_age makes about an age. A fees RULE is
            # unaffected: its verdict rides in rule_flags, which the club
            # asked for explicitly.
            "is_financial": financial if rule_cfg["show_fees"] else None,
            "registered": registered_by_id.get(pid),
            "financial_source": (
                "override" if p.is_financial_override is not None
                else "fees" if owing_ids is not None else None
            ),
            # True = at nets inside the last TRAINING_WINDOW_DAYS, False = not,
            # None = the club records no sessions so we cannot say.
            "trained_recently": trained if rule_cfg["show_training"] else None,
            "training_source": (
                "override" if p.trained_override is not None
                else "nets" if trained_ids is not None else None
            ),
            # The club's association rules. Empty for a club that has written
            # none, which is what keeps every screen unchanged until one is.
            "rule_flags": rule_flags,
            "rule_notes": rule_notes,
            "rule_state": rule_state,
            # A rule the club made blocking keeps auto-fill off that player:
            # auto-fill must not build a side the save would then refuse. A
            # warning is left alone — that is the club saying "tell me, don't
            # decide for me".
            "autofill_eligible": bool(
                tier in (1, 2, 3) and recent_ok and gender_ok and not manual_inactive
                and rule_state != "block"
            ),
        })

    pool.sort(key=pool_sort_key)

    return {
        "fixture": {
            "id": str(fx.id),
            "label": fx.label,
            "opponent_name": fx.opponent_name,
            "home_away": fx.home_away,
            "played_on": fx.played_on.isoformat() if fx.played_on else None,
            "end_on": fx.end_on.isoformat() if fx.end_on else None,
            "start_time": fx.start_time,
            "round": fx.round,
            "venue": fx.venue,
            "home_team": fx.home_team,
            "away_team": fx.away_team,
            "team_id": str(fx.team_id) if fx.team_id else None,
            "grade_id": str(fx.grade_id) if fx.grade_id else None,
            "team_name": fx_team_name,
            "grade_name": fx_grade_name,
            "team_sequence": fx_team_seq,
            "squad_name": fx_squad_name,
            "locked": fx.locked_at is not None,
            "locked_at": fx.locked_at.isoformat() if fx.locked_at else None,
            "locked_by": locked_by_name,
        },
        "lineup": [
            {
                "player_id": str(r.player_id),
                "batting_order": r.batting_order,
                "is_captain": r.is_captain,
                "is_wicket_keeper": r.is_wicket_keeper,
            }
            for r in sorted(lineup_rows, key=lambda r: (r.batting_order or 999))
        ],
        "pool": pool,
        # What the two flags above could actually be answered from, so the
        # board can label the filter honestly ("from BetterFees" vs "set by
        # hand") and hide a filter nothing can answer.
        "flags": {
            # A club that has switched a badge off reads as though it can't
            # answer: no badge, and no filter offered for it either. Same shape
            # the "we genuinely can't tell" case already takes, so no screen
            # needs a second branch for it.
            "financial": ("fees" if owing_ids is not None else None) if rule_cfg["show_fees"] else None,
            "training": ("nets" if trained_ids is not None else None) if rule_cfg["show_training"] else None,
            "show_fees": rule_cfg["show_fees"],
            # Where the club records who is registered this season, the board
            # offers a Registered filter; with no records there is nothing for
            # it to answer and it is not drawn.
            "registered": "fees" if registered_by_id else None,
            # First day of the season the fixture sits in, for "Played this season".
            "season_start": season_start.isoformat(),
            "show_training": rule_cfg["show_training"],
            "training_window_days": TRAINING_WINDOW_DAYS,
            # The club's own age rule, echoed so the filter can offer only
            # what it can answer and say what it covers. Under a limit, an
            # adult's `age` is null for the same reason a player with no
            # birthday recorded is — so "no age shown" is NOT the same
            # question as "no date of birth", and the board must not offer it
            # as though it were.
            "age": {
                "shown": bool(club.select_show_age),
                "under": player_age.clean_age_limit(club.select_show_age_under),
                # The date the age on the card is worked out on, when an age
                # rule moved it off today. The board says so rather than
                # leaving a selector to wonder which birthday it counted.
                "as_at": age_at.isoformat() if age_at else None,
                "as_at_label": (
                    selection_rules.age_basis_label(rules.age_basis) if age_at else None
                ),
            },
            # Whether the club has any rule at all bearing on this fixture.
            # A screen draws no rule filter, no rule badge and no compliance
            # line when this is false — a dead control is worse than none.
            "rules": rules.active,
        },
        # The club's association rules for THIS fixture. `team` is the subset
        # judged against the whole XI rather than one player (the overseas
        # cap), which the board re-counts live as the side is built and the
        # save path re-counts for real.
        "rules": {
            "active": rules.active,
            "applied": rules.rules,
            "team": rules.team_rules,
            "is_final": rules.is_final,
            "age_as_at": rules.age_as_at.isoformat() if rules.age_as_at else None,
            "age_basis_label": selection_rules.age_basis_label(rules.age_basis),
        },
        "dormancy_months": months,
        **({"pool_trimmed": {
            "years": int(trim_years),
            "count": omitted["count"],
            # The ones who would have been listed (not marked inactive): the board counts
            # them into "N of M" and its controls, so those read as they did with everyone in.
            "ids": omitted["ids"],
            "genders": sorted(g for g in omitted["genders"] if g),
            "squads": sorted(omitted["squads"]),
            "junior_ids": omitted["junior_ids"],
        }} if trim_edge is not None else {}),
        "default_team_size": side_size(club, fx_team_obj),
        "team_size_own": fx_team_obj.default_team_size if fx_team_obj is not None else None,
        "team_min": effective_min(fx_team_obj.min_team_size, side_size(club, fx_team_obj)) if fx_team_obj is not None else None,
    }


async def assemble_board(db: AsyncSession, club, fixtures, *, trim_years=None) -> dict:
    """Several fixtures' selections in one answer (the Selection Whiteboard: every team of a day).

    Each fixture is `assemble_selection` for that fixture, exactly: the club-wide reads are made
    once (`build_pool_context`) and shared, and the pool is sent once. A player appears once in
    `players`, as their record in the first fixture that lists them; every fixture lists its pool
    in `pool_order` and, per player, `pool_diff` holds only the keys whose value differs from that
    record (`_drop` names a key the fixture's record lacks). Putting `{**players[id], **pool_diff[id]}`
    back in `pool_order` gives the very list `assemble_selection` returns for that fixture."""
    ctx = await build_pool_context(db, club)
    players: dict[str, dict] = {}
    out = []
    for fx in fixtures:
        sel = await assemble_selection(db, club, fx, trim_years=trim_years, ctx=ctx)
        pool = sel.pop("pool")
        order: list[str] = []
        diffs: dict[str, dict] = {}
        for rec in pool:
            pid = rec["id"]
            order.append(pid)
            base = players.get(pid)
            if base is None:
                players[pid] = rec
                continue
            diff = {k: v for k, v in rec.items() if k not in base or base[k] != v}
            gone = [k for k in base if k not in rec]
            if gone:
                diff["_drop"] = gone
            if diff:
                diffs[pid] = diff
        sel["pool_order"] = order
        sel["pool_diff"] = diffs
        out.append(sel)
    return {"fixtures": out, "players": players}
