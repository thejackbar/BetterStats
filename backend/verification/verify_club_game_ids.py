"""Verification: a club's games are found through indexes, and are the same games as before (club_grades.club_game_ids).

The home page's recent games and headline summary took 5 to 6 seconds for EVERY club on the live site, whatever its
size: "is this game ours" was one OR ending in an EXISTS over `game_appearances`, which Postgres answers by reading
every appearance and every game on the platform. The rule is now resolved to ids first and the ids are bound.

Seeds a platform of other clubs' games and one small club holding a game by each arm of the rule (home side, away
side, season owner, one of our players named, hand-entered, hand-entered into our season) plus games that are not
its own, then reads the shipped route bodies:

  * the ids equal the old predicate's, for the small club and for a platform club;
  * /games, /summary and the Results list return the right games;
  * no arm of the lookup reads `games` or `game_appearances` end to end;
  * the home page's two reads take a fraction of the time the old predicate takes on the same data.

  createdb sv_games
  DATABASE_URL=postgresql+asyncpg://root@/sv_games?host=/var/run/postgresql python verification/verify_club_game_ids.py

It DROPS the public schema: use a scratch database. Control run: the previous commit fails the speed checks.
"""
from __future__ import annotations

import asyncio
import os
import sys
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("SECRET_KEY", "verify-secret-key-for-tests-only")

from sqlalchemy import text  # noqa: E402

import verify_board_games_match_profile as b  # noqa: E402  (its schema and helpers; main() is guarded)
from app.models.db import async_session_maker  # noqa: E402  (the app's own sessions: JIT is off on them)
from app.routers.games import list_games  # noqa: E402
from app.routers.organisations import get_org_results, get_org_summary  # noqa: E402
from app.services import club_grades  # noqa: E402
from app.services import club_records, iq_team  # noqa: E402

Session, check = async_session_maker, b.check
ORG, OPP = b.ORG, b.OPP
CLUBS, GAMES = 60, 40_000
OLD = """
    SELECT g.id FROM v_effective_games g LEFT JOIN seasons s ON s.id = g.season_id
     WHERE (g.organisation_id = CAST(:o AS UUID) OR g.home_org_id = CAST(:o AS UUID)
            OR g.away_org_id = CAST(:o AS UUID) OR s.organisation_id = CAST(:o AS UUID)
            OR EXISTS (SELECT 1 FROM game_appearances ga JOIN players p ON p.id = ga.player_id
                        WHERE ga.game_id = g.id AND p.organisation_id = CAST(:o AS UUID)))"""
IDS = {k: uuid.uuid4() for k in ("home", "away", "season", "named", "typed", "typed_season", "theirs")}


async def build():
    await b.build_schema()
    try:
        from app.services.club_games_index_ddl import STATEMENTS
    except ImportError:
        STATEMENTS = []
    async with Session() as s:
        async def ex(sql, **kw):
            await s.execute(text(sql), kw)
        for stmt in ("CREATE INDEX IF NOT EXISTS idx_games_home_org_id ON games(home_org_id) WHERE home_org_id IS NOT NULL",
                     "CREATE INDEX IF NOT EXISTS idx_games_away_org_id ON games(away_org_id) WHERE away_org_id IS NOT NULL",
                     "CREATE INDEX IF NOT EXISTS ix_game_appearances_player ON game_appearances(player_id)"):
            await ex(stmt)
        for _ in range(2):
            for stmt in STATEMENTS:
                await ex(stmt)
        # The platform: CLUBS clubs, a season and a grade each, 200 players each, 20 named in every game.
        await ex("CREATE TEMP TABLE c AS SELECT n, gen_random_uuid() o, gen_random_uuid() s, gen_random_uuid() g "
                 "FROM generate_series(0, :n - 1) n", n=CLUBS)
        await ex("INSERT INTO organisations (id, name, slug, is_active) SELECT o, 'Club ' || n, 'club-' || n, true FROM c")
        await ex("INSERT INTO seasons (id, organisation_id, name, year) SELECT s, o, 'Summer 2025/26', 2025 FROM c")
        await ex("INSERT INTO grades (id, season_id, name, grassroots_id) SELECT g, s, 'A Grade', g::text FROM c")
        await ex("CREATE TEMP TABLE p AS SELECT n, k, gen_random_uuid() id, o FROM c, generate_series(0, 199) k")
        await ex("INSERT INTO players (id, organisation_id, name, grassroots_id, status) "
                 "SELECT id, o, 'P ' || n || '-' || k, id::text, 'active' FROM p")
        await ex("CREATE TEMP TABLE gm AS SELECT i, gen_random_uuid() id, i % :n AS n FROM generate_series(1, :m) i",
                 n=CLUBS, m=GAMES)
        await ex("INSERT INTO games (id, grade_id, played_at, home_team, away_team, result, home_org_id, match_format, "
                 "status, is_final) SELECT gm.id, c.g, DATE '2010-01-01' + (gm.i % 5000), 'Us', 'Them', 'WIN', c.o, "
                 "'One Day', 'COMPLETED', false FROM gm JOIN c USING (n)")
        await ex("CREATE INDEX ON p (n, k)")
        await ex("INSERT INTO game_appearances (game_id, player_id) SELECT gm.id, p.id FROM gm "
                 "CROSS JOIN generate_series(0, 19) j JOIN p ON p.n = gm.n AND p.k = (gm.i / :n * 7 + j) % 200", n=CLUBS)

        # The small club, one game by each arm of the rule.
        big = (await s.execute(text("SELECT o, g FROM c WHERE n = 0"))).one()
        our_s, our_g, us = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        for oid, nm in ((ORG, "Small Club"), (OPP, "Opposition CC")):
            await ex("INSERT INTO organisations (id, name, slug, is_active) VALUES (:i, :n, :g, true)", i=oid, n=nm,
                     g=nm.lower().replace(" ", "-"))
        await ex("INSERT INTO seasons (id, organisation_id, name, year) VALUES (:i, :o, 'Summer 2025/26', 2025)", i=our_s, o=ORG)
        await ex("INSERT INTO grades (id, season_id, name, grassroots_id) VALUES (:i, :s, 'A Grade', :g)", i=our_g, s=our_s, g=str(our_g))
        await ex("INSERT INTO players (id, organisation_id, name, grassroots_id, status) VALUES (:i, :o, 'One, Only', :g, 'active')",
                 i=us, o=ORG, g=str(us))

        async def game(key, grade, home, away, day):
            await ex("INSERT INTO games (id, grade_id, played_at, home_team, away_team, result, winning_team, home_org_id, "
                     "away_org_id, match_format, status, is_final) VALUES (:i, :g, CAST(CAST(:d AS text) AS date), 'Hs', "
                     "'As', 'WIN', 'Hs', :h, :a, 'One Day', 'COMPLETED', false)", i=IDS[key], g=grade, d=day, h=home, a=away)
        await game("home", big.g, ORG, OPP, "2026-01-01")
        await game("away", big.g, OPP, ORG, "2026-01-02")      # they won at home: a loss for us
        await game("season", our_g, None, None, "2026-01-03")
        await game("named", big.g, OPP, None, "2026-01-04")
        await game("theirs", big.g, OPP, None, "2026-01-05")
        await ex("INSERT INTO game_appearances (game_id, player_id) VALUES (:g, :p)", g=IDS["named"], p=us)
        for k in ("home", "away", "season", "named"):
            await ex("INSERT INTO batting_innings (game_id, player_id, innings_number, runs, balls, not_out, "
                     "did_not_bat) VALUES (:g, :p, 1, 30, 40, false, false)", g=IDS[k], p=us)
        await ex("INSERT INTO manual_games (id, organisation_id, season_id, played_at, opposition, result) "
                 "VALUES (:i, :o, :s, '2026-01-06', 'Rival', 'WIN')", i=IDS["typed"], o=ORG, s=our_s)
        await ex("INSERT INTO manual_games (id, organisation_id, season_id, played_at, opposition, result) "
                 "VALUES (:i, :o, :s, '2026-01-07', 'Rival', 'LOSS')", i=IDS["typed_season"], o=OPP, s=our_s)
        await s.commit()
        await ex("ANALYZE")
        await s.commit()
        return big.o


async def timed(fn, n=3):
    best, out = 1e9, None
    for _ in range(n):
        async with Session() as s:
            t = time.perf_counter()
            out = await fn(s)
            best = min(best, time.perf_counter() - t)
    return best, out


async def main():
    big = await build()
    org = str(ORG)

    print("the same games as the old predicate")
    get_ids = getattr(club_grades, "club_game_ids", None)
    for label, o in (("small club", ORG), ("platform club", big)):
        async with Session() as s:
            old = {str(x) for x in (await s.execute(text(OLD), {"o": str(o)})).scalars()}
            new = {str(x) for x in await get_ids(s, o)} if get_ids else None
        check(f"{label}: {len(old)} games, identical", new == old, f"{len(new or ())} against {len(old)}")
    async with Session() as s:
        got = {str(x) for x in await get_ids(s, ORG)} if get_ids else set()
    for k in ("home", "away", "season", "named", "typed", "typed_season"):
        check(f"found by its own arm: {k}", str(IDS[k]) in got)
    check("a game of two other clubs is not ours", bool(got) and str(IDS["theirs"]) not in got)

    print("the route bodies")
    games = lambda s: list_games(org, season_id=None, grade_id=None, limit=10, finals_only=None, categories=None,  # noqa: E731
                                 formats=None, competitions=None, db=s, viewer=None)
    summ = lambda s: get_org_summary(org, season_id=None, grade_id=None, categories=None, formats=None,  # noqa: E731
                                     competitions=None, db=s, viewer=None)
    t_games, rows = await timed(games)
    t_summ, summary = await timed(summ)
    check("/games lists the four synced games and our typed one, newest first",
          [r["id"] for r in rows] == [str(IDS[k]) for k in ("typed", "named", "season", "away", "home")], str(rows))
    check("/games reads a loss from our side", next(r["result"] for r in rows if r["id"] == str(IDS["away"])) == "LOSS")
    check("/summary counts six games, 4 won and 2 lost",
          (summary["total_games"], summary["wins"], summary["losses"]) == (6, 4, 2), str(summary))
    t_res, res = await timed(lambda s: get_org_results(org, season_id=None, grade_id=None, finals_only=None, categories=None,
                                                       formats=None, competitions=None, db=s, viewer=None), 1)
    check("the Results list has all six", {r["id"] for r in res} == {str(v) for k, v in IDS.items() if k != "theirs"})
    async with Session() as s:
        per_game = await iq_team._per_game(s, org, None)
    check("BetterIQ team analysis reads without error", isinstance(per_game, list))
    async with Session() as s:
        rec = await club_records.per_game(s, org)
    check("the Club records tab reads the four games that have innings",
          {str(r["id"] if "id" in r else r["game_id"]) for r in rec} == {str(IDS[k]) for k in ("home", "away", "season", "named")},
          str(rec)[:300])

    print("speed, on", GAMES, "games and", GAMES * 20, "appearances")
    t_old, _ = await timed(lambda s: s.execute(text(OLD), {"o": org}))
    print(f"      old predicate {t_old * 1000:.0f}ms, /games {t_games * 1000:.0f}ms, /summary {t_summ * 1000:.0f}ms, results {t_res * 1000:.0f}ms")
    check("/games takes under a quarter of the old predicate's time", t_games < t_old / 4)
    check("/summary takes under a quarter of the old predicate's time", t_summ < t_old / 4)
    async with Session() as s:
        plan = "\n".join((await s.execute(text("EXPLAIN " + club_grades.CLUB_GAME_IDS_SQL), {"club_org": org})).scalars()) \
            if get_ids else "Seq Scan on games"
    check("no arm reads games or appearances end to end",
          not any(x in plan for x in ("Seq Scan on games", "Seq Scan on game_appearances")), plan)
    print(f"\n{b.PASS} passed, {b.FAIL} failed")
    sys.exit(1 if b.FAIL else 0)


if __name__ == "__main__":
    asyncio.run(main())
