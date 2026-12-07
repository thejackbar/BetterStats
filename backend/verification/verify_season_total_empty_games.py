"""Verification: a synced game with nothing recorded does not count in a re-sourced season's total.

Payneham, Nov 2026 (Ian Scott): his profile read 12 for 2014/15 where Cricket Australia's own count,
the CSFW and the games we hold all say 10. The season total for a season the club re-sourced from
its own import (`seasons.import_authoritative`) is the club's scorecards plus an 'api_scorecard' rollup
of the synced games the import does not hold, built from team sheets. That rollup dropped only games
Cricket Australia calls ABANDONED or CANCELLED, so a game with no status and an empty scorecard (a
no-result fixture nobody played) counted for every player named in it, while every other reader
(`appearance_counts_as_match`, the filtered header) already treated it as not played. Six games over
four seasons for one player, and 46 such games across the club.

This drives the SHIPPED view (`superseded_ddl`) against a real Postgres. One player, one re-sourced
season, seven synced games the club's import does not hold:

  A  played (scored innings), player named only         counts
  B  no status, nothing recorded, player named only      does NOT (the reported case)
  C  UPCOMING, nothing recorded, player named only       does NOT (a side named for a fixture to come)
  D  no status, nothing scored, but the player bowled    counts (play started, he has a line)
  E  COMPLETED, scored, the player batted                counts
  F  ABANDONED with no play, player named only           does NOT (the existing rule, unchanged)
  G  COMPLETED, nothing recorded, player named only      does NOT (a forfeit or walkover entered as a result)

The season total must equal the games we hold (the invariant the profile and the filtered header share).

MUTATE=list makes the club's list ignore whether the card is empty; its checks must fail.

CONTROL: run against the commit before the fix, the total reads 6 not 3 and the invariant fails, which is
exactly the reported 12 against 10. A season that is NOT re-sourced keeps Cricket Australia's own total.

Run:  DATABASE_URL=postgresql+asyncpg://root@/pl_verify?host=/var/run/postgresql \
      python verification/verify_season_total_empty_games.py       (owns the database: it drops the schema)
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import uuid
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("SECRET_KEY", "verify-secret-key-for-tests-only")

from sqlalchemy import text

PASS = FAIL = 0


def check(label, got, want=True):
    global PASS, FAIL
    if got == want:
        PASS += 1
        print(f"  ok   {label}")
    else:
        FAIL += 1
        print(f"  FAIL {label}: got {got!r}, want {want!r}")


def u():
    return uuid.uuid4()


SCORED = [{"innings_number": 1, "runs_scored": 150, "wickets": 6}, {"innings_number": 2, "runs_scored": 120, "wickets": 10}]


async def main():
    from app.models.db import Base, engine, async_session_maker
    from app.services.competition_ddl import STATEMENTS as COMP_DDL
    from app.services.game_status import appearance_counts_as_match
    from app.services.superseded_ddl import STATEMENTS as SUPERSEDED_DDL
    from _view_ddl import view_statements
    from verify_merge_carry import EXTRA_DDL

    async with engine.begin() as conn:
        await conn.execute(text("DROP SCHEMA public CASCADE"))
        await conn.execute(text("CREATE SCHEMA public"))
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS pgcrypto"))
        await conn.run_sync(Base.metadata.create_all)
        await conn.execute(text("ALTER TABLE games ADD COLUMN IF NOT EXISTS innings_totals JSONB"))
        for stmt in COMP_DDL:
            await conn.execute(text(stmt))
        for stmt in EXTRA_DDL:
            await conn.execute(text(stmt))
        await conn.execute(text("""
            CREATE TABLE IF NOT EXISTS grade_merge_logs (
                id SERIAL PRIMARY KEY, merged_at TIMESTAMPTZ DEFAULT NOW(),
                org_id UUID NOT NULL, canonical_name TEXT NOT NULL,
                alias_name TEXT NOT NULL, undone_at TIMESTAMPTZ)"""))
        await conn.execute(text("""
            CREATE TABLE IF NOT EXISTS season_aliases (
                id SERIAL PRIMARY KEY, merged_at TIMESTAMPTZ DEFAULT NOW(), org_id UUID NOT NULL,
                canonical_season_id UUID NOT NULL REFERENCES seasons(id) ON DELETE CASCADE,
                alias_season_id UUID NOT NULL REFERENCES seasons(id) ON DELETE CASCADE,
                undone_at TIMESTAMPTZ)"""))
        for tbl, col in (await conn.execute(text(
                "SELECT table_name, column_name FROM information_schema.columns "
                "WHERE table_schema = 'public' AND data_type = 'json'"))).all():
            await conn.execute(text(f'ALTER TABLE "{tbl}" ALTER COLUMN "{col}" TYPE jsonb '
                                    f'USING "{col}"::text::jsonb'))
        for name, sql in view_statements():
            await conn.execute(text(f"DROP VIEW IF EXISTS {name} CASCADE"))
            await conn.execute(text(sql.replace("OR REPLACE ", "")))
        for stmt in SUPERSEDED_DDL:
            await conn.execute(text(stmt))

    ORG, SEASON, SEASON2, GRADE, GRADE2, P = u(), u(), u(), u(), u(), u()
    H_ID: list = []
    games = {k: u() for k in "ABCDEFG"}
    async with async_session_maker() as s:
        await s.execute(text("INSERT INTO organisations (id, name, slug, is_active) VALUES (:o, 'Payneham T', 'pay-t', true)"),
                        {"o": str(ORG)})
        # the re-sourced season (the club's own import is authoritative) and one that is not
        await s.execute(text("INSERT INTO seasons (id, organisation_id, name, year, import_authoritative) "
                             "VALUES (:i, :o, 'Summer 2014/15', 2014, TRUE), (:j, :o, 'Summer 2015/16', 2015, FALSE)"),
                        {"i": str(SEASON), "j": str(SEASON2), "o": str(ORG)})
        await s.execute(text("INSERT INTO grades (id, season_id, name) VALUES (:g, :s, 'LO Division 4'), (:h, :t, 'LO Division 4')"),
                        {"g": str(GRADE), "s": str(SEASON), "h": str(GRADE2), "t": str(SEASON2)})
        await s.execute(text("INSERT INTO players (id, organisation_id, name, grassroots_id) VALUES (:i, :o, 'Scott, Ian', :g)"),
                        {"i": str(P), "o": str(ORG), "g": str(P)})
        spec = {  # key: (status, innings_totals)
            "A": ("COMPLETED", SCORED), "B": (None, None), "C": ("UPCOMING", None), "D": (None, None),
            "E": ("COMPLETED", SCORED), "F": ("ABANDONED", None), "G": ("COMPLETED", None)}
        for i, (k, gid) in enumerate(games.items()):
            status, totals = spec[k]
            await s.execute(text("INSERT INTO games (id, grade_id, played_at, status, innings_totals) "
                                 "VALUES (:g, :gr, :d, :st, CAST(:t AS JSONB))"),
                            {"g": str(gid), "gr": str(GRADE), "d": date(2014, 10 + i // 4, 4 + 7 * (i % 4)), "st": status,
                             "t": json.dumps(totals) if totals else None})
            # the player is on every team sheet; the club's import holds none of these games
            await s.execute(text("INSERT INTO game_appearances (game_id, player_id, team_name) VALUES (:g, :p, 'LO Division 4')"),
                            {"g": str(gid), "p": str(P)})
        # an empty game in a season the club did not re-source (listed, but never in a rollup)
        H = u()
        H_ID.append(H)
        await s.execute(text("INSERT INTO games (id, grade_id, played_at, status) VALUES (:g, :gr, :d, NULL)"),
                        {"g": str(H), "gr": str(GRADE2), "d": date(2015, 11, 7)})
        await s.execute(text("INSERT INTO game_appearances (game_id, player_id, team_name) VALUES (:g, :p, 'LO Division 4')"),
                        {"g": str(H), "p": str(P)})
        await s.execute(text("INSERT INTO bowling_spells (game_id, player_id, innings_number, overs, runs, wickets) "
                             "VALUES (:g, :p, 1, 4, 20, 1)"), {"g": str(games["D"]), "p": str(P)})
        await s.execute(text("INSERT INTO batting_innings (game_id, player_id, innings_number, batting_position, runs, balls, "
                             "fours, sixes, dismissal_type, not_out, did_not_bat) "
                             "VALUES (:g, :p, 1, 5, 12, 20, 1, 0, 'bowled', FALSE, FALSE)"),
                        {"g": str(games["E"]), "p": str(P)})
        await s.commit()

    async def season_total(season, source=None):
        sql = ("SELECT COALESCE(SUM(matches), 0) FROM v_effective_player_season_stats "
               "WHERE player_id = CAST(:p AS UUID) AND season_id = CAST(:s AS UUID)")
        if source:
            sql += " AND source = :src"
        async with async_session_maker() as s:
            return int((await s.execute(text(sql), {"p": str(P), "s": str(season), "src": source})).scalar())

    async def held():
        async with async_session_maker() as s:
            return int((await s.execute(text(f"""
                SELECT COUNT(DISTINCT x.game_id) FROM (
                    SELECT game_id FROM batting_innings WHERE player_id = CAST(:p AS UUID)
                    UNION SELECT game_id FROM bowling_spells WHERE player_id = CAST(:p AS UUID)
                    UNION SELECT ga.game_id FROM game_appearances ga
                          WHERE ga.player_id = CAST(:p AS UUID) AND {appearance_counts_as_match('ga')}) x"""),
                {"p": str(P)})).scalar())

    print("\n# The re-sourced season: the rollup counts what the other readers count")
    check("the games we hold for him are A, D and E", await held(), 3)
    check("the season total is the same three (an empty no-status game, an upcoming one and an empty COMPLETED one stay out)",
          await season_total(SEASON, "api_scorecard"), 3)
    check("so the season total equals the games we hold", await season_total(SEASON), await held())

    print("\n# Games that did go ahead still count")
    async with async_session_maker() as s:
        # Make B a played game: it now has a scored innings. The player is named only, and a played game counts.
        await s.execute(text("UPDATE games SET innings_totals = CAST(:t AS JSONB) WHERE id = :g"),
                        {"t": json.dumps(SCORED), "g": str(games["B"])})
        await s.commit()
    check("a game with no status that was played (scored innings) counts for a named-only player",
          await season_total(SEASON, "api_scorecard"), 4)
    check("...and still equals the games we hold", await season_total(SEASON), await held())
    async with async_session_maker() as s:
        await s.execute(text("UPDATE games SET innings_totals = NULL WHERE id = :g"), {"g": str(games["B"])})
        await s.commit()

    print("\n# What the fix must not touch")
    check("an ABANDONED game with no play stays out, as before", await season_total(SEASON, "api_scorecard"), 3)
    async with async_session_maker() as s:
        await s.execute(text("UPDATE games SET status = 'COMPLETED' WHERE id = :g"), {"g": str(games["F"])})
        await s.commit()
    check("the same game marked COMPLETED with nothing recorded also stays out (the empty-card rule, not the status)",
          await season_total(SEASON, "api_scorecard"), 3)
    async with async_session_maker() as s:
        await s.execute(text("UPDATE games SET status = 'ABANDONED' WHERE id = :g"), {"g": str(games["F"])})
        await s.commit()
    check("a season the club did not re-source has no rollup at all (it keeps Cricket Australia's own total)",
          await season_total(SEASON2, "api_scorecard"), 0)

    print("\n# The list a club can show when someone asks why a total dropped")
    from app.scripts import list_empty_games
    if os.environ.get("MUTATE") == "list":     # control: the list ignores whether the card is empty
        from app.services.game_status import looks_unplayed_sql
        list_empty_games._SQL = list_empty_games._SQL.replace(looks_unplayed_sql("g"), "TRUE")
    async with async_session_maker() as s:
        listed = await list_empty_games.find(s, str(ORG))
    by_game = {r["game_id"]: r for r in listed}
    check("it lists the empty games a player is named in: B, C, G and the one in the other season",
          sorted(by_game), sorted(str(x) for x in (games["B"], games["C"], games["G"], H_ID[0])))
    check("a game that was played, or has a line for the player, is not listed",
          {str(games["A"]), str(games["D"]), str(games["E"])} & set(by_game), set())
    check("an abandoned game is not listed (it was never in this rule)", str(games["F"]) in by_game, False)
    check("each says how many of the club's players are named", {r["named"] for r in listed}, {1})
    check("the ones in the club's own season say so, and the other season does not",
          {k: v["own_season"] for k, v in by_game.items()},
          {str(games["B"]): True, str(games["C"]): True, str(games["G"]): True, str(H_ID[0]): False})
    async with async_session_maker() as s:
        other = await list_empty_games.find(s, str(u()))
    check("another club sees none of them", other, [])

    print(f"\n{PASS} passed, {FAIL} failed")
    await engine.dispose()
    sys.exit(1 if FAIL else 0)


asyncio.run(main())
