"""Verification: the start-up lock timeout and watchdog (services/boot_guard.py, models/db.py `_boot_lock_timeout`).

Real Postgres, through the real engine. Proves:
  * while boot is on, a transaction gets lock_timeout and the boot application_name, and they end with it: the same
    pooled connection serves the next request with neither set (SET LOCAL does not leak);
  * a boot statement stuck behind another session's read fails inside the timeout (LockNotAvailable), instead of
    waiting for as long as the reader runs, and does not leave a lock queue entry behind;
  * the watchdog names the session that holds boot up, and not the boot statements queued behind each other;
  * a boot statement with nothing in its way is untouched, and `end()` removes the timeout for good;
  * BETTERSTATS_BOOT_LOCK_TIMEOUT: default, a number, 0 (off), junk (default);
  * on a clean stop, `end_own_sessions` ends this app's sessions that are still running a query or sitting in an open
    transaction (by application_name), leaves idle pooled connections and every other application's sessions alone
    (a backup's pg_dump, a person's psql), and never raises;
  * the app's engine names its sessions `betterstats-api`;
  * the lifespan calls begin() first and end() just before it yields, and ends its own sessions after stopping its
    tasks; alembic sets the same option.

Needs its own scratch database whose name contains 'boot':

  createdb sv_boot
  DATABASE_URL=postgresql+asyncpg://root@/sv_boot?host=/var/run/postgresql python verification/verify_boot_guard.py
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

os.environ.setdefault("SECRET_KEY", "x")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402
from sqlalchemy.exc import DBAPIError  # noqa: E402

from app.models import db  # noqa: E402
from app.services import boot_guard as bg  # noqa: E402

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


async def one(sql, **p):
    async with db.engine.connect() as c:
        return (await c.execute(text(sql), p)).first()


async def t_settings_scope():
    bg_state = db.BOOT_LOCK_TIMEOUT_MS[0]
    check("boot is off by default", bg_state, 0)
    async with db.engine.begin() as c:
        got = ((await c.execute(text("SHOW lock_timeout"))).scalar(), (await c.execute(text("SHOW application_name"))).scalar())
    check("a transaction while boot is off has no lock timeout and no boot name", got, ("0", db.APP_APPLICATION_NAME))

    db.BOOT_LOCK_TIMEOUT_MS[0] = 45000
    try:
        async with db.engine.begin() as c:
            got = ((await c.execute(text("SHOW lock_timeout"))).scalar(), (await c.execute(text("SHOW application_name"))).scalar())
        check("a transaction while boot is on gets the timeout and the boot name", got, ("45s", "betterstats-boot"))
        async with db.engine.begin() as c:
            again = (await c.execute(text("SHOW lock_timeout"))).scalar()
        check("and a second one does too (every boot block, not only the first)", again, "45s")
        async with db.async_session_maker() as s:
            via_session = (await s.execute(text("SHOW lock_timeout"))).scalar()
        check("an ORM session during boot gets it as well", via_session, "45s")
    finally:
        db.BOOT_LOCK_TIMEOUT_MS[0] = 0
    # the pooled connections used above go back to the pool: the next request must not inherit anything
    leaked = []
    for _ in range(6):
        async with db.engine.connect() as c:
            leaked.append(((await c.execute(text("SHOW lock_timeout"))).scalar(), (await c.execute(text("SHOW application_name"))).scalar()))
    check("after boot, pooled connections carry neither setting", set(leaked), {("0", db.APP_APPLICATION_NAME)})


async def t_blocked_boot_fails_fast():
    async with db.engine.begin() as c:
        await c.execute(text("DROP TABLE IF EXISTS boot_probe"))
        await c.execute(text("CREATE TABLE boot_probe (id int)"))
    # a long reader, like the BetterIQ query that held boot up: holds an ACCESS SHARE lock
    reader = await db.engine.connect()
    await reader.execute(text("SELECT count(*) FROM boot_probe"))
    reader_pid = (await reader.execute(text("SELECT pg_backend_pid()"))).scalar()

    db.BOOT_LOCK_TIMEOUT_MS[0] = 1500
    warnings = []

    class Catch(logging.Handler):
        def emit(self, rec):
            if rec.levelno >= logging.WARNING:
                warnings.append(rec.getMessage())
    h = Catch()
    logging.getLogger("app.services.boot_guard").addHandler(h)
    watch = asyncio.create_task(bg.watch(every=0.4))
    t0 = time.monotonic()
    err = None
    try:
        async with db.engine.begin() as c:
            await c.execute(text("ALTER TABLE boot_probe ADD COLUMN IF NOT EXISTS a text"))
    except DBAPIError as e:
        err = e
    waited = time.monotonic() - t0
    db.BOOT_LOCK_TIMEOUT_MS[0] = 0
    ok("the blocked boot statement fails with a lock timeout", err is not None and "lock timeout" in str(err.orig).lower(), repr(err)[:200])
    ok("and it fails inside the timeout, not when the reader finishes", 1.2 < waited < 4.0, round(waited, 2))
    ok("the watchdog named the session holding it up", any(f"pid {reader_pid}" in w for w in warnings), warnings)
    ok("with the command that ends it", any(f"pg_terminate_backend({reader_pid})" in w for w in warnings), warnings)
    ok("and did not name boot's own statements", not any("betterstats-boot" in w for w in warnings), warnings)
    watch.cancel()
    try:
        await watch
    except asyncio.CancelledError:
        pass
    logging.getLogger("app.services.boot_guard").removeHandler(h)

    # the timed-out ALTER left nothing queued: a reader gets in at once
    t0 = time.monotonic()
    got = (await one("SELECT count(*) FROM boot_probe"))[0]
    check("a reader is not stuck behind the failed ALTER", (got, time.monotonic() - t0 < 1.0), (0, True))
    await reader.rollback()
    await reader.close()
    # with the reader gone the same statement goes straight through
    db.BOOT_LOCK_TIMEOUT_MS[0] = 1500
    t0 = time.monotonic()
    async with db.engine.begin() as c:
        await c.execute(text("ALTER TABLE boot_probe ADD COLUMN IF NOT EXISTS a text"))
    db.BOOT_LOCK_TIMEOUT_MS[0] = 0
    ok("with nothing in its way a boot statement runs at once", time.monotonic() - t0 < 1.0, round(time.monotonic() - t0, 2))
    cols = {r[0] for r in (await one_all("SELECT column_name FROM information_schema.columns WHERE table_name='boot_probe'"))}
    check("and did its work", "a" in cols, True)

    # without a timeout the same wait has no end, which is what the hang was: prove the difference
    reader = await db.engine.connect()
    await reader.execute(text("SELECT count(*) FROM boot_probe"))
    db.BOOT_LOCK_TIMEOUT_MS[0] = 0

    async def blocked():
        async with db.engine.begin() as c:
            await c.execute(text("ALTER TABLE boot_probe ADD COLUMN IF NOT EXISTS b text"))
    task = asyncio.create_task(blocked())
    await asyncio.sleep(2.5)
    ok("(control) with the timeout off the same statement is still waiting", not task.done(), "finished early")
    await reader.rollback()
    await reader.close()
    await asyncio.wait_for(task, 10)
    async with db.engine.begin() as c:
        await c.execute(text("DROP TABLE boot_probe"))


async def one_all(sql, **p):
    async with db.engine.connect() as c:
        return (await c.execute(text(sql), p)).all()


async def t_watchdog_quiet_and_resilient():
    warnings = []

    class Catch(logging.Handler):
        def emit(self, rec):
            if rec.levelno >= logging.WARNING:
                warnings.append(rec.getMessage())
    h = Catch()
    lg = logging.getLogger("app.services.boot_guard")
    lg.addHandler(h)
    watch = asyncio.create_task(bg.watch(every=0.2))
    await asyncio.sleep(0.8)
    check("nothing waiting: the watchdog says nothing", warnings, [])
    watch.cancel()
    try:
        await watch
    except asyncio.CancelledError:
        pass

    real = bg.blockers

    async def boom():
        raise RuntimeError("pg_stat_activity unreadable")
    bg.blockers = boom
    watch = asyncio.create_task(bg.watch(every=0.1))
    await asyncio.sleep(0.5)
    ok("a failing watchdog read is logged", any("could not read" in w for w in warnings), warnings)
    check("the watchdog is still alive after errors", watch.done(), False)
    watch.cancel()
    try:
        await watch
    except asyncio.CancelledError:
        pass
    bg.blockers = real
    lg.removeHandler(h)


async def t_begin_end_and_blockers_scope():
    # begin() and end() are the lifespan's two calls: the flag is on between them and off after
    bg.end()
    bg.begin()
    check("begin() turns the boot lock timeout on", db.BOOT_LOCK_TIMEOUT_MS[0] > 0, True)
    check("and starts the watchdog", bg._watch_task is not None and not bg._watch_task.done(), True)
    task = bg._watch_task
    bg.end()
    check("end() turns it off", db.BOOT_LOCK_TIMEOUT_MS[0], 0)
    await asyncio.sleep(0.1)
    check("and stops the watchdog", (bg._watch_task, task.cancelled() or task.done()), (None, True))
    got = await one("SELECT current_setting('lock_timeout'), current_setting('application_name')")
    check("a transaction after end() has neither setting", tuple(got), ("0", db.APP_APPLICATION_NAME))
    async with db.engine.begin() as c:
        got = (await c.execute(text("SELECT current_setting('lock_timeout')"))).scalar()
    check("including one opened with begin()", got, "0")

    # blockers() names the holder of a lock a BOOT statement waits for, and nothing else
    async with db.engine.begin() as c:
        await c.execute(text("DROP TABLE IF EXISTS boot_probe2"))
        await c.execute(text("CREATE TABLE boot_probe2 (id int)"))

    async def scenario(holder_name, waiter_name):
        holder = await db.engine.connect()
        await holder.execute(text(f"SET application_name = '{holder_name}'"))
        await holder.execute(text("LOCK TABLE boot_probe2 IN ACCESS EXCLUSIVE MODE"))
        hpid = (await holder.execute(text("SELECT pg_backend_pid()"))).scalar()
        waiter = await db.engine.connect()
        await waiter.execute(text(f"SET application_name = '{waiter_name}'"))
        wtask = asyncio.create_task(waiter.execute(text("SELECT count(*) FROM boot_probe2")))
        await asyncio.sleep(0.7)
        found = await bg.blockers()
        await holder.rollback()
        await asyncio.wait_for(wtask, 10)
        await waiter.rollback()
        await holder.close()
        await waiter.close()
        return hpid, [b["pid"] for b in found]

    hpid, found = await scenario("pg_dump", db.BOOT_APPLICATION_NAME)
    check("a boot statement waiting on another application's lock names that holder", found, [hpid])
    hpid, found = await scenario(db.BOOT_APPLICATION_NAME, db.BOOT_APPLICATION_NAME)
    check("one boot statement waiting on another is not reported", found, [])
    hpid, found = await scenario("pg_dump", db.APP_APPLICATION_NAME)
    check("an ordinary request waiting on a lock is not reported (the watchdog is for boot)", found, [])
    async with db.engine.begin() as c:
        await c.execute(text("DROP TABLE boot_probe2"))


async def t_end_own_sessions():
    from sqlalchemy.ext.asyncio import create_async_engine
    check("the app's engine names its sessions", await one("SHOW application_name") and (await one("SHOW application_name"))[0], "betterstats-api")
    mine = create_async_engine(os.environ["DATABASE_URL"], connect_args={"server_settings": {"application_name": "bs-api-test"}})
    other = create_async_engine(os.environ["DATABASE_URL"], connect_args={"server_settings": {"application_name": "pg_dump"}})

    async def pids(name, states=("active", "idle in transaction", "idle")):
        rows = await one_all("SELECT pid, state FROM pg_stat_activity WHERE application_name = :n AND datname = current_database()", n=name)
        return {r[0]: r[1] for r in rows}

    # a long read, a transaction left open, an idle pooled connection, and someone else's long read
    long_read = await mine.connect()
    t_long = asyncio.create_task(long_read.execute(text("SELECT pg_sleep(60)")))
    open_txn = await mine.connect()
    await open_txn.execute(text("SELECT 1"))
    idle = await mine.connect()
    await idle.execute(text("SELECT 1"))
    await idle.rollback()
    foreign = await other.connect()
    t_foreign = asyncio.create_task(foreign.execute(text("SELECT pg_sleep(60)")))
    await asyncio.sleep(0.8)
    before = await pids("bs-api-test")
    states = sorted(before.values())
    check("before: a running query, an open transaction and an idle connection", states, ["active", "idle", "idle in transaction"])
    foreign_before = await pids("pg_dump")
    check("and another application's running query", list(foreign_before.values()), ["active"])

    ended = await bg.end_own_sessions(db.engine, ("bs-api-test", "bs-boot-test"))
    await asyncio.sleep(0.5)
    after = await pids("bs-api-test")
    check("it ends the running query and the open transaction (2)", ended, 2)
    check("only the idle connection of this app is left", sorted(after.values()), ["idle"])
    check("another application's running query is untouched", list((await pids("pg_dump")).values()), ["active"])
    try:
        await idle.execute(text("SELECT 1"))
        await idle.rollback()              # the check itself opened a transaction; leave the connection idle again
        usable = True
    except Exception:
        usable = False
    check("the idle pooled connection still works", usable, True)
    t_long.cancel()
    t_foreign.cancel()
    for t in (t_long, t_foreign):
        try:
            await t
        except BaseException:
            pass
    for c in (long_read, open_txn):        # the test's own cancelled connections, closed before the control
        try:
            await c.close()
        except BaseException:
            pass
    await asyncio.sleep(0.5)
    check("(control) with nothing running it ends nothing", await bg.end_own_sessions(db.engine, ("bs-api-test", "bs-boot-test")), 0)

    # the boot name counts as this app's too: a stuck boot statement is ended on a clean stop
    boot_conn = await mine.connect()
    await boot_conn.execute(text("SET application_name = 'bs-boot-test'"))
    t_boot = asyncio.create_task(boot_conn.execute(text("SELECT pg_sleep(60)")))
    await asyncio.sleep(0.5)
    check("a running boot-named session is ended too", await bg.end_own_sessions(db.engine, ("bs-api-test", "bs-boot-test")), 1)
    t_boot.cancel()
    try:
        await t_boot
    except BaseException:
        pass

    # the sessions it ends never include its own: asked for the engine's own name, with nothing else running,
    # it ends nothing (its own query is 'active' and would otherwise count itself)
    errors = []

    class CatchErr(logging.Handler):
        def emit(self, rec):
            if rec.levelno >= logging.ERROR:
                errors.append(rec.getMessage())
    eh = CatchErr()
    logging.getLogger("app.services.boot_guard").addHandler(eh)
    check("it never ends its own session",
          await bg.end_own_sessions(db.engine, (db.APP_APPLICATION_NAME, "bs-boot-test")), 0)
    # ending itself would kill the connection mid-call: the failure is swallowed (and returns 0), so look for it
    check("and that call did not fail part way", errors, [])
    logging.getLogger("app.services.boot_guard").removeHandler(eh)

    class Broken:
        def connect(self):
            raise RuntimeError("database gone")
    check("a failure is logged and not raised (returns 0)", await bg.end_own_sessions(Broken(), ("a", "b")), 0)
    for c in (long_read, open_txn, idle, foreign, boot_conn):
        try:
            await c.close()
        except BaseException:
            pass
    await mine.dispose()
    await other.dispose()


def t_config_and_wiring():
    keep = os.environ.get("BETTERSTATS_BOOT_LOCK_TIMEOUT")
    try:
        os.environ.pop("BETTERSTATS_BOOT_LOCK_TIMEOUT", None)
        check("default timeout is 45 seconds", bg.timeout_ms(), 45000)
        os.environ["BETTERSTATS_BOOT_LOCK_TIMEOUT"] = "20"
        check("a number is seconds", bg.timeout_ms(), 20000)
        os.environ["BETTERSTATS_BOOT_LOCK_TIMEOUT"] = "0"
        check("0 switches it off", bg.timeout_ms(), 0)
        os.environ["BETTERSTATS_BOOT_LOCK_TIMEOUT"] = "soon"
        check("junk falls back to the default", bg.timeout_ms(), 45000)
        os.environ["BETTERSTATS_BOOT_LOCK_TIMEOUT"] = "-5"
        check("a negative number is off, not a huge wait", bg.timeout_ms(), 0)
    finally:
        if keep is None:
            os.environ.pop("BETTERSTATS_BOOT_LOCK_TIMEOUT", None)
        else:
            os.environ["BETTERSTATS_BOOT_LOCK_TIMEOUT"] = keep

    root = Path(__file__).resolve().parent.parent
    main = (root / "app" / "main.py").read_text()
    body = main[main.index("async def lifespan(app: FastAPI):"):]
    i_begin = body.index("_boot_guard.begin()")
    i_first_ddl = body.index("engine.begin()")
    i_end = body.index("_boot_guard.end()")
    i_yield = body.index("\n    yield\n")
    ok("the lifespan starts the guard before any DDL", i_begin < i_first_ddl, (i_begin, i_first_ddl))
    ok("and ends it after the last DDL, right before it yields", body[:i_yield].rstrip().endswith('logger.info("BetterStats API started")')
       and 0 < i_yield - i_end < 120, (i_yield, i_end))
    ok("the boot guard is ended exactly once", body.count("_boot_guard.end()") == 1, body.count("_boot_guard.end()"))
    after_yield = body[i_yield:body.index("\napp = FastAPI(")]
    ok("the lifespan ends its own sessions on shutdown, after stopping its tasks",
       "stop_scheduler()" in after_yield and after_yield.index("stop_scheduler()") < after_yield.index("await _boot_guard.end_own_sessions()"), after_yield[-300:])
    env = (root / "alembic" / "env.py").read_text()
    ok("alembic sets the lock timeout as a connection option", '"options": f"-c lock_timeout={_lock_ms}"' in env and "boot_guard import timeout_ms" in env)
    ok("and not as a statement (which would autobegin and drop the migration)", "SET lock_timeout" not in env)


async def main():
    dbname = urlparse(os.environ.get("DATABASE_URL", "")).path.lstrip("/")
    if "boot" not in dbname:
        print("Refusing to run: DATABASE_URL must name a scratch database containing 'boot'.")
        return 2
    for title, fn in [("settings are scoped to boot transactions", t_settings_scope),
                      ("a blocked boot statement fails fast and the watchdog names the holder", t_blocked_boot_fails_fast),
                      ("the watchdog is quiet and survives errors", t_watchdog_quiet_and_resilient),
                      ("begin, end and the watchdog's scope", t_begin_end_and_blockers_scope),
                      ("a clean stop ends this app's own running sessions", t_end_own_sessions)]:
        print(f"\n{title}")
        await fn()
    print("\nconfiguration and wiring")
    t_config_and_wiring()
    await db.engine.dispose()
    print(f"\n{'ALL OK' if FAIL == 0 else str(FAIL) + ' FAILED'}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
