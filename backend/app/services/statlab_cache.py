"""StatLab's two answers (`/statlab/query` and `/statlab/derived/{name}`), built once per request and kept.

A StatLab table is one of eleven query targets run over every innings, spell and match a club holds, and the
saved reports a club shares are replays of such a request. The heavy ones take several seconds at a club with a
long history, and they only move when the club's records do, so they are kept here the way the Records page's
payloads are (`records_cache.py`; read its note first, the behaviour is deliberately the same):

  * REBUILT AFTER EVERY SYNC (`schedule_rebuild`, called by `public_cache`): every request this club has been
    asked for in the last week is rebuilt in the background, one after another, most recently read first.
  * A READER NEVER WAITS ONCE THERE IS AN ANSWER. Past `TTL_SECONDS` the old payload is still returned at once and
    one background rebuild starts. Only the first read of a request since the process started waits, and readers
    that arrive during it share that one build.
  * THE TTL IS THE BACKSTOP FOR HAND EDITS (a typed game, an adjustment, an import, a merge).
  * A FAILED REBUILD KEEPS THE OLD PAYLOAD and is not retried for `RETRY_AFTER_SECONDS`. A request StatLab can no
    longer run (a metric that was renamed, a bad tree) is dropped, not retried after every sync.

WHAT IS KEPT (`cacheable`). Requests whose arguments are well formed and bounded: a known target or derived
report, a page size StatLab itself allows, ids that are UUIDs, short text for the rest, a filter tree under
`MAX_TREE_CHARS`. A request that reads today's date (`on_this_day`, in the context or inside the tree) is never
kept, since a payload built yesterday is wrong today. Nothing is kept for an answer with no rows.

WHO IS ASKING. The kept payload is the answer BEFORE the hidden-player pass, which the route applies to a copy for
each request. What the viewer's club hides at grade level (a club that hides its juniors from the public) changes
what is counted, so those grade ids are part of the key.

KEPT ON DISK AS WELL (`kept_store`, table `kept_stats_cache`, cache name "statlab"): every kept payload and the
request that makes it. After a restart a read finds its payload in the table, and the first rebuild of a club
re-reads which requests it had been asked for.

MEMORY IS BOUNDED (`MAX_MEMORY_BYTES`, `MAX_KEYS_PER_ORG`): past it the least recently read payloads leave memory
and are read back from the table when asked for. Builds that run behind a read take one turn at a time (`_slot`).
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
from dataclasses import dataclass

from app.services import kept_store

from app.services import rebuild_progress  # noqa: E402

logger = logging.getLogger(__name__)

TTL_SECONDS = float(os.environ.get("BETTERSTATS_STATLAB_CACHE_TTL", "300"))
RETRY_AFTER_SECONDS = 30.0
MAX_KEYS_PER_ORG = 80          # saved reports (a club shares a dozen) plus the tables people have opened
KNOWN_FOR_SECONDS = 7 * 24 * 3600     # a request nobody has read for a week is not rebuilt after a sync
MAX_MEMORY_BYTES = 40 * 1024 * 1024
MAX_TEXT = 300                 # longest text kept (competition ids can be a long comma list)
MAX_TREE_CHARS = 20_000
MAX_LIMIT = 500                # the route's own cap
MAX_PAGE = 50

# The stored copy's shape. Bump it when the shape of a payload, a key or a stored request changes (rule 17).
VERSION = 2  # 2: venue column on the match, innings and spell lists (v9.170.5)
PERSISTED_MAX_AGE_SECONDS = 24 * 3600
_STORE = "statlab"

_clock = time.time  # wall clock, so a stored payload's age survives a restart; replaced by the suite

KINDS = ("query", "derived")
# The request arguments each kind takes (and nothing else is read from a request).
ARGS = {
    "query": ("target", "sort_by", "sort_dir", "limit", "page", "filters", "filter_tree", "ctx",
              "categories", "formats", "competitions"),
    "derived": ("name", "limit", "page", "ctx", "categories", "formats", "competitions"),
}
_UUID_CTX = ("season_id", "grade_id", "player_id")
# Derived reports that read only what a person records by hand (a hat-trick ticked on a match page or typed
# in Awards). The read is one small table, and a kept copy would show the board without the tick just made
# until the next rebuild (a club's rebuild can take minutes), so they are always answered fresh.
NEVER_KEPT_DERIVED = frozenset({"hat_tricks"})
_UUID_LIST_CTX = ("season_ids", "grade_ids")


class Uncached(Exception):
    """Raised by a build that is good enough to return but not to keep (it has no rows)."""
    def __init__(self, payload):
        super().__init__("payload not cacheable")
        self.payload = payload


class Empty(Uncached):
    """A build with nothing in it. Not kept, and the registration of the request is withdrawn."""


@dataclass
class _Spec:
    kind: str
    org: str
    args: dict      # every argument of the build, JSON-safe; `hidden_grade_ids` (sorted strings) too


@dataclass
class _Entry:
    built_at: float
    payload: dict
    size: int = 0


_entries: "OrderedDict[tuple, _Entry]" = OrderedDict()   # least recently read first
_bytes = 0
_specs: "OrderedDict[tuple, _Spec]" = OrderedDict()      # every request asked for, least recently read first
_last_read: dict[tuple, float] = {}
_locks: dict[tuple, asyncio.Lock] = {}
_restored: set[str] = set()
_refreshing: set[tuple] = set()
_org_rebuilding: set[str] = set()
_org_rerun: set[str] = set()
_tasks: set[asyncio.Task] = set()
_slot = asyncio.Semaphore(1)           # background builds take one turn at a time


# ── what may be kept ────────────────────────────────────────────────────────────────────────────

def _is_uuid(v) -> bool:
    try:
        uuid.UUID(str(v))
        return True
    except (ValueError, TypeError, AttributeError):
        return False


def _text_ok(v) -> bool:
    return isinstance(v, str) and len(v) <= MAX_TEXT


def _ctx_ok(ctx) -> bool:
    if ctx is None:
        return True
    if not isinstance(ctx, dict) or len(ctx) > 40 or ctx.get("on_this_day"):
        return False
    for k, v in ctx.items():
        if not isinstance(k, str) or len(k) > 60:
            return False
        if k in _UUID_CTX and not _is_uuid(v):
            return False
        if k in _UUID_LIST_CTX and not (isinstance(v, list) and all(_is_uuid(x) for x in v)):
            return False
        if isinstance(v, list):
            if len(v) > 200 or not all(_text_ok(x) for x in v):
                return False
        elif isinstance(v, bool) or isinstance(v, int):
            continue
        elif not _text_ok(v):
            return False
    return True


def cacheable(kind: str, **req) -> bool:
    """True when this request may be answered from a kept payload. Anything else runs as it always has."""
    if kind not in KINDS or TTL_SECONDS <= 0:
        return False
    limit, page = req.get("limit"), req.get("page")
    if not isinstance(limit, int) or isinstance(limit, bool) or not 0 < limit <= MAX_LIMIT:
        return False
    if not isinstance(page, int) or isinstance(page, bool) or not 0 < page <= MAX_PAGE:
        return False
    for k in ("categories", "formats", "competitions"):
        v = req.get(k)
        if v is not None and not _text_ok(v):
            return False
    if not _ctx_ok(req.get("ctx")):
        return False
    if kind == "derived":
        return _text_ok(req.get("name")) and req.get("name") not in NEVER_KEPT_DERIVED
    if not _text_ok(req.get("target")) or not _text_ok(req.get("sort_by")) or req.get("sort_dir") not in ("asc", "desc"):
        return False
    filters = req.get("filters") or []
    if not isinstance(filters, list) or len(filters) > 20 or not all(_text_ok(f) for f in filters):
        return False
    tree = req.get("filter_tree")
    if tree is not None:
        try:
            text = json.dumps(tree, sort_keys=True, separators=(",", ":"))
        except (TypeError, ValueError):
            return False
        if len(text) > MAX_TREE_CHARS or "on_this_day" in text:
            return False
    return True


def _make_args(kind: str, req: dict, hidden_grade_ids) -> dict:
    a: dict = {}
    for k in ARGS[kind]:
        v = req.get(k)
        if k in ("limit", "page"):
            v = int(v)
        elif k == "filters":
            v = [str(x) for x in (v or [])]
        elif k == "ctx":
            v = {str(ck): cv for ck, cv in sorted((v or {}).items())}
        elif isinstance(v, str) and not v and k in ("categories", "formats", "competitions"):
            v = None
        a[k] = v
    a["hidden_grade_ids"] = sorted(str(g) for g in (hidden_grade_ids or ()))
    return a


def _key(spec: _Spec) -> tuple:
    return (spec.kind, spec.org, json.dumps(spec.args, sort_keys=True, separators=(",", ":"), default=str))


def _key_text(key: tuple) -> str:
    return json.dumps(list(key), separators=(",", ":"))


def _size(payload) -> int:
    try:
        return len(kept_store.encode(payload))
    except (TypeError, ValueError):
        return len(repr(payload))


def _set_entry(key: tuple, entry: _Entry) -> None:
    global _bytes
    old = _entries.pop(key, None)
    if old is not None:
        _bytes -= old.size
    _entries[key] = entry
    _bytes += entry.size
    if _bytes > MAX_MEMORY_BYTES:
        for k in list(_entries):
            if _bytes <= MAX_MEMORY_BYTES:
                break
            if k == key:
                continue            # the payload just built stays
            _bytes -= _entries.pop(k).size


def _pop_entry(key: tuple) -> None:
    global _bytes
    old = _entries.pop(key, None)
    if old is not None:
        _bytes -= old.size


async def _write(key: tuple, entry: _Entry) -> None:
    await kept_store.save(_STORE, key[1], _key_text(key), VERSION, entry.built_at, entry.payload,
                          {"args": _specs[key].args if key in _specs else None, "last_read": _last_read.get(key)})


def _store(key: tuple, payload: dict) -> _Entry:
    entry = _Entry(_clock(), payload, _size(payload))
    _set_entry(key, entry)
    kept_store.spawn(_write(key, entry))
    return entry


async def _from_store(key: tuple) -> "_Entry | None":
    """The stored payload, if it is usable. Called with the request's lock held."""
    got = await kept_store.load(_STORE, _key_text(key), VERSION)
    if got is None:
        return None
    built_at, payload, _meta = got
    if _clock() - built_at > PERSISTED_MAX_AGE_SECONDS:
        return None
    entry = _Entry(built_at, payload, _size(payload))
    _set_entry(key, entry)
    if _clock() - built_at > TTL_SECONDS:
        _start_refresh(key)
    return entry


def _drop(key: tuple, *, forget_stored: bool) -> None:
    _pop_entry(key); _specs.pop(key, None); _last_read.pop(key, None)
    if forget_stored:
        kept_store.spawn(kept_store.forget(_STORE, _key_text(key)))


def clear(org_id=None) -> None:
    """Forget one club's payloads, or every club's, from MEMORY. The stored copies stay, which is what a restart
    does; verification and a manual reset use this."""
    global _bytes
    if org_id is None:
        _entries.clear(); _specs.clear(); _last_read.clear(); _restored.clear()
        _bytes = 0
        return
    org = str(org_id)
    _restored.discard(org)
    for k in [k for k in set(_specs) | set(_entries) if k[1] == org]:
        _pop_entry(k); _specs.pop(k, None); _last_read.pop(k, None)


def _lock(key: tuple) -> asyncio.Lock:
    return _locks.setdefault(key, asyncio.Lock())


# ── building ────────────────────────────────────────────────────────────────────────────────────

async def _compute(session, spec: _Spec) -> dict:
    """The payload exactly as its route builds it, minus the per-viewer hidden-player pass."""
    from app.routers import statlab as R   # lazy: the router imports this module
    a = spec.args
    hidden = [uuid.UUID(g) for g in a["hidden_grade_ids"]]
    # The build may change nothing it was handed: the stored request is rebuilt from again.
    ctx = copy.deepcopy(a["ctx"])
    if spec.kind == "query":
        payload = await R.build_query(
            session, spec.org, target=a["target"], sort_by=a["sort_by"], sort_dir=a["sort_dir"], limit=a["limit"],
            page=a["page"], filters=list(a["filters"]), filter_tree=copy.deepcopy(a["filter_tree"]), ctx=ctx,
            categories=a["categories"], formats=a["formats"], competitions=a["competitions"],
            hidden_grade_ids=hidden)
    else:
        payload = await R.build_derived(
            session, spec.org, name=a["name"], limit=a["limit"], page=a["page"], ctx=ctx,
            categories=a["categories"], formats=a["formats"], competitions=a["competitions"],
            hidden_grade_ids=hidden)
    if not payload.get("rows"):
        raise Empty(payload)
    return payload


def _remember(key: tuple, spec: _Spec) -> None:
    new = key not in _specs
    if new:
        _specs[key] = spec
    else:
        _specs.move_to_end(key)
    _last_read[key] = _clock()
    if new:   # the per-club cap is only looked at when a request is added, not on every read
        mine = [k for k in _specs if k[1] == spec.org]
        while len(mine) > MAX_KEYS_PER_ORG:
            _drop(mine.pop(0), forget_stored=True)


async def get(session, kind: str, org_id, *, hidden_grade_ids=(), **req) -> dict:
    """The payload for this request, from the kept one where there is one. A deep copy: the caller may change it.

    `req` is the route's own arguments (see `ARGS`); `hidden_grade_ids` are the junior grades this viewer's club
    hides from them. The route has checked `cacheable` first. A request StatLab cannot run raises what the build
    raised (the route turns it into its 400 or 500) and is not remembered."""
    spec = _Spec(kind, str(org_id), _make_args(kind, req, hidden_grade_ids))
    key = _key(spec)
    entry = _entries.get(key)
    if entry is None:
        async with _lock(key):
            entry = _entries.get(key)
            if entry is None:   # nobody built or loaded it while this read waited
                existed = key in _specs
                _remember(key, spec)   # before the load: a stale stored payload is refreshed from its spec
                entry = await _from_store(key)
                if entry is None:
                    try:
                        payload = await _compute(session, spec)
                    except Uncached as e:     # includes Empty
                        if not existed:
                            _drop(key, forget_stored=False)
                        return e.payload
                    except BaseException:
                        if not existed:
                            _drop(key, forget_stored=False)
                        raise
                    entry = _store(key, payload)
    else:
        _remember(key, spec)
        if _clock() - entry.built_at > TTL_SECONDS:
            _start_refresh(key)
    _entries.move_to_end(key)
    return copy.deepcopy(entry.payload)


async def _refresh_key(key: tuple) -> None:
    """Rebuild one payload on a session of its own. Never raises: the old payload stays on a failure."""
    from app.models.db import async_session_maker  # lazy: the verification suite never opens a database
    spec = _specs.get(key)
    if spec is None:
        return
    try:
        async with _lock(key):
            async with _slot:
                async with async_session_maker() as session:
                    payload = await _compute(session, spec)
            _store(key, payload)
        return
    except Empty:
        # Nothing to show any more: do not keep the old payload, nor rebuild it. The next read builds what it needs.
        _drop(key, forget_stored=True)
        return
    except Uncached:
        pass
    except ValueError:
        # StatLab cannot run this request any more (a metric it names was renamed): forget it.
        logger.warning("statlab cache: dropping a request StatLab can no longer run (%s, org %s)", key[0], key[1])
        _drop(key, forget_stored=True)
        return
    except Exception:
        logger.exception("statlab cache: rebuild failed for %s; keeping the previous payload", key[:2])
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


# ── after a restart, and after a sync ───────────────────────────────────────────────────────────

async def _restore_specs(org: str) -> None:
    """After a restart, remember again which requests this club had been asked for, from the table."""
    if org in _restored:
        return
    _restored.add(org)
    for cache_key, meta in await kept_store.load_meta(_STORE, org, VERSION):
        try:
            key = tuple(json.loads(cache_key))
            args = (meta or {}).get("args")
            if len(key) != 3 or key[1] != org or key[0] not in KINDS or not isinstance(args, dict):
                continue
            if key not in _specs:
                if len([k for k in _specs if k[1] == org]) >= MAX_KEYS_PER_ORG:
                    break
                _specs[key] = _Spec(key[0], org, args)
                _last_read[key] = float((meta or {}).get("last_read") or 0.0)
        except (ValueError, TypeError):
            logger.exception("statlab cache: ignoring an unreadable stored payload for org %s", org)


async def _rebuild_org(org: str) -> None:
    try:
        await _restore_specs(org)
        now = _clock()
        mine = [k for k in _specs if k[1] == org]
        for key in mine:
            if now - _last_read.get(key, 0.0) > KNOWN_FOR_SECONDS:
                _drop(key, forget_stored=True)
        todo = [k for k in mine if k in _specs]
        todo.sort(key=lambda k: -_last_read.get(k, 0.0))
        rebuild_progress.begin(org, "statlab", len(todo))
        for key in todo:
            if key in _specs:
                with rebuild_progress.unit(org, "statlab"):
                    await _refresh_key(key)
            rebuild_progress.tick(org, "statlab")
    finally:
        _org_rebuilding.discard(org)
        if org in _org_rerun:
            _org_rerun.discard(org)
            schedule_rebuild(org)


async def wait_idle(org_id, timeout: float = 900.0) -> None:
    """Return once no rebuild of this club's payloads is running or queued (or after `timeout`). Never raises."""
    org = str(org_id)
    waited = 0.0
    while ((org in _org_rebuilding or org in _org_rerun or any(k[1] == org for k in _refreshing))
           and waited < timeout):
        await asyncio.sleep(0.2)
        waited += 0.2


def schedule_rebuild(org_id) -> bool:
    """Rebuild every request this club has been asked for, in the background. A rebuild requested while one runs
    queues one more, since that one may predate the data. Never raises."""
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
        logger.exception("statlab cache: rebuild not scheduled for %s", org_id)
        return False
