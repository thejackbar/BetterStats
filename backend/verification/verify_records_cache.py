"""Verification: the kept Records page answers (services/records_cache.py).

Reported Dec 2026: the Records page took 8 seconds for the record book (batting, bowling, partnerships,
all-rounders and team tabs, one request) and 10 seconds for the Milestones tab, on every load. They are now kept
per club and per filter state, the Club and Milestones tabs are built behind the first read of the record book,
everything is rebuilt in the background after each sync and no reader waits once an answer exists (the same
behaviour as the home page's boards, verify_leaderboard_cache.py).

No database: the three builders are replaced by counters, so this proves the cache and the per-request pass the
routes apply to a kept payload (hidden players, the Milestones lens), not the figures. The figures are the
routes' own output, compared against the previous implementation on a seeded platform in the release notes.

Run:  python verification/verify_records_cache.py
"""
from __future__ import annotations

import asyncio
import copy
import json
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.routers import records as R  # noqa: E402
from app.services import kept_store, milestone_activity, records_cache as rcache  # noqa: E402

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


class Stub:
    def __init__(self):
        self.builds = 0
        self.delay = 0.0
        self.fail = False
        self.empty = False
        self.degraded = False
        self.private = False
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
        if self.fail:
            raise RuntimeError("build failed")

    async def records(self, db, org, **kw):
        await self._run("records", dict(kw, org=org))
        if kw.get("degraded") is not None and self.degraded:
            kw["degraded"].append("games vs profile")
        if kw.get("timings_sink") is not None:
            # as the real build does on the request path: the viewer's own read is inside it
            kw["timings_sink"].update({"total_ms": 1.0, "queries": [], "_can_view_private": self.private})
        rows = [] if self.empty else [{"player_id": "p1", "gen": self.gen, "runs": 900},
                                      {"player_id": "p2", "gen": self.gen, "runs": 800}]
        return {"grade_scope": {"available": ["senior", "junior"]}, "batting": {"top_career_runs": rows},
                "partnerships": [], "team": {"most_matches": list(rows)}}

    async def club(self, db, org, **kw):
        await self._run("club", dict(kw, org=org))
        played = 0 if self.empty else 7
        return {"boards": {"highest_totals": {"rows": [{"v": self.gen}] if played else [], "approximate": 0}},
                "summary": {"played": played}, "grade_scope": {"available": ["senior"]}}

    async def milestones(self, db, org, **kw):
        await self._run("milestones", dict(kw, org=org))
        if self.empty:
            return {"upcoming": [], "achieved": [], "scope": "grade" if kw.get("grade_name") else "career",
                    "season_start": 2026}
        return {"upcoming": [{"player_id": "p1", "gen": self.gen, "age_groups": ["senior"], "last_played_season": 2026},
                             {"player_id": "p2", "gen": self.gen, "age_groups": ["junior"], "last_played_season": 2025}],
                "achieved": [{"player_id": "p3", "age_groups": ["masters"], "last_played_season": 2020}],
                "scope": "grade" if kw.get("grade_name") else "career", "season_start": None}


class FakeStore:
    """The kept table, in a dict. Values go through the real codec so a type it cannot keep shows up here."""
    def __init__(self):
        self.rows = {}
        self.saves = 0
        self.fail_saves = False

    async def load(self, cache, key, version):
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


async def settle():
    for _ in range(200):
        await asyncio.sleep(0.01)
        if not rcache._tasks and not kept_store._tasks:
            return


class Hiding:
    def __init__(self, ids=(), active=False):
        self.grade_ids = set(ids)
        self.active = active


async def main():
    stub = Stub()
    now = [1000.0]
    saved = (R.build_records, R.build_club_records, R.build_milestones, rcache._clock, rcache.TTL_SECONDS,
             kept_store.load, kept_store.save, kept_store.load_meta, kept_store.forget, rcache._scheme_sig)
    R.build_records, R.build_club_records, R.build_milestones = stub.records, stub.club, stub.milestones
    scheme = {"v": "s1", "reads": 0}

    async def fake_scheme_sig(session, org):
        scheme["reads"] += 1
        return scheme["v"]
    rcache._scheme_sig = fake_scheme_sig
    rcache._clock = lambda: now[0]
    rcache.TTL_SECONDS = 300.0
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
        rcache.clear(); fake.rows.clear()

    async def read(kind="records", org="org-A", hidden=(), **filters):
        return await rcache.get(s, kind, org, hidden_grade_ids=hidden, **filters)

    try:
        print("which requests are kept")
        check("the default request of each tab is kept", all(rcache.cacheable(k) for k in rcache.KINDS), True)
        check("a season, grade, finals, captain, gender, categories, formats and competitions are kept",
              all(rcache.cacheable("records", **{f: v}) for f, v in (
                  ("season_id", SID), ("grade_id", GID), ("grade_name", "A Grade"), ("finals_only", True),
                  ("captain_only", True), ("gender", "female"), ("categories", "senior,junior"),
                  ("formats", "t20"), ("competitions", "a,b"))), True)
        for label, kind, q in (("a season id that is not a UUID", "records", dict(season_id="nope")),
                               ("a grade id that is not a UUID", "club", dict(grade_id="x")),
                               ("a grade name that is too long", "milestones", dict(grade_name="x" * 301)),
                               ("a categories list that is too long", "records", dict(categories="x" * 301)),
                               ("an unknown tab", "nope", {})):
            check(f"{label} is not kept", rcache.cacheable(kind, **q), False)

        print("first read builds, later reads do not")
        await reset(); stub.builds = 0
        a = await read()
        check("first read built the record book (and no tab besides it yet)", stub.builds >= 1, True)
        await settle(); stub.builds = 0
        b = await read()
        check("second read built nothing", stub.builds, 0)
        a["batting"]["top_career_runs"][0]["runs"] = 1
        check("a caller's edits never reach the kept payload", (await read())["batting"]["top_career_runs"][0]["runs"], 900)
        await reset(); stub.builds = 0
        rcache.PREWARM_SIBLINGS = False
        await read(); await read(season_id=SID); await read(grade_name="A Grade"); await read(finals_only=True)
        await read(captain_only=True); await read(gender="female"); await read(categories="senior"); await read(hidden=[HID])
        await read(org="org-B"); await read("club"); await read("milestones")
        check("every filter, a hidden grade, another club and each tab are their own entry", stub.builds, 11)
        check("an unset filter and an empty one are the same entry", (await read(gender=""), stub.builds)[1], 11)
        rcache.PREWARM_SIBLINGS = True

        print("the grades a viewer's club hides are part of the key")
        await reset(); stub.builds = 0
        await read(hidden=[]); await read(hidden=[uuid.UUID(HID)]); await read(hidden=[HID])
        await settle()
        check("none hidden and one hidden are two entries (a UUID and its text are one)", len([k for k in rcache._entries if k[0] == "records"]), 2)

        print("ten readers on a cold request share one build")
        await reset(); stub.builds = 0; stub.delay = 0.05
        rcache.PREWARM_SIBLINGS = False
        res = await asyncio.gather(*[read() for _ in range(10)])
        check("one build for ten readers", stub.builds, 1)
        check("all ten got the book", all(r["batting"]["top_career_runs"] for r in res))
        stub.delay = 0.0
        rcache.PREWARM_SIBLINGS = True

        print("past the TTL a reader gets the old payload at once and one rebuild runs behind it")
        await reset(); stub.builds = 0; stub.gen = 0
        await read(); await settle()
        stub.gen = 1; now[0] += 301; stub.delay = 0.05; stub.builds = 0
        t0 = asyncio.get_event_loop().time()
        old = await asyncio.gather(*[read() for _ in range(5)])
        waited = asyncio.get_event_loop().time() - t0
        check("expired readers were not made to wait", waited < 0.04, True)
        check("they got the previous payload", {r["batting"]["top_career_runs"][0]["gen"] for r in old}, {0})
        await settle()
        check("exactly one rebuild ran for five readers", stub.builds, 1)
        check("the next read has the new payload", (await read())["batting"]["top_career_runs"][0]["gen"], 1)
        stub.delay = 0.0

        print("what is passed to each builder")
        await reset(); stub.builds = 0; stub.calls.clear()
        rcache.PREWARM_SIBLINGS = False
        await read(season_id=SID, grade_id=GID, grade_name="A", finals_only=True, captain_only=True, gender="male",
                   categories="senior", formats="t20", competitions="c1", hidden=[HID])
        await read("club", season_id=SID, grade_name="A", finals_only=True, categories="senior", hidden=[HID],
                   captain_only=True, gender="male")
        await read("milestones", grade_name="B", hidden=[HID])
        calls = {c[0]: c[1] for c in stub.calls}
        check("the record book got every filter and the hidden grades as UUIDs",
              (calls["records"]["season_id"], calls["records"]["grade_id"], calls["records"]["grade_name"],
               calls["records"]["finals_only"], calls["records"]["captain_only"], calls["records"]["gender"],
               calls["records"]["categories"], calls["records"]["formats"], calls["records"]["competitions"],
               calls["records"]["hidden_grade_ids"]),
              (SID, GID, "A", True, True, "male", "senior", "t20", "c1", [uuid.UUID(HID)]))
        check("the Club tab got its filters and no gender or captain filter",
              ("captain_only" in calls["club"], "gender" in calls["club"], calls["club"]["season_id"], calls["club"]["finals_only"],
               calls["club"]["hidden_grade_ids"]), (False, False, SID, True, [uuid.UUID(HID)]))
        check("the Milestones tab got only its grade", {k: v for k, v in calls["milestones"].items() if k != "org"}, {"grade_name": "B"})
        rcache.PREWARM_SIBLINGS = True

        print("a build that skipped a step is returned but not kept")
        await reset(); stub.builds = 0; stub.degraded = True
        rcache.PREWARM_SIBLINGS = False
        r = await read(); await settle()
        check("the reader got the payload", bool(r["batting"]["top_career_runs"]), True)
        check("it is not kept, remembered or stored", (len(rcache._entries), len(rcache._specs), len(fake.rows)), (0, 0, 0))
        await read(); check("so the next read builds again", stub.builds, 2)
        stub.degraded = False
        await reset(); stub.builds = 0; stub.gen = 0
        await read(); await settle()
        stub.degraded = True; stub.gen = 5; now[0] += 301
        rcache.schedule_rebuild("org-A"); await settle()
        check("a degraded rebuild keeps the previous payload", (await read())["batting"]["top_career_runs"][0]["gen"], 0)
        stub.degraded = False
        rcache.PREWARM_SIBLINGS = True

        print("a failing build never reaches a reader past the first, and is retried after a back-off")
        await reset(); stub.builds = 0; stub.gen = 0
        rcache.PREWARM_SIBLINGS = False
        await read(); await settle()
        stub.fail = True; now[0] += 301; stub.builds = 0
        r = await read(); await settle()
        check("the reader still got the old payload", r["batting"]["top_career_runs"][0]["gen"], 0)
        check("one failed attempt was made", stub.builds, 1)
        await read(); await settle()
        check("not retried inside the back-off", stub.builds, 1)
        stub.fail = False; stub.gen = 2; now[0] += rcache.RETRY_AFTER_SECONDS + 1
        await read(); await settle()
        check("retried after it, and the new payload is kept", (await read())["batting"]["top_career_runs"][0]["gen"], 2)
        rcache.PREWARM_SIBLINGS = True

        print("a sync finishing rebuilds every request the club has been asked for, newest first")
        await reset(); stub.builds = 0; stub.gen = 0
        rcache.PREWARM_SIBLINGS = False
        await read(); now[0] += 1; await read(season_id=SID); now[0] += 1; await read("milestones"); now[0] += 1
        await read(org="org-B")
        stub.builds = 0; stub.gen = 7; stub.calls.clear(); now[0] += 1
        check("a rebuild was scheduled", rcache.schedule_rebuild("org-A"), True)
        await settle()
        check("org-A's three requests were rebuilt, org-B's was not", stub.builds, 3)
        from app.services import rebuild_progress as rp
        snap = {x["key"]: x for x in rp.snapshot("org-A")["parts"]}
        check("the rebuild reported its three requests to the progress panel, all done",
              (snap["records"]["total"], snap["records"]["done"]), (3, 3))
        check("and told nothing about org-B", rp.snapshot("org-B")["parts"][2]["total"], 0)
        check("the most recently read first", [c[0] for c in stub.calls], ["milestones", "records", "records"])
        check("a read sees the post-sync payload", (await read())["batting"]["top_career_runs"][0]["gen"], 7)
        check("and built nothing", stub.builds, 3)
        check("org-B is still its old payload", (await read(org="org-B"))["batting"]["top_career_runs"][0]["gen"], 0)
        stub.builds = 0
        check("a club nobody has asked about starts a look-up", rcache.schedule_rebuild("org-Z"), True)
        await settle()
        check("and finds nothing to build", stub.builds, 0)
        rcache.PREWARM_SIBLINGS = True

        print("a club that changes its milestone increments sees the new Milestones list on its next read")
        await reset(); stub.builds = 0; stub.gen = 0; scheme["v"] = "s1"
        rcache.PREWARM_SIBLINGS = False
        await read("milestones"); await settle()
        stub.builds = 0; stub.gen = 1
        check("under the same increments the kept list is served", ((await read("milestones"))["upcoming"][0]["gen"], stub.builds), (0, 0))
        scheme["v"] = "s2"
        r = await read("milestones")
        check("the very next read after a change builds under the new increments, TTL or not",
              (r["upcoming"][0]["gen"], stub.builds), (1, 1))
        check("the record book and Club tab do not depend on them", (await read(), await read("club"), stub.builds)[2], 3)
        stub.builds = 0
        rcache.schedule_rebuild("org-A"); await settle()
        check("a sync rebuilt the list under the current increments only (the old one was dropped, not rebuilt)",
              (stub.builds, len([k for k in rcache._specs if k[0] == "milestones"]),
               len([k for k in fake.rows if '"milestones"' in k[1]])), (3, 1, 1))
        scheme["v"] = "s1"; stub.builds = 0
        r = await read("milestones")
        check("and a change back is its own list again (it is built, not served from the other's)", stub.builds, 1)
        rcache.PREWARM_SIBLINGS = True

        print("a sync that finishes during a rebuild queues one more")
        await reset(); stub.builds = 0; stub.gen = 0; stub.delay = 0.05
        rcache.PREWARM_SIBLINGS = False
        await read(); stub.builds = 0
        rcache.schedule_rebuild("org-A"); await asyncio.sleep(0.01)
        stub.gen = 9
        check("the second sync was queued, not run alongside", rcache.schedule_rebuild("org-A"), False)
        await settle()
        check("the club was rebuilt twice", stub.builds, 2)
        check("the last build is the post-sync one", (await read())["batting"]["top_career_runs"][0]["gen"], 9)
        stub.delay = 0.0
        rcache.PREWARM_SIBLINGS = True

        print("the Club and Milestones tabs are built behind the first read of the record book")
        await reset(); stub.builds = 0; stub.calls.clear()
        await read(season_id=SID, grade_name="A Grade", gender="female", captain_only=True, hidden=[HID]); await settle()
        kinds = sorted(c[0] for c in stub.calls)
        check("the book, the Club tab and the Milestones tab were built", kinds, ["club", "milestones", "records"])
        club = next(c[1] for c in stub.calls if c[0] == "club")
        ms = next(c[1] for c in stub.calls if c[0] == "milestones")
        check("the Club tab under the same season, grade and hidden grades, without gender or captain",
              (club["season_id"], club["grade_name"], club["hidden_grade_ids"], "gender" in club), (SID, "A Grade", [uuid.UUID(HID)], False))
        check("the Milestones tab under the same grade", ms["grade_name"], "A Grade")
        stub.builds = 0
        await read("club", season_id=SID, grade_name="A Grade", hidden=[HID]); await read("milestones", grade_name="A Grade")
        check("a click on either tab builds nothing", stub.builds, 0)
        r0 = scheme["reads"]
        await read(season_id=SID, grade_name="A Grade", gender="female", captain_only=True, hidden=[HID]); await settle()
        check("a second read of the same request warms nothing again (builds nothing, works nothing out)",
              (stub.builds, scheme["reads"]), (0, r0))
        await read(season_id=SID); await settle()
        check("another filter state warms its own tabs", stub.builds, 3)
        stub.builds = 0
        now[0] += rcache.SIBLING_REFRESH_SECONDS + 1
        await read(season_id=SID); await settle()
        check("an hour on only the stale book is refreshed (the tabs are touched, not rebuilt)", stub.builds, 1)
        await reset(); stub.builds = 0
        await read("club"); await read("milestones"); await settle()
        check("reading a tab on its own warms nothing", stub.builds, 2)
        await reset(); stub.builds = 0
        rcache.PREWARM_SIBLINGS = False
        await read(); await settle()
        check("with warming switched off only the asked request is built", stub.builds, 1)
        rcache.PREWARM_SIBLINGS = True

        print("a sync rebuilds the tabs with the book, and a sync while warming shares one build slot")
        await reset(); stub.builds = 0; stub.peak = 0; stub.delay = 0.06
        await read()
        await asyncio.sleep(0.08)       # the warm is mid-build (the book took 0.06, a tab is under way)
        rcache.schedule_rebuild("org-A")
        for _ in range(400):
            await asyncio.sleep(0.02)
            if not rcache._tasks:
                break
        stub.delay = 0.0
        check("the warm and the rebuild never built at once", stub.peak, 1)

        print("nothing is kept for an answer with nothing in it")
        await reset(); stub.builds = 0; stub.empty = True
        rcache.PREWARM_SIBLINGS = False
        r = await read(grade_name="No such grade"); await settle()
        check("the reader gets the empty book", r["batting"]["top_career_runs"], [])
        check("nothing is remembered or stored", (len(rcache._specs), len(rcache._entries), len(fake.rows)), (0, 0, 0))
        for k in ("club", "milestones"):
            await read(k, grade_name="No such grade")
        check("an empty Club tab and an empty Milestones tab are not kept either", (len(rcache._specs), len(fake.rows)), (0, 0))
        stub.empty = False
        await reset(); stub.builds = 0
        await read(); await settle()
        stub.empty = True; now[0] += 301
        rcache.schedule_rebuild("org-A"); await settle()
        check("a request that goes empty after a sync leaves memory, the table and the list",
              (len(rcache._entries), len(fake.rows), len(rcache._specs)), (0, 0, 0))
        stub.empty = False
        rcache.PREWARM_SIBLINGS = True

        print("kept on disk: a restart reads the table, then a sync rebuilds from the stored requests")
        await reset(); stub.builds = 0; stub.gen = 2
        await read(season_id=SID, hidden=[HID]); await read("milestones", grade_name="Z"); await settle()
        check("every kept payload was written (the book, its Club tab and both Milestones tabs)", len(fake.rows), 4)
        check("each stored with its request",
              all(json.loads(r["meta"]).get("args") is not None for r in fake.rows.values()), True)
        rcache.clear(); stub.builds = 0; stub.calls.clear()
        r = await read(season_id=SID, hidden=[HID])
        check("a read after a restart comes from the table without a build", (stub.builds, r["batting"]["top_career_runs"][0]["gen"]), (0, 2))
        await settle()
        check("and its tabs came from the table too", stub.builds, 0)
        rcache.clear(); stub.gen = 3; stub.builds = 0; stub.calls.clear(); now[0] += 5
        rcache.schedule_rebuild("org-A"); await settle()
        check("a sync after a restart rebuilt every stored request", stub.builds, 4)
        check("with the stored arguments", sorted(((c[0], c[1].get("grade_name"), c[1].get("season_id")) for c in stub.calls), key=str),
              sorted([("records", None, SID), ("club", None, SID), ("milestones", None, None), ("milestones", "Z", None)], key=str))
        check("the hidden grades came back as UUIDs", next(c[1] for c in stub.calls if c[0] == "records")["hidden_grade_ids"], [uuid.UUID(HID)])
        await reset(); stub.builds = 0
        await read(); await settle()
        for r in fake.rows.values():
            r["version"] = rcache.VERSION + 1
        rcache.clear(); stub.builds = 0
        await read()
        check("a stored payload of another version is ignored (it builds)", stub.builds >= 1, True)
        await reset(); stub.builds = 0; stub.gen = 0
        rcache.PREWARM_SIBLINGS = False
        await read(); await settle()
        rcache.clear(); stub.gen = 1; now[0] += 400; stub.builds = 0
        r = await read(); await settle()
        check("a stored payload past the TTL is served once and refreshed behind the read", (r["batting"]["top_career_runs"][0]["gen"], stub.builds), (0, 1))
        rcache.clear(); stub.gen = 2; stub.builds = 0; now[0] += 90 * 24 * 3600
        r = await read(); await settle()
        check("a stored payload has no age limit: one from 90 days ago is served and refreshed behind the read", (r["batting"]["top_career_runs"][0]["gen"], stub.builds), (1, 1))
        await reset(); stub.builds = 0; fake.fail_saves = True
        await read(); await settle(); stub.builds = 0
        await read()
        check("when the table cannot be written the memory copy still serves", stub.builds, 0)
        fake.fail_saves = False
        rcache.PREWARM_SIBLINGS = True

        print("a request nobody has read for a week is forgotten at the next sync")
        await reset(); stub.builds = 0
        rcache.PREWARM_SIBLINGS = False
        await read(); await settle()
        now[0] += rcache.KNOWN_FOR_SECONDS + 10; stub.builds = 0
        rcache.schedule_rebuild("org-A"); await settle()
        check("it was dropped, not rebuilt", (stub.builds, len(rcache._specs), len(fake.rows)), (0, 0, 0))
        rcache.PREWARM_SIBLINGS = True

        print("a club may have at most MAX_KEYS_PER_ORG requests remembered; the oldest go first")
        await reset(); stub.builds = 0
        saved_cap = rcache.MAX_KEYS_PER_ORG
        rcache.MAX_KEYS_PER_ORG = 5
        rcache.PREWARM_SIBLINGS = False
        for i in range(8):
            now[0] += 1; await read(grade_name=f"G{i}")
        await settle()
        check("five remain", len([k for k in rcache._specs if k[1] == "org-A"]), 5)
        check("they are the newest", sorted(json.loads(k[2])["grade_name"] for k in rcache._specs), [f"G{i}" for i in range(3, 8)])
        check("the oldest left the table too", len(fake.rows), 5)
        rcache.MAX_KEYS_PER_ORG = saved_cap
        rcache.PREWARM_SIBLINGS = True

        print("memory is bounded; an evicted payload is read back from the table")
        await reset(); stub.builds = 0
        rcache.PREWARM_SIBLINGS = False
        await read(grade_name="G0"); await settle()
        one = max(e.size for e in rcache._entries.values())
        saved_mem = rcache.MAX_MEMORY_BYTES
        rcache.MAX_MEMORY_BYTES = one * 3
        for i in range(1, 8):
            await read(grade_name=f"G{i}")
        await settle()
        check("memory holds about the budget", rcache._bytes <= rcache.MAX_MEMORY_BYTES + one, True)
        gone = [k for k in rcache._specs if k not in rcache._entries]
        check("some left memory but are still remembered", len(gone) > 0, True)
        stub.builds = 0
        again = await read(grade_name=json.loads(gone[0][2])["grade_name"])
        check("an evicted payload is served from the table, not rebuilt", (stub.builds, bool(again)), (0, True))
        rcache.MAX_MEMORY_BYTES = saved_mem
        rcache.PREWARM_SIBLINGS = True

        print("the routes: who is asking is applied to a copy of the kept payload, every request")
        saved_r = (R.public_junior_hiding, R.user_can_view_org_private, R.player_visibility.hidden_player_ids)
        viewer = {"private": False, "hiding": Hiding([HID], True)}
        hidden_players = {"ids": set()}

        async def fake_hiding(db, v, org, with_players=False):
            return viewer["hiding"]

        async def fake_private(db, v, org):
            return viewer["private"]

        async def fake_hidden(db, org):
            return set(hidden_players["ids"])
        R.public_junior_hiding, R.user_can_view_org_private = fake_hiding, fake_private
        R.player_visibility.hidden_player_ids = fake_hidden

        async def route_book(**kw):
            args = dict(season_id=None, grade_id=None, grade_name=None, finals_only=False, captain_only=False,
                        gender=None, categories=None, formats=None, competitions=None, debug_timing=False)
            args.update(kw)
            return await R.get_records("org-A", db=s, viewer=None, **args)

        async def route_ms(**kw):
            return await R.get_records_milestones("org-A", grade_name=kw.get("grade_name"), db=s, viewer=None)

        async def route_club(**kw):
            args = dict(season_id=None, grade_id=None, grade_name=None, finals_only=False, categories=None,
                        formats=None, competitions=None)
            args.update(kw)
            return await R.get_club_records("org-A", db=s, viewer=None, **args)

        await reset(); stub.builds = 0
        rcache.PREWARM_SIBLINGS = False
        ids = lambda p: [r["player_id"] for r in p["batting"]["top_career_runs"]]
        check("a public visitor sees every player the club has not hidden", ids(await route_book()), ["p1", "p2"])
        hidden_players["ids"] = {"p1"}
        check("a hidden player is gone from the very next request (the kept payload is not re-built)",
              (ids(await route_book()), stub.builds), (["p2"], 1))
        check("...from the nested team board as well", [r["player_id"] for r in (await route_book())["team"]["most_matches"]], ["p2"])
        viewer["private"] = True
        check("a club admin still sees the whole club from the same payload", (ids(await route_book()), stub.builds), (["p1", "p2"], 1))
        viewer["private"] = False; hidden_players["ids"] = set()
        check("and the kept payload was never altered by either", ids(await route_book()), ["p1", "p2"])
        viewer["hiding"] = Hiding([], False)
        await route_book()
        check("a viewer whose club hides no grades has a payload of its own", stub.builds, 2)
        viewer["hiding"] = Hiding([HID], True)

        stub.private = False
        timed = await route_book(debug_timing=True)
        check("a debug_timing request is never kept (it builds again) ...", stub.builds, 3)
        check("... and a viewer who may not see private data is not given the timings", "_query_timings" in timed, False)
        viewer["private"] = True; stub.private = True
        timed = await route_book(debug_timing=True)
        check("a viewer who may see private data is", "_query_timings" in timed, True)
        check("and the private-data flag is not part of what they are given", "_can_view_private" in timed.get("_query_timings", {}), False)
        check("the timings never reach the kept payload", "_query_timings" in await route_book(), False)
        viewer["private"] = False; stub.private = False

        m = await route_ms()
        check("the Milestones lens covers the players that are left (current season from the club)",
              (m["lens"], [r["player_id"] for r in m["upcoming"]]),
              ({"current_season": 2026, "age_groups": ["senior", "junior", "masters"]}, ["p1", "p2"]))
        hidden_players["ids"] = {"p1", "p3"}
        m = await route_ms()
        check("a hidden player leaves the lens too: age groups and current season follow who is left",
              (m["lens"], [r["player_id"] for r in m["upcoming"]], m["achieved"]),
              ({"current_season": 2025, "age_groups": ["junior"]}, ["p2"], []))
        hidden_players["ids"] = set()
        m = await route_ms()
        check("and comes back with them", m["lens"]["age_groups"], ["senior", "junior", "masters"])
        check("the Milestones answer keeps the keys the page reads", sorted(m), ["achieved", "lens", "scope", "upcoming"])
        check("the Club tab answers the build as it is", (await route_club())["summary"], {"played": 7})
        check("a request that is not kept (a grade id that is not a UUID) still answers, through the builder",
              (await route_club(grade_id="nope"))["summary"], {"played": 7})
        R.public_junior_hiding, R.user_can_view_org_private = saved_r[0], saved_r[1]
        R.player_visibility.hidden_player_ids = saved_r[2]
        rcache.PREWARM_SIBLINGS = True

        print("lens_for reads what annotate_players wrote")
        items = [{"player_id": "a", "last_played_season": 2024, "age_groups": ["junior"]},
                 {"player_id": "b", "last_played_season": None, "age_groups": ["senior", "masters"]}]
        check("current season is the newest played when the club has none", milestone_activity.lens_for(items, None),
              {"current_season": 2024, "age_groups": ["senior", "junior", "masters"]})
        check("and the club's season start when it has one", milestone_activity.lens_for(items, 2026)["current_season"], 2026)
        check("no items: no groups and no season", milestone_activity.lens_for([], None), {"current_season": None, "age_groups": []})

        print("switched off")
        rcache.TTL_SECONDS = 0.0
        check("TTL 0 keeps nothing", rcache.cacheable("records"), False)
        check("and schedules nothing", rcache.schedule_rebuild("org-A"), False)
    finally:
        (R.build_records, R.build_club_records, R.build_milestones, rcache._clock, rcache.TTL_SECONDS,
         kept_store.load, kept_store.save, kept_store.load_meta, kept_store.forget, rcache._scheme_sig) = saved
        dbmod.async_session_maker = saved_maker

    print(f"\n{'ALL OK' if not FAIL else str(FAIL) + ' FAILED'}")
    sys.exit(1 if FAIL else 0)


asyncio.run(main())
