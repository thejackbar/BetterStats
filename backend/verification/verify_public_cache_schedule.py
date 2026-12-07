"""Verification: scheduled rebuilds of the public-page caches (services/public_cache_schedule.py).

A Super Admin picks a set of clubs on All Clubs and a time (2am tomorrow). The schedule is a row in
`public_cache_schedules`, so a restart loses nothing, and a loop runs it through the same one-club-at-a-time
runner a manual rebuild uses. This suite runs the real service and the real route bodies against a real Postgres:

  * the shared DDL (run twice, as the lifespan does) and a downgrade that drops only its own table;
  * create, list (order, cap), cancel (pending only, the row stays), the validation the route applies;
  * a tick: nothing due, one due, the earliest first, one at a time, a busy runner makes it wait, two racing ticks
    start one run, a lost race gives the row back;
  * a late run is skipped and says so; switched off is skipped and says so; a club deleted since is skipped and
    counted; progress and failures are written to the row; a stop mid-run ends it as cut short;
  * a restart marks a running row interrupted; the loop does that first and then runs what is due;
  * the lifespan and alembic wiring.

The bulk runner itself (order, cancel, dedupe, cap) is proved in verify_public_cache.py; here its builds are
stubbed so the suite measures the scheduling and not the caches.

Needs its own scratch database, EMPTY, whose name contains 'schedule' (it refuses to run elsewhere; it creates and
drops small `users` and `organisations` stub tables and the schedules table):

  createdb sv_schedule
  DATABASE_URL=postgresql+asyncpg://root@/sv_schedule?host=/var/run/postgresql \
      python verification/verify_public_cache_schedule.py
"""
from __future__ import annotations

import asyncio
import datetime as dt
import inspect
import json
import os
import sys
import uuid
from pathlib import Path

os.environ.setdefault("SECRET_KEY", "x")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi import HTTPException  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.models.db import async_session_maker  # noqa: E402
from app.services import public_cache as pc  # noqa: E402
from app.services import public_cache_schedule as ps  # noqa: E402
from app.services.public_cache_schedule_ddl import DOWNGRADE_406, STATEMENTS  # noqa: E402

FAIL = 0


def check(label, got, want=True):
    global FAIL
    ok = got == want
    if not ok:
        FAIL += 1
    print(f"  {'ok  ' if ok else 'FAIL'} {label}" + ("" if ok else f"   got {got!r}, want {want!r}"))


def ok(label, cond, detail=None):
    global FAIL
    if not cond:
        FAIL += 1
    print(f"  {'ok  ' if cond else 'FAIL'} {label}" + ("" if cond else f"   {detail!r}"))


async def sql(stmt, **params):
    async with async_session_maker() as s:
        r = await s.execute(text(stmt), params)
        await s.commit()
        return r


async def one(stmt, **params):
    async with async_session_maker() as s:
        return (await s.execute(text(stmt), params)).first()


NOW = lambda: dt.datetime.now(dt.timezone.utc)   # noqa: E731
USER = uuid.uuid4()
CLUBS = [uuid.uuid4() for _ in range(5)]
GONE = uuid.uuid4()                                # never inserted


class Admin:
    id = USER


# ── stubs for the bulk runner's own builds ──────────────────────────────────────────────────────

BUILT = []
FAILING = set()
DELAY = [0.0]


def install_runner():
    pc.reset_for_tests()
    BUILT.clear()
    FAILING.clear()
    DELAY[0] = 0.0
    pc.ENABLED = True

    def fake_schedule(org, reason="data", **kw):
        BUILT.append(str(org))
        pc._state(str(org)).last = {"failures": ["boom"] if str(org) in FAILING else [], "seconds": 0.0}
        return True

    async def fake_wait(org, timeout=0):
        await asyncio.sleep(DELAY[0])
    pc.schedule = fake_schedule
    pc.wait_idle = fake_wait


async def wait_bulk(timeout=10.0):
    t = asyncio.get_running_loop().time()
    while pc.bulk_status()["running"] and asyncio.get_running_loop().time() - t < timeout:
        await asyncio.sleep(0.02)
    await asyncio.sleep(0.1)       # the on_finish callback writes the row just after the flag clears


async def fresh():
    await sql("DELETE FROM public_cache_schedules")
    install_runner()


async def due(ids=None, *, ago=60, label="Current trials", status="pending"):
    """Insert a schedule that fell due `ago` seconds ago."""
    ids = [str(i) for i in (ids if ids is not None else CLUBS[:2])]
    sid = uuid.uuid4()
    await sql("INSERT INTO public_cache_schedules (id, run_at, club_ids, label, total, status) "
              "VALUES (:id, :t, CAST(:c AS jsonb), :l, :n, :st)",
              id=sid, t=NOW() - dt.timedelta(seconds=ago), c=json.dumps(ids), l=label, n=len(ids), st=status)
    return sid


async def row(sid):
    r = await one("SELECT status, total, done, failed_clubs, note, started_at, finished_at, cancelled_at "
                  "FROM public_cache_schedules WHERE id = :id", id=sid)
    return dict(r._mapping) if r else None


# ── sections ────────────────────────────────────────────────────────────────────────────────────

async def setup():
    await sql("DROP TABLE IF EXISTS public_cache_schedules")
    await sql("DROP TABLE IF EXISTS organisations")
    await sql("DROP TABLE IF EXISTS users")
    await sql("CREATE TABLE users (id UUID PRIMARY KEY, username TEXT, display_name TEXT)")
    await sql("CREATE TABLE organisations (id UUID PRIMARY KEY, workspace_kind TEXT)")
    await sql("INSERT INTO users (id, username, display_name) VALUES (:i, 'root', 'Root Admin')", i=USER)
    for c in CLUBS:
        await sql("INSERT INTO organisations (id) VALUES (:i)", i=c)
    for _ in range(2):                      # twice, as the lifespan does on every boot
        for stmt in STATEMENTS:
            await sql(stmt)


async def t_ddl():
    check("the DDL ran twice without error", (await one("SELECT to_regclass('public_cache_schedules') IS NOT NULL"))[0], True)
    cols = {r[0] for r in (await sql("SELECT column_name FROM information_schema.columns WHERE table_name = 'public_cache_schedules'")).all()}
    ok("it has the columns the service reads", {"id", "run_at", "club_ids", "label", "status", "total", "done", "failed_clubs", "created_by_user_id", "started_at", "finished_at", "cancelled_at", "note"} <= cols, cols)
    check("a new row defaults to pending with zero done", tuple(await one(
        "INSERT INTO public_cache_schedules (run_at, club_ids) VALUES (now(), '[]') RETURNING status, done, failed_clubs, label")), ("pending", 0, 0, ""))
    await sql("DELETE FROM public_cache_schedules")
    for stmt in DOWNGRADE_406:
        await sql(stmt)
    check("the downgrade drops the table and nothing else",
          ((await one("SELECT to_regclass('public_cache_schedules') IS NULL"))[0],
           (await one("SELECT count(*) FROM organisations"))[0], (await one("SELECT count(*) FROM users"))[0]), (True, 5, 1))
    for stmt in STATEMENTS:
        await sql(stmt)


async def t_create_list_cancel():
    await fresh()
    when = NOW() + dt.timedelta(hours=5)
    r = await ps.create(run_at=when, club_ids=CLUBS[:3], label="x" * 500, user_id=USER)
    check("create returns a pending schedule for the clubs", (r["status"], r["clubs"], r["total"], r["done"]), ("pending", 3, 3, 0))
    check("it names who made it", r["created_by"], "Root Admin")
    check("the label is cut to 200 characters", len(r["label"]), 200)
    ok("the time is kept as an instant", abs((dt.datetime.fromisoformat(r["run_at"]) - when).total_seconds()) < 1, r["run_at"])
    later = await ps.create(run_at=when + dt.timedelta(hours=1), club_ids=CLUBS[:1], label="b", user_id=None)
    check("a schedule can be made with no user (a deleted user's rows keep working)", later["created_by"], None)
    names = [i["label"][:1] for i in (await ps.list_schedules())]
    check("waiting schedules are listed soonest first", names, ["x", "b"])

    got = await ps.cancel(r["id"], USER)
    check("a pending schedule can be cancelled", got["status"], "cancelled")
    ok("and says when", got["cancelled_at"] is not None, got)
    check("the row is still there, marked cancelled", (await row(uuid.UUID(r["id"])))["status"], "cancelled")
    check("it is still listed (history), after the waiting ones", [i["status"] for i in await ps.list_schedules()], ["pending", "cancelled"])
    check("cancelling it again says it is not pending", await ps.cancel(r["id"], USER), "not_pending")
    check("an unknown id says there is none", await ps.cancel(str(uuid.uuid4()), USER), None)
    check("a malformed id says there is none", await ps.cancel("nope", USER), None)
    running = await due(status="running")
    check("a running schedule cannot be cancelled", await ps.cancel(str(running), USER), "not_pending")
    check("and was not changed", (await row(running))["status"], "running")

    await fresh()
    for i in range(ps.MAX_LISTED_FINISHED + 5):
        sid = await due(status="done")
        await sql("UPDATE public_cache_schedules SET finished_at = now() - make_interval(mins => :m) WHERE id = :id", m=i, id=sid)
    pend = await due(status="pending", ago=-3600)
    items = await ps.list_schedules()
    check("finished schedules are capped", len(items), ps.MAX_LISTED_FINISHED + 1)
    check("and the waiting one comes first", items[0]["id"], str(pend))
    fin = [i["finished_at"] for i in items[1:]]
    check("finished ones are newest first", fin, sorted(fin, reverse=True))

    await fresh()
    r = await ps.create(run_at=NOW() + dt.timedelta(hours=1), club_ids=CLUBS[:1], label="", user_id=USER)
    await sql("DELETE FROM users WHERE id = :i", i=USER)
    kept = await row(uuid.UUID(r["id"]))
    check("deleting the user keeps the schedule", kept["status"] if kept else "deleted with the user", "pending")
    listed = await ps.list_schedules()
    check("and blanks who made it", listed[0]["created_by"] if listed else "no schedule listed", None)
    await sql("INSERT INTO users (id, username, display_name) VALUES (:i, 'root', 'Root Admin')", i=USER)


async def t_tick_basic():
    await fresh()
    check("nothing due: nothing starts", await ps.tick(), None)
    future = await due(ago=-3600)
    check("a schedule that is not due yet is left alone", (await ps.tick(), (await row(future))["status"]), (None, "pending"))
    await sql("DELETE FROM public_cache_schedules")

    sid = await due(CLUBS[:3], ago=120)
    check("a due schedule starts", await ps.tick(), str(sid))
    mid = await row(sid)
    check("it is claimed as running with a start time", (mid["status"], mid["started_at"] is not None), ("running", True))
    await wait_bulk()
    r = await row(sid)
    check("it finishes done with every club built", (r["status"], r["done"], r["total"], r["failed_clubs"]), ("done", 3, 3, 0))
    ok("with an end time", r["finished_at"] is not None, r)
    check("the clubs were built in the order stored", BUILT, [str(c) for c in CLUBS[:3]])

    await fresh()
    FAILING.add(str(CLUBS[1]))
    sid = await due(CLUBS[:3])
    await ps.tick()
    await wait_bulk()
    r = await row(sid)
    check("a club whose pages failed is counted and the run still finishes", (r["status"], r["done"], r["failed_clubs"]), ("done", 3, 1))


async def t_progress_written():
    await fresh()
    DELAY[0] = 0.25
    sid = await due(CLUBS[:3])
    await ps.tick()
    await asyncio.sleep(0.4)
    mid = await row(sid)
    ok("progress is written to the row as clubs finish", mid["status"] == "running" and 1 <= mid["done"] < 3, mid)
    await wait_bulk(15)
    check("and it ends complete", (await row(sid))["done"], 3)


async def t_late_disabled_gone():
    await fresh()
    sid = await due(ago=ps.MAX_LATE_SECONDS + 600)
    check("a schedule far past due is picked up", await ps.tick(), str(sid))
    r = await row(sid)
    check("but skipped, not run", (r["status"], BUILT), ("skipped", []))
    ok("and says why", "Missed" in (r["note"] or "") and r["finished_at"] is not None, r)
    sid = await due(ago=ps.MAX_LATE_SECONDS - 600)
    await ps.tick()
    await wait_bulk()
    check("one only a little late still runs", (await row(sid))["status"], "done")

    await fresh()
    pc.ENABLED = False
    sid = await due()
    await ps.tick()
    r = await row(sid)
    check("with rebuilds switched off the schedule is skipped and says so", (r["status"], BUILT, "switched off" in (r["note"] or "")), ("skipped", [], True))

    await fresh()
    sid = await due([CLUBS[0], GONE, CLUBS[1]])
    await ps.tick()
    await wait_bulk()
    r = await row(sid)
    check("a club that no longer exists is skipped, the rest built", (r["status"], r["done"], r["total"], BUILT), ("done", 2, 2, [str(CLUBS[0]), str(CLUBS[1])]))
    ok("and the note counts the skipped one", "1 club no longer exist" in (r["note"] or ""), r["note"])
    await fresh()
    sid = await due([GONE])
    await ps.tick()
    r = await row(sid)
    check("a schedule whose clubs are all gone finishes done with nothing built", (r["status"], r["total"], BUILT), ("done", 0, []))


async def t_one_at_a_time():
    await fresh()
    pc._bulk["running"] = True
    sid = await due()
    check("with a rebuild already running, a due schedule waits", (await ps.tick(), (await row(sid))["status"]), (None, "pending"))
    r = await row(sid)
    check("and the waiting row is left untouched (not claimed, not started, no note)",
          (r["started_at"], r["note"], r["total"]), (None, None, 2))
    gone_sid = await due([CLUBS[0], GONE], ago=600)   # earlier than `sid`, so a tick would claim it first
    await ps.tick()
    r = await row(gone_sid)
    check("a waiting row is not even checked for deleted clubs", (r["status"], r["note"], r["total"]), ("pending", None, 2))
    await sql("DELETE FROM public_cache_schedules WHERE id = :i", i=gone_sid)
    pc._bulk["running"] = False
    check("and starts when the runner is free", await ps.tick(), str(sid))
    await wait_bulk()

    await fresh()
    DELAY[0] = 0.15
    late = await due(CLUBS[2:3], ago=60)
    early = await due(CLUBS[:2], ago=600)
    check("the earliest due runs first", await ps.tick(), str(early))
    check("and while it runs the next does not start", await ps.tick(), None)
    await wait_bulk(15)
    check("then the next one starts", await ps.tick(), str(late))
    await wait_bulk(15)
    check("both finish, in due order, never together", (BUILT, (await row(early))["status"], (await row(late))["status"]),
          ([str(CLUBS[0]), str(CLUBS[1]), str(CLUBS[2])], "done", "done"))

    await fresh()
    started = []
    real = pc.start_bulk
    pc.start_bulk = lambda ids, reason="manual", **kw: started.append(list(ids)) or True
    try:
        sid = await due()
        a, b = await asyncio.gather(ps.tick(), ps.tick())
        check("two racing ticks start the schedule once", (sorted(x for x in (a, b) if x), len(started)), ([str(sid)], 1))
    finally:
        pc.start_bulk = real

    await fresh()
    real = pc.start_bulk
    pc.start_bulk = lambda ids, reason="manual", **kw: False
    try:
        sid = await due()
        check("if the runner was taken a moment earlier, the tick starts nothing", await ps.tick(), None)
        r = await row(sid)
        check("and the schedule goes back to waiting, not lost", (r["status"], r["started_at"]), ("pending", None))
    finally:
        pc.start_bulk = real
    check("the next tick picks it up", await ps.tick(), str(sid))
    await wait_bulk()

    await fresh()
    sid = await due()
    await ps.cancel(str(sid), USER)
    check("a cancelled schedule never runs", (await ps.tick(), BUILT), (None, []))


async def t_stop_midrun():
    await fresh()
    DELAY[0] = 0.3
    sid = await due(CLUBS[:4])
    await ps.tick()
    await asyncio.sleep(0.45)
    check("stopping the run from the panel is accepted", pc.cancel_bulk(), True)
    await wait_bulk(15)
    r = await row(sid)
    check("the schedule ends as cut short with the clubs built so far", (r["status"], 1 <= r["done"] < 4), ("interrupted", True))
    ok("and says it was stopped", "Stopped" in (r["note"] or ""), r["note"])


async def t_callback_errors():
    # A callback that raises must neither stop the run nor leave the runner marked busy.
    await fresh()
    seen = []

    async def bad_club(done, total, failed):
        seen.append(("club", done))
        raise RuntimeError("club callback boom")

    async def bad_finish(done, total, failed, cancelled):
        seen.append(("finish", done, cancelled))
        raise RuntimeError("finish callback boom")
    check("a run with raising callbacks starts", pc.start_bulk([str(c) for c in CLUBS[:3]], "scheduled",
                                                              on_club=bad_club, on_finish=bad_finish), True)
    await wait_bulk()
    ok("every club was still built", len(BUILT) == 3, BUILT)
    ok("each callback was called", [x[0] for x in seen].count("club") == 3 and ("finish", 3, False) in seen, seen)
    check("the runner is free again", pc.bulk_status()["running"], False)
    check("and the next run can start", pc.start_bulk([str(CLUBS[0])], "scheduled"), True)
    await wait_bulk()


async def t_restart():
    await fresh()
    run = await due(status="running")
    waiting = await due(status="pending", ago=-3600)
    done = await due(status="done")
    check("start-up marks a running row interrupted", await ps.mark_interrupted(), 1)
    r = await row(run)
    ok("with a note and an end time", r["status"] == "interrupted" and "restarted" in r["note"] and r["finished_at"] is not None, r)
    check("and leaves waiting and finished rows alone", ((await row(waiting))["status"], (await row(done))["status"]), ("pending", "done"))
    check("nothing to mark the second time", await ps.mark_interrupted(), 0)

    await fresh()
    run = await due(status="running")
    sid = await due(CLUBS[:2])
    old = ps.POLL_SECONDS
    ps.POLL_SECONDS = 0.05
    task = asyncio.create_task(ps.run_forever())
    try:
        t0 = asyncio.get_running_loop().time()
        while (await row(sid))["status"] != "done" and asyncio.get_running_loop().time() - t0 < 10:
            await asyncio.sleep(0.05)
        check("the loop marks the old run interrupted first", (await row(run))["status"], "interrupted")
        check("then runs what is due", (await row(sid))["status"], "done")
        late = await due(CLUBS[2:3])
        t0 = asyncio.get_running_loop().time()
        while (await row(late))["status"] != "done" and asyncio.get_running_loop().time() - t0 < 10:
            await asyncio.sleep(0.05)
        check("and keeps looking: a later due schedule runs too", (await row(late))["status"], "done")
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        ps.POLL_SECONDS = old
    check("the loop ends cleanly on cancel", task.cancelled() or task.done(), True)


async def resumed_rows():
    rs = (await sql("SELECT id, club_ids, label, total, status, created_by_user_id, "
                    "EXTRACT(EPOCH FROM (run_at - now())) AS ahead FROM public_cache_schedules "
                    "WHERE label LIKE 'Resumed%' AND status = 'pending' ORDER BY created_at")).all()
    return [dict(r._mapping) for r in rs]


async def t_resume():
    """A deploy or restart part way through a run does not lose the clubs it had not built."""
    # 1. the process stopping is not the run finishing
    await fresh()
    DELAY[0] = 0.4
    sid = await due(CLUBS[:4])
    await ps.tick()
    await asyncio.sleep(0.6)
    pc._bulk_task.cancel()                         # what the loop's teardown does to the runner on a stop
    await asyncio.sleep(0.25)
    r = await row(sid)
    check("a run cut off by the process stopping stays 'running' (it is not marked done or stopped)", r["status"], "running")
    ok("with the clubs built so far counted", 1 <= r["done"] < 4, r)
    built = r["done"]
    # 2. the next start queues the rest
    check("start-up marks it interrupted", await ps.mark_interrupted(), 1)
    old = await row(sid)
    ok("and says the rest were queued again", old["status"] == "interrupted" and "queued again" in old["note"], old)
    new = await resumed_rows()
    check("one new run was queued", len(new), 1)
    check("it holds the clubs not finished, the one in flight included, in order",
          new[0]["club_ids"], [str(c) for c in CLUBS[:4]][built:])
    check("it is labelled and pending", (new[0]["label"], new[0]["status"], new[0]["total"]),
          ("Resumed: Current trials", "pending", 4 - built))
    ok("and waits a minute so the server settles first", 30 < float(new[0]["ahead"]) <= ps.RESUME_DELAY_SECONDS + 1, new[0]["ahead"])
    check("it does not run before then", await ps.tick(), None)
    await sql("UPDATE public_cache_schedules SET run_at = now() - interval '1 second' WHERE id = :id", id=new[0]["id"])
    install_runner()
    check("then it runs", await ps.tick(), str(new[0]["id"]))
    await wait_bulk()
    check("exactly the unfinished clubs were built", BUILT, [str(c) for c in CLUBS[:4]][built:])
    check("and it finished", (await row(new[0]["id"]))["status"], "done")

    # 3. a manual rebuild is covered the same way
    await fresh()
    DELAY[0] = 0.4
    check("the REBUILD button starts a run", await ps.start_now([str(c) for c in CLUBS[:3]], user_id=USER), True)
    r = await one("SELECT status, label, total, created_by_user_id FROM public_cache_schedules")
    check("and records it as a running row for the person who pressed it", (r[0], r[1], r[2], r[3]),
          ("running", "Rebuilt from All Clubs", 3, USER))
    check("a second press while it runs is refused and writes no row",
          (await ps.start_now([str(CLUBS[0])], user_id=USER), (await one("SELECT count(*) FROM public_cache_schedules"))[0]), (False, 1))
    await asyncio.sleep(0.6)
    pc._bulk_task.cancel()
    await asyncio.sleep(0.25)
    check("a restart during it finds it", await ps.mark_interrupted(), 1)
    new = await resumed_rows()
    check("and queues the rest under the same person, still labelled for the button",
          (len(new), new[0]["label"], new[0]["created_by_user_id"]), (1, "Resumed: Rebuilt from All Clubs", USER))
    await fresh()
    DELAY[0] = 0.0
    check("a manual run that is left alone ends done", (await ps.start_now([str(c) for c in CLUBS[:2]], user_id=USER)), True)
    await wait_bulk()
    r = await one("SELECT status, done, total FROM public_cache_schedules")
    check("with every club counted", tuple(r), ("done", 2, 2))

    # 4. limits
    await fresh()
    stuck = await due(CLUBS[:3], label="Resumed x3: Current trials", status="running")
    check("a run already resumed three times is marked, not queued again", await ps.mark_interrupted(), 1)
    ok("and the note says to schedule it again", "not queued again" in (await row(stuck))["note"], await row(stuck))
    check("no new row", await resumed_rows(), [])
    await fresh()
    twice = await due(CLUBS[:3], label="Resumed: Current trials", status="running")
    await ps.mark_interrupted()
    check("the label counts the resumes", [r["label"] for r in await resumed_rows()], ["Resumed x2: Current trials"])
    await fresh()
    finished = await due(CLUBS[:2], status="running")
    await sql("UPDATE public_cache_schedules SET done = 2 WHERE id = :id", id=finished)
    check("a row whose clubs were all built is closed as done, not resumed", (await ps.mark_interrupted(), (await row(finished))["status"], await resumed_rows()), (0, "done", []))
    await fresh()
    gone = await due([GONE] + CLUBS[:2], status="running")
    await sql("UPDATE public_cache_schedules SET done = 1 WHERE id = :id", id=gone)
    await ps.mark_interrupted()
    check("a club deleted before the restart does not shift which clubs are left", [r["club_ids"] for r in await resumed_rows()], [[str(CLUBS[1])]])

    # 5. a run the Super Admin stopped is not resumed
    await fresh()
    DELAY[0] = 0.3
    sid = await due(CLUBS[:4])
    await ps.tick()
    await asyncio.sleep(0.45)
    pc.cancel_bulk()
    await wait_bulk(15)
    check("a stopped run ends interrupted", (await row(sid))["status"], "interrupted")
    check("and a later restart queues nothing for it", (await ps.mark_interrupted(), await resumed_rows()), (0, []))


async def t_loop_survives_errors():
    await fresh()
    real = ps.tick
    calls = []

    async def bad():
        calls.append(1)
        raise RuntimeError("db down")
    ps.tick = bad
    old = ps.POLL_SECONDS
    ps.POLL_SECONDS = 0.05
    task = asyncio.create_task(ps.run_forever())
    await asyncio.sleep(0.4)
    died = task.done() and not task.cancelled() and task.exception() is not None
    task.cancel()
    try:
        await task
    except BaseException:                  # CancelledError, or the error a dead loop leaves behind
        pass
    ps.tick = real
    ps.POLL_SECONDS = old
    ok("a tick that raises does not stop the loop", len(calls) >= 3 and not died, (len(calls), died))


async def t_tick_never_raises():
    await fresh()
    await sql("DROP TABLE public_cache_schedules")
    try:
        try:
            got = await ps.tick()
        except Exception as e:             # a tick that raises is the failure this checks for
            got = f"raised {e.__class__.__name__}"
        check("a database failure in a tick is logged, not raised", got, None)
    finally:
        for stmt in STATEMENTS:
            await sql(stmt)


# ── the routes ──────────────────────────────────────────────────────────────────────────────────

async def t_routes():
    from app.routers import club_admin as ca
    await fresh()
    BS = ca.BulkPublicCacheSchedule
    ok_when = NOW() + dt.timedelta(hours=6)

    async def call(**kw):
        async with async_session_maker() as db:
            try:
                return await ca.schedule_public_caches_for_clubs(BS(**kw), current_user=Admin(), db=db)
            except HTTPException as e:
                return e.status_code, e.detail
            except Exception as e:           # a route that blows up is reported, not a crash of the suite
                return "error", repr(e)

    def code(res):
        """The HTTP status a refused call raised, or 'stored' when the route returned a row instead."""
        return res[0] if isinstance(res, tuple) else "stored"

    r = await call(club_ids=[str(c) for c in CLUBS[:3]], run_at=ok_when, label="Current trials")
    check("a good schedule is stored", (r["status"], r["clubs"], r["skipped"], r["label"]), ("pending", 3, 0, "Current trials"))
    check("a naive time (no timezone) is refused", code(await call(club_ids=[str(CLUBS[0])], run_at=dt.datetime.now() + dt.timedelta(hours=3))), 422)
    check("a time in the past is refused", code(await call(club_ids=[str(CLUBS[0])], run_at=NOW() - dt.timedelta(minutes=5))), 422)
    check("a time under a minute away is refused", code(await call(club_ids=[str(CLUBS[0])], run_at=NOW() + dt.timedelta(seconds=20))), 422)
    check("a time over 60 days away is refused", code(await call(club_ids=[str(CLUBS[0])], run_at=NOW() + dt.timedelta(days=61))), 422)
    check("no clubs is refused", code(await call(club_ids=[], run_at=ok_when)), 422)
    check("a malformed club id is refused", code(await call(club_ids=["nope"], run_at=ok_when)), 422)
    check("more than the cap is refused", code(await call(club_ids=[str(uuid.uuid4()) for _ in range(pc.MAX_BULK_CLUBS + 1)], run_at=ok_when)), 422)
    check("clubs that do not exist is a 404", code(await call(club_ids=[str(GONE)], run_at=ok_when)), 404)
    r = await call(club_ids=[str(CLUBS[0]), str(GONE), str(CLUBS[0]), str(CLUBS[1])], run_at=ok_when)
    check("duplicates collapse and unknown clubs are counted as skipped", (r["clubs"], r["skipped"]), (2, 1))
    check("a time exactly an hour out in another zone is the same instant",
          (await call(club_ids=[str(CLUBS[0])], run_at=dt.datetime.now(dt.timezone(dt.timedelta(hours=8))) + dt.timedelta(hours=3)))["status"], "pending")

    listed = await ca.list_public_cache_schedules()
    check("the list route returns what is stored, and the refused requests stored nothing", len(listed["items"]), 3)
    sid = listed["items"][0]["id"]
    out = await ca.cancel_public_cache_schedule(sid, current_user=Admin())
    check("the cancel route cancels", out["status"], "cancelled")
    for bad, code in ((sid, 409), (str(uuid.uuid4()), 404), ("nope", 404)):
        try:
            await ca.cancel_public_cache_schedule(bad, current_user=Admin())
            got = 200
        except HTTPException as e:
            got = e.status_code
        check(f"cancel of {bad[:8]}... answers {code}", got, code)


# ── wiring ──────────────────────────────────────────────────────────────────────────────────────

def t_wiring():
    from app.routers import club_admin as ca

    def dep_names(path, method):
        for r in ca.router.routes:
            if getattr(r, "path", None) == path and method in (r.methods or ()):
                names = [getattr(d.call, "__name__", "") for d in r.dependant.dependencies]
                return names
        return None
    for method, path in (("POST", "/club-admin/super/public-caches/schedules"), ("GET", "/club-admin/super/public-caches/schedules"),
                         ("POST", "/club-admin/super/public-caches/schedules/{schedule_id}/cancel")):
        names = dep_names(path, method)
        ok(f"{method} {path} exists and is gated to Super Admin", names is not None and any("super_admin" in n for n in names), names)
    main_src = (Path(__file__).resolve().parent.parent / "app" / "main.py").read_text()
    ok("the lifespan mirrors the DDL from the shared list", "public_cache_schedule_ddl import STATEMENTS" in main_src)
    ok("the lifespan starts the loop and cancels it on shutdown",
       "_pc_schedule.run_forever()" in main_src and "_cache_schedule_task.cancel()" in main_src)
    mig = (Path(__file__).resolve().parent.parent / "alembic" / "versions" / "406_public_cache_schedules.py").read_text()
    ok("migration 406 follows 405 and runs the shared list", 'down_revision = "405"' in mig and "STATEMENTS" in mig and "DOWNGRADE_406" in mig)
    heads = [f for f in (Path(__file__).resolve().parent.parent / "alembic" / "versions").glob("406_*.py")]
    check("there is exactly one migration numbered 406", len(heads), 1)
    ok("the service never raises into the loop (tick and loop both guard)", "except Exception" in inspect.getsource(ps.tick) and "except Exception" in inspect.getsource(ps.run_forever))


async def main():
    from urllib.parse import urlparse
    dbname = urlparse(os.environ.get("DATABASE_URL", "")).path.lstrip("/")
    if "schedule" not in dbname:
        print("Refusing to run: DATABASE_URL must name a scratch database containing 'schedule'.")
        return 2
    await setup()
    sections = [("ddl", t_ddl), ("create, list, cancel", t_create_list_cancel), ("a tick", t_tick_basic),
                ("progress", t_progress_written), ("late, switched off, deleted clubs", t_late_disabled_gone),
                ("one at a time", t_one_at_a_time), ("stopped part way", t_stop_midrun), ("failing callbacks", t_callback_errors), ("restart", t_restart), ("resume after a restart", t_resume),
                ("the loop survives errors", t_loop_survives_errors), ("a tick never raises", t_tick_never_raises),
                ("routes", t_routes)]
    for title, fn in sections:
        print(f"\n{title}")
        await fn()
    print("\nwiring")
    t_wiring()
    await sql("DROP TABLE IF EXISTS public_cache_schedules")
    await sql("DROP TABLE IF EXISTS organisations")
    await sql("DROP TABLE IF EXISTS users")
    print(f"\n{'ALL OK' if FAIL == 0 else str(FAIL) + ' FAILED'}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
