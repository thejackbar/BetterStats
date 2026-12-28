"""StatLab "Partnerships by family members": every stand between two members of one family, biggest first.

A new report in the Families group (derived report `family_partnerships`). This drives it through the real
`/statlab/derived/family_partnerships` route on the platform-sized database `verify_statlab_family_speed.py`
builds (36,000 games, one family per three players in every club), after seeding partnerships for every
innings from the batting order (batters k and k+1 put on the k-th wicket).

Checks:
  * every row is a pair both of whom are listed in the named family of THIS club;
  * the rows are exactly the expected list, worked out here in plain SQL from the base tables;
  * a stand between players of two different families exists and is left out, and the same stand is in
    the ordinary partnership list (so its absence is the report's doing, not the data's);
  * biggest first; the opposition's batters never appear; a season filter narrows it;
  * it answers inside the bound.

Run after verify_statlab_family_speed.py has built the database:
  DATABASE_URL=postgresql+asyncpg://root@/pl_verify?host=/var/run/postgresql \
  python verification/verify_statlab_family_partnerships.py
Control: on the commit before this report the route answers 400 "Unknown derived query".
"""
from __future__ import annotations

import asyncio
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("SECRET_KEY", "verify-secret-key-for-tests-only")

import httpx  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.models.db import engine  # noqa: E402
from app.routers import statlab as statlab_router  # noqa: E402
from app.services import kept_cache_ddl, statlab_cache  # noqa: E402

ORG = "11111111-1111-1111-1111-111111111111"
BOUND_SECONDS = 5.0
PASS = FAIL = 0
FAILURES: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        FAILURES.append(f"{name} -- {detail}")
        print(f"  FAIL {name} -- {detail}")


# The expected list, from the base tables and nothing StatLab wrote: club innings, both batters in one family
# of this club, biggest first.
EXPECTED_SQL = """
    SELECT pt.batter1_id::text a, pt.batter2_id::text b, pt.runs, pt.game_id::text g, pt.wicket_number w
      FROM partnerships pt
     WHERE pt.is_club_innings
       AND EXISTS (SELECT 1 FROM family_members fa JOIN family_members fb ON fb.family_id = fa.family_id
                     JOIN families f ON f.id = fa.family_id
                    WHERE f.organisation_id = :o AND fa.player_id = pt.batter1_id AND fb.player_id = pt.batter2_id)
     ORDER BY pt.runs DESC, pt.game_id, pt.wicket_number
"""


async def seed() -> None:
    async with engine.begin() as c:
        for st in kept_cache_ddl.STATEMENTS:
            await c.execute(text(st))
        await c.execute(text("DELETE FROM kept_stats_cache WHERE cache = 'statlab'"))
        n = (await c.execute(text("SELECT count(*) FROM partnerships"))).scalar()
        if n:
            print("partnerships already seeded:", n)
            return
        # Batters k and k+1 of each innings, on the k-th wicket. The club's own innings are marked club innings.
        await c.execute(text("""
            INSERT INTO partnerships (game_id, innings_number, wicket_number, batter1_id, batter2_id, runs, balls,
                                      batter1_runs, batter2_runs, is_club_innings, is_unbroken)
            SELECT a.game_id, a.innings_number, a.batting_position, a.player_id, b.player_id,
                   (a.runs + b.runs) / 2, 30, a.runs / 2, b.runs / 2,
                   pa.organisation_id = CAST(:o AS uuid), false
              FROM batting_innings a
              JOIN batting_innings b ON b.game_id = a.game_id AND b.innings_number = a.innings_number
                                    AND b.batting_position = a.batting_position + 1
              JOIN players pa ON pa.id = a.player_id
             WHERE a.batting_position BETWEEN 1 AND 10
               AND a.player_id <> b.player_id"""), {"o": ORG})
        await c.execute(text("CREATE INDEX IF NOT EXISTS ix_verify_partnerships_game ON partnerships(game_id)"))
        await c.execute(text("ANALYZE partnerships"))
        print("partnerships seeded:", (await c.execute(text("SELECT count(*) FROM partnerships"))).scalar())


async def main() -> None:
    await seed()
    statlab_cache.clear()
    async with engine.connect() as c:
        expected = [dict(r) for r in (await c.execute(text(EXPECTED_SQL), {"o": ORG})).mappings()]
        fam_of = {}
        for r in (await c.execute(text("""SELECT fm.player_id::text p, f.name n FROM family_members fm
                    JOIN families f ON f.id = fm.family_id WHERE f.organisation_id = :o"""), {"o": ORG})).mappings():
            fam_of.setdefault(r["p"], set()).add(r["n"])
        org_players = {r[0] for r in (await c.execute(
            text("SELECT id::text FROM players WHERE organisation_id = :o"), {"o": ORG}))}
        # A club stand between two different families: must exist for the "left out" check to mean anything.
        cross = (await c.execute(text("""
            SELECT pt.batter1_id::text a, pt.batter2_id::text b, pt.game_id::text g, pt.wicket_number w, pt.runs
              FROM partnerships pt
             WHERE pt.is_club_innings
               AND NOT EXISTS (SELECT 1 FROM family_members fa JOIN family_members fb ON fb.family_id = fa.family_id
                                WHERE fa.player_id = pt.batter1_id AND fb.player_id = pt.batter2_id)
             ORDER BY pt.runs DESC LIMIT 1"""))).mappings().first()
        a_season = (await c.execute(text("""SELECT s.id::text, s.name FROM seasons s
                     WHERE s.organisation_id = :o ORDER BY s.year DESC LIMIT 1"""), {"o": ORG})).first()
    check("the data holds family stands", len(expected) > 0, "none")
    check("the data holds a stand between two different families", cross is not None)

    app = FastAPI()
    app.include_router(statlab_router.router)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t", timeout=600) as cl:
        t0 = time.perf_counter()
        r = await cl.get("/statlab/derived/family_partnerships", params={"org_id": ORG, "limit": 500})
        dt = time.perf_counter() - t0
        print(f"     {dt:.2f}s  status {r.status_code}")
        check("status 200", r.status_code == 200, r.text[:300])
        if r.status_code != 200:
            return finish()
        rows = r.json()["rows"]
        check(f"inside {BOUND_SECONDS:.0f}s", dt < BOUND_SECONDS, f"{dt:.1f}s")
        check("rows", len(rows) > 0)
        check("both batters are listed in the named family",
              all(x["family_name"] in fam_of.get(x["player_a_id"], set()) & fam_of.get(x["player_b_id"], set())
                  for x in rows),
              str([x for x in rows if x["family_name"] not in fam_of.get(x["player_a_id"], set())][:2]))
        check("both batters are the club's players",
              all(x["player_a_id"] in org_players and x["player_b_id"] in org_players for x in rows))
        check("every row has both names", all(x.get("player_a_name") and x.get("player_b_name") for x in rows))
        runs = [x["runs"] for x in rows]
        check("biggest first", runs == sorted(runs, reverse=True), str(runs[:10]))
        want = expected[:500]
        got_set = sorted((x["player_a_id"], x["player_b_id"], x["game_id"], x["wicket_number"], x["runs"]) for x in rows)
        # Ties at the 500th row may cut differently; compare the runs column and every row above the cut.
        cut = want[-1]["runs"] if len(want) == 500 else -1
        want_above = sorted((e["a"], e["b"], e["g"], e["w"], e["runs"]) for e in want if e["runs"] > cut)
        got_above = sorted(t for t in got_set if t[4] > cut)
        check("exactly the expected stands (above any tie at the cut)", got_above == want_above,
              f"got {len(got_above)} want {len(want_above)}")
        check("the same runs column as the plain-SQL list", runs == [e["runs"] for e in want],
              f"{runs[:5]} vs {[e['runs'] for e in want][:5]}")
        print(f"     {len(expected)} family stands in all; the report lists {len(rows)}")

        # The cross-family stand is left out, and the ordinary list has it.
        key = (cross["a"], cross["b"], cross["g"], cross["w"])
        check("a stand between two families is left out",
              all((x["player_a_id"], x["player_b_id"], x["game_id"], x["wicket_number"]) != key for x in rows))
        r2 = await cl.get("/statlab/query", params={"org_id": ORG, "target": "partnership_list", "sort_by": "runs",
                                                    "sort_dir": "desc", "limit": 500,
                                                    "filters": f"runs:eq:{cross['runs']}"})
        listed = r2.status_code == 200 and any(
            (x["batter1_id"], x["batter2_id"], x["game_id"], x["wicket_number"]) == key for x in r2.json()["rows"])
        check("... and the ordinary partnership list has that stand", listed, r2.text[:200])

        r3 = await cl.get("/statlab/derived/family_partnerships",
                          params={"org_id": ORG, "limit": 500, "season_id": a_season[0]})
        srows = r3.json()["rows"] if r3.status_code == 200 else []
        check("a season filter narrows it to that season",
              r3.status_code == 200 and 0 < len(srows) < len(expected)
              and all(x.get("season_name") == a_season[1] for x in srows),
              f"{r3.status_code} {len(srows)}")
    return finish()


def finish():
    print(f"\n{PASS} passed, {FAIL} failed")
    for f in FAILURES:
        print("  FAILED:", f)
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    asyncio.run(main())
