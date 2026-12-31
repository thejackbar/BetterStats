"""A player brought back by Undo Merge must not break every later sync of the club. Real Postgres.

Reported (31 Dec 2026): Melville's scheduled sync died twice in a row on season 4 of 32 with
``UniqueViolationError players_pkey`` for one player. That person also plays for a club that synced first, so
Melville's row for them has ``id = uuid5(club, participant id)``. Undo Merge re-created it with ``grassroots_id``
set to the row's own id, not the Cricket Australia one. Sync looked it up by participant id, found nothing, worked
out the same uuid5 for a "new" row, and the insert ended the run.

Drives the shipped `sync_organisation`, `_merge_players_core`, `undo_merge`, `claim_participant` and
`claim_fill_in`. Only the Cricket Australia client is stubbed.

CONTROL MODE. BACKEND=<checkout of the commit before> runs the same checks on the old code. The syncs after an undo
raise the reported error (caught here and reported), and the new clubs' ordinary ids still pass.

Run:  DATABASE_URL=postgresql+asyncpg://root@localhost:5544/suite python verification/verify_undone_merge_sync_identity.py
      (drops and rebuilds the schema; the server needs max_locks_per_transaction of about 1024)
"""
from __future__ import annotations

import asyncio
import logging
import os
import sys
import uuid
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(Path(os.environ.get("BACKEND", HERE.parent))))
os.environ.setdefault("SECRET_KEY", "verify-secret-key-for-tests-only")

from sqlalchemy import text  # noqa: E402

from app.models.db import Base, Organisation, async_session_maker as Session, engine  # noqa: E402
from app.routers import players as players_router  # noqa: E402
from app.routers.admin import UndoMergeRequest, _merge_players_core, undo_merge  # noqa: E402
from app.services import fill_in_stats, playhq_client, sync  # noqa: E402
from app.services.player_privacy_ddl import STATEMENTS as PRIVACY_DDL  # noqa: E402
import verify_merge_carry as mc  # noqa: E402

PASS = FAIL = 0
FIRST, CLUB = uuid.uuid4(), uuid.uuid4()
USER = SimpleNamespace(id=uuid.uuid4(), username="verifier", role="admin")
SHARED, LEGACY, NEWCOMER, HIDDEN, LOCAL = (str(uuid.uuid4()) for _ in range(5))
FEED: dict = {}


def check(label, got, want=True):
    global PASS, FAIL
    if got == want:
        PASS += 1
        print(f"  ok   {label}")
    else:
        FAIL += 1
        print(f"  FAIL {label}: got {got!r}, want {want!r}")


async def ex(sql, **kw):
    async with Session() as s:
        await s.execute(text(sql), kw)
        await s.commit()


async def q(sql, **kw):
    async with Session() as s:
        return (await s.execute(text(sql), kw)).all()


async def run_sync(org) -> str:
    try:
        await sync.sync_organisation(str(org))
        return "completed"
    except Exception as e:  # the control run must report the reported error, not die on it
        return type(getattr(e, "orig", e)).__name__ + (" players_pkey" if "players_pkey" in str(e) else "")


async def person(guid, org=CLUB):
    """The club's rows for one participant, under any id they could be filed as: (id, grassroots_id, runs)."""
    return [(str(r[0]), r[1], int(r[2])) for r in await q("""
        SELECT p.id, p.grassroots_id, COALESCE((SELECT SUM(runs) FROM player_season_stats x WHERE x.player_id = p.id), 0)
          FROM players p WHERE p.organisation_id = :o AND (p.grassroots_id = :g OR p.id IN (:a, :b)) ORDER BY 1""",
        o=org, g=guid, a=uuid.UUID(guid), b=uuid.uuid5(org, guid))]


async def merge(keep, remove) -> int:
    async with Session() as s:
        await _merge_players_core(s, uuid.UUID(str(keep)), uuid.UUID(str(remove)), CLUB, USER)
    return (await q("SELECT MAX(id) FROM merge_logs"))[0][0]


async def undo(log_id) -> str:
    async with Session() as s:
        try:
            return (await undo_merge(UndoMergeRequest(merge_log_id=log_id, org_id=str(CLUB)), db=s, current_user=USER))["status"]
        except Exception as e:
            return type(e).__name__


async def hand_added(name) -> uuid.UUID:
    pid = uuid.uuid4()
    await ex("INSERT INTO players (id, organisation_id, name) VALUES (:i, :o, :n)", i=pid, o=CLUB, n=name)
    return pid


async def main():
    logging.disable(logging.CRITICAL)
    async with engine.begin() as c:
        await c.execute(text("DROP SCHEMA public CASCADE"))
        await c.execute(text("CREATE SCHEMA public"))
        await c.execute(text("CREATE EXTENSION IF NOT EXISTS pgcrypto"))
        await c.run_sync(Base.metadata.create_all)
        for ddl in list(mc.EXTRA_DDL) + list(PRIVACY_DDL):
            await c.execute(text(ddl))
        for i, n in ((FIRST, "First CC"), (CLUB, "Second CC")):
            await c.execute(text("INSERT INTO organisations (id, name, slug, is_active) VALUES (:i, :n, :s, true)"),
                            {"i": i, "n": n, "s": n.lower().replace(" ", "-")})

    async def get_organisation(o):
        return {"id": o, "name": "", "shortName": ""}

    async def lookup(*a):
        return None

    async def seasons(o):
        return [{"id": str(uuid.uuid5(uuid.UUID(o), str(y))), "name": f"Summer {y}/{y - 1999}", "startDate": f"{y}-10-01"}
                for y in (2025, 2024)]

    async def batting(o, season, grade=None):
        return [{"id": g, "name": n, "statistics": {"matches": 5, "battingInnings": 5, "battingAggregate": runs}}
                for g, n, runs in FEED.get(o, [])]

    async def none(*a, **k):
        return []

    async def no_games(*a, **k):
        return {"gr_games_new": 0}

    playhq_client.get_organisation = get_organisation
    playhq_client.lookup_playhq_id = lookup
    playhq_client.get_seasons = seasons
    playhq_client.get_teams = none
    playhq_client.get_batting_stats = batting
    playhq_client.get_bowling_stats = playhq_client.get_fielding_stats = none
    sync.sync_grassroots_game_level_data = no_games

    # Everyone but LOCAL also played for the club that synced first, two seasons of figures each.
    first = [(SHARED, "Shared, Sam", 1), (LEGACY, "Legacy, Lee", 1), (HIDDEN, "Hidden, Hal", 1), (NEWCOMER, "New, Nic", 1)]
    FEED[str(FIRST)] = first
    FEED[str(CLUB)] = [(SHARED, "Shared, Sam", 100), (LEGACY, "Legacy, Lee", 40), (HIDDEN, "Hidden, Hal", 30),
                       (LOCAL, "Local, Lou", 20)]
    own = {g: str(uuid.uuid5(CLUB, g)) for g in (SHARED, LEGACY, HIDDEN, NEWCOMER)}

    print("\nOrdinary ids are what they always were")
    check("the first club syncs", await run_sync(FIRST), "completed")
    check("the second club syncs", await run_sync(CLUB), "completed")
    check("the first club's row is the Cricket Australia id", await person(SHARED, FIRST), [(SHARED, SHARED, 2)])
    check("the second club's is its own id for them", await person(SHARED), [(own[SHARED], SHARED, 200)])
    check("somebody only the second club has keeps the raw id", await person(LOCAL), [(LOCAL, LOCAL, 40)])

    print("\nMerge, undo, sync")
    twin = await hand_added("Shared, S")
    log = await merge(twin, own[SHARED])
    check("the merge took the synced record away", await person(SHARED), [])
    check("undo works", await undo(log), "undone")
    check("they are back with their Cricket Australia id and figures", await person(SHARED), [(own[SHARED], SHARED, 200)])
    check("the next sync completes", await run_sync(CLUB), "completed")
    check("and there is one record of them", await person(SHARED), [(own[SHARED], SHARED, 200)])

    print("\nThe reported state: a record an older undo left holding its own id")
    await ex("UPDATE players SET grassroots_id = id::text WHERE id = :i", i=uuid.UUID(own[LEGACY]))
    await ex("UPDATE player_season_stats SET runs = 0 WHERE player_id = :i", i=uuid.UUID(own[LEGACY]))
    n = (await q("SELECT COUNT(*) FROM players WHERE organisation_id = :o", o=CLUB))[0][0]
    check("the sync completes", await run_sync(CLUB), "completed")
    check("the record has its id back and this run's figures", await person(LEGACY), [(own[LEGACY], LEGACY, 80)])
    check("no player was added", (await q("SELECT COUNT(*) FROM players WHERE organisation_id = :o", o=CLUB))[0][0], n)
    check("the other club's record is untouched", await person(LEGACY, FIRST), [(LEGACY, LEGACY, 2)])
    check("a second sync is the same", (await run_sync(CLUB), await person(LEGACY)),
          ("completed", [(own[LEGACY], LEGACY, 80)]))

    print("\nUndoing a merge that was made before the id was written down")
    async def forget(log_id):
        if (await q("SELECT 1 FROM information_schema.columns WHERE table_name = 'merge_logs' "
                    "AND column_name = 'removed_player_grassroots_id'")):
            await ex("UPDATE merge_logs SET removed_player_grassroots_id = NULL WHERE id = :i", i=log_id)
    log = await merge(twin, own[LEGACY])
    await forget(log)
    check("undo works", await undo(log), "undone")
    check("it does not claim an id we made up", (await q("SELECT grassroots_id FROM players WHERE id = :i",
                                                        i=uuid.UUID(own[LEGACY])))[0][0], None)
    check("the next sync completes and fills it in", (await run_sync(CLUB), await person(LEGACY)),
          ("completed", [(own[LEGACY], LEGACY, 80)]))
    log = await merge(twin, LOCAL)
    await forget(log)
    check("a record whose id IS the Cricket Australia one gets it straight back", (await undo(log), await person(LOCAL)),
          ("undone", [(LOCAL, LOCAL, 40)]))

    print("\nRecords that should not be given an id")
    extra = await hand_added("Shared, Sammy")
    log = await merge(twin, extra)
    check("a hand-added player comes back with none", (await undo(log), (await q(
        "SELECT grassroots_id FROM players WHERE id = :i", i=extra))[0][0]), ("undone", None))
    log = await merge(twin, own[SHARED])
    await ex("UPDATE players SET grassroots_id = :g WHERE id = :i", g=SHARED, i=twin)
    check("undo works when the kept record has taken the id since", await undo(log), "undone")
    check("which stays with the record that holds it", sorted(
        (r[0], r[1]) for r in await q("SELECT id::text, grassroots_id FROM players WHERE id IN (:a, :b)",
                                      a=twin, b=uuid.UUID(own[SHARED]))), sorted([(str(twin), SHARED), (own[SHARED], None)]))
    newer = str(uuid.uuid4())
    await ex("UPDATE players SET grassroots_id = :g WHERE id = :i", g=newer, i=uuid.UUID(own[LEGACY]))
    check("a record holding a newer real id keeps it, and the sync completes",
          (await run_sync(CLUB), await person(LEGACY)), ("completed", [(own[LEGACY], newer, 80)]))

    print("\nThe club's own id for somebody is on a row a club merge moved to another club")
    await ex("DELETE FROM players WHERE id = :i", i=uuid.UUID(own[SHARED]))
    await ex("UPDATE players SET grassroots_id = NULL WHERE id = :i", i=twin)
    await ex("INSERT INTO players (id, organisation_id, name) VALUES (:i, :o, 'Moved, M')", i=uuid.UUID(own[SHARED]), o=FIRST)
    check("the sync completes", await run_sync(CLUB), "completed")
    got = await person(SHARED)
    check("they get one record, with their figures", [(r[0] in (SHARED, own[SHARED]), r[1:]) for r in got],
          [(False, (SHARED, 200))])
    check("a second sync finds it", (await run_sync(CLUB), await person(SHARED)), ("completed", got))
    check("the moved row is untouched", [tuple(r) for r in await q(
        "SELECT organisation_id, name, grassroots_id FROM players WHERE id = :i", i=uuid.UUID(own[SHARED]))],
        [(FIRST, "Moved, M", None)])

    print("\nSomebody who asked to be removed, on a record that had lost its id")
    await ex("UPDATE players SET grassroots_id = NULL WHERE id = :i", i=uuid.UUID(own[HIDDEN]))
    await ex("INSERT INTO player_privacy_suppressions (grassroots_id, reason, created_by) VALUES (:g, 'asked', 'x')", g=HIDDEN)
    check("the sync completes", await run_sync(CLUB), "completed")
    check("and they are hidden", [tuple(r) for r in await q(
        "SELECT grassroots_id, is_public, privacy_hidden_at IS NOT NULL FROM players WHERE id = :i",
        i=uuid.UUID(own[HIDDEN]))], [(HIDDEN, False, True)])

    print("\nClaiming a fill-in works out the same id, so it had the same fault")

    async def claim(how):
        await ex("UPDATE players SET grassroots_id = id::text WHERE id = :i", i=uuid.UUID(own[NEWCOMER]))
        async with Session() as s:
            try:
                if how == "stats":
                    p = await fill_in_stats.claim_participant(s, CLUB, NEWCOMER, "New, Nic")
                    await s.commit()
                    return str(p.id)
                await players_router.claim_fill_in(
                    players_router.ClaimFillInRequest(grassroots_participant_id=NEWCOMER, name="New, Nic"),
                    db=s, current_user=USER, club=await s.get(Organisation, CLUB))
                return "claimed"
            except Exception as e:
                return getattr(e, "detail", None) or type(e).__name__
    async with Session() as s:
        p = await fill_in_stats.claim_participant(s, CLUB, NEWCOMER, "New, Nic")
        await s.commit()
    check("a first claim makes the club's own id", (str(p.id), p.grassroots_id), (own[NEWCOMER], NEWCOMER))
    check("adding their figures finds the record", await claim("stats"), own[NEWCOMER])
    check("the Claim button finds it", await claim("button"), "claimed")
    check("and puts the id back", await person(NEWCOMER), [(own[NEWCOMER], NEWCOMER, 0)])

    print(f"\n{PASS} passed, {FAIL} failed")
    await engine.dispose()
    sys.exit(1 if FAIL else 0)


asyncio.run(main())
