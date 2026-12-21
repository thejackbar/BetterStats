"""A career sheet is reconciled against the synced scorecards we hold, not only CA's season totals.

Reported by Oak Park St Francis de Sales (Dec 2026): a player on about 210 games
read 300, and the club was emailed a "300 career matches" milestone. The club's
career sheet ("Statistics - up until the end of 2023-24.xlsx", 117 games) was
reconciled as ``sheet - player_season_stats``. Cricket Australia kept season
totals for three of his seasons only; the profile holds synced scorecards for the
other fifteen, and the reconciler never looked at them, so it added 90 games
(and 227 runs, 111 wickets) on top of games the profile already counted.

The fix adds the profile's own top-up (``held_topup``) to the reconciler's
baseline. This suite builds that shape on a real Postgres with the real
``v_effective_*`` views, imports through the SHIPPED routes (``resolve``,
``commit``), dates the upload to 19 August 2026, and reads the result back
through ``milestone_totals`` and the import deltas. It then runs the shipped
script (``scripts/import_sheet_cut_off``) dry, applied with a 2023/24 cut-off,
and undone, and the audit-page undo route.

    VERIFY_DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/verify_import_held \\
      python -m verification.verify_import_held_scorecards

Control: run against the commit before the change. The sheet still adds its
lump on top of the scorecards (the first checks fail) and the script checks
report its absence instead of crashing.
"""
from __future__ import annotations

import asyncio
import importlib
import io
import os
import sys
import uuid
from contextlib import redirect_stdout
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("SECRET_KEY", "verify-secret-key-for-tests-only")

DB_URL = os.environ.get(
    "VERIFY_DATABASE_URL",
    "postgresql+asyncpg://postgres:postgres@localhost:5432/verify_import_held",
)
os.environ["DATABASE_URL"] = DB_URL

from sqlalchemy import select, text, update  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402

from _view_ddl import view_statements  # noqa: E402
from app.models.db import (  # noqa: E402
    Base, BattingInnings, BowlingSpell, Game, Grade, ImportBatch, ImportEffectiveDelta,
    ManualEditLog, Milestone, Organisation, Player, PlayerSeasonStats, Season,
)
from app.routers import imports as imp  # noqa: E402
from app.services import import_ingest as ingest  # noqa: E402
from app.services import import_reconcile as recon  # noqa: E402
from app.services import milestone_totals  # noqa: E402

engine = create_async_engine(DB_URL, echo=False, connect_args={"server_settings": {"jit": "off"}})
Session = async_sessionmaker(engine, expire_on_commit=False)

PASS = FAIL = 0
FAILURES: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  ok   {label}")
    else:
        FAIL += 1
        FAILURES.append(label)
        print(f"  FAIL {label}{('  -- ' + detail) if detail else ''}")


ORG, OPP = uuid.uuid4(), uuid.uuid4()
USER = SimpleNamespace(id=None)
KANE, VET, RECENT = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
NAMES = {KANE: "Kane Keeper", VET: "Vic Veteran", RECENT: "Rhys Recent"}
YEARS = (2007, 2010, 2015, 2020, 2023, 2025, 2026)
SEASON = {y: uuid.uuid4() for y in YEARS}
GRADE = {y: uuid.uuid4() for y in YEARS}
UPLOAD = datetime(2026, 8, 19, 11, 37, tzinfo=timezone.utc)
FILENAME = "Statistics - up until the end of 2023-24.xlsx"

# Cricket Australia's season totals (player_season_stats, source api): (matches, runs, wickets).
CA = {
    KANE: {2007: (14, 107, 8), 2025: (12, 222, 24), 2026: (4, 0, 4)},
    VET: {2007: (10, 150, 5)},
    RECENT: {2025: (12, 300, 10)},
}
# Synced scorecards in seasons CA keeps NO total for: (games, runs per innings, wickets per game).
HELD = {
    KANE: {2010: (25, 10, 2), 2015: (25, 10, 2), 2020: (25, 10, 1), 2023: (25, 10, 1)},
    VET: {2010: (5, 20, 1)},
    RECENT: {2020: (10, 30, 1)},
}
# The club's career sheet: games, runs, wickets.
SHEET = {KANE: (117, 556, 143), VET: (150, 3000, 120), RECENT: (15, 450, 15)}


async def build_schema() -> None:
    async with engine.begin() as conn:
        await conn.execute(text("DROP SCHEMA public CASCADE"))
        await conn.execute(text("CREATE SCHEMA public"))
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS pgcrypto"))
        await conn.run_sync(Base.metadata.create_all)
        await conn.execute(text("ALTER TABLE games ADD COLUMN IF NOT EXISTS innings_totals JSONB"))
        await conn.execute(text("""
            CREATE TABLE IF NOT EXISTS grade_merge_logs (
                id SERIAL PRIMARY KEY, merged_at TIMESTAMPTZ DEFAULT NOW(),
                org_id UUID NOT NULL, canonical_name TEXT NOT NULL,
                alias_name TEXT NOT NULL, undone_at TIMESTAMPTZ)"""))
        await conn.execute(text("""
            CREATE TABLE IF NOT EXISTS season_aliases (
                id SERIAL PRIMARY KEY, merged_at TIMESTAMPTZ DEFAULT NOW(),
                org_id UUID NOT NULL,
                canonical_season_id UUID NOT NULL REFERENCES seasons(id) ON DELETE CASCADE,
                alias_season_id UUID NOT NULL REFERENCES seasons(id) ON DELETE CASCADE,
                undone_at TIMESTAMPTZ)"""))
        json_cols = (await conn.execute(text(
            "SELECT table_name, column_name FROM information_schema.columns "
            "WHERE table_schema = 'public' AND data_type = 'json'"))).all()
        for tbl, col in json_cols:
            await conn.execute(text(
                f'ALTER TABLE "{tbl}" ALTER COLUMN "{col}" TYPE jsonb USING "{col}"::text::jsonb'))
        for name, sql in view_statements():
            await conn.execute(text(f"DROP VIEW IF EXISTS {name} CASCADE"))
            await conn.execute(text(sql.replace("OR REPLACE ", "")))
        # Production re-applies services/superseded_ddl LAST on every boot, so that is the view the
        # app reads (the fielding view's `sub_only`, which the profile's top-up reads, exists only there).
        from app.services import superseded_ddl
        await conn.execute(text("ALTER TABLE games ADD COLUMN IF NOT EXISTS ca_called_off BOOLEAN"))
        await conn.execute(text("ALTER TABLE games ADD COLUMN IF NOT EXISTS round_name TEXT"))
        for stmt in superseded_ddl.STATEMENTS:
            await conn.execute(text(stmt))
        try:
            from app.services.import_through_ddl import STATEMENTS
            for stmt in STATEMENTS:
                await conn.execute(text(stmt))
        except ImportError:
            pass


async def seed() -> None:
    async with Session() as db:
        db.add_all([Organisation(id=ORG, name="Oak Park Test Cricket Club", slug="oak-park-test"),
                    Organisation(id=OPP, name="Opposition Cricket Club", slug="opp-test")])
        for y, sid in SEASON.items():
            db.add(Season(id=sid, organisation_id=ORG, name=f"Summer {y}/{(y + 1) % 100:02d}", year=y))
        await db.flush()
        for y, gid in GRADE.items():
            db.add(Grade(id=gid, season_id=SEASON[y], name="Division 1"))
        for pid, nm in NAMES.items():
            db.add(Player(id=pid, organisation_id=ORG, name=nm))
        await db.flush()
        for pid, by_year in CA.items():
            for y, (m, r, w) in by_year.items():
                db.add(PlayerSeasonStats(player_id=pid, season_id=SEASON[y], matches=m, batting_innings=m,
                                         runs=r, not_outs=0, wickets=w, source="api"))
        for pid, by_year in HELD.items():
            for y, (n, runs, wkts) in by_year.items():
                for i in range(n):
                    g = uuid.uuid4()
                    db.add(Game(id=g, grade_id=GRADE[y], played_at=date(y, 10, 1 + i), status="COMPLETED",
                                home_team="Oak Park", away_team=f"Opp {i}", home_org_id=ORG, away_org_id=OPP))
                    await db.flush()
                    db.add(BattingInnings(game_id=g, player_id=pid, innings_number=1, runs=runs,
                                          batting_position=5, not_out=False, did_not_bat=False))
                    db.add(BowlingSpell(game_id=g, player_id=pid, innings_number=2, overs=5, maidens=0,
                                        runs=20, wickets=wkts))
        await db.commit()


def sheet_request(**extra):
    lines = ["Name,Games Played,Total Runs,Wickets"] + [
        f"{NAMES[p]},{g},{r},{w}" for p, (g, r, w) in SHEET.items()]
    parsed = ingest.parse_upload(FILENAME.replace(".xlsx", ".csv"), ("\n".join(lines) + "\n").encode())
    mapping = {f: v["column"] for f, v in ingest.suggest_column_mapping(parsed["headers"]).items()}
    return imp.CommitRequest(filename=FILENAME, rows=parsed["rows"], mapping=mapping,
                             granularity="career", **extra)


async def import_sheet() -> dict:
    async with Session() as db:
        club = await db.get(Organisation, ORG)
        preview = await imp.resolve(sheet_request(), USER, club, db)
    async with Session() as db:
        club = await db.get(Organisation, ORG)
        committed = await imp.commit(sheet_request(), USER, club, db)
    async with Session() as db:
        await db.execute(update(ImportBatch).where(ImportBatch.id == uuid.UUID(str(committed["batch_id"])))
                         .values(committed_at=UPLOAD, created_at=UPLOAD))
        await db.commit()
    await recon.reconcile_imported_totals(str(ORG))
    return {p["player_name"]: p for p in preview["preview"]}


async def lump(pid) -> tuple:
    async with Session() as db:
        rows = (await db.execute(select(ImportEffectiveDelta).where(
            ImportEffectiveDelta.player_id == pid))).scalars().all()
    return (sum(int(r.matches or 0) for r in rows), sum(int(r.runs or 0) for r in rows),
            sum(int(r.wickets or 0) for r in rows))


async def career(pid) -> dict:
    async with Session() as db:
        got = await milestone_totals.totals_under(db, str(ORG), [str(pid)], None)
    return got.get(str(pid)) or {}


async def stored_matches_milestones(pid) -> set:
    async with Session() as db:
        rows = (await db.execute(select(Milestone.milestone_value).where(
            Milestone.player_id == pid, Milestone.milestone_type == "matches"))).scalars().all()
    return set(rows)


def held_games(pid, through=None) -> int:
    return sum(n for y, (n, _r, _w) in HELD[pid].items() if through is None or y <= through)


async def run_script(*args) -> tuple:
    """The shipped script's own entry point, output captured. (None, why) when it is not there."""
    try:
        mod = importlib.import_module("app.scripts.import_sheet_cut_off")
    except ImportError as e:
        return None, f"script missing: {e}"
    argv = sys.argv
    sys.argv = ["import_sheet_cut_off", *args]
    buf = io.StringIO()
    try:
        with redirect_stdout(buf):
            code = await mod.run(args[0], batch_ref=mod._opt("--batch"), through_raw=mod._opt("--through"),
                                 undo=int(mod._opt("--undo")) if mod._opt("--undo") else None,
                                 apply="--apply" in args)
    finally:
        sys.argv = argv
    return code, buf.getvalue()


async def main() -> int:
    await build_schema()
    await seed()
    # The roster grid totals are remembered for two minutes once a request asks about
    # 100 players or more, which a real club always does and three players never do.
    # The server's first dry run read every career twice inside that memory and showed
    # "300 -> 300" for a player whose lump had gone. Engage it here as it engages there.
    from app.services import aggregations
    aggregations._GRID_CACHE_MIN_IDS = 1

    print("\n-- the career sheet goes in (uploaded 19 Aug 2026, no cut-off), the way the club's did")
    pv = await import_sheet()
    k_lump, k_car = await lump(KANE), await career(KANE)
    print(f"    Kane: preview {pv.get(NAMES[KANE])}\n    lump {k_lump}  career {k_car}")
    online_k = 14 + 12 + 4 + held_games(KANE)  # 130 games online, CA totals plus scorecards
    check("Kane: the import adds no games (sheet 117 < the 26 CA + 100 scorecard games up to the upload)",
          k_lump[0] == 0, str(k_lump))
    check("Kane: the import adds no runs or wickets (the scorecards hold more than the sheet)",
          k_lump[1:] == (0, 0), str(k_lump))
    check(f"Kane: career matches read the {online_k} games held online, not {online_k} + a lump",
          int(k_car.get("matches") or 0) == online_k, str(k_car))
    check("Kane's preview agrees with the commit: online 126 up to the upload, final 126",
          (pv.get(NAMES[KANE], {}).get("gr_games"), pv.get(NAMES[KANE], {}).get("final_games")) == (126, 126),
          str(pv.get(NAMES[KANE])))
    v_lump = await lump(VET)
    check("Vic (a history from before the online years): the sheet still adds 135 games (150 - 10 CA - 5 held)",
          v_lump[0] == 135, str(v_lump))
    check("Vic: runs added are 3,000 - 150 CA - 100 held = 2,750", v_lump[1] == 2750, str(v_lump))
    r_lump = await lump(RECENT)
    check("Rhys, no cut-off: 2025/26 counts against the sheet, so it adds nothing (15 < 10 held + 12 CA)",
          r_lump[0] == 0, str(r_lump))

    print("\n-- a stored '150 matches' from the double count, and a real '50 matches'")
    async with Session() as db:
        db.add(Milestone(player_id=KANE, milestone_type="matches", milestone_value=150,
                         detail="150 career matches", achieved_at=date(2026, 12, 19)))
        db.add(Milestone(player_id=KANE, milestone_type="matches", milestone_value=50,
                         detail="50 career matches", achieved_at=None))
        # Real ones: 329 runs and 36 wickets from CA plus 1,000 and 150 from the scorecards.
        for mt, v in (("runs", 500), ("runs", 1000), ("wickets", 100)):
            db.add(Milestone(player_id=KANE, milestone_type=mt, milestone_value=v,
                             detail=f"{v} career {mt}", achieved_at=date(2021, 1, 9)))
        await db.commit()
    k_whole = await career(KANE)
    check("Kane's milestone figure counts the scorecard seasons' runs and wickets (1,329 and 186)",
          (int(k_whole.get("runs") or 0), int(k_whole.get("wickets") or 0)) == (1329, 186), str(k_whole))

    ms_before = await stored_matches_milestones(KANE)
    print("\n-- the script, dry run, with the sheet read as stopping at 2023/24")
    code, out = await run_script("oak-park-test", "--batch", FILENAME, "--through", "2023/24")
    print("    " + (out or "").replace("\n", "\n    ") if code is not None else f"    {out}")
    check("dry run exits 0", code == 0, str(code))
    check("dry run names Rhys going from 22 to 27 career matches", code is not None and "Rhys Recent" in out
          and "22 -> 27" in out, out if code is not None else out)
    check("dry run proposes removing Kane's 150 matches", code is not None and "REMOVE milestone  Kane Keeper"
          in out and "150 matches" in out, out)
    kane_line = next((l for l in (out or "").splitlines() if l.strip().startswith("Kane Keeper")), "")
    check("dry run reads Kane's career afresh after the rebuild (130 -> 133), not the remembered 130",
          "130 -> 133" in kane_line, kane_line or out)
    check("dry run keeps Kane's real 500 and 1,000 runs and 100 wickets",
          code is not None and " runs" not in "".join(l for l in out.splitlines() if "REMOVE" in l)
          and " wickets" not in "".join(l for l in out.splitlines() if "REMOVE" in l), out)
    async with Session() as db:
        b = (await db.execute(select(ImportBatch).where(ImportBatch.organisation_id == ORG))).scalars().one()
        logs = (await db.execute(select(ManualEditLog).where(ManualEditLog.organisation_id == ORG,
                                                             ManualEditLog.action == "set_cut_off"))).scalars().all()
    check("dry run wrote nothing: no cut-off, no audit entry", b.through_year is None and not logs,
          f"through={b.through_year} logs={len(logs)}")
    check("dry run left Kane's milestones alone (150 still stored)",
          150 in ms_before and await stored_matches_milestones(KANE) == ms_before,
          f"{ms_before} -> {await stored_matches_milestones(KANE)}")
    check("dry run left Rhys's import as it was", await lump(RECENT) == r_lump, str(await lump(RECENT)))

    print("\n-- the script, applied")
    code, out = await run_script("oak-park-test", "--batch", FILENAME, "--through", "2023/24", "--apply")
    print("    " + (out or "").replace("\n", "\n    ") if code is not None else f"    {out}")
    check("apply exits 0", code == 0, str(code))
    async with Session() as db:
        b = (await db.execute(select(ImportBatch).where(ImportBatch.organisation_id == ORG))).scalars().one()
        logs = (await db.execute(select(ManualEditLog).where(ManualEditLog.organisation_id == ORG,
                                                             ManualEditLog.action == "set_cut_off"))).scalars().all()
    check("the batch now stops at 2023/24", (b.through_year, b.through_label) == (2023, "2023/24"),
          f"{b.through_year} {b.through_label}")
    check("one audit entry, old and new cut-off recorded", len(logs) == 1 and (logs[0].before_json or {}).get(
        "through_year") is None and (logs[0].after_json or {}).get("through_year") == 2023,
          str([(l.before_json, l.after_json) for l in logs]))
    r_lump2, r_car2 = await lump(RECENT), await career(RECENT)
    check("Rhys: the sheet's 5 games beyond the 10 held to 2023/24 are added; 2025/26 adds on top (27)",
          r_lump2[0] == 5 and int(r_car2.get("matches") or 0) == 27, f"{r_lump2} {r_car2}")
    k_lump2, k_car2 = await lump(KANE), await career(KANE)
    # Cut at 2023/24 the sheet's 117 meets only the 114 games held up to then (14 CA + 100 scorecards),
    # so the 3 it holds beyond them are added, and 2025/26 and 2026/27 add on top: 130 + 3.
    check("Kane, cut at 2023/24: the sheet adds the 3 games it holds beyond the 114 online to then (133)",
          k_lump2[0] == 3 and int(k_car2.get("matches") or 0) == 133, f"{k_lump2} {k_car2}")
    check("Kane, cut at 2023/24: no runs or wickets added (the scorecards hold more)",
          k_lump2[1:] == (0, 0), str(k_lump2))
    check("Kane's '150 matches' is gone, '50' stays and the '100' he has reached is filled in",
          await stored_matches_milestones(KANE) == {50, 100}, str(await stored_matches_milestones(KANE)))
    async with Session() as db:
        hundred = (await db.execute(select(Milestone.achieved_at).where(
            Milestone.player_id == KANE, Milestone.milestone_type == "matches",
            Milestone.milestone_value == 100))).scalars().first()
    check("the filled-in '100 matches' is undated, so no 'just reached' email", hundred is None, str(hundred))
    async with Session() as db:
        kept = set((await db.execute(select(Milestone.milestone_type, Milestone.milestone_value).where(
            Milestone.player_id == KANE, Milestone.milestone_type.in_(("runs", "wickets"))))).all())
    check("Kane's real runs and wickets milestones are still stored after apply",
          {("runs", 500), ("runs", 1000), ("wickets", 100)} <= kept, str(kept))
    check("the club's own sheet rows are untouched (3 players, 117 games for Kane)", await _sheet_rows() == 3
          and await _sheet_games(KANE) == 117, f"{await _sheet_rows()} {await _sheet_games(KANE)}")

    print("\n-- undo from the club's audit page (the shipped route body)")
    try:
        from app.routers import manual_entries as me
        async with Session() as db:
            club = await db.get(Organisation, ORG)
            res = await me.undo_edit(logs[0].id, SimpleNamespace(id=None), club, db)
        undone = True
    except Exception as e:  # noqa: BLE001 - reported, not raised: a control must not crash
        res, undone = repr(e), False
    async with Session() as db:
        b = (await db.execute(select(ImportBatch).where(ImportBatch.organisation_id == ORG))).scalars().one()
    check("undo answers and puts the cut-off back to none", undone and b.through_year is None, f"{res} {b.through_year}")
    check("undo rebuilt Rhys's import (2025/26 counts against the sheet again)", (await lump(RECENT))[0] == 0,
          str(await lump(RECENT)))

    print("\n-- the script's --undo refuses an entry already undone")
    code, out = await run_script("oak-park-test", "--undo", str(logs[0].id) if logs else "0")
    check("refused with a reason", code == 1 and "already been undone" in (out or ""), f"{code} {out}")

    print("\n-- a player whose old seasons are held only as scorecards, playing this month (a sync)")
    await sam_scorecards_only()

    print(f"\n{PASS} passed, {FAIL} failed")
    for f in FAILURES:
        print("  FAILED:", f)
    return 1 if FAIL else 0


async def sam_scorecards_only() -> None:
    """600 runs in 2015/16 held only as scorecards, and a game 5 days ago.

    The figure must reach 500 runs, and the milestone must go in undated: it was
    reached in 2015/16. "Before this season" read CA's season rows alone, so once
    the scorecard seasons counted, a sync would have dated it today and the club
    been emailed that a 2015 milestone was just reached.
    """
    sam = uuid.uuid4()
    async with Session() as db:
        db.add(Player(id=sam, organisation_id=ORG, name="Sam Scorecards"))
        await db.flush()
        days = [date(2015, 11, 1 + i) for i in range(20)] + [date.today() - timedelta(days=5)]
        for d in days:
            y = 2026 if d.year >= 2026 else 2015
            g = uuid.uuid4()
            db.add(Game(id=g, grade_id=GRADE[y], played_at=d, status="COMPLETED",
                        home_team="Oak Park", away_team="Opp", home_org_id=ORG, away_org_id=OPP))
            await db.flush()
            db.add(BattingInnings(game_id=g, player_id=sam, innings_number=1, runs=30 if y == 2015 else 4,
                                  batting_position=3, not_out=False, did_not_bat=False))
        await db.commit()
    got = await career(sam)
    check("Sam's milestone figure counts his scorecard-only seasons (604 runs)",
          int(got.get("runs") or 0) == 604, str(got))
    from app.services import sync as sync_mod
    async with Session() as db:
        rep = await sync_mod._compute_milestones(db, [sam], ORG, reconcile=True)
    async with Session() as db:
        row = (await db.execute(select(Milestone.achieved_at).where(
            Milestone.player_id == sam, Milestone.milestone_type == "runs",
            Milestone.milestone_value == 500))).all()
    check("a sync stores Sam's 500 runs", len(row) == 1, f"{row} {rep}")
    check("... undated, because he passed it in 2015/16 (no 'just reached' email)",
          len(row) == 1 and row[0][0] is None, f"{row} dated={rep.get('dated')}")


async def _sheet_rows() -> int:
    async with Session() as db:
        return int((await db.execute(text(
            "SELECT COUNT(*) FROM imported_stats WHERE organisation_id = :o"), {"o": ORG})).scalar() or 0)


async def _sheet_games(pid) -> int:
    async with Session() as db:
        return int((await db.execute(text(
            "SELECT COALESCE(SUM(games_played), 0) FROM imported_stats WHERE player_id = :p"),
            {"p": pid})).scalar() or 0)


async def _run() -> int:
    try:
        return await main()
    finally:
        await engine.dispose()


if __name__ == "__main__":
    sys.exit(asyncio.run(_run()))
