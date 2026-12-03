"""The leaderboards (batting, bowling, fielding, SIRS) and every sub-group of them, built once and kept.

Each board read costs about 3 to 4 seconds at a club with a long history (the leaderboard build over the effective
views, then the "games like the profile" lift). The home page asks for two boards on every load and the Leaderboard
page for one per sub-group (most runs, average, strike rate ... ducks; wickets, economy ... maidens; the four
fielding groups; the three SIRS lists), so a click on a sub-group waited on a fresh build. The answer only moves
when the club's records do, so it is kept here, the same way the Milestones in reach list is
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
  * EVERY SUB-GROUP IS WARMED. The first time a request shaped like the Leaderboard page's (limit 30, or the SIRS
    default) is read, the same filters are registered for every other sort of every board, with the minimums the
    page itself sends for that sort (`_family`), and built in the background, one at a time. After that a click
    on any sub-group, or on the Fielding or SIRS tab, finds its board waiting, and each sync rebuilds them all.

WHAT IS KEPT, AND WHAT IS NOT (`cacheable`). A request for one of the six boards with a sort the page offers, a
limit up to `LIMIT_CAP`, and filters that are well formed (a season or grade id that is a UUID, short text for
the rest). Anything else runs exactly as before. A board with no rows is never kept (so a made-up grade name or
season cannot fill the table, and an empty board costs nothing to rebuild). The rows kept are the ones the build
and the "games like the profile" lift produce BEFORE the hidden-player filter; that filter depends on who is
asking (a club admin sees the whole club) so the router applies it to a copy for each request. The lift reads
one player at a time, so lifting before the filter and after it give the same rows. What the club's grade scope
hides from THIS viewer (a club that hides its juniors from the public) is part of the key, so a public visitor
and an admin never share a board that differs.

KEPT ON DISK AS WELL (`kept_store`, table `kept_stats_cache`; read `milestone_cache.py`'s note, it is the same).
A board and the request that makes it (the scope's categories, formats and competitions as asked, the grades the
viewer's club hides, and every argument of the build) are written behind every build. After a restart a read
finds its board in the table instead of building, and the first sync of a club re-reads which boards it had
been asked for, re-resolves each one's grade scope from that request, and rebuilds them. A board whose scope no
longer resolves to the one it was built for (the club changed its grade settings) is dropped, not rebuilt.

MEMORY IS BOUNDED (`MAX_MEMORY_BYTES`): past it the least recently read boards leave memory (never the home
page's two) and are read back from the table when asked for. Builds that run behind a read (a refresh, a
rebuild, warming) take one turn at a time across all clubs (`_slot`). Callers get a deep copy.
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

from app.services import rebuild_progress  # noqa: E402

logger = logging.getLogger(__name__)

TTL_SECONDS = float(os.environ.get("BETTERSTATS_LEADERBOARD_CACHE_TTL", "300"))
# 0 keeps the first-read warming of sibling sub-groups off (the boards a visitor asks for are still kept).
PREWARM_PAGES = os.environ.get("BETTERSTATS_LEADERBOARD_PREWARM", "1") not in ("0", "false", "no")
RETRY_AFTER_SECONDS = 30.0
MAX_LIMIT = 10             # the home page asks for 5: a board this small, unfiltered, is "the home page's"
MAX_KEYS_PER_ORG = 120     # boards remembered per club: about five filter states of the 22 sub-group boards
KNOWN_FOR_SECONDS = 7 * 24 * 3600   # a board nobody has read for a week is not rebuilt after a sync
MAX_MEMORY_BYTES = 48 * 1024 * 1024
FAMILY_REFRESH_SECONDS = 3600.0     # how often a read touches the sub-groups of its filters again

# The stored copy's shape. Bump it when the shape of a row, a key or a stored request changes (stats guide rule 17).
VERSION = 2
# A stored board older than this is not used (a read builds instead). See milestone_cache.PERSISTED_MAX_AGE_SECONDS.
PERSISTED_MAX_AGE_SECONDS = 24 * 3600
_STORE = "board"

_clock = time.time  # wall clock, so a stored board's age survives a restart; replaced by the suite

# What the routes can be asked for, and what the Leaderboard page offers.
SORTS = {
    "batting": ("total_runs", "average", "strike_rate", "high_score", "fifties", "hundreds", "total_sixes",
                "total_fours", "ducks"),
    "bowling": ("total_wickets", "economy", "average", "best_figures_wickets", "five_fors", "total_maidens"),
    "fielding": ("total_catches_non_wk", "total_catches_wk", "total_run_outs", "total_stumpings"),
}
DEFAULT_SORT = {"batting": "total_runs", "bowling": "total_wickets", "fielding": "total_dismissals"}
SORT_OK = {k: frozenset(v) | {DEFAULT_SORT[k], "games"} for k, v in SORTS.items()}
SIRS_KINDS = ("sirs_batting", "sirs_bowling_innings", "sirs_bowling_match")
KINDS = ("batting", "bowling", "fielding") + SIRS_KINDS
LIMIT_CAP = {"batting": 100, "bowling": 100, "fielding": 50, "sirs_batting": 500, "sirs_bowling_innings": 500,
             "sirs_bowling_match": 500}
PAGE_LIMIT = 30            # what the Leaderboard page asks of batting, bowling and fielding
SIRS_PAGE_LIMIT = 200      # the SIRS tab sends no limit: the route's default
LIFTED = ("batting", "bowling", "fielding")   # the boards the profile lift applies to
# What the page sends as the minimum when the sort is one that has one (the others send 0).
PAGE_MIN_RUNS, PAGE_MIN_OVERS, PAGE_MIN_WICKETS = 500, 100, 50


class Uncached(Exception):
    """Raised by a build whose rows are good enough to return but not to keep (a step failed)."""
    def __init__(self, rows):
        super().__init__("board not cacheable")
        self.rows = rows


class Empty(Uncached):
    """A build with no rows. Not kept, and the registration of the request is withdrawn."""


@dataclass
class _Spec:
    kind: str
    org: str
    scope: Any       # None for a board restored from disk: resolved from `params` when it is rebuilt
    args: dict       # every argument of the build (see `_make_args`), JSON-safe
    params: dict = field(default_factory=dict)   # what resolves the scope again: categories, formats, competitions, hidden_grade_ids


@dataclass
class _Entry:
    built_at: float
    rows: list[dict]
    size: int = 0


_entries: "OrderedDict[tuple, _Entry]" = OrderedDict()   # least recently read first
_bytes = 0
_specs: "OrderedDict[tuple, _Spec]" = OrderedDict()   # every board asked for, least recently read first
_last_read: dict[tuple, float] = {}
_locks: dict[tuple, asyncio.Lock] = {}
_restored: set[str] = set()   # clubs whose remembered boards have been read back from disk this process
_families: dict[tuple, float] = {}   # (club, scope, filters) -> when its sub-groups were last registered
_refreshing: set[tuple] = set()
_warming: set[str] = set()
_org_rebuilding: set[str] = set()
_org_rerun: set[str] = set()
_tasks: set[asyncio.Task] = set()   # a task nobody holds can be collected mid-run
_slot = asyncio.Semaphore(1)        # background builds take one turn at a time, across all clubs


# ── what may be kept ────────────────────────────────────────────────────────────────────────────

def _is_uuid(v) -> bool:
    try:
        uuid.UUID(str(v))
        return True
    except (ValueError, TypeError, AttributeError):
        return False


def cacheable(kind: str, *, season_id=None, grade_id=None, grade_name=None, sort_by=None, limit,
              finals_only=None, captain_only=None, gender=None, overseas=None,
              min_runs=0, min_overs=0, min_wickets=0) -> bool:
    """May this request be kept? Anything else is built the ordinary way."""
    if TTL_SECONDS <= 0 or kind not in KINDS:
        return False
    if kind in SORT_OK and (sort_by or DEFAULT_SORT[kind]) not in SORT_OK[kind]:
        return False
    if not isinstance(limit, int) or not 0 < limit <= LIMIT_CAP[kind]:
        return False
    for v in (season_id, grade_id):
        if v is not None and not _is_uuid(v):
            return False
    for v in (grade_name, gender, overseas):
        if v is not None and (not isinstance(v, str) or len(v) > 80):
            return False
    for v in (min_runs, min_overs, min_wickets):
        if not isinstance(v, int) or isinstance(v, bool) or not 0 <= v <= 1_000_000:
            return False
    return True


def _make_args(kind: str, *, limit, min_rate=None, season_id=None, grade_id=None, grade_name=None, sort_by=None,
               min_runs=0, min_overs=0, min_wickets=0, finals_only=None, captain_only=None, gender=None,
               overseas=None) -> dict:
    a = {"season_id": None if season_id is None else str(season_id), "grade_name": grade_name,
         "finals_only": finals_only, "captain_only": captain_only, "gender": gender, "overseas": overseas,
         "limit": int(limit)}
    if kind in SORT_OK:
        a["grade_id"] = None if grade_id is None else str(grade_id)
        a["sort_by"] = sort_by or DEFAULT_SORT[kind]
    if kind == "batting":
        a["min_runs"] = int(min_runs)
        a["min_rate"] = min_rate
    elif kind == "bowling":
        a["min_overs"] = int(min_overs)
        a["min_wickets"] = int(min_wickets)
        a["min_rate"] = min_rate
    return a


def _is_home(spec: _Spec) -> bool:
    """The home page's own board: batting or bowling, default order, no filter, a handful of rows."""
    a = spec.args
    return (spec.kind in ("batting", "bowling") and a.get("sort_by") == DEFAULT_SORT[spec.kind]
            and a["limit"] <= MAX_LIMIT and a["season_id"] is None and a.get("grade_id") is None
            and a["grade_name"] is None and a["finals_only"] is None and a["captain_only"] is None
            and a["gender"] is None and a["overseas"] is None
            and not a.get("min_runs") and not a.get("min_overs") and not a.get("min_wickets"))


def _scope_text(scope) -> str:
    from app.services.aggregations import _scope_cache_key
    return repr(_scope_cache_key(scope))


def _key(spec: _Spec) -> tuple:
    # Scalars only, so the key survives a round trip through the table's text column.
    return (spec.kind, spec.org, _scope_text(spec.scope), json.dumps(spec.args, sort_keys=True))


def _key_text(key: tuple) -> str:
    return json.dumps(list(key))


def _meta(key: tuple) -> dict:
    spec = _specs.get(key)
    return {"kind": key[0], "args": json.loads(key[3]), "params": spec.params if spec else {},
            "last_read": _last_read.get(key, 0.0)}


# ── memory and the table ────────────────────────────────────────────────────────────────────────

def _size(rows) -> int:
    try:
        return len(kept_store.encode(rows))
    except (TypeError, ValueError):
        return len(repr(rows))


def _set_entry(key: tuple, entry: "_Entry") -> None:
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
            spec = _specs.get(k)
            if k == key or (spec is not None and _is_home(spec)):
                continue            # the board just built, and the home page's two, stay
            _bytes -= _entries.pop(k).size


def _pop_entry(key: tuple) -> None:
    global _bytes
    old = _entries.pop(key, None)
    if old is not None:
        _bytes -= old.size


async def _write(key: tuple, entry: "_Entry") -> None:
    await kept_store.save(_STORE, key[1], _key_text(key), VERSION, entry.built_at, entry.rows, _meta(key))


def _store(key: tuple, rows: list[dict]) -> "_Entry":
    entry = _Entry(_clock(), rows, _size(rows))
    _set_entry(key, entry)
    kept_store.spawn(_write(key, entry))
    return entry


async def _from_store(key: tuple) -> "_Entry | None":
    """The stored board, if it is usable. Called with the board's lock held."""
    got = await kept_store.load(_STORE, _key_text(key), VERSION)
    if got is None:
        return None
    built_at, rows, _meta_unused = got
    if _clock() - built_at > PERSISTED_MAX_AGE_SECONDS:
        return None
    entry = _Entry(built_at, rows, _size(rows))
    _set_entry(key, entry)
    if _clock() - built_at > TTL_SECONDS:
        _start_refresh(key)
    return entry


def _drop(key: tuple, *, forget_stored: bool) -> None:
    _pop_entry(key); _specs.pop(key, None); _last_read.pop(key, None)
    if forget_stored:
        kept_store.spawn(kept_store.forget(_STORE, _key_text(key)))


def clear(org_id=None) -> None:
    """Forget one club's boards, or every club's, from MEMORY. The stored copies stay, which is what a restart
    does; verification and a manual reset use this."""
    global _bytes
    if org_id is None:
        _entries.clear(); _specs.clear(); _last_read.clear(); _restored.clear(); _families.clear()
        _bytes = 0
        return
    org = str(org_id)
    _restored.discard(org)
    for k in [k for k in _families if k[0] == org]:
        _families.pop(k, None)
    for k in [k for k in set(_specs) | set(_entries) if k[1] == org]:
        _pop_entry(k); _specs.pop(k, None); _last_read.pop(k, None)


def _lock(key: tuple) -> asyncio.Lock:
    return _locks.setdefault(key, asyncio.Lock())


# ── building ────────────────────────────────────────────────────────────────────────────────────

async def _compute(session, spec: _Spec, viewer=None) -> list[dict]:
    """The board exactly as its route builds it, minus the per-viewer hidden filter."""
    from app.services import aggregations as ag
    from app.services.session_safety import rollback_keeping
    if spec.scope is None:
        spec.scope = await _resolve_scope(session, spec)
    a, kind, org = spec.args, spec.kind, spec.org
    if kind == "batting":
        rows = await ag.get_batting_leaderboard_extended(
            session, org, a["season_id"], a["grade_id"], a["sort_by"], a["limit"],
            min_runs=a["min_runs"], min_rate_innings=a["min_rate"], grade_name=a["grade_name"],
            finals_only=a["finals_only"], captain_only=a["captain_only"], gender=a["gender"],
            overseas=a["overseas"], scope=spec.scope)
    elif kind == "bowling":
        rows = await ag.get_bowling_leaderboard_extended(
            session, org, a["season_id"], a["grade_id"], a["sort_by"], a["limit"],
            min_overs=a["min_overs"], min_wickets=a["min_wickets"], min_rate_spells=a["min_rate"],
            grade_name=a["grade_name"], finals_only=a["finals_only"], captain_only=a["captain_only"],
            gender=a["gender"], overseas=a["overseas"], scope=spec.scope)
    elif kind == "fielding":
        rows = await ag.get_fielding_leaderboard(
            session, org, a["season_id"], a["grade_id"], a["sort_by"], a["limit"], a["grade_name"],
            finals_only=a["finals_only"], captain_only=a["captain_only"], gender=a["gender"],
            overseas=a["overseas"], scope=spec.scope)
    else:
        fn = {"sirs_batting": ag.get_sirs_batting, "sirs_bowling_innings": ag.get_sirs_bowling_innings,
              "sirs_bowling_match": ag.get_sirs_bowling_match}[kind]
        rows = await fn(session, org, a["season_id"], a["grade_name"], a["finals_only"], a["limit"],
                        captain_only=a["captain_only"], gender=a["gender"], overseas=a["overseas"],
                        scope=spec.scope)
    if kind in LIFTED and not (a["finals_only"] or a["captain_only"] or a.get("grade_id") or a["grade_name"]):
        try:
            # The profile lift, as `leaderboard._games_like_profile` applies it (skipped for finals, captain and
            # a picked grade, where the figure means something else).
            rows = await ag.raise_board_games_to_grid(session, org, rows, a["season_id"], spec.scope)
        except Exception:
            await rollback_keeping(session, *([viewer] if viewer is not None else []))
            logger.exception("board games vs profile failed for org %s", org)
            raise Uncached(rows)
    if kind == "fielding" and a["sort_by"] == "games":
        # The limit was applied before the raise, so keep the order the figures now imply.
        rows.sort(key=lambda r: -(r.get("games") or 0))
    if not rows:
        raise Empty(rows)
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
    new = key not in _specs
    if new:
        _specs[key] = spec
    else:
        _specs.move_to_end(key)
    _last_read[key] = _clock()
    if new:   # the per-club cap is only looked at when a board is added, not on every read
        mine = [k for k in _specs if k[1] == spec.org]
        while len(mine) > MAX_KEYS_PER_ORG:
            _drop(mine.pop(0), forget_stored=True)


async def board(session, kind: str, org_id, *, scope, scope_params: dict | None = None, limit: int,
                min_rate=None, viewer=None, season_id=None, grade_id=None, grade_name=None, sort_by=None,
                min_runs=0, min_overs=0, min_wickets=0, finals_only=None, captain_only=None, gender=None,
                overseas=None) -> list[dict]:
    """The board's rows before the hidden-player filter, from the kept board where there is one.

    `scope_params` is what asked for the scope (categories, formats, competitions as given); the hidden
    grades are read off `scope`. It is stored with the board so a restart can resolve the same scope again.
    `min_rate` is the already-resolved minimum innings / spells for a rate (batting, bowling)."""
    params = dict(scope_params or {})
    params["hidden_grade_ids"] = sorted(str(g) for g in (getattr(scope, "hidden_grade_ids", None) or ()))
    args = _make_args(kind, limit=limit, min_rate=min_rate, season_id=season_id, grade_id=grade_id,
                      grade_name=grade_name, sort_by=sort_by, min_runs=min_runs, min_overs=min_overs,
                      min_wickets=min_wickets, finals_only=finals_only, captain_only=captain_only,
                      gender=gender, overseas=overseas)
    spec = _Spec(kind, str(org_id), scope, args, params)
    key = _key(spec)
    entry = _entries.get(key)
    if entry is None:
        async with _lock(key):
            entry = _entries.get(key)
            if entry is None:   # nobody built or loaded it while this read waited
                existed = key in _specs
                _remember(key, spec)   # before the load: a stale stored board is refreshed from its spec
                entry = await _from_store(key)
                if entry is None:
                    try:
                        rows = await _compute(session, spec, viewer)
                    except Empty as e:
                        if not existed:
                            _drop(key, forget_stored=False)
                        return e.rows
                    except Uncached as e:
                        if not existed:
                            _drop(key, forget_stored=False)
                        return e.rows
                    entry = _store(key, rows)
    else:
        _remember(key, spec)
        if _clock() - entry.built_at > TTL_SECONDS:
            _start_refresh(key)
    _entries.move_to_end(key)
    _ensure_family(spec)
    return copy.deepcopy(entry.rows)


async def _refresh_key(key: tuple) -> None:
    """Rebuild one board on a session of its own. Never raises: the old board stays on a failure."""
    from app.models.db import async_session_maker  # lazy: the verification suite never opens a database
    spec = _specs.get(key)
    if spec is None:
        return
    try:
        async with _lock(key):
            async with _slot:
                async with async_session_maker() as session:
                    rows = await _compute(session, spec)
                    if _scope_text(spec.scope) != key[2]:
                        # Restored from disk, and the club's grade settings have changed since: this board is
                        # not the one that was asked for. Drop it; the next read builds what it needs.
                        _drop(key, forget_stored=True)
                        return
            _store(key, rows)
        return
    except Empty:
        _drop(key, forget_stored=True)   # nothing to show any more: do not keep the old rows, nor rebuild it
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


# ── the sub-groups of a request ─────────────────────────────────────────────────────────────────

def _page_shaped(spec: _Spec) -> bool:
    a = spec.args
    if spec.kind in SORT_OK:
        return a["limit"] == PAGE_LIMIT and a.get("grade_id") is None
    return a["limit"] == SIRS_PAGE_LIMIT


def _family_sig(spec: _Spec) -> tuple:
    a = spec.args
    filters = {k: a[k] for k in ("season_id", "grade_name", "finals_only", "captain_only", "gender", "overseas")}
    return (spec.org, _scope_text(spec.scope), json.dumps(filters, sort_keys=True))


def _family_args(spec: _Spec) -> list[tuple[str, dict]]:
    """`(kind, args)` for every sub-group of every board under this request's filters, with the minimums the
    Leaderboard page sends for that sort. The rate minimums are left for `_warm_family` to resolve."""
    a = spec.args
    base = dict(season_id=a["season_id"], grade_name=a["grade_name"], finals_only=a["finals_only"],
                captain_only=a["captain_only"], gender=a["gender"], overseas=a["overseas"])
    out = []
    for sort in SORTS["batting"]:
        mr = (a.get("min_runs") if spec.kind == "batting" and a["sort_by"] == "average" else PAGE_MIN_RUNS) \
            if sort == "average" else 0
        out.append(("batting", dict(base, limit=PAGE_LIMIT, sort_by=sort, min_runs=mr, min_rate=None)))
    for sort in SORTS["bowling"]:
        mo = (a.get("min_overs") if spec.kind == "bowling" and a["sort_by"] == "economy" else PAGE_MIN_OVERS) \
            if sort == "economy" else 0
        mw = (a.get("min_wickets") if spec.kind == "bowling" and a["sort_by"] == "average" else PAGE_MIN_WICKETS) \
            if sort == "average" else 0
        out.append(("bowling", dict(base, limit=PAGE_LIMIT, sort_by=sort, min_overs=mo, min_wickets=mw,
                                    min_rate=None)))
    for sort in SORTS["fielding"]:
        out.append(("fielding", dict(base, limit=PAGE_LIMIT, sort_by=sort)))
    for kind in SIRS_KINDS:
        out.append((kind, dict(base, limit=SIRS_PAGE_LIMIT)))
    for kind, args in out:
        if kind in SORT_OK:
            args["grade_id"] = None
    return out


def _ensure_family(spec: _Spec) -> None:
    """The first time a Leaderboard-page-shaped request is read (and once an hour after), register every other
    sub-group under the same filters and build the missing ones behind the read."""
    if not PREWARM_PAGES or TTL_SECONDS <= 0 or not _page_shaped(spec):
        return
    sig = _family_sig(spec)
    now = _clock()
    if now - _families.get(sig, -1e12) < FAMILY_REFRESH_SECONDS or spec.org in _warming:
        return
    _families[sig] = now
    _warming.add(spec.org)
    if not _spawn(_warm_family(spec)):
        _warming.discard(spec.org)
        _families.pop(sig, None)


async def _warm_family(spec: _Spec) -> None:
    from app.models.db import async_session_maker  # lazy: the verification suite never opens a database
    from app.services import stats_display
    try:
        wanted: list[tuple] = []
        async with async_session_maker() as session:
            for kind, args in _family_args(spec):
                if kind == "batting":
                    args["min_rate"] = await stats_display.resolve_min_rate_innings(
                        session, spec.org, None, ranked_on_rate=args["sort_by"] == "strike_rate")
                elif kind == "bowling":
                    args["min_rate"] = await stats_display.resolve_min_rate_spells(
                        session, spec.org, None, ranked_on_rate=args["sort_by"] == "economy")
                sib = _Spec(kind, spec.org, spec.scope, args, spec.params)
                key = _key(sib)
                if key in _specs:
                    _last_read[key] = _clock()      # touched: a club's boards stay known while its page is read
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
        logger.exception("leaderboard cache: could not warm the sub-groups for org %s", spec.org)
    finally:
        _warming.discard(spec.org)


# ── after a restart, and after a sync ───────────────────────────────────────────────────────────

async def _restore_specs(org: str) -> None:
    """After a restart, remember again which boards this club had been asked for, from the table."""
    if org in _restored:
        return
    _restored.add(org)
    for cache_key, meta in await kept_store.load_meta(_STORE, org, VERSION):
        try:
            key = tuple(json.loads(cache_key))
            if len(key) != 4 or key[1] != org or key[0] not in KINDS:
                continue
            if key not in _specs:
                if len([k for k in _specs if k[1] == org]) >= MAX_KEYS_PER_ORG:
                    break
                _specs[key] = _Spec(key[0], org, None, json.loads(key[3]), meta.get("params") or {})
                _last_read[key] = float(meta.get("last_read") or 0.0)
        except (ValueError, TypeError):
            logger.exception("leaderboard cache: ignoring an unreadable stored board for org %s", org)


async def _rebuild_org(org: str) -> None:
    try:
        await _restore_specs(org)
        now = _clock()
        mine = [k for k in _specs if k[1] == org]
        for key in mine:
            if now - _last_read.get(key, 0.0) > KNOWN_FOR_SECONDS:
                _drop(key, forget_stored=True)
        # The home page's boards first: the player pages are worked out from them.
        todo = [k for k in mine if k in _specs]
        todo.sort(key=lambda k: (not _is_home(_specs[k]), -_last_read.get(k, 0.0)))
        rebuild_progress.begin(org, "board", len(todo))
        for key in todo:
            if key in _specs:
                with rebuild_progress.unit(org, "board"):
                    await _refresh_key(key)
            rebuild_progress.tick(org, "board")
    finally:
        _org_rebuilding.discard(org)
        if org in _org_rerun:
            _org_rerun.discard(org)
            schedule_rebuild(org)


def top_player_ids(org_id, n: int) -> list[str]:
    """Player ids of the first `n` rows of every kept HOME board of this club (batting and bowling, every scope a
    viewer's club hides differently), in first-seen order. [] when the club has no such board in memory."""
    org = str(org_id)
    seen: dict[str, None] = {}
    for key, entry in list(_entries.items()):
        if key[1] != org:
            continue
        spec = _specs.get(key)
        if spec is None or not _is_home(spec):
            continue
        for row in entry.rows[:n]:
            if row.get("player_id"):
                seen.setdefault(str(row["player_id"]), None)
    return list(seen)


async def wait_idle(org_id, timeout: float = 900.0) -> None:
    """Return once no rebuild or warming of this club's boards is running or queued (or after `timeout`).
    Never raises."""
    org = str(org_id)
    waited = 0.0
    while ((org in _org_rebuilding or org in _org_rerun or org in _warming
            or any(k[1] == org for k in _refreshing)) and waited < timeout):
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


__all__ = ["board", "cacheable", "schedule_rebuild", "top_player_ids", "wait_idle", "clear", "Uncached", "Empty",
           "TTL_SECONDS", "MAX_LIMIT", "KINDS"]
