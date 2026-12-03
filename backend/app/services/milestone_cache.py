"""A club's "Milestones in reach" list, built once and kept.

`milestone_scan.upcoming_career_milestones` builds a full career profile for every active player, about 30
statements and several seconds for a club of a few hundred players, and the Records page and the dashboard
ran it again on every load. The answer only moves when the club's records do, so it is kept here:

  * BUILT AFTER EVERY SYNC. `sync.py` calls `schedule_rebuild` once a run has finished, on its own session
    and in the background, so the first visit after a sync finds a list waiting.
  * A READER NEVER WAITS ONCE THERE IS A LIST. Past `TTL_SECONDS` the old list is still returned at once and
    one background rebuild is started. Only the very first read of a club since the process started waits,
    and any readers that arrive during it wait for that one build, not their own.
  * THE TTL IS THE BACKSTOP FOR HAND EDITS. A sync is not the only thing that moves a figure: a typed game,
    an adjustment, an import, a merge or a game exclusion all change it with no sync behind them. Rather than
    hang an invalidation on every route that can do that (one missed route would leave a stale list until the
    next sync), a list is at most one TTL plus one load behind. Edits are not instant here; syncs are.
  * A CHANGED SCHEME REBUILDS AT ONCE. The club's run/wicket/match/catch steps decide who is in reach, so a
    list built under other steps is never served (`load_scheme` is one cheap row).

In memory, per process: the app runs one uvicorn process, a deploy empties it, and the first read after a
deploy builds. Callers get a deep copy, so one request's edits to its rows never reach the next.
Notifications and the admin report keep calling `milestone_scan` directly: they want the figures as they
are now, and neither is a page load.
"""
from __future__ import annotations

import asyncio
import copy
import logging
import os
import time
from dataclasses import dataclass
from typing import Any

from app.services import milestone_scan

logger = logging.getLogger(__name__)

# Seconds before a list is rebuilt behind the next read. 0 or less switches the cache off (every read
# builds), which is what a verification suite that changes data between reads sets.
TTL_SECONDS = float(os.environ.get("BETTERSTATS_MILESTONE_CACHE_TTL", "300"))

# After a failed rebuild the old list is served for at least this long before another try, so a build that
# fails slowly is not restarted by every read.
RETRY_AFTER_SECONDS = 30.0

_clock = time.monotonic  # replaced by the verification suite


@dataclass
class _Entry:
    built_at: float
    scheme: Any
    rows: list[dict]


_entries: dict[str, _Entry] = {}
_locks: dict[str, asyncio.Lock] = {}
_refreshing: set[str] = set()
_rerun: set[str] = set()  # a sync finished while a rebuild was running: that rebuild may predate its data
_tasks: set[asyncio.Task] = set()  # a task nobody holds can be collected mid-run


def clear(org_id=None) -> None:
    """Forget one club's list, or every club's. Verification and a manual reset."""
    if org_id is None:
        _entries.clear()
    else:
        _entries.pop(str(org_id), None)


def _lock(org: str) -> asyncio.Lock:
    return _locks.setdefault(org, asyncio.Lock())


async def _build(session, org: str, scheme) -> _Entry:
    rows = await milestone_scan.upcoming_career_milestones(session, org)
    entry = _Entry(_clock(), scheme, rows)
    _entries[org] = entry
    return entry


async def upcoming_career_milestones(session, org_id) -> list[dict]:
    """Same rows as `milestone_scan.upcoming_career_milestones`, from the kept list where there is one."""
    if TTL_SECONDS <= 0:
        return await milestone_scan.upcoming_career_milestones(session, org_id)
    org = str(org_id)
    scheme = await milestone_scan.load_scheme(session, org)
    entry = _entries.get(org)
    if entry is None or entry.scheme != scheme:
        asked = _clock()
        async with _lock(org):
            entry = _entries.get(org)
            # Somebody built it while this read waited: take theirs rather than build again.
            if entry is None or entry.scheme != scheme or entry.built_at < asked:
                entry = await _build(session, org, scheme)
    elif _clock() - entry.built_at > TTL_SECONDS:
        _start_refresh(org)
    return copy.deepcopy(entry.rows)


async def _refresh(org: str) -> None:
    """Rebuild one club's list on a session of its own. Never raises: the old list stays on a failure."""
    from app.models.db import async_session_maker  # lazy: the verification suite never opens a database
    try:
        async with _lock(org):
            async with async_session_maker() as session:
                scheme = await milestone_scan.load_scheme(session, org)
                await _build(session, org, scheme)
    except Exception:
        logger.exception("milestone cache: rebuild failed for org %s; keeping the previous list", org)
        kept = _entries.get(org)
        if kept is not None:
            kept.built_at = _clock() - max(TTL_SECONDS - RETRY_AFTER_SECONDS, 0.0)
    finally:
        _refreshing.discard(org)
        if org in _rerun:
            _rerun.discard(org)
            _start_refresh(org)


def _start_refresh(org: str, *, again: bool = False) -> bool:
    if org in _refreshing:
        if again:
            _rerun.add(org)
        return False
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return False  # no loop (a script): nothing to build behind, the next read builds
    _refreshing.add(org)
    task = loop.create_task(_refresh(org))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return True


def schedule_rebuild(org_id) -> bool:
    """Rebuild a club's list in the background. Called when a sync has finished. Never raises."""
    if TTL_SECONDS <= 0:
        return False
    try:
        return _start_refresh(str(org_id), again=True)
    except Exception:
        logger.exception("milestone cache: could not schedule a rebuild for org %s", org_id)
        return False


__all__ = ["upcoming_career_milestones", "schedule_rebuild", "clear", "TTL_SECONDS"]
