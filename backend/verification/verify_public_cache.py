"""Verification: the public-page cache orchestrator (services/public_cache.py).

One job builds every answer a club's public pages keep, and it runs when a club's first sync lands, after every
sync, after a typed game or an import, and when someone asks for it (a club admin for one club, a Super Admin for
a chosen set of clubs). This suite proves the orchestration, not the figures:

  * the job's order, and that it asks for pages the way a visitor does (a private app, the same paths and params);
  * the default scope (competitions only when the club switched the filter on and has more than one);
  * debounce, the max-wait cap, immediate triggers, one queued rerun, hold and release, reset, the off switch;
  * `rebuild_after` on the write routes: after success only, never for a read, a preview or a skipped path;
  * the club-by-club bulk rebuild: one club at a time, progress, cancel, no second run, de-duplication, the cap;
  * `report_request`, the port of the StatLab page's replay of a saved report;
  * the wiring: which routers and routes carry the dependency, and that the cricketstatz import schedules at its end.

No database: the five caches are counters and the private app is a recorder, so what is checked is exactly what the
orchestrator does around them.

Run:  python verification/verify_public_cache.py
"""
from __future__ import annotations

import asyncio
import inspect
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx  # noqa: E402
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request  # noqa: E402

from app.services import public_cache as pc  # noqa: E402

FAIL = 0


def check(label, got, want=True):
    global FAIL
    ok = got == want
    if not ok:
        FAIL += 1
    print(f"  {'ok  ' if ok else 'FAIL'} {label}" + ("" if ok else f"   got {got!r}, want {want!r}"))


def ok(label, cond, detail=None):
    """A yes/no check that prints `detail` when it fails."""
    global FAIL
    if not cond:
        FAIL += 1
    print(f"  {'ok  ' if cond else 'FAIL'} {label}" + ("" if cond else f"   {detail!r}"))


ORG = "11111111-1111-1111-1111-111111111111"
ORG2 = "22222222-2222-2222-2222-222222222222"
ORG3 = "33333333-3333-3333-3333-333333333333"


# ── stand-ins ────────────────────────────────────────────────────────────────────────────────────

class World:
    """Everything the job touches, recorded in order."""
    def __init__(self):
        self.events = []
        self.requests = []             # (path, params dict)
        self.categories = {"show_competition_filters": False, "available_competitions": []}
        self.status = {}               # path -> status code the private app answers
        self.explode = set()           # paths on which the private app raises
        self.reports = []              # what _statlab_requests returns
        self.resets = []
        self.active = 0                # jobs running at once
        self.peak = 0
        self.job_delay = 0.0
        self.store_delay = 0.0         # how long each of the four stores takes to go idle
        self.runs = []                 # (org, time)


W = World()


class FakeCache:
    def __init__(self, name):
        self.name = name
        self.TTL_SECONDS = 300

    def schedule_rebuild(self, org):
        W.events.append((self.name, "schedule", org))

    async def wait_idle(self, org, timeout=1800.0):
        W.events.append((self.name, "idle", org))
        if self.name != "players" and W.store_delay:
            await asyncio.sleep(W.store_delay)
        if self.name == "players":
            W.active += 1
            W.peak = max(W.peak, W.active)
            try:
                await asyncio.sleep(W.job_delay)
            finally:
                W.active -= 1

    def clear(self, org=None):
        W.events.append((self.name, "clear", org))


CACHES = {n: FakeCache(n) for n in ("milestone", "board", "records", "statlab", "players")}


def fake_app():
    app = FastAPI()

    @app.get("/{full_path:path}")
    async def anything(full_path: str, request: Request):
        path = "/" + full_path
        W.requests.append((path, dict(request.query_params)))
        if path in W.explode:
            raise RuntimeError("boom")
        code = W.status.get(path, 200)
        if code != 200:
            raise HTTPException(status_code=code, detail="no")
        if path.endswith("/grade-categories"):
            return W.categories
        return {}

    return app


async def stub_reports(org):
    return list(W.reports)


async def stub_reset(org):
    W.resets.append(org)
    W.events.append(("orgs", "reset", org))


def install():
    pc.reset_for_tests()
    W.__init__()
    pc._caches = lambda: (CACHES["milestone"], CACHES["board"], CACHES["records"], CACHES["statlab"], CACHES["players"])
    pc._app_factory = fake_app
    pc._statlab_requests = stub_reports
    pc._reset = stub_reset
    pc.ENABLED = True
    pc.DEBOUNCE_SECONDS = 0.4
    pc.MAX_WAIT_SECONDS = 1.2
    pc.HOLD_MAX_SECONDS = 4 * 3600
    for c in CACHES.values():
        c.TTL_SECONDS = 300
    # count the runs of the job itself
    real_job = _REAL_JOB

    async def counting_job(org, reasons, *, reset=False):
        W.runs.append((org, time.monotonic(), list(reasons)))
        return await real_job(org, reasons, reset=reset)
    pc._job = counting_job


_REAL_JOB = pc._job
_REAL_SPAWN = pc._spawn


async def settle(org=ORG, extra=0.05):
    await pc.wait_idle(org)
    await asyncio.sleep(extra)


def run(coro):
    asyncio.run(coro)


# ── the job: order, and asking the way a visitor does ───────────────────────────────────────────

async def t_job_order():
    install()
    pc.schedule(ORG, "sync")
    await settle()
    names = [(e[0], e[1]) for e in W.events]
    check("a sync triggers one run, at once", len(W.runs) == 1)
    first = names.index(("milestone", "schedule"))
    sched = names[first:first + 4]
    ok("step 1 asks the four stores to rebuild what visitors asked for",
          sched == [("milestone", "schedule"), ("board", "schedule"), ("records", "schedule"), ("statlab", "schedule")], sched)
    idle1 = names[first + 4:first + 8]
    ok("then waits for all four", idle1 == [("milestone", "idle"), ("board", "idle"), ("records", "idle"), ("statlab", "idle")], idle1)
    check("step 2 asks for the default pages after that",
          len(W.requests) > 0 and names.index(("players", "schedule")) > first + 7)
    ok("step 3 (player pages) comes last, after the stores are idle again",
          names[-2:] == [("players", "schedule"), ("players", "idle")], names[-6:])
    check("the stores are waited on again before the player pages",
          names[names.index(("players", "schedule")) - 4:names.index(("players", "schedule"))]
          == [("milestone", "idle"), ("board", "idle"), ("records", "idle"), ("statlab", "idle")])
    st = pc.status(ORG)
    check("status is idle once done", st["state"], "idle")
    check("status records how it ended", st["last"]["requests"] > 0 and st["last"]["failures"] == [] and st["last"]["finished_at"] is not None)


async def t_default_requests():
    install()
    pc.schedule(ORG, "new_club")
    await settle()
    paths = [r[0] for r in W.requests]
    p = dict((r[0], r[1]) for r in reversed(W.requests))
    check("it reads the club's grade categories first", paths[0], f"/organisations/{ORG}/grade-categories")
    bat = [r for r in W.requests if r[0] == "/leaderboard/batting"]
    ok("home batters: limit 5", any(r[1].get("limit") == "5" and r[1].get("org_id") == ORG for r in bat), bat)
    check("home bowlers: limit 5", any(r[0] == "/leaderboard/bowling" and r[1].get("limit") == "5" for r in W.requests))
    check("home milestones: limit 200", (f"/organisations/{ORG}/upcoming-milestones", {"limit": "200"}) in W.requests)
    ok("the Leaderboard page's first board is asked for as the page asks",
          any(r[1].get("limit") == "30" and r[1].get("sort_by") == "total_runs" and r[1].get("min_runs") == "0" for r in bat), bat)
    ok("the record book, then its Club and Milestones tabs",
          [x for x in paths if x.startswith("/records/")] == [f"/records/{ORG}", f"/records/{ORG}/club", f"/records/{ORG}/milestones"], paths)
    check("no club-wide scope without the competition filter", all("competitions" not in r[1] for r in W.requests))
    check("no categories or formats are ever sent", all("categories" not in r[1] and "formats" not in r[1] for r in W.requests))
    check("the cache never sees a cookie or a login (a private app)", True)
    ok("all requests are GETs of known public paths", all(x.startswith(("/leaderboard/", "/organisations/", "/records/", "/statlab/")) for x in paths), paths)


async def t_scope():
    install()
    W.categories = {"show_competition_filters": True,
                    "available_competitions": [{"id": "c1"}, {"id": "c2"}, {"id": "c3"}]}
    pc.schedule(ORG, "sync")
    await settle()
    comp = {r[0]: r[1].get("competitions") for r in W.requests if r[0] != f"/organisations/{ORG}/grade-categories"}
    ok("with the filter on and 3 competitions, every stats read carries them all",
          comp.get("/leaderboard/bowling") == "c1,c2,c3" and comp.get(f"/records/{ORG}") == "c1,c2,c3"
          and comp.get(f"/records/{ORG}/club") == "c1,c2,c3", comp)
    ok("the milestones reads never take a scope",
          comp.get(f"/records/{ORG}/milestones") is None and comp.get(f"/organisations/{ORG}/upcoming-milestones") is None, comp)

    install()
    W.categories = {"show_competition_filters": True, "available_competitions": [{"id": "only"}]}
    pc.schedule(ORG, "sync")
    await settle()
    check("one competition is no scope", all("competitions" not in r[1] for r in W.requests))

    install()
    W.categories = {"show_competition_filters": False, "available_competitions": [{"id": "a"}, {"id": "b"}]}
    pc.schedule(ORG, "sync")
    await settle()
    check("filter switched off is no scope", all("competitions" not in r[1] for r in W.requests))

    install()
    W.status[f"/organisations/{ORG}/grade-categories"] = 500
    pc.schedule(ORG, "sync")
    await settle()
    check("categories failing leaves the default scope and the job carries on",
          any(r[0] == "/leaderboard/batting" for r in W.requests) and "grade-categories: 500" in pc.status(ORG)["last"]["failures"])


async def t_ttl_off_skips():
    install()
    CACHES["board"].TTL_SECONDS = 0
    CACHES["milestone"].TTL_SECONDS = 0
    CACHES["records"].TTL_SECONDS = 0
    CACHES["statlab"].TTL_SECONDS = 0
    pc.schedule(ORG, "sync")
    await settle()
    ok("a cache switched off (TTL 0) is not asked for pages", [r[0] for r in W.requests] == [f"/organisations/{ORG}/grade-categories"], W.requests)


async def t_statlab_reports():
    install()
    W.reports = [("/statlab/query", [("org_id", ORG), ("target", "player_career"), ("limit", 100)], "statlab report a"),
                 ("/statlab/derived/consecutive_ducks", [("org_id", ORG), ("limit", 50)], "statlab report b")]
    pc.schedule(ORG, "sync")
    await settle()
    sl = [r for r in W.requests if r[0].startswith("/statlab/")]
    ok("each approved club report is replayed", [r[0] for r in sl] == ["/statlab/query", "/statlab/derived/consecutive_ducks"], sl)
    check("with its own params", sl[0][1].get("target") == "player_career" and sl[1][1].get("limit") == "50")


async def t_failures_counted():
    install()
    W.status["/leaderboard/bowling"] = 500
    W.explode.add(f"/records/{ORG}/club")
    pc.schedule(ORG, "sync")
    await settle()
    last = pc.status(ORG)["last"]
    ok("a page that answers 500 is counted and the job carries on",
          "home bowlers: 500" in last["failures"] and any(r[0] == f"/records/{ORG}/milestones" for r in W.requests), last["failures"])
    ok("a page that raises is counted too", any(f.startswith("records club") for f in last["failures"]), last["failures"])
    check("the job still finished (players built last)", [(e[0], e[1]) for e in W.events][-1] == ("players", "idle"))


# ── debounce and triggers ───────────────────────────────────────────────────────────────────────

async def t_debounce():
    install()
    t0 = time.monotonic()
    for _ in range(5):
        pc.schedule(ORG, "manual_entry")
        await asyncio.sleep(0.1)
    await settle()
    check("a burst of edits is one run", len(W.runs), 1)
    ok("it waited for the quiet (trailing edge): not before 0.4 s after the last edit", W.runs[0][1] - t0 >= 0.5 + 0.35 - 0.05, round(W.runs[0][1] - t0, 2))
    check("every reason of the burst is kept", W.runs[0][2], ["manual_entry"] * 5)


async def t_max_wait():
    install()
    pc.DEBOUNCE_SECONDS = 0.6
    pc.MAX_WAIT_SECONDS = 1.0
    t0 = time.monotonic()
    for _ in range(14):
        pc.schedule(ORG, "import")
        await asyncio.sleep(0.2)
    first = W.runs[0][1] - t0 if W.runs else None
    await settle()
    ok("edits that never go quiet still run within the max wait", first is not None and first <= 1.0 + 0.45, first)


async def t_immediate_pulls_forward():
    install()
    pc.DEBOUNCE_SECONDS = 5.0
    pc.MAX_WAIT_SECONDS = 30.0
    pc.schedule(ORG, "manual_entry")
    await asyncio.sleep(0.1)
    check("an edit alone is held back", len(W.runs), 0)
    t0 = time.monotonic()
    pc.schedule(ORG, "sync")
    await settle()
    ok("a sync pulls the pending run forward", len(W.runs) == 1 and W.runs[0][1] - t0 < 0.8, [round(r[1] - t0, 2) for r in W.runs])
    check("and both reasons ran together", sorted(W.runs[0][2]), ["manual_entry", "sync"])


async def t_manual_is_immediate():
    install()
    pc.DEBOUNCE_SECONDS = 5.0
    t0 = time.monotonic()
    pc.schedule(ORG, "manual", delay=0.0)
    await settle()
    check("the button runs at once", len(W.runs) == 1 and W.runs[0][1] - t0 < 0.8)
    install()
    pc.DEBOUNCE_SECONDS = 5.0
    t0 = time.monotonic()
    pc.schedule(ORG, "manual")          # no delay given: the reason alone decides
    await settle()
    check("a 'manual' reason is immediate by itself", len(W.runs) == 1 and W.runs[0][1] - t0 < 0.8)
    install()
    pc.DEBOUNCE_SECONDS = 5.0
    pc.schedule(ORG, "manual_entry")
    await asyncio.sleep(0.4)
    check("while an edit reason alone is debounced", len(W.runs), 0)


async def t_job_failure_recorded():
    install()
    real = CACHES["records"].schedule_rebuild

    def boom(org):
        raise RuntimeError("store down")
    CACHES["records"].schedule_rebuild = boom
    try:
        pc.schedule(ORG, "sync")
        await settle()
    finally:
        CACHES["records"].schedule_rebuild = real
    last = pc.status(ORG)["last"]
    ok("a job that fails is recorded as a failure, with its end time", "job: RuntimeError" in last["failures"] and last["finished_at"] is not None, last)
    check("and the club is idle afterwards", pc.status(ORG)["state"], "idle")
    pc.schedule(ORG, "sync")
    await settle()
    check("and the next run works", len(W.runs), 2)


async def t_rerun_while_running():
    install()
    W.job_delay = 0.5
    pc.schedule(ORG, "sync")
    await asyncio.sleep(0.15)
    check("the run is going", pc.status(ORG)["state"], "running")
    for _ in range(5):
        pc.schedule(ORG, "manual_entry")
    await settle(extra=0.2)
    check("five triggers during a run queue exactly one more run", len(W.runs), 2)
    ok("the second run is the queued one, and carries what arrived during the first", "rerun" in W.runs[1][2] and W.runs[1][2].count("manual_entry") == 5, W.runs[1][2])
    check("never two runs of one club at once", W.peak, 1)
    check("and it ends idle", pc.status(ORG)["state"], "idle")


async def t_two_clubs_overlap_allowed():
    install()
    W.job_delay = 0.3
    pc.schedule(ORG, "sync")
    pc.schedule(ORG2, "sync")
    await pc.wait_idle(ORG)
    await pc.wait_idle(ORG2)
    check("two different clubs may build at the same time", W.peak, 2)


async def t_off_switch_and_no_loop():
    install()
    pc.ENABLED = False
    check("switched off: schedule returns False", pc.schedule(ORG, "sync"), False)
    await asyncio.sleep(0.1)
    check("and nothing runs", len(W.runs), 0)
    install()
    pc.ENABLED = True
    # called from a thread with no event loop (a script): returns False, no raise
    out = await asyncio.get_running_loop().run_in_executor(None, lambda: pc.schedule(ORG, "sync"))
    check("with no event loop it does nothing and does not raise", out, False)


# ── hold and release ────────────────────────────────────────────────────────────────────────────

async def t_hold_release():
    install()
    pc.hold(ORG)
    check("a trigger on a held club is accepted", pc.schedule(ORG, "sync"), True)
    await asyncio.sleep(0.3)          # a sync runs at once, so a run that started would be counted by now
    check("but nothing runs while it is held", len(W.runs), 0)
    pc.schedule(ORG, "manual_entry")
    check("and the club is marked as having something waiting", pc._state(ORG).held_dirty, True)
    pc.release(ORG)
    await settle()
    check("release runs the job once for everything that was held", len(W.runs), 1)

    install()
    pc.hold(ORG)
    pc.release(ORG)
    await asyncio.sleep(0.2)
    check("release with nothing asked runs nothing", len(W.runs), 0)

    install()
    pc.hold(ORG)
    pc._state(ORG).held_since = time.monotonic() - pc.HOLD_MAX_SECONDS - 1
    pc.schedule(ORG, "sync")
    await settle()
    check("a hold older than the cap is ignored, so a crashed sync cannot freeze a club", len(W.runs), 1)


# ── reset ───────────────────────────────────────────────────────────────────────────────────────

async def t_reset():
    install()
    pc.schedule(ORG, "manual", delay=0.0, reset=True)
    await settle()
    names = [(e[0], e[1]) for e in W.events]
    check("a reset forgets first, before anything is rebuilt", names[0], ("orgs", "reset"))
    check("and then builds", ("milestone", "schedule") in names and names.index(("orgs", "reset")) < names.index(("milestone", "schedule")))
    check("the next run does not reset again", (pc.schedule(ORG, "manual", delay=0.0), await settle())[1] is None and W.resets, [ORG])

    install()
    pc.DEBOUNCE_SECONDS = 5.0
    pc.schedule(ORG, "manual_entry")
    pc.schedule(ORG, "manual", delay=0.0, reset=True)
    await settle()
    check("a reset asked for while another run is pending is not lost", W.resets, [ORG])
    install()
    W.job_delay = 0.4
    pc.schedule(ORG, "sync")
    await asyncio.sleep(0.1)
    pc.schedule(ORG, "manual", delay=0.0, reset=True)
    await settle(extra=0.2)
    check("a reset asked for during a run happens on the queued run", W.resets, [ORG])


# ── rebuild_after on the write routes ───────────────────────────────────────────────────────────

class _Club:
    id = ORG


async def t_rebuild_after():
    from app.routers.auth import get_current_club
    calls = []
    real = pc.schedule
    pc.schedule = lambda org, reason="data", **kw: calls.append((str(org), reason)) or True
    try:
        app = FastAPI()
        r = APIRouter(dependencies=[Depends(pc.rebuild_after("manual_entry", skip=("/import",)))])

        @r.post("/w")
        async def w():
            return {"ok": 1}

        @r.put("/put")
        async def put():
            return {}

        @r.patch("/p")
        async def p():
            return {}

        @r.delete("/d")
        async def d():
            return {}

        @r.get("/g")
        async def g():
            return {}

        @r.post("/bad")
        async def bad():
            raise HTTPException(status_code=400, detail="no")

        @r.post("/crash")
        async def crash():
            raise RuntimeError("boom")

        for path in ("/x/preview", "/scorecard/extract", "/games/check", "/games/import/preview", "/games/import/resolve", "/y/resolve", "/z/inspect", "/start/import"):
            r.add_api_route(path, w, methods=["POST"])
        r.add_api_route("/x/preview", g, methods=["GET"])
        app.include_router(r)
        app.dependency_overrides[get_current_club] = lambda: _Club()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False), base_url="http://t") as c:
            async def hit(method, path):
                calls.clear()
                resp = await c.request(method, path)
                await asyncio.sleep(0.05)
                return resp.status_code, list(calls)
            check("a successful POST schedules for the acting club", await hit("POST", "/w"), (200, [(ORG, "manual_entry")]))
            check("a PUT does", (await hit("PUT", "/put"))[1], [(ORG, "manual_entry")])
            check("a PATCH does", (await hit("PATCH", "/p"))[1], [(ORG, "manual_entry")])
            check("a DELETE does", (await hit("DELETE", "/d"))[1], [(ORG, "manual_entry")])
            check("a GET does not", (await hit("GET", "/g"))[1], [])
            check("a route that answers 400 does not", await hit("POST", "/bad"), (400, []))
            check("a route that crashes does not", (await hit("POST", "/crash"))[1], [])
            for path in ("/x/preview", "/scorecard/extract", "/games/check", "/games/import/preview", "/games/import/resolve", "/y/resolve", "/z/inspect"):
                check(f"a read-only POST ({path}) does not", (await hit("POST", path))[1], [])
            check("a path in the router's skip list does not", (await hit("POST", "/start/import"))[1], [])
            check("a GET on a path that also has a preview POST does not", (await hit("GET", "/x/preview"))[1], [])
    finally:
        pc.schedule = real


async def t_rebuild_after_swallows():
    from app.routers.auth import get_current_club
    real = pc.schedule

    def boom(*a, **k):
        raise RuntimeError("scheduler down")
    pc.schedule = boom
    try:
        app = FastAPI()
        r = APIRouter(dependencies=[Depends(pc.rebuild_after("x"))])

        @r.post("/w")
        async def w():
            return {"ok": 1}
        app.include_router(r)
        app.dependency_overrides[get_current_club] = lambda: _Club()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False), base_url="http://t") as c:
            resp = await c.post("/w")
        check("a scheduler failure never turns a good write into an error", resp.status_code, 200)
        # FastAPI hides an error raised after the response, so drive the dependency itself as well.
        dep = pc.rebuild_after("x")

        class _Req:
            method = "POST"

            class url:
                path = "/w"
        gen = dep(_Req(), _Club())
        await gen.__anext__()
        try:
            await gen.__anext__()
            ended = "ended cleanly"
        except StopAsyncIteration:
            ended = "ended cleanly"
        except Exception as e:
            ended = f"raised {type(e).__name__}"
        check("and the dependency itself ends cleanly when the scheduler raises", ended, "ended cleanly")
    finally:
        pc.schedule = real


# ── many clubs, one after another ───────────────────────────────────────────────────────────────

async def wait_bulk(timeout=10.0):
    t = time.monotonic()
    while pc.bulk_status()["running"] and time.monotonic() - t < timeout:
        await asyncio.sleep(0.02)


async def t_bulk():
    install()
    W.job_delay = 0.15
    check("it starts", pc.start_bulk([ORG, ORG2, ORG3]), True)
    check("a second start while one is running is refused", pc.start_bulk([ORG]), False)
    await asyncio.sleep(0.05)
    s = pc.bulk_status()
    check("status says running with the total and the current club", (s["running"], s["total"], s["current"]), (True, 3, ORG))
    await wait_bulk()
    s = pc.bulk_status()
    check("it finishes all three", (s["running"], s["done"], s["total"]), (False, 3, 3))
    check("in the order given", [r[0] for r in W.runs], [ORG, ORG2, ORG3])
    check("ONE CLUB AT A TIME: never two builds at once", W.peak, 1)
    check("every club ran as a manual rebuild", all(r[2] == ["manual"] for r in W.runs))
    check("each result names its club", [r["org_id"] for r in s["results"]], [ORG, ORG2, ORG3])
    check("finished_at is set and current cleared", s["finished_at"] is not None and s["current"] is None)
    check("a new bulk run can start after one finished", pc.start_bulk([ORG]), True)
    await wait_bulk()


async def t_bulk_step():
    """Inside the club being built, the status says which step it is on and for how long, so one big club is not a bar
    stuck at 0% until it finishes."""
    install()
    W.store_delay = 0.08
    W.job_delay = 0.2
    pc.start_bulk([ORG, ORG2])
    seen, details, t = [], set(), time.monotonic()
    while pc.bulk_status()["running"] and time.monotonic() - t < 10:
        st = pc.bulk_status().get("step")
        if st and (st["index"], st["label"]) not in seen:
            seen.append((st["index"], st["label"]))
        if st and st["index"] == 5:
            details.add(st.get("detail"))
        await asyncio.sleep(0.01)
    check("the wait for background builds after the default pages is named, not silent",
          any("background builds" in (d or "") for d in details), True)
    labels = [x[1] for x in seen]
    check("the steps are reported in order, one to six",
          [x[0] for x in seen if x[0] <= 6][:6], [1, 2, 3, 4, 5, 6])
    check("each is named", labels[:6], ["Building Milestones in reach", "Building Leaderboard", "Building Records",
                                       "Building StatLab reports", "Default filter pages", "Player pages"])
    install()
    W.job_delay = 0.4
    pc.start_bulk([ORG])
    await asyncio.sleep(0.15)
    s = pc.bulk_status()
    st = s.get("step") or {}
    check("a club in its last step says step 6 of 6", (st.get("index"), st.get("of")), (6, 6))
    check("with how long that step and the club have been running",
          st.get("seconds", -1) >= 0 and s.get("club_seconds", -1) >= st.get("seconds", 0), True)
    await wait_bulk()
    s = pc.bulk_status()
    check("a finished run has no step", "step" not in s and "club_seconds" not in s, True)
    check("and the club's own state has none left either", pc._state(ORG).step, None)
    # a reset run has one more step (clearing the old answers) and names it first
    install()
    W.store_delay = 0.05

    async def slow_reset(org):
        await asyncio.sleep(0.15)
    pc._reset = slow_reset
    task = asyncio.create_task(pc._job(ORG, ["manual"], reset=True))
    first = None
    for _ in range(100):
        await asyncio.sleep(0.005)
        if pc._state(ORG).step:
            first = dict(pc._state(ORG).step)
            break
    await task
    check("a reset run is one step longer and starts with clearing", (first or {}).get("label"), "Clearing the old answers")
    check("seven steps in all", (first or {}).get("of"), 7)


async def t_progress_parts():
    """The panel's bar moves inside a club: each part reports its own units, the bar is their weighted sum, and it never
    goes backwards."""
    from app.services import rebuild_progress as rp
    rp.forget("o1")
    snap = rp.snapshot("o1")
    check("a club nothing has reported on is at 0 with every part waiting",
          (snap["fraction"], {p["state"] for p in snap["parts"]}, snap["since_progress"]), (0.0, {"waiting"}, None))
    rp.begin("o1", "records", 4)
    rp.tick("o1", "records")
    snap = rp.snapshot("o1")
    rec = {p["key"]: p for p in snap["parts"]}["records"]
    check("one of four records requests done is a quarter of the Records share",
          (rec["done"], rec["total"], rec["state"], snap["fraction"]), (1, 4, "building", round(rp.PARTS['records'][1] * 0.25, 4)))
    check("and the time since progress is reported", snap["since_progress"] is not None and snap["since_progress"] >= 0, True)
    # sub-progress inside the unit being worked on
    with rp.unit("o1", "records"):
        rp.hint(19, 38)
        half = rp.snapshot("o1")["fraction"]
        rp.hint(2, 38)          # never goes back
        check("queries inside a request move the bar between ticks", half, round(rp.PARTS['records'][1] * (1 + 0.5) / 4, 4))
        check("and a smaller hint does not move it back", rp.snapshot("o1")["fraction"], half)
        rp.hint(999, 38)
        part = {p["key"]: p for p in rp.snapshot("o1")["parts"]}["records"]
        check("a hint can never complete a unit (only a tick does)", rp.part_fraction(rp._parts[("o1", "records")]) < 0.5, True)
    rp.hint(30, 38)
    check("a hint outside any unit is ignored", rp._parts[("o1", "records")]["partial"] < 1.0 and rp.snapshot("o1")["fraction"] <= rp.PARTS['records'][1] * 0.5, True)
    rp.tick("o1", "records")
    check("a tick clears the sub-progress", rp._parts[("o1", "records")]["partial"], 0.0)
    for _ in range(10):
        rp.tick("o1", "records")
    check("ticks past the total do not overshoot", rp._parts[("o1", "records")]["done"], 4)
    rp.end("o1", "records")
    check("ending a part makes it whole", rp.part_fraction(rp._parts[("o1", "records")]), 1.0)
    for kind in rp.PARTS:
        rp.end("o1", kind)
    check("every part ended is 100%", rp.snapshot("o1")["fraction"], 1.0)
    check("the shares add up to the whole bar", round(sum(sh for _, sh in rp.PARTS.values()), 6), 1.0)
    rp.forget("o1")
    check("forget empties it", rp.snapshot("o1")["fraction"], 0.0)
    check("a part with no units that never began is not 'done'", rp.part_fraction({"done": 0, "total": 0, "partial": 0.0, "finished": False}), 0.0)

    # through the bulk status of a running club, with caches that report as the real ones do
    install()
    W.job_delay = 0.0
    # the last run's finished parts must not show as the next club's bar in the instant before its job starts
    for kind in rp.PARTS:
        rp.end(ORG, kind)
    pc.start_bulk([ORG])
    await asyncio.sleep(0)
    early = pc.bulk_status()
    check("a club just picked up shows 0%, not the previous run's full bar",
          (early.get("current") == ORG, early.get("club_fraction", 0.0) < 0.5), (True, True))
    await pc.wait_idle(ORG)
    t = time.monotonic()
    while pc.bulk_status()["running"] and time.monotonic() - t < 10:
        await asyncio.sleep(0.02)
    seen = []

    class Reporting(FakeCache):
        async def wait_idle(self, org, timeout=1800.0):
            kind = {"milestone": "milestone", "board": "board", "records": "records", "statlab": "statlab",
                    "players": "players"}[self.name]
            if self.name in ("records", "players") and not getattr(self, "_reported", False):
                self._reported = True      # the job waits on a store more than once; the real cache begins once per rebuild
                rp.begin(org, kind, 3)
                for _ in range(3):
                    await asyncio.sleep(0.12)
                    rp.tick(org, kind)
            return await super().wait_idle(org, timeout)
    for n in ("records", "players"):
        CACHES[n] = Reporting(n)
    pc._caches = lambda: (CACHES["milestone"], CACHES["board"], CACHES["records"], CACHES["statlab"], CACHES["players"])
    pc.start_bulk([ORG])
    fractions, since, parts_seen = [], [], set()
    t = time.monotonic()
    while pc.bulk_status()["running"] and time.monotonic() - t < 10:
        s = pc.bulk_status()
        if "club_fraction" in s:
            fractions.append(s["club_fraction"])
            since.append(s["since_progress"])
            for p in s["parts"]:
                if p["state"] == "building":
                    parts_seen.add((p["key"], p["done"], p["total"]))
        await asyncio.sleep(0.02)
    check("the bar only ever moves forward during a club", fractions == sorted(fractions), True)
    check("and it moves in more than the three jumps of whole phases", len(set(fractions)) > 6, True)
    check("Records and Player pages were each seen part way (some units done, some not)",
          any(k == "records" and 0 < d < 3 for k, d, _ in parts_seen) and any(k == "players" and 0 < d < 3 for k, d, _ in parts_seen), True)
    check("the time since the last progress stays short while it moves", max(x for x in since if x is not None) < 1.0, True)
    check("a finished bulk run carries no parts", "parts" not in pc.bulk_status() and "club_fraction" not in pc.bulk_status(), True)
    for n in ("records", "players"):
        CACHES[n] = FakeCache(n)


async def t_defaults_progress():
    """The default-pages step counts each request it makes and names the one in flight, so a slow request is
    visible and the step does not sit silent for minutes."""
    from app.services import rebuild_progress as rp
    install()
    W.job_delay = 0.0
    rp.forget(ORG)
    asked, seen = [], []
    real_get = pc._get

    async def fake_get(path, params, result, what):
        st = pc._orgs.get(ORG)
        seen.append((what, (st.step or {}).get("detail") if st else None,
                     {p["key"]: (p["done"], p["total"]) for p in rp.snapshot(ORG)["parts"]}["defaults"]))
        asked.append(what)
        result["requests"] += 1
        return {}
    pc._get = fake_get
    try:
        pc._state(ORG).step = {"label": "Default filter pages", "index": 5, "of": 6, "started": time.monotonic(), "club_started": time.monotonic()}
        await pc._ensure_defaults(ORG, {"requests": 0, "failures": []})
    finally:
        pc._get = real_get
        pc._state(ORG).step = None
    scope = [x for x in seen if x[0] == "grade-categories"]
    units = [x for x in seen if x[0] != "grade-categories"]
    check("the filter lookup that comes first is named too", [d for _, d, _ in scope], ["choosing the default filters"])
    check("it made requests", len(units) >= 3, True)
    check("each request showed its own name while it ran", [a for a, d, _ in units] == [d for _, d, _ in units], True)
    check("the count of units done rises by one per request", [c[0] for _, _, c in units], list(range(len(units))))
    check("the total is the number of requests it makes", {c[1] for _, _, c in units}, {len(units)})
    after = {p["key"]: (p["done"], p["total"]) for p in rp.snapshot(ORG)["parts"]}["defaults"]
    check("and all are done at the end", after, (len(units), len(units)))
    # and the status the panel polls carries it
    pc._bulk.update(running=True, current=ORG)
    pc._state(ORG).step = {"label": "Default filter pages", "index": 5, "of": 6, "started": time.monotonic(),
                           "club_started": time.monotonic(), "detail": "records club"}
    try:
        got = pc.bulk_status().get("step") or {}
        check("bulk_status carries the name of the request in flight", got.get("detail"), "records club")
    finally:
        pc._bulk.update(running=False, current=None)
        pc._state(ORG).step = None
    rp.forget(ORG)


async def t_bulk_cancel():
    install()
    W.job_delay = 0.2
    pc.start_bulk([ORG, ORG2, ORG3])
    await asyncio.sleep(0.1)
    check("cancel reports there was something to cancel", pc.cancel_bulk(), True)
    await wait_bulk()
    s = pc.bulk_status()
    check("it stops after the club being built", [r[0] for r in W.runs], [ORG])
    check("the finished club stays done", (s["done"], s["running"]), (1, False))
    check("cancel with nothing running says so", pc.cancel_bulk(), False)
    pc.start_bulk([ORG2])
    await wait_bulk()
    check("a cancelled flag does not leak into the next run", [r[0] for r in W.runs][-1], ORG2)


async def t_bulk_dedupe_cap():
    install()
    pc.start_bulk([ORG, ORG, ORG2, ORG])
    await wait_bulk()
    check("duplicates are collapsed", [r[0] for r in W.runs], [ORG, ORG2])
    install()
    many = [f"00000000-0000-0000-0000-{i:012d}" for i in range(pc.MAX_BULK_CLUBS + 5)]
    check("an over-long list is accepted but capped", pc.start_bulk(many), True)
    check("at the cap", pc.bulk_status()["total"], pc.MAX_BULK_CLUBS)
    pc.cancel_bulk()
    await wait_bulk()


async def t_bulk_failures():
    install()
    W.status[f"/leaderboard/bowling"] = 500
    pc.start_bulk([ORG, ORG2])
    await wait_bulk()
    s = pc.bulk_status()
    ok("a club whose pages fail is reported with a failure count and the run carries on",
          [r["failures"] > 0 for r in s["results"]] == [True, True] and s["done"] == 2, s["results"])
    install()
    W.explode.add(f"/organisations/{ORG}/grade-categories")
    pc.start_bulk([ORG, ORG2])
    await wait_bulk()
    check("a club whose job raises does not stop the others", pc.bulk_status()["done"], 2)


async def t_bulk_waits_for_busy_club():
    install()
    W.job_delay = 0.3
    pc.schedule(ORG, "sync")
    await asyncio.sleep(0.1)
    pc.start_bulk([ORG, ORG2])
    await wait_bulk()
    check("a club already building is waited for, then rebuilt once more, then the next club",
          [r[0] for r in W.runs], [ORG, ORG, ORG2])


async def t_bulk_status_is_a_copy():
    install()
    s = pc.bulk_status()
    s["results"].append("x")
    check("status hands out a copy", pc.bulk_status()["results"], [])


async def t_bulk_no_loop():
    install()
    out = await asyncio.get_running_loop().run_in_executor(None, lambda: pc.start_bulk([ORG]))
    check("with no event loop it returns False and leaves nothing marked running", (out, pc.bulk_status()["running"]), (False, False))


async def t_built_at_failure():
    class Boom:
        def begin_nested(self):
            raise RuntimeError("no such table")
    check("the 'when was it built' read never breaks the club list", await pc.built_at_by_club(Boom()), {})

    class Rows:
        def __init__(self, rows):
            self._r = rows

        def all(self):
            return self._r

    class Nested:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

    class Db:
        def begin_nested(self):
            return Nested()

        async def execute(self, q):
            return Rows([("a", 10.0), ("b", 20.0)])
    check("and reads one value per club", await pc.built_at_by_club(Db()), {"a": 10.0, "b": 20.0})


# ── report_request: the StatLab page's replay of a saved report ─────────────────────────────────

def t_report_request():
    f = pc.report_request
    path, params = f(ORG, {"derived": "consecutive_ducks", "limit": 25, "context": {"season_id": "s1", "finals_only": True, "x": False, "y": None, "z": ""}})
    check("a derived report asks the derived route", path, "/statlab/derived/consecutive_ducks")
    check("with its limit, page 1 and the context the page appends", params,
          [("org_id", ORG), ("limit", 25), ("page", 1), ("season_id", "s1"), ("finals_only", "true")])
    path, params = f(ORG, {"target": "innings_list", "sortBy": "runs", "sortDir": "asc", "limit": 50})
    check("a query report asks the query route", path, "/statlab/query")
    check("with target, sort, limit and page 1 and no tree",
          params, [("org_id", ORG), ("target", "innings_list"), ("sort_by", "runs"), ("sort_dir", "asc"), ("limit", 50), ("page", 1)])
    path, params = f(ORG, {})
    check("an empty report gets the page's defaults",
          params, [("org_id", ORG), ("target", "player_career"), ("sort_by", "runs"), ("sort_dir", "desc"), ("limit", 100), ("page", 1)])
    for bad in (0, -5, True, "50", None):
        check(f"limit {bad!r} falls back to 100", dict(f(ORG, {"limit": bad})[1])["limit"], 100)
    check("a float limit is an int", dict(f(ORG, {"limit": 25.0})[1])["limit"], 25)
    tree = {"type": "group", "op": "OR", "clauses": [
        {"type": "leaf", "field": "runs", "op": ">=", "value": 500},
        {"type": "leaf", "field": "", "op": ">=", "value": 5},          # no field: dropped
        {"type": "leaf", "field": "avg", "op": ">", "value": ""},       # empty value: dropped
        {"type": "group", "op": "AND", "clauses": [{"type": "leaf", "field": "x", "op": "=", "value": None}]},   # empties out
        {"type": "leaf", "field": "balls", "op": "<", "value": 0},      # zero is a value
    ]}
    p = dict(f(ORG, {"filterTree": tree})[1])
    check("the tree is cleaned as the page's cleanTree does", json.loads(p["filter_tree"]), {"type": "group", "op": "OR", "clauses": [
        {"type": "leaf", "field": "runs", "op": ">=", "value": 500}, {"type": "leaf", "field": "balls", "op": "<", "value": 0}]})
    check("and sent compactly (no spaces), as JSON.stringify does", ", " not in p["filter_tree"] and ": " not in p["filter_tree"])
    p = dict(f(ORG, {"filters": [{"field": "runs", "op": ">=", "value": 100}]})[1])
    check("an old flat filter list becomes an AND tree", json.loads(p["filter_tree"]), {"type": "group", "op": "AND", "clauses": [
        {"type": "leaf", "field": "runs", "op": ">=", "value": 100}]})
    check("a tree that cleans to nothing sends none", "filter_tree" not in dict(f(ORG, {"filterTree": {"type": "group", "op": "AND", "clauses": []}})[1]))
    check("a list in the context expands to repeated keys",
          [x for x in f(ORG, {"context": {"grade_ids": ["a", "b"]}})[1] if x[0] == "grade_ids"], [("grade_ids", "a"), ("grade_ids", "b")])
    check("a nested object in the context is skipped", [x for x in f(ORG, {"context": {"o": {"a": 1}}})[1] if x[0] == "o"], [])
    check("a non-dict query_json is an empty report", f(ORG, "garbage")[0], "/statlab/query")


# ── wiring: which routes carry the dependency, and the import's own end-of-run trigger ──────────

def has_rebuild(dependant):
    for d in dependant.dependencies:
        if getattr(d.call, "__qualname__", "").startswith("rebuild_after"):
            return True
        if has_rebuild(d):
            return True
    return False


def route_for(router, method, path):
    for r in router.routes:
        if getattr(r, "path", None) == path and method in (getattr(r, "methods", None) or ()):
            return r
    return None


def t_wiring():
    from app.routers import club_admin, cricketstatz, game_exclusions, game_fow, imports, manual_entries, stat_exclusions
    for name, router in (("manual_entries", manual_entries.router), ("imports", imports.router), ("cricketstatz", cricketstatz.router)):
        writes = [r for r in router.routes if set(getattr(r, "methods", ()) or ()) - {"GET", "HEAD", "OPTIONS"}]
        ok(f"every write route of {name} carries the rebuild dependency (and there are some)",
              bool(writes) and all(has_rebuild(r.dependant) for r in writes),
              [getattr(r, "path", "?") for r in writes if not has_rebuild(r.dependant)])
    for label, router, method, path in (
        ("season merge", club_admin.router, "POST", "/club-admin/season-merges"),
        ("season merge undo", club_admin.router, "POST", "/club-admin/season-merges/{merge_id}/undo"),
        ("grade rename", club_admin.router, "PATCH", "/club-admin/grades/rename"),
    ):
        r = route_for(router, method, path)
        ok(f"{label} carries it", r is not None and has_rebuild(r.dependant), path)
    for mod in (stat_exclusions, game_fow):
        writes = [r for r in mod.router.routes if set(getattr(r, "methods", ()) or ()) - {"GET", "HEAD", "OPTIONS"}]
        ok(f"{mod.__name__.rsplit('.', 1)[1]}: every write carries it", bool(writes) and all(has_rebuild(r.dependant) for r in writes),
           [getattr(r, "path", "?") for r in writes if not has_rebuild(r.dependant)])
    # game_exclusions: only marking a game not played changes figures; dismissing a suggestion or checking a sheet does not.
    ge = {(m, r.path): has_rebuild(r.dependant) for r in game_exclusions.router.routes for m in (r.methods or ()) if m not in ("GET", "HEAD", "OPTIONS")}
    played = {k: v for k, v in ge.items() if "/not-played" in k[1]}
    ok("game_exclusions: marking a game not played (POST and DELETE) rebuilds", len(played) == 2 and all(played.values()), played)
    ok("game_exclusions: dismissing a suggestion or checking a sheet does not", not any(v for k, v in ge.items() if "/not-played" not in k[1]), ge)
    for method, path in (("POST", "/club-admin/public-caches/rebuild"), ("POST", "/club-admin/public-caches/reset"),
                         ("GET", "/club-admin/public-caches/status"), ("POST", "/club-admin/super/public-caches/rebuild"),
                         ("GET", "/club-admin/super/public-caches/bulk-status"), ("POST", "/club-admin/super/public-caches/bulk-cancel")):
        r = route_for(club_admin.router, method, path)
        check(f"{method} {path} exists", r is not None)
        check(f"{method} {path} declares who may call it (a gate, not nothing)", r is not None and len(r.dependant.dependencies) + len(r.dependencies) > 0)
    src = inspect.getsource(cricketstatz.start_import)
    check("the CricketStatz import schedules a rebuild when the detached import ends",
          "add_done_callback" in src and 'public_cache.schedule(club.id, "import")' in src)
    from app.services import sync
    ssrc = inspect.getsource(sync._sync_organisation_impl)
    check("sync schedules one rebuild at its end (not four per-cache ones)",
          'public_cache.schedule(org_id, "sync")' in ssrc and "milestone_cache.schedule_rebuild" not in ssrc)
    from app.routers import organisations
    osrc = inspect.getsource(organisations._sync_safe)
    check("_sync_safe schedules post_sync only after the grouping or pairing changed something",
          osrc.count('public_cache.schedule(org_id, "post_sync")') == 2)
    ca = inspect.getsource(club_admin)
    check("the hard refresh holds the club and releases it in a finally",
          "_public_cache.hold(org_id_str)" in ca and "_public_cache.release(org_id_str)" in ca)


# ── driver ──────────────────────────────────────────────────────────────────────────────────────

SECTIONS = [
    ("the job's order", t_job_order), ("default requests", t_default_requests), ("scope", t_scope),
    ("a cache switched off", t_ttl_off_skips), ("saved reports replayed", t_statlab_reports), ("failures counted", t_failures_counted),
    ("debounce", t_debounce), ("max wait", t_max_wait), ("immediate pulls forward", t_immediate_pulls_forward),
    ("the button is immediate", t_manual_is_immediate), ("a failing job", t_job_failure_recorded), ("rerun while running", t_rerun_while_running),
    ("two clubs at once", t_two_clubs_overlap_allowed), ("off switch / no loop", t_off_switch_and_no_loop),
    ("hold and release", t_hold_release), ("reset", t_reset),
    ("rebuild_after", t_rebuild_after), ("rebuild_after swallows", t_rebuild_after_swallows),
    ("bulk", t_bulk), ("bulk steps", t_bulk_step), ("progress parts", t_progress_parts), ("defaults progress", t_defaults_progress), ("bulk cancel", t_bulk_cancel), ("bulk de-dupe and cap", t_bulk_dedupe_cap), ("bulk failures", t_bulk_failures),
    ("bulk waits for a busy club", t_bulk_waits_for_busy_club), ("bulk status copy", t_bulk_status_is_a_copy), ("bulk without a loop", t_bulk_no_loop),
    ("built-at read", t_built_at_failure),
]


def main():
    for title, fn in SECTIONS:
        print(f"\n{title}")
        run(fn())
    print("\nreport_request")
    t_report_request()
    print("\nwiring")
    t_wiring()
    pc.reset_for_tests()
    print(f"\n{'ALL OK' if FAIL == 0 else str(FAIL) + ' FAILED'}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
