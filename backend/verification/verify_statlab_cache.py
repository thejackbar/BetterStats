"""Verification: the kept StatLab answers (services/statlab_cache.py).

`/statlab/query` and `/statlab/derived/{name}` (and so every saved StatLab report, which the page replays as one
of them) are kept per club and per request, rebuilt in the background after each sync, and no reader waits once an
answer exists: the same behaviour as the Records page (verify_records_cache.py) and the home boards.

No database: the two builders are replaced by counters, so this proves the cache and the per-request pass the
routes apply to a kept payload (the players a club hides), not the figures. The figures are the routes' own
output, compared against the previous implementation on a seeded platform in the release notes.

Run:  python verification/verify_statlab_cache.py
"""
from __future__ import annotations

import asyncio
import json
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi import HTTPException, Request  # noqa: E402

from app.routers import statlab as R  # noqa: E402
from app.services import kept_store, statlab_cache as scache  # noqa: E402

FAIL = 0


def check(label, got, want=True):
    global FAIL
    ok = got == want
    if not ok:
        FAIL += 1
    print(f"  {'ok  ' if ok else 'FAIL'} {label}" + ("" if ok else f"   got {got!r}, want {want!r}"))


SID = "6f1b3c52-8f6a-4d0e-9b8e-0c6a9e7d1a11"
GID = "0a7d44a1-1c77-4c63-8a0e-5d6f8b2d9c10"
HID = "9d9d1c3a-0f43-4b86-a5f7-2f0c8e1b7a55"     # a junior grade a club hides from the public

BASE = dict(target="player_career", sort_by="runs", sort_dir="desc", limit=100, page=1, filters=[],
            filter_tree=None, ctx={}, categories=None, formats=None, competitions=None)
DBASE = dict(name="consecutive_ducks", limit=100, page=1, ctx={}, categories=None, formats=None, competitions=None)


class Stub:
    def __init__(self):
        self.builds = 0
        self.delay = 0.0
        self.fail = None          # an exception to raise
        self.empty = False
        self.gen = 0
        self.calls = []
        self.active = 0
        self.peak = 0

    async def _run(self, kind, kw):
        self.builds += 1
        self.calls.append((kind, kw))
        self.active += 1
        self.peak = max(self.peak, self.active)
        try:
            if self.delay:
                await asyncio.sleep(self.delay)
        finally:
            self.active -= 1
        if self.fail is not None:
            raise self.fail

    def _payload(self, page):
        rows = [] if self.empty else [{"player_id": "p1", "gen": self.gen, "runs": 900},
                                      {"player_id": "p2", "gen": self.gen, "runs": 800}]
        return {"rows": rows, "has_more": False, "page": page, "scope": {"active": False, "gen": self.gen}}

    async def query(self, db, org, **kw):
        await self._run("query", dict(kw, org=org))
        return self._payload(kw["page"])

    async def derived(self, db, org, **kw):
        await self._run("derived", dict(kw, org=org))
        return self._payload(kw["page"])


class FakeStore:
    """The kept table, in a dict. Values go through the real codec so a type it cannot keep shows up here."""
    def __init__(self):
        self.rows = {}
        self.saves = 0

    async def load(self, cache, key, version):
        r = self.rows.get((cache, key))
        if r is None or r["version"] != version:
            return None
        return r["built"], kept_store.decode(r["payload"]), json.loads(r["meta"])

    async def save(self, cache, org_id, key, version, built_epoch, payload, meta):
        old = self.rows.get((cache, key))
        if old is not None and old["built"] > built_epoch:
            return False
        self.saves += 1
        self.rows[(cache, key)] = {"org": str(org_id), "version": version, "built": built_epoch,
                                   "payload": kept_store.encode(payload), "meta": json.dumps(meta)}
        return True

    async def load_meta(self, cache, org_id, version):
        got = [(k[1], r) for k, r in self.rows.items()
               if k[0] == cache and r["org"] == str(org_id) and r["version"] == version]
        got.sort(key=lambda t: -t[1]["built"])
        return [(k, json.loads(r["meta"])) for k, r in got]

    async def forget(self, cache, key):
        self.rows.pop((cache, key), None)


class FakeSession:
    pass


class _Maker:
    def __call__(self):
        return self

    async def __aenter__(self):
        return FakeSession()

    async def __aexit__(self, *a):
        return False


async def settle():
    for _ in range(200):
        await asyncio.sleep(0.01)
        if not scache._tasks and not kept_store._tasks:
            return


class Hiding:
    def __init__(self, ids=(), players=(), active=False):
        self.grade_ids = tuple(ids)
        self.player_ids = set(players)
        self.active = active


def request(query: str = "org_id=org-A") -> Request:
    return Request({"type": "http", "method": "GET", "headers": [], "query_string": query.encode()})


async def main():
    stub = Stub()
    now = [1000.0]
    saved = (R.build_query, R.build_derived, scache._clock, scache.TTL_SECONDS,
             kept_store.load, kept_store.save, kept_store.load_meta, kept_store.forget)
    R.build_query, R.build_derived = stub.query, stub.derived
    scache._clock = lambda: now[0]
    scache.TTL_SECONDS = 300.0
    import app.models.db as dbmod
    saved_maker = dbmod.async_session_maker
    dbmod.async_session_maker = _Maker()
    fake = FakeStore()
    kept_store.load, kept_store.save, kept_store.load_meta, kept_store.forget = (
        fake.load, fake.save, fake.load_meta, fake.forget)
    s = FakeSession()

    async def reset():
        """Memory and table both empty, after any write still on its way has landed (as in a fresh process)."""
        await settle()
        scache.clear(); fake.rows.clear()

    async def read(kind="query", org="org-A", hidden=(), **over):
        base = dict(BASE if kind == "query" else DBASE)
        base.update(over)
        return await scache.get(s, kind, org, hidden_grade_ids=hidden, **base)

    try:
        print("which requests are kept")
        check("the default query and derived request are kept",
              (scache.cacheable("query", **BASE), scache.cacheable("derived", **DBASE)), (True, True))
        check("a season, grade, list, text and number context is kept", scache.cacheable("query", **dict(
            BASE, ctx={"season_id": SID, "grade_id": GID, "season_ids": [SID], "grade_names": ["A Grade"],
                       "min_year": 2020, "finals_only": True, "opposition": "Bees"})), True)
        check("a filter tree and flat filters are kept", scache.cacheable("query", **dict(
            BASE, filter_tree={"type": "group", "op": "AND", "clauses": []}, filters=["runs>=50"])), True)
        for label, kind, q in (
                ("an unknown kind", "nope", BASE),
                ("a limit over StatLab's own cap", "query", dict(BASE, limit=501)),
                ("a limit of zero", "query", dict(BASE, limit=0)),
                ("a page that is far out", "query", dict(BASE, page=51)),
                ("a sort that is not text", "query", dict(BASE, sort_by=None)),
                ("a direction that is not asc or desc", "query", dict(BASE, sort_dir="sideways")),
                ("a season id that is not a UUID", "query", dict(BASE, ctx={"season_id": "nope"})),
                ("a season list holding a non-UUID", "query", dict(BASE, ctx={"season_ids": [SID, "x"]})),
                ("a player id that is not a UUID", "query", dict(BASE, ctx={"player_id": "x"})),
                ("a context text that is too long", "query", dict(BASE, ctx={"opposition": "x" * 301})),
                ("a context with too many keys", "query", dict(BASE, ctx={f"k{i}": 1 for i in range(41)})),
                ("a categories text that is too long", "query", dict(BASE, categories="x" * 301)),
                ("more than twenty flat filters", "query", dict(BASE, filters=["a"] * 21)),
                ("a filter tree that is too big", "query", dict(BASE, filter_tree={"x": "y" * 21000})),
                ("'on this day' in the context", "query", dict(BASE, ctx={"on_this_day": True})),
                ("'on this day' inside the tree", "query", dict(BASE, filter_tree={"type": "leaf", "field": "on_this_day"})),
                ("'on this day' on a derived report", "derived", dict(DBASE, ctx={"on_this_day": True})),
                ("a derived name that is too long", "derived", dict(DBASE, name="x" * 301))):
            check(f"{label} is not kept", scache.cacheable(kind, **q), False)
        check("'on this day' switched off is kept (it reads no date)",
              scache.cacheable("query", **dict(BASE, ctx={"on_this_day": False})), True)

        print("first read builds, later reads do not")
        await reset(); stub.builds = 0
        a = await read()
        check("first read built once", stub.builds, 1)
        await settle(); stub.builds = 0
        await read()
        check("second read built nothing", stub.builds, 0)
        a["rows"][0]["runs"] = 1
        check("a caller's edits never reach the kept payload", (await read())["rows"][0]["runs"], 900)
        await reset(); stub.builds = 0
        await read(); await read(target="innings_list"); await read(sort_by="wickets"); await read(sort_dir="asc")
        await read(limit=50); await read(page=2); await read(filters=["runs>=50"])
        await read(filter_tree={"type": "leaf", "field": "runs", "op": ">=", "value": 50})
        await read(ctx={"season_id": SID}); await read(ctx={"finals_only": True}); await read(categories="senior")
        await read(formats="t20"); await read(competitions="c1"); await read(hidden=[HID]); await read(org="org-B")
        await read("derived"); await read("derived", name="other"); await read("derived", limit=50)
        await read("derived", ctx={"season_id": SID})
        check("every argument, a hidden grade, another club and each kind are their own entry", stub.builds, 19)
        before = stub.builds
        await read(categories=""); await read(ctx={}); await read(filters=[])
        check("an unset argument and an empty one are the same entry", stub.builds, before)

        print("the same request written two ways is one entry")
        await reset(); stub.builds = 0
        await read(filter_tree={"type": "leaf", "field": "runs", "op": ">=", "value": 50})
        await read(filter_tree={"value": 50, "op": ">=", "field": "runs", "type": "leaf"})
        await read(ctx={"season_id": SID, "finals_only": True})
        await read(ctx={"finals_only": True, "season_id": SID})
        await read(hidden=[uuid.UUID(HID)]); await read(hidden=[HID])
        check("a tree and a context in any key order, and a UUID or its text, share builds", stub.builds, 3)

        print("what is passed to each builder")
        await reset(); stub.builds = 0; stub.calls.clear()
        await read(target="player_season", sort_by="wickets", sort_dir="asc", limit=25, page=3, filters=["a>1"],
                   filter_tree={"type": "leaf"}, ctx={"season_id": SID, "season_ids": [SID, GID]},
                   categories="senior", formats="t20", competitions="c1", hidden=[HID])
        await read("derived", name="nm", limit=30, page=2, ctx={"min_games": 3}, categories="junior", hidden=[HID])
        calls = {c[0]: c[1] for c in stub.calls}
        check("the query builder got every argument and the hidden grades as UUIDs",
              {k: v for k, v in calls["query"].items() if k != "org"},
              dict(target="player_season", sort_by="wickets", sort_dir="asc", limit=25, page=3, filters=["a>1"],
                   filter_tree={"type": "leaf"}, ctx={"season_id": SID, "season_ids": [SID, GID]},
                   categories="senior", formats="t20", competitions="c1", hidden_grade_ids=[uuid.UUID(HID)]))
        check("the derived builder got its own", {k: v for k, v in calls["derived"].items() if k != "org"},
              dict(name="nm", limit=30, page=2, ctx={"min_games": 3}, categories="junior", formats=None,
                   competitions=None, hidden_grade_ids=[uuid.UUID(HID)]))
        check("and the club", (calls["query"]["org"], calls["derived"]["org"]), ("org-A", "org-A"))

        print("a build may not change the request it was handed")
        class Mutating(Stub):
            async def query(self, db, org, **kw):
                kw["ctx"]["poisoned"] = 1
                kw["filters"].append("poisoned")
                kw["filter_tree"]["poisoned"] = 1
                return await super().query(db, org, **kw)
        R.build_query = Mutating().query
        await reset()
        await read(filters=["a"], filter_tree={"type": "leaf"}, ctx={"x": 1})
        spec = next(iter(scache._specs.values()))
        check("the stored request is as it was asked", (spec.args["ctx"], spec.args["filters"], spec.args["filter_tree"]),
              ({"x": 1}, ["a"], {"type": "leaf"}))
        R.build_query = stub.query

        print("ten readers on a cold request share one build")
        await reset(); stub.builds = 0; stub.delay = 0.05
        res = await asyncio.gather(*[read() for _ in range(10)])
        check("one build for ten readers", stub.builds, 1)
        check("all ten got rows", all(r["rows"] for r in res))
        stub.delay = 0.0

        print("past the TTL a reader gets the old payload at once and one rebuild runs behind it")
        await reset(); stub.builds = 0; stub.gen = 0
        await read(); await settle()
        stub.gen = 1; now[0] += 301; stub.delay = 0.05; stub.builds = 0
        t0 = asyncio.get_event_loop().time()
        old = await asyncio.gather(*[read() for _ in range(5)])
        waited = asyncio.get_event_loop().time() - t0
        check("expired readers were not made to wait", waited < 0.04, True)
        check("they got the previous payload", {r["rows"][0]["gen"] for r in old}, {0})
        await settle()
        check("exactly one rebuild ran for five readers", stub.builds, 1)
        check("the next read has the new payload", (await read())["rows"][0]["gen"], 1)
        stub.delay = 0.0

        print("an answer with no rows is returned but not kept")
        await reset(); stub.builds = 0; stub.empty = True
        r = await read(); await settle()
        check("the reader got the (empty) answer, page and scope", (r["rows"], r["page"], "scope" in r), ([], 1, True))
        check("it is not kept, remembered or stored", (len(scache._entries), len(scache._specs), len(fake.rows)), (0, 0, 0))
        await read(); check("so the next read builds again", stub.builds, 2)
        stub.empty = False
        await reset(); stub.builds = 0; stub.gen = 0
        await read(); await settle()
        stub.empty = True; now[0] += 301
        scache.schedule_rebuild("org-A"); await settle()
        check("a rebuild that finds nothing forgets the payload and the request", (len(scache._entries), len(scache._specs), len(fake.rows)), (0, 0, 0))
        stub.empty = False

        print("a request StatLab cannot run")
        await reset(); stub.builds = 0; stub.fail = ValueError("Unknown metric: nope")
        try:
            await read(); raised = None
        except ValueError as e:
            raised = str(e)
        check("the build's own error reaches the route", raised, "Unknown metric: nope")
        check("nothing is remembered for it", (len(scache._specs), len(scache._entries), len(fake.rows)), (0, 0, 0))
        stub.fail = None
        await read(); await settle()
        stub.fail = ValueError("Unknown metric: nope"); stub.gen = 3
        scache.schedule_rebuild("org-A"); await settle()
        check("a kept request that StatLab can no longer run is dropped by the rebuild, not retried after every sync",
              (len(scache._specs), len(scache._entries), len(fake.rows)), (0, 0, 0))
        stub.fail = None

        print("a failing build never reaches a reader past the first, and is retried after a back-off")
        await reset(); stub.builds = 0; stub.gen = 0
        await read(); await settle()
        stub.fail = RuntimeError("down"); now[0] += 301; stub.builds = 0
        r = await read(); await settle()
        check("the reader still got the old payload", r["rows"][0]["gen"], 0)
        check("one failed attempt was made", stub.builds, 1)
        await read(); await settle()
        check("not retried inside the back-off", stub.builds, 1)
        stub.fail = None; stub.gen = 2; now[0] += scache.RETRY_AFTER_SECONDS + 1
        await read(); await settle()
        check("retried after it, and the new payload is kept", (await read())["rows"][0]["gen"], 2)

        print("a sync finishing rebuilds every request the club has been asked for, newest first")
        await reset(); stub.builds = 0; stub.gen = 0
        await read(); now[0] += 1; await read(sort_by="wickets"); now[0] += 1; await read("derived"); now[0] += 1
        await read(org="org-B")
        stub.builds = 0; stub.gen = 7; stub.calls.clear(); now[0] += 1
        check("a rebuild was scheduled", scache.schedule_rebuild("org-A"), True)
        await settle()
        check("org-A's three requests were rebuilt, org-B's was not", stub.builds, 3)
        check("the most recently read first", [c[0] for c in stub.calls], ["derived", "query", "query"])
        check("a read sees the post-sync payload", (await read())["rows"][0]["gen"], 7)
        check("and built nothing", stub.builds, 3)
        check("org-B is still its old payload", (await read(org="org-B"))["rows"][0]["gen"], 0)
        stub.builds = 0
        check("a club nobody has asked about starts a look-up", scache.schedule_rebuild("org-Z"), True)
        await settle()
        check("and finds nothing to build", stub.builds, 0)

        print("a request nobody has read for a week is forgotten at the next rebuild")
        await reset(); stub.builds = 0
        await read(); await read(sort_by="wickets"); await settle()
        now[0] += scache.KNOWN_FOR_SECONDS - 100
        await read(sort_by="wickets"); await settle()      # this one is read again (and refreshed); the other is not
        now[0] += 200; stub.builds = 0
        scache.schedule_rebuild("org-A"); await settle()
        check("the one nobody read was dropped (memory, request and table); the other was rebuilt",
              (stub.builds, len(scache._specs), len(scache._entries), len(fake.rows)), (1, 1, 1, 1))

        print("a sync that ends while a rebuild runs queues exactly one more")
        await reset(); stub.builds = 0; stub.delay = 0.05; stub.gen = 0
        await read(); await settle(); stub.builds = 0
        scache.schedule_rebuild("org-A"); await asyncio.sleep(0.01)
        check("the second trigger was queued, not run alongside", scache.schedule_rebuild("org-A"), False)
        check("and so was the third", scache.schedule_rebuild("org-A"), False)
        await scache.wait_idle("org-A", 10)
        await settle()
        check("two rebuilds ran, not three", stub.builds, 2)
        stub.delay = 0.0

        print("background builds take one turn at a time")
        await reset(); stub.builds = 0; stub.delay = 0.03
        for i in range(4):
            await read(limit=10 + i)
        await settle(); stub.peak = 0
        await asyncio.gather(*[scache._refresh_key(k) for k in list(scache._specs)])
        check("never more than one background build at once", stub.peak, 1)
        stub.delay = 0.0

        print("a club may have at most MAX_KEYS_PER_ORG requests remembered; the oldest go first")
        await reset(); stub.builds = 0
        saved_cap = scache.MAX_KEYS_PER_ORG
        scache.MAX_KEYS_PER_ORG = 5
        for i in range(8):
            now[0] += 1; await read(limit=10 + i)
        await settle()
        check("five remain", len([k for k in scache._specs if k[1] == "org-A"]), 5)
        check("they are the newest", sorted(json.loads(k[2])["limit"] for k in scache._specs), [13, 14, 15, 16, 17])
        check("the oldest left the table too", len(fake.rows), 5)
        scache.MAX_KEYS_PER_ORG = saved_cap

        print("memory is bounded; an evicted payload is read back from the table")
        await reset(); stub.builds = 0
        await read(limit=10); await settle()
        one = max(e.size for e in scache._entries.values())
        saved_mem = scache.MAX_MEMORY_BYTES
        scache.MAX_MEMORY_BYTES = one * 3
        for i in range(1, 8):
            await read(limit=10 + i)
        await settle()
        check("memory holds about the budget", scache._bytes <= scache.MAX_MEMORY_BYTES + one, True)
        gone = [k for k in scache._specs if k not in scache._entries]
        check("some left memory but are still remembered", len(gone) > 0, True)
        stub.builds = 0
        again = await read(limit=json.loads(gone[0][2])["limit"])
        check("an evicted payload is served from the table, not rebuilt", (stub.builds, bool(again)), (0, True))
        scache.MAX_MEMORY_BYTES = saved_mem

        print("kept across a restart")
        await reset(); stub.builds = 0; stub.gen = 4
        await read(); await read("derived"); await read(sort_by="wickets"); await settle()
        scache.clear()          # a new process: memory empty, the table still there
        stub.builds = 0
        check("a read finds its payload in the table and builds nothing", ((await read())["rows"][0]["gen"], stub.builds), (4, 0))
        scache.clear(); stub.gen = 5; stub.builds = 0
        scache.schedule_rebuild("org-A"); await settle()
        check("the first rebuild after a restart re-reads which requests the club was asked for (all three)", stub.builds, 3)
        check("and the rebuilt payloads are the new ones", (await read())["rows"][0]["gen"], 5)
        for r in fake.rows.values():
            r["built"] -= 90 * 24 * 3600
        scache.clear(); stub.gen = 6; stub.builds = 0
        r = await read()
        check("a stored payload has no age limit: one from 90 days ago is served", r["rows"][0]["gen"], 5)
        await settle()
        check("and one rebuild runs behind it", stub.builds, 1)
        await reset()
        await read(); await settle()
        for r in fake.rows.values():
            r["version"] = scache.VERSION + 1
        scache.clear(); stub.builds = 0
        await read()
        check("a stored payload of another version is ignored (built again)", stub.builds, 1)

        print("the routes: who is asking is applied to a copy of the kept payload, every request")
        saved_r = R.public_junior_hiding
        viewer = {"hiding": Hiding([HID], [], True)}

        async def fake_hiding(db, v, org, with_players=True):
            return viewer["hiding"]
        R.public_junior_hiding = fake_hiding

        async def route_query(q="org_id=org-A", **kw):
            args = dict(target="player_career", sort_by="runs", sort_dir="desc", limit=100, page=1, filters=[],
                        filter_tree=None, categories=None, formats=None, competitions=None)
            args.update(kw)
            return await R.statlab_query(request(q), org_id="org-A", db=s, viewer=None, **args)

        async def route_derived(q="org_id=org-A", **kw):
            args = dict(limit=100, page=1, categories=None, formats=None, competitions=None)
            args.update(kw)
            return await R.statlab_derived("consecutive_ducks", request(q), org_id="org-A", db=s, viewer=None, **args)

        await reset(); stub.builds = 0; stub.gen = 0
        ids = lambda out: [r["player_id"] for r in out["rows"]]
        out = await route_query()
        check("a public visitor sees every player the club has not hidden", ids(out), ["p1", "p2"])
        check("the answer keeps the keys the page reads", sorted(out), ["has_more", "page", "rows", "scope"])
        viewer["hiding"] = Hiding([HID], ["p1"], True)
        check("a hidden player is gone from the very next request (the kept payload is not re-built)",
              (ids(await route_query()), stub.builds), (["p2"], 1))
        viewer["hiding"] = Hiding([], [], False)
        check("a viewer whose club hides nothing sees the whole club, from a payload of its own",
              (ids(await route_query()), stub.builds), (["p1", "p2"], 2))
        viewer["hiding"] = Hiding([HID], ["p1"], True)
        check("and the kept payload was never altered by the hiding", (ids(await route_query()), stub.builds), (["p2"], 2))
        out = await route_derived()
        check("the derived route drops them too", (ids(out), sorted(out)), (["p2"], ["has_more", "page", "rows", "scope"]))

        await reset(); stub.builds = 0
        await route_query("org_id=org-A&season_id=" + SID + "&grade_names=A+Grade&grade_names=B+Grade&min_year=2020&finals_only=true&junk=1")
        ctx = stub.calls[-1][1]["ctx"]
        check("the context is read from the query string through the whitelist",
              ctx, {"season_id": SID, "grade_names": ["A Grade", "B Grade"], "min_year": 2020, "finals_only": True})
        await route_query("org_id=org-A&season_id=" + SID + "&grade_names=B+Grade&grade_names=A+Grade&min_year=2020&finals_only=true")
        check("the same request with another list order is a different request", stub.builds, 2)
        await route_query("org_id=org-A&on_this_day=true")
        await route_query("org_id=org-A&on_this_day=true")
        check("a request that reads today's date builds every time and is not kept", stub.builds, 4)
        check("a request with a bad season id still answers, through the builder",
              ids(await route_query("org_id=org-A&season_id=nope")), ["p2"])
        n = stub.builds
        await route_query(filter_tree='{"type":"leaf","field":"runs","op":">=","value":50}')
        await route_query(filter_tree='{"value":50,"op":">=","field":"runs","type":"leaf"}')
        check("two spellings of one tree are one build", stub.builds, n + 1)
        try:
            await route_query(filter_tree="{not json")
            code = None
        except HTTPException as e:
            code = e.status_code
        check("a filter tree that is not JSON is a 400", code, 400)
        try:
            await route_query(target="nope")
            code = None
        except HTTPException as e:
            code = e.status_code
        check("an unknown target is a 400", code, 400)
        try:
            await R.statlab_derived(
                "not_a_report", request(), org_id="org-A", limit=10, page=1, categories=None, formats=None,
                competitions=None, db=s, viewer=None)
            code = None
        except HTTPException as e:
            code = e.status_code
        check("an unknown derived report is a 400", code, 400)
        stub.fail = ValueError("Unknown metric: nope")
        try:
            await route_query(sort_by="nope")
            code = None
        except HTTPException as e:
            code = (e.status_code, e.detail)
        check("a query StatLab cannot run is a 400 with its message", code, (400, "Unknown metric: nope"))
        stub.fail = RuntimeError("boom")
        try:
            await route_derived(limit=7)
            code = None
        except HTTPException as e:
            code = e.status_code
        check("a derived report that fails is a 500", code, 500)
        stub.fail = None
        R.public_junior_hiding = saved_r

        print("switched off")
        scache.TTL_SECONDS = 0.0
        check("TTL 0 keeps nothing", scache.cacheable("query", **BASE), False)
        check("and schedules nothing", scache.schedule_rebuild("org-A"), False)
    finally:
        (R.build_query, R.build_derived, scache._clock, scache.TTL_SECONDS,
         kept_store.load, kept_store.save, kept_store.load_meta, kept_store.forget) = saved
        dbmod.async_session_maker = saved_maker

    print(f"\n{'ALL OK' if not FAIL else str(FAIL) + ' FAILED'}")
    sys.exit(1 if FAIL else 0)


asyncio.run(main())
