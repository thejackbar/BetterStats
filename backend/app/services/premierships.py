"""Premierships, written from scorecards.

A club that wins a grand final should not have to type the flag in. This reads
the club's own synced games, finds the grand finals its side won, and keeps one
Premiership honour per player who played in each, so the three places a
premiership appears (the player's Honours tab, the club's Premierships page and
the scorecard) are all fed by the one game.

What is stored, and what is not:

* The honour is a normal ``player_achievements`` row (category ``Premiership``,
  subcategory the grade, achievement ``Premiership``). Most of the app reads
  that table directly (yearbooks, website boards, player cards, StatLab), so a
  derived-on-read honour would have needed each of them changed; a real row
  works for all of them. ``auto_created`` marks the rows this module wrote,
  and ``linked_game_id`` points every premiership honour at its scorecard.
* A club's hand-typed work is never deleted or overwritten. The reconcile may
  add rows, may link a hand-typed row to the one grand final it matches, and
  may only REMOVE a row it wrote itself (``auto_created``). A row a person
  edits is flipped to ``auto_created = FALSE`` by the achievements router and
  is theirs from then on. A person who deletes an automatic honour leaves a
  ``premiership_auto_exclusions`` row, so it is not written back.
* With ``organisations.hide_juniors`` on, grand finals in junior grades are skipped, and any automatic
  honour already written for one is removed on the next reconcile (it is ours to remove).
* A player who asked to be removed (``players.privacy_hidden_at``) gets no automatic honour.
* Nothing is guessed. A grand final with no winner on the card (a draw, a
  no-result, a missing round name) writes nothing and is reported.
* A club can tag a match (``club_match_tags``, migration 389) from the admin Premierships screen or the
  match page, and the tag is read before the round name. ``grand_final``: the decider, whatever Cricket
  Australia calls the round ("Round 16", "Final Series"); it gives a flag when the card says the club
  won, or whatever the card says when the club also ticked ``won`` (a final washed out and won on the
  ladder). ``final`` and ``normal``: not the decider, so no flag even under a "Grand Final" round name.
  A person has said so, so nothing is guessed. Changing or removing a tag lets the reconcile take back
  the automatic honours (they are ours), and unlinks a hand-typed flag as for any game no longer a win.
* A hand-entered or imported game counts too, when somebody marked it as the grand final
  (``manual_games.is_grand_final``): the squad is the players its card records, and whether the
  club won is read by ``services/manual_premiership`` from the winner and result line the club
  typed. Its honours link to the manual game's id, so the scorecard page and the Premierships
  page work the same way.

``reconcile`` is idempotent and takes an advisory lock, so a sync finishing
while an admin presses the button cannot write a player twice.
"""
from __future__ import annotations

import json
import logging
import re
import uuid
from types import SimpleNamespace
from typing import Optional

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import Organisation, async_session_maker
from app.services import honours, junior_hiding, manual_premiership
from app.services.club_match import fixture_side
from app.services.grade_labels import grade_alias_map, grade_key, strip_sponsor_suffix

logger = logging.getLogger(__name__)

CATEGORY = honours.PREMIERSHIP_CATEGORY
ACHIEVEMENT = "Premiership"

# Cricket Australia names the decider "Grand Final". A few competitions
# (mostly T20 and one-day cups) call it just "Final". A semi, preliminary or
# qualifying final is a final but not the decider, and "Finals" in the plural
# is a round of several matches, so neither counts.
_GRAND_FINAL_RE = re.compile(r"\bgrand[\s\-]*final", re.I)
_NOT_THE_DECIDER_RE = re.compile(r"semi|prelim|qualif|elimin|minor", re.I)
_BARE_FINAL_RE = re.compile(r"^(the\s+)?final$", re.I)


def is_grand_final_round(round_name: Optional[str]) -> bool:
    name = (round_name or "").strip()
    if not name:
        return False
    if _GRAND_FINAL_RE.search(name):
        return not _NOT_THE_DECIDER_RE.search(name)
    return bool(_BARE_FINAL_RE.match(name))


def _norm(s: Optional[str]) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower())


# ── reading the grand finals the club won ─────────────────────────────────

async def _own_grade_names(db: AsyncSession, org_id) -> dict[str, str]:
    """{grade_key: display name} from the club's OWN grades, so a merged or
    sponsor-renamed grade reads the way the club's other honours spell it."""
    rows = (await db.execute(text("""
        SELECT gr.name FROM grades gr
        JOIN seasons s ON s.id = gr.season_id
        WHERE s.organisation_id = CAST(:org AS UUID)
        ORDER BY s.year DESC NULLS LAST
    """), {"org": str(org_id)})).scalars().all()
    out: dict[str, str] = {}
    for n in rows:
        out.setdefault(grade_key(n), strip_sponsor_suffix(n))
    return out


TAG_KINDS = ("normal", "final", "grand_final")


async def match_tags(db: AsyncSession, org_id) -> dict[str, dict]:
    """``{game_id: {"kind", "won"}}``: what the club says its tagged matches were (synced or manual ids)."""
    rows = (await db.execute(text(
        "SELECT game_id::text AS g, kind, won FROM club_match_tags WHERE organisation_id = CAST(:org AS UUID)"),
        {"org": str(org_id)})).mappings().all()
    return {r["g"]: {"kind": r["kind"], "won": bool(r["won"])} for r in rows}


def _tagged_deciders(tags: dict[str, dict]) -> list[uuid.UUID]:
    return [uuid.UUID(g) for g, t in tags.items() if t["kind"] == "grand_final"]


async def grand_final_wins(db: AsyncSession, club: Organisation) -> tuple[list[dict], list[dict]]:
    """``(wins, unresolved)``, from Cricket Australia's games and from the club's own marked ones.

    A win is a completed grand final one of the club's sides won, with the
    players who played for that side. ``unresolved`` is a grand final the club
    was in that nothing can be awarded for (the card names no winner, a hand-entered
    final cannot be read as a win or a loss): each carries a ``reason``, and an admin
    can add the honour by hand.
    """
    tags = await match_tags(db, club.id)
    wins, unresolved = await _synced_grand_final_wins(db, club, tags)
    m_wins, m_unresolved = await _manual_grand_final_wins(
        db, club, counted_synced={w["game_id"] for w in wins}, tags=tags)
    return wins + m_wins, unresolved + m_unresolved


async def _manual_grand_final_wins(db: AsyncSession, club: Organisation, counted_synced: set[str],
                                   tags: Optional[dict] = None) -> tuple[list[dict], list[dict]]:
    """The same answer for the games the club typed in or imported and marked as the grand final."""
    org_id = club.id
    rows = (await db.execute(text("""
        SELECT g.id, g.grade_id, g.played_at, g.home_team, g.away_team, g.opposition, g.winning_team,
               g.result, g.superseded_by_game_id,
               gr.name AS grade_name, s.id AS season_id, s.name AS season_name, s.year AS season_year
        FROM manual_games g
        JOIN seasons s ON s.id = g.season_id
        LEFT JOIN grades gr ON gr.id = g.grade_id
        WHERE g.organisation_id = CAST(:org AS UUID)
          AND (g.is_grand_final = TRUE OR g.id = ANY(CAST(:marked AS uuid[])))
        ORDER BY g.played_at NULLS LAST, g.id
    """), {"org": str(org_id), "marked": _tagged_deciders(tags or {})})).mappings().all()
    if not rows:
        return [], []

    own_names = await _own_grade_names(db, org_id)
    aliases = await grade_alias_map(db, org_id)
    hiding = await junior_hiding.resolve(db, org_id, with_players=False)
    hidden_grades = {str(g) for g in hiding.grade_ids} if hiding.active else set()

    candidates: list[dict] = []
    unresolved: list[dict] = []
    for r in rows:
        if r["grade_id"] is not None and str(r["grade_id"]) in hidden_grades:
            continue
        # An imported match that IS a Cricket Australia game is counted from that game when it is
        # itself a counted grand final, never from both (one match, one premiership).
        if r["superseded_by_game_id"] is not None and str(r["superseded_by_game_id"]) in counted_synced:
            continue
        tag = (tags or {}).get(str(r["id"]))
        if tag and tag["kind"] != "grand_final":
            continue   # the club says it was not the decider
        game = SimpleNamespace(**dict(r))
        if tag and tag["won"]:
            # The club said it won this grand final: that is the answer.
            outcome, reason = manual_premiership.WON, None
        else:
            outcome, reason = manual_premiership.manual_outcome(game, club)
        ours, theirs = _manual_sides(game, club)
        base = {
            "game_id": str(r["id"]), "played_at": r["played_at"],
            "grade_name": r["grade_name"], "opponent": theirs, "our_team": ours,
            "round_name": "Grand Final",
        }
        if outcome == manual_premiership.LOST:
            continue
        if outcome is None:
            unresolved.append({**base, "reason": reason})
            continue
        if r["grade_id"] is None or not (r["grade_name"] or "").strip():
            # The honour is filed under a grade, and a typed-in game may have none: say so.
            unresolved.append({**base, "reason": "the game has no grade, so the flag has no team to name"})
            continue
        key = grade_key(r["grade_name"])
        key = aliases.get(key, key)
        display = own_names.get(key) or strip_sponsor_suffix(r["grade_name"])
        label = honours.season_label(r["season_name"])
        candidates.append({
            **base,
            "grade_key": key,
            "team": display,
            "year": honours.year_of(label, r["season_year"]),
            "season_label": label,
            # The club's own season, so the honour holds the season's id like one recorded by hand.
            "season_value": str(r["season_id"]),
        })
    if not candidates:
        return [], unresolved

    squads = await manual_premiership.squad(db, [c["game_id"] for c in candidates], org_id)
    wins = []
    for c in candidates:
        c["players"] = squads.get(c["game_id"], [])
        wins.append(c)
    return wins, unresolved


def _manual_sides(game, club) -> tuple[str, str]:
    from app.routers.games import _manual_side_names
    return _manual_side_names(game, club)


async def _synced_grand_final_wins(db: AsyncSession, club: Organisation,
                                   tags: Optional[dict] = None) -> tuple[list[dict], list[dict]]:
    """``(wins, unresolved)`` for Cricket Australia's synced games. The club's tag says which is the decider
    where it tagged one (``club_match_tags``); otherwise the round name does."""
    tags = tags or {}
    org_id = club.id
    rows = (await db.execute(text("""
        SELECT g.id, g.grade_id, g.played_at, g.home_team, g.away_team, g.home_org_id, g.away_org_id,
               g.winning_team, g.round_name, g.status, g.ca_called_off,
               gr.name AS grade_name,
               s.id AS season_id, s.name AS season_name, s.year AS season_year,
               s.organisation_id AS season_org
        FROM games g
        JOIN grades gr ON gr.id = g.grade_id
        JOIN seasons s ON s.id = gr.season_id
        WHERE ((g.is_final = TRUE AND g.round_name IS NOT NULL) OR g.id = ANY(CAST(:marked AS uuid[])))
          AND (g.home_org_id = CAST(:org AS UUID) OR g.away_org_id = CAST(:org AS UUID))
    """), {"org": str(org_id), "marked": _tagged_deciders(tags)})).mappings().all()

    own_names = await _own_grade_names(db, org_id)
    aliases = await grade_alias_map(db, org_id)
    # A club that hides its junior programme from the public site gets no honours written for it:
    # a premiership names every child in the side, and the Premierships page is public.
    hiding = await junior_hiding.resolve(db, org_id, with_players=False)
    hidden_grades = {str(g) for g in hiding.grade_ids} if hiding.active else set()

    candidates: list[dict] = []
    unresolved: list[dict] = []
    for r in rows:
        tag = tags.get(str(r["id"]))
        if tag and tag["kind"] != "grand_final":
            continue   # the club says it was not the decider, whatever the round is called
        is_marked = bool(tag)              # tagged as the grand final
        forced = is_marked and tag["won"]  # and the club says it won it
        if not is_marked and not is_grand_final_round(r["round_name"]):
            continue
        if r["grade_id"] is not None and str(r["grade_id"]) in hidden_grades:
            continue
        # A final washed out and won on the ladder is still the club's flag, when the club says it won.
        if not forced and ((r["status"] or "COMPLETED").upper() != "COMPLETED" or r["ca_called_off"]):
            if is_marked:
                unresolved.append({"game_id": str(r["id"]), "played_at": r["played_at"],
                                   "grade_name": r["grade_name"], "opponent": None, "our_team": None,
                                   "round_name": r["round_name"] or "Grand Final",
                                   "reason": "Cricket Australia does not list it as completed. Tick 'we won' "
                                             "if the club took the flag"})
            continue
        mark_base = {"game_id": str(r["id"]), "played_at": r["played_at"], "grade_name": r["grade_name"],
                     "opponent": None, "our_team": None, "round_name": r["round_name"] or "Grand Final"}
        # Both sides the club's own (an in-house final) has two candidate
        # squads and nothing here to choose between them: left to a person.
        if r["home_org_id"] and r["away_org_id"] and r["home_org_id"] == r["away_org_id"]:
            if is_marked:
                unresolved.append({**mark_base, "reason": "both sides are the club's own, so add the flag by hand"})
            continue
        side = fixture_side(club, r["home_team"], r["away_team"], r["home_org_id"], r["away_org_id"])
        if side is None:
            if is_marked:
                unresolved.append({**mark_base, "reason": "the club's side cannot be told apart on that match"})
            continue
        ours = r["home_team"] if side == "home" else r["away_team"]
        theirs = r["away_team"] if side == "home" else r["home_team"]
        won = _norm(r["winning_team"])
        base = {
            "game_id": str(r["id"]), "played_at": r["played_at"],
            "grade_name": r["grade_name"], "opponent": theirs, "our_team": ours,
            "round_name": r["round_name"] or "Grand Final",
            "marked": is_marked,
        }
        if not forced and (not won or won != _norm(ours)):
            if not won:
                unresolved.append({**base, "reason": "no winner on the card"
                                   + (". Tick 'we won' if the club took the flag" if is_marked else "")})
            continue
        key = grade_key(r["grade_name"])
        key = aliases.get(key, key)
        display = own_names.get(key) or strip_sponsor_suffix(r["grade_name"])
        own_season = r["season_org"] == org_id
        label = honours.season_label(r["season_name"])
        candidates.append({
            **base,
            "grade_key": key,
            "team": display,
            "year": honours.year_of(label, r["season_year"]),
            "season_label": label,
            # An honour recorded from the Awards screen holds the season's id;
            # a season that belongs to another club (a shared fixture) is not
            # one this club can point at, so it is written as its label.
            "season_value": str(r["season_id"]) if own_season else label,
        })

    if not candidates:
        return [], unresolved

    ids = [uuid.UUID(c["game_id"]) for c in candidates]
    app = (await db.execute(text("""
        SELECT a.game_id, a.player_id, a.team_name,
               -- v_game_roles: a captain the club typed wins over the card's flag.
               EXISTS (SELECT 1 FROM v_game_roles vr WHERE vr.game_id = a.game_id
                       AND vr.player_id = a.player_id AND vr.is_captain) AS is_captain,
               COALESCE(p.display_name_override, p.name) AS name
        FROM game_appearances a
        JOIN players p ON p.id = a.player_id
        WHERE a.game_id = ANY(:ids)
          AND p.organisation_id = CAST(:org AS UUID)
          AND p.privacy_hidden_at IS NULL
          AND COALESCE(a.is_reserve, FALSE) = FALSE
    """), {"ids": ids, "org": str(org_id)})).mappings().all()
    by_game: dict[str, list[dict]] = {}
    for a in app:
        by_game.setdefault(str(a["game_id"]), []).append(dict(a))

    wins = []
    for c in candidates:
        mine = by_game.get(c["game_id"], [])
        # team_name is the side a player was named for. Keep that side's
        # players; if the column does not carry our side's name at all, every
        # non-reserve player of ours in the game is the squad.
        named = [a for a in mine if _norm(a["team_name"]) == _norm(c["our_team"])]
        squad = named or mine
        c["players"] = [{
            "player_id": str(a["player_id"]), "name": a["name"],
            "is_captain": bool(a["is_captain"]),
        } for a in squad]
        wins.append(c)
    return wins, unresolved


# ── reconcile ─────────────────────────────────────────────────────────────

async def _existing_rows(db: AsyncSession, org_id) -> list[dict]:
    res = await db.execute(text(f"""
        SELECT pa.id, pa.player_id::text AS player_id, pa.player_name,
               COALESCE(s.name, pa.season) AS season_name, s.year AS season_year,
               pa.subcategory, pa.achievement, pa.detail,
               pa.linked_game_id::text AS linked_game_id, pa.auto_created
        FROM player_achievements pa
        {honours._SEASON_JOIN}
        WHERE pa.org_id = :org AND pa.category = :cat
    """), {"org": str(org_id), "cat": CATEGORY})
    return [dict(r) for r in res.mappings().all()]


def _person(player_id: Optional[str], name: Optional[str]) -> str:
    return honours._person_key(player_id, name)


_FLAG_SUFFIX_RE = re.compile(r"[\s\-\u2013\u2014:]*premierships?$", re.I)


def _label_key(achievement: Optional[str]) -> str:
    """The grade or competition a typed flag names in its AWARD, lowercased: "2nd Grade One Day
    Premiership" -> "2nd grade one day". Applecross types a flag against the team ("1st XI") and names the
    competition in the award, so the subcategory alone says nothing about the grade Cricket Australia calls it."""
    return grade_key(_FLAG_SUFFIX_RE.sub("", (achievement or "").strip()))


def _words_prefix(a: str, b: str) -> bool:
    """a is b, or one is the other followed by more words ("2nd grade" / "2nd grade one day")."""
    if not a or not b:
        return False
    return a == b or a.startswith(b + " ") or b.startswith(a + " ")


async def plan(db: AsyncSession, club: Organisation) -> dict:
    """What reconcile would do, as data. Reads only.

    Matching is per PERSON and season YEAR, never by grade name alone, because clubs type a flag in more than
    one way: against the grade ("F Grade"), or against the team ("1st XI") with the competition in the award
    ("2nd Grade One Day Premiership"). For one person and year:

      * a hand-typed flag whose subcategory or award names the won grade is that win (linked, never doubled);
      * otherwise, when the person has at least as many typed flags that year as won grand finals, the typed
        flags ARE those wins: nothing is added, and an automatic honour already written for one is removed
        (``supersede``), because ours is the duplicate; a 1:1 pair is linked;
      * when they have fewer typed flags than wins and none matches, nothing is guessed (``ambiguous``);
      * with no typed flag that year the win earns the automatic honour.
    """
    org_id = club.id
    wins, unresolved = await grand_final_wins(db, club)
    aliases = await grade_alias_map(db, org_id)
    existing = await _existing_rows(db, org_id)
    excluded = {(str(g), str(p)) for g, p in (await db.execute(text(
        "SELECT game_id, player_id FROM premiership_auto_exclusions WHERE org_id = CAST(:org AS UUID)"
    ), {"org": str(org_id)})).all()}

    def fold(key: str) -> str:
        return aliases.get(key, key)

    desired: dict[tuple[str, str], dict] = {}
    for w in wins:
        for p in w["players"]:
            desired[(w["game_id"], p["player_id"])] = {"win": w, "player": p}

    out = {"create": [], "link": [], "update_detail": [], "delete": [], "supersede": [], "unlink": [],
           "covered": 0, "ambiguous": 0, "unresolved": unresolved, "wins": len(wins)}

    flag_rows = [r for r in existing if honours.is_premiership_award(r["achievement"])]

    # A typed row that names a person but carries no player id is that person by name (the same fallback the
    # profile and the website use), so a link written to it holds on the next run instead of being undone.
    won_games = {w["game_id"] for w in wins}
    by_game_name: dict[tuple[str, str], str] = {}
    for (g, pid), d in desired.items():
        by_game_name[(g, _norm(d["player"]["name"]))] = pid

    # 1. Rows that already point at a game: keep what still holds, drop or unlink what does not.
    typed_linked: set[tuple[str, str]] = set()
    auto_row_for: dict[tuple[str, str], int] = {}
    for r in flag_rows:
        g = r["linked_game_id"]
        if not g:
            continue
        pid = r["player_id"] or by_game_name.get((g, _norm(r["player_name"])))
        d = desired.get((g, pid)) if pid else None
        if d is None:
            if r["auto_created"]:
                out["delete"].append(r["id"])      # ours, and no longer true
            elif g not in won_games:
                out["unlink"].append(r["id"])      # theirs: only let go of it when the game is no longer a win
            # (a person added to the card by hand who is not on the scorecard stays on it)
            continue
        if r["auto_created"]:
            auto_row_for.setdefault((g, pid), r["id"])
            want = "Captain" if d["player"]["is_captain"] else None
            if (r["detail"] or None) != want:
                out["update_detail"].append({"id": r["id"], "detail": want})
        else:
            typed_linked.add((g, pid))

    # 2. Typed, unlinked flags by person and year (a row with no player id is keyed by name).
    typed_open: dict[tuple, list[dict]] = {}
    for r in flag_rows:
        if r["linked_game_id"] or r["auto_created"]:
            continue
        year = honours.year_of(honours.season_label(r["season_name"]), r["season_year"])
        typed_open.setdefault((_person(r["player_id"], r["player_name"]), year), []).append(r)

    def rows_for(pid: str, name: str, year) -> list[dict]:
        return typed_open.get((_person(pid, name), year)) or typed_open.get((_person(None, name), year)) or []

    def row_matches(r: dict, w: dict) -> bool:
        return (_words_prefix(fold(grade_key(r["subcategory"])), w["grade_key"])
                or _words_prefix(fold(_label_key(r["achievement"])), w["grade_key"]))

    by_person: dict[tuple, list[tuple[str, str]]] = {}
    for (g, pid), d in desired.items():
        by_person.setdefault((pid, d["win"]["year"]), []).append((g, pid))

    def cover(item: tuple[str, str], row: Optional[dict]) -> None:
        """This win is the club's typed flag: our row for it goes, the typed one takes the link."""
        if item in auto_row_for:
            out["supersede"].append(auto_row_for[item])
        if row is not None:
            out["link"].append({"id": row["id"], "game_id": item[0]})

    for (pid, year), items in by_person.items():
        name = desired[items[0]]["player"]["name"]
        open_items = []
        for it in items:
            if it in typed_linked:
                cover(it, None)      # a typed row already points here; any automatic twin goes
            else:
                open_items.append(it)
        if not open_items:
            continue
        rows = list(rows_for(pid, name, year))
        if not rows:
            for it in open_items:
                if it in auto_row_for or it in excluded:
                    continue
                d = desired[it]
                out["create"].append({
                    "game_id": it[0], "player_id": pid, "player_name": d["player"]["name"],
                    "season": d["win"]["season_value"], "subcategory": d["win"]["team"],
                    "detail": "Captain" if d["player"]["is_captain"] else None,
                    "season_label": d["win"]["season_label"],
                })
            continue

        # a) a typed flag that names exactly this win's grade, and only this one.
        left = []
        for it in open_items:
            w = desired[it]["win"]
            hits = [r for r in rows if row_matches(r, w)]
            rivals = [o for o in open_items if o != it and hits and row_matches(hits[0], desired[o]["win"])]
            if len(hits) == 1 and not rivals:
                cover(it, hits[0])
                rows.remove(hits[0])
            else:
                left.append(it)
        if not left:
            continue
        # b) what is left: typed flags at least as many as wins are those wins.
        if len(rows) >= len(left):
            only = len(rows) == 1 and len(left) == 1
            for it in left:
                cover(it, rows[0] if only else None)
            if not only:
                out["covered"] += len(left)
        else:
            out["ambiguous"] += len(left)
    return out


async def reconcile(db: AsyncSession, org_id, apply: bool = True) -> dict:
    """Bring a club's premiership honours in line with its grand-final wins.

    Commits when ``apply``. Returns counts plus the ``plan``'s lists.
    """
    club = (await db.execute(select(Organisation).where(Organisation.id == org_id))).scalar_one_or_none()
    if club is None:
        return {"error": "club not found"}
    if apply:
        got = (await db.execute(text("SELECT pg_try_advisory_xact_lock(hashtext(:k))"),
                                {"k": f"premierships:{org_id}"})).scalar()
        if not got:
            return {"skipped": "another run is in progress"}

    p = await plan(db, club)
    report = {k: (len(v) if isinstance(v, list) else v) for k, v in p.items() if k != "unresolved"}
    report["unresolved"] = p["unresolved"]
    report["applied"] = bool(apply)
    report["preview"] = {
        "create": p["create"][:200],
        "delete": p["delete"][:200],
        "supersede": p["supersede"][:200],
    }
    if not apply:
        return report

    org = str(org_id)
    for c in p["create"]:
        await db.execute(text("""
            INSERT INTO player_achievements
                (org_id, player_id, player_name, season, category, subcategory,
                 achievement, detail, linked_game_id, auto_created)
            SELECT CAST(:org AS UUID), CAST(:pid AS UUID), :name, :season, :cat, :sub,
                   :ach, :detail, CAST(:gid AS UUID), TRUE
            WHERE NOT EXISTS (
                SELECT 1 FROM player_achievements x
                WHERE x.org_id = CAST(:org AS UUID) AND x.player_id = CAST(:pid AS UUID)
                  AND x.linked_game_id = CAST(:gid AS UUID) AND x.category = :cat)
        """), {"org": org, "pid": c["player_id"], "name": c["player_name"], "season": c["season"],
               "cat": CATEGORY, "sub": c["subcategory"], "ach": ACHIEVEMENT,
               "detail": c["detail"], "gid": c["game_id"]})
    for l in p["link"]:
        await db.execute(text(
            "UPDATE player_achievements SET linked_game_id = CAST(:g AS UUID) "
            "WHERE id = :id AND org_id = CAST(:org AS UUID) AND linked_game_id IS NULL"),
            {"g": l["game_id"], "id": l["id"], "org": org})
    for u in p["update_detail"]:
        await db.execute(text(
            "UPDATE player_achievements SET detail = :d "
            "WHERE id = :id AND org_id = CAST(:org AS UUID) AND auto_created = TRUE"),
            {"d": u["detail"], "id": u["id"], "org": org})
    # A card that suddenly loses most of what it holds is a damaged read (a club's sides
    # cleared, a half-finished rebuild), not a hundred corrections: remove nothing then.
    auto_total = (await db.execute(text(
        "SELECT COUNT(*) FROM player_achievements "
        "WHERE org_id = CAST(:org AS UUID) AND auto_created = TRUE"), {"org": org})).scalar() or 0
    if p["delete"] and len(p["delete"]) > max(5, auto_total // 2):
        report["delete_blocked"] = len(p["delete"])
        p["delete"] = []
    if p["delete"]:
        # Only what this module wrote: the predicate is the guarantee.
        await db.execute(text(
            "DELETE FROM player_achievements WHERE id = ANY(:ids) "
            "AND org_id = CAST(:org AS UUID) AND auto_created = TRUE"),
            {"ids": p["delete"], "org": org})
    if p["supersede"]:
        # Our row replaced by a typed one that says the same thing. Not part of the mass-removal guard: it is
        # not a damaged read, it is the same honour once. The predicate still limits it to rows we wrote.
        await db.execute(text(
            "DELETE FROM player_achievements WHERE id = ANY(:ids) "
            "AND org_id = CAST(:org AS UUID) AND auto_created = TRUE"),
            {"ids": p["supersede"], "org": org})
    if p["unlink"]:
        await db.execute(text(
            "UPDATE player_achievements SET linked_game_id = NULL "
            "WHERE id = ANY(:ids) AND org_id = CAST(:org AS UUID) AND auto_created = FALSE"),
            {"ids": p["unlink"], "org": org})
    await db.commit()
    return report


class MarkError(ValueError):
    """A premiers mark this club cannot set. The message is shown to the admin."""


async def _club_game(db: AsyncSession, club: Organisation, game_id) -> Optional[dict]:
    """The match, when it is one of this club's (synced: either side; typed in: the club's own)."""
    from app.services.club_grades import club_game_sql
    row = (await db.execute(text(f"""
        SELECT g.id::text AS id, g.source FROM v_effective_games g
         WHERE g.id = CAST(:g AS UUID) AND {club_game_sql('g', 'org')}"""),
        {"g": str(game_id), "org": str(club.id)})).mappings().first()
    return dict(row) if row else None


async def set_tag(db: AsyncSession, club: Organisation, game_id, kind: Optional[str], won: bool = False,
                  user=None) -> dict:
    """Tag a match as a normal game, a final or the grand final (``kind`` None takes the tag off), then
    reconcile so the honours follow. ``won`` only means something on a grand final.

    Returns ``tag_state``. Writes an audit row. Commits.
    """
    game = await _club_game(db, club, game_id)
    if game is None:
        raise MarkError("That match is not one of this club's. Check the link is for a game your club played "
                        "and that it has synced.")
    if kind is not None and kind not in TAG_KINDS:
        raise MarkError("Choose a normal game, a final or the grand final.")
    gid = str(game_id)
    before = (await match_tags(db, club.id)).get(gid)
    await db.execute(text(
        "DELETE FROM club_match_tags WHERE organisation_id = CAST(:o AS UUID) AND game_id = CAST(:g AS UUID)"),
        {"o": str(club.id), "g": gid})
    if kind is not None:
        await db.execute(text("""
            INSERT INTO club_match_tags (organisation_id, game_id, kind, won, tagged_by)
            VALUES (CAST(:o AS UUID), CAST(:g AS UUID), :k, :w, CAST(:u AS UUID))"""),
            {"o": str(club.id), "g": gid, "k": kind, "w": bool(won and kind == "grand_final"),
             "u": str(user.id) if user is not None else None})
    label = {"normal": "a normal game", "final": "a final", "grand_final": "the grand final"}
    summary = (f"Match tagged as {label[kind]}" + (" won by the club" if won and kind == "grand_final" else "")
               if kind else "Match tag taken off")
    name = (getattr(user, "display_name", None) or getattr(user, "username", None)) if user is not None else None
    await db.execute(text("""
        INSERT INTO audit_events (organisation_id, user_id, user_name, via, area, action, fixture_id, summary, detail)
        VALUES (CAST(:o AS UUID), CAST(:u AS UUID), :un, 'admin', 'awards', 'match_tag', CAST(:g AS UUID), :s,
                CAST(:d AS JSONB))"""),
        {"o": str(club.id), "u": str(user.id) if user is not None else None, "un": name, "g": gid,
         "s": summary, "d": json.dumps({"before": before, "after": {"kind": kind, "won": bool(won)} if kind else None})})
    report = await reconcile(db, club.id, apply=True)
    await db.commit()
    return {**await tag_state(db, club, gid), "skipped": report.get("skipped")}


async def tag_state(db: AsyncSession, club: Organisation, game_id, _wins=None) -> dict:
    """How the club tagged this match, how many premiership honours link to it, and why a grand final
    tag gives none."""
    gid = str(game_id)
    tag = (await match_tags(db, club.id)).get(gid)
    players = (await db.execute(text("""
        SELECT COUNT(DISTINCT COALESCE(player_id::text, player_name)) FROM player_achievements
         WHERE org_id = CAST(:o AS UUID) AND linked_game_id = CAST(:g AS UUID) AND category = :cat"""),
        {"o": str(club.id), "g": gid, "cat": CATEGORY})).scalar() or 0
    reason = None
    via_ca = False
    if tag and tag["kind"] == "grand_final" and not players:
        # A scorebook card linked to a Cricket Australia game is counted from that game ("one match,
        # one premiership"), so the honours link to the game's id, not the card's. Say so, never
        # "the card shows the other side won" for a win that is already recorded.
        twin = (await db.execute(text(
            "SELECT superseded_by_game_id::text FROM manual_games "
            "WHERE id = CAST(:g AS UUID) AND organisation_id = CAST(:o AS UUID)"),
            {"o": str(club.id), "g": gid})).scalar()
        if twin:
            players = (await db.execute(text("""
                SELECT COUNT(DISTINCT COALESCE(player_id::text, player_name)) FROM player_achievements
                 WHERE org_id = CAST(:o AS UUID) AND linked_game_id = CAST(:g AS UUID) AND category = :cat"""),
                {"o": str(club.id), "g": twin, "cat": CATEGORY})).scalar() or 0
            via_ca = bool(players)
    if tag and tag["kind"] == "grand_final" and not players:
        wins, unresolved = _wins if _wins is not None else await grand_final_wins(db, club)
        reason = next((u["reason"] for u in unresolved if u["game_id"] == gid), None)
        if reason is None:
            reason = ("the card shows the other side won" if not any(w["game_id"] == gid for w in wins)
                      else "nobody of the club's is on the team sheet for that match yet")
    return {"game_id": gid, "kind": tag["kind"] if tag else None, "won": bool(tag and tag["won"]),
            "players": int(players), "reason": reason, "via_cricket_australia": via_ca}


async def tagged_matches(db: AsyncSession, club: Organisation) -> list[dict]:
    """Every match the club tagged, newest first, with its one-line story and what it gives."""
    tags = await match_tags(db, club.id)
    if not tags:
        return []
    cards = await game_cards(db, club, list(tags))
    found = await grand_final_wins(db, club)
    extra = {r["id"]: dict(r) for r in (await db.execute(text("""
        SELECT g.id::text AS id, gr.name AS grade_name, g.played_at FROM v_effective_games g
          LEFT JOIN grades gr ON gr.id = g.grade_id WHERE g.id = ANY(CAST(:ids AS uuid[]))"""),
        {"ids": [uuid.UUID(g) for g in tags]})).mappings().all()}
    out = []
    for gid in tags:
        st = await tag_state(db, club, gid, _wins=found)
        card = cards.get(gid) or {}
        out.append({**st, "played_at": card.get("played_at") or (
                        extra.get(gid, {}).get("played_at").isoformat() if extra.get(gid, {}).get("played_at") else None),
                    "opponent": card.get("opponent"), "round_name": card.get("round_name"),
                    "grade_name": extra.get(gid, {}).get("grade_name")})
    out.sort(key=lambda r: r.get("played_at") or "", reverse=True)
    return out


async def maybe_reconcile(org_id) -> dict:
    """After a sync: reconcile on its own session. Never raises, because a
    premiership failure must not read as a sync failure."""
    try:
        async with async_session_maker() as db:
            has_any = (await db.execute(text("""
                SELECT 1 FROM games g
                WHERE g.is_final = TRUE AND g.round_name IS NOT NULL
                  AND (g.home_org_id = CAST(:org AS UUID) OR g.away_org_id = CAST(:org AS UUID))
                UNION ALL
                SELECT 1 FROM manual_games
                WHERE organisation_id = CAST(:org AS UUID) AND is_grand_final = TRUE
                UNION ALL
                SELECT 1 FROM club_match_tags WHERE organisation_id = CAST(:org AS UUID)
                UNION ALL
                SELECT 1 FROM player_achievements
                WHERE org_id = CAST(:org AS UUID) AND auto_created = TRUE LIMIT 1
            """), {"org": str(org_id)})).first()
            if not has_any:
                return {"ran": False, "reason": "no finals"}
            report = await reconcile(db, org_id, apply=True)
            return {"ran": True, **{k: v for k, v in report.items() if k not in ("preview", "unresolved")}}
    except Exception as e:
        logger.warning("Premierships reconcile failed for %s: %s", org_id, e)
        return {"ran": False, "reason": "error"}


async def exclude_auto_honour(db: AsyncSession, org_id, achievement_id: int) -> None:
    """Called before an automatic honour is deleted: remember that a person
    removed it, so the next reconcile does not write it back."""
    await db.execute(text("""
        INSERT INTO premiership_auto_exclusions (org_id, game_id, player_id)
        SELECT org_id, linked_game_id, player_id FROM player_achievements
        WHERE id = :id AND org_id = CAST(:org AS UUID) AND auto_created = TRUE
          AND linked_game_id IS NOT NULL AND player_id IS NOT NULL AND category = :cat
        ON CONFLICT DO NOTHING
    """), {"id": achievement_id, "org": str(org_id), "cat": CATEGORY})


async def game_premiership_info(db: AsyncSession, game_id) -> list[dict]:
    """Which clubs recorded a premiership off this game, for the scorecard banner."""
    rows = (await db.execute(text("""
        SELECT pa.org_id::text AS org_id, o.slug, o.name AS club_name,
               MIN(pa.subcategory) AS team,
               MIN(COALESCE(s.name, pa.season)) AS season,
               COUNT(DISTINCT COALESCE(pa.player_id::text, pa.player_name)) AS players
        FROM player_achievements pa
        JOIN organisations o ON o.id = pa.org_id
        {season_join}
        WHERE pa.linked_game_id = CAST(:g AS UUID) AND pa.category = :cat
        GROUP BY pa.org_id, o.slug, o.name
    """.replace("{season_join}", honours._SEASON_JOIN)), {"g": str(game_id), "cat": CATEGORY})).mappings().all()
    return [dict(r) for r in rows]


async def achievement_game_links(db: AsyncSession, org_id) -> dict:
    """``{player_achievements.id: game_id}`` for a club's premiership rows that point at a scorecard."""
    rows = (await db.execute(text(
        "SELECT id, linked_game_id::text FROM player_achievements "
        "WHERE org_id = CAST(:org AS UUID) AND category = :cat AND linked_game_id IS NOT NULL"
    ), {"org": str(org_id), "cat": CATEGORY})).all()
    return {r[0]: r[1] for r in rows}


async def game_cards(db: AsyncSession, club: Organisation, game_ids: list[str]) -> dict[str, dict]:
    """The one-line story of each grand final, as the club saw it: date, opponent, round."""
    if not game_ids:
        return {}
    uuids = [uuid.UUID(g) for g in game_ids]
    rows = (await db.execute(text("""
        SELECT id::text AS id, played_at, home_team, away_team, home_org_id, away_org_id, round_name
        FROM games WHERE id = ANY(:ids)
    """), {"ids": uuids})).mappings().all()
    out = {}
    # Games the club typed in or imported: the same one-line story, from the club's own record.
    manual = (await db.execute(text("""
        SELECT id::text AS id, played_at, home_team, away_team, opposition, winning_team, result
        FROM manual_games WHERE id = ANY(:ids) AND organisation_id = CAST(:org AS UUID)
    """), {"ids": uuids, "org": str(club.id)})).mappings().all()
    for m in manual:
        _ours, theirs = _manual_sides(SimpleNamespace(**dict(m)), club)
        out[m["id"]] = {"id": m["id"], "played_at": m["played_at"].isoformat() if m["played_at"] else None,
                        "opponent": theirs, "round_name": "Grand Final"}
    for r in rows:
        side = fixture_side(club, r["home_team"], r["away_team"], r["home_org_id"], r["away_org_id"])
        theirs = None
        if side:
            theirs = r["away_team"] if side == "home" else r["home_team"]
        out[r["id"]] = {"id": r["id"], "played_at": r["played_at"].isoformat() if r["played_at"] else None,
                        "opponent": theirs, "round_name": r["round_name"]}
    return out


# ── the squad editor ──────────────────────────────────────────────────────

# What an admin can mark on a card. A 12th or 13th man did not play, so the role row alone puts them on the
# card; Player of the Match is only for somebody already in the squad.
SQUAD_ROLES = {"player of the match": "Player of the Match", "12th man": "12th Man", "13th man": "13th Man"}
NON_PLAYING_ROLES = {"12th Man", "13th Man"}


class SquadEditError(ValueError):
    """Something an admin asked for that this card cannot do. The message is shown to them."""


async def edit_squad(db: AsyncSession, club: Organisation, *, game_id, action: str, player_id,
                     role: Optional[str] = None, on: bool = True, user_id=None) -> dict:
    """Change who is on one premiership card (a grand final the club won) and what each person did.

    Every change is a row in ``player_achievements`` linked to the game, so the card, the profile, the
    yearbook and the website all read it the way they read anything else. Role rows are the club's own
    (``auto_created`` stays FALSE), so a later sync never removes them. Commits.

    action ``role``    mark or unmark a role on a player already on the card
           ``add``     put a player on the card: with a 12th/13th Man role they did not play; with no role
                       they played and the sheet missed them
           ``remove``  take a player off: their automatic honour is remembered as removed so the next sync
                       does not write it back, and any roles go with it
    """
    org = str(club.id)
    gid, pid = str(game_id), str(player_id)
    flag = None
    for r in (await db.execute(text("""
        SELECT id, season, subcategory, achievement, auto_created FROM player_achievements
        WHERE org_id = CAST(:org AS UUID) AND linked_game_id = CAST(:g AS UUID) AND category = :cat
        ORDER BY auto_created DESC, id"""), {"org": org, "g": gid, "cat": CATEGORY})).mappings().all():
        if honours.is_premiership_award(r["achievement"]):
            flag = r
            break
    if flag is None:
        raise SquadEditError("This game is not one of the club's premiership cards.")
    player = (await db.execute(text(
        "SELECT COALESCE(display_name_override, name) AS name, organisation_id FROM players WHERE id = CAST(:p AS UUID)"
    ), {"p": pid})).mappings().first()
    if player is None or str(player["organisation_id"]) != org:
        raise SquadEditError("That player is not on this club's roster.")

    mine = (await db.execute(text("""
        SELECT id, achievement, auto_created FROM player_achievements
        WHERE org_id = CAST(:org AS UUID) AND linked_game_id = CAST(:g AS UUID) AND category = :cat
          AND player_id = CAST(:p AS UUID)"""), {"org": org, "g": gid, "cat": CATEGORY, "p": pid})).mappings().all()
    has_flag = any(honours.is_premiership_award(r["achievement"]) for r in mine)
    role_name = SQUAD_ROLES.get((role or "").strip().lower()) if role else None
    if role and role_name is None:
        raise SquadEditError("Choose Player of the Match, 12th Man or 13th Man.")

    async def put(achievement: str) -> None:
        await db.execute(text("""
            INSERT INTO player_achievements (org_id, player_id, player_name, season, category, subcategory,
                                             achievement, linked_game_id, auto_created)
            SELECT CAST(:org AS UUID), CAST(:p AS UUID), :name, :season, :cat, :sub, :ach, CAST(:g AS UUID), FALSE
            WHERE NOT EXISTS (SELECT 1 FROM player_achievements x
                              WHERE x.org_id = CAST(:org AS UUID) AND x.player_id = CAST(:p AS UUID)
                                AND x.linked_game_id = CAST(:g AS UUID) AND x.category = :cat
                                AND lower(x.achievement) = lower(:ach))"""),
                         {"org": org, "p": pid, "name": player["name"], "season": flag["season"], "cat": CATEGORY,
                          "sub": flag["subcategory"], "ach": achievement, "g": gid})

    if action == "role":
        if role_name is None:
            raise SquadEditError("Choose a role.")
        in_squad = bool(mine)
        if on:
            if role_name not in NON_PLAYING_ROLES and not has_flag:
                raise SquadEditError("Player of the Match goes to somebody who played: add them to the squad first.")
            if not in_squad and role_name not in NON_PLAYING_ROLES:
                raise SquadEditError("That player is not on this card.")
            await put(role_name)
        else:
            await db.execute(text("""
                DELETE FROM player_achievements
                WHERE org_id = CAST(:org AS UUID) AND linked_game_id = CAST(:g AS UUID) AND category = :cat
                  AND player_id = CAST(:p AS UUID) AND lower(achievement) = lower(:ach)"""),
                             {"org": org, "g": gid, "cat": CATEGORY, "p": pid, "ach": role_name})
    elif action == "add":
        if role_name in NON_PLAYING_ROLES:
            await put(role_name)
        else:
            if has_flag:
                raise SquadEditError("That player is already on this card.")
            await put(ACHIEVEMENT)
            if role_name:
                await put(role_name)
    elif action == "remove":
        if not mine:
            raise SquadEditError("That player is not on this card.")
        if any(r["auto_created"] for r in mine):
            await db.execute(text("""
                INSERT INTO premiership_auto_exclusions (org_id, game_id, player_id)
                VALUES (CAST(:org AS UUID), CAST(:g AS UUID), CAST(:p AS UUID)) ON CONFLICT DO NOTHING"""),
                             {"org": org, "g": gid, "p": pid})
        await db.execute(text("""
            DELETE FROM player_achievements
            WHERE org_id = CAST(:org AS UUID) AND linked_game_id = CAST(:g AS UUID) AND category = :cat
              AND player_id = CAST(:p AS UUID)"""), {"org": org, "g": gid, "cat": CATEGORY, "p": pid})
    else:
        raise SquadEditError("Unknown change.")

    # 12th Man and 13th Man did not play: the match comes off their games played as well
    # (services/game_exclusions.py, source "premiers"). Read from what the card holds after the change,
    # so taking 12th Man off a player who is still 13th Man keeps the match off. Never stops the honour.
    games_played = None
    if role_name in NON_PLAYING_ROLES or action == "remove":
        from app.services import game_exclusions as gx
        try:
            left = [r for (r,) in (await db.execute(text("""
                SELECT achievement FROM player_achievements
                WHERE org_id = CAST(:org AS UUID) AND linked_game_id = CAST(:g AS UUID) AND category = :cat
                  AND player_id = CAST(:p AS UUID)"""), {"org": org, "g": gid, "cat": CATEGORY, "p": pid})).all()
                    if r in NON_PLAYING_ROLES]
            if left:
                games_played = await gx.premiers_role_set(db, org, user_id, gid, pid, sorted(left)[0])
            else:
                games_played = await gx.premiers_role_cleared(db, org, user_id, gid, pid)
        except Exception:
            logger.exception("premiership squad: games played link failed for %s in %s", pid, gid)
            games_played = {"changed": False, "message": "The honour was saved, but games played could not be updated."}
    await db.commit()
    return {"ok": True, "games_played": games_played}
