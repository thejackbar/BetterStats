"""The club home page's TOP BATTERS and TOP BOWLERS boards, built once and kept.

Each board read costs several seconds at a club with a long history (the leaderboard build over the effective
views, then the "games like the profile" lift), and the home page asks for both on every load. The answer only
moves when the club's records do, so it is kept here, the same way the Milestones in reach list is
(`milestone_cache.py`; read its note first, the behaviour is deliberately identical):

  * REBUILT AFTER EVERY SYNC. `sync.py` calls `schedule_rebuild` when a run has finished: every board this
    club has been asked for recently is rebuilt in the background, one after another, on sessions of their own.
  * A READER NEVER WAITS ONCE THERE IS A BOARD. Past `TTL_SECONDS` the old rows are still returned at once and
    one background rebuild starts. Only the first read of a board since the process started waits, and readers
    that arrive during it share that one build.
  * THE TTL IS THE BACKSTOP FOR HAND EDITS. A typed game, an adjustment, an import, a merge or a game
    exclusion moves a board with no sync behind it. Rather than hang an invalidation on every route that can
    do that, a board is at most one TTL plus one load behind.
  * A FAILED REBUILD KEEPS THE OLD BOARD and is not retried for `RETRY_AFTER_SECONDS`.

WHAT IS KEPT, AND WHAT IS NOT. Only the home page's own request is kept: all seasons, no grade, no finals or
captain filter, the default order and minimums, and at most `MAX_LIMIT` rows (`cacheable`). Every other
leaderboard request, the Leaderboard page's own filters and sorts included, runs exactly as before. The rows
kept are the ones the build and the "games like the profile" lift produce BEFORE the hidden-player filter; that
filter depends on who is asking (a club admin sees the whole club) so the router applies it to a copy for each
request. The lift reads one player at a time, so lifting before the filter and after it give the same rows. What
the club's grade scope hides from THIS viewer (a club that hides its juniors from the public) is part of the
key, so a public visitor and an admin never share a board that differs.

In memory, per process; a deploy empties it and the first read of each board builds. Callers get a deep copy.
"""
from __future__ import annotations

import asyncio
import copy
import logging
import os
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)

TTL_SECONDS = float(os.environ.get("BETTERSTATS_LEADERBOARD_CACHE_TTL", "300"))
RETRY_AFTER_SECONDS = 30.0
MAX_LIMIT = 10             # the home page asks for 5
MAX_KEYS_PER_ORG = 24      # boards remembered per club (scope, limit and minimum vary the key)
KNOWN_FOR_SECONDS = 7 * 24 * 3600   # a board nobody has read for a week is not rebuilt after a sync

_clock = time.monotonic  # replaced by the verification suite


class Uncached(Exception):
    """Raised by a build whose rows are good enough to return but not to keep (a step failed)."""
    def __init__(self, rows):
        super().__init__("board not cacheable")
        self.rows = rows


@dataclass
class _Spec:
    kind: str        # 'batting' | 'bowling'
    org: str
    scope: Any
    limit: int
    min_rate: int


@dataclass
class _Entry:
    built_at: float
    rows: list[dict]


_entries: dict[tuple, _Entry] = {}
_specs: "OrderedDict[tuple, _Spec]" = OrderedDict()   # every board asked for, least recently read first
_last_read: dict[tuple, float] = {}
_locks: dict[tuple, asyncio.Lock] = {}
_refreshing: set[tuple] = set()
_org_rebuilding: set[str] = set()
_org_rerun: set[str] = set()
_tasks: set[asyncio.Task] = set()   # a task nobody holds can be collected mid-run


def cacheable(*, season_id, grade_id, grade_name, finals_only, captain_only, gender, overseas,
              sort_by, default_sort, limit, minimums: tuple) -> bool:
    """True only for the home page's own request. Anything else is built the ordinary way."""
    if TTL_SECONDS <= 0:
        return False
    return (season_id is None and grade_id is None and grade_name is None
            and finals_only is None and captain_only is None
            and gender is None and overseas is None
            and sort_by == default_sort and 0 < limit <= MAX_LIMIT
            and all(m == 0 for m in minimums))


def _key(spec: _Spec) -> tuple:
    from app.services.aggregations import _scope_cache_key
    return (spec.kind, spec.org, _scope_cache_key(spec.scope), spec.limit, spec.min_rate)


def clear(org_id=None) -> None:
    """Forget one club's boards, or every club's. Verification and a manual reset."""
    if org_id is None:
        _entries.clear(); _specs.clear(); _last_read.clear()
        return
    org = str(org_id)
    for k in [k for k in _specs if k[1] == org]:
        _entries.pop(k, None); _specs.pop(k, None); _last_read.pop(k, None)


def _lock(key: tuple) -> asyncio.Lock:
    return _locks.setdefault(key, asyncio.Lock())


async def _compute(session, spec: _Spec, viewer=None) -> list[dict]:
    """The board exactly as `/leaderboard/batting|bowling` builds it, minus the per-viewer hidden filter."""
    from app.services import aggregations as ag
    from app.services.session_safety import rollback_keeping
    if spec.kind == "batting":
        rows = await ag.get_batting_leaderboard_extended(
            session, spec.org, None, None, "total_runs", spec.limit,
            min_runs=0, min_rate_innings=spec.min_rate, grade_name=None, finals_only=None,
            captain_only=None, gender=None, overseas=None, scope=spec.scope)
    else:
        rows = await ag.get_bowling_leaderboard_extended(
            session, spec.org, None, None, "total_wickets", spec.limit,
            min_overs=0, min_wickets=0, min_rate_spells=spec.min_rate, grade_name=None, finals_only=None,
            captain_only=None, gender=None, overseas=None, scope=spec.scope)
    try:
        # The profile lift, as `leaderboard._games_like_profile` applies it for a board with no filter.
        rows = await ag.raise_board_games_to_grid(session, spec.org, rows, None, spec.scope)
    except Exception:
        await rollback_keeping(session, *([viewer] if viewer is not None else []))
        logger.exception("board games vs profile failed for org %s", spec.org)
        raise Uncached(rows)
    return rows


def _remember(key: tuple, spec: _Spec) -> None:
    _specs[key] = spec
    _specs.move_to_end(key)
    _last_read[key] = _clock()
    mine = [k for k in _specs if k[1] == spec.org]
    while len(mine) > MAX_KEYS_PER_ORG:
        old = mine.pop(0)
        _entries.pop(old, None); _specs.pop(old, None); _last_read.pop(old, None)


async def board(session, kind: str, org_id, *, scope, limit: int, min_rate: int, viewer=None) -> list[dict]:
    """The board's rows before the hidden-player filter, from the kept board where there is one."""
    spec = _Spec(kind, str(org_id), scope, limit, min_rate)
    key = _key(spec)
    _remember(key, spec)
    entry = _entries.get(key)
    if entry is None:
        asked = _clock()
        async with _lock(key):
            entry = _entries.get(key)
            if entry is None or entry.built_at < asked:   # nobody built it while this read waited
                try:
                    rows = await _compute(session, spec, viewer)
                except Uncached as e:
                    return e.rows
                entry = _Entry(_clock(), rows)
                _entries[key] = entry
    elif _clock() - entry.built_at > TTL_SECONDS:
        _start_refresh(key)
    return copy.deepcopy(entry.rows)


async def _refresh_key(key: tuple) -> None:
    """Rebuild one board on a session of its own. Never raises: the old board stays on a failure."""
    from app.models.db import async_session_maker  # lazy: the verification suite never opens a database
    spec = _specs.get(key)
    if spec is None:
        return
    try:
        async with _lock(key):
            async with async_session_maker() as session:
                rows = await _compute(session, spec)
            _entries[key] = _Entry(_clock(), rows)
        return
    except Uncached:
        pass  # a step failed: keep the old board, try again after the back-off
    except Exception:
        logger.exception("leaderboard cache: rebuild failed for %s; keeping the previous board", key[:2])
    kept = _entries.get(key)
    if kept is not None:
        kept.built_at = _clock() - max(TTL_SECONDS - RETRY_AFTER_SECONDS, 0.0)


async def _refresh_one(key: tuple) -> None:
    try:
        await _refresh_key(key)
    finally:
        _refreshing.discard(key)


def _spawn(coro) -> bool:
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        coro.close()
        return False  # no loop (a script): nothing to build behind, the next read builds
    task = loop.create_task(coro)
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return True


def _start_refresh(key: tuple) -> bool:
    if key in _refreshing:
        return False
    _refreshing.add(key)
    if not _spawn(_refresh_one(key)):
        _refreshing.discard(key)
        return False
    return True


async def _rebuild_org(org: str) -> None:
    try:
        now = _clock()
        for key in [k for k in _specs if k[1] == org]:
            if now - _last_read.get(key, 0.0) > KNOWN_FOR_SECONDS:
                _entries.pop(key, None); _specs.pop(key, None); _last_read.pop(key, None)
                continue
            await _refresh_key(key)
    finally:
        _org_rebuilding.discard(org)
        if org in _org_rerun:
            _org_rerun.discard(org)
            schedule_rebuild(org)


def schedule_rebuild(org_id) -> bool:
    """Rebuild every board this club has been asked for, in the background. Called when a sync has finished.
    A sync that ends while a rebuild runs queues one more, since that rebuild may predate its data. Never raises."""
    if TTL_SECONDS <= 0:
        return False
    try:
        org = str(org_id)
        if org in _org_rebuilding:
            _org_rerun.add(org)
            return False
        if not any(k[1] == org for k in _specs):
            return False   # nobody has asked for a board here yet: the first read builds it
        _org_rebuilding.add(org)
        if not _spawn(_rebuild_org(org)):
            _org_rebuilding.discard(org)
            return False
        return True
    except Exception:
        logger.exception("leaderboard cache: could not schedule a rebuild for org %s", org_id)
        return False


__all__ = ["board", "cacheable", "schedule_rebuild", "clear", "Uncached", "TTL_SECONDS", "MAX_LIMIT"]
