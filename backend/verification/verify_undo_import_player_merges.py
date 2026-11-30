"""Verification: `python -m app.scripts.undo_import_player_merges`, against a real Postgres.

Payneham asked for the import-player joins it had reviewed to be reversed (one, Ashwood, was
confirmed). The script finds the live merges `link_import_players` made and runs the SHIPPED undo on
each. This drives real joins through the shipped `import_player_link._merge_one` (merge plus its
audit entry), a merge a person made by hand, and then the script. An import player's games are the
club's OWN scorecards (manual rows), not synced appearances, so that is what is built here.

  * a dry run lists what it would undo and what it leaves, with each merge's real games and date
    span (the first version counted synced appearances only and printed 0 for every join), and
    changes nothing
  * --apply WITHOUT a scope is refused and changes nothing (a club can hold ~1,000 joins from three
    runs, and Neil reviewed 20)
  * --from-id/--to-id select one run of merges by log id
  * --keep leaves the confirmed join merged; every other join in scope is undone and its games and
    scorecard rows move back
  * two joins into one player (Williams, BL and BM into Williams, B) come apart, newest first
  * a merge made by hand is never undone by the script, kept or not, but --find lists it (and marks
    it "other") so it can be undone with undo_player_merge
  * --only undoes just the names given
  * a second run finds nothing left to undo and writes no second audit entry
  * another club cannot reach this club's merges
  * --report writes one CSV row per merge for the club's review
  * --report-ids rebuilds that spreadsheet from merge-log ids, reversed merges as well as live ones, and
    changes nothing (the copy a run writes sits in the container and goes when it is redeployed)

CONTROLS (each must make the suite FAIL):
  MUTATE=keep    --keep is ignored: the confirmed join is undone too
  MUTATE=audit   every live merge is selected, not just the import joins: the hand merge is undone
  MUTATE=games   the games count ignores the club's own scorecard rows: every join reads 0 games
  MUTATE=scope   the scope guard is bypassed: --apply with no scope undoes everything
  MUTATE=report  --report-ids only lists merges still live, so the reversed ones vanish from the spreadsheet

Run:  DATABASE_URL=postgresql+asyncpg://... python verification/verify_undo_import_player_merges.py
"""
from __future__ import annotations

import asyncio
import csv
import os
import sys
import tempfile
import uuid
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("SECRET_KEY", "verify-secret-key-for-tests-only")

from sqlalchemy import text

from app.models.db import Base, async_session_maker, engine
from app.routers.admin import _merge_players_core
from app.scripts import undo_import_player_merges as script
from app.services import import_player_link
import verify_merge_carry as mc

PASS = FAIL = 0
MUTATE = os.environ.get("MUTATE", "")


def check(label, got, want=True):
    global PASS, FAIL
    if got == want:
        PASS += 1
        print(f"  ok   {label}")
    else:
        FAIL += 1
        print(f"  FAIL {label}: got {got!r}, want {want!r}")


async def one(sql, **kw):
    async with async_session_maker() as db:
        return (await db.execute(text(sql), kw)).scalar()


async def main():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        for ddl in mc.EXTRA_DDL:
            await conn.execute(text(ddl))
        # a merge re-applies the club's match exclusions afterwards, which reads these tables
        from app.services.game_exclusion_ddl import STATEMENTS as EXCLUSION_DDL
        from app.services.stat_exclusion_ddl import STATEMENTS as STAT_EXCLUSION_DDL
        for ddl in list(EXCLUSION_DDL) + list(STAT_EXCLUSION_DDL):
            await conn.execute(text(ddl))

    if MUTATE == "keep":
        real_select = script.select

        async def select_ignoring_keep(db, club_id, *, keep, only, **kw):
            return await real_select(db, club_id, keep=set(), only=only, **kw)
        script.select = select_ignoring_keep
    if MUTATE == "audit":
        script._AUDITED = ("SELECT removed_player_id::text FROM merge_logs "
                           "WHERE org_id = CAST(:org AS UUID)")
    if MUTATE == "games":
        script._MANUAL_ROWS = ()
    if MUTATE == "report":
        script._REPORT = script._REPORT.replace("ORDER BY", "AND undone_at IS NULL ORDER BY")
    if MUTATE == "scope":
        real_run = script.run

        async def run_unscoped(*a, **kw):
            return await real_run(*a, **{**kw, "everything": True})
        script.run = run_unscoped

    org, other, season, grade = (uuid.uuid4() for _ in range(4))
    # Keepers are the Cricket Australia records; the others are the import's initial-only players.
    keepers = {k: uuid.uuid4() for k in ("Ashwood, Malcolm", "Abbasov, Ildar", "Williams, B", "Davidson, Austin", "Hand, Keeper")}
    imports = {k: uuid.uuid4() for k in ("Ashwood, MS", "Abbasov, I", "Williams, BL", "Williams, BM", "Davidson, A", "Hand, Removed")}
    # (import name, joined to, games) in the order the link merged them
    pairs = [("Ashwood, MS", "Ashwood, Malcolm", 3), ("Abbasov, I", "Abbasov, Ildar", 2),
             ("Williams, BL", "Williams, B", 2), ("Williams, BM", "Williams, B", 1),
             ("Davidson, A", "Davidson, Austin", 2)]
    # the club's own scorecards: each import player batted in `games` of them, on known dates
    manual_games: dict[str, list] = {}
    for name, _k, count in pairs:
        manual_games[name] = [uuid.uuid4() for _ in range(count)]
    manual_games["Hand, Removed"] = [uuid.uuid4()]
    day = {}   # manual game id -> date
    own = {k: uuid.uuid4() for k in keepers}

    async with async_session_maker() as db:
        tag = uuid.uuid4().hex[:8]
        for oid, name, slug in ((org, "Payneham T", f"pay-t-{tag}"), (other, "Other T", f"oth-t-{tag}")):
            await db.execute(text("INSERT INTO organisations (id,name,slug,is_active) VALUES (:o,:n,:s,true)"),
                             {"o": str(oid), "n": name, "s": slug})
        await db.execute(text("INSERT INTO seasons (id,organisation_id,name,year) VALUES (:s,:o,'S',2014)"),
                         {"s": str(season), "o": str(org)})
        await db.execute(text("INSERT INTO grades (id,season_id,name) VALUES (:g,:s,'1st XI')"),
                         {"g": str(grade), "s": str(season)})
        for table in (keepers, imports):
            for name, pid in table.items():
                await db.execute(text("INSERT INTO players (id,organisation_id,name,grassroots_id) VALUES (:i,:o,:n,:g)"),
                                 {"i": str(pid), "o": str(org), "n": name, "g": str(pid)})
        n = 0
        for name, gids in manual_games.items():
            for gid in gids:
                day[gid] = date(1990 + n, 3, 1 + n)
                n += 1
                await db.execute(text(
                    "INSERT INTO manual_games (id, organisation_id, season_id, played_at, opposition) "
                    "VALUES (:g,:o,:s,CAST(:d AS date),'Montmorency')"),
                    {"g": str(gid), "o": str(org), "s": str(season), "d": day[gid]})
                await db.execute(text(
                    "INSERT INTO manual_batting_innings (manual_game_id, player_id, innings_number, batting_position, runs, balls) "
                    "VALUES (:g,:p,1,3,10,12)"), {"g": str(gid), "p": str(imports[name])})
        # each keeper has a game of its own (a synced appearance), which must never move
        for k, gid in own.items():
            await db.execute(text("INSERT INTO games (id,grade_id,played_at) VALUES (:g,:gr,CAST('2014-01-01' AS date))"),
                             {"g": str(gid), "gr": str(grade)})
            await db.execute(text("INSERT INTO game_appearances (game_id,player_id,team_name) VALUES (:g,:p,'1st XI')"),
                             {"g": str(gid), "p": str(keepers[k])})
        await db.commit()

    # The joins the import-player link makes: the shipped merge plus its audit entry.
    for removed, kept, count in pairs:
        await import_player_link._merge_one(org, {
            "keep": str(keepers[kept]), "remove": str(imports[removed]),
            "keep_name": kept, "remove_name": removed, "matches": count})
    # A merge a person made in the Merge Players screen: no import-join audit entry.
    async with async_session_maker() as db:
        await _merge_players_core(db, keepers["Hand, Keeper"], imports["Hand, Removed"], org, mc.FakeUser())
        await db.commit()

    async def log_id(name):
        return await one("SELECT id FROM merge_logs WHERE org_id=:o AND removed_player_id=:r", o=org, r=imports[name])

    async def player_exists(name):
        return await one("SELECT COUNT(*) FROM players WHERE id=:i", i=imports[name]) == 1

    async def live(name):
        return await one("SELECT COUNT(*) FROM merge_logs WHERE org_id=:o AND removed_player_id=:r AND undone_at IS NULL",
                         o=org, r=imports[name])

    async def rows_of(name):
        return await one("SELECT COUNT(*) FROM manual_batting_innings WHERE player_id=:i", i=imports[name])

    ids = {n: await log_id(n) for n in imports}

    print("\n# A. Before: every removed player is gone, its scorecard rows are on the keeper")
    check("six merges are live", await one("SELECT COUNT(*) FROM merge_logs WHERE org_id=:o AND undone_at IS NULL", o=org), 6)
    check("no import player exists", [await player_exists(n) for n in imports], [False] * 6)
    check("the club's scorecard rows are carried to the keepers", [await rows_of(n) for n in imports], [0] * 6)
    check("the join's audit entry is written for the five joins, not the hand merge",
          await one("SELECT COUNT(*) FROM audit_logs WHERE org_id=:o AND action='auto_merge_import_player'", o=org), 5)

    print("\n# B. What a merge moved is counted from the club's scorecards")
    async with async_session_maker() as db:
        f_ash = await script.footprint(db, ids["Ashwood, MS"])
        f_abb = await script.footprint(db, ids["Abbasov, I"])
    check("Ashwood's join moved 3 games", f_ash["games"], 3)
    check("with their real date span", (f_ash["first"], f_ash["last"]),
          (str(min(day[g] for g in manual_games["Ashwood, MS"])), str(max(day[g] for g in manual_games["Ashwood, MS"]))))
    check("Abbasov's join moved 2", f_abb["games"], 2)

    print("\n# C. Selection and dry run")
    async with async_session_maker() as db:
        undo, left = await script.select(db, org, keep={"ashwood, ms"}, only=set())
    check("it selects the four unconfirmed joins", sorted(m["removed_name"] for m in undo),
          ["Abbasov, I", "Davidson, A", "Williams, BL", "Williams, BM"])
    check("and leaves the confirmed one", [m["removed_name"] for m in left], ["Ashwood, MS"])
    check("the hand merge is in neither list", "Hand, Removed" in {m["removed_name"] for m in undo + left}, False)
    check("newest merge first, so two joins into one player come apart in order",
          [m["id"] for m in undo], sorted((m["id"] for m in undo), reverse=True))
    async with async_session_maker() as db:
        r_undo, r_left = await script.select(db, org, keep=set(), only=set(), from_id=ids["Williams, BL"])
    check("--from-id takes one run of merges by log id (Williams, BL onward)",
          sorted(m["removed_name"] for m in r_undo + r_left), ["Davidson, A", "Williams, BL", "Williams, BM"])
    async with async_session_maker() as db:
        r_undo, r_left = await script.select(db, org, keep=set(), only=set(), from_id=ids["Abbasov, I"], to_id=ids["Williams, BL"])
    check("--to-id closes the range", sorted(m["removed_name"] for m in r_undo + r_left), ["Abbasov, I", "Williams, BL"])
    code = await script.run(str(org), apply=False, keep={"ashwood, ms"}, only=set(), by="test")
    check("a dry run changes nothing", [await live(n) for n in imports], [1, 1, 1, 1, 1, 1])
    check("...and exits clean", code, 0)
    check("...and writes no audit entry",
          await one("SELECT COUNT(*) FROM audit_logs WHERE org_id=:o AND action='undo_import_player_merges'", o=org), 0)

    print("\n# D. --apply with no scope is refused")
    code = await script.run(str(org), apply=True, keep={"ashwood, ms"}, only=set(), by="jack")
    check("nothing was undone", [await live(n) for n in imports], [1, 1, 1, 1, 1, 1])
    check("and it exits non-zero, saying so", code, 2)

    print("\n# E. --find lists a merge whoever made it, and changes nothing")
    code = await script.find(str(org), {"hand", "williams"})
    check("--find exits clean", code, 0)
    check("it changes nothing", [await live(n) for n in imports], [1, 1, 1, 1, 1, 1])

    print("\n# F. --only undoes just the names given")
    code = await script.run(str(org), apply=True, keep=set(), only={"abbasov, i"}, by="jack")
    check("Abbasov comes back with its scorecards",
          (await player_exists("Abbasov, I"), await rows_of("Abbasov, I")), (True, 2))
    check("nothing else was touched", [await live(n) for n in ("Ashwood, MS", "Williams, BL", "Williams, BM", "Davidson, A", "Hand, Removed")],
          [1, 1, 1, 1, 1])
    check("exits clean", code, 0)

    print("\n# G. Apply to a run of merges, keeping the confirmed join")
    report = os.path.join(tempfile.mkdtemp(), "joins.csv")
    code = await script.run(str(org), apply=True, keep={"ashwood, ms"}, only=set(), by="jack", report=report,
                            from_id=ids["Ashwood, MS"])
    check("the confirmed join stays merged", (await player_exists("Ashwood, MS"), await live("Ashwood, MS")), (False, 1))
    check("every other import player is back",
          [await player_exists(n) for n in ("Abbasov, I", "Davidson, A", "Williams, BL", "Williams, BM")], [True] * 4)
    check("each got its own scorecards back",
          [await rows_of(n) for n in ("Davidson, A", "Williams, BL", "Williams, BM")], [2, 2, 1])
    check("the keeper keeps its own game",
          await one("SELECT COUNT(*) FROM game_appearances WHERE player_id=:i", i=keepers["Williams, B"]), 1)
    check("the import's Cricket Australia id is restored",
          await one("SELECT grassroots_id FROM players WHERE id=:i", i=imports["Davidson, A"]), str(imports["Davidson, A"]))
    check("the hand merge was never touched",
          (await player_exists("Hand, Removed"), await live("Hand, Removed")), (False, 1))
    check("exits clean (two joins into Williams, B came apart)", code, 0)
    check("one undo audit entry per merge", await one(
        "SELECT COUNT(*) FROM audit_logs WHERE org_id=:o AND action='undo_merge_players'", o=org), 4)
    check("one entry for the run, naming who asked",
          await one("SELECT details->>'by' FROM audit_logs WHERE org_id=:o AND action='undo_import_player_merges'", o=org), "jack")
    rows = list(csv.reader(open(report, encoding="utf-8")))
    check("the report has a header and a row per merge in scope", (rows[0][1], len(rows) - 1), ("Import record (CSFW)", 4))
    check("...marking the kept one", [r[-1] for r in rows[1:] if r[1] == "Ashwood, MS"], ["kept merged"])
    check("...with the games each moved (Ashwood 3, Davidson 2)",
          {r[1]: r[3] for r in rows[1:] if r[1] in ("Ashwood, MS", "Davidson, A")}, {"Ashwood, MS": "3", "Davidson, A": "2"})

    print("\n# H. Run again, and the wrong club")
    code = await script.run(str(org), apply=True, keep={"ashwood, ms"}, only=set(), by="jack", from_id=ids["Ashwood, MS"])
    check("nothing is left to undo, so no second run entry",
          await one("SELECT COUNT(*) FROM audit_logs WHERE org_id=:o AND action='undo_import_player_merges'", o=org), 2)
    check("the second run exits clean", code, 0)
    async with async_session_maker() as db:
        undo_o, left_o = await script.select(db, other, keep=set(), only=set())
    check("another club sees none of this club's merges", (undo_o, left_o), ([], []))

    print("\n# I. --report-ids rebuilds the spreadsheet from ids, reversed merges as well as live ones")
    check("ranges and lists are read as ids", script._id_list("5-7,9"), [5, 6, 7, 9])
    for bad in ("abc", "7-5", "5-x", ""):
        try:
            script._id_list(bad)
            ok = False
        except SystemExit:
            ok = True
        check(f"{bad!r} stops the run rather than being guessed at", ok, True)
    every = ",".join(str(ids[n]) for n in ("Ashwood, MS", "Abbasov, I", "Williams, BL", "Williams, BM", "Davidson, A", "Hand, Removed"))
    out_csv = os.path.join(tempfile.mkdtemp(), "ids.csv")
    before = [await live(n) for n in imports]
    code = await script.report_ids(str(org), script._id_list(every), out_csv)
    rows_i = {r[1]: r for r in list(csv.reader(open(out_csv, encoding="utf-8")))[1:]}
    check("it writes a row for every id asked for", sorted(rows_i), sorted(imports))
    check("a merge still live reads 'Still merged'", rows_i["Ashwood, MS"][6], "Still merged")
    check("a merge that was reversed says so, with the date", rows_i["Abbasov, I"][6].startswith("Reversed 20"), True)
    check("a reversed merge still shows the games it moved (Abbasov 2, Williams, BL 2)",
          (rows_i["Abbasov, I"][3], rows_i["Williams, BL"][3]), ("2", "2"))
    check("...and their date span", rows_i["Williams, BL"][4] != "" and rows_i["Williams, BL"][5] != "", True)
    check("the merge a person made by hand is listed when asked for by id", rows_i["Hand, Removed"][6], "Still merged")
    check("it changes nothing", [await live(n) for n in imports], before)
    check("exits clean", code, 0)
    wrong = os.path.join(tempfile.mkdtemp(), "wrong.csv")
    await script.report_ids(str(other), script._id_list(every), wrong)
    check("another club's ids give a header and no rows", len(list(csv.reader(open(wrong, encoding="utf-8")))), 1)

    print(f"\n{PASS} passed, {FAIL} failed")
    await engine.dispose()
    sys.exit(1 if FAIL else 0)


asyncio.run(main())
