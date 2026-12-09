"""Scheduled rebuilds of the public-page caches for a chosen set of clubs (Super Admin, All Clubs).

The All Clubs panel can rebuild a set of clubs now (`public_cache.start_bulk`). This module is the same thing at a
time the Super Admin picks, such as 2am tomorrow, when the platform is quiet.

A schedule is a row in `public_cache_schedules` (services/public_cache_schedule_ddl.py), not a timer in memory, so
a deploy or a restart before the due time loses nothing. A loop (`run_forever`, started by the main.py lifespan)
looks every `POLL_SECONDS` for a pending row that is due and runs it through the same one-club-at-a-time bulk
runner a manual rebuild uses. That gives these rules:

  * ONE RUN AT A TIME. If a bulk rebuild is already going (a manual one, or an earlier schedule), a due row waits
    its turn and runs when the runner is free, in due-time order.
  * A ROW IS CLAIMED BEFORE IT RUNS (`UPDATE ... FOR UPDATE SKIP LOCKED`), so two ticks, or two workers, never run
    the same schedule twice.
  * A LATE RUN IS NOT A SURPRISE RUN. A schedule picked up more than `MAX_LATE_SECONDS` after it was due (the
    server was down at 2am and came back at noon) is marked `skipped` and says so, rather than rebuilding every
    club at the busiest time of day. It can be scheduled again.
  * A RESTART DURING A RUN ENDS IT. The loop marks any row still `running` as `interrupted` when it starts: the
    in-memory runner died with the process. The clubs already built stay built, and `done` says how many.
  * THE CLUBS ARE FIXED WHEN THE SCHEDULE IS MADE (by id), and checked again when it runs: a club deleted in the
    meantime is skipped and counted in the note, never an error.
  * A SCHEDULE IS NEVER DELETED. Cancelling a pending one marks it `cancelled`; a finished one stays in the list.

Single backend process assumed (as for the club teaser crawl): the start-up `interrupted` pass would otherwise
mark another worker's live run.

Nothing here raises into the loop: a tick that fails is logged and the loop carries on.
"""
from __future__ import annotations

import asyncio
import json
import logging
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

logger = logging.getLogger(__name__)

POLL_SECONDS = 30.0
MIN_LEAD_SECONDS = 60            # a schedule must be at least a minute ahead
MAX_LEAD_DAYS = 60
MAX_LATE_SECONDS = 6 * 3600
MAX_LISTED_FINISHED = 15
REASON = "scheduled"

PENDING, RUNNING, DONE, CANCELLED, INTERRUPTED, SKIPPED = (
    "pending", "running", "done", "cancelled", "interrupted", "skipped")

_COLUMNS = ("s.id, s.run_at, s.club_ids, s.label, s.status, s.total, s.done, s.failed_clubs, s.created_at, "
            "s.started_at, s.finished_at, s.cancelled_at, s.note, "
            "COALESCE(u.display_name, u.username) AS created_by")


def _session():
    from app.models.db import async_session_maker
    return async_session_maker()


def _row(r) -> dict:
    ids = r.club_ids if isinstance(r.club_ids, list) else json.loads(r.club_ids or "[]")

    def iso(v):
        return v.isoformat() if v else None
    return {
        "id": str(r.id), "run_at": iso(r.run_at), "label": r.label or "", "status": r.status,
        "clubs": len(ids), "total": r.total, "done": r.done, "failed_clubs": r.failed_clubs,
        "created_at": iso(r.created_at), "created_by": r.created_by, "started_at": iso(r.started_at),
        "finished_at": iso(r.finished_at), "cancelled_at": iso(r.cancelled_at), "note": r.note,
    }


async def create(*, run_at: datetime, club_ids: list, label: str, user_id) -> dict:
    """Store a schedule. `run_at` must be timezone-aware; the caller has checked the lead time and the clubs."""
    sid = uuid.uuid4()
    async with _session() as s:
        await s.execute(text(
            "INSERT INTO public_cache_schedules (id, run_at, club_ids, label, total, created_by_user_id) "
            "VALUES (:id, :run_at, CAST(:ids AS jsonb), :label, :total, CAST(:uid AS uuid))"),
            {"id": sid, "run_at": run_at, "ids": json.dumps([str(c) for c in club_ids]),
             "label": (label or "")[:200], "total": len(club_ids), "uid": str(user_id) if user_id else None})
        await s.commit()
        row = (await s.execute(text(
            f"SELECT {_COLUMNS} FROM public_cache_schedules s LEFT JOIN users u ON u.id = s.created_by_user_id "
            "WHERE s.id = :id"), {"id": sid})).one()
    return _row(row)


async def list_schedules() -> list:
    """What is waiting or running (soonest first), then the most recent finished ones (newest first)."""
    async with _session() as s:
        live = (await s.execute(text(
            f"SELECT {_COLUMNS} FROM public_cache_schedules s LEFT JOIN users u ON u.id = s.created_by_user_id "
            "WHERE s.status IN ('pending', 'running') ORDER BY s.run_at"))).all()
        past = (await s.execute(text(
            f"SELECT {_COLUMNS} FROM public_cache_schedules s LEFT JOIN users u ON u.id = s.created_by_user_id "
            "WHERE s.status NOT IN ('pending', 'running') "
            "ORDER BY COALESCE(s.finished_at, s.cancelled_at, s.run_at) DESC LIMIT :n"),
            {"n": MAX_LISTED_FINISHED})).all()
    return [_row(r) for r in list(live) + list(past)]


async def cancel(schedule_id, user_id) -> "dict | None | str":
    """Cancel a pending schedule. Returns its row, None if there is no such schedule, or the string 'not_pending'
    when it is already running or finished (the caller answers 409)."""
    try:
        sid = uuid.UUID(str(schedule_id))
    except ValueError:
        return None
    async with _session() as s:
        got = (await s.execute(text(
            "UPDATE public_cache_schedules SET status = 'cancelled', cancelled_at = now(), "
            "cancelled_by_user_id = CAST(:uid AS uuid) WHERE id = :id AND status = 'pending' RETURNING id"),
            {"id": sid, "uid": str(user_id) if user_id else None})).first()
        await s.commit()
        if got is None:
            exists = (await s.execute(text("SELECT 1 FROM public_cache_schedules WHERE id = :id"), {"id": sid})).first()
            return "not_pending" if exists else None
        row = (await s.execute(text(
            f"SELECT {_COLUMNS} FROM public_cache_schedules s LEFT JOIN users u ON u.id = s.created_by_user_id "
            "WHERE s.id = :id"), {"id": sid})).one()
    return _row(row)


async def mark_interrupted() -> int:
    """Start-up: a row still `running` belongs to a process that no longer exists. Returns how many."""
    async with _session() as s:
        res = await s.execute(text(
            "UPDATE public_cache_schedules SET status = 'interrupted', finished_at = now(), "
            "note = 'The server restarted during this run. The clubs already built stay built; schedule it again "
            "for the rest.' WHERE status = 'running'"))
        await s.commit()
        return res.rowcount or 0


async def _finish(sid, *, status: str, done: int, failed: int, note: "str | None" = None,
                  total: "int | None" = None) -> None:
    async with _session() as s:
        await s.execute(text(
            "UPDATE public_cache_schedules SET status = :st, done = :done, failed_clubs = :failed, "
            "total = COALESCE(:total, total), finished_at = now(), note = COALESCE(:note, note) WHERE id = :id"),
            {"st": status, "done": done, "failed": failed, "note": note, "total": total, "id": sid})
        await s.commit()


async def tick(now: "datetime | None" = None) -> "str | None":
    """Run one due schedule if the runner is free. Returns the schedule id it started, else None. Never raises."""
    try:
        from app.services import public_cache
        if public_cache.bulk_status()["running"]:
            return None                      # wait our turn; the row stays pending
        now = now or datetime.now(timezone.utc)
        async with _session() as s:
            claimed = (await s.execute(text(
                "UPDATE public_cache_schedules SET status = 'running', started_at = now() WHERE id = ("
                "  SELECT id FROM public_cache_schedules WHERE status = 'pending' AND run_at <= :now "
                "  ORDER BY run_at LIMIT 1 FOR UPDATE SKIP LOCKED) RETURNING id, run_at, club_ids"),
                {"now": now})).first()
            await s.commit()
        if claimed is None:
            return None
        sid = claimed.id
        ids = claimed.club_ids if isinstance(claimed.club_ids, list) else json.loads(claimed.club_ids or "[]")
        if (now - claimed.run_at).total_seconds() > MAX_LATE_SECONDS:
            await _finish(sid, status=SKIPPED, done=0, failed=0,
                          note="Missed: the server was not running at the scheduled time, and it was too late "
                               "to run without rebuilding at a busy time. Schedule it again.")
            return str(sid)
        if not public_cache.ENABLED:
            await _finish(sid, status=SKIPPED, done=0, failed=0,
                          note="Public-page rebuilds are switched off on this server "
                               "(BETTERSTATS_PUBLIC_CACHE_PRIME).")
            return str(sid)
        async with _session() as s:
            alive = {str(r[0]) for r in (await s.execute(text(
                "SELECT id FROM organisations WHERE id = ANY(CAST(:ids AS uuid[]))"), {"ids": ids})).all()}
        keep = [i for i in ids if str(i) in alive]
        gone = len(ids) - len(keep)
        note = f"{gone} club{'s' if gone != 1 else ''} no longer exist and were skipped." if gone else None
        if not keep:
            await _finish(sid, status=DONE, done=0, failed=0, total=0, note=note or "No clubs to rebuild.")
            return str(sid)
        async with _session() as s:
            await s.execute(text("UPDATE public_cache_schedules SET total = :t, note = :n WHERE id = :id"),
                            {"t": len(keep), "n": note, "id": sid})
            await s.commit()

        async def on_club(done, total, failed):
            async with _session() as s2:
                await s2.execute(text("UPDATE public_cache_schedules SET done = :d, failed_clubs = :f WHERE id = :id"),
                                 {"d": done, "f": failed, "id": sid})
                await s2.commit()

        async def on_finish(done, total, failed, cancelled):
            await _finish(sid, status=INTERRUPTED if cancelled else DONE, done=done, failed=failed,
                          note=("Stopped from the All Clubs panel part way through. " + (note or "")).strip()
                          if cancelled else None)

        if not public_cache.start_bulk(keep, REASON, on_club=on_club, on_finish=on_finish):
            # Lost a race with a manual run: give the row back and try again on the next tick.
            async with _session() as s:
                await s.execute(text(
                    "UPDATE public_cache_schedules SET status = 'pending', started_at = NULL WHERE id = :id"), {"id": sid})
                await s.commit()
            return None
        return str(sid)
    except Exception:
        logger.exception("public cache schedule: a tick failed")
        return None


async def run_forever() -> None:
    """The loop the lifespan starts. Marks runs a restart cut short, then looks every POLL_SECONDS."""
    try:
        n = await mark_interrupted()
        if n:
            logger.warning("public cache schedule: %d run(s) were cut short by the restart", n)
    except Exception:
        logger.exception("public cache schedule: could not mark interrupted runs")
    while True:
        try:
            await tick()
            await asyncio.sleep(POLL_SECONDS)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("public cache schedule: loop error")
            await asyncio.sleep(POLL_SECONDS)
