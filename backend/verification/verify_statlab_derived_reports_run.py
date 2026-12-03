"""Verification: two StatLab derived reports that used to fail on every run.

  * `opening_bat_and_bowl` named a CTE `both`, a reserved word in PostgreSQL, so the
    report could not be parsed: "syntax error at or near both".
  * `most_minutes_in_season` read the RAW `player_season_stats` table but built its scope
    clause on `pss.grade_id` / `pss.grade_label`, which only `v_effective_player_season_stats`
    has. Under any active scope (the club default that leaves juniors out is one) it failed
    with "column pss.grade_id does not exist".

Runs the shipped `statlab.run_derived` over verify_rate_coverage's schema and seed. The seed's
club has a junior grade, so the club DEFAULT scope is active, which is the case that failed.
Each "it returns the row" check sits beside one that the report can also return nothing
(another player, or a scope that leaves the row out), so a pass is not an always-empty report.

CONTROL: against the previous commit four of the six checks fail (each report's run with a scope,
reported as a failed check rather than a crash); the two that pass are the no-scope minutes read.

Run:  DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/bstest \
      python verification/verify_statlab_derived_reports_run.py
"""
from __future__ import annotations

import asyncio
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import verify_rate_coverage as base  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.services import grade_scope, statlab  # noqa: E402

check = base.check


async def derived(s, name, scope):
    ctx = {statlab._SCOPE_KEY: scope} if scope is not None else {}
    return (await statlab.run_derived(s, name=name, org_id=str(base.ORG), limit=100, context=ctx))["rows"]


async def attempt(s, label, name, scope):
    """Rows, or None after reporting the failure, so a control run counts instead of crashing."""
    try:
        return await derived(s, name, scope)
    except Exception as e:  # noqa: BLE001
        check(f"{label}: the report runs at all", False, f"{type(e).__name__}: {str(e)[:110]}")
        await s.rollback()
        return None


async def main() -> None:
    await base.build_schema()
    async with base.engine.begin() as conn:
        await conn.execute(text("ALTER TABLE games ADD COLUMN IF NOT EXISTS innings_totals JSONB"))
    async with base.Session() as s:
        await base.seed(s)
        # BAT's season total carries batting minutes (a CA figure); nobody else's does.
        await s.execute(text("UPDATE player_season_stats SET batting_minutes = 480 "
                             "WHERE player_id = :p AND season_id = :s"), {"p": base.BAT, "s": base.SEASON})
        # BOWL opens the batting AND bowls in innings 1 of the same match; BAT only bats.
        g = (await s.execute(text(
            "SELECT bs.game_id FROM bowling_spells bs WHERE bs.player_id = :p LIMIT 1"),
            {"p": base.BOWL})).scalar()
        await s.execute(text("INSERT INTO batting_innings (game_id, player_id, runs, balls, not_out, "
                             "innings_number, batting_position) VALUES (:g, :p, 12, 14, false, 1, 1)"),
                        {"g": g, "p": base.BOWL})
        await s.commit()

        default = await grade_scope.resolve_scope(s, base.ORG, None)
        check("seed: the club default scope is ACTIVE (the case that failed)", default.active is True)
        nothing = None
        junior_only = await grade_scope.resolve_scope(s, base.ORG, "junior")

        print("\n— Most batting minutes in a season —")
        rows = await attempt(s, "club default", "most_minutes_in_season", default)
        if rows is not None:
            check("club default: BAT's 480 minutes", [(r["player_id"], r["minutes"]) for r in rows]
                  == [(str(base.BAT), 480)], str(rows))
        rows = await attempt(s, "no scope", "most_minutes_in_season", nothing)
        if rows is not None:
            check("no scope: the same row", [r["minutes"] for r in rows] == [480], str(rows))
        rows = await attempt(s, "juniors only", "most_minutes_in_season", junior_only)
        if rows is not None:
            check("juniors only: a season total carries no grade, so it is a residual and stays; "
                  "the report still runs and names no one else",
                  all(r["player_id"] == str(base.BAT) for r in rows), str(rows))

        print("\n— Opening bat and bowl —")
        rows = await attempt(s, "club default", "opening_bat_and_bowl", default)
        if rows is not None:
            check("club default: BOWL opened both ways once, and nobody else is listed",
                  [(r["player_id"], r["occurrences"]) for r in rows] == [(str(base.BOWL), 1)], str(rows))
        rows = await attempt(s, "no scope", "opening_bat_and_bowl", nothing)
        if rows is not None:
            check("no scope: the same single row", [r["player_id"] for r in rows] == [str(base.BOWL)], str(rows))

    await base.engine.dispose()
    print(f"\n{base.PASS} passed, {base.FAIL} failed")
    if base.FAIL:
        for f in base.FAILURES:
            print("  -", f)
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
