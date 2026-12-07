"""One switch for everything a club's public pages keep: build it all, and build it all again when the data moves.

The public pages keep five kinds of answer (`milestone_cache`, `leaderboard_cache`, `records_cache`,
`statlab_cache` and `player_page_cache`). Each rebuilds what visitors have already asked for, but a visitor has to
ask first, and on a club nobody has opened yet that first visitor waits for all of it. This module closes the gap:

  * PRIMED FOR A NEW CLUB. When a club's first full sync lands (self-serve trial registration and a Super Admin
    creating a club both go through `sync_organisation`), `schedule` runs the job below, so the answers are ready
    before the first visitor. The job does not guess at what a page will ask for: it asks the way a visitor does
    (`_ensure_defaults`, a private in-process copy of the routers with no cookies, so the answers are the ones an
    anonymous visitor gets and the keys are the ones a real read looks up).
  * REBUILT WHENEVER THE DATA MOVES. A sync, a typed game, an adjustment, a scorecard, CSV, scorebook or
    CricketStatz import (and the undo of one) call `schedule`. A burst of edits is folded into one run
    (`DEBOUNCE_SECONDS`, never longer than `MAX_WAIT_SECONDS` from the first edit), and an edit that arrives while
    a run is going queues exactly one more run, because that run may predate it.
  * REBUILT BY HAND. The club admin's "Rebuild public pages" button (`routers/club_admin.py`) calls `schedule`
    with no delay. `reset=True` (Super Admin only) forgets the club's kept answers first.

THE JOB (`_job`), in this order:
  1. every answer a visitor has asked for in the last week is rebuilt in place (each cache's own
     `schedule_rebuild`): readers keep getting the old answer until the new one lands;
  2. the default pages are asked for, so a club that nobody has opened (or that has not been opened since this
     feature) gets them built; where step 1 already rebuilt one, the ask is a kept read;
  3. the pages of the players the home page sends visitors to are rebuilt (`player_page_cache`), which works the
     warm set out from the kept home lists, so it comes last.

A HARD REFRESH HOLDS THE CLUB (`hold` / `release`). It runs an ANALYZE after the sync's own trigger has fired,
and the rebuild should plan on those statistics, so the club's triggers are held until it lets go and then run
once. `routers/organisations._sync_safe` does not hold: it groups the grades into competitions and re-derives
the match pairing after the sync, but a club's first sync must not wait on the yearbooks it also generates, so
it schedules a second run (`post_sync`) only if either step changed something.

Nothing here raises into the caller: `schedule`, `hold` and `release` swallow and log. A step of the job that
fails is logged and counted, and the job carries on.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from dataclasses import dataclass, field
from urllib.parse import urlencode

from fastapi import Depends, Request   # module level: `from __future__ import annotations` makes `request: Request`
#                                        a string FastAPI resolves in THIS module's globals, not a function's locals

from app.services import rebuild_progress  # noqa: E402

logger = logging.getLogger(__name__)

ENABLED = os.environ.get("BETTERSTATS_PUBLIC_CACHE_PRIME", "1") not in ("0", "false", "no")
# How long a burst of edits is allowed to keep growing before the run starts, and the longest it may be put off.
DEBOUNCE_SECONDS = float(os.environ.get("BETTERSTATS_PUBLIC_CACHE_DEBOUNCE", "20"))
MAX_WAIT_SECONDS = float(os.environ.get("BETTERSTATS_PUBLIC_CACHE_MAX_WAIT", "300"))
# Reasons that run at once: the data is final (a sync, a new club) or a person is waiting on it (the button).
IMMEDIATE_REASONS = frozenset({"sync", "post_sync", "new_club", "manual", "rerun"})
HOLD_MAX_SECONDS = 4 * 3600          # a hold older than this is ignored, so a crashed sync cannot freeze a club
MAX_REPORTS = 30                     # saved StatLab reports primed per club, most viewed first
REQUEST_TIMEOUT_SECONDS = 900.0      # the first build of a heavy page on a big club
MAX_REASONS = 20

_clock = time.monotonic     # replaced by the suite


@dataclass
class _Org:
    timer: "asyncio.Task | None" = None
    first_at: float | None = None      # when the oldest trigger of the pending window arrived
    due_at: float = 0.0
    reasons: list = field(default_factory=list)
    running: bool = False
    rerun: bool = False                # a trigger arrived while a run was going
    reset: bool = False                # the next run forgets the club's kept answers first
    held_since: float | None = None
    held_dirty: bool = False           # a trigger arrived while the club was held
    last: dict = field(default_factory=dict)
    step: dict | None = None           # what the running job is on now: {label, index, of, started}


_orgs: dict[str, _Org] = {}
_tasks: set[asyncio.Task] = set()
_client = None
_app_factory = None                    # replaced by the suite: a callable returning the ASGI app the job asks


def _state(org: str) -> _Org:
    return _orgs.setdefault(org, _Org())


def _caches():
    from app.services import leaderboard_cache, milestone_cache, player_page_cache, records_cache, statlab_cache
    return milestone_cache, leaderboard_cache, records_cache, statlab_cache, player_page_cache


# ── triggers ────────────────────────────────────────────────────────────────────────────────────

def schedule(org_id, reason: str = "data", *, delay: float | None = None, reset: bool = False) -> bool:
    """Ask for the club's public answers to be rebuilt. Returns True when a run is now pending, running or queued.

    `delay` seconds (default: none for a sync, a new club and the button, `DEBOUNCE_SECONDS` for an edit) before
    the run starts, restarted by each further trigger but never past `MAX_WAIT_SECONDS` from the first. Never
    raises. Called with no event loop (a script) it does nothing and returns False. `reset` makes the run forget
    the club's kept answers first (the Super Admin's reset); it is remembered until a run takes it."""
    if not ENABLED:
        return False
    try:
        org = str(org_id)
        st = _state(org)
        if reset:
            st.reset = True
        if len(st.reasons) < MAX_REASONS:
            st.reasons.append(reason)
        now = _clock()
        if st.held_since is not None and now - st.held_since < HOLD_MAX_SECONDS:
            st.held_dirty = True           # the sync that holds this club asks again when it lets go
            return True
        if st.running:
            st.rerun = True
            return True
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return False
        if delay is None:
            delay = 0.0 if reason in IMMEDIATE_REASONS else DEBOUNCE_SECONDS
        if st.first_at is None:
            st.first_at = now
        if st.timer is not None and not st.timer.done():
            # A pending run: an immediate trigger pulls it forward, a later edit pushes it back (trailing edge).
            due = now if delay <= 0 else max(st.due_at, now + delay)
        else:
            due = now + delay
        st.due_at = min(due, st.first_at + MAX_WAIT_SECONDS)
        if st.timer is None or st.timer.done():
            st.timer = _spawn(_wait_then_run(org))
            if st.timer is None:
                st.first_at = None
                return False
        return True
    except Exception:
        logger.exception("public cache: could not schedule a rebuild for org %s", org_id)
        return False


def hold(org_id) -> None:
    """Hold the club's triggers until `release` (a sync is running and will do more work after its own trigger)."""
    try:
        _state(str(org_id)).held_since = _clock()
    except Exception:
        logger.exception("public cache: could not hold org %s", org_id)


def release(org_id, reason: str = "sync") -> None:
    """Let go of a held club. Runs the job once if anything asked for it while it was held."""
    try:
        st = _state(str(org_id))
        st.held_since = None
        if st.held_dirty:
            st.held_dirty = False
            schedule(org_id, reason, delay=0.0)
    except Exception:
        logger.exception("public cache: could not release org %s", org_id)


def _spawn(coro) -> "asyncio.Task | None":
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        coro.close()
        return None
    task = loop.create_task(coro)
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return task


async def _wait_then_run(org: str) -> None:
    st = _state(org)
    try:
        while True:
            wait = st.due_at - _clock()
            if wait <= 0:
                break
            await asyncio.sleep(min(wait, 0.25))
        reasons, st.reasons = st.reasons, []
        reset, st.reset = st.reset, False
        st.first_at = None
        st.timer = None
        st.running = True
    except asyncio.CancelledError:
        st.timer = None
        raise
    try:
        await _job(org, reasons, reset=reset)
    except Exception:
        logger.exception("public cache: run failed for org %s", org)
    finally:
        st.running = False
        if st.rerun:
            st.rerun = False
            schedule(org, "rerun", delay=0.0)


async def wait_idle(org_id, timeout: float = 3600.0) -> None:
    """Return once the club has no run pending, running or queued (or after `timeout`). Never raises."""
    st = _state(str(org_id))
    waited = 0.0
    while ((st.running or st.rerun or (st.timer is not None and not st.timer.done())) and waited < timeout):
        await asyncio.sleep(0.1)
        waited += 0.1


def status(org_id) -> dict:
    """What the admin screen shows: whether a run is pending or going, and how the last one ended."""
    st = _orgs.get(str(org_id))
    if st is None:
        return {"state": "idle", "last": None}
    pending = st.timer is not None and not st.timer.done()
    held = st.held_since is not None and _clock() - st.held_since < HOLD_MAX_SECONDS
    state = "running" if st.running else "waiting" if (pending or st.rerun or held) else "idle"
    return {"state": state, "queued_reasons": list(st.reasons), "last": dict(st.last) if st.last else None}


# ── many clubs, one after another (Super Admin, All Clubs) ──────────────────────────────────────

MAX_BULK_CLUBS = 1000
_bulk: dict = {"running": False, "cancel": False, "total": 0, "done": 0, "failed": 0, "current": None,
               "started_at": None, "finished_at": None, "results": []}
_bulk_task: "asyncio.Task | None" = None


def bulk_status() -> dict:
    """Where the club-by-club rebuild stands: how many are queued, done, the one being built, and how the last
    twenty ended (club id, seconds, failures)."""
    out = {k: (list(v) if isinstance(v, list) else v) for k, v in _bulk.items()}
    # Inside the club being built: which of its steps it is on and for how long, so one big club is not a
    # bar stuck at 0% (a cold build of a large club takes minutes). Absent when nothing is running.
    st = _orgs.get(str(out.get("current"))) if out.get("running") and out.get("current") else None
    step = st.step if st is not None else None
    if step:
        out["step"] = {"label": step["label"], "index": step["index"], "of": step["of"],
                       "seconds": round(max(0.0, time.monotonic() - step["started"]), 1),
                       "detail": step.get("detail")}
        out["club_seconds"] = round(max(0.0, time.monotonic() - step["club_started"]), 1)
    if st is not None:
        snap = rebuild_progress.snapshot(str(out["current"]))
        out["parts"], out["club_fraction"], out["since_progress"] = snap["parts"], snap["fraction"], snap["since_progress"]
    return out


def start_bulk(org_ids, reason: str = "manual", *, on_club=None, on_finish=None) -> bool:
    """Rebuild the public answers of many clubs, ONE CLUB AT A TIME, so a hundred clubs are a long background job
    and not a hundred builds at once. Returns False when one is already running (or there is no event loop).
    Never raises.

    `on_club(done, total, failed)` is awaited after each club and `on_finish(done, total, failed, cancelled)` once
    at the end, whatever way it ended; a scheduled run uses them to keep its row up to date. A callback that
    raises is logged and ignored."""
    global _bulk_task
    try:
        ids = list(dict.fromkeys(str(o) for o in org_ids))[:MAX_BULK_CLUBS]
        if _bulk["running"]:
            return False
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return False                   # a script, not the server: nothing to run it on
        _bulk.update(running=True, cancel=False, total=len(ids), done=0, failed=0, current=None,
                     started_at=time.time(), finished_at=None, results=[])
        _bulk_task = _spawn(_bulk_run(ids, reason, on_club, on_finish))
        if _bulk_task is None:
            _bulk["running"] = False
            return False
        return True
    except Exception:
        logger.exception("public cache: could not start a bulk rebuild")
        _bulk["running"] = False
        return False


def cancel_bulk() -> bool:
    """Stop after the club being built now. Returns True when a bulk rebuild was running."""
    if _bulk["running"]:
        _bulk["cancel"] = True
        return True
    return False


async def _call(cb, *args) -> None:
    if cb is None:
        return
    try:
        await cb(*args)
    except Exception:
        logger.exception("public cache: a bulk callback failed")


async def _bulk_run(ids: list, reason: str, on_club=None, on_finish=None) -> None:
    cancelled = False
    stopped_by_process = False
    try:
        for org in ids:
            if _bulk["cancel"]:
                cancelled = True
                break
            rebuild_progress.forget(org)       # the last run's finished parts must not show as this club's bar
            _bulk["current"] = org
            schedule(org, reason, delay=0.0)
            await wait_idle(org)
            last = _state(org).last or {}
            _bulk["results"] = (_bulk["results"] + [{"org_id": org, "seconds": last.get("seconds"),
                                                      "failures": len(last.get("failures") or [])}])[-20:]
            _bulk["done"] += 1
            if last.get("failures"):
                _bulk["failed"] += 1
            await _call(on_club, _bulk["done"], _bulk["total"], _bulk["failed"])
    except asyncio.CancelledError:
        # The process is stopping (a deploy, a restart), not the Super Admin pressing CANCEL (that sets the flag
        # above). Do NOT tell `on_finish`: the run's row must stay `running` so the next start finds it and
        # queues the clubs it had not built (public_cache_schedule.mark_interrupted).
        stopped_by_process = True
        raise
    except Exception:
        logger.exception("public cache: bulk rebuild stopped")
    finally:
        _bulk.update(running=False, current=None, finished_at=time.time())
        if not stopped_by_process:
            await _call(on_finish, _bulk["done"], _bulk["total"], _bulk["failed"], cancelled)


async def built_at_by_club(db) -> dict:
    """When each club's newest kept public answer was built (epoch seconds), for clubs that have one."""
    from sqlalchemy import text
    try:
        async with db.begin_nested():
            rows = (await db.execute(text(
                "SELECT organisation_id, MAX(built_epoch) FROM kept_stats_cache GROUP BY organisation_id"))).all()
    except Exception:
        logger.exception("public cache: could not read when clubs were last built")
        return {}
    return {r[0]: r[1] for r in rows}


async def inventory(db, org_id) -> dict:
    """What the club has kept, from the table (what survives a restart): a count per cache, the player pages, and
    when the newest answer was built."""
    from sqlalchemy import text
    org = str(org_id)
    rows = (await db.execute(text(
        "SELECT cache, COUNT(*), MAX(built_epoch) FROM kept_stats_cache "
        "WHERE organisation_id = CAST(:o AS uuid) GROUP BY cache"), {"o": org})).all()
    pages = (await db.execute(text(
        "SELECT COUNT(*), MAX(built_epoch) FROM kept_player_pages WHERE organisation_id = CAST(:o AS uuid)"),
        {"o": org})).one()
    newest = [r[2] for r in rows if r[2]] + ([pages[1]] if pages[1] else [])
    return {"kept": {r[0]: int(r[1]) for r in rows}, "player_pages": int(pages[0] or 0),
            "newest_built_epoch": max(newest) if newest else None}


def reset_for_tests() -> None:
    global _bulk_task
    if _bulk_task is not None:
        _bulk_task.cancel()
        _bulk_task = None
    _bulk.update(running=False, cancel=False, total=0, done=0, failed=0, current=None, started_at=None,
                 finished_at=None, results=[])
    for st in _orgs.values():
        if st.timer is not None:
            st.timer.cancel()
    _orgs.clear()
    reset_client()


# ── the job ─────────────────────────────────────────────────────────────────────────────────────

async def _job(org: str, reasons: list, *, reset: bool = False) -> dict:
    started = time.time()
    t0 = time.monotonic()
    result = {"reasons": list(reasons), "started_at": started, "requests": 0, "failures": [], "reset": reset}
    st = _state(org)
    st.last = {**result, "finished_at": None}
    rebuild_progress.forget(org)
    milestone, board, records, statlab, players = _caches()
    stores = (milestone, board, records, statlab)
    kinds = ("milestone", "board", "records", "statlab")
    names = ("Milestones in reach", "Leaderboard", "Records", "StatLab reports")
    total_steps = (1 if reset else 0) + len(stores) + 2
    done_steps = 0

    def mark(label: str) -> None:
        nonlocal done_steps
        done_steps += 1
        st.step = {"label": label, "index": done_steps, "of": total_steps, "started": time.monotonic(),
                   "club_started": t0}
    try:
        if reset:
            mark("Clearing the old answers")
            await _reset(org)
        rebuild_progress.begin(org, "milestone", 1)    # the milestone list is one unit; the others count their own
        for c in stores:
            c.schedule_rebuild(org)
        for c, name, kind in zip(stores, names, kinds):
            mark(f"Building {name}")
            await c.wait_idle(org)
            rebuild_progress.end(org, kind)            # a part that skipped its work must not hold the bar back
        mark("Default filter pages")
        await _ensure_defaults(org, result)
        rebuild_progress.end(org, "defaults")
        _note(org, "waiting for the background builds (the other Leaderboard boards, Records tabs) to finish")
        for c in stores:
            await c.wait_idle(org)
        mark("Player pages")
        players.schedule_rebuild(org)
        await players.wait_idle(org)
        rebuild_progress.end(org, "players")
    except Exception as e:
        logger.exception("public cache: job failed for org %s", org)
        result["failures"].append(f"job: {type(e).__name__}")
    result["seconds"] = round(time.monotonic() - t0, 1)
    result["finished_at"] = time.time()
    st.step = None
    st.last = result
    logger.info("public cache: org %s rebuilt in %.1fs (%s; %d requests, %d failed)",
                org, result["seconds"], ",".join(sorted(set(reasons))) or "-", result["requests"],
                len(result["failures"]))
    return result


async def _reset(org: str) -> None:
    """Forget the club's kept answers (memory and table), after anything in flight has finished."""
    from sqlalchemy import text
    from app.models.db import async_session_maker
    milestone, board, records, statlab, players = _caches()
    for c in (milestone, board, records, statlab, players):
        await c.wait_idle(org, timeout=300.0)
        c.clear(org)
    async with async_session_maker() as s:
        for table in ("kept_stats_cache", "kept_player_pages"):
            await s.execute(text(f"DELETE FROM {table} WHERE organisation_id = CAST(:o AS uuid)"), {"o": org})
        await s.commit()


# ── asking the way a visitor does ───────────────────────────────────────────────────────────────

def _internal_client():
    """An in-process client for a private copy of the routers the public pages read: no cookies, none of the
    site's middleware (so nothing counts as a visit), and the anonymous viewer."""
    global _client
    if _client is None:
        import httpx
        if _app_factory is not None:
            app = _app_factory()
        else:
            from fastapi import FastAPI
            from app.routers import leaderboard, organisations, records, statlab   # lazy: they import the caches
            app = FastAPI()
            for r in (organisations.router, leaderboard.router, records.router, statlab.router):
                app.include_router(r)
        _client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
            base_url="http://public-cache.internal", timeout=REQUEST_TIMEOUT_SECONDS)
    return _client


def reset_client() -> None:
    global _client
    _client = None


async def _get(path: str, params: list, result: dict, what: str):
    """One GET as an anonymous visitor. Counts it, and notes a failure. Returns the parsed body or None."""
    result["requests"] += 1
    try:
        resp = await _internal_client().get(path + ("?" + urlencode(params) if params else ""))
    except Exception as e:
        logger.exception("public cache: %s failed", what)
        result["failures"].append(f"{what}: {type(e).__name__}")
        return None
    if resp.status_code != 200:
        logger.warning("public cache: %s answered %s", what, resp.status_code)
        result["failures"].append(f"{what}: {resp.status_code}")
        return None
    try:
        return resp.json()
    except ValueError:
        return None


async def default_scope(org: str, result: dict | None = None) -> dict:
    """The grade filters a stats page sends before anyone touches them (`useGradeFilters`): no category and no
    format, and the club's competitions only where the club has switched the Competition filter on and has more
    than one."""
    sink = result if result is not None else {"requests": 0, "failures": []}
    info = await _get(f"/organisations/{org}/grade-categories", [], sink, "grade-categories")
    scope: dict = {}
    if isinstance(info, dict):
        comps = info.get("available_competitions") or []
        if info.get("show_competition_filters") and len(comps) > 1:
            scope["competitions"] = ",".join(str(c["id"]) for c in comps)
    return scope


async def _ensure_defaults(org: str, result: dict) -> None:
    """Ask for the default page of each public screen, as an anonymous visitor does.

    Each request is one unit on the progress panel and its name is shown while it runs (`_note`), so a slow request
    reads as "records club, 90 s" and not as a step that has gone quiet."""
    milestone, board, records, statlab, _players = _caches()
    _note(org, "choosing the default filters")
    scope = await default_scope(org, result)
    sp = list(scope.items())
    asked = []
    if board.TTL_SECONDS > 0:
        # The club home page: top five batters and bowlers, all seasons.
        asked.append(("/leaderboard/batting", [("org_id", org), ("limit", 5)] + sp, "home batters"))
        asked.append(("/leaderboard/bowling", [("org_id", org), ("limit", 5)] + sp, "home bowlers"))
    if milestone.TTL_SECONDS > 0:
        asked.append((f"/organisations/{org}/upcoming-milestones", [("limit", 200)], "home milestones"))
    if board.TTL_SECONDS > 0:
        # The Leaderboard page's first board. Reading it registers the other 21 boards under the same filters
        # and builds them behind the read (`leaderboard_cache._ensure_family`).
        asked.append(("/leaderboard/batting",
                      [("org_id", org), ("limit", 30), ("sort_by", "total_runs"), ("min_runs", 0)] + sp,
                      "leaderboard page"))
    if records.TTL_SECONDS > 0:
        # The Records page: the record book first (which registers and builds the Club and Milestones tabs),
        # then the two tabs themselves, so they are there even where the sibling warming is switched off.
        asked.append((f"/records/{org}", sp, "records"))
        asked.append((f"/records/{org}/club", sp, "records club"))
        asked.append((f"/records/{org}/milestones", [], "records milestones"))
    if statlab.TTL_SECONDS > 0:
        asked.extend(await _statlab_requests(org))
    rebuild_progress.begin(org, "defaults", len(asked))
    for path, params, what in asked:
        _note(org, what)
        with rebuild_progress.unit(org, "defaults"):
            await _get(path, params, result, what)
            if what == "records":
                _note(org, "records, waiting for the club and milestones tabs to build")
                await records.wait_idle(org)
        rebuild_progress.tick(org, "defaults")
    _note(org, None)


def _note(org: str, detail: "str | None") -> None:
    """Name what the current step is doing, for the panel. Never raises."""
    try:
        st = _orgs.get(str(org))
        if st is not None and st.step:
            st.step["detail"] = detail
    except Exception:
        pass


async def _statlab_requests(org: str) -> list:
    """The club's shared, approved StatLab reports, as the StatLab page replays each of them."""
    from sqlalchemy import select
    from app.models.db import SavedReport, async_session_maker
    try:
        async with async_session_maker() as s:
            rows = (await s.execute(
                select(SavedReport.slug, SavedReport.query_json)
                .where(SavedReport.org_id == org, SavedReport.visibility == "club", SavedReport.status == "approved")
                .order_by(SavedReport.view_count.desc(), SavedReport.created_at.desc())
                .limit(MAX_REPORTS))).all()
    except Exception:
        logger.exception("public cache: could not read the saved reports of org %s", org)
        return []
    out = []
    for slug, qj in rows:
        path, params = report_request(org, qj)
        out.append((path, params, f"statlab report {slug}"))
    return out


# ── a saved report, as the StatLab page asks for it ─────────────────────────────────────────────
# Mirrors frontend/src/pages/StatLab.jsx (the report loader, `cleanTree`, `runQuery`) and
# frontend/src/lib/api.js (`statlabQuery`, `statlabDerived`, `_appendContext`). A request that differs from the
# page's only costs a build nobody reads, never a wrong answer, but keep the two in step.

def _clean_tree(node):
    if not isinstance(node, dict):
        return None
    if node.get("type") == "leaf":
        value = node.get("value")
        if not node.get("field") or not node.get("op") or value == "" or value is None:
            return None
        return {"type": "leaf", "field": node["field"], "op": node["op"], "value": value}
    if node.get("type") == "group":
        cleaned = [c for c in (_clean_tree(x) for x in (node.get("clauses") or [])) if c]
        if not cleaned:
            return None
        return {"type": "group", "op": node.get("op") or "AND", "clauses": cleaned}
    return None


def _flat_to_tree(filters):
    return {"type": "group", "op": "AND", "clauses": [
        {"type": "leaf", "field": f.get("field"), "op": f.get("op"), "value": f.get("value")}
        for f in (filters or []) if isinstance(f, dict)]}


def _js_text(v) -> str:
    if v is True:
        return "true"
    if isinstance(v, float) and v == int(v):
        return str(int(v))
    return str(v)


def _context_params(context) -> list:
    out = []
    if not isinstance(context, dict):
        return out
    for k, v in context.items():
        if v is None or v == "" or v is False:
            continue
        if isinstance(v, list):
            out.extend((k, _js_text(i)) for i in v if i is not None and i != "")
            continue
        if isinstance(v, dict):
            continue
        out.append((k, _js_text(v)))
    return out


def report_request(org: str, query_json) -> "tuple[str, list] | None":
    """`(path, params)` for the request the StatLab page sends when it opens this saved report. Always a request:
    a report with no target or filters opens as the page's default (career runs, most runs first)."""
    qj = query_json if isinstance(query_json, dict) else {}
    limit = qj.get("limit")
    if isinstance(limit, bool) or not isinstance(limit, (int, float)) or limit <= 0:
        limit = 100
    limit = int(limit)
    ctx = _context_params(qj.get("context"))
    derived = qj.get("derived")
    if isinstance(derived, str) and derived:
        return (f"/statlab/derived/{derived}", [("org_id", org), ("limit", limit), ("page", 1)] + ctx)
    tree = qj.get("filterTree")
    if not tree:
        flat = qj.get("filters")
        tree = _flat_to_tree(flat) if isinstance(flat, list) and flat else None
    cleaned = _clean_tree(tree)
    params = [("org_id", org), ("target", qj.get("target") or "player_career"),
              ("sort_by", qj.get("sortBy") or "runs"), ("sort_dir", qj.get("sortDir") or "desc"),
              ("limit", limit), ("page", 1)]
    if cleaned:
        params.append(("filter_tree", json.dumps(cleaned, separators=(",", ":"))))
    return ("/statlab/query", params + ctx)


# ── the club admin's write routes ───────────────────────────────────────────────────────────────

# POSTs on the routers below that only read (a preview, a check, an extraction). Anything else that writes is
# taken to change the figures: a new write route rebuilds by default, which is the safe way to be wrong.
READ_ONLY_POST_SUFFIXES = (
    "/scorecard/extract", "/games/check", "/games/import/preview", "/games/import/resolve",
    "/preview", "/resolve", "/inspect",
)


def rebuild_after(reason: str, *, skip: tuple = ()):
    """A FastAPI dependency for a router whose writes change what the public pages show. After a write route
    returns without an error, `schedule` runs for the acting club. A read (GET, HEAD, OPTIONS), a POST that only
    previews, a path ending in one of `skip` (a route that starts work which schedules its own rebuild when it
    ends), and any route that raised (the code after `yield` is skipped) schedule nothing."""
    from app.routers.auth import get_current_club

    async def _dependency(request: Request, club=Depends(get_current_club)):
        yield
        try:
            if request.method in ("GET", "HEAD", "OPTIONS"):
                return
            path = request.url.path.rstrip("/")
            if request.method == "POST" and path.endswith(READ_ONLY_POST_SUFFIXES):
                return
            if skip and path.endswith(tuple(skip)):
                return
            schedule(club.id, reason)
        except Exception:
            logger.exception("public cache: could not schedule after %s", request.url.path)

    return _dependency
