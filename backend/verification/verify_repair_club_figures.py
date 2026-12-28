"""Junior grades read as senior, and games a club merge left behind.

Reported by Oak Park St Francis de Sales (Dec 2026): "5 from 200 career matches
(excluding junior matches)" for a player on about 156, because "U 14 B", "16 B" and
"McCabe Shield 16 A" read as senior; and St Francis games Craigieburn synced first
missing from every merged player's totals.

Real Postgres, real `v_effective_*` views, the shipped merge route, repair script and
audit-page undo route.

    VERIFY_DATABASE_URL=postgresql+asyncpg://... python -m verification.verify_repair_club_figures

Control: on the commit before the change the name, merge and script checks fail, each as
a wrong answer or a reported absence.
"""
from __future__ import annotations

import asyncio
import importlib
import io
import os
import sys
import uuid
from contextlib import redirect_stdout
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from verification import verify_import_held_scorecards as base  # noqa: E402  (schema, engine, check)
from sqlalchemy import select, text  # noqa: E402
from app.models.db import (  # noqa: E402
    BattingInnings, BowlingSpell, Game, Grade, ManualEditLog, Milestone, Organisation, Player, Season, User,
)
from app.services import milestone_totals  # noqa: E402
from app.services.grade_labels import suggest_categories  # noqa: E402
from app.services.junior_hiding import guess_is_junior  # noqa: E402
import verify_merge_carry as mc  # noqa: E402
import verify_org_merge_shared_players as om  # noqa: E402

from app.services import public_cache  # noqa: E402

public_cache.ENABLED = False      # the kept public pages have their own suites and tables
check, Session = base.check, base.Session
OAK, STF, CRAIG = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
LUCAS, UID = uuid.uuid4(), uuid.uuid4()

JUNIOR = ("U 14 B", "16 B", "14 D", "McCabe Shield 16 A", "EBKCA Shield 14 A", "U 12 F", "U/16", "U-13s",
          "Under/14", "16 B (Sponsor)", "Under 14", "U14s", "Saturday U12 B", "Girls U 16",
          "Kurle Shield U12A", "Kookaburra Sports/VTCA U.18 Shield Div. 2")
SENIOR = ("Division 10 A", "Div 12 B", "Section 14 C", "Grade 12 A", "Over 40 A", "Veterans 16 A", "Melb U 2",
          "Kurle Shield", "Deer Park Club/Isaacs Howarth Shield", "Frank Keon Shield C1", "T20 - Group A1",
          "NWMCA SAHARA REAL ESTATE T/20", "1st XI", "B Grade", "Men's 12 A", "LOC 12 A", "Pool 10 B", "")


async def figures() -> dict:
    from app.services import aggregations
    getattr(aggregations, "forget_grid_cache", lambda *_: None)(str(OAK))
    async with Session() as db:
        got = (await milestone_totals.profile_totals(db, str(OAK), [str(LUCAS)]))[str(LUCAS)]
        whole = (await milestone_totals.totals_under(db, str(OAK), [str(LUCAS)], None))[str(LUCAS)]
    split = (got.get("split") or {}).get("without_junior") or whole
    return {"all": (whole["matches"], whole["wickets"]), "senior": (split["matches"], split["wickets"])}


async def script(*args) -> tuple:
    try:
        mod = importlib.import_module("app.scripts.repair_club_figures")
    except ImportError as e:
        return None, f"script missing: {e}"
    buf = io.StringIO()
    with redirect_stdout(buf):
        code = await mod.run(mod.parse(["oak", *args]))
    print("    " + buf.getvalue().strip().replace("\n", "\n    "))
    return code, buf.getvalue()


async def one(sql, **kw):
    async with Session() as db:
        return (await db.execute(text(sql), kw)).scalar()


async def seed() -> dict:
    ids = {}
    async with Session() as db:
        for oid, n, s in ((OAK, "Oak Park", "oak"), (STF, "St Francis", "stf"), (CRAIG, "Craigieburn", "craig")):
            db.add(Organisation(id=oid, name=n, slug=s))
        db.add(User(id=UID, email="sa@example.com", password_hash="x"))
        await db.flush()
        db.add(Player(id=LUCAS, organisation_id=STF, name="Bowler, Lucas", grassroots_id=str(uuid.uuid4())))
        day = date(2016, 10, 1)
        # (key, owner of the grade row, grade, stored categories, games, St Francis' opponent id)
        for key, owner, gname, cats, n, opp in (
                ("sen", STF, "Deer Park Shield", ["senior"], 20, None),
                ("jun", STF, "16 B", ["senior"], 7, None),
                ("jun2", STF, "U 14 B", None, 3, None),
                ("own", STF, "Lakes 12 A", ["womens"], 1, None),       # the club's own answer
                ("craig", CRAIG, "Deer Park Shield", ["senior"], 4, CRAIG),   # synced first by Craigieburn
                ("craigj", CRAIG, "16 B", ["senior"], 2, CRAIG),
                ("derby", OAK, "Deer Park Shield", ["senior"], 1, OAK)):      # St Francis v Oak Park
            sid, gid = uuid.uuid4(), uuid.uuid4()
            db.add(Season(id=sid, organisation_id=owner, name=f"Summer 2016/17 {key}", year=2016))
            await db.flush()
            db.add(Grade(id=gid, season_id=sid, name=gname, category=(cats or [None])[0], categories=cats))
            await db.flush()
            ids[key] = {"grade": gid, "games": []}
            for i in range(n):
                g, day = uuid.uuid4(), day + timedelta(days=1)
                home = i % 2 == 0
                db.add(Game(id=g, grade_id=gid, played_at=day, status="COMPLETED",
                            home_team="St Francis" if home else "Them", away_team="Them" if home else "St Francis",
                            home_org_id=STF if home else opp, away_org_id=opp if home else STF))
                await db.flush()
                db.add(BattingInnings(game_id=g, player_id=LUCAS, innings_number=1, runs=10, batting_position=5,
                                      not_out=False, did_not_bat=False))
                db.add(BowlingSpell(game_id=g, player_id=LUCAS, innings_number=2, overs=5, maidens=0, runs=20, wickets=2))
                ids[key]["games"].append(g)
        await db.commit()
    return ids


async def merge() -> dict:
    from app.routers.club_admin import merge_club
    async with Session() as db:
        return await merge_club(str(STF), str(OAK), current_user=await db.get(User, UID), db=db)


async def main() -> int:
    print("-- names")
    for n in JUNIOR:
        check(f"{n!r} reads junior", "junior" in suggest_categories(n), str(suggest_categories(n)))
    for n in SENIOR:
        check(f"{n!r} does not", "junior" not in suggest_categories(n), str(suggest_categories(n)))
    check("a girls' age group is junior and women's", set(suggest_categories("Girls U 16")) == {"junior", "womens"})
    check("the junior-hiding guess follows the same rule", guess_is_junior("U 14 B") and not guess_is_junior("Div 12 B"))

    await base.build_schema()
    async with base.engine.begin() as conn:
        from app.services.game_exclusion_ddl import STATEMENTS as GX
        for ddl in (*mc.EXTRA_DDL, om.ORG_MERGE_LOGS, *om.CS_DDL, *GX):
            await conn.execute(text(ddl))
    ids = await seed()

    print("\n-- the club merge")
    await merge()
    left = await one("SELECT COUNT(*) FROM games WHERE home_org_id=:s OR away_org_id=:s", s=str(STF))
    check("only the game the two clubs played each other still names the merged-away club", left == 1, str(left))
    d = ids["derby"]["games"][0]
    check("... and that one says one club each side",
          await one("SELECT home_org_id::text||away_org_id::text FROM games WHERE id=:g", g=str(d)) == f"{STF}{OAK}")
    f = await figures()
    check("all 38 games and 76 wickets count, the six Craigieburn synced first included", f["all"] == (38, 76), str(f))

    print("\n-- a merge made before the fix: the sides are still on the old club")
    moved = [g for k in ("craig", "craigj", "sen") for g in ids[k]["games"]]
    async with Session() as db:
        for c in ("home", "away"):
            await db.execute(text(f"UPDATE games SET {c}_org_id=:s WHERE {c}_org_id=:o AND id = ANY(:i)"),
                             {"s": str(STF), "o": str(OAK), "i": moved})
        db.add(Milestone(player_id=LUCAS, milestone_type="wickets", milestone_value=50, detail="50 career wickets",
                         achieved_at=date(2017, 1, 1)))
        await db.commit()
    f0 = await figures()
    check("it reproduces: 32 games, and only the 3 'U 14 B' games (nothing stored) read junior or not at all",
          f0["all"] == (32, 64) and f0["senior"][0] >= 29, str(f0))

    print("\n-- the script, dry run")
    code, out = await script()
    check("dry run exits 0", code == 0, str(out))
    check("... lists '16 B' and not the club's own 'Lakes 12 A' answer",
          code == 0 and "JUNIOR  16 B" in out and "Lakes" not in out)
    check("... and wrote nothing", await figures() == f0 and await one("SELECT COUNT(*) FROM manual_edit_logs") == 0)
    _, kept = await script("--keep-senior", "16 b", "--only", "grades")
    check("--keep-senior leaves a named grade alone", "nothing to repair" in kept, kept)

    print("\n-- applied")
    code, out = await script("--apply")
    f1 = await figures()
    check("career: 38 games, 76 wickets", f1["all"] == (38, 76), str(f1))
    check("without junior: 26 games, 52 wickets (7 + 3 + 2 junior games out)", f1["senior"] == (26, 52), str(f1))
    check("'16 B' stored as junior", await one("SELECT category||array_to_string(categories,',') FROM grades WHERE id=:g",
                                              g=str(ids["jun"]["grade"])) == "juniorjunior")
    check("the club's own category kept", await one("SELECT category FROM grades WHERE id=:g",
                                                    g=str(ids["own"]["grade"])) == "womens")
    check("Craigieburn's own grade row untouched", await one("SELECT category FROM grades WHERE id=:g",
                                                            g=str(ids["craigj"]["grade"])) == "senior")
    check("the 50 wickets keeps its date", await one("SELECT achieved_at FROM milestones WHERE milestone_type='wickets' "
                                                     "AND milestone_value=50") == date(2017, 1, 1))
    dated = await one("SELECT COUNT(*) FROM milestones WHERE achieved_at IS NOT NULL")
    check("nothing new is dated, so nothing is emailed as just reached", dated == 1, str(dated))
    _, again = await script("--apply")
    check("a second run finds nothing", "nothing to repair" in again, again)

    print("\n-- undo: the games by the audit page, the grades by the script")
    async with Session() as db:
        logs = {l.action: l.id for l in (await db.execute(select(ManualEditLog))).scalars()}
    check("one audit entry each", set(logs) == {"reclassify_junior_grades", "move_merged_club_games"}, str(logs))
    if len(logs) == 2:
        from app.routers.manual_entries import undo_edit
        async with Session() as db:
            club = await db.get(Organisation, OAK)
            r = await undo_edit(logs["move_merged_club_games"], db=db, current_user=SimpleNamespace(id=UID), club=club)
        check("the audit page undoes the games", r.get("undone") is True and (await figures())["all"] == (32, 64),
              str(await figures()))
        await script("--undo", str(logs["reclassify_junior_grades"]), "--apply")
        check("the script undoes the grades", await one("SELECT category FROM grades WHERE id=:g",
                                                        g=str(ids["jun"]["grade"])) == "senior")
        check("back to where it started", await figures() == f0, f"{await figures()} {f0}")
        code, _ = await script("--undo", str(logs["reclassify_junior_grades"]), "--apply")
        check("a second undo is refused", code == 1)

    print(f"\n{base.PASS} passed, {base.FAIL} failed")
    for x in base.FAILURES:
        print("  -", x)
    await base.engine.dispose()
    return 1 if base.FAIL else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
