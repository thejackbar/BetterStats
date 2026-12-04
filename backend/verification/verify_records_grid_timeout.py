"""The Records page keeps working when the games-vs-profile step runs long (Shoalwater Bay, 258 s).

Reported: Shoalwater Bay's /records page showed "no records data available" on both Batting and Bowling. The step that
raises each board's matches to the profile's by-grade grid (`games_to_grid`) took 258 s on its own, the proxy gave up at
60 s, and the page took the failed fetch for "no data". The step only ever RAISES a figure, so it is now bounded
(`BETTERSTATS_RECORDS_GRID_TIMEOUT`, default 25 s): past the bound the boards come back with the matches the club holds,
the failure is logged with its traceback, the build says it was degraded (so `records_cache` keeps no copy), and the rest of
the request carries on in a fresh transaction.

Runs the shipped `build_records` against a real Postgres. A slow step is made by wrapping the grid loader in a `pg_sleep`, so
the bound is what is under test. Run:
  DATABASE_URL=postgresql+asyncpg://root@/rgt?host=/var/run/postgresql python verification/verify_records_grid_timeout.py
"""
from __future__ import annotations

import asyncio
import logging
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("SECRET_KEY", "verify-secret-key-for-tests-only")
os.environ.setdefault("BETTERSTATS_RECORDS_CACHE_TTL", "0")

from sqlalchemy import text

from verify_records_matches_played import SPINKS, SPINKS_PLAYED, row, seed
from verify_records_timing import ORG, Session, build_schema, engine
from app.routers import records as rc

PASS = FAIL = 0


def check(label: str, ok: bool, detail: str = "") -> None:
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  ok   {label}")
    else:
        FAIL += 1
        print(f"  FAIL {label}" + (f" -- {detail}" if detail else ""))


async def build(**kw):
    degraded: list = []
    async with Session() as s:
        payload = await rc.build_records(s, str(ORG), categories="senior", degraded=degraded, **kw)
        # The transaction is still usable after the step: a following read works.
        still = (await s.execute(text("SELECT 1"))).scalar()
        bound_after = (await s.execute(text("SHOW statement_timeout"))).scalar()
        left = (await s.execute(text(
            "SELECT count(*) FROM pg_class WHERE relname LIKE '\\_club\\_%' AND relpersistence = 't'"))).scalar()
    return payload, degraded, still, left, bound_after


def spinks_matches(payload):
    r = row(payload["batting"]["top_career_runs"], SPINKS)
    return None if r is None else r["matches"]


async def main() -> None:
    await build_schema()
    async with Session() as s:
        await seed(s)

    print("\n-- the bound's setting --")
    saved = os.environ.get("BETTERSTATS_RECORDS_GRID_TIMEOUT")
    for raw, want in ((None, 25000), ("", 25000), ("7", 7000), ("0.5", 500), ("0", 0), ("-3", 25000), ("junk", 25000)):
        if raw is None:
            os.environ.pop("BETTERSTATS_RECORDS_GRID_TIMEOUT", None)
        else:
            os.environ["BETTERSTATS_RECORDS_GRID_TIMEOUT"] = raw
        got = getattr(rc, "_grid_step_timeout_ms", lambda: "no such setting")()
        check(f"setting {raw!r} gives {want} ms", got == want, str(got))
    os.environ.pop("BETTERSTATS_RECORDS_GRID_TIMEOUT", None)

    print("\n-- an ordinary build is unchanged --")
    payload, degraded, still, left, bound_after = await build()
    check("no step degraded", degraded == [], str(degraded))
    check("the bound does not outlive the step (the request's other reads are not limited)", bound_after == "0", str(bound_after))
    check("his matches are raised to what his profile reads (the step ran)", (spinks_matches(payload) or 0) > SPINKS_PLAYED,
          str(spinks_matches(payload)))

    print("\n-- the step runs past its bound --")
    real = rc.raise_board_games_to_grid

    async def slow(session, *a, **k):
        await session.execute(text("SELECT pg_sleep(3)"))
        return await real(session, *a, **k)
    rc.raise_board_games_to_grid = slow
    os.environ["BETTERSTATS_RECORDS_GRID_TIMEOUT"] = "0.4"
    records_log: list = []

    class Catch(logging.Handler):
        def emit(self, rec):
            if rec.levelno >= logging.ERROR:
                records_log.append(rec.getMessage() + " " + (str(rec.exc_info[1]) if rec.exc_info else ""))
    h = Catch()
    logging.getLogger().addHandler(h)
    import time
    t0 = time.monotonic()
    payload, degraded, still, left, bound_after = await build()
    took = time.monotonic() - t0
    logging.getLogger().removeHandler(h)
    check("the build comes back (it was cut at the bound, not left for 3 s)", took < 2.5, f"{took:.2f}s")
    check("it says the step was degraded, so no copy is kept", degraded == ["games vs profile"], str(degraded))
    check("the failure is logged with the cause", any("games vs profile failed" in m and "statement timeout" in m.lower()
                                                      for m in records_log), str(records_log)[:300])
    check("the boards are all there", all(payload["batting"][k] for k in ("top_career_runs", "top_batting_avg")), "")
    check("his matches are the ones the club holds, not the profile's raise",
          spinks_matches(payload) == SPINKS_PLAYED, str(spinks_matches(payload)))
    check("the transaction is usable afterwards", still == 1, str(still))
    check("and the request's temporary tables are gone", left == 0, str(left))
    check("and the bound is off again", bound_after == "0", str(bound_after))

    print("\n-- with no bound the same slow step still finishes (control) --")
    os.environ["BETTERSTATS_RECORDS_GRID_TIMEOUT"] = "0"
    payload, degraded, still, left, bound_after = await build()
    check("no step degraded", degraded == [], str(degraded))
    check("the raise is applied", (spinks_matches(payload) or 0) > SPINKS_PLAYED, str(spinks_matches(payload)))
    rc.raise_board_games_to_grid = real
    if saved is None:
        os.environ.pop("BETTERSTATS_RECORDS_GRID_TIMEOUT", None)
    else:
        os.environ["BETTERSTATS_RECORDS_GRID_TIMEOUT"] = saved

    await engine.dispose()
    print(f"\n{PASS} passed, {FAIL} failed" + ("  ALL OK" if not FAIL else ""))
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    asyncio.run(main())
