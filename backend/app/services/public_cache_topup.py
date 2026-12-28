"""The nightly top-up: every live club has its public pages kept, without waiting for a visitor or a sync.

`public_cache` rebuilds a club when its data moves. That leaves clubs nothing ever rebuilds: one whose first sync
ran before the feature existed, one whose rebuild was cut off by a deploy (the job is in memory), one whose kept
answers a new `VERSION` has retired. The scheduled sync does not catch them, because it skips a club with nothing
played. This loop finds them once a night and builds them.

  * WHICH CLUBS. The ones the scheduled sync keeps (`auto_sync.eligible_clubs`: active, not archived, Core live,
    so a running trial counts), less workspaces. Of those, a club is DUE when it has no finished build at the
    current cache versions, its last build had failures, or a sync that pulled something finished after that build
    began. Age alone never makes a club due: what is kept stays until the club's data moves.
  * WHAT "BUILT" MEANS. `public_cache._job` writes one marker row per club when it ends (`mark`, cache `primed` in
    `kept_stats_cache`). A club with no marker is read from its kept rows, so the first night does not rebuild a
    club that already has its boards and records.
  * WHEN. Between `WINDOW_START` and `WINDOW_END`, Perth time, through `public_cache.start_bulk`: one club at a
    time, and never beside another bulk run. It stops at the end of the window and carries on the next night, and
    it steps aside for a rebuild a Super Admin scheduled.

`BETTERSTATS_PUBLIC_CACHE_TOPUP=0` switches it off. It reads and writes this database only. Nothing here raises
into the loop.
"""
from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import text

from app.services import kept_store

logger = logging.getLogger(__name__)

ENABLED = os.environ.get("BETTERSTATS_PUBLIC_CACHE_TOPUP", "1") not in ("0", "false", "no")
LOCAL_TZ = ZoneInfo("Australia/Perth")
WINDOW_START, WINDOW_END = 2, 6     # local hours: starts at 2am, no new club after 6am
POLL_SECONDS = 300.0
SYNC_SLACK_SECONDS = 600            # a sync schedules its rebuild moments before it is marked finished
STORE = "primed"
VERSION = 1

_last_night = None                  # the local date whose due list has been worked through


def _versions() -> list:
    """The version of every cache the job fills. A bumped one makes every club due."""
    from app.services import leaderboard_cache, milestone_cache, player_page_cache, records_cache, statlab_cache
    return [m.VERSION for m in (milestone_cache, leaderboard_cache, records_cache, statlab_cache, player_page_cache)]


async def mark(org_id, started: float, failures: int) -> None:
    """Record that a build of this club finished. `started` is when it began: data that moved later is not in it."""
    await kept_store.save(STORE, org_id, str(org_id), VERSION, started,
                          {"versions": _versions(), "failures": int(failures)}, {})


async def due_clubs(db) -> list[str]:
    """Ids of the live clubs whose public pages need building: never built first, trial clubs ahead of the rest,
    then the oldest build."""
    from app.services import auto_sync, leaderboard_cache, records_cache, trial_summary
    orgs, _skipped = await auto_sync.eligible_clubs(db)
    ids = [str(o.id) for o in orgs if getattr(o, "workspace_kind", None) is None]
    if not ids:
        return []
    rows = (await db.execute(text(f"""
        SELECT organisations.id::text AS id,
               {trial_summary.LISTED_SQL} AS listed,
               m.built_epoch AS marked, m.payload AS marker,
               (SELECT MAX(k.built_epoch) FROM kept_stats_cache k WHERE k.organisation_id = organisations.id
                   AND k.cache = 'board' AND k.version = :board_v) AS boards,
               (SELECT MAX(k.built_epoch) FROM kept_stats_cache k WHERE k.organisation_id = organisations.id
                   AND k.cache = 'records' AND k.version = :records_v) AS records,
               (SELECT EXTRACT(EPOCH FROM MAX(r.completed_at)) FROM sync_runs r
                 WHERE r.org_id = organisations.id AND r.status = 'success' AND r.player_id IS NULL
                   AND COALESCE(r.stats->>'no_fixtures_in_window', 'false') <> 'true') AS synced
          FROM organisations
          LEFT JOIN kept_stats_cache m ON m.cache = :store AND m.cache_key = organisations.id::text
                                      AND m.version = :store_v
         WHERE organisations.id = ANY(CAST(:ids AS uuid[]))
    """), {"ids": ids, "store": STORE, "store_v": VERSION, "board_v": leaderboard_cache.VERSION,
           "records_v": records_cache.VERSION})).mappings().all()
    versions = _versions()
    out = []
    for r in rows:
        if r["synced"] is None:
            continue                 # never synced: nothing to build, and its first sync builds it
        built = None
        if r["marked"] is not None:
            if r["marker"].get("versions") == versions and not r["marker"].get("failures"):
                built = float(r["marked"])
        elif r["boards"] is not None and r["records"] is not None:
            built = min(float(r["boards"]), float(r["records"]))
        if built is not None and float(r["synced"]) <= built + SYNC_SLACK_SECONDS:
            continue
        out.append((built is not None, not r["listed"], built or 0.0, r["id"]))
    return [o[-1] for o in sorted(out)]


def _in_window(local: datetime) -> bool:
    return WINDOW_START <= local.hour < WINDOW_END


async def _should_stop() -> bool:
    """The window has closed, or a Super Admin's scheduled rebuild is waiting for the runner."""
    if not _in_window(datetime.now(LOCAL_TZ)):
        return True
    from app.models.db import async_session_maker
    async with async_session_maker() as s:
        return (await s.execute(text(
            "SELECT 1 FROM public_cache_schedules WHERE status = 'pending' AND run_at <= now() LIMIT 1"))).first() is not None


async def tick(local: "datetime | None" = None) -> int:
    """Start tonight's top-up if it is time and the runner is free. Returns how many clubs it started. Never raises."""
    global _last_night
    try:
        from app.models.db import async_session_maker
        from app.services import public_cache
        local = local or datetime.now(LOCAL_TZ)
        if not ENABLED or not public_cache.ENABLED or not _in_window(local) or _last_night == local.date():
            return 0
        if public_cache.bulk_status()["running"]:
            return 0
        async with async_session_maker() as s:
            ids = await due_clubs(s)
        if not ids:
            _last_night = local.date()
            logger.info("public cache top-up: every live club is built")
            return 0

        async def on_club(done, total, failed):
            if done < total and await _should_stop():
                public_cache.cancel_bulk()

        async def on_finish(done, total, failed, cancelled):
            global _last_night
            if not cancelled:
                _last_night = local.date()      # a club that failed is tried again tomorrow, not all night
            logger.info("public cache top-up: %d of %d clubs built, %d with failures%s",
                        done, total, failed, " (stopped early)" if cancelled else "")

        if not public_cache.start_bulk(ids, "topup", on_club=on_club, on_finish=on_finish):
            return 0
        logger.info("public cache top-up: building %d clubs", len(ids))
        return len(ids)
    except Exception:
        logger.exception("public cache top-up: a tick failed")
        return 0


async def run_forever() -> None:
    """The loop the lifespan starts."""
    while True:
        await asyncio.sleep(POLL_SECONDS)
        await tick()
