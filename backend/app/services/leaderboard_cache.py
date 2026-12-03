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

KEPT ON DISK AS WELL (`kept_store`, table `kept_stats_cache`; read `milestone_cache.py`'s note, it is the same).
A board and the request that makes it (the scope's categories, formats and competitions as asked, the grades the
viewer's club hides, the limit and the minimum) are written behind every build. After a restart a read finds its
board in the table instead of building, and the first sync of a club re-reads which boards it had been asked
for, re-resolves each one's grade scope from that request, and rebuilds them. A board whose scope no longer
resolves to the one it was built for (the club changed its grade settings) is dropped, not rebuilt.
Callers get a deep copy.
"""
from __future__ import annotations

import asyncio
import copy
import json
import logging
import os
import time
import uuid
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any

from app.services import kept_store

logger = logging.getLogger(__name__)

TTL_SECONDS = float(os.environ.get("BETTERSTATS_LEADERBOARD_CACHE_TTL", "300"))
RETRY_AFTER_SECONDS = 30.0
MAX_LIMIT = 10             # the home page asks for 5
MAX_KEYS_PER_ORG = 24      # boards remembered per club (scope, limit and minimum vary the key)
KNOWN_FOR_SECONDS = 7 * 24 * 3600   # a board nobody has read for a week is not rebuilt after a sync

# The stored copy's shape. Bump it when the shape of a row changes (stats guide rule 17).
VERSION = 1
# A stored board older than this is not used (a read builds instead). See milestone_cache.PERSISTED_MAX_AGE_SECONDS.
PERSISTED_MAX_AGE_SECONDS = 24 * 3600
_STORE = "board"

_clock = time.time  # wall clock, so a stored board's age survives a restart; replaced by the suite


class Uncached(Exception):
    """Raised by a build whose rows are good enough to return but not to keep (a step failed)."""
    def __init__(self, rows):
        super().__init__("board not cacheable")
        self.rows = rows


@dataclass
class _Spec:
    kind: str        # 'batting' | 'bowling'
    org: str
    scope: Any       # None for a board restored from disk: resolved from `params` when it is rebuilt
    limit: int
    min_rate: int
    params: dict = field(default_factory=dict)   # what resolves the scope again: categories, formats, competitions, hidden_grade_ids


@dataclass
class _Entry:
    built_at: float
    rows: list[dict]


_entries: dict[tuple, _Entry] = {}
_specs: "OrderedDict[tuple, _Spec]" = OrderedDict()   # every board asked for, least recently read first
_last_read: dict[tuple, float] = {}
_locks: dict[tuple, asyncio.Lock] = {}
_restored: set[str] = set()   # clubs whose remembered boards have been read back from disk this process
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


def _scope_text(scope) -> str:
    from app.services.aggregations import _scope_cache_key
    return repr(_scope_cache_key(scope))


def _key(spec: _Spec) -> tuple:
    # Scalars only, so the key survives a round trip through the table's text column.
    return (spec.kind, spec.org, _scope_text(spec.scope), spec.limit, spec.min_rate)


def _key_text(key: tuple) -> str:
    return json.dumps(list(key))


def _meta(key: tuple) -> dict:
    spec = _specs.get(key)
    return {"kind": key[0], "limit": key[3], "min_rate": key[4], "params": spec.params if spec else {},
            "last_read": _last_read.get(key, 0.0)}


async def _write(key: tuple, entry: "_Entry") -> None:
    await kept_store.save(_STORE, key[1], _key_text(key), VERSION, entry.built_at, entry.rows, _meta(key))


async def _from_store(key: tuple) -> "_Entry | None":
    """The stored board, if it is usable. Called with the board's lock held."""
    got = await kept_store.load(_STORE, _key_text(key), VERSION)
    if got is None:
        return None
    built_at, rows, _meta_unused = got
    if _clock() - built_at > PERSISTED_MAX_AGE_SECONDS:
        return None
    entry = _Entry(built_at, rows)
    _entries[key] = entry
    if _clock() - built_at > TTL_SECONDS:
        _start_refresh(key)
    return entry


def _drop(key: tuple, *, forget_stored: bool) -> None:
    _entries.pop(key, None); _specs.pop(key, None); _last_read.pop(key, None)
    if forget_stored:
        kept_store.spawn(kept_store.forget(_STORE, _key_text(key)))


def clear(org_id=None) -> None:
    """Forget one club's boards, or every club's, from MEMORY. The stored copies stay, which is what a restart
    does; verification and a manual reset use this."""
    if org_id is None:
        _entries.clear(); _specs.clear(); _last_read.clear(); _restored.clear()
        return
    org = str(org_id)
    _restored.discard(org)
    for k in [k for k in _specs if k[1] == org]:
        _entries.pop(k, None); _specs.pop(k, None); _last_read.pop(k, None)


def _lock(key: tuple) -> asyncio.Lock:
    return _locks.setdefault(key, asyncio.Lock())


async def _compute(session, spec: _Spec, viewer=None) -> list[dict]:
    """The board exactly as `/leaderboard/batting|bowling` builds it, minus the per-viewer hidden filter."""
    from app.services import aggregations as ag
    from app.services.session_safety import rollback_keeping
    if spec.scope is None:
        spec.scope = await _resolve_scope(session, spec)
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


async def _resolve_scope(session, spec: _Spec):
    """The grade scope this board was asked under, from its stored request, as `leaderboard._scope` makes it."""
    from app.services import grade_scope
    p = spec.params or {}
    hidden = [uuid.UUID(x) for x in (p.get("hidden_grade_ids") or [])]
    return await grade_scope.resolve_scope(
        session, spec.org, p.get("categories"), formats=p.get("formats"),
        competitions=p.get("competitions"), hidden_grade_ids=hidden)


def _remember(key: tuple, spec: _Spec) -> None:
    _specs[key] = spec
    _specs.move_to_end(key)
    _last_read[key] = _clock()
    mine = [k for k in _specs if k[1] == spec.org]
    while len(mine) > MAX_KEYS_PER_ORG:
        _drop(mine.pop(0), forget_stored=True)


async def board(session, kind: str, org_id, *, scope, scope_params: dict | None = None, limit: int,
                min_rate: int, viewer=None) -> list[dict]:
    """The board's rows before the hidden-player filter, from the kept board where there is one.

    `scope_params` is what asked for the scope (categories, formats, competitions as given); the hidden
    grades are read off `scope`. It is stored with the board so a restart can resolve the same scope again."""
    params = dict(scope_params or {})
    params["hidden_grade_ids"] = sorted(str(g) for g in (getattr(scope, "hidden_grade_ids", None) or ()))
    spec = _Spec(kind, str(org_id), scope, limit, min_rate, params)
    key = _key(spec)
    _remember(key, spec)
    entry = _entries.get(key)
    if entry is None:
        async with _lock(key):
            entry = _entries.get(key)
            if entry is None:   # nobody built or loaded it while this read waited
                entry = await _from_store(key)
                if entry is None:
                    try:
                        rows = await _compute(session, spec, viewer)
                    except Uncached as e:
                        return e.rows
                    entry = _Entry(_clock(), rows)
                    _entries[key] = entry
                    kept_store.spawn(_write(key, entry))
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
                if _scope_text(spec.scope) != key[2]:
                    # Restored from disk, and the club's grade settings have changed since: this board is
                    # not the one that was asked for. Drop it; the next read builds what it needs.
                    _drop(key, forget_stored=True)
                    return
            entry = _Entry(_clock(), rows)
            _entries[key] = entry
            kept_store.spawn(_write(key, entry))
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


async def _restore_specs(org: str) -> None:
    """After a restart, remember again which boards this club had been asked for, from the table."""
    if org in _restored:
        return
    _restored.add(org)
    for cache_key, meta in await kept_store.load_meta(_STORE, org, VERSION):
        try:
            key = tuple(json.loads(cache_key))
            if len(key) != 5 or key[1] != org:
                continue
            if key not in _specs:
                if len([k for k in _specs if k[1] == org]) >= MAX_KEYS_PER_ORG:
                    break
                _specs[key] = _Spec(key[0], org, None, int(key[3]), int(key[4]), meta.get("params") or {})
                _last_read[key] = float(meta.get("last_read") or 0.0)
        except (ValueError, TypeError):
            logger.exception("leaderboard cache: ignoring an unreadable stored board for org %s", org)


async def _rebuild_org(org: str) -> None:
    try:
        await _restore_specs(org)
        now = _clock()
        for key in [k for k in _specs if k[1] == org]:
            if now - _last_read.get(key, 0.0) > KNOWN_FOR_SECONDS:
                _drop(key, forget_stored=True)
                continue
            await _refresh_key(key)
    finally:
        _org_rebuilding.discard(org)
        if org in _org_rerun:
            _org_rerun.discard(org)
            schedule_rebuild(org)


def top_player_ids(org_id, n: int) -> list[str]:
    """Player ids of the first `n` rows of every kept board of this club (batting and bowling, every scope a
    viewer's club hides differently), in first-seen order. [] when the club has no board in memory."""
    org = str(org_id)
    seen: dict[str, None] = {}
    for key, entry in list(_entries.items()):
        if key[1] != org:
            continue
        for row in entry.rows[:n]:
            if row.get("player_id"):
                seen.setdefault(str(row["player_id"]), None)
    return list(seen)


async def wait_idle(org_id, timeout: float = 900.0) -> None:
    """Return once no rebuild of this club's boards is running or queued (or after `timeout`). Never raises."""
    org = str(org_id)
    waited = 0.0
    while (org in _org_rebuilding or org in _org_rerun or any(k[1] == org for k in _refreshing)) and waited < timeout:
        await asyncio.sleep(0.2)
        waited += 0.2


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
        _org_rebuilding.add(org)
        if not _spawn(_rebuild_org(org)):
            _org_rebuilding.discard(org)
            return False
        return True
    except Exception:
        logger.exception("leaderboard cache: could not schedule a rebuild for org %s", org_id)
        return False


__all__ = ["board", "cacheable", "schedule_rebuild", "top_player_ids", "wait_idle", "clear", "Uncached", "TTL_SECONDS", "MAX_LIMIT"]
