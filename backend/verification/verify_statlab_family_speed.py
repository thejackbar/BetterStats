"""StatLab family reports at platform scale: the same rows, without the gateway timeout.

Reported (Applecross): every Families report in StatLab showed "System refreshing.
Please wait a moment…", which is the page nginx serves when the backend has not
answered `/api/` inside 60 seconds. The two season-total family targets (`family_career`,
`family_season`) joined `v_effective_player_season_stats` and, since 30d47af, the
`v_effective_batting_innings` and `v_effective_bowling_spells` reads in
`_family_covered_ctes`, to `players` by `player_id`. The planner cannot push a join into
the views, so each request read every club's rows on the platform (CLAUDE.md rule 11).
The fix binds the family members' ids as an array (`_family_member_ids`), the way
`_club_player_ids` does for the derived reports.

Before: career about 3.3s, season about 80s. After: career 0.75s, season 1.5s.

This reuses the platform-sized database from `verify_statlab_speed.py` (36,000 games,
790,000 innings, one club under test among 60 others), adds families to the club under
test and to every other club, and checks for each family report:

  * it comes back inside the bound below;
  * the rows are exactly what the previous code returned (DUMP=path writes them;
    compare a control dump with `cmp`).

Run (REUSE=1 skips the platform build if verify_statlab_speed.py already built it):
  DATABASE_URL=postgresql+asyncpg://root@/pl_verify?host=/var/run/postgresql \
  DUMP=new.json python verification/verify_statlab_family_speed.py

Control: `git show 109cf70:backend/app/services/statlab.py > app/services/statlab.py`, then
  CONTROL=1 REUSE=1 DUMP=old.json python verification/verify_statlab_family_speed.py
CONTROL=1 relaxes the bound so the old code runs to completion; without it the old code
fails the bound. The two dumps must be byte-identical.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("SECRET_KEY", "verify-secret-key-for-tests-only")

from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import verify_statlab_speed as speed
from app.services import statlab

base = speed.base
check = base.check
ORG = speed.ORG
BOUND_SECONDS = 5.0

# The StatLab Families group: the four career presets and the season ones, plus a
# season filter and a metric filter so the season_filter and WHERE paths run too.
REPORTS = [
    ("family_career", "runs", [], {}),
    ("family_career", "wickets", [], {}),
    ("family_career", "matches", [], {}),
    ("family_career", "catches", [], {}),
    ("family_career", "batting_strike_rate", [], {}),
    ("family_career", "batting_average", ["runs:gte:1000"], {}),
    ("family_season", "runs", [], {}),
    ("family_season", "wickets", [], {}),
    ("family_season", "matches", [], {}),
    ("family_season", "runs", [], {"min_year": 2015}),
    ("family_grade", "runs", [], {}),
]


async def seed_families() -> None:
    async with base.engine.begin() as c:
        # The views as the lifespan leaves them: the base harness builds them from
        # migration text, which predates the fielding view's sub_only column that
        # family_grade reads.
        from app.services import superseded_ddl
        await c.execute(text("ALTER TABLE games ADD COLUMN IF NOT EXISTS ca_called_off BOOLEAN"))
        await c.execute(text("ALTER TABLE games ADD COLUMN IF NOT EXISTS round_name TEXT"))
        for stmt in superseded_ddl.STATEMENTS:
            await c.execute(text(stmt))
        await c.execute(text("""
            CREATE TABLE IF NOT EXISTS families (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                organisation_id UUID NOT NULL, name TEXT NOT NULL,
                created_at TIMESTAMPTZ DEFAULT NOW())"""))
        await c.execute(text("""
            CREATE TABLE IF NOT EXISTS family_members (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                family_id UUID NOT NULL, player_id UUID NOT NULL,
                relationship TEXT, created_at TIMESTAMPTZ DEFAULT NOW())"""))
        # The two indexes the lifespan adds (main.py); create_all makes neither, and
        # without the player one every family_members probe scans the unique index.
        await c.execute(text("CREATE INDEX IF NOT EXISTS ix_family_members_family ON family_members(family_id)"))
        await c.execute(text("CREATE INDEX IF NOT EXISTS ix_family_members_player ON family_members(player_id)"))
        await c.execute(text("TRUNCATE family_members, families"))
        # Every club gets one family per three players, three members each. Fixed ids,
        # so a control dump and a fixed dump compare byte for byte.
        await c.execute(text("""
            CREATE TEMP TABLE fp AS
            SELECT p.id, p.organisation_id oid,
                   (row_number() OVER (PARTITION BY p.organisation_id ORDER BY p.id) - 1) / 3 AS fno
              FROM players p"""))
        await c.execute(text("""
            CREATE TEMP TABLE fam AS
            SELECT oid, fno, md5(oid::text || '/' || fno)::uuid AS id
              FROM (SELECT DISTINCT oid, fno FROM fp) d"""))
        await c.execute(text("""
            INSERT INTO families (id, organisation_id, name)
            SELECT id, oid, 'Family ' || fno FROM fam"""))
        await c.execute(text("""
            INSERT INTO family_members (id, family_id, player_id)
            SELECT md5(fam.id::text || '/' || fp.id::text)::uuid, fam.id, fp.id FROM fp JOIN fam ON fam.oid = fp.oid AND fam.fno = fp.fno"""))
        await c.execute(text("ANALYZE families"))
        await c.execute(text("ANALYZE family_members"))
        n = (await c.execute(text("SELECT count(*) FROM families WHERE organisation_id = :o"),
                             {"o": str(ORG)})).scalar()
        print("families for the club under test:", n)


async def run_reports() -> dict:
    eng = create_async_engine(os.environ["DATABASE_URL"], connect_args={"server_settings": {"jit": "off"}})
    Session = async_sessionmaker(eng, expire_on_commit=False)
    out, secs = {}, {}
    async with Session() as s:
        for i, (target, sort_by, filters, ctx) in enumerate(REPORTS):
            t0 = time.perf_counter()
            r = await statlab.run_query(s, org_id=str(ORG), target=target, sort_by=sort_by, sort_dir="desc",
                                        limit=500, metric_filters=filters, filter_tree=None, context=dict(ctx))
            dt = time.perf_counter() - t0
            key = f"{i}:{target}:{sort_by}:{filters}:{ctx}"
            secs[key] = dt
            out[key] = [{k: (str(v) if v is not None else None) for k, v in row.items()} for row in r["rows"]]
            print(f"  {dt:6.2f}s  rows={len(out[key]):4d}  {target} {sort_by} {filters} {ctx}", flush=True)
    await eng.dispose()
    return {"rows": out, "secs": secs}


async def main() -> None:
    if not os.environ.get("REUSE"):
        await speed.build_and_seed()
    await seed_families()
    print("\n-- the Families reports --")
    res = await run_reports()
    bound = 10 ** 9 if os.environ.get("CONTROL") else BOUND_SECONDS
    for key, dt in res["secs"].items():
        check(f"inside {BOUND_SECONDS:.0f}s: {key}", dt < bound, f"{dt:.1f}s")
    check("every report returned rows", all(len(v) > 0 for v in res["rows"].values()))
    # The rates come from the covered halves: a non-null strike rate proves the
    # covered CTE matched the family's innings rather than silently matching none.
    sr = res["rows"][next(k for k in res["rows"] if "batting_strike_rate" in k)]
    check("strike rate is worked out for the families", any(r.get("batting_strike_rate") for r in sr))
    dump = os.environ.get("DUMP")
    if dump:
        Path(dump).write_text(json.dumps(res["rows"], sort_keys=True))
    print(f"\n{base.PASS} passed, {base.FAIL} failed")
    for f in base.FAILURES:
        print("  FAILED:", f)
    await base.engine.dispose()
    sys.exit(1 if base.FAIL else 0)


if __name__ == "__main__":
    asyncio.run(main())
