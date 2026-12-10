"""Verification: Merge Clubs with players who are on both clubs' books.

Reported: merging Monash Cricket Club into Monash Morrow Cricket Club returned a
bare "Internal Server Error". Two clubs that merged in real life share players,
and a shared player carries the same PlayHQ id on both sides. The merge re-homed
the source player into the target club before merging the pair, which put two
rows with one PlayHQ id in one club and broke `uq_player_org_playhq_id`. The
error was not caught, so the request died with a 500.

Runs the SHIPPED route body (`club_admin.merge_club`) against a real Postgres:

  * a player shared by grassroots id AND PlayHQ id is merged onto the target's row
  * a player whose only shared key is the PlayHQ id is merged onto that row, not
    moved alongside it as a second record
  * a CricketStatz id the target club already uses does not block the move
  * a player merge that the pair merge refuses (409) does not take the rest of the
    club merge down: the player is left under the target club, unmerged, and the
    club merge finishes and archives the source
  * seasons, grades and games land on the target either way

Second report, from the production log after the first fix shipped: moving a
player failed on `fk_fee_members_player_same_org` while the source club's member
row still pointed at it. The source club's member rows stay on the source club
with the player link cleared, and each cleared link is in the audit entry.

CONTROL: against the original org_merge.py both runs raise IntegrityError on
`uq_player_org_playhq_id` or `uq_players_org_cricketstatz` (the reported 500):
19 of 22 checks fail. With the identity fix in but the `db.refresh(current_user)`
after a refused pair taken out, run 2 raises MissingGreenlet: 4 checks fail.

Run:  DATABASE_URL=postgresql+asyncpg://... python verification/verify_org_merge_shared_players.py
"""
from __future__ import annotations

import asyncio
import os
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("SECRET_KEY", "verify-secret-key-for-tests-only")

from fastapi import HTTPException
from sqlalchemy import text

from app.models.db import Base, User, async_session_maker, engine
import verify_merge_carry as mc

PASS = FAIL = 0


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


ORG_MERGE_LOGS = """
CREATE TABLE IF NOT EXISTS org_merge_logs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    source_org_id UUID REFERENCES organisations(id) ON DELETE SET NULL,
    source_org_name TEXT NOT NULL,
    target_org_id UUID NOT NULL REFERENCES organisations(id) ON DELETE CASCADE,
    performed_by_user_id UUID REFERENCES users(id) ON DELETE SET NULL,
    performed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    seasons_moved INTEGER NOT NULL DEFAULT 0,
    seasons_merged INTEGER NOT NULL DEFAULT 0,
    grades_moved INTEGER NOT NULL DEFAULT 0,
    grades_merged INTEGER NOT NULL DEFAULT 0,
    games_repointed INTEGER NOT NULL DEFAULT 0,
    players_moved INTEGER NOT NULL DEFAULT 0,
    players_merged INTEGER NOT NULL DEFAULT 0
)
"""

# Migrations 223 + 253, as main.py's lifespan runs them.
MEMBER_FK_DDL = (
    "DO $$ BEGIN ALTER TABLE players ADD CONSTRAINT uq_players_org_id UNIQUE (organisation_id, id); "
    "EXCEPTION WHEN duplicate_table OR duplicate_object THEN NULL; END $$",
    "ALTER TABLE fee_members DROP CONSTRAINT IF EXISTS fk_fee_members_player_same_org",
    "ALTER TABLE fee_members ADD CONSTRAINT fk_fee_members_player_same_org "
    "FOREIGN KEY (organisation_id, player_id) REFERENCES players (organisation_id, id) "
    "ON DELETE SET NULL (player_id) NOT VALID",
)

CS_DDL = (
    "ALTER TABLE players ADD COLUMN IF NOT EXISTS cricketstatz_player_id TEXT",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_players_org_cricketstatz_v ON players "
    "(organisation_id, cricketstatz_player_id) WHERE cricketstatz_player_id IS NOT NULL",
)


async def build(tag: str):
    """Two clubs that played in one shared competition and share players."""
    src, tgt, uid = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    ids = {k: uuid.uuid4() for k in (
        "s_season", "t_season", "s_only_season", "s_grade", "t_grade", "s_only_grade",
        "g_shared", "g_src_only",
        "s_both", "t_both", "s_phq", "t_phq", "s_cs", "t_cs", "s_solo", "s_refused", "t_refused",
    )}
    season_gid, grade_gid, only_gid = (str(uuid.uuid4()) for _ in range(3))
    async with async_session_maker() as db:
        await db.execute(text(
            "INSERT INTO organisations (id,name,slug,is_active) VALUES "
            "(:s,:sn,:ss,true),(:t,:tn,:ts,true)"),
            {"s": str(src), "sn": f"Monash {tag}", "ss": f"mon-{tag}",
             "t": str(tgt), "tn": f"Monash Morrow {tag}", "ts": f"monm-{tag}"})
        db.add(User(id=uid, email=f"sa-{tag}@example.com", password_hash="x"))
        await db.flush()
        for sid, org, gid in ((ids["s_season"], src, season_gid), (ids["t_season"], tgt, season_gid),
                              (ids["s_only_season"], src, only_gid)):
            await db.execute(text(
                "INSERT INTO seasons (id,organisation_id,name,year,grassroots_id) "
                "VALUES (:i,:o,'2019/20',2019,:g)"), {"i": str(sid), "o": str(org), "g": gid})
        for grid, sid, gid in ((ids["s_grade"], ids["s_season"], grade_gid),
                               (ids["t_grade"], ids["t_season"], grade_gid),
                               (ids["s_only_grade"], ids["s_only_season"], str(uuid.uuid4()))):
            await db.execute(text(
                "INSERT INTO grades (id,season_id,name,grassroots_id) VALUES (:i,:s,'1st XI',:g)"),
                {"i": str(grid), "s": str(sid), "g": gid})
        await db.execute(text("INSERT INTO games (id,grade_id) VALUES (:g,:gr),(:h,:hr)"),
                         {"g": str(ids["g_shared"]), "gr": str(ids["s_grade"]),
                          "h": str(ids["g_src_only"]), "hr": str(ids["s_only_grade"])})

        person_gid, phq_only, refused_gid = (str(uuid.uuid4()) for _ in range(3))
        players = (
            # same person on both books: same grassroots id and same PlayHQ id
            (ids["s_both"], src, "Smith, A", person_gid, "PHQ-SMITH", None),
            (ids["t_both"], tgt, "Smith, A", person_gid, "PHQ-SMITH", None),
            # same PlayHQ id, the target's row has a different grassroots id
            (ids["s_phq"], src, "Jones, B", str(uuid.uuid4()), "PHQ-JONES", None),
            (ids["t_phq"], tgt, "Jones, B", str(uuid.uuid4()), "PHQ-JONES", None),
            # a CricketStatz id that the target club already uses for someone else
            (ids["s_cs"], src, "Brown, C", str(uuid.uuid4()), None, "CS-7"),
            (ids["t_cs"], tgt, "Green, D", str(uuid.uuid4()), None, "CS-7"),
            # nothing shared: a plain move
            (ids["s_solo"], src, "White, E", str(uuid.uuid4()), "PHQ-WHITE", None),
            # a pair the pair merge will refuse (see the 409 run)
            (ids["s_refused"], src, "Black, F", refused_gid, "PHQ-BLACK", None),
            (ids["t_refused"], tgt, "Black, F", refused_gid, "PHQ-BLACK", None),
        )
        for pid, org, name, gid, phq, cs in players:
            await db.execute(text(
                "INSERT INTO players (id,organisation_id,name,status,grassroots_id,playhq_id,cricketstatz_player_id) "
                "VALUES (:i,:o,:n,'active',:g,:p,:c)"),
                {"i": str(pid), "o": str(org), "n": name, "g": gid, "p": phq, "c": cs})
        # The source club's member rows for a merged and a moved player.
        for key in ("s_both", "s_solo"):
            ids[f"m_{key}"] = uuid.uuid4()
            await db.execute(text(
                "INSERT INTO fee_members (id,organisation_id,player_id,full_name,email) "
                "VALUES (:m,:o,:p,'Member','m@example.com')"),
                {"m": str(ids[f"m_{key}"]), "o": str(src), "p": str(ids[key])})
        await db.execute(text(
            "INSERT INTO game_appearances (game_id,player_id,team_name) VALUES (:g,:p,'x'),(:g,:q,'x')"),
            {"g": str(ids["g_shared"]), "p": str(ids["s_both"]), "q": str(ids["s_solo"])})
        await db.commit()
    return src, tgt, uid, ids


async def run_route(src, tgt, uid):
    from app.routers.club_admin import merge_club
    async with async_session_maker() as db:
        user = await db.get(User, uid)
        return await merge_club(str(src), str(tgt), current_user=user, db=db)


async def main():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        from app.services.game_exclusion_ddl import STATEMENTS as GX_DDL
        for ddl in (*mc.EXTRA_DDL, ORG_MERGE_LOGS, *CS_DDL, *GX_DDL, *MEMBER_FK_DDL):
            await conn.execute(text(ddl))

    # ── Run 1: shared players, every pair merge succeeds ───────────────────
    print("Run 1: shared players")
    src, tgt, uid, ids = await build("a")
    try:
        result = await run_route(src, tgt, uid)
        err = None
    except Exception as exc:  # noqa: BLE001 — report the control's crash as a failed check
        result, err = None, f"{type(exc).__name__}: {str(exc).splitlines()[0][:160]}"
    check("merge returns without an error", err, None)
    result = result or {}
    check("source club archived",
          await one("SELECT archived_at IS NOT NULL FROM organisations WHERE id=:o", o=str(src)), True)
    check("no players left under the source club",
          await one("SELECT COUNT(*) FROM players WHERE organisation_id=:o", o=str(src)), 0)
    check("shared player (grassroots + PlayHQ) merged onto the target row",
          await one("SELECT COUNT(*) FROM players WHERE id=:i", i=str(ids["s_both"])), 0)
    check("its game came with it",
          await one("SELECT COUNT(*) FROM game_appearances WHERE game_id=:g AND player_id=:p",
                    g=str(ids["g_shared"]), p=str(ids["t_both"])), 1)
    check("PlayHQ-only match merged onto the target row, not a second record",
          await one("SELECT COUNT(*) FROM players WHERE organisation_id=:o AND playhq_id='PHQ-JONES'", o=str(tgt)), 1)
    check("... and the source row is gone",
          await one("SELECT COUNT(*) FROM players WHERE id=:i", i=str(ids["s_phq"])), 0)
    check("CricketStatz clash: player moved to the target",
          await one("SELECT organisation_id::text FROM players WHERE id=:i", i=str(ids["s_cs"])), str(tgt))
    check("... the target's own CricketStatz id is untouched",
          await one("SELECT cricketstatz_player_id FROM players WHERE id=:i", i=str(ids["t_cs"])), "CS-7")
    check("plain player moved with its PlayHQ id",
          await one("SELECT organisation_id::text || ':' || playhq_id FROM players WHERE id=:i", i=str(ids["s_solo"])),
          f"{tgt}:PHQ-WHITE")
    check("shared grade's game repointed to the target grade",
          await one("SELECT grade_id::text FROM games WHERE id=:g", g=str(ids["g_shared"])), str(ids["t_grade"]))
    check("source-only season moved to the target",
          await one("SELECT organisation_id::text FROM seasons WHERE id=:s", s=str(ids["s_only_season"])), str(tgt))
    check("source club's member rows kept on the source club, contact details intact",
          await one("SELECT COUNT(*) FROM fee_members WHERE organisation_id=:o AND email='m@example.com'", o=str(src)), 2)
    check("... with the player link cleared",
          await one("SELECT COUNT(*) FROM fee_members WHERE organisation_id=:o AND player_id IS NOT NULL", o=str(src)), 0)
    check("each cleared link recorded in the audit entry",
          await one("SELECT jsonb_array_length((details::jsonb)->'unlinked_members') FROM audit_logs "
                    "WHERE action='merge_organisation' AND org_id=:o", o=str(tgt)), 2)
    check("org merge log written",
          await one("SELECT players_merged FROM org_merge_logs WHERE source_org_id=:o", o=str(src)), 3)
    check("result reports no skipped pairs", len(result.get("skipped_player_conflicts", [None])), 0)

    # ── Run 2: one pair merge is refused with a 409 ────────────────────────
    print("Run 2: a pair merge refused mid-way")
    src, tgt, uid, ids = await build("b")
    import app.routers.admin as admin_mod
    real_core = admin_mod._merge_players_core
    refused = ids["s_refused"]

    async def core_refusing_one(db, keep_id, remove_id, org_id, current_user):
        if remove_id == refused:
            # Exactly what the real function does on an IntegrityError.
            await db.rollback()
            raise HTTPException(status_code=409, detail="Couldn't merge these players — test conflict")
        return await real_core(db, keep_id, remove_id, org_id, current_user)

    admin_mod._merge_players_core = core_refusing_one
    try:
        try:
            result = await run_route(src, tgt, uid)
            err = None
        except Exception as exc:  # noqa: BLE001
            result, err = None, f"{type(exc).__name__}: {str(exc).splitlines()[0][:160]}"
    finally:
        admin_mod._merge_players_core = real_core
    check("merge returns without an error", err, None)
    result = result or {}
    check("refused pair reported back", [c.get("source_player_id") for c in result.get("skipped_player_conflicts", [])],
          [str(refused)])
    check("refused player left under the target club, unmerged",
          await one("SELECT organisation_id::text FROM players WHERE id=:i", i=str(refused)), str(tgt))
    check("the target's own row for that person is untouched",
          await one("SELECT playhq_id FROM players WHERE id=:i", i=str(ids["t_refused"])), "PHQ-BLACK")
    check("source club archived",
          await one("SELECT archived_at IS NOT NULL FROM organisations WHERE id=:o", o=str(src)), True)
    check("no players left under the source club",
          await one("SELECT COUNT(*) FROM players WHERE organisation_id=:o", o=str(src)), 0)
    check("seasons and grades survived the refused pair's rollback",
          await one("SELECT organisation_id::text FROM seasons WHERE id=:s", s=str(ids["s_only_season"])), str(tgt))
    check("shared grade's game still repointed",
          await one("SELECT grade_id::text FROM games WHERE id=:g", g=str(ids["g_shared"])), str(ids["t_grade"]))

    print(f"\n{PASS} passed, {FAIL} failed")
    await engine.dispose()
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    asyncio.run(main())
