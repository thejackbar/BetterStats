"""StatLab's "Not out" dismissal filter counts the same not outs as the Not Outs column.

Payneham (Dec 2026): Lily Thompson's career read 38 not outs in StatLab, and with the Dismissal filter
set to "Not out" it read 4. The column counts the `not_out` flag, which is true for a plain not out, a
retired not out and a retired hurt (services/dismissal.py), and which a club's own scorecard sets with a
BLANK dismissal text. The filter compared the text with the literal 'not out', so it kept only Cricket
Australia's plain not outs.

Runs the SHIPPED StatLab query over the effective views against a real Postgres. Her innings are seeded
the three ways a real database holds them: CA text 'not out', CA text 'retired not out', and a club
scorecard with a blank dismissal. Checks:

  * unfiltered, the column counts every not-out innings (the figure the profile shows);
  * filtered to Not out, the same innings are kept, so Inns equals Not Outs and Runs are the same runs;
  * the multi-select `dismissals` filter agrees with the single one;
  * a real dismissal is not in the Not out filter, and Not out is not in the Bowled filter;
  * a retired OUT (a genuine dismissal) is not a not out, and a did-not-bat row is never counted.

Run:
  DATABASE_URL=postgresql+asyncpg://postgres@/betterstats_verify?host=/tmp&port=5439 \
  python verification/verify_statlab_not_out_filter.py

CONTROL: on the code before the fix the filtered not-out count is 1 of the 4 seeded not outs.
"""
from __future__ import annotations

import asyncio
import sys
import uuid
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import verify_retired_not_out as vr  # noqa: E402  (its schema builder and session)
from sqlalchemy import text  # noqa: E402

ORG, SEASON, GRADE = vr.ORG, vr.SEASON, vr.GRADE
LILY = uuid.uuid4()
MANUAL_SEASON = uuid.uuid4()
check = vr.check

# (runs, stored dismissal text, not_out flag the writer sets, did_not_bat)
CA_INNINGS = [
    (15, "not out", True, False),
    (7, "retired not out", True, False),
    (4, "retired hurt", True, False),
    (21, "b", False, False),
    (9, "c", False, False),
    (0, "retired", False, False),     # retired OUT: a dismissal, never a not out
    (0, "", False, True),             # did not bat
]
CLUB_CARD = [(12, "", True), (3, "b", False)]   # a club scorecard: a blank dismissal on a not out


async def seed(session) -> None:
    async def ex(sql, **kw):
        await session.execute(text(sql), kw)

    await ex("INSERT INTO players (id, organisation_id, name) VALUES (:i, :o, 'Thompson, Lily')", i=LILY, o=ORG)
    for n, (runs, dt, no, dnb) in enumerate(CA_INNINGS):
        g = uuid.uuid4()
        await ex("INSERT INTO games (id, grade_id, played_at, venue, result, match_format, home_team, away_team, "
                 "home_org_id, opp_club_name) VALUES (:i, :g, :d, 'Oval', 'WIN', 'One Day', "
                 "'Payneham Cricket Club', 'Rivals', :o, 'Rivals')", i=g, g=GRADE, d=date(2025, 11, 1 + n), o=ORG)
        await ex("INSERT INTO batting_innings (game_id, player_id, runs, balls, not_out, dismissal_type, "
                 "innings_number, batting_position, did_not_bat) VALUES (:g, :p, :r, 20, :n, :d, 1, 3, :dnb)",
                 g=g, p=LILY, r=runs, n=no, d=dt or None, dnb=dnb)
        await ex("INSERT INTO game_appearances (game_id, player_id) VALUES (:g, :p)", g=g, p=LILY)
    for n, (runs, dt, no) in enumerate(CLUB_CARD):
        mg = uuid.uuid4()
        await ex("INSERT INTO manual_games (id, organisation_id, season_id, grade_id, played_at, home_team, "
                 "away_team, opposition) VALUES (:i, :o, :s, :g, :d, 'Payneham', 'Rivals', 'Rivals')",
                 i=mg, o=ORG, s=SEASON, g=GRADE, d=date(2025, 12, 1 + n))
        await ex("INSERT INTO manual_batting_innings (manual_game_id, player_id, innings_number, runs, balls, "
                 "dismissal_type, not_out, did_not_bat) VALUES (:g, :p, 1, :r, 20, :d, :n, false)",
                 g=mg, p=LILY, r=runs, d=dt or None, n=no)
    await session.commit()


async def lily(session, **ctx) -> dict:
    from app.services import statlab
    rows = await statlab.query_player_season(
        session, org_id=str(ORG), sort_by="runs", sort_dir="desc", limit=50,
        metric_filters=None, filter_tree=None, context={"season_id": str(SEASON), **ctx})
    out = {"runs": 0, "inns": 0, "no": 0}
    for r in rows:
        if str(r.get("player_id")) == str(LILY):
            out["runs"] += int(r["runs"] or 0)
            out["inns"] += int(r["batting_innings"] or 0)
            out["no"] += int(r["not_outs"] or 0)
    return out


async def main() -> int:
    await vr.build_schema()
    # main's lifespan also runs these (v9.176+: the fielding view reads game_exclusions.sub_only)
    from app.services.game_exclusion_ddl import STATEMENTS as GX_STATEMENTS
    from app.services.superseded_ddl import STATEMENTS as VIEW_STATEMENTS
    async with vr.engine.begin() as conn:
        for stmt in list(GX_STATEMENTS) + list(VIEW_STATEMENTS):
            await conn.execute(text(stmt))
    async with vr.Session() as session:
        await vr.seed(session)
        await seed(session)
        want_no = sum(1 for _, _, no, dnb in CA_INNINGS if no and not dnb) + sum(1 for _, _, no in CLUB_CARD if no)
        want_runs = sum(r for r, _, no, dnb in CA_INNINGS if no and not dnb) + sum(r for r, _, no in CLUB_CARD if no)

        print("\n-- unfiltered: the Not Outs column")
        base = await lily(session)
        check(f"the column counts every not-out innings ({want_no}: plain, retired not out, retired hurt, blank club card)",
              base["no"] == want_no, str(base))

        print("\n-- the Dismissal filter set to Not out")
        f = await lily(session, dismissal="not out")
        check(f"it keeps every one of them: {want_no} innings, all of them not outs", f["inns"] == want_no and f["no"] == want_no, str(f))
        check(f"and their runs ({want_runs}), so the filter and the column agree", f["runs"] == want_runs, str(f))
        m = await lily(session, dismissals=["not out"])
        check("the multi-select filter reads the same as the single one", m == f, f"{m} vs {f}")

        print("\n-- the other filters are not disturbed")
        b = await lily(session, dismissal="bowled")
        check("Bowled keeps only the two bowled innings (21 and 3 runs) and no not out", b["inns"] == 2 and b["runs"] == 24 and b["no"] == 0, str(b))
        both = await lily(session, dismissals=["not out", "bowled"])
        check("Not out and Bowled together keep both groups", both["inns"] == want_no + 2 and both["no"] == want_no, str(both))
        check("a retired OUT is not a not out, and a did-not-bat row is never counted", f["inns"] == want_no, str(f))

    print(f"\n{vr.PASS} passed, {vr.FAIL} failed")
    await vr.engine.dispose()
    return 0 if vr.FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
