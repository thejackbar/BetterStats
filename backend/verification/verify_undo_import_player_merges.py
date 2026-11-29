"""Verification: `python -m app.scripts.undo_import_player_merges`, against a real Postgres.

Payneham asked for the import-player joins to be reversed so the club can judge them one at a
time (one, Ashwood, was confirmed). The script finds every live merge `link_import_players`
made and runs the SHIPPED undo on each. This drives real joins through the shipped
`import_player_link._merge_one` (merge plus its audit entry), a merge a person made by hand, and
then the script's `run`:

  * a dry run lists what it would undo and what it leaves, and changes nothing
  * --keep leaves the confirmed join merged; every other join is undone and its games move back
  * two joins into one player (Williams, BL and BM into Williams, B) both come apart, newest first
  * a merge made by hand in the Merge Players screen is never touched, kept or not
  * --only undoes just the names given
  * a second run finds nothing left to undo and writes no second audit entry
  * another club cannot reach this club's merges
  * --report writes one CSV row per merge for the club's review

CONTROLS (each must make the suite FAIL):
  MUTATE=keep   --keep is ignored: the confirmed join is undone too
  MUTATE=audit  every live merge is selected, not just the import joins: the hand merge is undone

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
        # a merge re-applies the club's match exclusions afterwards, which reads this table
        from app.services.game_exclusion_ddl import STATEMENTS as EXCLUSION_DDL
        from app.services.stat_exclusion_ddl import STATEMENTS as STAT_EXCLUSION_DDL
        for ddl in list(EXCLUSION_DDL) + list(STAT_EXCLUSION_DDL):
            await conn.execute(text(ddl))

    if MUTATE == "keep":
        real_select = script.select

        async def select_ignoring_keep(db, club_id, *, keep, only):
            return await real_select(db, club_id, keep=set(), only=only)
        script.select = select_ignoring_keep
    if MUTATE == "audit":
        script._AUDITED = ("SELECT removed_player_id::text FROM merge_logs "
                           "WHERE org_id = CAST(:org AS UUID)")

    org, other, season, grade = (uuid.uuid4() for _ in range(4))
    # (name, role) -> id. Keepers are the Cricket Australia records; the others are import players.
    keepers = {k: uuid.uuid4() for k in ("Ashwood, Malcolm", "Abbasov, Ildar", "Williams, B", "Davidson, Austin", "Hand, Keeper")}
    imports = {k: uuid.uuid4() for k in ("Ashwood, MS", "Abbasov, I", "Williams, BL", "Williams, BM", "Davidson, A", "Hand, Removed")}
    pairs = [("Ashwood, MS", "Ashwood, Malcolm", 3), ("Abbasov, I", "Abbasov, Ildar", 2),
             ("Williams, BL", "Williams, B", 2), ("Williams, BM", "Williams, B", 1),
             ("Davidson, A", "Davidson, Austin", 2)]
    games_for: dict[str, list] = {n: [uuid.uuid4() for _ in range(c)] for n, _k, c in pairs}
    games_for["Hand, Removed"] = [uuid.uuid4()]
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
        for gid in [g for gs in games_for.values() for g in gs] + list(own.values()):
            await db.execute(text("INSERT INTO games (id,grade_id,played_at) VALUES (:g,:gr,CAST(:d AS date))"),
                             {"g": str(gid), "gr": str(grade), "d": date(2014, 1, 1 + n % 28)})
            n += 1
        for k, gid in own.items():
            await db.execute(text("INSERT INTO game_appearances (game_id,player_id,team_name) VALUES (:g,:p,'1st XI')"),
                             {"g": str(gid), "p": str(keepers[k])})
        for name, gs in games_for.items():
            for gid in gs:
                await db.execute(text("INSERT INTO game_appearances (game_id,player_id,team_name) VALUES (:g,:p,'1st XI')"),
                                 {"g": str(gid), "p": str(imports[name])})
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

    async def player_exists(name):
        return await one("SELECT COUNT(*) FROM players WHERE id=:i", i=imports[name]) == 1

    async def live(name):
        return await one("SELECT COUNT(*) FROM merge_logs WHERE org_id=:o AND removed_player_id=:r AND undone_at IS NULL",
                         o=org, r=imports[name])

    print("\n# A. Before: every removed player is gone")
    check("six merges are live", await one("SELECT COUNT(*) FROM merge_logs WHERE org_id=:o AND undone_at IS NULL", o=org), 6)
    check("no import player exists", [await player_exists(n) for n in imports], [False] * 6)
    check("the join's audit entry is written for the five joins, not the hand merge",
          await one("SELECT COUNT(*) FROM audit_logs WHERE org_id=:o AND action='auto_merge_import_player'", o=org), 5)

    print("\n# B. Selection and dry run")
    async with async_session_maker() as db:
        undo, left = await script.select(db, org, keep={"ashwood, ms"}, only=set())
    check("it selects the four unconfirmed joins", sorted(m["removed_name"] for m in undo),
          ["Abbasov, I", "Davidson, A", "Williams, BL", "Williams, BM"])
    check("and leaves the confirmed one", [m["removed_name"] for m in left], ["Ashwood, MS"])
    check("the hand merge is in neither list", "Hand, Removed" in {m["removed_name"] for m in undo + left}, False)
    check("newest merge first, so two joins into one player come apart in order",
          [m["id"] for m in undo], sorted((m["id"] for m in undo), reverse=True))
    code = await script.run(str(org), apply=False, keep={"ashwood, ms"}, only=set(), by="test")
    check("a dry run changes nothing", [await live(n) for n in imports], [1, 1, 1, 1, 1, 1])
    check("...and exits clean", code, 0)
    check("...and writes no audit entry",
          await one("SELECT COUNT(*) FROM audit_logs WHERE org_id=:o AND action='undo_import_player_merges'", o=org), 0)

    print("\n# C. --only undoes just the names given")
    code = await script.run(str(org), apply=True, keep=set(), only={"abbasov, i"}, by="jack")
    check("Abbasov comes back with its games",
          (await player_exists("Abbasov, I"), await one("SELECT COUNT(*) FROM game_appearances WHERE player_id=:i", i=imports["Abbasov, I"])),
          (True, 2))
    check("nothing else was touched", [await live(n) for n in ("Ashwood, MS", "Williams, BL", "Williams, BM", "Davidson, A", "Hand, Removed")],
          [1, 1, 1, 1, 1])
    check("exits clean", code, 0)

    print("\n# D. Apply, keeping the confirmed join")
    report = os.path.join(tempfile.mkdtemp(), "joins.csv")
    code = await script.run(str(org), apply=True, keep={"ashwood, ms"}, only=set(), by="jack", report=report)
    check("the confirmed join stays merged", (await player_exists("Ashwood, MS"), await live("Ashwood, MS")), (False, 1))
    check("every other import player is back",
          [await player_exists(n) for n in ("Abbasov, I", "Davidson, A", "Williams, BL", "Williams, BM")], [True] * 4)
    check("each got its own games back",
          [await one("SELECT COUNT(*) FROM game_appearances WHERE player_id=:i", i=imports[n])
           for n in ("Davidson, A", "Williams, BL", "Williams, BM")], [2, 2, 1])
    check("the keeper keeps its own game", await one("SELECT COUNT(*) FROM game_appearances WHERE player_id=:i", i=keepers["Williams, B"]), 1)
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
    check("the report has a header and a row per merge (one kept, three undone: Abbasov already done)",
          (rows[0][1], len(rows) - 1), ("Import record (CSFW)", 4))
    check("...marking the kept one", [r[-1] for r in rows[1:] if r[1] == "Ashwood, MS"], ["kept merged"])

    print("\n# E. Run again, and the wrong club")
    code = await script.run(str(org), apply=True, keep={"ashwood, ms"}, only=set(), by="jack")
    check("nothing is left to undo, so no second run entry",
          await one("SELECT COUNT(*) FROM audit_logs WHERE org_id=:o AND action='undo_import_player_merges'", o=org), 2)
    check("the second run exits clean", code, 0)
    async with async_session_maker() as db:
        undo_o, left_o = await script.select(db, other, keep=set(), only=set())
    check("another club sees none of this club's merges", (undo_o, left_o), ([], []))

    print(f"\n{PASS} passed, {FAIL} failed")
    await engine.dispose()
    sys.exit(1 if FAIL else 0)


asyncio.run(main())
