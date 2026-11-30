"""One player's games, season by season, with whether each one counts toward his Matches.

WHY THIS EXISTS
---------------
A club reconciling a player against its own scorebook (Payneham, Dec 2026: Lochlan Roberts, 185 games in the
CSFW against 198 on the profile) needs one list: the date, grade and opposition of every game he is credited
with, what he did in it, and which of them the figure counts. StatLab holds the pieces in three reports (Match
list, Innings list, Bowling spells) that none of them say whether a game counts, and the Excluded Matches picker
lists only synced games and shows no batting or bowling. This puts them together, read only.

HOW IT DECIDES A GAME COUNTS
----------------------------
The same rule the games we hold use everywhere (`game_status.appearance_counts_as_match`): a batting, bowling
or fielding line of his own counts; being named in the side counts unless the fixture was not played (nothing
recorded, called off), he was read as a 12th man or dropped from the final sheet, the club marked him as not
having played it, or the club left the match out of its career stats. Games come from the effective views, so a
club scorecard replaces the Cricket Australia card it was paired with exactly as it does on the match page.

Per season the profile figure sits beside the count, because they can differ: Cricket Australia's season total
credits games the club holds no scorecard for.
"""
from __future__ import annotations

import csv
import io
from typing import Optional

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.club_grades import club_game_sql
from app.services.game_exclusions import REASONS
from app.services.game_status import appearance_counts_as_match, not_played_game_sql
from app.services.stat_exclusion_ddl import kept_sql

SOURCE_LABELS = {"api": "Cricket Australia", "manual": "Club scorecard"}

# Why a game counts, or does not. The key is stable (the page colours by it); the words are the club's.
WHY = {
    "played": "Batted or bowled",
    "fielded": "Fielding only (a catch, stumping or run out)",
    "did_not_bat": "Listed on the card as did not bat",
    "named": "Named in the side for a game that was played; nothing recorded for him",
    "club_card": "On the club's own scorecard",
    "marked": "Marked by the club as not having played it",
    "stat_excluded": "Match left out of career stats by the club",
    "not_played": "Game not played: nothing recorded (called off, washed out or never scored)",
    "reserve": "Read as 12th man or substitute: named after slot 11 and not on the card",
    "withdrawn": "Dropped from the final sheet",
    "other": "Not counted",
}

_GAMES_SQL = f"""
    WITH pg AS (
        SELECT game_id FROM v_effective_batting_innings WHERE player_id = CAST(:p AS UUID)
        UNION SELECT game_id FROM v_effective_bowling_spells WHERE player_id = CAST(:p AS UUID)
        UNION SELECT game_id FROM v_effective_fielding_stats WHERE player_id = CAST(:p AS UUID)
        UNION SELECT game_id FROM game_appearances WHERE player_id = CAST(:p AS UUID)
    )
    SELECT g.id::text AS game_id, g.source, g.played_at, g.home_team, g.away_team, g.opp_club_name,
           g.home_org_id::text AS home_org, g.away_org_id::text AS away_org, g.result,
           COALESCE(gr.display_name_override, gr.name) AS grade_name, se.name AS season_name, se.year AS season_year,
           COALESCE(ga.team_name, '') AS team_name, ga.is_reserve, ga.sheet_slot,
           (ga.game_id IS NOT NULL) AS named,
           EXISTS (SELECT 1 FROM v_effective_batting_innings b WHERE b.game_id = g.id
                    AND b.player_id = CAST(:p AS UUID) AND NOT COALESCE(b.did_not_bat, FALSE)) AS has_bat,
           EXISTS (SELECT 1 FROM v_effective_batting_innings b WHERE b.game_id = g.id
                    AND b.player_id = CAST(:p AS UUID) AND COALESCE(b.did_not_bat, FALSE)) AS has_dnb,
           EXISTS (SELECT 1 FROM v_effective_bowling_spells w WHERE w.game_id = g.id
                    AND w.player_id = CAST(:p AS UUID)) AS has_bowl,
           EXISTS (SELECT 1 FROM v_effective_fielding_stats f WHERE f.game_id = g.id
                    AND f.player_id = CAST(:p AS UUID)) AS has_field,
           CASE WHEN ga.game_id IS NULL THEN FALSE ELSE COALESCE({appearance_counts_as_match('ga')}, FALSE) END
               AS reader_counts,
           {not_played_game_sql('rg')} AS game_not_played,
           NOT {kept_sql('g.id', 'CAST(:p AS UUID)')} AS stat_excluded,
           e.reason AS mark_reason
      FROM pg
      JOIN v_effective_games g ON g.id = pg.game_id
      LEFT JOIN games rg ON rg.id = g.id
      LEFT JOIN grades gr ON gr.id = g.grade_id
      LEFT JOIN seasons se ON se.id = g.season_id
      LEFT JOIN game_appearances ga ON ga.game_id = g.id AND ga.player_id = CAST(:p AS UUID)
      LEFT JOIN game_exclusions e ON e.game_id = g.id AND e.player_id = CAST(:p AS UUID)
                                 AND e.organisation_id = CAST(:org AS UUID)
     WHERE {club_game_sql('g', 'org')}
     ORDER BY g.played_at DESC NULLS LAST, g.id
"""

_BAT_SQL = """
    SELECT game_id::text AS game_id, innings_number, batting_position, runs, balls, dismissal_type,
           COALESCE(not_out, FALSE) AS not_out, COALESCE(did_not_bat, FALSE) AS did_not_bat
      FROM v_effective_batting_innings
     WHERE player_id = CAST(:p AS UUID) AND game_id = ANY(CAST(:ids AS UUID[]))
     ORDER BY innings_number NULLS LAST
"""
_BOWL_SQL = """
    SELECT game_id::text AS game_id, innings_number, overs, maidens, runs, wickets
      FROM v_effective_bowling_spells
     WHERE player_id = CAST(:p AS UUID) AND game_id = ANY(CAST(:ids AS UUID[]))
     ORDER BY innings_number NULLS LAST
"""
_FIELD_SQL = """
    SELECT game_id::text AS game_id, SUM(COALESCE(catches, 0))::int AS catches,
           SUM(COALESCE(run_outs, 0))::int AS run_outs, SUM(COALESCE(stumpings, 0))::int AS stumpings
      FROM v_effective_fielding_stats
     WHERE player_id = CAST(:p AS UUID) AND game_id = ANY(CAST(:ids AS UUID[]))
     GROUP BY game_id
"""
_PROFILE_SQL = """
    SELECT se.name AS season, COALESCE(SUM(v.matches), 0)::int AS matches
      FROM v_effective_player_season_stats v JOIN seasons se ON se.id = v.season_id
     WHERE v.player_id = CAST(:p AS UUID)
     GROUP BY se.name
"""


def _num(v) -> str:
    """12, not 12.0: overs and balls come back as numerics."""
    if v is None:
        return ""
    f = float(v)
    return str(int(f)) if f == int(f) else f"{f:g}"


def _bat_text(b: dict) -> str:
    if b["did_not_bat"]:
        return "did not bat"
    runs = f"{_num(b['runs'])}{'*' if b['not_out'] else ''}"
    balls = f" ({_num(b['balls'])}b)" if b["balls"] is not None else ""
    out = f" {b['dismissal_type']}" if b["dismissal_type"] and not b["not_out"] else ""
    return f"{runs}{balls}{out}"


def _bowl_text(w: dict) -> str:
    return f"{_num(w['overs'])}-{_num(w['maidens'])}-{_num(w['runs'])}-{_num(w['wickets'])}"


def _field_text(f: Optional[dict]) -> str:
    if not f:
        return ""
    bits = [f"{f['catches']} ct" if f["catches"] else "", f"{f['run_outs']} ro" if f["run_outs"] else "",
            f"{f['stumpings']} st" if f["stumpings"] else ""]
    return ", ".join(b for b in bits if b)


def _opposition(r: dict, org: str) -> str:
    if r["source"] == "manual":
        return r["opp_club_name"] or r["away_team"] or r["home_team"] or ""
    if r["home_org"] == org:
        return r["away_team"] or r["opp_club_name"] or ""
    if r["away_org"] == org:
        return r["home_team"] or r["opp_club_name"] or ""
    return r["opp_club_name"] or f"{r['home_team']} v {r['away_team']}"


def _why(r: dict) -> tuple[bool, str, str]:
    """(counts, key, words). The same precedence the profile's games-we-hold figure applies."""
    if r["has_bat"] or r["has_bowl"]:
        return True, "played", WHY["played"]
    if r["has_field"]:
        return True, "fielded", WHY["fielded"]
    if r["has_dnb"]:
        return True, "did_not_bat", WHY["did_not_bat"]
    if r["source"] == "manual":
        return True, "club_card", WHY["club_card"]
    if r["reader_counts"]:
        return True, "named", WHY["named"]
    if r["stat_excluded"]:
        return False, "stat_excluded", WHY["stat_excluded"]
    if r["mark_reason"]:
        label = REASONS.get(r["mark_reason"], "")
        return False, "marked", WHY["marked"] + (f" ({label})" if label else "")
    if r["game_not_played"]:
        return False, "not_played", WHY["not_played"]
    if r["is_reserve"] is True:
        return (False, "reserve", WHY["reserve"]) if r["sheet_slot"] is not None else (False, "withdrawn", WHY["withdrawn"])
    return False, "other", WHY["other"]


async def player_games(db: AsyncSession, org_id, player_id, season: Optional[str] = None) -> dict:
    """Every game the player is credited with or named in, newest first, plus a line per season."""
    org, pid = str(org_id), str(player_id)
    games = [dict(r) for r in (await db.execute(text(_GAMES_SQL), {"p": pid, "org": org})).mappings().all()]
    ids = [g["game_id"] for g in games]
    bat: dict = {}
    bowl: dict = {}
    field: dict = {}
    if ids:
        for r in (await db.execute(text(_BAT_SQL), {"p": pid, "ids": ids})).mappings():
            bat.setdefault(r["game_id"], []).append(dict(r))
        for r in (await db.execute(text(_BOWL_SQL), {"p": pid, "ids": ids})).mappings():
            bowl.setdefault(r["game_id"], []).append(dict(r))
        for r in (await db.execute(text(_FIELD_SQL), {"p": pid, "ids": ids})).mappings():
            field[r["game_id"]] = dict(r)
    profile = {r["season"]: r["matches"] for r in (await db.execute(text(_PROFILE_SQL), {"p": pid})).mappings()}

    out, by_season = [], {}
    for g in games:
        counts, key, words = _why(g)
        gid = g["game_id"]
        row = {
            "game_id": gid, "source": g["source"], "source_label": SOURCE_LABELS.get(g["source"], g["source"]),
            "date": g["played_at"].isoformat()[:10] if g["played_at"] else None,
            "season": g["season_name"], "season_year": g["season_year"], "grade": g["grade_name"],
            "team": g["team_name"], "opposition": _opposition(g, org), "result": g["result"],
            "batting": [{**b, "text": _bat_text(b)} for b in bat.get(gid, [])],
            "bowling": [{**w, "text": _bowl_text(w)} for w in bowl.get(gid, [])],
            "fielding": field.get(gid), "fielding_text": _field_text(field.get(gid)),
            "counts": counts, "why_key": key, "why": words,
        }
        s = by_season.setdefault(g["season_name"] or "No season", {"season": g["season_name"] or "No season",
                                                                  "year": g["season_year"], "listed": 0, "counted": 0})
        s["listed"] += 1
        s["counted"] += 1 if counts else 0
        out.append(row)
    seasons = []
    for name, s in sorted(by_season.items(), key=lambda kv: (-(kv[1]["year"] or 0), kv[0])):
        p = profile.get(name)
        seasons.append({**s, "profile": p, "differs": p is not None and p != s["counted"]})
    if season:
        out = [r for r in out if (r["season"] or "No season") == season]
        seasons = [s for s in seasons if s["season"] == season]
    return {"seasons": seasons, "games": out}


CSV_HEADERS = ["Season", "Date", "Grade", "Team", "Opposition", "Result", "Source", "Batting", "Bowling",
               "Fielding", "Counts toward Matches", "Why"]


def to_csv(games: list[dict]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(CSV_HEADERS)
    for g in games:
        w.writerow([g["season"] or "", g["date"] or "", g["grade"] or "", g["team"], g["opposition"],
                    g["result"] or "", g["source_label"], "; ".join(b["text"] for b in g["batting"]),
                    "; ".join(x["text"] for x in g["bowling"]), g["fielding_text"],
                    "Yes" if g["counts"] else "No", g["why"]])
    return buf.getvalue()
