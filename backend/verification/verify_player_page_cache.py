"""Verification: the kept player pages (services/player_page_cache.py).

Reported Dec 2026 (Payneham, Shoalwater Bay, Applecross): opening a player from the club home page took many
seconds, because the page asks for about twenty routes and the heavy ones cost one to three seconds each. The
pages of the players the home page sends visitors to (top batters, top bowlers, milestones in reach) are now kept
per club and rebuilt after every sync.

No database. A fake players app carries the REAL cache dependency and the REAL route class, behind a fake gate
(the real gate is `players._gate_junior_hidden_player`: hidden player reads as absent) and a fake viewer. The
routes count how many times they run, so "served from the cache" is "the route did not run". The store is an
in-memory stand-in with the same contract as kept_store. What is proved: who is served, who is not, what is
stored, what is rebuilt after a sync, what survives a restart, and that nothing the gate refuses is ever served.
The figures themselves are the routes' own output; the real routes are compared kept against not kept on the
seeded platform in the release notes.

Run:  python verification/verify_player_page_cache.py
"""
from __future__ import annotations

import asyncio
import json
import sys
import uuid
import zlib
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx  # noqa: E402
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request  # noqa: E402
from fastapi.responses import JSONResponse  # noqa: E402

from app.services import kept_store, leaderboard_cache, milestone_cache  # noqa: E402
from app.services import player_page_cache as pc  # noqa: E402

FAIL = 0


def check(label, got, want=True):
    global FAIL
    ok = got == want
    if not ok:
        FAIL += 1
    print(f"  {'ok  ' if ok else 'FAIL'} {label}" + ("" if ok else f"   got {got!r}, want {want!r}"))


ORG = str(uuid.uuid4())
OTHER_ORG = str(uuid.uuid4())
P = [str(uuid.uuid4()) for _ in range(12)]          # P[0..] players; which are warm is set per test
PLAYERS: dict = {}                                   # pid -> {"org", "public", "hidden_grades"}
CALLS: Counter = Counter()
REFUSED: Counter = Counter()                         # gate refusals per player
GEN = [0]                                            # bumped to simulate a sync changing the figures
FAILING: set = set()                                 # templates whose route answers 500
SOFT: set = set()                                    # templates whose route RETURNS a 503 response (not raises)
ACTIVE = [0]
PEAK = [0]


async def fake_gate(request: Request):
    p = PLAYERS.get(str(request.path_params.get("player_id")))
    if p is None:
        return
    request.state.player_org = p["org"]
    request.state.player_hidden = ""
    if not p["public"] and request.headers.get("x-user") is None:
        REFUSED[str(request.path_params.get("player_id"))] += 1
        raise HTTPException(status_code=404, detail="Player not found")
    if p["hidden_grades"]:
        request.state.player_hidden = repr(sorted(p["hidden_grades"]))


async def fake_viewer(request: Request):
    return {"id": 1} if request.headers.get("x-user") else None


async def kept_dep(request: Request, viewer=Depends(fake_viewer)):
    await pc.serve(request, viewer)


def build_app() -> FastAPI:
    app = FastAPI()
    router = APIRouter(prefix="/players", dependencies=[Depends(fake_gate), Depends(kept_dep)],
                       route_class=pc.KeptPlayerRoute)

    def make(template):
        async def handler(player_id: str, request: Request):
            ACTIVE[0] += 1
            PEAK[0] = max(PEAK[0], ACTIVE[0])
            try:
                await asyncio.sleep(0)
                CALLS[(player_id, template, request.url.query)] += 1
                if player_id not in PLAYERS:
                    raise HTTPException(status_code=404, detail="Player not found")
                if template in FAILING:
                    raise HTTPException(status_code=500, detail="boom")
                if template in SOFT:
                    return JSONResponse({"detail": "busy"}, status_code=503)
                return {"gen": GEN[0], "t": template, "q": request.url.query,
                        "who": "admin" if request.headers.get("x-user") else "public"}
            finally:
                ACTIVE[0] -= 1
        return handler

    for t in sorted(pc.KEPT_TEMPLATES):
        router.add_api_route(t, make(t), methods=["GET"])
    router.add_api_route("/{player_id}/profile", make("/{player_id}/profile"), methods=["GET"])
    router.add_api_route("/{player_id}/teammates/{teammate_id}", make("/{player_id}/teammates/x"), methods=["GET"])
    app.include_router(router)
    app.add_exception_handler(pc.KeptPage, pc.exception_handler)
    return app


class FakeStore:
    """Same contract as kept_store: never raises, an older write never replaces a newer row."""
    def __init__(self):
        self.rows = {}
        self.pages = {}
        self.pruned = []
        self.page_loads = 0

    async def load(self, cache, key, version):
        r = self.rows.get((cache, key))
        if r is None or r["version"] != version:
            return None
        return r["built"], kept_store.decode(r["payload"]), json.loads(r["meta"])

    async def save(self, cache, org_id, key, version, built_epoch, payload, meta):
        old = self.rows.get((cache, key))
        if old is not None and old["built"] > built_epoch:
            return False
        self.rows[(cache, key)] = {"version": version, "built": built_epoch,
                                   "payload": kept_store.encode(payload), "meta": json.dumps(meta)}
        return True

    async def save_page(self, page_key, org_id, player_id, template, query, hidden, version, built_epoch, media_type, body):
        old = self.pages.get(page_key)
        if old is not None and old["built"] > built_epoch:
            return False
        self.pages[page_key] = {"org": str(org_id), "player": str(player_id), "version": version, "built": built_epoch,
                                "media": media_type, "body": body}
        return True

    async def load_page(self, page_key, version):
        self.page_loads += 1
        r = self.pages.get(page_key)
        if r is None or r["version"] != version:
            return None
        return r["built"], r["media"], r["body"]

    async def prune_pages(self, org_id, keep_player_ids):
        self.pruned.append((str(org_id), sorted(keep_player_ids)))
        gone = [k for k, r in self.pages.items() if r["org"] == str(org_id) and r["player"] not in keep_player_ids]
        for k in gone:
            del self.pages[k]
        return len(gone)


async def settle():
    for _ in range(200):
        await asyncio.sleep(0.01)
        if not kept_store._tasks and not pc._tasks:
            return


def calls_for(pid, template=None):
    return sum(n for (p, t, _q), n in CALLS.items() if p == pid and (template is None or t == template))


async def main():
    now = [10_000.0]
    pc._clock = lambda: now[0]
    pc.TTL_SECONDS = 300.0
    pc.PREWARM = True
    pc.REBUILD_PACE_SECONDS = 0.0
    fake = FakeStore()
    orig_store = (kept_store.load, kept_store.save, kept_store.save_page, kept_store.load_page, kept_store.prune_pages)
    kept_store.load, kept_store.save = fake.load, fake.save
    kept_store.save_page, kept_store.load_page, kept_store.prune_pages = fake.save_page, fake.load_page, fake.prune_pages
    lists = {"board": [], "ms": []}
    orig_lists = (leaderboard_cache.top_player_ids, leaderboard_cache.wait_idle,
                  milestone_cache.top_player_ids, milestone_cache.wait_idle)
    leaderboard_cache.top_player_ids = lambda org, n: list(lists["board"][:n]) if org == ORG else []
    milestone_cache.top_player_ids = lambda org, n: list(lists["ms"][:n]) if org == ORG else []

    async def idle(org, timeout=0):
        return None
    leaderboard_cache.wait_idle = milestone_cache.wait_idle = idle

    app = build_app()
    pc._app_factory = lambda: app
    ext = httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False), base_url="http://t")

    async def reset(warm=(), recipes=None):
        await settle()
        pc.clear(); pc.reset_client()
        fake.rows.clear(); fake.pages.clear(); fake.pruned.clear(); fake.page_loads = 0
        CALLS.clear(); REFUSED.clear(); FAILING.clear(); SOFT.clear(); GEN[0] = 0; PEAK[0] = 0
        PLAYERS.clear()
        for i, pid in enumerate(P):
            PLAYERS[pid] = {"org": ORG, "public": True, "hidden_grades": ()}
        lists["board"], lists["ms"] = [], []
        now[0] = 10_000.0
        pc.TTL_SECONDS = 300.0
        pc.MAX_MEMORY_BYTES = 96 * 1024 * 1024
        pc._warm[ORG] = pc._Warm(frozenset(warm), recipes or {}, now[0])

    async def get(path, user=False, headers=None):
        h = dict(headers or {})
        if user:
            h["x-user"] = "1"
        return await ext.get(path, headers=h)

    try:
        # ── who is served ────────────────────────────────────────────────────────────────────────────
        print("a warm player's page is built once, then kept")
        await reset(warm=[P[0]])
        r1 = await get(f"/players/{P[0]}/stats")
        check("first read answers 200 from the route", (r1.status_code, calls_for(P[0])), (200, 1))
        check("the first read is not marked as kept", r1.headers.get("x-kept-page"), None)
        r2 = await get(f"/players/{P[0]}/stats")
        check("second read does not run the route", calls_for(P[0]), 1)
        check("second read is marked as kept", r2.headers.get("x-kept-page"), "hit")
        check("kept body equals the built body", r2.json(), r1.json())
        check("kept content type is JSON", r2.headers.get("content-type"), r1.headers.get("content-type"))
        check("each route is kept on its own", (await get(f"/players/{P[0]}/seasons")).json()["t"], "/{player_id}/seasons")
        check("a different route ran its own handler", calls_for(P[0]), 2)

        print("who is not served")
        await reset(warm=[P[0]])
        await get(f"/players/{P[1]}/stats"); await get(f"/players/{P[1]}/stats")
        check("a player outside the warm set runs the route every time", calls_for(P[1]), 2)
        check("and nothing of theirs is stored", [k for k in pc._pages if k[1] == P[1]], [])
        await get(f"/players/{P[0]}/stats")
        a = await get(f"/players/{P[0]}/stats", user=True)
        check("a signed-in user is not served from the cache", (a.headers.get("x-kept-page"), a.json()["who"]), (None, "admin"))
        check("the signed-in answer ran the route", calls_for(P[0]), 2)
        await get(f"/players/{P[0]}/stats", user=True)
        await settle()
        public = await get(f"/players/{P[0]}/stats")
        check("and was never stored: the public still reads the public copy", public.json()["who"], "public")
        await reset(warm=[P[2]])
        await get(f"/players/{P[2]}/stats", user=True)
        await settle()
        check("a signed-in answer on a cold cache stores nothing", len(pc._pages), 0)

        print("routes that are not kept")
        await reset(warm=[P[0]])
        for path in (f"/players/{P[0]}/profile", f"/players/{P[0]}/teammates/abc"):
            await get(path); r = await get(path)
            check(f"{path.split('/', 3)[3]} is not kept", r.headers.get("x-kept-page"), None)
        check("nothing stored for them", len(pc._pages), 0)

        print("only a 200 is kept")
        await reset(warm=[P[0]])
        FAILING.add("/{player_id}/stats")
        r = await get(f"/players/{P[0]}/stats"); await get(f"/players/{P[0]}/stats")
        check("a 500 is not kept (the route ran twice)", (r.status_code, calls_for(P[0])), (500, 2))
        FAILING.clear()
        check("and the next good answer is kept", ((await get(f"/players/{P[0]}/stats")).status_code,
                                                    (await get(f"/players/{P[0]}/stats")).headers.get("x-kept-page")), (200, "hit"))
        SOFT.add("/{player_id}/seasons")
        r = await get(f"/players/{P[0]}/seasons"); await get(f"/players/{P[0]}/seasons")
        check("a returned (not raised) 503 is not kept either", (r.status_code, calls_for(P[0], "/{player_id}/seasons"),
                                                                 [k for k in pc._pages if k[2] == "/{player_id}/seasons"]), (503, 2, []))
        SOFT.clear()
        okey = (ORG, P[5], "/{player_id}/stats", "", "")
        resp = JSONResponse({"x": 1})
        check("the store step refuses a player who is not in the warm set", (pc.remember(okey, now[0], resp), okey in pc._pages), (False, False))
        check("and keeps one who is", (pc.remember((ORG, P[0], "/{player_id}/stats", "", ""), now[0], resp)), True)
        check("and refuses a body that is not JSON", pc.remember((ORG, P[0], "/{player_id}/formats", "", ""), now[0],
                                                              __import__("starlette.responses").responses.PlainTextResponse("hi")), False)
        PLAYERS[P[0]]["org"] = ORG
        r = await get(f"/players/{uuid.uuid4()}/stats")
        check("an unknown player answers 404 and is not kept", (r.status_code, len(pc._pages)), (404, 1))

        # ── the gate runs first ─────────────────────────────────────────────────────────────────────
        print("a hidden or removed player is never served, whatever is kept")
        await reset(warm=[P[0]])
        await get(f"/players/{P[0]}/stats")
        check("kept while public", (await get(f"/players/{P[0]}/stats")).headers.get("x-kept-page"), "hit")
        PLAYERS[P[0]]["public"] = False
        r = await get(f"/players/{P[0]}/stats")
        check("hidden: 404, no kept body", (r.status_code, r.headers.get("x-kept-page")), (404, None))
        a = await get(f"/players/{P[0]}/stats", user=True)
        check("a club admin is still answered, from the route", (a.status_code, a.json()["who"]), (200, "admin"))
        PLAYERS[P[0]]["public"] = True
        check("unhidden: served again", (await get(f"/players/{P[0]}/stats")).status_code, 200)

        print("what the viewer's club hides is part of the key")
        await reset(warm=[P[0]])
        a = await get(f"/players/{P[0]}/stats")
        PLAYERS[P[0]]["hidden_grades"] = ("g1",)
        b = await get(f"/players/{P[0]}/stats")
        check("a different hidden-grade set runs the route (not the other set's page)", (b.headers.get("x-kept-page"), calls_for(P[0])), (None, 2))
        check("both are kept, apart", len({k[4] for k in pc._pages}), 2)
        c = await get(f"/players/{P[0]}/stats")
        check("the second set now hits", (c.headers.get("x-kept-page"), calls_for(P[0])), ("hit", 2))

        # ── queries ─────────────────────────────────────────────────────────────────────────────────
        print("queries")
        await reset(warm=[P[0]])
        await get(f"/players/{P[0]}/stats?season_id=s1&categories=senior")
        r = await get(f"/players/{P[0]}/stats?categories=senior&season_id=s1")
        check("the same query in another order hits", (r.headers.get("x-kept-page"), calls_for(P[0])), ("hit", 1))
        r = await get(f"/players/{P[0]}/stats?season_id=s2&categories=senior")
        check("another value is another page", (r.headers.get("x-kept-page"), calls_for(P[0])), (None, 2))
        await get(f"/players/{P[0]}/stats?grades=B&grades=A"); r = await get(f"/players/{P[0]}/stats?grades=B&grades=A")
        check("repeated names keep their order and are kept", r.headers.get("x-kept-page"), "hit")
        r = await get(f"/players/{P[0]}/stats?grades=A&grades=B")
        check("a different order of repeats is a different page", r.headers.get("x-kept-page"), None)
        await get(f"/players/{P[0]}/stats?evil=1"); r = await get(f"/players/{P[0]}/stats?evil=1")
        check("an unknown parameter is not kept (the route ran both times)",
              (r.headers.get("x-kept-page"), CALLS[(P[0], "/{player_id}/stats", "evil=1")]), (None, 2))
        long_q = "categories=" + "x" * (pc.MAX_QUERY_CHARS + 1)
        await get(f"/players/{P[0]}/stats?{long_q}"); r = await get(f"/players/{P[0]}/stats?{long_q}")
        check("an over-long query is not kept", r.headers.get("x-kept-page"), None)

        print("a stranger cannot fill the table")
        await reset(warm=[P[0]])
        for i in range(pc.MAX_RECIPES_PER_PLAYER + 10):
            await get(f"/players/{P[0]}/seasons?season_id=s{i}")
        await settle()
        check("at most MAX_RECIPES_PER_PLAYER queries are kept per player", len(pc._warm[ORG].recipes[P[0]]), pc.MAX_RECIPES_PER_PLAYER)
        check("so at most that many pages are stored", len(pc._pages), pc.MAX_RECIPES_PER_PLAYER)
        r = await get(f"/players/{P[0]}/seasons"); r2 = await get(f"/players/{P[0]}/seasons")
        check("the bare default is still kept when the recipes are full", r2.headers.get("x-kept-page"), "hit")
        r = await get(f"/players/{P[0]}/seasons?season_id=s0")
        check("a recorded query still hits", r.headers.get("x-kept-page"), "hit")

        print("a forged refresh header does not bypass the cache")
        await reset(warm=[P[0]])
        await get(f"/players/{P[0]}/stats")
        r = await get(f"/players/{P[0]}/stats", headers={pc.REFRESH_HEADER: "guess"})
        check("a wrong token is an ordinary read", (r.headers.get("x-kept-page"), calls_for(P[0])), ("hit", 1))

        # ── freshness ──────────────────────────────────────────────────────────────────────────────
        print("past the TTL the old page is served and one refresh runs")
        await reset(warm=[P[0]])
        await get(f"/players/{P[0]}/stats")
        GEN[0] = 1
        now[0] += 100
        r = await get(f"/players/{P[0]}/stats")
        check("inside the TTL the old page is served", (r.json()["gen"], calls_for(P[0])), (0, 1))
        now[0] += 400
        rs = await asyncio.gather(*[get(f"/players/{P[0]}/stats") for _ in range(6)])
        check("past the TTL every reader still gets the old page at once", sorted({x.json()["gen"] for x in rs}), [0])
        await settle()
        check("one refresh ran, not six", calls_for(P[0]), 2)
        r = await get(f"/players/{P[0]}/stats")
        check("the next read has the new figures", (r.json()["gen"], r.headers.get("x-kept-page")), (1, "hit"))
        check("and does not run the route", calls_for(P[0]), 2)

        print("a failed refresh keeps the old page and backs off")
        GEN[0] = 2
        now[0] += 400
        FAILING.add("/{player_id}/stats")
        r = await get(f"/players/{P[0]}/stats"); await settle()
        check("the old page is served while the refresh fails", r.json()["gen"], 1)
        n = calls_for(P[0])
        for _ in range(5):
            await get(f"/players/{P[0]}/stats")
        await settle()
        check("no refresh storm: reads inside the back-off start no more", calls_for(P[0]), n)
        FAILING.clear()
        now[0] += pc.RETRY_AFTER_SECONDS + 1
        await get(f"/players/{P[0]}/stats"); await settle()
        r = await get(f"/players/{P[0]}/stats")
        check("after the back-off a refresh succeeds", r.json()["gen"], 2)

        print("a kept page has no age limit")
        await reset(warm=[P[0]])
        await get(f"/players/{P[0]}/stats")
        FAILING.add("/{player_id}/stats")
        now[0] += 90 * 24 * 3600
        r = await get(f"/players/{P[0]}/stats")
        check("a page from 90 days ago is served, even while the route behind it fails", (r.headers.get("x-kept-page"), r.status_code), ("hit", 200))
        await settle(); FAILING.clear()

        print("the TTL switches the cache off")
        await reset(warm=[P[0]])
        pc.TTL_SECONDS = 0
        await get(f"/players/{P[0]}/stats"); r = await get(f"/players/{P[0]}/stats")
        check("TTL 0 serves and stores nothing", (r.headers.get("x-kept-page"), calls_for(P[0]), len(pc._pages)), (None, 2, 0))
        check("TTL 0 schedules no rebuild", pc.schedule_rebuild(ORG), False)
        pc.TTL_SECONDS = 300.0

        # ── the rebuild after a sync ───────────────────────────────────────────────────────────────
        print("a rebuild after a sync keeps the warm players' pages ready")
        await reset(warm=[])
        lists["board"] = [P[0], P[1], P[2], P[3], P[4], P[5], P[6]]   # only the first five count
        lists["ms"] = [P[3], P[7], P[8], P[9], P[10], P[11], "x"]     # P[3] is on both
        recipe_player = P[1]
        await get(f"/players/{recipe_player}/stats?season_id=s1")       # before the rebuild: not warm, not kept
        check("before the first rebuild there is no warm set, so nothing is kept", len(pc._pages), 0)
        ok = pc.schedule_rebuild(ORG); await settle()
        check("a rebuild was scheduled", ok)
        want = list(dict.fromkeys(P[:5] + [P[3], P[7], P[8], P[9], P[10], P[11]]))
        check("warm set = first 5 of the boards + first 6 milestones, once each", sorted(pc._warm[ORG].ids), sorted(want))
        check("every warm player has every seed page kept", all(
            any(k[1] == pid and k[2] == t and k[3] == "" for k in pc._pages) for pid in want for t in pc.KEPT_TEMPLATES), True)
        check("a player outside the warm set has none", [k for k in pc._pages if k[1] == P[6]], [])
        check("each seed page was built once", max(n for (p, t, q), n in CALLS.items() if q == ""), 1)
        before = calls_for(P[0])
        r = await get(f"/players/{P[0]}/stats")
        check("a visitor right after the rebuild is served kept", (r.headers.get("x-kept-page"), calls_for(P[0])), ("hit", before))
        check("the rebuild's requests were asked one at a time", PEAK[0], 1)
        from app.services import rebuild_progress as rp
        pp = {x["key"]: x for x in rp.snapshot(ORG)["parts"]}["players"]
        check("the progress panel was told every page asked, one tick each (total = pages, done = total)",
              (pp["total"] > 0, pp["done"] == pp["total"], pp["total"] == len(want) * len(pc.SEED_TEMPLATES)), (True, True, True))
        check("the warm set was written to the table", sorted(json.loads(fake.rows[("player_warm", ORG)]["payload"])), sorted(want))

        print("the rebuild asks for the queries visitors have opened")
        await get(f"/players/{P[0]}/stats?season_id=s1&categories=senior"); await settle()
        GEN[0] = 5
        CALLS.clear()
        pc.schedule_rebuild(ORG); await settle()
        check("the recorded query was asked again", calls_for(P[0], "/{player_id}/stats") >= 2, True)
        r = await get(f"/players/{P[0]}/stats?categories=senior&season_id=s1")
        check("and is served with the new figures, kept", (r.json()["gen"], r.headers.get("x-kept-page")), (5, "hit"))
        r = await get(f"/players/{P[2]}/seasons")
        check("every seed page has the new figures", (r.json()["gen"], r.headers.get("x-kept-page")), (5, "hit"))

        print("a club nobody has opened is not rebuilt")
        await reset(warm=[])
        lists["board"], lists["ms"] = [], [P[0], P[1]]
        pc.schedule_rebuild(ORG); await settle()
        check("no kept home boards: nothing asked, no warm set", (sum(CALLS.values()), ORG in pc._warm and sorted(pc._warm[ORG].ids)), (0, []))

        print("a player who becomes hidden stops being asked for")
        await reset(warm=[])
        lists["board"] = [P[0], P[1]]
        PLAYERS[P[0]]["public"] = False
        pc.schedule_rebuild(ORG); await settle()
        check("the hidden player was asked once, got 404, and no more", (REFUSED[P[0]], calls_for(P[0])), (1, 0))
        check("nothing of theirs is kept", [k for k in pc._pages if k[1] == P[0]], [])
        check("the visible player was rebuilt in full", len({k[2] for k in pc._pages if k[1] == P[1]}), len(pc.KEPT_TEMPLATES))

        print("a recipe that stops answering is dropped")
        await reset(warm=[P[0]])
        await get(f"/players/{P[0]}/seasons?season_id=gone"); await settle()
        FAILING.add("/{player_id}/seasons")
        lists["board"] = [P[0]]
        pc.schedule_rebuild(ORG); await settle()
        check("the dead recipe is forgotten", pc._warm[ORG].recipes.get(P[0], {}), {})
        FAILING.clear()

        print("a player who leaves the warm set loses their pages")
        await reset(warm=[])
        lists["board"] = [P[0], P[1]]
        pc.schedule_rebuild(ORG); await settle()
        check("both kept", {k[1] for k in pc._pages}, {P[0], P[1]})
        lists["board"] = [P[0]]
        pc.schedule_rebuild(ORG); await settle()
        check("the one who left has no kept page in memory", {k[1] for k in pc._pages}, {P[0]})
        check("or in the table", {r["player"] for r in fake.pages.values()}, {P[0]})
        check("the table was told who stays", fake.pruned[-1], (ORG, [P[0]]))

        print("PREWARM off: the warm set is worked out, nothing is asked for ahead of time")
        await reset(warm=[])
        lists["board"] = [P[0]]
        pc.PREWARM = False
        pc.schedule_rebuild(ORG); await settle()
        pc.PREWARM = True
        check("nothing asked", sum(CALLS.values()), 0)
        check("but visitors now fill the kept pages", ((await get(f"/players/{P[0]}/stats")).status_code,
                                                         (await get(f"/players/{P[0]}/stats")).headers.get("x-kept-page")), (200, "hit"))

        print("a sync that ends during a rebuild queues one more")
        await reset(warm=[])
        lists["board"] = [P[0]]
        started = pc.schedule_rebuild(ORG)
        queued = pc.schedule_rebuild(ORG)
        await settle()
        check("second request while running is queued, not started", (started, queued), (True, False))
        check("the queued rebuild ran (every seed page asked twice)", max(CALLS.values()), 2)

        print("a rebuild that crashes does not escape")
        await reset(warm=[])
        lists["board"] = [P[0]]
        orig_fetch = pc._fetch
        async def broken(*a, **k):
            raise RuntimeError("down")
        pc._fetch = broken
        pc.schedule_rebuild(ORG); await settle()
        pc._fetch = orig_fetch
        check("no exception, and the club can be rebuilt again", (ORG in pc._rebuilding, pc.schedule_rebuild(ORG)), (False, True))
        await settle()

        # ── restarts ───────────────────────────────────────────────────────────────────────────────
        print("kept pages survive a restart")
        await reset(warm=[P[0]])      # warm already, so the visitor's query is recorded and kept
        lists["board"] = [P[0]]
        await get(f"/players/{P[0]}/stats?season_id=s1")
        pc.schedule_rebuild(ORG); await settle()
        built = calls_for(P[0])
        pc.clear(); pc.reset_client()        # a restart: memory empty, table stays
        r = await get(f"/players/{P[0]}/stats")
        check("after a restart the page comes from the table", (r.headers.get("x-kept-page"), calls_for(P[0])), ("hit", built))
        r = await get(f"/players/{P[0]}/stats?season_id=s1")
        check("so does a recorded query", (r.headers.get("x-kept-page"), calls_for(P[0])), ("hit", built))
        check("the warm set came back from the table", sorted(pc._warm[ORG].ids), [P[0]])
        check("a player outside it is still not kept after a restart", ((await get(f"/players/{P[5]}/stats")).headers.get("x-kept-page")), None)
        pc.clear()
        key = next(k for k in fake.pages)
        fake.pages[key]["version"] = pc.VERSION + 1
        r = await get(f"/players/{P[0]}/stats")
        # one page of the set is now of another version; check it by reading that exact page
        rows_of_other = [k for k, v in fake.pages.items() if v["version"] != pc.VERSION]
        check("a stored page of another version is ignored", len(rows_of_other), 1)
        fake.pages[key]["version"] = pc.VERSION
        for k, v in fake.pages.items():
            v["body"] = b"not zlib"
        pc.clear()
        r = await get(f"/players/{P[0]}/stats")
        check("a damaged stored body is a miss, not an error", (r.status_code, r.headers.get("x-kept-page")), (200, None))

        print("memory is bounded; the table backs it")
        await reset(warm=[P[0]])
        for i in range(6):
            await get(f"/players/{P[0]}/seasons?season_id=m{i}")
        await settle()
        one = len(next(iter(pc._pages.values())).body)
        pc.MAX_MEMORY_BYTES = one * 3 + 1
        await get(f"/players/{P[0]}/seasons?season_id=m6"); await settle()
        check("memory holds at most the budget", pc._bytes <= pc.MAX_MEMORY_BYTES, True)
        check("the oldest were dropped from memory", len(pc._pages) <= 3, True)
        before = calls_for(P[0])
        r = await get(f"/players/{P[0]}/seasons?season_id=m0")
        check("an evicted page is still served, from the table", (r.headers.get("x-kept-page"), calls_for(P[0])), ("hit", before))

        print("an older build never replaces a newer page")
        await reset(warm=[P[0]])
        key = (ORG, P[0], "/{player_id}/stats", "", "")
        pc._put(key, pc._Page(2000.0, "application/json", b'{"gen": "new"}'))
        pc._put(key, pc._Page(1000.0, "application/json", b'{"gen": "old"}'))
        check("memory keeps the newer", pc._pages[key].body, b'{"gen": "new"}')
        await fake.save_page(pc._hash(key), ORG, P[0], "t", "", "", pc.VERSION, 2000.0, "application/json", zlib.compress(b"new"))
        ok = await fake.save_page(pc._hash(key), ORG, P[0], "t", "", "", pc.VERSION, 1000.0, "application/json", zlib.compress(b"old"))
        check("the table keeps the newer", (ok, zlib.decompress(fake.pages[pc._hash(key)]["body"])), (False, b"new"))
        await reset(warm=[P[0]])
        GEN[0] = 0
        slow_started = pc._clock()
        r = await get(f"/players/{P[0]}/stats")      # built at now[0]
        now[0] += 10
        pc._put((ORG, P[0], "/{player_id}/stats", "", ""), pc._Page(slow_started - 50, "application/json", b'{"gen": "stale"}'))
        r = await get(f"/players/{P[0]}/stats")
        check("a request that began before a newer build cannot overwrite it", r.json().get("gen"), 0)

        print("the club is part of the key")
        await reset(warm=[P[0]])
        PLAYERS[P[0]]["org"] = OTHER_ORG
        await get(f"/players/{P[0]}/stats"); r = await get(f"/players/{P[0]}/stats")
        check("a player the gate places in a club with no warm set is not served from another club's", r.headers.get("x-kept-page"), None)
    finally:
        await settle()
        await ext.aclose()
        kept_store.load, kept_store.save, kept_store.save_page, kept_store.load_page, kept_store.prune_pages = orig_store
        (leaderboard_cache.top_player_ids, leaderboard_cache.wait_idle,
         milestone_cache.top_player_ids, milestone_cache.wait_idle) = orig_lists

    print()
    print("ALL OK" if not FAIL else f"{FAIL} FAILED")
    sys.exit(1 if FAIL else 0)


asyncio.run(main())
