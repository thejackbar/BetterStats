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
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.services import milestone_cache as mc, milestone_scan  # noqa: E402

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
    for _ in range(50):
        await asyncio.sleep(0)
        if not mc._tasks:
            return
    await asyncio.sleep(0.05)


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
    s = FakeSession()
    try:
        print("first read builds, later reads do not")
        mc.clear()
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
        mc.clear(); stub.builds = 0; stub.delay = 0.05
        res = await asyncio.gather(*[mc.upcoming_career_milestones(s, "org-A") for _ in range(10)])
        check("one build for ten readers", stub.builds, 1)
        check("all ten got rows", all(r and r[0]["player_id"] == "p1" for r in res))
        stub.delay = 0.0

        print("past the TTL a reader gets the old list at once and one rebuild runs behind it")
        mc.clear(); stub.builds = 0; stub.gen = 0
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
        mc.clear(); stub.builds = 0; stub.gen = 0
        await mc.upcoming_career_milestones(s, "org-A")
        stub.gen = 7
        check("schedule_rebuild started one", mc.schedule_rebuild("org-A"), True)
        await settle(); await asyncio.sleep(0.05)
        after = await mc.upcoming_career_milestones(s, "org-A")
        check("a read after the sync sees the post-sync list", after[0]["gen"], 7)
        check("and built nothing itself", stub.builds, 2)

        print("a sync that finishes during a rebuild queues one more")
        mc.clear(); stub.builds = 0; stub.gen = 0; stub.delay = 0.05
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
        mc.clear(); stub.builds = 0; stub.gen = 0
        await mc.upcoming_career_milestones(s, "org-A")
        stub.scheme = ("steps", 50); stub.gen = 2
        r = await mc.upcoming_career_milestones(s, "org-A")
        check("rebuilt at once under the new scheme", (stub.builds, r[0]["gen"]), (2, 2))
        stub.scheme = ("steps", 100)

        print("failures")
        mc.clear(); stub.builds = 0; stub.fail = True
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

        print("switched off")
        mc.clear(); stub.builds = 0; mc.TTL_SECONDS = 0
        await mc.upcoming_career_milestones(s, "org-A")
        await mc.upcoming_career_milestones(s, "org-A")
        check("TTL 0 builds on every read", stub.builds, 2)
        check("and schedules nothing", mc.schedule_rebuild("org-A"), False)
    finally:
        milestone_scan.load_scheme, milestone_scan.upcoming_career_milestones, mc._clock, mc.TTL_SECONDS = orig
        dbmod.async_session_maker = orig_maker
    print(f"\n{'ALL OK' if not FAIL else str(FAIL) + ' FAILED'}")
    sys.exit(1 if FAIL else 0)


asyncio.run(main())
