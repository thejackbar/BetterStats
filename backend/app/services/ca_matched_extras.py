"""Mark the extras Cricket Australia leaves out of a player's games, where CA's own grade total agrees.

WHY
---
A player named past the XI (a 12th or 13th man, a substitute fielder who took a catch) is counted by us
as a game played, and CA's season totals usually leave the game out. Tristram Fletcher (Applecross) read
318 against Play Cricket's 315. The automatic 12th-man rule (`reserve_players._judge`) missed all three:
two were substitute fielders with a catch, and in the third the team sheet put him 3rd of 13 although
he was off a 12-name batting card. Finding them by hand took a scorecard read per candidate game.

HOW
---
Two pieces of evidence, both required:

1. CA's per-grade total for the player and season (`player_season_grade_stats.matches`, written by every
   sync) is BELOW the games we hold for them in that grade. That says how many games are extra, and in
   which grade: for a long career that is one or two games, not a season's worth.
2. CA's scorecard for the candidate game shows the player as an extra (`reserve_players.extra_shape`):
   a fielding-only line beyond the XI, off a full batting card, or Did Not Bat past 11.

A candidate is a game of that grade where the player has no batting or bowling line of their own, was
not already taken off (reserve, called off, or a mark), and the club has not kept it ("Games to check",
Keep as played). Only those games' cards are read, one paced request each, bounded by `max_cards`.

When the shapes found in a grade are no more than its gap, each is marked through the club's own
`game_exclusions.mark` with source `ca_matched`, reason from the shape (`sub_fielder` keeps the catch),
and a note naming the CA total it was matched to. Each mark writes the same audit row as one made by
hand, so the Audit tab can undo it, and a club that takes one off keeps it as played for good
(`game_exclusions.unmark` records the dismissal). More shapes than the gap, or a gap with none, is left
for a person: `suggestions` shows it on Games to check.

`plan` reads and decides, `apply` writes. Neither commits. A sync calls `run_for_seasons` for the seasons
it has just synced, and `app.scripts.mark_ca_matched_extras` covers history (dry run by default).
"""
from __future__ import annotations

import asyncio
import logging
from collections import defaultdict
from typing import Awaitable, Callable, Optional

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.services import game_exclusions as gx
from app.services import reserve_players as rp
from app.services.club_grades import club_game_sql
from app.services.game_exclusion_ddl import SUB_FIELDER
from app.services.game_status import appearance_counts_as_match, not_played_game_sql

logger = logging.getLogger(__name__)

SOURCE = "ca_matched"
CHUNK = 100                 # players per query: a bound array this size is pushed into the views
SYNC_MAX_CARDS = 20         # most scorecards one sync run may read for this

# A grade's outcome in `plan`.
CONFIRMED = "CONFIRMED"     # the shapes found are no more than CA's gap: each is marked
AMBIGUOUS = "AMBIGUOUS"     # more shapes than the gap: a person picks
UNEXPLAINED = "UNEXPLAINED"  # a gap and no shape: something else (a person looks)
NOT_READ = "NOT_READ"       # the card allowance ran out before this grade was read

CardFetcher = Callable[[str], Awaitable[Optional[dict]]]


def reason_for(shape: dict) -> str:
    if shape["code"] == rp.SUB_FIELDER_EXTRA:
        return SUB_FIELDER
    return "thirteenth_man" if (shape.get("position") or 0) > 12 else "twelfth_man"


async def grade_gaps(db: AsyncSession, org_id, season_ids: Optional[list] = None,
                     player_ids: Optional[list] = None) -> list[dict]:
    """Per player and CA grade where we hold more games than CA's grade total: the gap and its candidates.

    Grades are keyed by CA's raw grade id (`grades.grassroots_id`), so a fixture filed under the other
    club's grade row (a game belongs to no club) still meets this club's CA total for that grade.
    `season_ids`, when given, limits the read to grades of those seasons (by year and name, the way a
    shared fixture's season is matched). Read in chunks of players, each a bound array the views take.
    """
    org = str(org_id)
    if player_ids is None:
        player_ids = [r[0] for r in (await db.execute(text(
            "SELECT DISTINCT psgs.player_id::text FROM player_season_grade_stats psgs "
            "JOIN players p ON p.id = psgs.player_id AND p.organisation_id = CAST(:org AS UUID) "
            "WHERE (CAST(:sids AS uuid[]) IS NULL OR psgs.season_id = ANY(CAST(:sids AS uuid[])))"),
            {"org": org, "sids": [str(s) for s in season_ids] if season_ids else None})).all()]
    out: list[dict] = []
    seasons_filter = """
              AND (CAST(:sids AS uuid[]) IS NULL OR EXISTS (
                   SELECT 1 FROM seasons ws WHERE ws.id = ANY(CAST(:sids AS uuid[]))
                      AND ws.year = se.year AND ws.name = se.name))"""
    for i in range(0, len(player_ids), CHUNK):
        chunk = [str(p) for p in player_ids[i:i + CHUNK]]
        params = {"org": org, "pids": chunk, "sids": [str(s) for s in season_ids] if season_ids else None}
        ca = {}
        for r in (await db.execute(text("""
            SELECT psgs.player_id::text AS pid, COALESCE(gg.grassroots_id, gg.id::text) AS gkey,
                   SUM(COALESCE(psgs.matches, 0))::int AS ca
              FROM player_season_grade_stats psgs
              JOIN grades gg ON gg.id = psgs.grade_id
             WHERE psgs.player_id = ANY(CAST(:pids AS uuid[]))
               AND (CAST(:sids AS uuid[]) IS NULL OR psgs.season_id = ANY(CAST(:sids AS uuid[])))
             GROUP BY 1, 2"""), params)).all():
            ca[(r.pid, r.gkey)] = int(r.ca)
        if not ca:
            continue
        rows = (await db.execute(text(f"""
            WITH bat AS (
                SELECT DISTINCT player_id, game_id FROM v_effective_batting_innings
                 WHERE player_id = ANY(CAST(:pids AS uuid[])) AND NOT COALESCE(did_not_bat, FALSE)),
            bowl AS (
                SELECT DISTINCT player_id, game_id FROM v_effective_bowling_spells
                 WHERE player_id = ANY(CAST(:pids AS uuid[]))),
            fld AS (
                SELECT DISTINCT player_id, game_id FROM v_effective_fielding_stats
                 WHERE player_id = ANY(CAST(:pids AS uuid[])) AND NOT sub_only),
            held AS (
                SELECT player_id, game_id FROM bat
                UNION SELECT player_id, game_id FROM bowl
                UNION SELECT player_id, game_id FROM fld
                UNION SELECT ga.player_id, ga.game_id FROM game_appearances ga
                 WHERE ga.player_id = ANY(CAST(:pids AS uuid[])) AND {appearance_counts_as_match('ga')}
            )
            SELECT h.player_id::text AS pid, h.game_id::text AS game_id,
                   COALESCE(gr.grassroots_id, gr.id::text) AS gkey, gr.name AS grade_name,
                   se.name AS season_name, g.played_at,
                   (b.game_id IS NOT NULL OR w.game_id IS NOT NULL) AS bat_bowl,
                   (f.game_id IS NOT NULL) AS fielded,
                   COALESCE(pl.grassroots_id, pl.id::text) AS raw_guid,
                   COALESCE(pl.display_name_override, pl.name) AS player_name,
                   gm.home_team, gm.away_team,
                   EXISTS (SELECT 1 FROM game_appearances ga2 WHERE ga2.game_id = h.game_id
                              AND ga2.player_id = h.player_id) AS named,
                   EXISTS (SELECT 1 FROM game_exclusions x WHERE x.game_id = h.game_id
                              AND x.player_id = h.player_id) AS marked,
                   {not_played_game_sql('gm')} AS called_off
              FROM held h
              JOIN v_effective_games g ON g.id = h.game_id AND g.source = 'api'
              JOIN games gm ON gm.id = h.game_id
              JOIN grades gr ON gr.id = g.grade_id
              JOIN seasons se ON se.id = g.season_id
              JOIN players pl ON pl.id = h.player_id AND pl.organisation_id = CAST(:org AS UUID)
              LEFT JOIN bat b ON b.player_id = h.player_id AND b.game_id = h.game_id
              LEFT JOIN bowl w ON w.player_id = h.player_id AND w.game_id = h.game_id
              LEFT JOIN fld f ON f.player_id = h.player_id AND f.game_id = h.game_id
             WHERE {club_game_sql('g', 'org')}{seasons_filter}"""), params)).mappings().all()
        groups: dict[tuple, dict] = {}
        for r in rows:
            key = (r["pid"], r["gkey"])
            if key not in ca:
                continue        # CA holds no total for this grade: nothing to compare with
            grp = groups.setdefault(key, {
                "player_id": r["pid"], "player_name": r["player_name"], "raw_guid": r["raw_guid"],
                "grade_key": r["gkey"], "grade_name": r["grade_name"], "season_name": r["season_name"],
                "held": 0, "ca": ca[key], "candidates": []})
            grp["held"] += 1
            # `held` is exactly what counts today (a called-off game only where they recorded something,
            # a marked game only while its mark is not in force), so the gap is ours against CA's.
            if not r["bat_bowl"] and r["named"] and not r["marked"] and not r["called_off"]:
                grp["candidates"].append({
                    "game_id": r["game_id"], "played_at": r["played_at"], "fielded": bool(r["fielded"]),
                    "home_team": r["home_team"], "away_team": r["away_team"]})
        if not groups:
            continue
        kept = {(str(d.player_id), str(d.game_id)) for d in (await db.execute(text("""
            SELECT player_id, game_id FROM game_check_dismissals
             WHERE organisation_id = CAST(:org AS UUID) AND player_id = ANY(CAST(:pids AS uuid[]))"""),
            {"org": org, "pids": chunk})).all()}
        for grp in groups.values():
            grp["gap"] = grp["held"] - grp["ca"]
            if grp["gap"] <= 0:
                continue
            grp["candidates"] = [c for c in grp["candidates"] if (grp["player_id"], c["game_id"]) not in kept]
            grp["candidates"].sort(key=lambda c: str(c["played_at"]))
            out.append(grp)
    out.sort(key=lambda g: (g["player_name"] or "", g["season_name"] or "", g["grade_name"] or ""))
    return out


async def _merged_guids(db: AsyncSession, player_ids: list[str]) -> dict[str, set[str]]:
    """Ids merged into each player (not undone): a card keeps the id the person had on the day."""
    if not player_ids or not (await db.execute(text("SELECT to_regclass('public.merge_logs') IS NOT NULL"))).scalar():
        return {}
    out: dict[str, set[str]] = defaultdict(set)
    for keep, removed in (await db.execute(text("""
        SELECT keep_player_id::text, removed_player_id::text FROM merge_logs
         WHERE keep_player_id = ANY(CAST(:ids AS uuid[])) AND undone_at IS NULL"""), {"ids": player_ids})).all():
        out[keep].add(str(removed).lower())
    return out


async def plan(db: AsyncSession, org_id, fetch_card: CardFetcher, *, season_ids: Optional[list] = None,
               player_ids: Optional[list] = None, max_cards: int = 200, pace: float = 0.5) -> dict:
    """Read and decide; write nothing. Returns {"grades": [...], "cards_read": n}.

    Each grade carries `outcome` and, per candidate, `shape` (from `reserve_players.extra_shape`), and
    `to_mark` lists the games to mark with their reason. A card is read once per game across grades.
    """
    gaps = await grade_gaps(db, org_id, season_ids=season_ids, player_ids=player_ids)
    merged = await _merged_guids(db, sorted({g["player_id"] for g in gaps}))
    cards: dict[str, Optional[dict]] = {}
    budget = max_cards
    for grp in gaps:
        guids = {str(grp["raw_guid"]).lower(), str(grp["player_id"]).lower()} | merged.get(grp["player_id"], set())
        found, unread = [], False
        for c in grp["candidates"]:
            gid = c["game_id"]
            if gid not in cards:
                if budget <= 0:
                    unread = True
                    c["shape"] = None
                    continue
                budget -= 1
                try:
                    cards[gid] = await fetch_card(gid)
                except Exception:
                    logger.warning("ca_matched_extras: card %s could not be read", gid, exc_info=True)
                    cards[gid] = None
                if pace:
                    await asyncio.sleep(pace)
            c["shape"] = rp.extra_shape(cards[gid], guids)
            if c["shape"]["code"]:
                found.append(c)
        if unread:
            grp["outcome"], grp["to_mark"] = NOT_READ, []
        elif not found:
            grp["outcome"], grp["to_mark"] = UNEXPLAINED, []
        elif len(found) > grp["gap"]:
            grp["outcome"], grp["to_mark"] = AMBIGUOUS, []
        else:
            grp["outcome"] = CONFIRMED
            grp["to_mark"] = [{**c, "reason": reason_for(c["shape"])} for c in found]
    return {"grades": gaps, "cards_read": max_cards - budget}


def _note(grp: dict) -> str:
    where = ", ".join(x for x in (grp["grade_name"], grp["season_name"]) if x)
    return (f"Cricket Australia counts {grp['ca']} {'game' if grp['ca'] == 1 else 'games'} for them in {where} "
            f"against {grp['held']} here, and its scorecard lists them past the XI")


async def apply(db: AsyncSession, org_id, planned: dict, user_id=None) -> list[dict]:
    """Mark every game `plan` confirmed. Returns what was marked. Does not commit.

    A mark the club's own rules refuse (they batted or bowled since, it is already marked) is skipped.
    """
    done = []
    for grp in planned["grades"]:
        for c in grp.get("to_mark") or []:
            try:
                async with db.begin_nested():
                    snap = await gx.mark(db, org_id, user_id, c["game_id"], grp["player_id"], c["reason"],
                                         note=_note(grp), source=SOURCE)
                    summary = (f"{grp['player_name']}: {gx.REASONS[c['reason']]} on "
                               f"{str(c['played_at'])[:10]} ({grp['grade_name']}), matched to CA's grade total")
                    await gx.log_edit(db, org_id, user_id, "create", snap["id"], summary, None, snap)
            except gx.MarkRefused:
                continue
            done.append({"player_id": grp["player_id"], "player_name": grp["player_name"],
                         "game_id": c["game_id"], "reason": c["reason"], "exclusion_id": snap["id"],
                         "grade_name": grp["grade_name"], "season_name": grp["season_name"],
                         "played_at": str(c["played_at"])[:10]})
    return done


async def run_for_seasons(db: AsyncSession, org_id, season_ids: list, fetch_card: CardFetcher,
                          max_cards: int = SYNC_MAX_CARDS) -> list[dict]:
    """The sync's call, for the seasons it has just synced. Commits what it marks. Never raises.

    Called before the sync's end-of-run milestone pass, which then counts the marks.
    """
    if not season_ids:
        return []
    try:
        planned = await plan(db, org_id, fetch_card, season_ids=season_ids, max_cards=max_cards, pace=0.3)
        done = await apply(db, org_id, planned)
        if done:
            await db.commit()
        return done
    except Exception:
        logger.exception("ca_matched_extras: run for %s failed; nothing more was marked", org_id)
        try:
            await db.rollback()
        except Exception:
            pass
        return []
