"""Verification: the kept "Milestones in reach" list (services/milestone_cache.py).

Reported Dec 2026 (Payneham, Shoalwater Bay): the panel took many seconds because every load built a full
career profile for every active player. The list is now kept per club, rebuilt in the background after each
sync, and never makes a reader wait once there is one. No database: the build and the scheme read are
replaced by counters, so this proves the cache's behaviour, not the figures (the figures are the same
function's output, compared against it on a seeded platform in the release notes).

Run:  python verification/verify_milestone_cache.py
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.services import kept_store, milestone_cache as mc, milestone_scan  # noqa: E402

FAIL = 0


def check(label, got, want=True):
    global FAIL
    ok = got == want
    if not ok:
        FAIL += 1
    print(f"  {'ok  ' if ok else 'FAIL'} {label}" + ("" if ok else f"   got {got!r}, want {want!r}"))


class Stub:
    """Stands in for milestone_scan: counts builds, can be slowed, failed or given another scheme."""
    def __init__(self):
        self.builds = 0
        self.scheme = ("steps", 100)
        self.delay = 0.0
        self.fail = False
        self.gen = 0

    async def load_scheme(self, session, org):
        return self.scheme

    async def upcoming_career_milestones(self, session, org):
        self.builds += 1
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.fail:
            raise RuntimeError("build failed")
        return [{"player_id": "p1", "gen": self.gen, "counts": {"runs": 90}}]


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


class _FakeMaker:
    def __call__(self):
        return self
    async def __aenter__(self):
        return FakeSession()
    async def __aexit__(self, *a):
        return False


async def settle():
    for _ in range(100):
        await asyncio.sleep(0.01)
        if not mc._tasks and not kept_store._tasks:
            return


async def main():
    stub = Stub()
    now = [1000.0]
    orig = (milestone_scan.load_scheme, milestone_scan.upcoming_career_milestones, mc._clock, mc.TTL_SECONDS)
    milestone_scan.load_scheme = stub.load_scheme
    milestone_scan.upcoming_career_milestones = stub.upcoming_career_milestones
    mc._clock = lambda: now[0]
    mc.TTL_SECONDS = 300.0
    import app.models.db as dbmod
    orig_maker = dbmod.async_session_maker
    dbmod.async_session_maker = _FakeMaker()
    fake = FakeStore()
    orig_store = (kept_store.load, kept_store.save)
    kept_store.load, kept_store.save = fake.load, fake.save
    s = FakeSession()

    async def reset():
        """Memory and table both empty, after any write still on its way has landed (as in a fresh process)."""
        await settle()
        mc.clear(); fake.rows.clear(); fake.loads = 0
    try:
        print("first read builds, later reads do not")
        await reset()
        a = await mc.upcoming_career_milestones(s, "org-A")
        check("first read built once", stub.builds, 1)
        b = await mc.upcoming_career_milestones(s, "org-A")
        check("second read built nothing", stub.builds, 1)
        check("same rows", a == b)
        a[0]["counts"]["runs"] = 9999
        c = await mc.upcoming_career_milestones(s, "org-A")
        check("a caller's edits never reach the kept list", c[0]["counts"]["runs"], 90)
        await mc.upcoming_career_milestones(s, "org-B")
        check("another club builds its own", stub.builds, 2)

        print("ten readers on a cold club share one build")
        await reset(); stub.builds = 0; stub.delay = 0.05
        res = await asyncio.gather(*[mc.upcoming_career_milestones(s, "org-A") for _ in range(10)])
        check("one build for ten readers", stub.builds, 1)
        check("all ten got rows", all(r and r[0]["player_id"] == "p1" for r in res))
        stub.delay = 0.0

        print("past the TTL a reader gets the old list at once and one rebuild runs behind it")
        await reset(); stub.builds = 0; stub.gen = 0
        await mc.upcoming_career_milestones(s, "org-A")
        stub.gen = 1
        now[0] += 301
        stub.delay = 0.05
        t0 = asyncio.get_event_loop().time()
        old = await asyncio.gather(*[mc.upcoming_career_milestones(s, "org-A") for _ in range(5)])
        waited = asyncio.get_event_loop().time() - t0
        check("expired readers were not made to wait", waited < 0.04, True)
        check("they got the previous list", {r[0]["gen"] for r in old}, {0})
        await asyncio.sleep(0.2)
        check("exactly one rebuild ran for five readers", stub.builds, 2)
        new = await mc.upcoming_career_milestones(s, "org-A")
        check("the next read has the new list", new[0]["gen"], 1)
        stub.delay = 0.0

        print("a sync finishing rebuilds in the background")
        await reset(); stub.builds = 0; stub.gen = 0
        await mc.upcoming_career_milestones(s, "org-A")
        stub.gen = 7
        check("schedule_rebuild started one", mc.schedule_rebuild("org-A"), True)
        await settle(); await asyncio.sleep(0.05)
        after = await mc.upcoming_career_milestones(s, "org-A")
        check("a read after the sync sees the post-sync list", after[0]["gen"], 7)
        check("and built nothing itself", stub.builds, 2)

        print("a sync that finishes during a rebuild queues one more")
        await reset(); stub.builds = 0; stub.gen = 0; stub.delay = 0.05
        await mc.upcoming_career_milestones(s, "org-A")
        stub.builds = 0
        mc.schedule_rebuild("org-A")
        await asyncio.sleep(0.01)
        stub.gen = 9
        mc.schedule_rebuild("org-A")
        await asyncio.sleep(0.3)
        check("two builds, the second after the sync", stub.builds, 2)
        late = await mc.upcoming_career_milestones(s, "org-A")
        check("the list is the post-sync one", late[0]["gen"], 9)
        stub.delay = 0.0

        print("a changed scheme is never served from a list built under the old one")
        await reset(); stub.builds = 0; stub.gen = 0
        await mc.upcoming_career_milestones(s, "org-A")
        stub.scheme = ("steps", 50); stub.gen = 2
        r = await mc.upcoming_career_milestones(s, "org-A")
        check("rebuilt at once under the new scheme", (stub.builds, r[0]["gen"]), (2, 2))
        stub.scheme = ("steps", 100)

        print("failures")
        await reset(); stub.builds = 0; stub.fail = True
        try:
            await mc.upcoming_career_milestones(s, "org-A")
            raised = False
        except RuntimeError:
            raised = True
        check("a failed first build reaches the caller", raised, True)
        stub.fail = False
        ok = await mc.upcoming_career_milestones(s, "org-A")
        check("and is not cached", bool(ok), True)
        stub.fail = True; now[0] += 301; stub.builds = 0
        kept = await mc.upcoming_career_milestones(s, "org-A")
        await asyncio.sleep(0.1)
        check("a failed background rebuild ran once", stub.builds, 1)
        check("and the guard is released", "org-A" in mc._refreshing, False)
        again = await mc.upcoming_career_milestones(s, "org-A")
        await asyncio.sleep(0.1)
        check("the old list is still served", bool(kept) and bool(again), True)
        check("a read right after does not retry", stub.builds, 1)
        now[0] += 31
        await mc.upcoming_career_milestones(s, "org-A")
        await asyncio.sleep(0.1)
        check("a read after the back-off retries", stub.builds, 2)
        stub.fail = False

        print("kept on disk: a restart does not empty it")
        mc.TTL_SECONDS = 300.0
        await reset(); stub.builds = 0; stub.gen = 4; now[0] = 5000.0
        built = await mc.upcoming_career_milestones(s, "org-A")
        await settle()
        check("a build is written behind itself", len(fake.rows), 1)
        check("the stored list carries the scheme it was built under",
              json.loads(next(iter(fake.rows.values()))["meta"])["scheme"], repr(stub.scheme))
        mc.clear()   # a restart: memory gone, the table stays
        stub.builds = 0
        after = await mc.upcoming_career_milestones(s, "org-A")
        check("after a restart the read builds nothing", stub.builds, 0)
        check("and returns the same rows", after, built)
        loads = fake.loads
        await mc.upcoming_career_milestones(s, "org-A")
        check("once loaded it is in memory: a read after that does not touch the table", fake.loads, loads)

        print("a stored list is only used when it can be trusted")
        stub.gen = 5
        saved = dict(next(iter(fake.rows.values())))
        key = next(iter(fake.rows))
        mc.clear(); stub.builds = 0
        fake.rows[key] = {**saved, "version": mc.VERSION + 1}
        r = await mc.upcoming_career_milestones(s, "org-A"); await settle()
        check("another version is ignored: the read builds", (stub.builds, r[0]["gen"]), (1, 5))
        fake.rows[key] = {**saved}
        mc.clear(); stub.builds = 0; stub.scheme = ("steps", 50)
        r = await mc.upcoming_career_milestones(s, "org-A"); await settle()
        check("a list built under another scheme is ignored", stub.builds, 1)
        stub.scheme = ("steps", 100)
        fake.rows[key] = {**saved}
        mc.clear(); stub.builds = 0
        now[0] += 90 * 24 * 3600
        r = await mc.upcoming_career_milestones(s, "org-A"); await settle()
        check("a stored list has no age limit: one from 90 days ago is served", r[0]["gen"] != 5)
        check("and one rebuild runs behind it", stub.builds, 1)

        print("a stored list past the TTL is served once and rebuilt behind the read")
        await reset(); stub.builds = 0; stub.gen = 6; now[0] = 9000.0
        await mc.upcoming_career_milestones(s, "org-A"); await settle()
        mc.clear(); stub.gen = 7; stub.builds = 0; now[0] += 400
        old = await mc.upcoming_career_milestones(s, "org-A")
        check("the stored list is served at once", old[0]["gen"], 6)
        await settle()
        check("one rebuild ran behind it", stub.builds, 1)
        check("the next read has the new list", (await mc.upcoming_career_milestones(s, "org-A"))[0]["gen"], 7)

        print("a store that cannot be written does not touch the reads")
        await reset(); stub.builds = 0; fake.fail_saves = True
        a = await mc.upcoming_career_milestones(s, "org-A"); await settle()
        b = await mc.upcoming_career_milestones(s, "org-A")
        check("reads still work from memory", (stub.builds, a == b), (1, True))
        fake.fail_saves = False

        print("switched off")
        await reset(); stub.builds = 0; mc.TTL_SECONDS = 0
        await mc.upcoming_career_milestones(s, "org-A")
        await mc.upcoming_career_milestones(s, "org-A")
        check("TTL 0 builds on every read", stub.builds, 2)
        check("and schedules nothing", mc.schedule_rebuild("org-A"), False)
    finally:
        milestone_scan.load_scheme, milestone_scan.upcoming_career_milestones, mc._clock, mc.TTL_SECONDS = orig
        dbmod.async_session_maker = orig_maker
        kept_store.load, kept_store.save = orig_store
    print(f"\n{'ALL OK' if not FAIL else str(FAIL) + ' FAILED'}")
    sys.exit(1 if FAIL else 0)


asyncio.run(main())
