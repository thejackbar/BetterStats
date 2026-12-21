"""StatLab reads a typed how-out, and lists every partnership of 0 newest first. Real Postgres.

Two asks from Piara Waters:

  1. A batter out for 0 whose how-out the card left blank was never a duck: every StatLab duck count
     needs a dismissal recorded. Once the club types one (`dismissal_overrides.save` and `apply`, the
     calls the match page's route makes), StatLab's per-game career table counts the duck and the
     caught dismissals report lists the catch. Nothing else about the batter moves (runs, innings,
     outs). The unfiltered career table sums Cricket Australia's own season totals and stays as CA
     has them.
  2. "How many times have we had a partnership of 0?" Partnerships filtered to Runs exactly 0 return
     only the stands of 0, and the list can now be sorted by date, newest first (`sort_extra`).

Runs the shipped `statlab.run_query` and `run_derived` over verify_rate_coverage's schema and seed,
whose ZERO player already holds an out for 0 with no dismissal stored (a 0 off 0). Control: on the
commit before, the module is absent (section 1 fails) and a partnership list cannot sort by date
(section 2 fails).

Run:  DATABASE_URL=postgresql+asyncpg://root@/dismissals_sl?host=/var/run/postgresql \
      python verification/verify_dismissal_overrides_statlab.py
"""
from __future__ import annotations

import asyncio
import sys
import uuid
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import verify_rate_coverage as base  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.services import statlab  # noqa: E402

check = base.check

MISSING: list[str] = []
try:
    from app.services import dismissal_overrides as do
    from app.services.dismissal_overrides_ddl import STATEMENTS as DO_DDL
except Exception as exc:   # a control run on the commit before
    MISSING.append(str(exc))
    DO_DDL = []


# A match filter puts the career table on the per-game rows. With none, it sums Cricket Australia's own
# season totals (`player_season_stats`), which a club's typing does not and should not change.
PER_GAME = {"date_from": "2000-01-01"}


async def career(s, pid, ctx=None) -> dict:
    res = await statlab.run_query(s, org_id=str(base.ORG), target="player_career", sort_by="ducks", sort_dir="desc",
                                  limit=50, metric_filters=None, filter_tree=None, context=dict(ctx or {}))
    return next((r for r in res["rows"] if str(r.get("player_id")) == str(pid)), {})


async def caught(s, pid):
    rows = (await statlab.run_derived(s, name="dismissal_caught", org_id=str(base.ORG), limit=100, context={}))["rows"]
    r = next((r for r in rows if str(r.get("player_id")) == str(pid)), None)
    return (r or {}).get("caught_count", 0)


async def zeros(s, sort_by) -> list:
    tree = {"type": "group", "op": "AND", "clauses": [{"type": "leaf", "field": "runs", "op": "eq", "value": "0"}]}
    res = await statlab.run_query(s, org_id=str(base.ORG), target="partnership_list", sort_by=sort_by, sort_dir="desc",
                                  limit=500, metric_filters=None, filter_tree=tree, context={})
    return [(r["runs"], str(r["played_at"])[:10]) for r in res["rows"]]


async def shipped_fielding_view() -> None:
    """`_view_ddl` reads views out of migration text, and `superseded_ddl` builds the fielding view in
    Python (with migration 424's `sub_only`), so the harness copy lacks a column StatLab's career table
    reads. Put the shipped definition in place, with the tables it reads."""
    from app.services import game_exclusion_ddl as gx
    from app.services import stat_exclusion_ddl as sx
    from app.services import superseded_ddl as sd
    view = next(v for v in sd.PER_INNINGS_VIEWS if "VIEW v_effective_fielding_stats" in v)
    async with base.engine.begin() as conn:
        for st in list(gx.STATEMENTS) + list(sx.STATEMENTS):
            async with conn.begin_nested():
                await conn.execute(text(st))
        for col in ("superseded_by_game_id UUID", "pair_prefers_import BOOLEAN"):
            await conn.execute(text(f"ALTER TABLE manual_games ADD COLUMN IF NOT EXISTS {col}"))
        await conn.execute(text("DROP VIEW IF EXISTS v_effective_fielding_stats CASCADE"))
        await conn.execute(text(view.replace("OR REPLACE ", "")))


async def main() -> None:
    await base.build_schema()
    async with base.engine.begin() as conn:
        await conn.execute(text("ALTER TABLE games ADD COLUMN IF NOT EXISTS innings_totals JSONB"))
        for stmt in DO_DDL:
            await conn.execute(text(stmt))
    await shipped_fielding_view()
    async with base.Session() as s:
        await base.seed(s)
        await s.commit()

    print("\n1. A typed how-out reaches StatLab")
    async with base.Session() as s:
        g = (await s.execute(text(
            "SELECT game_id, batting_position FROM batting_innings WHERE player_id = :p AND runs = 0 AND balls = 0"),
            {"p": base.ZERO})).first()
        before = await career(s, base.ZERO, PER_GAME)
        before_ca = await career(s, base.ZERO)
        c0 = await caught(s, base.ZERO)
    check("ZERO's 0 off 0 is stored with no dismissal", g is not None)
    check("before: StatLab's per-game career table counts no duck for ZERO", before.get("ducks") == 0,
          str(before.get("ducks")))
    check("before: no caught dismissal either", c0 == 0, str(c0))
    if MISSING:
        check("the dismissal overrides exist", False, MISSING[0])
    else:
        async with base.Session() as s:
            row, errors = do.clean({"method": "c", "fielder_name": "A Keeper", "bowler_name": "A Bowler"})
            await do.save(s, base.ORG, None, g.game_id, 1, g.batting_position, row,
                          {"playerShortName": "Z Zero", "dismissalText": ""}, base.ZERO)
            n = await do.apply(s, base.ORG, g.game_id)
            await s.commit()
        check("the typed catch is written to the stored row", n == 1 and not errors, f"{n} {errors}")
        async with base.Session() as s:
            after = await career(s, base.ZERO, PER_GAME)
            after_ca = await career(s, base.ZERO)
            c1 = await caught(s, base.ZERO)
        check("StatLab's per-game career table now counts ZERO's duck", after.get("ducks") == 1,
              str(after.get("ducks")))
        check("the unfiltered table still reads Cricket Australia's season total, which typing does not change",
              before_ca.get("ducks") == after_ca.get("ducks") == 0, f"{before_ca.get('ducks')} {after_ca.get('ducks')}")
        check("and the caught dismissals report lists the catch", c1 == 1, str(c1))
        check("runs, innings and not outs do not move",
              all(after.get(k) == before.get(k) for k in ("runs", "batting_innings", "not_outs")),
              str({k: (before.get(k), after.get(k)) for k in ("runs", "batting_innings", "not_outs")}))

    print("\n2. Partnerships of 0")
    async with base.Session() as s:
        gids = []
        for d in (date(2025, 10, 4), date(2025, 12, 20), date(2025, 11, 8)):
            gid = uuid.uuid4()
            await s.execute(text("INSERT INTO games (id, grade_id, played_at, venue, result, match_format) "
                                 "VALUES (:i, :g, :d, 'Home Oval', 'WIN', 'One Day')"),
                            {"i": gid, "g": base.GRADE, "d": d})
            for p in (base.BAT, base.RECORD):
                await s.execute(text("INSERT INTO game_appearances (game_id, player_id) VALUES (:g, :p)"),
                                {"g": gid, "p": p})
            gids.append(gid)
        for gid, wkt, runs in ((gids[0], 1, 0), (gids[1], 1, 0), (gids[2], 1, 25), (gids[2], 2, 0)):
            await s.execute(text(
                "INSERT INTO partnerships (game_id, innings_number, wicket_number, batter1_id, batter2_id, runs, "
                " is_club_innings) VALUES (:g, 1, :w, :a, :b, :r, true)"),
                {"g": gid, "w": wkt, "a": base.BAT, "b": base.RECORD, "r": runs})
        await s.commit()
    async with base.Session() as s:
        schema_sorts = statlab.schema()["targets"]["partnership_list"]["sorts"]
        by_runs = await zeros(s, "runs")
        try:
            by_date = await zeros(s, "played_at")
        except Exception as e:  # noqa: BLE001
            await s.rollback()
            by_date = f"error: {e!s:.150}"
    check("Runs exactly 0 returns only the three stands of 0", sorted(r for r, _ in by_runs) == [0, 0, 0], str(by_runs))
    check("a partnership list can be sorted by date (the page offers it)",
          "played_at" in schema_sorts, str(schema_sorts))
    check("sorted by date, newest first", by_date == [(0, "2025-12-20"), (0, "2025-11-08"), (0, "2025-10-04")],
          str(by_date))


if __name__ == "__main__":
    asyncio.run(main())
    print(f"\n{base.PASS} passed, {base.FAIL} failed")
    sys.exit(1 if base.FAIL else 0)
