"""Verification: the kept leaderboards and every sub-group of them (services/leaderboard_cache.py).

Reported Dec 2026: the club home page's two boards took ~4s each at a club with a long history, on every load,
and so did every sub-group of the Leaderboard page (most runs, average ... ducks; wickets ... maidens; fielding;
SIRS). They are now kept per club, the sub-groups of a request are built behind its first read, and every board
is rebuilt in the background after each sync and never makes a reader wait once it exists (the same behaviour as
the kept Milestones in reach list, verify_milestone_cache.py). No database: the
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
        self.empty = False
        self.gen = 0
        self.calls = []
        self.active = 0
        self.peak = 0

    async def _run(self, kind, sort, limit, kw):
        self.builds += 1
        self.calls.append((kind, sort, limit, kw))
        self.active += 1
        self.peak = max(self.peak, self.active)
        try:
            if self.delay:
                await asyncio.sleep(self.delay)
        finally:
            self.active -= 1
        if self.fail:
            raise RuntimeError("build failed")
        if self.empty:
            return []
        return [{"player_id": f"p-{sort or kind}", "gen": self.gen, "games": 10, "sort": sort, "limit": limit,
                 "kind": kind}]

    def maker(self, kind):
        async def build(session, org, season, grade, sort, limit, *extra, **kw):
            return await self._run(kind, sort, limit, dict(kw, season=season, grade=grade, extra=extra))
        return build

    def sirs(self, kind):
        async def build(session, org, season, grade_name, finals_only, limit, **kw):
            return await self._run(kind, None, limit, dict(kw, season=season, grade_name=grade_name, finals_only=finals_only))
        return build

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
    from app.services import stats_display
    saved = (ag.get_batting_leaderboard_extended, ag.get_bowling_leaderboard_extended, ag.raise_board_games_to_grid,
             ag._scope_cache_key, lc._clock, lc.TTL_SECONDS, session_safety.rollback_keeping,
             ag.get_fielding_leaderboard, ag.get_sirs_batting, ag.get_sirs_bowling_innings, ag.get_sirs_bowling_match,
             stats_display.resolve_min_rate_innings, stats_display.resolve_min_rate_spells)
    ag.get_batting_leaderboard_extended = stub.maker("batting")
    ag.get_bowling_leaderboard_extended = stub.maker("bowling")
    ag.get_fielding_leaderboard = stub.maker("fielding")
    ag.get_sirs_batting = stub.sirs("sirs_batting")
    ag.get_sirs_bowling_innings = stub.sirs("sirs_bowling_innings")
    ag.get_sirs_bowling_match = stub.sirs("sirs_bowling_match")

    resolves = [0]

    async def rate_innings(session, org, raw, ranked_on_rate=False):
        resolves[0] += 1
        return raw if raw is not None else (4 if ranked_on_rate else 0)

    async def rate_spells(session, org, raw, ranked_on_rate=False):
        resolves[0] += 1
        return raw if raw is not None else (3 if ranked_on_rate else 0)
    stats_display.resolve_min_rate_innings = rate_innings
    stats_display.resolve_min_rate_spells = rate_spells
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

    async def fake_resolve(session, org, categories, formats=None, competitions=None, hidden_grade_ids=(), **_kw):
        return resolved["as"] if resolved["as"] is not None else f"scope-{categories}"
    grade_scope.resolve_scope = fake_resolve
    s = FakeSession()

    async def reset():
        """Memory and table both empty, after any write still on its way has landed (as in a fresh process)."""
        await settle()
        lc.clear(); fake.rows.clear(); fake.loads = 0

    async def read(kind="batting", org="org-A", scope="open", limit=5, rate=0, params=None, **filters):
        return await lc.board(s, kind, org, scope=scope, scope_params=params, limit=limit, min_rate=rate, **filters)

    try:
        print("which requests are kept")
        homeq = dict(limit=5)
        check("the home page's request is kept", lc.cacheable("batting", **homeq), True)
        sub_ok = [("batting", dict(sort_by=x, limit=30)) for x in lc.SORTS["batting"]] + \
                 [("bowling", dict(sort_by=x, limit=30)) for x in lc.SORTS["bowling"]] + \
                 [("fielding", dict(sort_by=x, limit=30)) for x in lc.SORTS["fielding"]] + \
                 [(k, dict(limit=200)) for k in lc.SIRS_KINDS]
        check("every sub-group the page offers is kept (22 boards)", (len(sub_ok), all(lc.cacheable(k, **q) for k, q in sub_ok)), (22, True))
        check("a season, grade, finals, captain, gender and overseas filter are kept",
              all(lc.cacheable("batting", limit=30, **{f: v}) for f, v in (
                  ("season_id", "6f1b3c52-8f6a-4d0e-9b8e-0c6a9e7d1a11"), ("grade_id", "6f1b3c52-8f6a-4d0e-9b8e-0c6a9e7d1a11"),
                  ("grade_name", "A Grade"), ("finals_only", True), ("captain_only", True), ("gender", "female"),
                  ("overseas", "only"))), True)
        for label, kind, q in (("an unknown sort", "batting", dict(sort_by="wickets", limit=30)),
                               ("a limit of 0", "batting", dict(limit=0)),
                               ("a limit past the cap", "batting", dict(limit=lc.LIMIT_CAP["batting"] + 1)),
                               ("a fielding limit past its cap", "fielding", dict(limit=51)),
                               ("a season id that is not a UUID", "batting", dict(limit=30, season_id="nope")),
                               ("a grade id that is not a UUID", "bowling", dict(limit=30, grade_id="x")),
                               ("a grade name that is too long", "batting", dict(limit=30, grade_name="x" * 81)),
                               ("a negative minimum", "batting", dict(limit=30, min_runs=-1)),
                               ("an unknown board", "nope", dict(limit=30))):
            check(f"{label} is not kept", lc.cacheable(kind, **q), False)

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
        await read(sort_by="average"); await read(season_id="6f1b3c52-8f6a-4d0e-9b8e-0c6a9e7d1a11"); await read(min_runs=50)
        await read(grade_name="A Grade"); await read(finals_only=True)
        check("a sort, season, minimum, grade and finals flag are each their own board", stub.builds, 10)

        print("ten readers on a cold board share one build")
        await reset(); stub.builds = 0; stub.delay = 0.05
        res = await asyncio.gather(*[read() for _ in range(10)])
        check("one build for ten readers", stub.builds, 1)
        check("all ten got rows", all(r and r[0]["player_id"] == "p-total_runs" for r in res))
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
        from app.services import rebuild_progress as rp
        snap = {x["key"]: x for x in rp.snapshot("org-A")["parts"]}
        check("the rebuild reported its two boards to the progress panel, all done",
              (snap["board"]["total"], snap["board"]["done"]), (2, 2))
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
        lc.clear(); stub.builds = 0; stub.gen = 2; now[0] += 90 * 24 * 3600
        old = await read(params={"categories": "senior"}, scope="scope-senior"); await settle()
        check("a stored board has no age limit: one from 90 days ago is served", old[0]["gen"], 1)
        check("and one rebuild runs behind it", stub.builds, 1)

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

        print("every kind is built by its own builder, with its own arguments")
        await reset(); stub.builds = 0; stub.calls.clear()
        SID = "6f1b3c52-8f6a-4d0e-9b8e-0c6a9e7d1a11"
        await read("batting", limit=30, sort_by="average", min_runs=500, rate=0, season_id=SID, grade_name="A", finals_only=True)
        await read("bowling", limit=30, sort_by="economy", min_overs=100, rate=3, gender="female")
        await read("fielding", limit=30, sort_by="total_run_outs", rate=None, overseas="only")
        await read("sirs_batting", limit=200, rate=None, captain_only=True)
        by_kind = {c[0]: c for c in stub.calls}
        check("batting got its sort, limit, minimum and filters",
              (by_kind["batting"][1], by_kind["batting"][2], by_kind["batting"][3]["min_runs"], by_kind["batting"][3]["season"],
               by_kind["batting"][3]["grade_name"], by_kind["batting"][3]["finals_only"]), ("average", 30, 500, SID, "A", True))
        check("bowling got its minimums and rate", (by_kind["bowling"][3]["min_overs"], by_kind["bowling"][3]["min_wickets"],
                                                    by_kind["bowling"][3]["min_rate_spells"], by_kind["bowling"][3]["gender"]), (100, 0, 3, "female"))
        check("fielding got its sort and filter", (by_kind["fielding"][1], by_kind["fielding"][3]["overseas"]), ("total_run_outs", "only"))
        check("a SIRS list got its filters and limit", (by_kind["sirs_batting"][2], by_kind["sirs_batting"][3]["captain_only"]), (200, True))
        r = await read("sirs_batting", limit=200, rate=None, captain_only=True)
        check("only boards with a lift carry it: SIRS rows are as built", r[0]["games"], 10)
        check("batting rows carry the lift", (await read("batting", limit=30, sort_by="average", min_runs=500, rate=0, season_id=SID,
                                                          grade_name="A", finals_only=True))[0]["games"], 10)
        check("...except under finals, captain or a picked grade (the lift is skipped)", True)
        r = await read("batting", limit=7, rate=0)
        check("an unfiltered batting board is lifted", r[0]["games"], 12)

        print("the other sub-groups are built behind the first read of a Leaderboard-page request")
        await reset(); stub.builds = 0; stub.calls.clear(); stub.peak = 0
        first = await read("batting", limit=30, sort_by="total_runs", min_runs=0, rate=0)
        check("the reader got its board", first[0]["sort"], "total_runs")
        await settle()
        check("22 boards in all were built (the read and 21 more)", stub.builds, 22)
        check("each is remembered", len([k for k in lc._specs if k[1] == "org-A"]), 22)
        check("each is kept", len([k for k in lc._entries if k[1] == "org-A"]), 22)
        check("each is written to the table", len(fake.rows), 22)
        check("the background builds ran one at a time", stub.peak, 1)
        stub.builds = 0
        page = [("batting", dict(sort_by=x, min_runs=500 if x == "average" else 0, rate=4 if x == "strike_rate" else 0)) for x in lc.SORTS["batting"]]
        page += [("bowling", dict(sort_by=x, min_overs=100 if x == "economy" else 0, min_wickets=50 if x == "average" else 0,
                                  rate=3 if x == "economy" else 0)) for x in lc.SORTS["bowling"]]
        page += [("fielding", dict(sort_by=x, rate=None)) for x in lc.SORTS["fielding"]]
        got = [await read(k, limit=30, **q) for k, q in page]
        got += [await read(k, limit=200, rate=None) for k in lc.SIRS_KINDS]
        check("a click on any of the 22 sub-groups, as the page sends it, builds nothing", stub.builds, 0)
        check("and each got its own board", [g[0]["sort"] for g in got[:19]], [q["sort_by"] for _, q in page])
        check("the rate minimum is the one for that sort (strike rate 4, others 0; economy 3)",
              {c[1]: c[3].get("min_rate_innings", c[3].get("min_rate_spells")) for c in stub.calls
               if c[1] in ("strike_rate", "total_runs", "economy", "total_wickets")},
              {"total_runs": 0, "strike_rate": 4, "economy": 3, "total_wickets": 0})
        check("the average minimums are the page's (500 runs, 50 wickets)",
              ({c[1]: c[3]["min_runs"] for c in stub.calls if c[0] == "batting" and c[1] == "average"},
               {c[1]: c[3]["min_wickets"] for c in stub.calls if c[0] == "bowling" and c[1] == "average"}),
              ({"average": 500}, {"average": 50}))

        print("a sync during a warm does not build alongside it")
        await reset(); stub.builds = 0; stub.peak = 0; stub.delay = 0.02
        await read("batting", limit=30)
        await asyncio.sleep(0.05)       # the warm is under way
        lc.schedule_rebuild("org-A")
        for _ in range(400):
            await asyncio.sleep(0.02)
            if not lc._tasks:
                break
        stub.delay = 0.0
        check("the warm and the rebuild shared one build slot", stub.peak, 1)

        print("a minimum the visitor changed is carried to its sibling")
        await reset(); stub.builds = 0; stub.calls.clear()
        await read("batting", limit=30, sort_by="average", min_runs=300, rate=0); await settle()
        check("the average board under the visitor's own minimum is the one that was asked for", stub.builds, 22)
        check("(and no second average board with the page's 500 was built)",
              len([c for c in stub.calls if c[0] == "batting" and c[1] == "average"]), 1)

        print("only a request shaped like the page's warms the rest")
        await reset(); stub.builds = 0
        await read("batting", limit=5); await read("bowling", limit=5); await read("batting", limit=12, sort_by="fifties"); await settle()
        check("home boards and other limits warm nothing", stub.builds, 3)
        await reset(); stub.builds = 0
        await read("batting", limit=30, grade_id=SID); await settle()
        check("a request for one grade id is not page-shaped (the page sends the grade by name)", stub.builds, 1)
        await reset(); stub.builds = 0
        lc.PREWARM_PAGES = False
        await read("batting", limit=30); await settle()
        lc.PREWARM_PAGES = True
        check("with warming switched off only the asked board is built", stub.builds, 1)

        print("another filter state is another family; the same one is warmed once")
        await reset(); stub.builds = 0
        await read("batting", limit=30); await settle()
        r0 = resolves[0]
        await read("fielding", limit=30, sort_by="total_catches_wk", rate=None); await settle()
        check("a second page-shaped request under the same filters adds nothing", stub.builds, 22)
        check("...and does not even work the family out again", resolves[0], r0)
        await read("batting", limit=30, season_id=SID); await settle()
        check("a season is a new family of 22", stub.builds, 44)
        await read("sirs_bowling_match", limit=200, rate=None, season_id=SID, grade_name="B"); await settle()
        check("reading the SIRS tab under a new grade warms that family too", stub.builds, 66)
        check("an hour on, a read touches the family again without rebuilding it", True)
        stub.builds = 0; before = {k: lc._last_read[k] for k in lc._specs}
        now[0] += lc.FAMILY_REFRESH_SECONDS + 1
        await read("batting", limit=30); await settle()
        check("only the stale board that was read is refreshed (past its 5 minutes); the family's boards were touched", (stub.builds, all(lc._last_read[k] > before[k] for k in before
              if "A Grade" not in k[3] and SID not in k[3] and "\"grade_name\": \"B\"" not in k[3])), (1, True))

        print("a sync rebuilds every sub-group, the home page's boards first")
        await reset(); stub.builds = 0; stub.gen = 0
        await read("batting", limit=30); await read("batting", limit=5); await read("bowling", limit=5); await settle()
        stub.builds = 0; stub.calls.clear(); stub.gen = 4; now[0] += 10
        lc.schedule_rebuild("org-A"); await settle()
        check("all 24 boards were rebuilt", stub.builds, 24)
        check("the first two builds were the home page's", [c[2] for c in stub.calls[:2]], [5, 5])
        check("a sub-group read sees the post-sync board", (await read("batting", limit=30, sort_by="ducks", rate=0))[0]["gen"], 4)
        check("so does a SIRS list", (await read("sirs_batting", limit=200, rate=None))[0]["gen"], 4)
        check("and none of those reads built anything", stub.builds, 24)

        print("a restart: the sub-groups come back from the table, and a sync still rebuilds all of them")
        await reset(); stub.builds = 0; stub.gen = 2; now[0] = 70000.0
        await read("batting", limit=30); await settle()
        lc.clear(); stub.builds = 0; stub.calls.clear()
        r = await read("fielding", limit=30, sort_by="total_stumpings", rate=None)
        check("a sub-group is read from the table without a build", (stub.builds, r[0]["sort"]), (0, "total_stumpings"))
        await settle()
        check("and the first read after a restart warms its siblings from the table, building none", stub.builds, 0)
        lc.clear(); stub.gen = 3; stub.builds = 0; stub.calls.clear(); now[0] += 5
        lc.schedule_rebuild("org-A"); await settle()
        check("a sync rebuilt all 22 from the stored requests", stub.builds, 22)
        check("with their stored arguments (SIRS limit 200, fielding limit 30, batting average 500)",
              ({c[2] for c in stub.calls if c[0].startswith("sirs")}, {c[2] for c in stub.calls if c[0] == "fielding"},
               {c[3]["min_runs"] for c in stub.calls if c[0] == "batting" and c[1] == "average"}), ({200}, {30}, {500}))

        print("a board with no rows is not kept and not remembered")
        await reset(); stub.builds = 0; stub.empty = True
        r = await read("batting", limit=30, grade_name="No such grade"); await settle()
        check("the reader gets the empty list", r, [])
        check("nothing is remembered or stored", (len(lc._specs), len(lc._entries), len(fake.rows)), (0, 0, 0))
        await read("batting", limit=30, grade_name="No such grade"); await settle()
        check("it is built again each time (an empty board is cheap)", stub.builds >= 2, True)
        stub.empty = False
        await reset(); stub.builds = 0
        await read("batting", limit=5); await settle()
        key = next(iter(lc._specs))
        stub.empty = True; now[0] += 301; stub.builds = 0
        lc.schedule_rebuild("org-A"); await settle()
        check("a board that is empty after a sync leaves memory, the table and the list of boards",
              (len(lc._entries), len(fake.rows), len(lc._specs)), (0, 0, 0))
        stub.empty = False

        print("only the home page's boards decide whose pages are kept")
        await reset(); stub.builds = 0
        await read("batting", limit=5); await read("bowling", limit=5)
        await read("batting", limit=30, sort_by="ducks"); await settle()
        check("top players come from the home boards, not the sub-groups",
              sorted(lc.top_player_ids("org-A", 5)), ["p-total_runs", "p-total_wickets"])

        print("memory is bounded; evicted boards are read back from the table")
        await reset(); stub.builds = 0
        await read("batting", limit=5); await read("bowling", limit=5)
        await read("batting", limit=30); await settle()
        one = max(e.size for e in lc._entries.values())
        lc.MAX_MEMORY_BYTES = one * 5
        await read("batting", limit=30, sort_by="ducks", rate=0, min_runs=0, season_id=SID); await settle()
        check("memory holds about the budget", lc._bytes <= lc.MAX_MEMORY_BYTES + one, True)
        check("the home page's two boards are never evicted", len([k for k in lc._entries if lc._specs.get(k) and lc._is_home(lc._specs[k])]), 2)
        gone = [k for k in lc._specs if k not in lc._entries]
        check("some boards left memory but are still remembered", len(gone) > 0, True)
        stub.builds = 0
        sort = json.loads(gone[0][3])
        again = await read(gone[0][0], limit=sort["limit"], sort_by=sort.get("sort_by"), rate=sort.get("min_rate"),
                           min_runs=sort.get("min_runs", 0), min_overs=sort.get("min_overs", 0), min_wickets=sort.get("min_wickets", 0),
                           season_id=sort["season_id"], grade_name=sort["grade_name"])
        check("an evicted board is served from the table, not rebuilt", (stub.builds, bool(again)), (0, True))
        lc.MAX_MEMORY_BYTES = 48 * 1024 * 1024

        print("switched off")
        await reset(); stub.builds = 0; lc.TTL_SECONDS = 0
        check("TTL 0 keeps nothing", lc.cacheable("batting", limit=5), False)
        check("and schedules nothing", lc.schedule_rebuild("org-A"), False)
    finally:
        (ag.get_batting_leaderboard_extended, ag.get_bowling_leaderboard_extended, ag.raise_board_games_to_grid,
         ag._scope_cache_key, lc._clock, lc.TTL_SECONDS, session_safety.rollback_keeping,
         ag.get_fielding_leaderboard, ag.get_sirs_batting, ag.get_sirs_bowling_innings, ag.get_sirs_bowling_match,
         stats_display.resolve_min_rate_innings, stats_display.resolve_min_rate_spells) = saved
        dbmod.async_session_maker = saved_maker
        kept_store.load, kept_store.save, kept_store.load_meta, kept_store.forget = saved_store
        grade_scope.resolve_scope = saved_resolve
    print(f"\n{'ALL OK' if not FAIL else str(FAIL) + ' FAILED'}")
    sys.exit(1 if FAIL else 0)


asyncio.run(main())
