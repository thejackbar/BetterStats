"""The Records page's three answers (the record book, the Club tab and the Milestones tab), built once and kept.

`/records/{org}` runs about 40 aggregations in one request (8 seconds at a club with a long history, most of it
the "games like the profile" lift and the copy of the club's season totals) and feeds five tabs: batting,
bowling, partnerships, all-rounders and team. `/records/{org}/milestones` is another 10 seconds (it annotates
every player who has a milestone with the grades they played), and `/records/{org}/club` is the team totals.
Every one of them only moves when the club's records do, so they are kept here the same way the home page's
boards are (`leaderboard_cache.py`; read its note first, the behaviour is deliberately the same):

  * REBUILT AFTER EVERY SYNC (`schedule_rebuild`, called by `sync.py`): every request this club has been asked
    for in the last week is rebuilt in the background, one after another, most recently read first.
  * A READER NEVER WAITS ONCE THERE IS AN ANSWER. Past `TTL_SECONDS` the old payload is still returned at once and
    one background rebuild starts. Only the first read of a request since the process started waits, and readers
    that arrive during it share that one build.
  * THE TTL IS THE BACKSTOP FOR HAND EDITS (a typed game, an adjustment, an import, a merge): one TTL plus one
    load behind, rather than an invalidation hung on every route that can change a figure.
  * A FAILED REBUILD KEEPS THE OLD PAYLOAD and is not retried for `RETRY_AFTER_SECONDS`. A build that skipped a
    step it could live without (the record book catches the failure, rolls back and carries on) is returned to the
    reader but never kept (`Uncached`), so a payload missing a step is not served for five minutes.
  * THE SIBLING TABS ARE WARMED. The page asks for the record book first, so a read of one registers the Club tab
    and the Milestones tab under the same filters and builds them behind the read, once an hour per filter state.

WHAT IS KEPT (`cacheable`). Requests whose filters are well formed (a season or grade id that is a UUID, short
text for the rest). A request with `debug_timing` is never kept. Nothing is kept for an answer with nothing in
it (a made-up grade name cannot fill the table).

WHO IS ASKING. The kept payload is the build BEFORE the hidden-player pass, which the route applies to a copy for
each request (a club admin sees the whole club; a public visitor does not see the players the club hides). What
the viewer's club hides at grade level (a club that hides its juniors from the public) changes what is counted,
so those grade ids are part of the key: a public visitor and an admin never share a payload that differs. The
Milestones payload is annotated for every player and its lens (current season, age groups) is worked out per
request on the players that are left (`milestone_activity.lens_for`).

KEPT ON DISK AS WELL (`kept_store`, table `kept_stats_cache`, cache name "records"): every kept payload and the
request that makes it. After a restart a read finds its payload in the table, and the first sync of a club
re-reads which requests it had been asked for and rebuilds them.

MEMORY IS BOUNDED (`MAX_MEMORY_BYTES`, `MAX_KEYS_PER_ORG`): past it the least recently read payloads leave memory and
are read back from the table when asked for. Builds that run behind a read take one turn at a time (`_slot`).
Callers get a deep copy.
"""
from __future__ import annotations

import asyncio
import copy
import hashlib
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

TTL_SECONDS = float(os.environ.get("BETTERSTATS_RECORDS_CACHE_TTL", "300"))
# 0 keeps the warming of the sibling tabs off (the payloads a visitor asks for are still kept).
PREWARM_SIBLINGS = os.environ.get("BETTERSTATS_RECORDS_PREWARM", "1") not in ("0", "false", "no")
RETRY_AFTER_SECONDS = 30.0
MAX_KEYS_PER_ORG = 45          # about fifteen filter states of the three payloads
KNOWN_FOR_SECONDS = 7 * 24 * 3600     # a request nobody has read for a week is not rebuilt after a sync
MAX_MEMORY_BYTES = 40 * 1024 * 1024
SIBLING_REFRESH_SECONDS = 3600.0
MAX_TEXT = 300                 # longest filter text kept (competition ids can be a long comma list)

# The stored copy's shape. Bump it when the shape of a payload, a key or a stored request changes (rule 17).
VERSION = 1
PERSISTED_MAX_AGE_SECONDS = 24 * 3600
_STORE = "records"

_clock = time.time  # wall clock, so a stored payload's age survives a restart; replaced by the suite

KINDS = ("records", "club", "milestones")
# The request arguments each kind takes (and nothing else is read from a request).
ARGS = {
    "records": ("season_id", "grade_id", "grade_name", "finals_only", "captain_only", "gender", "categories",
                "formats", "competitions"),
    "club": ("season_id", "grade_id", "grade_name", "finals_only", "categories", "formats", "competitions"),
    "milestones": ("grade_name",),
}


class Uncached(Exception):
    """Raised by a build that is good enough to return but not to keep (a step failed, or it is empty)."""
    def __init__(self, payload):
        super().__init__("payload not cacheable")
        self.payload = payload


class Empty(Uncached):
    """A build with nothing in it. Not kept, and the registration of the request is withdrawn."""


class Stale(Uncached):
    """The request was made under a milestone scheme the club has since changed. Never kept under that key."""


@dataclass
class _Spec:
    kind: str
    org: str
    args: dict      # every argument of the build, JSON-safe; `hidden_grade_ids` (sorted strings) for records and club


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
_siblings: dict[tuple, float] = {}     # (club, request key) -> when its sibling tabs were last registered
_refreshing: set[tuple] = set()
_warming: set[str] = set()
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


def cacheable(kind: str, **filters) -> bool:
    """True when this request may be answered from a kept payload. Anything else runs as it always has."""
    if kind not in KINDS or TTL_SECONDS <= 0:
        return False
    for k in ("season_id", "grade_id"):
        v = filters.get(k)
        if v is not None and not _is_uuid(v):
            return False
    for k in ("grade_name", "gender", "categories", "formats", "competitions"):
        v = filters.get(k)
        if v is not None and (not isinstance(v, str) or len(v) > MAX_TEXT):
            return False
    return True


async def _scheme_sig(session, org: str) -> str:
    """A short fingerprint of the club's milestone increments (the club's own and every grade's override).

    The Milestones payload is built under them, so a club that changes an increment must see the new list on its
    very next read, not after the TTL (`milestone_cache` keys its list the same way). Part of the key."""
    from app.services.grade_milestone_schemes import load_book
    book = await load_book(session, org)
    raw = repr((book.club, sorted(book.by_grade.items()), sorted(book.display_keys.items()),
                sorted(book.aliases.items())))
    return hashlib.sha1(raw.encode()).hexdigest()[:16]


def _make_args(kind: str, filters: dict, hidden_grade_ids) -> dict:
    a: dict = {}
    for k in ARGS[kind]:
        v = filters.get(k)
        if k in ("season_id", "grade_id") and v is not None:
            v = str(uuid.UUID(str(v)))
        elif k in ("finals_only", "captain_only"):
            v = bool(v)
        elif isinstance(v, str) and not v:
            v = None
        a[k] = v
    if kind != "milestones":
        a["hidden_grade_ids"] = sorted(str(g) for g in (hidden_grade_ids or ()))
    return a


def _key(spec: _Spec) -> tuple:
    return (spec.kind, spec.org, json.dumps(spec.args, sort_keys=True, separators=(",", ":")))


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
        _entries.clear(); _specs.clear(); _last_read.clear(); _restored.clear(); _siblings.clear()
        _bytes = 0
        return
    org = str(org_id)
    _restored.discard(org)
    for k in [k for k in _siblings if k[0] == org]:
        _siblings.pop(k, None)
    for k in [k for k in set(_specs) | set(_entries) if k[1] == org]:
        _pop_entry(k); _specs.pop(k, None); _last_read.pop(k, None)


def _lock(key: tuple) -> asyncio.Lock:
    return _locks.setdefault(key, asyncio.Lock())


# ── building ────────────────────────────────────────────────────────────────────────────────────

def _has_rows(obj) -> bool:
    """Is there a row anywhere in this payload? (a list with something in it, outside `grade_scope`)."""
    if isinstance(obj, dict):
        return any(_has_rows(v) for k, v in obj.items() if k != "grade_scope")
    if isinstance(obj, list):
        return len(obj) > 0
    return False


def _is_empty(kind: str, payload: dict) -> bool:
    if kind == "club":
        return not _has_rows(payload.get("boards")) and not (payload.get("summary") or {}).get("played")
    return not _has_rows(payload)


async def _compute(session, spec: _Spec, viewer=None) -> dict:
    """The payload exactly as its route builds it, minus the per-viewer hidden-player pass."""
    from app.routers import records as R   # lazy: the router imports this module
    a, kind, org = spec.args, spec.kind, spec.org
    if kind == "records":
        degraded: list[str] = []
        payload = await R.build_records(
            session, org, season_id=a["season_id"], grade_id=a["grade_id"], grade_name=a["grade_name"],
            finals_only=a["finals_only"], captain_only=a["captain_only"], gender=a["gender"],
            categories=a["categories"], formats=a["formats"], competitions=a["competitions"],
            hidden_grade_ids=[uuid.UUID(g) for g in a["hidden_grade_ids"]], viewer=viewer, degraded=degraded)
        if degraded:
            raise Uncached(payload)
    elif kind == "club":
        payload = await R.build_club_records(
            session, org, season_id=a["season_id"], grade_id=a["grade_id"], grade_name=a["grade_name"],
            finals_only=a["finals_only"], categories=a["categories"], formats=a["formats"],
            competitions=a["competitions"], hidden_grade_ids=[uuid.UUID(g) for g in a["hidden_grade_ids"]])
    else:
        if a.get("scheme") != await _scheme_sig(session, org):
            raise Stale(None)   # asked for under increments the club has since changed
        payload = await R.build_milestones(session, org, grade_name=a["grade_name"])
    if _is_empty(kind, payload):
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


async def get(session, kind: str, org_id, *, hidden_grade_ids=(), viewer=None, **filters) -> dict:
    """The payload for this request, from the kept one where there is one. A deep copy: the caller may change it.

    `filters` are the route's own arguments (see `ARGS`); `hidden_grade_ids` are the junior grades this viewer's
    club hides from them (records and club). The route has checked `cacheable` first."""
    args = _make_args(kind, filters, hidden_grade_ids)
    if kind == "milestones":
        args["scheme"] = await _scheme_sig(session, str(org_id))
    spec = _Spec(kind, str(org_id), args)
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
                        payload = await _compute(session, spec, viewer)
                    except Uncached as e:     # includes Empty
                        if not existed:
                            _drop(key, forget_stored=False)
                        return e.payload
                    entry = _store(key, payload)
    else:
        _remember(key, spec)
        if _clock() - entry.built_at > TTL_SECONDS:
            _start_refresh(key)
    _entries.move_to_end(key)
    _ensure_siblings(spec, key)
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
    except (Empty, Stale):
        # Nothing to show any more, or built for increments the club has changed: do not keep the old payload,
        # nor rebuild it. The next read builds what it needs.
        _drop(key, forget_stored=True)
        return
    except Uncached:
        pass  # a step failed: keep the old payload, try again after the back-off
    except Exception:
        logger.exception("records cache: rebuild failed for %s; keeping the previous payload", key[:2])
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


# ── the sibling tabs of a request ───────────────────────────────────────────────────────────────

def _sibling_specs(spec: _Spec) -> list[_Spec]:
    """The Club and Milestones requests the page sends beside this record-book request."""
    a = spec.args
    club = {k: a[k] for k in ARGS["club"]}
    club["hidden_grade_ids"] = a["hidden_grade_ids"]
    # The Milestones sibling's scheme fingerprint is added by `_warm_siblings`, which has a session.
    return [_Spec("club", spec.org, club), _Spec("milestones", spec.org, {"grade_name": a["grade_name"]})]


def _ensure_siblings(spec: _Spec, key: tuple) -> None:
    """The first time a record-book request is read (and once an hour after), register the Club and Milestones
    requests under the same filters and build the missing ones behind the read."""
    if spec.kind != "records" or not PREWARM_SIBLINGS or TTL_SECONDS <= 0:
        return
    sib_key = (spec.org, key[2])
    now = _clock()
    if now - _siblings.get(sib_key, -1e12) < SIBLING_REFRESH_SECONDS or spec.org in _warming:
        return
    _siblings[sib_key] = now
    _warming.add(spec.org)
    if not _spawn(_warm_siblings(spec)):
        _warming.discard(spec.org)
        _siblings.pop(sib_key, None)


async def _warm_siblings(spec: _Spec) -> None:
    from app.models.db import async_session_maker  # lazy: the verification suite never opens a database
    try:
        wanted: list[tuple] = []
        sibs = _sibling_specs(spec)
        async with async_session_maker() as session:
            for sib in sibs:
                if sib.kind == "milestones":
                    sib.args["scheme"] = await _scheme_sig(session, spec.org)
        for sib in sibs:
            key = _key(sib)
            if key in _specs:
                _last_read[key] = _clock()      # touched: a club's requests stay known while its page is read
            elif len([k for k in _specs if k[1] == spec.org]) < MAX_KEYS_PER_ORG:
                _remember(key, sib)
            else:
                continue
            wanted.append(key)
        for key in wanted:
            if key in _entries or key not in _specs:
                continue
            async with _lock(key):
                if key in _entries:
                    continue
                got = await _from_store(key)    # after a restart the table has it: no build
            if got is None and key in _specs:
                await _refresh_key(key)
    except Exception:
        logger.exception("records cache: could not warm the sibling tabs for org %s", spec.org)
    finally:
        _warming.discard(spec.org)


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
            logger.exception("records cache: ignoring an unreadable stored payload for org %s", org)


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
        rebuild_progress.begin(org, "records", len(todo))
        for key in todo:
            if key in _specs:
                with rebuild_progress.unit(org, "records"):
                    await _refresh_key(key)
            rebuild_progress.tick(org, "records")
    finally:
        _org_rebuilding.discard(org)
        if org in _org_rerun:
            _org_rerun.discard(org)
            schedule_rebuild(org)


async def wait_idle(org_id, timeout: float = 900.0) -> None:
    """Return once no rebuild or warming of this club's payloads is running or queued (or after `timeout`).
    Never raises."""
    org = str(org_id)
    waited = 0.0
    while ((org in _org_rebuilding or org in _org_rerun or org in _warming
            or any(k[1] == org for k in _refreshing)) and waited < timeout):
        await asyncio.sleep(0.2)
        waited += 0.2


def schedule_rebuild(org_id) -> bool:
    """Rebuild every request this club has been asked for, in the background. Called when a sync has finished.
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
        logger.exception("records cache: rebuild not scheduled for %s", org_id)
        return False
