"""Verification: the kept TOP BATTERS / TOP BOWLERS boards (services/leaderboard_cache.py).

Reported Dec 2026: the club home page's two boards took ~4s each at a club with a long history, on every load.
They are now kept per club, rebuilt in the background after each sync and never make a reader wait once a board
exists (the same behaviour as the kept Milestones in reach list, verify_milestone_cache.py). No database: the
leaderboard builders are replaced by counters, so this proves the cache, not the figures (the figures are the
route's own output, compared cache-off against cache-on on a seeded platform in the release notes).

Run:  python verification/verify_leaderboard_cache.py
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.services import aggregations as ag, kept_store, leaderboard_cache as lc, session_safety  # noqa: E402

FAIL = 0


def check(label, got, want=True):
    global FAIL
    ok = got == want
    if not ok:
        FAIL += 1
    print(f"  {'ok  ' if ok else 'FAIL'} {label}" + ("" if ok else f"   got {got!r}, want {want!r}"))


class Stub:
    def __init__(self):
        self.builds = 0
        self.delay = 0.0
        self.fail = False
        self.grid_fail = False
        self.gen = 0

    async def build(self, session, org, season, grade, sort, limit, **kw):
        self.builds += 1
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.fail:
            raise RuntimeError("build failed")
        return [{"player_id": "p1", "gen": self.gen, "games": 10, "sort": sort, "limit": limit}]

    async def grid(self, session, org, rows, season, scope):
        if self.grid_fail:
            raise RuntimeError("grid failed")
        for r in rows:
            r["games"] = 12   # the lift: raised, never lower
        return rows


class FakeStore:
    """An in-memory kept_store: same contract (never raises, an older write never replaces a newer row),
    and values go through the real codec so a type it cannot keep shows up here."""
    def __init__(self):
        self.rows = {}
        self.saves = 0
        self.loads = 0
        self.fail_saves = False

    async def load(self, cache, key, version):
        self.loads += 1
        r = self.rows.get((cache, key))
        if r is None or r["version"] != version:
            return None
        return r["built"], kept_store.decode(r["payload"]), json.loads(r["meta"])

    async def save(self, cache, org_id, key, version, built_epoch, payload, meta):
        if self.fail_saves:
            return False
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


async def noop(*a, **k):
    return None


async def settle():
    for _ in range(100):
        await asyncio.sleep(0.01)
        if not lc._tasks and not kept_store._tasks:
            return


async def main():
    stub = Stub()
    now = [1000.0]
    saved = (ag.get_batting_leaderboard_extended, ag.get_bowling_leaderboard_extended, ag.raise_board_games_to_grid,
             ag._scope_cache_key, lc._clock, lc.TTL_SECONDS, session_safety.rollback_keeping)
    ag.get_batting_leaderboard_extended = stub.build
    ag.get_bowling_leaderboard_extended = stub.build
    ag.raise_board_games_to_grid = stub.grid
    ag._scope_cache_key = lambda s: ("scope", s)
    session_safety.rollback_keeping = noop
    lc._clock = lambda: now[0]
    lc.TTL_SECONDS = 300.0
    import app.models.db as dbmod
    from app.services import grade_scope
    saved_maker = dbmod.async_session_maker
    dbmod.async_session_maker = _Maker()
    fake = FakeStore()
    saved_store = (kept_store.load, kept_store.save, kept_store.load_meta, kept_store.forget)
    kept_store.load, kept_store.save, kept_store.load_meta, kept_store.forget = (
        fake.load, fake.save, fake.load_meta, fake.forget)
    saved_resolve = grade_scope.resolve_scope
    resolved = {"as": None}

    async def fake_resolve(session, org, categories, formats=None, competitions=None, hidden_grade_ids=()):
        return resolved["as"] if resolved["as"] is not None else f"scope-{categories}"
    grade_scope.resolve_scope = fake_resolve
    s = FakeSession()

    async def reset():
        """Memory and table both empty, after any write still on its way has landed (as in a fresh process)."""
        await settle()
        lc.clear(); fake.rows.clear(); fake.loads = 0

    async def read(kind="batting", org="org-A", scope="open", limit=5, rate=0, params=None):
        return await lc.board(s, kind, org, scope=scope, scope_params=params, limit=limit, min_rate=rate)

    try:
        print("which requests are kept")
        home = dict(season_id=None, grade_id=None, grade_name=None, finals_only=None, captain_only=None,
                    gender=None, overseas=None, sort_by="total_runs", default_sort="total_runs", limit=5,
                    minimums=(0,))
        check("the home page's request is kept", lc.cacheable(**home), True)
        for field, value in (("season_id", "s1"), ("grade_id", "g1"), ("grade_name", "A"), ("finals_only", True),
                             ("finals_only", False), ("captain_only", True), ("gender", "female"),
                             ("overseas", "only"), ("sort_by", "average"), ("limit", 11), ("limit", 0),
                             ("minimums", (50,))):
            check(f"{field}={value!r} is not kept", lc.cacheable(**{**home, field: value}), False)
        check("a bowling request with a minimum is not kept",
              lc.cacheable(**{**home, "minimums": (0, 5)}), False)

        print("first read builds, later reads do not")
        await reset(); stub.builds = 0
        a = await read()
        check("first read built once", stub.builds, 1)
        check("the profile lift is in the kept rows", a[0]["games"], 12)
        b = await read()
        check("second read built nothing", stub.builds, 1)
        a[0]["games"] = 999
        check("a caller's edits never reach the kept board", (await read())[0]["games"], 12)
        await read("bowling"); await read(scope="hides-juniors"); await read(limit=3); await read(rate=4)
        check("batting, bowling, another scope, limit and minimum are each their own board", stub.builds, 5)

        print("ten readers on a cold board share one build")
        await reset(); stub.builds = 0; stub.delay = 0.05
        res = await asyncio.gather(*[read() for _ in range(10)])
        check("one build for ten readers", stub.builds, 1)
        check("all ten got rows", all(r and r[0]["player_id"] == "p1" for r in res))
        stub.delay = 0.0

        print("past the TTL a reader gets the old board at once and one rebuild runs behind it")
        await reset(); stub.builds = 0; stub.gen = 0
        await read()
        stub.gen = 1; now[0] += 301; stub.delay = 0.05
        t0 = asyncio.get_event_loop().time()
        old = await asyncio.gather(*[read() for _ in range(5)])
        waited = asyncio.get_event_loop().time() - t0
        check("expired readers were not made to wait", waited < 0.04, True)
        check("they got the previous board", {r[0]["gen"] for r in old}, {0})
        await settle()
        check("exactly one rebuild ran for five readers", stub.builds, 2)
        check("the next read has the new board", (await read())[0]["gen"], 1)
        stub.delay = 0.0

        print("a sync finishing rebuilds every board the club has been asked for")
        await reset(); stub.builds = 0; stub.gen = 0
        await read("batting"); await read("bowling"); await read("batting", org="org-B")
        stub.builds = 0; stub.gen = 7
        check("a rebuild was scheduled", lc.schedule_rebuild("org-A"), True)
        await settle()
        check("both of org-A's boards were rebuilt, org-B's was not", stub.builds, 2)
        check("a batting read sees the post-sync board", (await read("batting"))[0]["gen"], 7)
        check("a bowling read sees the post-sync board", (await read("bowling"))[0]["gen"], 7)
        check("org-B is still its old board", (await read("batting", org="org-B"))[0]["gen"], 0)
        check("and those reads built nothing", stub.builds, 2)
        stub.builds = 0
        check("a club nobody has asked about starts a look-up", lc.schedule_rebuild("org-Z"), True)
        await settle()
        check("and finds nothing to build", stub.builds, 0)

        print("a sync that finishes during a rebuild queues one more")
        await reset(); stub.builds = 0; stub.gen = 0; stub.delay = 0.05
        await read()
        stub.builds = 0
        lc.schedule_rebuild("org-A")
        await asyncio.sleep(0.01)
        stub.gen = 9
        check("the second call is queued, not dropped", lc.schedule_rebuild("org-A"), False)
        await asyncio.sleep(0.4); await settle()
        check("two builds, the second after the sync", stub.builds, 2)
        check("the board is the post-sync one", (await read())[0]["gen"], 9)
        stub.delay = 0.0

        print("a board nobody has read for a week is dropped, not rebuilt")
        await reset(); stub.builds = 0
        await read()
        now[0] += lc.KNOWN_FOR_SECONDS + 10
        stub.builds = 0
        lc.schedule_rebuild("org-A"); await settle()
        check("nothing rebuilt for it", stub.builds, 0)
        check("and it is forgotten", len(lc._specs), 0)

        print("a club's boards are capped, least recently read first")
        await reset()
        for i in range(lc.MAX_KEYS_PER_ORG + 3):
            now[0] += 1
            await read(limit=1 + i % 9, rate=i)
        mine = [k for k in lc._specs if k[1] == "org-A"]
        check("no more than the cap are remembered", len(mine), lc.MAX_KEYS_PER_ORG)
        check("their kept boards go with them", len([k for k in lc._entries if k[1] == "org-A"]), lc.MAX_KEYS_PER_ORG)

        print("failures")
        await reset(); stub.builds = 0; stub.fail = True
        try:
            await read(); raised = False
        except RuntimeError:
            raised = True
        check("a failed first build reaches the caller", raised, True)
        stub.fail = False
        check("and is not cached", bool(await read()), True)
        stub.fail = True; now[0] += 301; stub.builds = 0
        kept = await read(); await settle()
        check("a failed background rebuild ran once", stub.builds, 1)
        check("the guard is released", len(lc._refreshing), 0)
        again = await read(); await settle()
        check("the old board is still served", bool(kept) and bool(again), True)
        check("a read right after does not retry", stub.builds, 1)
        now[0] += 31
        await read(); await settle()
        check("a read after the back-off retries", stub.builds, 2)
        stub.fail = False

        print("a failed profile lift")
        await reset(); stub.builds = 0; stub.grid_fail = True
        r1 = await read()
        check("the unlifted rows are returned", r1[0]["games"], 10)
        r2 = await read()
        check("but not kept: the next read builds again", stub.builds, 2)
        stub.grid_fail = False
        await read()
        stub.grid_fail = True; now[0] += 301; stub.builds = 0
        kept = await read(); await settle()
        check("a failed lift in a rebuild keeps the old board", kept[0]["games"], 12)
        stub.grid_fail = False

        print("kept on disk: a restart does not empty the boards")
        await reset(); stub.builds = 0; stub.gen = 3; now[0] = 20000.0
        built = await read(params={"categories": "senior"}, scope="scope-senior")
        await read("bowling", params={"categories": "senior"}, scope="scope-senior")
        await settle()
        check("each build is written behind itself", len(fake.rows), 2)
        meta = json.loads(next(iter(fake.rows.values()))["meta"])
        check("with the request that makes the board", meta["params"]["categories"], "senior")
        lc.clear()   # a restart: memory gone, the table stays
        stub.builds = 0
        again = await read(params={"categories": "senior"}, scope="scope-senior")
        check("after a restart the read builds nothing", stub.builds, 0)
        check("and returns the same rows", again, built)
        loads = fake.loads
        await read(params={"categories": "senior"}, scope="scope-senior")
        check("once loaded a read does not touch the table", fake.loads, loads)

        print("a sync after a restart still rebuilds the boards the club had been asked for")
        lc.clear(); stub.builds = 0; stub.gen = 8; now[0] += 10
        check("nothing is remembered in memory", len(lc._specs), 0)
        lc.schedule_rebuild("org-A"); await settle()
        check("both stored boards were found and rebuilt", stub.builds, 2)
        check("the rebuilt batting board is served", (await read(params={"categories": "senior"}, scope="scope-senior"))[0]["gen"], 8)
        check("the rebuilt bowling board is served", (await read("bowling", params={"categories": "senior"}, scope="scope-senior"))[0]["gen"], 8)
        check("without another build", stub.builds, 2)

        print("a board whose scope no longer resolves to the one it was built for is dropped")
        lc.clear(); stub.builds = 0; stub.gen = 9
        resolved["as"] = "scope-juniors"      # the club has since changed its grade settings
        lc.schedule_rebuild("org-A"); await settle()
        check("it is not served as the new scope's board", len([k for k in fake.rows]), 0)
        resolved["as"] = None

        print("a stored board is only used when it can be trusted")
        await reset(); stub.builds = 0; stub.gen = 1; now[0] = 30000.0
        await read(params={"categories": "senior"}, scope="scope-senior"); await settle()
        key = next(iter(fake.rows)); snap = dict(fake.rows[key])
        lc.clear(); stub.builds = 0
        fake.rows[key] = {**snap, "version": lc.VERSION + 1}
        await read(params={"categories": "senior"}, scope="scope-senior"); await settle()
        check("another version is ignored: the read builds", stub.builds, 1)
        fake.rows[key] = {**snap}
        lc.clear(); stub.builds = 0; now[0] += lc.PERSISTED_MAX_AGE_SECONDS + 10
        await read(params={"categories": "senior"}, scope="scope-senior"); await settle()
        check("a board older than the stored-age cap is ignored", stub.builds, 1)

        print("a stored board past the TTL is served once and rebuilt behind the read")
        await reset(); stub.builds = 0; stub.gen = 6; now[0] = 40000.0
        await read(params={"categories": "senior"}, scope="scope-senior"); await settle()
        lc.clear(); stub.gen = 7; stub.builds = 0; now[0] += 400
        old = await read(params={"categories": "senior"}, scope="scope-senior")
        check("the stored board is served at once", old[0]["gen"], 6)
        await settle()
        check("one rebuild ran behind it", stub.builds, 1)
        check("the next read has the new board", (await read(params={"categories": "senior"}, scope="scope-senior"))[0]["gen"], 7)

        print("a board that is evicted or a week unread leaves the table too")
        await reset(); stub.builds = 0; now[0] = 50000.0
        await read(params={"categories": "senior"}, scope="scope-senior"); await settle()
        check("it was stored", len(fake.rows), 1)
        now[0] += lc.KNOWN_FOR_SECONDS + 10
        lc.schedule_rebuild("org-A"); await settle()
        check("a week unread: gone from the table", len(fake.rows), 0)

        print("a store that cannot be written does not touch the reads")
        await reset(); stub.builds = 0; fake.fail_saves = True
        a = await read(); await settle()
        b = await read()
        check("reads still work from memory", (stub.builds, a == b), (1, True))
        fake.fail_saves = False

        print("switched off")
        await reset(); stub.builds = 0; lc.TTL_SECONDS = 0
        check("TTL 0 keeps nothing", lc.cacheable(**home), False)
        check("and schedules nothing", lc.schedule_rebuild("org-A"), False)
    finally:
        (ag.get_batting_leaderboard_extended, ag.get_bowling_leaderboard_extended, ag.raise_board_games_to_grid,
         ag._scope_cache_key, lc._clock, lc.TTL_SECONDS, session_safety.rollback_keeping) = saved
        dbmod.async_session_maker = saved_maker
        kept_store.load, kept_store.save, kept_store.load_meta, kept_store.forget = saved_store
        grade_scope.resolve_scope = saved_resolve
    print(f"\n{'ALL OK' if not FAIL else str(FAIL) + ' FAILED'}")
    sys.exit(1 if FAIL else 0)


asyncio.run(main())
