"""The season view at platform scale: one club's season totals in a fraction of a second, rows unchanged.

Every leaderboard, the record book (`_club_pss`), StatLab and milestones read
`v_effective_player_season_stats` for one club's players. Two laterals in it ran once per season
row and did real work for every row:

  * `sx` (a match the club left out of its stats, v9.162.1) read the player's whole batting and
    bowling history before its own `WHERE EXISTS` threw the result away, because Postgres pulled
    that EXISTS up into a semi-join. With not one exclusion on the platform, one club's 5,600 season
    rows cost ~10s, and the record book and the leaderboards went from ~3.7s to ~12s.
  * `rsv` (reserve games) walked every game of the season and probed the team sheet for each,
    134,000 probes and ~3.2s for the same club, to find the rare reserve.

This builds the StatLab platform database (36,000 games, 790,000 innings, 474,000 season rows, one
club among 60) with production's join indexes, and checks:

  * the club's season totals come back inside the bound, with no exclusion anywhere;
  * the `sx` gate is a one-time filter and its laterals are never executed;
  * the reserve lateral reads no more than a few team-sheet rows per season row;
  * the same holds, and rows are byte-identical to the control dump, with exclusions, reserves and
    called-off games in the data (DUMP=path writes the rows; compare with `cmp`). The messy rows are
    written once, so a REUSE run reads exactly what the first run did.

Run (builds in about three minutes; REUSE=1 skips the build):
  DATABASE_URL=postgresql+asyncpg://postgres@/sv_verify?host=/tmp\\&port=5439 \\
  DUMP=new.tsv python verification/verify_season_view_speed.py

Control: check out the previous `services/superseded_ddl.py`, then
  CONTROL=1 REUSE=1 DUMP=old.tsv python verification/verify_season_view_speed.py
CONTROL=1 relaxes the bound so the old views run to completion; the plan checks still FAIL on the old
views (no one-time filter; 147 to 240 sheet reads per season row) and the two dumps must be identical.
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
from sqlalchemy.ext.asyncio import create_async_engine

import verify_statlab_speed as statlab_seed
from app.services import superseded_ddl

base = statlab_seed.base
check = base.check
ORG, OPP = base.ORG, base.OPP
BOUND_SECONDS = 1.5

# Migrations 022, 067, 104, 167: create_all does not make them, and without them every
# timing here measures a database production does not have (rule 14b in the stats guide).
PROD_INDEXES = [
    "CREATE INDEX IF NOT EXISTS ix_batting_innings_player ON batting_innings (player_id)",
    "CREATE INDEX IF NOT EXISTS ix_batting_innings_game ON batting_innings (game_id)",
    "CREATE INDEX IF NOT EXISTS ix_bowling_spells_player ON bowling_spells (player_id)",
    "CREATE INDEX IF NOT EXISTS ix_bowling_spells_game ON bowling_spells (game_id)",
    "CREATE INDEX IF NOT EXISTS ix_fielding_stats_player ON fielding_stats (player_id)",
    "CREATE INDEX IF NOT EXISTS ix_fielding_stats_game ON fielding_stats (game_id)",
    "CREATE INDEX IF NOT EXISTS ix_games_grade ON games (grade_id)",
    "CREATE INDEX IF NOT EXISTS ix_game_appearances_player ON game_appearances (player_id)",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_grade_season_grassroots ON grades (season_id, grassroots_id)",
    "CREATE INDEX IF NOT EXISTS idx_games_home_org_id ON games (home_org_id) WHERE home_org_id IS NOT NULL",
    "CREATE INDEX IF NOT EXISTS idx_games_away_org_id ON games (away_org_id) WHERE away_org_id IS NOT NULL",
]

# The data that makes the laterals do something: reserves (lines removed), named-only players,
# called-off and abandoned games, fielding lines, and matches the club left out (plus a restored one).
MESSY = [
    """CREATE TEMP TABLE rv AS SELECT ga.game_id, ga.player_id FROM game_appearances ga
       JOIN players p ON p.id = ga.player_id
       WHERE p.organisation_id IN (:org, :opp) AND hashtext(ga.game_id::text || ga.player_id::text) % 40 = 0""",
    "UPDATE game_appearances ga SET is_reserve = TRUE FROM rv WHERE rv.game_id = ga.game_id AND rv.player_id = ga.player_id",
    "DELETE FROM batting_innings bi USING rv WHERE rv.game_id = bi.game_id AND rv.player_id = bi.player_id",
    "DELETE FROM bowling_spells bs USING rv WHERE rv.game_id = bs.game_id AND rv.player_id = bs.player_id",
    """CREATE TEMP TABLE named_only AS SELECT ga.game_id, ga.player_id FROM game_appearances ga
       WHERE hashtext(ga.player_id::text || ga.game_id::text) % 30 = 1""",
    "DELETE FROM batting_innings bi USING named_only n WHERE n.game_id = bi.game_id AND n.player_id = bi.player_id",
    "DELETE FROM bowling_spells bs USING named_only n WHERE n.game_id = bs.game_id AND n.player_id = bs.player_id",
    "UPDATE games SET ca_called_off = TRUE WHERE hashtext(id::text) % 50 = 0",
    "UPDATE games SET status = 'ABANDONED' WHERE hashtext(id::text) % 97 = 3",
    "UPDATE games SET status = 'CANCELLED' WHERE hashtext(id::text) % 101 = 5",
    """INSERT INTO fielding_stats (game_id, player_id, catches, catches_wk, run_outs, stumpings)
       SELECT bi.game_id, bi.player_id, 1, 0, 0, 0 FROM batting_innings bi
       WHERE hashtext(bi.game_id::text || bi.player_id::text) % 9 = 0""",
    """INSERT INTO fielding_stats (game_id, player_id, catches, catches_wk, run_outs, stumpings)
       SELECT ga.game_id, ga.player_id, 1, 0, 1, 0 FROM game_appearances ga
       WHERE NOT EXISTS (SELECT 1 FROM batting_innings b WHERE b.game_id = ga.game_id AND b.player_id = ga.player_id)
         AND hashtext(ga.game_id::text || ga.player_id::text) % 4 = 0""",
    "ANALYZE",
]
# Always put back after the clean read deletes them, so a REUSE run sees the same exclusions.
EXCLUSIONS = [
    """INSERT INTO game_stat_exclusions (organisation_id, game_id)
       SELECT :org, g.id FROM games g WHERE g.home_org_id = :org OR g.away_org_id = :org ORDER BY g.id LIMIT 25""",
    """INSERT INTO game_stat_exclusions (organisation_id, game_id, restored_at)
       SELECT :opp, g.id, now() FROM games g WHERE g.away_org_id = :opp ORDER BY g.id LIMIT 5""",
    "ANALYZE game_stat_exclusions",
]


def walk(node: dict):
    yield node
    for child in node.get("Plans", []):
        yield from walk(child)


def sx_gate(plan: dict) -> tuple[bool, int]:
    """(the gate is a one-time filter, how many times anything under it ran)."""
    for n in walk(plan):
        if "CASE WHEN" in (n.get("One-Time Filter") or ""):
            # The gate's own two lookups are InitPlans and run once per row by design; what must
            # not run is the laterals below it (the node's ordinary children).
            laterals = [c for c in n.get("Plans", []) if c.get("Parent Relationship") not in ("InitPlan", "SubPlan")]
            return True, max((d.get("Actual Loops", 0) for c in laterals for d in walk(c)), default=0)
    return False, -1


def sheet_probes(plan: dict) -> int:
    """Rows read from `game_appearances` by index, all nodes summed (rows x loops)."""
    total = 0
    for n in walk(plan):
        if n.get("Relation Name") == "game_appearances" and "Index" in n.get("Node Type", ""):
            total += n.get("Actual Loops", 0) * max(n.get("Actual Rows", 0), 1)
    return total


async def apply_views(conn) -> None:
    for st in superseded_ddl.STATEMENTS:
        await conn.execute(text(st))


async def read_club(eng, ids: list[str], label: str, bound: float) -> str:
    sql = ("SELECT * FROM v_effective_player_season_stats pss "
           "WHERE pss.player_id = ANY(CAST(:ids AS uuid[]))")
    async with eng.connect() as c:
        t0 = time.perf_counter()
        rows = (await c.execute(text(sql + " ORDER BY player_id, season_id, source, grade_id, grade_label NULLS FIRST"),
                                {"ids": ids})).all()
        dt = time.perf_counter() - t0
        plan = (await c.execute(text("EXPLAIN (ANALYZE, FORMAT JSON) " + sql), {"ids": ids})).scalar()
    plan = plan[0]["Plan"] if isinstance(plan, list) else json.loads(plan)[0]["Plan"]
    print(f"  {dt:6.2f}s  rows={len(rows)}  {label}")
    if bound < 10 ** 9:
        check(f"{label}: inside {BOUND_SECONDS}s", dt < bound, f"{dt:.2f}s")
    gated, under = sx_gate(plan)
    check(f"{label}: the exclusions lateral is gated by a one-time filter", gated)
    probes = sheet_probes(plan)
    per_row = probes / max(len(rows), 1)
    # Every team-sheet read in the view, the legitimate ones included (a reserve season reads the
    # player's own sheets for `held_games`). The old plan read one sheet per game of the season,
    # 147 to 240 a row here; the new one reads 3 to 9.
    check(f"{label}: few team-sheet reads per season row", per_row < 25, f"{per_row:.1f} per row")
    return gated, under, "\n".join("\t".join("" if v is None else str(v) for v in r) for r in rows)


async def main() -> None:
    eng = create_async_engine(os.environ["DATABASE_URL"], connect_args={"server_settings": {"jit": "off"}})
    if not os.environ.get("REUSE"):
        await statlab_seed.build_and_seed()
        async with eng.begin() as c:
            for st in PROD_INDEXES:
                await c.execute(text(st))
            await c.execute(text("ANALYZE"))
    async with eng.begin() as c:
        await c.execute(text("DELETE FROM game_stat_exclusions"))
        await apply_views(c)
        ids = [str(r[0]) for r in (await c.execute(
            text("SELECT id FROM players WHERE organisation_id = :o"), {"o": ORG})).all()]
    bound = 10 ** 9 if os.environ.get("CONTROL") else BOUND_SECONDS

    # "Clean" means no exclusion anywhere; on a REUSE run the reserves of an earlier run are still in.
    print("\n-- clean data: no exclusion on the platform --")
    gated, under, _ = await read_club(eng, ids, "clean", bound)
    check("clean: nothing under the gate ran", gated and under == 0, f"loops={under}")

    print("\n-- messy data: reserves, called-off games, 25 matches excluded --")
    async with eng.begin() as c:
        # The messy rows go in once; a REUSE run (the control) reads the very same data.
        if not (await c.execute(text("SELECT EXISTS (SELECT 1 FROM game_appearances WHERE is_reserve)"))).scalar():
            for st in MESSY:
                await c.execute(text(st), {"org": ORG, "opp": OPP})
        for st in EXCLUSIONS:
            await c.execute(text(st), {"org": ORG, "opp": OPP})
        noise = [str(r[0]) for r in (await c.execute(
            text("SELECT p.id FROM players p JOIN organisations o ON o.id = p.organisation_id "
                 "WHERE o.id = :opp OR o.slug = 'club-7'"), {"opp": OPP})).all()]
    # Timing reported, not bound: this club has 25 matches excluded, so the lateral does real work.
    _, _, dump = await read_club(eng, ids + noise, "messy", 10 ** 9)
    if os.environ.get("DUMP"):
        Path(os.environ["DUMP"]).write_text(dump)
    await eng.dispose()
    print(f"\n{base.PASS} passed, {base.FAIL} failed")
    for f in base.FAILURES:
        print("  FAILED:", f)
    sys.exit(1 if base.FAIL else 0)


if __name__ == "__main__":
    asyncio.run(main())
