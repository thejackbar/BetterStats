"""Every StatLab Families preset, through the real `/statlab/query` route, as the page asks for it.

`verify_statlab_family_speed.py` times the service functions. The page goes through more: the route, the club's
grade-type scope, the StatLab cache (`services/statlab_cache.py`, which builds on the first read and keeps the
answer in `kept_stats_cache`), serialising and the hidden-player pass. This drives each of the seven presets in
the Families group of `frontend/src/pages/StatLab.jsx` over HTTP with exactly the query string the page sends,
twice: cold (the first read builds) and warm (the kept answer).

For every preset it checks: status 200, rows present, every row is a family with members, the rows are in the
preset's order, the cold read is inside the bound (nginx gives `/api/` 60 seconds; the bound is far below), and
the warm read returns the same rows.

Run on the database `verify_statlab_family_speed.py` built (it seeds the families):
  DATABASE_URL=postgresql+asyncpg://root@/pl_verify?host=/var/run/postgresql \
  python verification/verify_statlab_family_presets_route.py
Control: `git show 109cf70:backend/app/services/statlab.py > app/services/statlab.py`, run with CONTROL=1
(relaxed bound, reports times), then `git checkout app/services/statlab.py`. Old code: career about 4s, season
82 to 86s per preset. Fixed: career under 1s, season about 1.6s.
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
BOUND_SECONDS = 10.0
PASS = FAIL = 0
FAILURES: list[str] = []

# The Families group in StatLab.jsx, label for label. The page sends target, sort_by, sort_dir, limit and page.
PRESETS = [
    ("Most runs by family (career)",    "family_career", "runs"),
    ("Most wickets by family (career)", "family_career", "wickets"),
    ("Most matches by family (career)", "family_career", "matches"),
    ("Most catches by family (career)", "family_career", "catches"),
    ("Family runs by season",           "family_season", "runs"),
    ("Family wickets by season",        "family_season", "wickets"),
    ("Family matches by season",        "family_season", "matches"),
]


def check(name: str, ok: bool, detail: str = "") -> None:
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        FAILURES.append(f"{name} -- {detail}")
        print(f"  FAIL {name} -- {detail}")


async def main() -> None:
    async with engine.begin() as c:
        for st in kept_cache_ddl.STATEMENTS:
            await c.execute(text(st))
        await c.execute(text("DELETE FROM kept_stats_cache WHERE cache = 'statlab'"))
    statlab_cache.clear()

    app = FastAPI()
    app.include_router(statlab_router.router)
    bound = 10 ** 9 if os.environ.get("CONTROL") else BOUND_SECONDS
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://t", timeout=600) as client:
        for label, target, sort_by in PRESETS:
            print(f"\n-- {label}")
            params = {"org_id": ORG, "target": target, "sort_by": sort_by, "sort_dir": "desc",
                      "limit": 100, "page": 1}
            t0 = time.perf_counter()
            r = await client.get("/statlab/query", params=params)
            cold = time.perf_counter() - t0
            print(f"     cold {cold:.2f}s  status {r.status_code}")
            check(f"{label}: status 200", r.status_code == 200, r.text[:300])
            if r.status_code != 200:
                continue
            rows = r.json()["rows"]
            check(f"{label}: rows", len(rows) > 0, "no rows")
            check(f"{label}: every row is a family with members",
                  all(x.get("family_name") and (x.get("member_count") or 0) > 0 for x in rows))
            vals = [float(x.get(sort_by) or 0) for x in rows]
            check(f"{label}: highest {sort_by} first", vals == sorted(vals, reverse=True), str(vals[:8]))
            check(f"{label}: the top row has a {sort_by} figure", vals[0] > 0, str(rows[0])[:200])
            if target == "family_season":
                check(f"{label}: every row names its season", all(x.get("season_name") for x in rows))
            check(f"{label}: cold read inside {BOUND_SECONDS:.0f}s", cold < bound, f"{cold:.1f}s")
            t0 = time.perf_counter()
            r2 = await client.get("/statlab/query", params=params)
            warm = time.perf_counter() - t0
            print(f"     warm {warm:.2f}s  status {r2.status_code}")
            check(f"{label}: warm read is the same rows", r2.status_code == 200 and r2.json()["rows"] == rows)
    await statlab_cache.wait_idle(ORG, timeout=60)
    print(f"\n{PASS} passed, {FAIL} failed")
    for f in FAILURES:
        print("  FAILED:", f)
    await engine.dispose()
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    asyncio.run(main())
