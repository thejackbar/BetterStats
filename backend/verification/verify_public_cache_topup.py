"""Verification: the nightly top-up of kept public pages (services/public_cache_topup.py) and the mid-week flag
(services/fixture_spread.py), against a real Postgres.

  * which live clubs are due: never built, failures, a retired version, a sync since the build; and which are not:
    built since the last sync HOWEVER LONG AGO, only idle syncs since, never synced, archived, lapsed;
  * the order (never built first, trial clubs ahead), the window, one pass a night, a busy runner, stepping aside;
  * the marker the rebuild job leaves, and that the admin counts do not show it;
  * a club flagged for a mid-week sync only when Monday to Thursday games are a habit, on both sides of a fixture.

  createdb sv_topup
  DATABASE_URL=postgresql+asyncpg://root@/sv_topup?host=/var/run/postgresql python verification/verify_public_cache_topup.py

It DROPS the public schema: the database name must contain 'topup'.
"""
from __future__ import annotations

import asyncio
import os
import sys
import time
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path

os.environ.setdefault("SECRET_KEY", "x")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.models.db import Base, async_session_maker, engine  # noqa: E402
from app.services import fixture_spread as fs  # noqa: E402
from app.services import kept_store, leaderboard_cache, records_cache  # noqa: E402
from app.services import public_cache as pc, public_cache_topup as tu  # noqa: E402
from app.services.kept_cache_ddl import STATEMENTS as KEPT  # noqa: E402
from app.services.public_cache_schedule_ddl import STATEMENTS as SCHED  # noqa: E402

FAIL = 0


def check(label, got, want=True):
    global FAIL
    if got != want:
        FAIL += 1
    print(f"  {'ok  ' if got == want else 'FAIL'} {label}" + ("" if got == want else f"   got {got!r}, want {want!r}"))


async def sql(stmt, **kw):
    async with async_session_maker() as s:
        r = await s.execute(text(stmt), kw)
        await s.commit()
        return r


NOW = time.time()
DAY = 86400
ids: dict = {}


async def club(name, synced_days=None, idle_days=None, **cols):
    i = ids[name] = uuid.uuid4()
    cols = {"is_active": True, **cols}
    await sql(f"INSERT INTO organisations (id, name, slug, {', '.join(cols)}) "
              f"VALUES (:id, :n, :n, {', '.join(':' + c for c in cols)})", id=i, n=name, **cols)
    for days, stats in ((synced_days, "{}"), (idle_days, '{"no_fixtures_in_window": true}')):
        if days is not None:
            await sql("INSERT INTO sync_runs (id, org_id, kind, status, stats, completed_at) VALUES (:r, :o, 'org_recent', "
                      "'success', CAST(:s AS json), to_timestamp(:t))", r=uuid.uuid4(), o=i, s=stats, t=NOW - days * DAY)
    return i


async def due():
    async with async_session_maker() as s:
        got = await tu.due_clubs(s)
    names = {str(v): k for k, v in ids.items()}
    return [names[i] for i in got]


async def main():
    if "topup" not in (await sql("SELECT current_database()")).scalar():
        print("refusing: the database name must contain 'topup'")
        sys.exit(2)
    async with engine.begin() as c:
        await c.execute(text("DROP SCHEMA public CASCADE"))
        await c.execute(text("CREATE SCHEMA public"))
        await c.run_sync(Base.metadata.create_all)
        for stmt in KEPT + SCHED:
            await c.execute(text(stmt))

    print("which clubs are due")
    await club("never", synced_days=3)
    await club("trial-never", synced_days=3, signup_source="self_serve_organic")
    await club("built-old", synced_days=200)
    await tu.mark(ids["built-old"], NOW - 199 * DAY, 0)
    await club("idle-since", synced_days=40, idle_days=1)
    await tu.mark(ids["idle-since"], NOW - 39 * DAY, 0)
    await club("synced-since", synced_days=1)
    await tu.mark(ids["synced-since"], NOW - 5 * DAY, 0)
    await club("failed", synced_days=9)
    await tu.mark(ids["failed"], NOW - 4 * DAY, 2)
    await club("old-version", synced_days=9)
    await kept_store.save(tu.STORE, ids["old-version"], str(ids["old-version"]), tu.VERSION, NOW - 4 * DAY,
                          {"versions": [0, 0, 0, 0, 0], "failures": 0}, {})
    await club("kept-no-marker", synced_days=9)
    for cache, mod in (("board", leaderboard_cache), ("records", records_cache)):
        await kept_store.save(cache, ids["kept-no-marker"], f"{cache}-k", mod.VERSION, NOW - 8 * DAY, [1], {})
    await club("boards-only", synced_days=9)
    await kept_store.save("board", ids["boards-only"], "b-only", leaderboard_cache.VERSION, NOW - 8 * DAY, [1], {})
    await club("never-synced")
    await club("archived", synced_days=3, archived_at=datetime.now().astimezone())
    await club("inactive", synced_days=3, is_active=False)
    got = await due()
    check("exactly the clubs with nothing current kept", set(got),
          {"never", "trial-never", "synced-since", "failed", "old-version", "boards-only"})
    check("a club built after its last sync is left alone, 199 days on", "built-old" in got, False)
    check("a sync that found nothing played does not make a club due", "idle-since" in got, False)
    check("never built comes before built, a trial club first", (got[0], got[-1]), ("trial-never", "synced-since"))

    print("the tick")
    started = []
    real_start, real_status = pc.start_bulk, pc.bulk_status
    hold = {}

    def fake_start(clubs, reason, on_club=None, on_finish=None):
        started.append((list(clubs), reason))
        hold.update(on_club=on_club, on_finish=on_finish)
        return True
    pc.start_bulk = fake_start
    at = lambda h, d=22: datetime(2026, 12, d, h, 5, tzinfo=tu.LOCAL_TZ)  # noqa: E731
    check("nothing outside the window", (await tu.tick(at(1)), await tu.tick(at(6)), await tu.tick(at(14))), (0, 0, 0))
    pc.bulk_status = lambda: {"running": True}
    check("waits for another bulk run", await tu.tick(at(2)), 0)
    pc.bulk_status = lambda: {"running": False}
    check("starts the due clubs in the window", (await tu.tick(at(2)), len(started), started[0][1]), (6, 1, "topup"))
    await hold["on_finish"](3, 6, 0, True)
    check("a run stopped early is picked up again", await tu.tick(at(3)), 6)
    await hold["on_finish"](6, 6, 1, False)
    check("a finished pass is not repeated the same night", await tu.tick(at(4)), 0)
    check("and runs again the next night", await tu.tick(at(2, 23)), 6)
    cancels = []
    real_cancel, real_window = pc.cancel_bulk, tu._in_window
    pc.cancel_bulk = lambda: cancels.append(1)
    tu._in_window = lambda _l: True
    await hold["on_club"](1, 6, 0)
    check("carries on while the window is open", len(cancels), 0)
    await sql("INSERT INTO public_cache_schedules (run_at, club_ids) VALUES (now() - interval '1 minute', '[]')")
    await hold["on_club"](2, 6, 0)
    check("steps aside for a scheduled rebuild that is due", len(cancels), 1)
    await sql("DELETE FROM public_cache_schedules")
    tu._in_window = lambda _l: False
    await hold["on_club"](3, 6, 0)
    check("stops when the window closes", len(cancels), 2)
    pc.start_bulk, pc.bulk_status, pc.cancel_bulk, tu._in_window = real_start, real_status, real_cancel, real_window

    print("the marker")

    class Idle:
        TTL_SECONDS = 0
        def schedule_rebuild(self, o): pass
        async def wait_idle(self, o, timeout=0): pass
        def clear(self, o=None): pass
    real_caches, real_defaults = pc._caches, pc._ensure_defaults

    async def none(org, result): pass
    pc._caches = lambda: (Idle(),) * 5
    pc._ensure_defaults = none
    await pc._job(str(ids["never"]), ["sync"])
    pc._caches, pc._ensure_defaults = real_caches, real_defaults
    check("a finished rebuild takes the club off the list", "never" in await due(), False)
    async with async_session_maker() as s:
        inv = await pc.inventory(s, ids["never"])
        built = await pc.built_at_by_club(s)
    check("the marker is not counted as a kept answer", (inv["kept"], ids["never"] in built), ({}, False))

    print("mid-week games")
    today = date.today()
    monday = today - timedelta(days=today.weekday() + 7)        # last week's Monday: every day used below is past
    for n in ("weekend", "midweek", "one-week", "friday", "away-side"):
        await club(n)

    async def game(d, home=None, away=None, status="COMPLETED"):
        await sql("INSERT INTO games (id, played_at, home_org_id, away_org_id, status, is_final) VALUES (:i, :d, :h, :a, :s, false)",
                  i=uuid.uuid4(), d=d, h=ids.get(home), a=ids.get(away), s=status)
    for w in range(4):
        wk = monday - timedelta(days=7 * w)
        await game(wk + timedelta(days=5), "weekend")
        await game(wk + timedelta(days=6), "weekend")
        await game(wk + timedelta(days=4), "friday")
        await game(wk + timedelta(days=2), "midweek", "away-side")
        await game(wk + timedelta(days=5), "midweek")
    for k in range(4):
        await game(monday + timedelta(days=k), "one-week")
    await game(monday - timedelta(days=60), "weekend")
    await game(monday + timedelta(days=1), "weekend", status="ABANDONED")
    async with async_session_maker() as s:
        spread = await fs.by_club(s, list(ids.values()))
        flagged = await fs.midweek_clubs(s, list(ids.values()))
    check("flagged: the club that plays every Wednesday, and the side it plays",
          flagged, {str(ids["midweek"]), str(ids["away-side"])})
    w = spread[str(ids["weekend"])]
    check("a weekend club: 8 weekend, none mid-week, the washout and the old game left out", (w["weekend"], w["midweek"]), (8, 0))
    o = spread[str(ids["one-week"])]
    check("four games in one week (a carnival) is not a habit", (o["midweek"], o["midweek_weeks"], o["needs_midweek_sync"]), (4, 1, False))
    check("Friday nights are counted apart and do not flag", spread[str(ids["friday"])]["friday"], 4)
    check("a club with no games says nothing", str(ids["never"]) in spread, False)

    print("the schedule")
    from app.jobs import scheduler as sch
    src = Path(sch.__file__).read_text()
    check("the mid-week run is off unless switched on", 'os.environ.get("BETTERSTATS_MIDWEEK_SYNC", "0")' in src)
    from app.services import auto_sync
    ran = []

    async def plan(_s, org): return {"mode": "full", "reason": "test"}

    async def sync(org, kind=None, **_k): ran.append(org)
    auto_sync.plan_run, sch.sync_organisation = plan, sync
    await sch.sync_all_organisations(only_midweek=True)
    check("it syncs only the flagged clubs", set(ran), flagged)
    ran.clear()
    await sch.sync_all_organisations()
    check("the weekend run still syncs every live club", len(ran), len(ids) - 2)

    print("\nALL OK" if not FAIL else f"\n{FAIL} FAILED")
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    asyncio.run(main())
