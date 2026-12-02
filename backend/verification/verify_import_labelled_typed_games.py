"""A season sheet that names ONE team is settled against the typed games, like any other sheet.

Reported by Payneham (Dec 2026): 2000/01 read 20 to 28 matches for players who played 12 or 13.
The club uploaded "2000 1XI.csv" (every row labelled "1XI") in August, and the CSFW scorecards were
typed in afterwards. The reconciler settles a sheet against the club's typed games only when it is a
whole-book sheet (two or more team labels, or a cut-off year). A sheet with ONE label is compared with
Cricket Australia's record for a grade of exactly that name, "1XI" is no grade's name, and Cricket
Australia holds nothing for 2000/01, so the sheet counted in full on top of the games it summarised.

Runs the SHIPPED `reconcile_imported_totals` over the app's own view DDL (`superseded_ddl.STATEMENTS`)
and the pure helpers the import preview shares with the commit. Two clubs:

  * PAYNEHAM-like: one label "1XI", which names no grade of the club (its grades are "1st XI", "2nd XI").
    The sheet is compared with the season's games in every grade.
  * LABELLED: one label "1st XI", which IS a grade of the club. The sheet is compared with that grade's
    games only, so it is never netted off 2nd XI games.

THE CONTROL RUN is this file against the previous commit: `typed_for_label` is read through `getattr`
and reports as absent, and the totals checks fail on exactly the doubling (20 games where there are 12).

Run:
  DATABASE_URL=postgresql+asyncpg://postgres@/betterstats_verify?host=/tmp&port=5439 \
  python verification/verify_import_labelled_typed_games.py
"""
from __future__ import annotations

import asyncio
import os
import sys
import uuid
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("SECRET_KEY", "verify-secret-key-for-tests-only")

from sqlalchemy import text

import verify_records_timing as base
from app.models.db import ImportBatch, ImportedStat
from app.services import import_reconcile as recon
from app.services import superseded_ddl

PASS = FAIL = 0
FAILURES: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  ok   {label}")
    else:
        FAIL += 1
        FAILURES.append(label + (f" -- {detail}" if detail else ""))
        print(f"  FAIL {label}" + (f" -- {detail}" if detail else ""))


def u(prefix: str, n: int) -> uuid.UUID:
    return uuid.UUID(f"{prefix}000000-0000-0000-0000-{n:012d}")


PAY, LAB = u("d1", 1), u("d1", 2)
S_PAY, S_PAY2, S_LAB = u("d2", 1), u("d2", 2), u("d2", 3)
G_PAY1, G_PAY2, G_PAY1B, G_LAB1, G_LAB2 = (u("d3", n) for n in range(1, 6))
P_SAME, P_SURPLUS, P_ONLY, P_OTHERSEASON = (u("d4", n) for n in range(1, 5))
Q_EXACT, Q_NOFIRST = u("d5", 1), u("d5", 2)


async def ex(session, sql, **kw):
    await session.execute(text(sql), kw)


async def type_games(session, org, player, season, grade, n, runs_each, start):
    """`n` hand-entered games for a player, each a single batting innings."""
    for i in range(n):
        mg = uuid.uuid4()
        await ex(session,
                 "INSERT INTO manual_games (id, organisation_id, season_id, grade_id, played_at, match_format) "
                 "VALUES (:i, :o, :s, :g, :d, 'One Day')",
                 i=mg, o=org, s=season, g=grade, d=date.fromordinal(start.toordinal() + 7 * i))
        await ex(session,
                 "INSERT INTO manual_batting_innings (manual_game_id, player_id, innings_number, batting_position, "
                 " runs, balls, not_out, did_not_bat) VALUES (:g, :p, 1, 3, :r, 30, false, false)",
                 g=mg, p=player, r=runs_each)


def sheet_row(org, batch, player, season, label, games, runs, innings):
    return ImportedStat(organisation_id=org, import_batch_id=batch, player_id=player, scope="season",
                        season_id=season, season_label="2000/01", grade_label=label,
                        games_played=games, batting_innings=innings, batting_runs=runs, is_prior_bucket=False)


async def totals(player):
    async with base.Session() as s:
        r = (await s.execute(text(
            "SELECT COALESCE(SUM(matches), 0), COALESCE(SUM(batting_innings), 0), COALESCE(SUM(runs), 0) "
            "FROM v_effective_player_season_stats WHERE player_id = :p"), {"p": player})).one()
    return tuple(int(x) for x in r)


async def main() -> None:
    await base.build_schema()
    async with base.engine.begin() as conn:
        for stmt in superseded_ddl.STATEMENTS:
            await conn.execute(text(stmt))
    async with base.Session() as s:
        for oid, nm, slug in ((PAY, "Payneham-like", "pay-like"), (LAB, "Labelled", "lab-like")):
            await ex(s, "INSERT INTO organisations (id, name, slug, is_active) VALUES (:i, :n, :s, true)",
                     i=oid, n=nm, s=slug)
        for sid, org, nm, yr in ((S_PAY, PAY, "Summer 2000/01", 2000), (S_PAY2, PAY, "Summer 2001/02", 2001),
                                 (S_LAB, LAB, "Summer 2000/01", 2000)):
            await ex(s, "INSERT INTO seasons (id, organisation_id, name, year) VALUES (:i, :o, :n, :y)",
                     i=sid, o=org, n=nm, y=yr)
        for gid, sid, nm in ((G_PAY1, S_PAY, "1st XI"), (G_PAY2, S_PAY, "2nd XI"), (G_PAY1B, S_PAY2, "1st XI"),
                             (G_LAB1, S_LAB, "1st XI"), (G_LAB2, S_LAB, "2nd XI")):
            await ex(s, "INSERT INTO grades (id, season_id, name, grassroots_id, category, categories) "
                        "VALUES (:i, :s, :n, :g, 'senior', ARRAY['senior'])", i=gid, s=sid, n=nm, g=str(gid))
        for pid, org, nm in ((P_SAME, PAY, "Same, Sam"), (P_SURPLUS, PAY, "Surplus, Sid"), (P_ONLY, PAY, "Only, Olly"),
                             (P_OTHERSEASON, PAY, "Other, Ozzy"), (Q_EXACT, LAB, "Exact, Ed"), (Q_NOFIRST, LAB, "Nofirst, Nat")):
            await ex(s, "INSERT INTO players (id, organisation_id, name, grassroots_id, status) "
                        "VALUES (:i, :o, :n, :g, 'active')", i=pid, o=org, n=nm, g=str(pid))
        pb, lb = uuid.uuid4(), uuid.uuid4()
        s.add(ImportBatch(id=pb, organisation_id=PAY, status="committed"))
        s.add(ImportBatch(id=lb, organisation_id=LAB, status="committed"))
        await s.flush()

        # PAYNEHAM-like, label "1XI" (no grade of that name). SAME: the sheet is the 1st XI part of the games.
        s.add(sheet_row(PAY, pb, P_SAME, S_PAY, "1XI", 8, 120, 8))
        await type_games(s, PAY, P_SAME, S_PAY, G_PAY1, 8, 15, date(2000, 10, 7))
        await type_games(s, PAY, P_SAME, S_PAY, G_PAY2, 4, 20, date(2001, 1, 6))
        # SURPLUS: the sheet holds 15 games and 150 runs, the club typed 13 games and 130 runs.
        s.add(sheet_row(PAY, pb, P_SURPLUS, S_PAY, "1XI", 15, 150, 15))
        await type_games(s, PAY, P_SURPLUS, S_PAY, G_PAY1, 13, 10, date(2000, 10, 7))
        # ONLY: a sheet row nobody typed a game for. It is the only record, so it stays.
        s.add(sheet_row(PAY, pb, P_ONLY, S_PAY, "1XI", 3, 30, 3))
        # OTHERSEASON: games typed in a season the sheet never names do not absorb the sheet's.
        s.add(sheet_row(PAY, pb, P_OTHERSEASON, S_PAY, "1XI", 2, 20, 2))
        await type_games(s, PAY, P_OTHERSEASON, S_PAY2, G_PAY1B, 5, 10, date(2001, 10, 6))

        # LABELLED, label "1st XI" (a grade of the club). EXACT: 6 sheet games, 6 typed 1st XI plus 3 typed 2nd XI.
        s.add(sheet_row(LAB, lb, Q_EXACT, S_LAB, "1st XI", 6, 90, 6))
        await type_games(s, LAB, Q_EXACT, S_LAB, G_LAB1, 6, 15, date(2000, 10, 7))
        await type_games(s, LAB, Q_EXACT, S_LAB, G_LAB2, 3, 20, date(2001, 1, 6))
        # NOFIRST: the sheet's 1st XI games, and only 2nd XI games typed. Different games, so both count.
        s.add(sheet_row(LAB, lb, Q_NOFIRST, S_LAB, "1st XI", 5, 75, 5))
        await type_games(s, LAB, Q_NOFIRST, S_LAB, G_LAB2, 4, 20, date(2001, 1, 6))
        await s.commit()

    await recon.reconcile_imported_totals(str(PAY))
    await recon.reconcile_imported_totals(str(LAB))

    print("\n-- a label that names no grade of the club (Payneham's 1XI) --")
    t = await totals(P_SAME)
    check("SAME: 12 games (8 first XI + 4 second XI), not 20", t[0] == 12, f"{t}")
    check("SAME: 200 runs (120 + 80), not 320", t[2] == 200, f"{t}")
    check("SAME: 12 innings, not 20", t[1] == 12, f"{t}")
    t = await totals(P_SURPLUS)
    check("SURPLUS: what the sheet holds beyond the games stays, 15 games not 28", t[0] == 15, f"{t}")
    check("SURPLUS: and its 20 runs (150, not 280)", t[2] == 150, f"{t}")
    async with base.Session() as s:
        lab = (await s.execute(text(
            "SELECT grade_label, matches FROM import_effective_deltas WHERE player_id = :p AND scope = 'season'"),
            {"p": P_SURPLUS})).all()
        career = (await s.execute(text(
            "SELECT COUNT(*) FROM import_effective_deltas WHERE player_id IN (:a, :b) AND scope = 'career'"),
            {"a": P_SAME, "b": P_SURPLUS})).scalar()
    check("SURPLUS: the leftover keeps the sheet's team label (it shows under a grade filter)",
          [(r[0], int(r[1])) for r in lab] == [("1XI", 2)], f"{lab}")
    check("neither leaves a catch-all career row", career == 0, f"{career} career rows")
    t = await totals(P_ONLY)
    check("ONLY: a sheet row nobody typed a game for is kept (3 games)", t[0] == 3, f"{t}")
    t = await totals(P_OTHERSEASON)
    check("OTHERSEASON: games typed in a season the sheet never names do not absorb it (2 + 5)", t[0] == 7, f"{t}")

    print("\n-- a label that IS a grade of the club (1st XI) --")
    t = await totals(Q_EXACT)
    check("EXACT: 9 games (6 first XI + 3 second XI), not 15", t[0] == 9, f"{t}")
    check("EXACT: 150 runs (90 + 60), not 240", t[2] == 150, f"{t}")
    t = await totals(Q_NOFIRST)
    check("NOFIRST: the sheet's 5 first XI games are NOT netted off 4 second XI games (9)", t[0] == 9, f"{t}")
    check("NOFIRST: 155 runs (75 + 80)", t[2] == 155, f"{t}")

    print("\n-- the pure helpers the preview shares with the commit --")
    pure = getattr(recon, "typed_for_label", None)
    if pure is None:
        check("typed_for_label exists", False, "ABSENT")
    else:
        a, b = uuid.uuid4(), uuid.uuid4()
        first = recon.accumulate(None, {"matches": 8, "runs": 120})
        second = recon.accumulate(None, {"matches": 4, "runs": 80})
        grades = {a: {frozenset({"1st xi"}): first, frozenset({"2nd xi"}): second}}
        known = {"1st xi", "2nd xi"}
        got = pure(grades, "1XI", known)
        check("an unknown label reads every grade (12 games)", got and got[a]["matches"] == 12, f"{got}")
        got = pure(grades, "1st XI", known)
        check("a known label reads that grade only (8 games)", got and got[a]["matches"] == 8, f"{got}")
        got = pure(grades, "3rd XI", known | {"3rd xi"})
        check("a known label with no games in the season reads nothing", got is None or a not in got, f"{got}")
        check("no typed games reads nothing", pure(None, "1XI", known) is None and pure({}, "1XI", known) is None)
        got = pure(grades, "1st XI (Solo Energy)", known)
        check("a sponsor's bracket on the label does not change the grade it names", got and got[a]["matches"] == 8, f"{got}")
        got = pure({a: {frozenset({"1st xi", "premier"}): first}}, "Premier", {"1st xi", "premier"})
        check("a grade's rename and its own name both match", got and got[a]["matches"] == 8, f"{got}")
        summ = getattr(recon, "summarize_typed", None)
        if summ:
            club = {**recon._blank(), "matches": 8, "runs": 120}
            out = summ(club, recon._blank(), [(a, {"matches": 8, "runs": 120})], set(),
                       pure(grades, "1XI", known), {a: 2000})
            check("summarize_typed (the preview) for the 1XI sheet: nothing left to add beyond the 12 typed games",
                  out["final"]["matches"] == 12 and out["season_delta_count"] == 0,
                  f"{out['final']['matches']} / {out['season_delta_count']}")

    print(f"\n{PASS} passed, {FAIL} failed")
    if FAIL:
        for f in FAILURES:
            print("  -", f)
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
