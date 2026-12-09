"""The player page's data, kept for the players a club's home page sends visitors to.

A club's home page lists five top batters, five top bowlers and the players closest to a milestone, and almost
every click goes to one of those players. Opening a player fires about twenty requests and the heavy ones
(`/stats`, `/seasons`, `/rankings`, `/team-breakdown`) cost one to three seconds each at a club with a long
history. The answers only move when the club's records do, so they are kept here:

  * ONLY THE WARM SET. A club's warm set is the first rows of its kept home boards (`leaderboard_cache`) and of
    its kept milestone list (`milestone_cache`). Any other player is served exactly as before.
  * ONLY ANONYMOUS READS. A request with a signed-in user is never served from, or stored in, the cache: a club
    admin sees more than the public does. The router's own gate (`_gate_junior_hidden_player`) runs BEFORE the
    cache on every request, so a player who has since been hidden, removed or hidden by the club's junior rules
    reads as absent at once, whatever is kept. What this viewer's club hides is part of the key.
  * ONLY 200s, ONLY JSON, ONLY THE ROUTES IN `KEPT_TEMPLATES`. Stored bodies are the route's own output before
    the site-wide privacy scrub, which still runs on every response, kept or not.
  * BUILT AFTER EVERY SYNC. `sync.py` calls `schedule_rebuild` once the home lists have been rebuilt: it works out
    the warm set, then asks the player routes for each warm player's pages, one at a time and paced, on a
    private copy of the players router with no cookies. The pages asked for are the bare defaults plus every
    (route, query) a visitor has actually opened for that player (`MAX_RECIPES_PER_PLAYER` of them), because the
    page's query strings depend on its filters. Only a club whose home boards are being kept is rebuilt.
  * A READER NEVER WAITS ONCE THERE IS A PAGE. Past `TTL_SECONDS` the kept page is still returned at once and one
    background refresh starts. Hand edits (a typed game, an adjustment, a club setting) therefore show within one
    TTL plus one load, as in the other kept lists; a sync shows at once.
  * KEPT ACROSS RESTARTS in table `kept_player_pages` (zlib-compressed bodies) and `kept_stats_cache` (the warm
    set and recipes). Memory is a size-bounded accelerator over it. A stored page older than
    `PERSISTED_MAX_AGE_SECONDS` is never served.

Nothing here raises into a request: a failure to read, store or refresh behaves as if there were no cache.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import secrets
import time
import uuid
import zlib
from collections import OrderedDict
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlencode

from fastapi import Request, Response
from fastapi.routing import APIRoute

from app.services import kept_store, leaderboard_cache, milestone_cache

from app.services import rebuild_progress  # noqa: E402

logger = logging.getLogger(__name__)

# Seconds before a kept page is refreshed behind the next read. 0 or less switches the cache off.
TTL_SECONDS = float(os.environ.get("BETTERSTATS_PLAYER_PAGE_CACHE_TTL", "300"))
# 0 skips asking for the pages ahead of time after a sync; visitors still fill and refresh what they open.
PREWARM = os.environ.get("BETTERSTATS_PLAYER_PAGE_PREWARM", "1") not in ("0", "false", "no")
RETRY_AFTER_SECONDS = 30.0

VERSION = 1                                  # bump when the shape of a kept response changes (stats guide rule 17)
PERSISTED_MAX_AGE_SECONDS = 24 * 3600        # a kept page older than this is never served
WARM_PER_BOARD = 5                           # the home page shows five of each board
WARM_MILESTONES = 6                          # the dashboard shows five; one spare for a hidden player
MAX_WARM_PER_ORG = 30
MAX_RECIPES_PER_PLAYER = 40
MAX_QUERY_CHARS = 400
MAX_BODY_BYTES = 1_500_000
MAX_MEMORY_BYTES = 96 * 1024 * 1024
REBUILD_PACE_SECONDS = 0.05                  # between two player-page requests of a rebuild
REBUILD_MAX_REQUESTS = 800                   # per club per rebuild
WARM_RECHECK_SECONDS = 300.0                 # how often a process re-reads a club's warm set from the table

_STORE = "player_warm"
REFRESH_HEADER = "x-kept-refresh"
_REFRESH_TOKEN = secrets.token_hex(16)       # only this process's own requests carry it

_clock = time.time  # wall clock: a stored page's age must survive a restart; replaced by the suite

# The public-profile routes under /players/{id}. The path is the route template without the router prefix.
KEPT_TEMPLATES = frozenset("/{player_id}" + s for s in (
    "", "/stats", "/seasons", "/rankings", "/team-breakdown", "/competitions", "/formats", "/activity",
    "/captain-stats", "/teammates", "/fielding-dismissals", "/by-position", "/dismissals", "/by-venue",
    "/bowling-by-batter-position", "/partnerships", "/by-grade", "/bowling-by-grade", "/bowling-dismissals",
    "/milestones", "/upcoming-milestones", "/by-opposition",
))
# Asked for after every sync whether or not a visitor has opened them: the page's own first load.
SEED_TEMPLATES = tuple(sorted(KEPT_TEMPLATES, key=lambda t: (t != "/{player_id}", t)))
# Query parameters the player routes read. A request carrying anything else is not kept, so a stranger cannot
# fill the table with made-up keys.
ALLOWED_PARAMS = frozenset({
    "season_id", "grade_id", "last_n_games", "start_date", "end_date", "categories", "formats", "competitions",
    "grades",
})


@dataclass
class _Page:
    built_at: float
    media_type: str
    body: bytes


class KeptPage(Exception):
    """Raised by the router's cache dependency to answer a request from a kept page (see `exception_handler`)."""
    def __init__(self, page: _Page):
        super().__init__("kept player page")
        self.page = page


async def exception_handler(request, exc: KeptPage) -> Response:
    return Response(content=exc.page.body, media_type=exc.page.media_type, headers={"X-Kept-Page": "hit"})


_pages: "OrderedDict[tuple, _Page]" = OrderedDict()
_bytes = 0
_warm: dict[str, "_Warm"] = {}
_refreshing: set[tuple] = set()
_rebuilding: set[str] = set()
_rerun: set[str] = set()
_tasks: set[asyncio.Task] = set()      # a task nobody holds can be collected mid-run
_gate = asyncio.Lock()                 # one club's rebuild at a time, so a busy sync window does not pile up
_app_factory = None                    # the suite replaces this with a fake players app


@dataclass
class _Warm:
    ids: frozenset
    recipes: dict            # player id -> {(template, query): None}, insertion ordered
    checked_at: float


def clear(org_id=None) -> None:
    """Forget one club's, or every club's, kept pages and warm set from MEMORY. The stored copies stay, which is
    what a restart does."""
    global _bytes
    if org_id is None:
        _pages.clear()
        _warm.clear()
        _bytes = 0
        return
    org = str(org_id)
    for key in [k for k in _pages if k[0] == org]:
        _bytes -= len(_pages.pop(key).body)
    _warm.pop(org, None)


# ── keys ────────────────────────────────────────────────────────────────────────────────────────

def canonical_query(raw: str) -> str | None:
    """The query in a fixed order (by name, repeats keep their order), or None when it carries a parameter the
    routes do not read or is too long to keep."""
    if len(raw) > MAX_QUERY_CHARS:
        return None
    pairs = parse_qsl(raw, keep_blank_values=True)
    if any(k not in ALLOWED_PARAMS for k, _ in pairs):
        return None
    return urlencode(sorted(pairs, key=lambda kv: kv[0]))


def _hash(key: tuple) -> str:
    return hashlib.sha256("\x1f".join(key).encode()).hexdigest()


def _template(request: Request) -> str:
    route = request.scope.get("route")
    path = getattr(route, "path", "") or ""
    return path[len("/players"):] if path.startswith("/players") else path


def _is_refresh(request: Request) -> bool:
    return secrets.compare_digest(request.headers.get(REFRESH_HEADER, ""), _REFRESH_TOKEN)


# ── memory ──────────────────────────────────────────────────────────────────────────────────────

def _put(key: tuple, page: _Page) -> None:
    global _bytes
    old = _pages.get(key)
    if old is not None:
        if old.built_at > page.built_at:      # a slower, older build never replaces a newer page
            return
        _bytes -= len(old.body)
    _pages[key] = page
    _pages.move_to_end(key)
    _bytes += len(page.body)
    while _bytes > MAX_MEMORY_BYTES and len(_pages) > 1:
        _, dropped = _pages.popitem(last=False)
        _bytes -= len(dropped.body)


async def _lookup(key: tuple) -> _Page | None:
    page = _pages.get(key)
    if page is None:
        got = await kept_store.load_page(_hash(key), VERSION)
        if got is not None:
            built_at, media_type, blob = got
            try:
                _put(key, _Page(built_at, media_type, zlib.decompress(blob)))
            except zlib.error:
                logger.warning("kept player page: damaged body for %s", key[2])
            page = _pages.get(key)
    if page is None:
        return None
    if _clock() - page.built_at > PERSISTED_MAX_AGE_SECONDS:
        return None
    _pages.move_to_end(key)
    return page


async def _write_page(key: tuple, page: _Page) -> None:
    org, pid, template, query, hidden = key
    await kept_store.save_page(_hash(key), org, pid, template, query, hidden, VERSION, page.built_at,
                               page.media_type, zlib.compress(page.body, 6))


# ── the warm set and the queries a club's visitors have opened ──────────────────────────────────

async def _load_warm(org: str) -> _Warm:
    got = await kept_store.load(_STORE, org, VERSION)
    ids: frozenset = frozenset()
    recipes: dict = {}
    if got is not None:
        _built, payload, meta = got
        ids = frozenset(str(p) for p in payload)
        for pid, pairs in ((meta or {}).get("recipes") or {}).items():
            recipes[pid] = {(t, q): None for t, q in pairs}
    return _Warm(ids, recipes, _clock())


async def _warm_for(org: str) -> _Warm:
    cur = _warm.get(org)
    if cur is None or _clock() - cur.checked_at > WARM_RECHECK_SECONDS:
        fresh = await _load_warm(org)
        if cur is not None:   # keep what this process knows that the table does not (yet)
            for pid, pairs in cur.recipes.items():
                fresh.recipes.setdefault(pid, {}).update(pairs)
            if not fresh.ids:
                fresh = _Warm(cur.ids, fresh.recipes, fresh.checked_at)
        _warm[org] = cur = fresh
    return cur


async def _save_warm(org: str) -> None:
    w = _warm.get(org)
    if w is None:
        return
    meta = {"recipes": {pid: [[t, q] for (t, q) in pairs] for pid, pairs in w.recipes.items() if pairs}}
    await kept_store.save(_STORE, org, org, VERSION, _clock(), sorted(w.ids), meta)


def _allowed(w: _Warm, pid: str, template: str, query: str) -> bool:
    """May this response be stored? A bare default always; anything else only as a recorded query, and a new
    one is recorded only while the player has room."""
    if query == "":
        return True
    pairs = w.recipes.setdefault(pid, {})
    if (template, query) in pairs:
        return True
    if len(pairs) >= MAX_RECIPES_PER_PLAYER:
        return False
    pairs[(template, query)] = None
    return True


# ── the request path ────────────────────────────────────────────────────────────────────────────

async def serve(request: Request, viewer) -> None:
    """The router's cache dependency, run after its gate. Raises `KeptPage` to answer from a kept page; returns
    otherwise, having marked the request so its answer is stored if it is the kind that is kept."""
    try:
        if TTL_SECONDS <= 0 or request.method != "GET":
            return
        refresh = _is_refresh(request)
        if viewer is not None and not refresh:
            return                                      # a signed-in user is never served from the cache
        template = _template(request)
        org = getattr(request.state, "player_org", None)
        if template not in KEPT_TEMPLATES or org is None:
            return
        pid = str(uuid.UUID(str(request.path_params["player_id"])))
        org = str(org)
        query = canonical_query(request.url.query)
        if query is None:
            return
        warm = await _warm_for(org)
        if pid not in warm.ids:
            return
        key = (org, pid, template, query, str(getattr(request.state, "player_hidden", "")))
        request.state.kept_key = key
        request.state.kept_started = _clock()
        if refresh:
            return
        page = await _lookup(key)
    except Exception:
        logger.exception("player page cache: could not look up %s", request.url.path)
        return
    if page is None:
        return
    if _clock() - page.built_at > TTL_SECONDS:
        _start_refresh(key)
    raise KeptPage(page)


def remember(key: tuple, started: float, response) -> bool:
    """Keep a response the route has just produced. Only a 200 JSON body, and only a response the club's
    visitors are allowed to fill (`_allowed`)."""
    body = getattr(response, "body", None)
    media = (getattr(response, "media_type", None) or "")
    if response.status_code != 200 or not body or len(body) > MAX_BODY_BYTES or not media.startswith("application/json"):
        return False
    org, pid, template, query, _hidden = key
    warm = _warm.get(org)
    if warm is None or pid not in warm.ids:
        return False
    before = len(warm.recipes.get(pid, ()))
    if not _allowed(warm, pid, template, query):
        return False
    page = _Page(started, media, bytes(body))
    _put(key, page)
    kept_store.spawn(_write_page(key, page))
    if len(warm.recipes.get(pid, ())) != before:
        kept_store.spawn(_save_warm(org))
    return True


class KeptPlayerRoute(APIRoute):
    """Stores the answer of a kept route after the route has produced it."""
    def get_route_handler(self):
        original = super().get_route_handler()

        async def handler(request: Request):
            response = await original(request)
            key = getattr(request.state, "kept_key", None)
            if key is not None:
                try:
                    remember(key, request.state.kept_started, response)
                except Exception:
                    logger.exception("player page cache: could not keep %s", request.url.path)
            return response
        return handler


# ── asking the routes ───────────────────────────────────────────────────────────────────────────

_client = None


def _internal_client():
    """An in-process client for a private copy of the players router: no cookies, none of the site's
    middleware (so nothing is counted as a visit), and the refresh header the router's dependency honours."""
    global _client
    if _client is None:
        import httpx
        if _app_factory is not None:
            app = _app_factory()
        else:
            from fastapi import FastAPI
            from app.routers import players   # lazy: that module imports this one
            app = FastAPI()
            app.include_router(players.router)
        _client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
            base_url="http://kept.internal", timeout=120.0, headers={REFRESH_HEADER: _REFRESH_TOKEN})
    return _client


def reset_client() -> None:
    global _client
    _client = None


async def _fetch(pid: str, template: str, query: str) -> int:
    path = "/players" + template.replace("{player_id}", pid)
    resp = await _internal_client().get(path + (f"?{query}" if query else ""))
    return resp.status_code


async def _refresh_one(key: tuple) -> None:
    org, pid, template, query, _hidden = key
    try:
        await _fetch(pid, template, query)
    except Exception:
        logger.exception("player page cache: refresh failed for %s", template)
    finally:
        # Whatever happened, the old page is not retried for a while if it is still the old one.
        page = _pages.get(key)
        if page is not None and _clock() - page.built_at > TTL_SECONDS:
            page.built_at = _clock() - max(TTL_SECONDS - RETRY_AFTER_SECONDS, 0.0)
        _refreshing.discard(key)


def _start_refresh(key: tuple) -> bool:
    if key in _refreshing:
        return False
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return False
    _refreshing.add(key)
    task = loop.create_task(_refresh_one(key))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return True


# ── the rebuild after a sync ────────────────────────────────────────────────────────────────────

def warm_ids_now(org: str) -> list[str]:
    """The club's warm set as the kept home lists stand now. Empty when the club's home boards are not being
    kept, which is what marks a club nobody has opened lately."""
    boards = leaderboard_cache.top_player_ids(org, WARM_PER_BOARD)
    if not boards:
        return []
    ids = list(dict.fromkeys(boards + milestone_cache.top_player_ids(org, WARM_MILESTONES)))
    return ids[:MAX_WARM_PER_ORG]


async def _rebuild_org(org: str) -> int:
    """Work out the warm set and ask for its pages. Returns how many pages were asked for."""
    global _bytes
    asked = 0
    # Wait for the home lists OUTSIDE the gate: their rebuild can take minutes now, and holding the gate would
    # hold up every other club's player pages behind it.
    await milestone_cache.wait_idle(org)
    await leaderboard_cache.wait_idle(org)
    async with _gate:
        ids = warm_ids_now(org)
        if not ids:
            return 0
        current = await _warm_for(org)
        _warm[org] = warm = _Warm(frozenset(ids), current.recipes, _clock())
        for key in [k for k in _pages if k[0] == org and k[1] not in warm.ids]:
            _bytes -= len(_pages.pop(key).body)
        for pid in [p for p in warm.recipes if p not in warm.ids]:
            del warm.recipes[pid]
        await _save_warm(org)
        await kept_store.prune_pages(org, sorted(warm.ids))
        if not PREWARM:
            return 0
        rebuild_progress.begin(org, "players", min(
            sum(len(SEED_TEMPLATES) + len(warm.recipes.get(pid, ())) for pid in ids), REBUILD_MAX_REQUESTS))
        for pid in ids:
            wanted = [(t, "") for t in SEED_TEMPLATES] + list(warm.recipes.get(pid, ()))
            dead = []
            for template, query in wanted:
                if TTL_SECONDS <= 0 or asked >= REBUILD_MAX_REQUESTS:
                    return asked
                try:
                    status = await _fetch(pid, template, query)
                except Exception:
                    logger.exception("player page cache: could not ask for %s", template)
                    status = 0
                asked += 1
                rebuild_progress.tick(org, "players")
                if status == 404:
                    break          # a hidden or removed player: the rest would 404 too
                if query and status != 200 and status != 0:
                    dead.append((template, query))   # a recipe that no longer answers is not asked again
                await asyncio.sleep(REBUILD_PACE_SECONDS)
            for pair in dead:
                warm.recipes.get(pid, {}).pop(pair, None)
            if dead:
                await _save_warm(org)
        logger.info("player page cache: rebuilt %d pages for %d players of org %s", asked, len(ids), org)
    return asked


async def _run_rebuild(org: str) -> None:
    try:
        await _rebuild_org(org)
    except Exception:
        logger.exception("player page cache: rebuild failed for org %s", org)
    finally:
        _rebuilding.discard(org)
        if org in _rerun:
            _rerun.discard(org)
            schedule_rebuild(org)


async def wait_idle(org_id, timeout: float = 1800.0) -> None:
    """Return once no rebuild of this club's player pages is running or queued (or after `timeout`).
    Never raises."""
    org = str(org_id)
    waited = 0.0
    while (org in _rebuilding or org in _rerun) and waited < timeout:
        await asyncio.sleep(0.2)
        waited += 0.2


def schedule_rebuild(org_id) -> bool:
    """Rebuild a club's kept player pages in the background. Called when a sync has finished, after the home
    lists' own rebuilds are started (this waits for them). A sync that ends while a rebuild runs queues one
    more. Never raises."""
    if TTL_SECONDS <= 0:
        return False
    try:
        org = str(org_id)
        if org in _rebuilding:
            _rerun.add(org)
            return False
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return False
        _rebuilding.add(org)
        task = loop.create_task(_run_rebuild(org))
        _tasks.add(task)
        task.add_done_callback(_tasks.discard)
        return True
    except Exception:
        logger.exception("player page cache: could not schedule a rebuild for org %s", org_id)
        return False


__all__ = ["KeptPage", "KeptPlayerRoute", "exception_handler", "serve", "schedule_rebuild", "wait_idle", "clear",
           "canonical_query", "TTL_SECONDS", "KEPT_TEMPLATES"]
