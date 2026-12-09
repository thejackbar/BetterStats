"""Start-up guard: a lock timeout on the boot DDL, and a watchdog that names whatever is holding boot up.

Why this exists. The lifespan re-runs ~37 blocks of idempotent DDL on every boot, and each `ALTER TABLE ... ADD
COLUMN IF NOT EXISTS` or `CREATE OR REPLACE VIEW` takes an ACCESS EXCLUSIVE lock even when it changes nothing. A
container that is killed does not stop the queries it had running, so one long read left over from the previous
container made the next boot wait behind it with no log line and no end, and every reader of that table queued
behind the waiting ALTER (the site hung for several minutes).

What it does.
  * `begin()` turns on a lock timeout (`BETTERSTATS_BOOT_LOCK_TIMEOUT` seconds, default 45, 0 switches it off) for
    transactions opened during the boot DDL only (models/db.py `_boot_lock_timeout`, as SET LOCAL, so it never
    reaches a pooled connection that serves a request). A boot statement that cannot get its lock in that time
    fails, the lifespan raises, uvicorn exits with status 3 and scripts/start.sh starts it again.
  * `watch()` logs a WARNING every 15 seconds while a boot statement is waiting, naming the session that holds it
    up (pid, state, how long it has run, the start of its query) and the one-line command that ends it. It only
    reports: ending another session stays a person's decision (a backup's pg_dump holds the same locks).
  * `end()` is called just before the lifespan yields: the timeout is off for the life of the app.
  * `end_own_sessions()` runs on a clean stop and ends this app's own sessions that are still running a query.
    Stopping the app cancels its requests and tasks, but that does NOT stop their queries in Postgres: the server
    only learns a client has gone when it next talks to it, so a long read carries on after the container has
    exited (shown with a 120 s `pg_sleep` under uvicorn 0.29: still active after a clean 8 s shutdown). Ending the
    sessions by name closes that gap for the normal stop path. A crash or SIGKILL cannot run it; the watchdog and
    the lock timeout are the cover for that case.

Nothing here raises into the boot sequence except the lock timeout itself, which is the point.
"""
from __future__ import annotations

import asyncio
import logging
import os

from sqlalchemy import text

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT_SECONDS = 45
WATCH_EVERY_SECONDS = 15.0

_watch_task: "asyncio.Task | None" = None

_BLOCKERS_SQL = """
    SELECT b.pid, b.state, b.application_name, now() - b.query_start AS running, left(regexp_replace(b.query, '\\s+', ' ', 'g'), 160) AS query
    FROM pg_stat_activity w
    CROSS JOIN LATERAL unnest(pg_blocking_pids(w.pid)) AS blocker(pid)
    JOIN pg_stat_activity b ON b.pid = blocker.pid
    WHERE w.datname = current_database() AND w.pid <> pg_backend_pid()
      AND w.application_name = :boot AND w.wait_event_type = 'Lock'
      AND b.application_name <> :boot
    ORDER BY b.query_start NULLS LAST
"""


def timeout_ms() -> int:
    """The boot lock timeout in milliseconds; 0 when switched off or the setting is not a number."""
    raw = os.environ.get("BETTERSTATS_BOOT_LOCK_TIMEOUT", str(DEFAULT_TIMEOUT_SECONDS)).strip()
    try:
        return max(0, int(float(raw) * 1000))
    except ValueError:
        return DEFAULT_TIMEOUT_SECONDS * 1000


def begin() -> None:
    """Turn the boot lock timeout on and start the watchdog. Call first thing in the lifespan."""
    global _watch_task
    from app.models import db
    db.BOOT_LOCK_TIMEOUT_MS[0] = timeout_ms()
    if db.BOOT_LOCK_TIMEOUT_MS[0]:
        logger.info("start-up: DDL lock timeout %.0fs", db.BOOT_LOCK_TIMEOUT_MS[0] / 1000)
    _watch_task = asyncio.create_task(watch(), name="boot_watchdog")


def end() -> None:
    """Turn the lock timeout off and stop the watchdog. Call just before the lifespan yields."""
    global _watch_task
    from app.models import db
    db.BOOT_LOCK_TIMEOUT_MS[0] = 0
    if _watch_task is not None:
        _watch_task.cancel()
        _watch_task = None


async def blockers() -> list:
    """Sessions holding up a waiting boot statement, longest-running first."""
    from app.models import db
    async with db.engine.connect() as conn:
        rows = (await conn.execute(text(_BLOCKERS_SQL), {"boot": db.BOOT_APPLICATION_NAME})).all()
    return [dict(r._mapping) for r in rows]


async def watch(every: float = WATCH_EVERY_SECONDS) -> None:
    """Log what is holding boot up, every `every` seconds, until cancelled. Never raises."""
    while True:
        try:
            await asyncio.sleep(every)
            for b in await blockers():
                logger.warning(
                    "start-up is waiting for a database lock held by pid %s (%s, application %r, running %s): %s. "
                    "If that is a leftover read from the previous container, end it with: "
                    "SELECT pg_terminate_backend(%s);",
                    b["pid"], b["state"], b["application_name"] or "(none)", str(b["running"]).split(".")[0],
                    b["query"], b["pid"])
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("start-up watchdog: could not read pg_stat_activity")


_OWN_SESSIONS_SQL = """
    SELECT pg_terminate_backend(pid) AS ended
    FROM pg_stat_activity
    WHERE datname = current_database() AND pid <> pg_backend_pid()
      AND application_name IN (:app, :boot)
      AND state IN ('active', 'idle in transaction', 'idle in transaction (aborted)')
"""


async def end_own_sessions(engine=None, application_names: "tuple[str, str] | None" = None) -> int:
    """End this app's sessions that are still running a query or holding a transaction open. Returns how many.

    For the lifespan's shutdown, after requests and tasks have been cancelled. Idle pooled connections are left
    alone (they hold no locks and close with the process); sessions of anything else (a backup's pg_dump, a person's
    psql) have another application_name and are never touched. Single backend process assumed, as for the schedule
    loop: a second live instance's running queries would be ended too. Never raises.
    """
    try:
        if engine is None or application_names is None:
            from app.models import db
            engine = engine or db.engine
            application_names = application_names or (db.APP_APPLICATION_NAME, db.BOOT_APPLICATION_NAME)
        eng = engine
        app_name, boot_name = application_names
        async with eng.connect() as conn:
            rows = (await conn.execute(text(_OWN_SESSIONS_SQL), {"app": app_name, "boot": boot_name})).all()
        ended = sum(1 for r in rows if r[0])
        if ended:
            logger.info("shutdown: ended %d of this app's database sessions that were still running", ended)
        return ended
    except Exception:
        logger.exception("shutdown: could not end this app's running database sessions")
        return 0
