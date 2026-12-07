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
  * A RESTART DURING A RUN RESUMES IT. The loop finds any row still `running` when it starts (the in-memory runner
    died with the process), marks it `interrupted`, and queues the clubs it had not finished, the one that was
    being built included, as a NEW pending row labelled "Resumed". It is queued `RESUME_DELAY_SECONDS` ahead so the
    server settles first, and at most `MAX_RESUMES` times in a row, so a club that crashes the process cannot loop
    it forever. A run the Super Admin stopped is `interrupted` already and is never resumed.
  * A MANUAL REBUILD IS A ROW TOO (`start_now`), so it is covered by the same rule.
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
import re
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

logger = logging.getLogger(__name__)

POLL_SECONDS = 30.0
RESUME_DELAY_SECONDS = 60
MAX_RESUMES = 3
_RESUMED = re.compile(r"^Resumed(?: x(\d+))?: ")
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


def _resume_count(label: str) -> "tuple[int, str]":
    """`(times this run has already been resumed, its label without the Resumed prefix)`."""
    m = _RESUMED.match(label or "")
    if not m:
        return 0, label or ""
    return int(m.group(1) or 1), _RESUMED.sub("", label or "", count=1)


async def mark_interrupted() -> int:
    """Start-up: a row still `running` belongs to a process that no longer exists. Marks it `interrupted` and queues
    the clubs it had not finished as a new pending row (see the module note). Returns how many rows it marked."""
    marked = 0
    async with _session() as s:
        rows = (await s.execute(text(
            "SELECT id, club_ids, label, done, created_by_user_id FROM public_cache_schedules "
            "WHERE status = 'running' FOR UPDATE"))).all()
        for r in rows:
            ids = [str(i) for i in (r.club_ids if isinstance(r.club_ids, list) else json.loads(r.club_ids or "[]"))]
            alive = {str(x[0]) for x in (await s.execute(text(
                "SELECT id FROM organisations WHERE id = ANY(CAST(:ids AS uuid[]))"), {"ids": ids})).all()}
            # `done` counts the clubs that were still there when the run started, so count in that list.
            remaining = [i for i in ids if i in alive][r.done or 0:]
            tries, base = _resume_count(r.label)
            if not remaining:
                await s.execute(text(
                    "UPDATE public_cache_schedules SET status = 'done', finished_at = now() WHERE id = :id"), {"id": r.id})
                continue
            marked += 1
            if tries >= MAX_RESUMES:
                note = (f"The server restarted during this run, and it has been resumed {MAX_RESUMES} times already, so "
                        f"the other {len(remaining)} club{'s' if len(remaining) != 1 else ''} were not queued again. "
                        "Schedule it again for the rest.")
            else:
                note = (f"The server restarted during this run. The clubs already built stay built, and the other "
                        f"{len(remaining)} club{'s' if len(remaining) != 1 else ''} were queued again as a new run.")
                label = ("Resumed: " if tries == 0 else f"Resumed x{tries + 1}: ") + base
                await s.execute(text(
                    "INSERT INTO public_cache_schedules (id, run_at, club_ids, label, total, created_by_user_id) "
                    "VALUES (:id, now() + make_interval(secs => :delay), CAST(:ids AS jsonb), :label, :total, "
                    "CAST(:uid AS uuid))"),
                    {"id": uuid.uuid4(), "delay": RESUME_DELAY_SECONDS, "ids": json.dumps(remaining),
                     "label": label[:200], "total": len(remaining),
                     "uid": str(r.created_by_user_id) if r.created_by_user_id else None})
            await s.execute(text(
                "UPDATE public_cache_schedules SET status = 'interrupted', finished_at = now(), note = :n WHERE id = :id"),
                {"n": note, "id": r.id})
        await s.commit()
    return marked


async def _finish(sid, *, status: str, done: int, failed: int, note: "str | None" = None,
                  total: "int | None" = None) -> None:
    async with _session() as s:
        await s.execute(text(
            "UPDATE public_cache_schedules SET status = :st, done = :done, failed_clubs = :failed, "
            "total = COALESCE(:total, total), finished_at = now(), note = COALESCE(:note, note) WHERE id = :id"),
            {"st": status, "done": done, "failed": failed, "note": note, "total": total, "id": sid})
        await s.commit()


async def _launch(sid, keep: list, reason: str, note: "str | None") -> bool:
    """Start the one-club-at-a-time runner for a claimed row and keep the row up to date as it goes."""
    from app.services import public_cache

    async def on_club(done, total, failed):
        async with _session() as s2:
            await s2.execute(text("UPDATE public_cache_schedules SET done = :d, failed_clubs = :f WHERE id = :id"),
                             {"d": done, "f": failed, "id": sid})
            await s2.commit()

    async def on_finish(done, total, failed, cancelled):
        await _finish(sid, status=INTERRUPTED if cancelled else DONE, done=done, failed=failed,
                      note=("Stopped from the All Clubs panel part way through. " + (note or "")).strip()
                      if cancelled else None)

    return public_cache.start_bulk(keep, reason, on_club=on_club, on_finish=on_finish)


async def start_now(club_ids: list, *, user_id=None, label: str = "Rebuilt from All Clubs") -> bool:
    """The REBUILD button: start a run now AND record it as a `running` row, so a restart part way through is found
    and resumed like a scheduled run. Returns False when a run is already going. If the row cannot be written the
    run starts anyway (it just will not resume): a database hiccup must not take the button away."""
    from app.services import public_cache
    keep = [str(c) for c in club_ids]
    if public_cache.bulk_status()["running"]:
        return False
    sid = uuid.uuid4()
    try:
        async with _session() as s:
            await s.execute(text(
                "INSERT INTO public_cache_schedules (id, run_at, club_ids, label, status, total, started_at, "
                "created_by_user_id) VALUES (:id, now(), CAST(:ids AS jsonb), :label, 'running', :total, now(), "
                "CAST(:uid AS uuid))"),
                {"id": sid, "ids": json.dumps(keep), "label": (label or "")[:200], "total": len(keep),
                 "uid": str(user_id) if user_id else None})
            await s.commit()
    except Exception:
        logger.exception("public cache schedule: could not record a manual run; running it without a row")
        return public_cache.start_bulk(keep, "manual")
    if not await _launch(sid, keep, "manual", None):
        await _finish(sid, status=SKIPPED, done=0, failed=0, note="Another rebuild was already running.")
        return False
    return True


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

        if not await _launch(sid, keep, REASON, note):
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
