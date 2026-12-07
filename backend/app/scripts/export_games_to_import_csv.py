"""Write synced (PlayHQ) games out in the manual-games CSV layout, so a club can correct who played. Read only.

WHY THIS EXISTS
---------------
Payneham (Dec 2026): Amy Freeman played several PlayHQ games under her father's registration, so
Peter Freeman holds her batting, bowling and fielding, and Peter's own career must not be touched
by a merge. The club's route is to import those matches as club scorecards with the right name and
let the overwrite import replace the PlayHQ card (the imported match supersedes the synced game,
with the pairing locked, so a sync never flips it back). Retyping every scorecard is the barrier.
This writes the CSV for them: every one of the club's players in each named game, in the exact
layout `GET /manual-entries/games/template.csv` documents (`GAME_CSV_COLUMNS`). The club changes
the name on the rows that are not who they say, then imports with the overwrite setting.

THREE MODES (all read only; nothing here writes to the database)
  find    list the club's players matching a name, with their ids
  games   list one player's games (id, date, grade, opposition) in a date range
  export  write the CSV for the named games

WHAT A ROW HOLDS
  One row per club player per innings pair. Batting is filed under `innings_number` (our innings) and
  bowling under `opp_innings_number` (the innings the opposition batted), the template's convention.
  A player named for a game with nothing recorded is written as did-not-bat, so the match still
  counts for them. Fielding is on the player's first row. Our innings totals, the opposition's total
  and wickets, and the fall of wickets of our batters are included. The 12th man (`is_reserve`) is
  left out unless he has a line of his own.
  Captain and wicket keeper are copied from the team sheet.
  NOT included: bowling order, partnerships (the import derives them from
  the fall of wickets), and anything PlayHQ holds about the opposition's batters.

WARNINGS
  Printed for a game that looks called off (nothing recorded: a club card for it would make it count as
  played for every player named, so leave it out) and for a game the script cannot lay out cleanly: a season or grade the club has no row for,
  more than two sides of the club on the card, or a fall of wicket for a batter with no row in that
  innings. Check the preview the import shows for these games before committing.

Usage, from the server:
  cd /srv/docker && export COMPOSE_PROJECT_NAME=bltbox_docker_app
  docker compose exec -T betterstats-backend python -m app.scripts.export_games_to_import_csv find <club> "Freeman"
  docker compose exec -T betterstats-backend python -m app.scripts.export_games_to_import_csv games <club> <player-id> [--from 2020-07-01] [--to 2022-06-30]
  docker compose exec -T betterstats-backend python -m app.scripts.export_games_to_import_csv export <club> <game-id> [<game-id> ...] --out /tmp/games.csv
  docker compose cp betterstats-backend:/tmp/games.csv ./games.csv
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import io
import uuid
from collections import defaultdict
from typing import Optional

from sqlalchemy import text

from app.models.db import async_session_maker

# Same list, same order as the importer's template. Imported lazily in `columns()` so this module
# stays importable where the routers are not.


def columns() -> list[str]:
    from app.routers.manual_entries import GAME_CSV_COLUMNS
    return list(GAME_CSV_COLUMNS)


def _name(row) -> str:
    return (row["display_name_override"] or row["name"] or "").strip()


def _opposition(r: dict, org: str) -> str:
    """The other side's name, read the way the Player Games page reads it, so the importer's
    date-and-opposition match finds the same game."""
    if r["home_org"] == org:
        return r["away_team"] or r["opp_club_name"] or ""
    if r["away_org"] == org:
        return r["home_team"] or r["opp_club_name"] or ""
    return r["opp_club_name"] or f"{r['home_team']} v {r['away_team']}"


async def _club(db, ref: str):
    row = (await db.execute(text(
        "SELECT id::text AS id, name FROM organisations WHERE id::text = :o OR slug = :o"), {"o": ref})).mappings().first()
    if not row:
        raise SystemExit(f"No club matches {ref!r}")
    return row


async def find_players(db, org: str, needle: str) -> list[dict]:
    rows = (await db.execute(text("""
        SELECT id::text AS id, COALESCE(display_name_override, name) AS name, grassroots_id
          FROM players
         WHERE organisation_id = CAST(:org AS UUID)
           AND (SELECT bool_and(COALESCE(display_name_override, name) ILIKE '%' || w || '%')
                  FROM unnest(CAST(:words AS text[])) AS w)
         ORDER BY 2"""), {"org": org, "words": needle.replace(",", " ").split()})).mappings().all()
    return [dict(r) for r in rows]


async def player_games(db, org: str, player_id: str, date_from=None, date_to=None) -> list[dict]:
    """A player's synced games: every game he holds a row or a team-sheet place in."""
    rows = (await db.execute(text("""
        WITH pg AS (
            SELECT game_id FROM batting_innings WHERE player_id = CAST(:p AS UUID)
            UNION SELECT game_id FROM bowling_spells WHERE player_id = CAST(:p AS UUID)
            UNION SELECT game_id FROM fielding_stats WHERE player_id = CAST(:p AS UUID)
            UNION SELECT game_id FROM game_appearances WHERE player_id = CAST(:p AS UUID))
        SELECT g.id::text AS game_id, g.played_at, COALESCE(gr.name, '') AS grade, se.name AS season,
               g.home_team, g.away_team, g.opp_club_name, g.home_org_id::text AS home_org,
               g.away_org_id::text AS away_org, g.result
          FROM pg JOIN games g ON g.id = pg.game_id
          LEFT JOIN grades gr ON gr.id = g.grade_id
          LEFT JOIN seasons se ON se.id = gr.season_id
         WHERE (CAST(:d1 AS date) IS NULL OR g.played_at >= CAST(:d1 AS date))
           AND (CAST(:d2 AS date) IS NULL OR g.played_at <= CAST(:d2 AS date))
         ORDER BY g.played_at, g.id"""), {"p": player_id, "d1": date_from, "d2": date_to})).mappings().all()
    out = []
    for r in rows:
        d = dict(r)
        d["opposition"] = _opposition(d, org)
        out.append(d)
    return out


async def export_rows(db, org: str, game_ids: list[str]) -> tuple[list[dict], dict, list[str]]:
    """(csv rows, one summary per game, warnings). Rows are dicts keyed by `columns()`."""
    rows_out: list[dict] = []
    summaries: dict = {}
    warnings: list[str] = []
    for gid in game_ids:
        g = (await db.execute(text("""
            SELECT g.id::text AS id, g.played_at, g.home_team, g.away_team, g.opp_club_name,
                   g.home_org_id::text AS home_org, g.away_org_id::text AS away_org, g.result,
                   g.winning_team, g.is_final, g.match_format, g.venue, g.innings_totals,
                   gr.name AS grade_name, se.id::text AS season_id, se.name AS season_name,
                   se.year AS season_year, se.organisation_id::text AS season_org
              FROM games g LEFT JOIN grades gr ON gr.id = g.grade_id
              LEFT JOIN seasons se ON se.id = gr.season_id
             WHERE g.id = CAST(:g AS UUID)"""), {"g": gid})).mappings().first()
        if g is None:
            warnings.append(f"{gid}: no such game.")
            continue
        g = dict(g)
        tag = f"{g['played_at']} {g['grade_name']}"
        season_name, grade_name = g["season_name"], g["grade_name"]
        if g["season_org"] != org:
            own = (await db.execute(text(
                "SELECT name FROM seasons WHERE organisation_id = CAST(:o AS UUID) AND year = :y ORDER BY name LIMIT 1"),
                {"o": org, "y": g["season_year"]})).scalar()
            if own:
                warnings.append(f"{gid} ({tag}): the game sits in another club's season row; "
                                f"written under this club's {own}. Check the grade '{grade_name}' exists there.")
                season_name = own
            else:
                warnings.append(f"{gid} ({tag}): the club has no season for it; the import will refuse it.")
        elif grade_name is None:
            warnings.append(f"{gid} ({tag}): the game has no grade.")

        people = (await db.execute(text("""
            SELECT p.id::text AS pid, p.name, p.display_name_override
              FROM players p
             WHERE p.organisation_id = CAST(:o AS UUID)
               AND p.id IN (SELECT player_id FROM game_appearances WHERE game_id = CAST(:g AS UUID)
                            UNION SELECT player_id FROM batting_innings WHERE game_id = CAST(:g AS UUID)
                            UNION SELECT player_id FROM bowling_spells WHERE game_id = CAST(:g AS UUID)
                            UNION SELECT player_id FROM fielding_stats WHERE game_id = CAST(:g AS UUID))"""),
            {"o": org, "g": gid})).mappings().all()
        names = {r["pid"]: _name(r) for r in people}
        ids = list(names)
        if not ids:
            warnings.append(f"{gid} ({tag}): none of the club's players are on it.")
            continue

        async def q(sql: str):
            return [dict(r) for r in (await db.execute(text(sql), {"g": gid, "ids": ids})).mappings().all()]

        appear = await q("""SELECT player_id::text AS pid, team_name, is_reserve, is_captain, is_wicket_keeper
                              FROM game_appearances
                             WHERE game_id = CAST(:g AS UUID) AND player_id = ANY(CAST(:ids AS uuid[]))""")
        bats = await q("""SELECT player_id::text AS pid, innings_number, batting_position, runs, balls, fours, sixes,
                                 dismissal_type, not_out, did_not_bat, caught_behind
                            FROM batting_innings WHERE game_id = CAST(:g AS UUID)
                             AND player_id = ANY(CAST(:ids AS uuid[])) ORDER BY innings_number, batting_position, id""")
        bowls = await q("""SELECT player_id::text AS pid, innings_number, overs, maidens, runs, wickets, wides, no_balls
                             FROM bowling_spells WHERE game_id = CAST(:g AS UUID)
                              AND player_id = ANY(CAST(:ids AS uuid[])) ORDER BY innings_number, id""")
        fields = await q("""SELECT player_id::text AS pid, SUM(COALESCE(catches,0))::int AS catches,
                                   SUM(COALESCE(catches_wk,0))::int AS catches_wk,
                                   SUM(COALESCE(run_outs,0))::int AS run_outs,
                                   SUM(COALESCE(stumpings,0))::int AS stumpings
                              FROM fielding_stats WHERE game_id = CAST(:g AS UUID)
                               AND player_id = ANY(CAST(:ids AS uuid[])) GROUP BY player_id""")
        fows = await q("""SELECT player_id::text AS pid, innings_number, wicket_number, score_at_fall
                            FROM fall_of_wickets WHERE game_id = CAST(:g AS UUID)
                             AND player_id = ANY(CAST(:ids AS uuid[]))""")

        teams = {a["team_name"] for a in appear if a["team_name"]}
        if len(teams) > 1:
            warnings.append(f"{gid} ({tag}): more than one side of the club is on the card ({sorted(teams)}); "
                            "the import will treat them as one side.")
        by_b, by_w = defaultdict(list), defaultdict(list)
        for b in bats:
            by_b[b["pid"]].append(b)
        for w in bowls:
            by_w[w["pid"]].append(w)
        fld = {f["pid"]: f for f in fields}
        # The 12th man has no line of his own and did not play; a named player with a line stays.
        named = [a["pid"] for a in appear if a["is_reserve"] is not True]
        role = {a["pid"]: a for a in appear}
        keep = [p for p in ids if p in by_b or p in by_w or p in fld or p in named]

        totals = g["innings_totals"] or []
        if isinstance(totals, str):
            import json
            totals = json.loads(totals)
        tot = {int(t.get("innings_number") or 0): t for t in totals}
        our_inns = sorted({b["innings_number"] for b in bats if b["innings_number"]})
        if not our_inns:
            # No batting line of ours: the card cannot say which innings was ours. Fall back to the
            # result of a two-innings match (the side that won scored more), and say so. Never guess
            # from a draw, a tie or an unreadable result: leave the totals out instead.
            scored = {n: t.get("runs_scored") for n, t in tot.items() if n and t.get("runs_scored") is not None}
            res = (g["result"] or "").strip().upper()
            won = res.startswith("WIN") or res.startswith("WON")
            lost = res.startswith("LOSS") or res.startswith("LOST")
            if len(scored) == 2 and len(set(scored.values())) == 2 and (won or lost):
                pick = max(scored, key=scored.get) if won else min(scored, key=scored.get)
                our_inns = [pick]
                warnings.append(
                    f"{gid} ({tag}): no batting line of ours is recorded, so which innings was ours is INFERRED from "
                    f"the result ({'won' if won else 'lost'}): innings {pick} ({scored[pick]}). Check it on the match page.")
            elif scored:
                warnings.append(
                    f"{gid} ({tag}): no batting line of ours is recorded and the result does not say which innings "
                    "was ours, so the innings totals are left out. Enter them on the match page afterwards.")
        opp_inns = sorted({w["innings_number"] for w in bowls if w["innings_number"]}
                          | ({n for n in tot if n and n not in our_inns} if our_inns else set()))
        first_inn = our_inns[0] if our_inns else 1
        if not (bats or bowls or fields) and not any((t or {}).get("runs_scored") for t in totals):
            warnings.append(
                f"{gid} ({tag}): nothing was played or recorded in this game (no batting, bowling, fielding or "
                "innings totals), so it looks called off. A club card for it would make it COUNT as played for "
                "every player named. Leave it out.")

        key = f"playhq-{g['played_at']}-{gid[:8]}"
        head = {
            "game_key": key, "played_at": g["played_at"].isoformat() if g["played_at"] else "",
            "opposition": _opposition(g, org), "venue": g["venue"] or "", "season_name": season_name or "",
            "grade_name": grade_name or "", "is_final": "true" if g["is_final"] else "false",
            "match_format": g["match_format"] or "", "home_team": g["home_team"] or "",
            "away_team": g["away_team"] or "", "winning_team": g["winning_team"] or "", "result": g["result"] or "",
        }

        rows: list[dict] = []
        fow_taken: set = set()
        for pid in sorted(keep, key=lambda p: (names[p].lower(), p)):
            B, W = by_b.get(pid, []), by_w.get(pid, [])
            for r in range(max(len(B), len(W), 1)):
                bat = B[r] if r < len(B) else None
                bowl = W[r] if r < len(W) else None
                row = {**head, "player_name": names[pid],
                       "innings_number": bat["innings_number"] if bat else (our_inns[min(r, len(our_inns) - 1)] if our_inns else first_inn)}
                if bat:
                    row.update({
                        "batting_position": bat["batting_position"] if bat["batting_position"] is not None else "",
                        "batting_runs": "" if bat["runs"] is None else bat["runs"],
                        "batting_balls": "" if not bat["balls"] else bat["balls"],
                        "batting_fours": bat["fours"] or "", "batting_sixes": bat["sixes"] or "",
                        "batting_not_out": "true" if bat["not_out"] else "false",
                        "did_not_bat": "true" if bat["did_not_bat"] else "false",
                        "dismissal_type": bat["dismissal_type"] or "",
                        "batting_caught_behind": ("" if bat["caught_behind"] is None
                                                  else ("true" if bat["caught_behind"] else "false")),
                    })
                    # One fall of wicket per batting row, matched on innings and wicket number order.
                    for f in sorted((x for x in fows if x["pid"] == pid and x["innings_number"] == bat["innings_number"]),
                                    key=lambda x: x["wicket_number"] or 0):
                        fk = (pid, f["innings_number"], f["wicket_number"])
                        if fk not in fow_taken:
                            fow_taken.add(fk)
                            row["fow_wicket"], row["fow_score"] = f["wicket_number"], f["score_at_fall"]
                            break
                else:
                    row["did_not_bat"] = "true"
                if bowl:
                    row["opp_innings_number"] = bowl["innings_number"]
                    row.update({
                        "bowling_overs": "" if bowl["overs"] is None else bowl["overs"],
                        "bowling_maidens": bowl["maidens"] or "", "bowling_runs": "" if bowl["runs"] is None else bowl["runs"],
                        "bowling_wickets": "" if bowl["wickets"] is None else bowl["wickets"],
                        "bowling_wides": bowl["wides"] or "", "bowling_no_balls": bowl["no_balls"] or "",
                    })
                if r == 0 and pid in role:
                    if role[pid]["is_captain"]:
                        row["is_captain"] = "true"
                    if role[pid]["is_wicket_keeper"]:
                        row["is_wicketkeeper"] = "true"
                if r == 0 and pid in fld:
                    f = fld[pid]
                    row.update({"fielding_catches": f["catches"] or "", "fielding_catches_wk": f["catches_wk"] or "",
                                "fielding_run_outs": f["run_outs"] or "", "fielding_stumpings": f["stumpings"] or ""})
                rows.append(row)

        for f in fows:
            if (f["pid"], f["innings_number"], f["wicket_number"]) not in fow_taken:
                warnings.append(f"{gid} ({tag}): a fall of wicket for {names[f['pid']]} (innings "
                                f"{f['innings_number']}, wicket {f['wicket_number']}) has no batting row to ride on; left out.")

        # Innings figures ride on the first row of the innings; an innings with no row gets a nameless one.
        def carrier(match) -> dict:
            for rw in rows:
                if match(rw):
                    return rw
            blank = {**head, "player_name": ""}
            rows.append(blank)
            return blank

        for n in our_inns:
            t = tot.get(n)
            if t and t.get("runs_scored") is not None:
                c = carrier(lambda rw, n=n: rw.get("innings_number") == n and rw.get("player_name"))
                c.update({"innings_number": n, "innings_total": t["runs_scored"],
                          "innings_wickets": "" if t.get("wickets") is None else t["wickets"],
                          "innings_extras": "" if t.get("extras") is None else t["extras"]})
        for n in opp_inns:
            t = tot.get(n)
            if t and t.get("runs_scored") is not None:
                c = carrier(lambda rw, n=n: rw.get("opp_innings_number") == n)
                c.update({"opp_innings_number": n, "opp_total": t["runs_scored"],
                          "opp_wickets": "" if t.get("wickets") is None else t["wickets"],
                          "opp_extras": "" if t.get("extras") is None else t["extras"]})
                c.setdefault("innings_number", first_inn)

        rows_out.extend(rows)
        summaries[gid] = {
            "key": key, "date": head["played_at"], "grade": grade_name, "opposition": head["opposition"],
            "our_innings": our_inns, "opposition_innings": opp_inns, "players": len(keep),
            "lines": [(names[p], [(b["innings_number"], b["runs"], b["did_not_bat"]) for b in by_b.get(p, [])],
                       [(w["innings_number"], w["overs"], w["runs"], w["wickets"]) for w in by_w.get(p, [])])
                      for p in sorted(keep, key=lambda p: names[p].lower())],
            "totals": {n: (tot[n].get("runs_scored"), tot[n].get("wickets")) for n in sorted(tot)},
        }
    return rows_out, summaries, warnings


def to_csv(rows: list[dict]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=columns(), extrasaction="ignore", restval="")
    w.writeheader()
    for r in rows:
        w.writerow(r)
    return buf.getvalue()


async def _main(args) -> int:
    async with async_session_maker() as db:
        club = await _club(db, args.club)
        org = club["id"]
        if args.mode == "find":
            found = await find_players(db, org, args.name)
            print(f"{len(found)} player(s) in {club['name']} match {args.name!r}:")
            for p in found:
                print(f"  {p['id']}  {p['name']}   (PlayHQ id {p['grassroots_id'] or 'none'})")
            return 0
        if args.mode == "games":
            games = await player_games(db, org, args.player, args.date_from, args.date_to)
            print(f"{len(games)} game(s):")
            for g in games:
                print(f"  {g['game_id']}  {g['played_at']}  {g['season'] or '':<16} {g['grade']:<28} v {g['opposition']}")
            return 0
        rows, summaries, warnings = await export_rows(db, org, args.games)
        for gid, s in summaries.items():
            print(f"\n{gid}  {s['date']}  {s['grade']}  v {s['opposition']}  (key {s['key']})")
            print(f"  our innings {s['our_innings']}, opposition innings {s['opposition_innings']}, "
                  f"innings totals {s['totals']}, {s['players']} players")
            for name, bt, bw in s["lines"]:
                print(f"    {name:<28} bat {bt or '-'}  bowl {bw or '-'}")
        if warnings:
            print("\nWARNINGS")
            for w in warnings:
                print(f"  {w}")
        if not rows:
            print("\nNo rows to write.")
            return 1
        with open(args.out, "w", encoding="utf-8-sig", newline="") as f:
            f.write(to_csv(rows))
        print(f"\nWrote {len(rows)} row(s) for {len(summaries)} game(s) to {args.out}. Nothing in the database was changed.")
        return 0


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="mode", required=True)
    f = sub.add_parser("find"); f.add_argument("club"); f.add_argument("name")
    g = sub.add_parser("games"); g.add_argument("club"); g.add_argument("player")
    g.add_argument("--from", dest="date_from"); g.add_argument("--to", dest="date_to")
    e = sub.add_parser("export"); e.add_argument("club"); e.add_argument("games", nargs="+")
    e.add_argument("--out", required=True)
    args = ap.parse_args()
    for attr in ("date_from", "date_to"):
        v = getattr(args, attr, None)
        if v:
            from datetime import date
            setattr(args, attr, date.fromisoformat(v))
    for gid in getattr(args, "games", None) or []:
        uuid.UUID(gid)
    raise SystemExit(asyncio.run(_main(args)))


if __name__ == "__main__":
    main()
