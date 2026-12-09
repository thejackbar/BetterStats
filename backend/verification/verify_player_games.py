"""Verification: a player's games for a season, with whether each counts, against a real Postgres.

Payneham (Lochlan Roberts, 185 in the CSFW against 198 on the profile) needed one list: date, grade,
opposition, what he did, and which games the figure counts. This drives the SHIPPED route bodies and service
over a re-sourced season (`import_authoritative`) holding the cases that matter:

  A  synced, scored: he batted, bowled and took a catch                counts (played)
  B  synced, nothing recorded, he is named                              does NOT (game not played)
  C  synced, scored, he is only named                                   counts (named)
  D  synced, scored, a did-not-bat line only                            counts (did not bat)
  E  synced, scored, the club marked him as not having played it        does NOT (marked)
  F  synced, scored, read as a 12th man (slot 12, is_reserve)           does NOT (reserve)
  G  synced, scored, a fielding line only                               counts (fielded)
  H  synced, scored, the club left the match out of career stats        does NOT (stat_excluded)
  M1 the club's own scorecard                                           counts (club card)
  M2 a club scorecard paired to synced game A2 (import preferred)       listed ONCE, as the club card

The season line must agree with the profile figure: counted games = the season total the profile reads (6).

MUTATE=counts   every game is said to count (the empty, marked and reserve games come back as counted)
MUTATE=manual   the club's own scorecards are left off the list
MUTATE=scope    another club's player can be read

Run:  DATABASE_URL=postgresql+asyncpg://root@/pl_verify?host=/var/run/postgresql \
      python verification/verify_player_games.py        (owns the database: it drops the schema)
"""
from __future__ import annotations

import asyncio
import csv
import io
import json
import os
import sys
import uuid
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("SECRET_KEY", "verify-secret-key-for-tests-only")

from fastapi import HTTPException
from sqlalchemy import text

PASS = FAIL = 0
MUTATE = os.environ.get("MUTATE", "")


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
    from app.models.db import Base, Organisation, Player, engine, async_session_maker
    from app.routers import player_games as route
    from app.services import player_games as pgs
    from app.services.competition_ddl import STATEMENTS as COMP_DDL
    from app.services.game_exclusion_ddl import STATEMENTS as EXCL_DDL
    from app.services.stat_exclusion_ddl import STATEMENTS as STAT_DDL
    from app.services.superseded_ddl import STATEMENTS as SUPERSEDED_DDL
    from _view_ddl import view_statements
    from verify_merge_carry import EXTRA_DDL

    if MUTATE == "counts":
        pgs._why = lambda r: (True, "named", pgs.WHY["named"])
    if MUTATE == "manual":
        real_player_games = pgs.player_games

        async def without_club_cards(*a, **kw):
            out = await real_player_games(*a, **kw)
            return {**out, "games": [g for g in out["games"] if g["source"] != "manual"]}
        pgs.player_games = without_club_cards
    if MUTATE == "scope":
        async def any_player(db, club, player_id):
            return await db.get(Player, uuid.UUID(player_id))
        route._player = any_player

    async with engine.begin() as conn:
        await conn.execute(text("DROP SCHEMA public CASCADE"))
        await conn.execute(text("CREATE SCHEMA public"))
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS pgcrypto"))
        await conn.run_sync(Base.metadata.create_all)
        await conn.execute(text("ALTER TABLE games ADD COLUMN IF NOT EXISTS innings_totals JSONB"))
        for stmt in list(COMP_DDL) + list(EXTRA_DDL) + list(EXCL_DDL) + list(STAT_DDL):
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

    ORG, OTHER, SEASON, SEASON2, GRADE, GRADE2, P, Q = (u() for _ in range(8))
    G = {k: u() for k in ("A", "B", "C", "D", "E", "F", "G", "H", "A2", "I")}
    M1, M2 = u(), u()
    async with async_session_maker() as s:
        for oid, name, slug in ((ORG, "Payneham T", "pay-pg"), (OTHER, "Other T", "oth-pg")):
            await s.execute(text("INSERT INTO organisations (id,name,slug,is_active) VALUES (:o,:n,:s,true)"),
                            {"o": str(oid), "n": name, "s": slug})
        await s.execute(text("INSERT INTO seasons (id, organisation_id, name, year, import_authoritative) VALUES "
                             "(:i, :o, 'Summer 2014/15', 2014, TRUE), (:j, :o, 'Summer 2015/16', 2015, FALSE)"),
                        {"i": str(SEASON), "j": str(SEASON2), "o": str(ORG)})
        await s.execute(text("INSERT INTO grades (id, season_id, name) VALUES (:g, :s, 'LO Division 4'), (:h, :t, '4th XI')"),
                        {"g": str(GRADE), "s": str(SEASON), "h": str(GRADE2), "t": str(SEASON2)})
        await s.execute(text("INSERT INTO players (id, organisation_id, name, grassroots_id) VALUES "
                             "(:p, :o, 'Roberts, Lochlan', :pg), (:q, :x, 'Other, Player', :qg)"),
                        {"p": str(P), "o": str(ORG), "pg": str(P), "q": str(Q), "x": str(OTHER), "qg": str(Q)})
        for i, (k, gid) in enumerate(G.items()):
            season_grade = GRADE2 if k == "I" else GRADE
            await s.execute(text(
                "INSERT INTO games (id, grade_id, played_at, home_team, away_team, home_org_id, status, result, innings_totals) "
                "VALUES (:g, :gr, :d, 'Payneham', :opp, :o, :st, 'WIN', CAST(:t AS JSONB))"),
                {"g": str(gid), "gr": str(season_grade), "d": date(2014 + (1 if k == "I" else 0), 10 + i // 5, 4 + 7 * (i % 4)),
                 "opp": f"Opposition {k}", "o": str(ORG), "st": None if k == "B" else "COMPLETED",
                 "t": None if k == "B" else json.dumps(SCORED)})
            await s.execute(text(
                "INSERT INTO game_appearances (game_id, player_id, team_name, is_reserve, sheet_slot) "
                "VALUES (:g, :p, 'LO Division 4', :r, :slot)"),
                {"g": str(gid), "p": str(P), "r": True if k in ("E", "F") else None,
                 "slot": 12 if k == "F" else None})
        # A: batted, bowled, one catch
        gA = str(G["A"])
        await s.execute(text("INSERT INTO batting_innings (game_id, player_id, innings_number, batting_position, runs, balls, "
                             "fours, sixes, dismissal_type, not_out, did_not_bat) "
                             "VALUES (:g, :p, 1, 4, 34, 52, 3, 0, 'bowled', FALSE, FALSE)"), {"g": gA, "p": str(P)})
        await s.execute(text("INSERT INTO bowling_spells (game_id, player_id, innings_number, overs, maidens, runs, wickets) "
                             "VALUES (:g, :p, 2, 4, 1, 20, 2)"), {"g": gA, "p": str(P)})
        await s.execute(text("INSERT INTO fielding_stats (game_id, player_id, catches) VALUES (:g, :p, 1)"), {"g": gA, "p": str(P)})
        # D: a did-not-bat line only
        await s.execute(text("INSERT INTO batting_innings (game_id, player_id, innings_number, batting_position, runs, balls, "
                             "fours, sixes, dismissal_type, not_out, did_not_bat) "
                             "VALUES (:g, :p, 1, 11, NULL, NULL, 0, 0, 'did not bat', FALSE, TRUE)"), {"g": str(G["D"]), "p": str(P)})
        # G: a fielding line only
        await s.execute(text("INSERT INTO fielding_stats (game_id, player_id, catches) VALUES (:g, :p, 2)"), {"g": str(G["G"]), "p": str(P)})
        # E: marked by the club; H: the match left out of career stats
        await s.execute(text("INSERT INTO game_exclusions (organisation_id, game_id, player_id, reason) VALUES (:o, :g, :p, 'twelfth_man')"),
                        {"o": str(ORG), "g": str(G["E"]), "p": str(P)})
        await s.execute(text("INSERT INTO game_stat_exclusions (organisation_id, game_id) VALUES (:o, :g)"),
                        {"o": str(ORG), "g": str(G["H"])})
        # the club's own scorecards: M1 stands alone, M2 replaces synced game A2 (import preferred)
        for mid, opp, d, sup in ((M1, "Eastlake", date(2014, 11, 1), None), (M2, "Westgate", date(2014, 11, 8), G["A2"])):
            await s.execute(text(
                "INSERT INTO manual_games (id, organisation_id, season_id, grade_id, played_at, opposition, result, "
                "superseded_by_game_id, pair_prefers_import) VALUES (:m, :o, :s, :gr, :d, :opp, 'LOSS', :sup, :pref)"),
                {"m": str(mid), "o": str(ORG), "s": str(SEASON), "gr": str(GRADE), "d": d, "opp": opp,
                 "sup": str(sup) if sup else None, "pref": bool(sup)})
            await s.execute(text("INSERT INTO manual_batting_innings (manual_game_id, player_id, innings_number, batting_position, "
                                 "runs, balls, dismissal_type, not_out, did_not_bat) VALUES (:m, :p, 1, 3, 50, NULL, 'caught', FALSE, FALSE)"),
                            {"m": str(mid), "p": str(P)})
        await s.commit()

    async def club_obj():
        async with async_session_maker() as s:
            return await s.get(Organisation, ORG)

    club = await club_obj()
    async with async_session_maker() as s:
        res = await route.player_games(str(P), season=None, club=club, db=s)
    import collections   # presence-safe: a game that is missing reads as empty, so a control run reports instead of crashing
    absent = {"source": None, "source_label": None, "counts": None, "why_key": None, "why": "", "season": None,
              "opposition": None, "grade": None, "fielding_text": None, "batting": [{"text": None}], "bowling": [{"text": None}]}
    by_opp = collections.defaultdict(lambda: dict(absent), {g["opposition"]: g for g in res["games"]})

    print("\n# The list")
    check("it names the player", res["player"]["name"], "Roberts, Lochlan")
    check("it lists every game he is credited with or named in, once each (the paired twin A2 is not a second row)",
          sorted(g["opposition"] for g in res["games"] if g["season"] == "Summer 2014/15"),
          sorted(["Opposition A", "Opposition B", "Opposition C", "Opposition D", "Opposition E", "Opposition F",
                  "Opposition G", "Opposition H", "Eastlake", "Westgate"]))
    check("the other season's game is listed under its own season", by_opp["Opposition I"]["season"], "Summer 2015/16")
    check("newest first", [g["date"] for g in res["games"]], sorted((g["date"] for g in res["games"]), reverse=True))
    a = by_opp["Opposition A"]
    check("a game shows his batting, with how he was out", [b["text"] for b in a["batting"]], ["34 (52b) bowled"])
    check("his bowling as overs-maidens-runs-wickets", [w["text"] for w in a["bowling"]], ["4-1-20-2"])
    check("and his fielding", a["fielding_text"], "1 ct")
    check("the opposition is the other side, and the grade is named", (a["opposition"], a["grade"]), ("Opposition A", "LO Division 4"))
    check("a synced game says it is Cricket Australia's card", a["source_label"], "Cricket Australia")
    check("the club's own scorecard says so", (by_opp["Eastlake"]["source_label"], by_opp["Eastlake"]["batting"][0]["text"]),
          ("Club scorecard", "50 caught"))
    check("a paired club scorecard replaces the synced twin: the row is the club's", by_opp["Westgate"]["source"], "manual")

    print("\n# Whether each game counts, and why")
    want = {"Opposition A": (True, "played"), "Opposition B": (False, "not_played"), "Opposition C": (True, "named"),
            "Opposition D": (True, "did_not_bat"), "Opposition E": (False, "marked"), "Opposition F": (False, "reserve"),
            "Opposition G": (True, "fielded"), "Opposition H": (False, "stat_excluded"),
            "Eastlake": (True, "played"), "Westgate": (True, "played")}
    check("each game's verdict and reason", {k: (by_opp[k]["counts"], by_opp[k]["why_key"]) for k in want}, want)
    check("a marked game says what the club marked it as", "12th man" in by_opp["Opposition E"]["why"], True)

    print("\n# The season line agrees with the profile")
    s14 = next((s for s in res["seasons"] if s["season"] == "Summer 2014/15"), {"counted": None, "profile": None, "differs": None})
    check("the games that count are the season total the profile reads", (s14["counted"], s14["profile"]), (6, 6))
    check("so the season is not flagged as differing", s14["differs"], False)
    s15 = next((s for s in res["seasons"] if s["season"] == "Summer 2015/16"), {"listed": None, "profile": None, "differs": None})
    check("a season with no stored total says so rather than guessing", (s15["listed"], s15["profile"], s15["differs"]), (1, None, False))

    print("\n# Narrowing to a season, and the spreadsheet")
    async with async_session_maker() as s:
        one = await route.player_games(str(P), season="Summer 2015/16", club=club, db=s)
    check("a season narrows the games and the lines", ([g["opposition"] for g in one["games"]], len(one["seasons"])),
          (["Opposition I"], 1))
    async with async_session_maker() as s:
        resp = await route.player_games_csv(str(P), season=None, club=club, db=s)
        body = "".join([c if isinstance(c, str) else c.decode() async for c in resp.body_iterator])
    rows = list(csv.reader(io.StringIO(body.lstrip("﻿"))))
    check("the spreadsheet has the agreed columns", rows[0], pgs.CSV_HEADERS)
    check("one row per game", len(rows) - 1, len(res["games"]))
    ra = next((r for r in rows[1:] if r[4] == "Opposition A"), [""] * 12)
    check("a row carries batting, bowling, fielding and the verdict", (ra[7], ra[8], ra[9], ra[10]),
          ("34 (52b) bowled", "4-1-20-2", "1 ct", "Yes"))
    rb = next((r for r in rows[1:] if r[4] == "Opposition B"), [""] * 12)
    check("a game that does not count says No and why", (rb[10], rb[11].startswith("Game not played")), ("No", True))
    check("the file name says the player, season and day",
          resp.headers["content-disposition"].startswith('attachment; filename="games-roberts-lochlan-all-seasons-'), True)

    print("\n# Who can read it")
    for bad, label in ((str(Q), "another club's player"), (str(u()), "a player that does not exist")):
        try:
            async with async_session_maker() as s:
                await route.player_games(bad, season=None, club=club, db=s)
            code = None
        except HTTPException as e:
            code = e.status_code
        check(f"{label} is refused", code, 404)
    try:
        async with async_session_maker() as s:
            await route.player_games("not-an-id", season=None, club=club, db=s)
        code = None
    except HTTPException as e:
        code = e.status_code
    check("a malformed id is refused, not sent to the database", code, 422)

    print(f"\n{PASS} passed, {FAIL} failed")
    await engine.dispose()
    sys.exit(1 if FAIL else 0)


asyncio.run(main())
