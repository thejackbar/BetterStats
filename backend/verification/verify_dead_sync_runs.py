"""A sync that blew up must not sit at 'running' for days, and Cancel must work on one that did. Real Postgres.

Reported (31 Dec 2026): the Usage page showed two syncs for Melville Cricket Club, 84h and 108h old, both at
"Season totals 5% (3/32)". They were the Sunday and Monday scheduled runs. A scheduled run opens its own
sync_runs row, and nothing closed that row when the run raised: the scheduler logged the error and went on to the
next club. Cancel only sets a flag for the sync's own loop to read, so it did nothing for a row with no loop.

Drives the shipped `sync_all_organisations`, `sync_organisation`, `_sync_organisation_impl`, `super_club_sync_control`,
`background_processes` and `cancel_background_sync`. Only the Cricket Australia client is stubbed.

CONTROL MODE. Against the commit before this change the crashed row reads 'running', the club's Cancel leaves both
old rows 'running', and the panel's cancel route is absent (read through getattr, so nothing crashes).

Run:  DATABASE_URL=postgresql+asyncpg://root@localhost:5544/suite python verification/verify_dead_sync_runs.py
      (the server needs max_locks_per_transaction of about 1024: it rebuilds the whole schema in one transaction)
"""
from __future__ import annotations

import asyncio
import os
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(os.environ.get("BACKEND", Path(__file__).resolve().parent.parent))))
os.environ.setdefault("SECRET_KEY", "verify-secret-key-for-tests-only")

import logging  # noqa: E402

from fastapi import HTTPException  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.jobs import scheduler  # noqa: E402
from app.models.db import Base, async_session_maker as Session, engine  # noqa: E402
from app.routers import club_admin, usage  # noqa: E402
from app.services import auto_sync, playhq_client, sync  # noqa: E402

PASS = FAIL = 0
BAD, GOOD = uuid.uuid4(), uuid.uuid4()
BOOM = "duplicate key value violates unique constraint"


LIFESPAN_DDL = [
    """CREATE TABLE IF NOT EXISTS onboarding_wizard_state (
        organisation_id UUID PRIMARY KEY REFERENCES organisations(id) ON DELETE CASCADE,
        completed_steps JSON NOT NULL DEFAULT '[]', dismissed_at TIMESTAMPTZ, sync_steps_shown_at TIMESTAMPTZ,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW())""",
    "ALTER TABLE onboarding_wizard_state ADD COLUMN IF NOT EXISTS skipped_steps JSON NOT NULL DEFAULT '[]'",
    "ALTER TABLE onboarding_wizard_state ADD COLUMN IF NOT EXISTS na_steps JSON NOT NULL DEFAULT '[]'",
    """CREATE TABLE IF NOT EXISTS audit_logs (
        id SERIAL PRIMARY KEY, created_at TIMESTAMPTZ DEFAULT NOW(), org_id UUID NOT NULL, user_id UUID,
        action TEXT NOT NULL, target_type TEXT, target_id TEXT, details JSONB DEFAULT '{}')""",
    """CREATE TABLE IF NOT EXISTS usage_events (
        id BIGSERIAL PRIMARY KEY, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), event_type TEXT NOT NULL DEFAULT 'api',
        method TEXT NOT NULL, path TEXT NOT NULL, route TEXT, status INTEGER NOT NULL DEFAULT 0, duration_ms INTEGER,
        user_id UUID, org_id UUID, ip_hash TEXT, user_agent TEXT, referer TEXT, metadata JSONB DEFAULT '{}')""",
    "ALTER TABLE usage_events ADD COLUMN IF NOT EXISTS visitor_id UUID",
    """CREATE TABLE IF NOT EXISTS platform_settings (
        id INTEGER PRIMARY KEY DEFAULT 1 CHECK (id = 1), settings JSONB NOT NULL DEFAULT '{}',
        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW())""",
    "INSERT INTO platform_settings (id, settings) VALUES (1, '{}') ON CONFLICT (id) DO NOTHING",
]


def check(label, got, want=True):
    global PASS, FAIL
    if got == want:
        PASS += 1
        print(f"  ok   {label}")
    else:
        FAIL += 1
        print(f"  FAIL {label}: got {got!r}, want {want!r}")


async def rows(org=None, kind=None):
    async with Session() as s:
        q = "SELECT id, org_id, kind, status, error, control, completed_at FROM sync_runs WHERE true"
        p = {}
        if org:
            q += " AND org_id = :o"
            p["o"] = org
        if kind:
            q += " AND kind = :k"
            p["k"] = kind
        return (await s.execute(text(q + " ORDER BY started_at"), p)).mappings().all()


async def clear():
    async with Session() as s:
        await s.execute(text("DELETE FROM sync_runs"))
        await s.commit()


async def club_cancel(org):
    async with Session() as s:
        try:
            return (await club_admin.super_club_sync_control(
                str(org), club_admin.SyncControlRequest(action="cancel"), current_user=None, db=s))["status"]
        except HTTPException as e:
            return e.status_code


async def panel_cancel(run_id):
    fn = getattr(usage, "cancel_background_sync", None)
    if fn is None:
        return "no such route"
    try:
        return (await fn(run_id, _=None))["status"]
    except HTTPException as e:
        return e.status_code


async def panel():
    async with Session() as s:
        return {x["run_id"]: x for x in (await usage.background_processes(_=None, db=s))["syncs"]}


async def main():
    # The passes after the sync read tables this harness does not build; each is caught and logged by the sync.
    logging.disable(logging.CRITICAL)
    async with engine.begin() as c:
        await c.execute(text("DROP SCHEMA public CASCADE"))
        await c.execute(text("CREATE SCHEMA public"))
        await c.run_sync(Base.metadata.create_all)
        # Raw-SQL lifespan tables the panel reads and create_all cannot see (main.py lifespan, copied).
        for ddl in LIFESPAN_DDL:
            await c.execute(text(ddl))
        for i, n in ((BAD, "Bad CC"), (GOOD, "Good CC")):
            await c.execute(text("INSERT INTO organisations (id, name, slug, is_active) VALUES (:i, :n, :s, true)"),
                            {"i": i, "n": n, "s": n.lower().replace(" ", "-")})

    # ── Cricket Australia, stubbed ──
    async def get_organisation(o):
        return {"id": o, "name": "", "shortName": ""}

    async def lookup(*a):
        return None

    async def seasons(o):
        return [{"id": str(uuid.uuid5(uuid.UUID(o), str(y))), "name": f"Summer {y}", "startDate": f"{y}-07-01"}
                for y in (2026, 2025, 2024)]

    calls = {"n": 0}
    gate = {"hold": None, "reached": None}

    async def teams(o, season):
        calls["n"] += 1
        if gate["hold"] is not None:
            gate["reached"].set()
            await gate["hold"].wait()
        if o == str(BAD) and gate["hold"] is None and calls["n"] >= 2:
            raise RuntimeError(BOOM)
        return []

    async def none(*a, **k):
        return []

    async def no_games(*a, **k):
        return {"gr_games_new": 0}

    playhq_client.get_organisation = get_organisation
    playhq_client.lookup_playhq_id = lookup
    playhq_client.get_seasons = seasons
    playhq_client.get_teams = teams
    playhq_client.get_batting_stats = playhq_client.get_bowling_stats = playhq_client.get_fielding_stats = none
    sync.sync_grassroots_game_level_data = no_games

    async def eligible(session):
        from sqlalchemy import select
        from app.models.db import Organisation
        got = (await session.execute(select(Organisation).order_by(Organisation.name))).scalars().all()
        return got, []

    auto_sync.eligible_clubs = eligible

    print("\nA scheduled run that raises")
    await scheduler.sync_all_organisations()
    bad, good = await rows(BAD), await rows(GOOD)
    check("one row for the club that failed", len(bad), 1)
    check("it is closed as an error", bad[0]["status"], "error")
    check("it says why", BOOM in (bad[0]["error"] or ""))
    check("it has an end time", bad[0]["completed_at"] is not None)
    check("the next club still synced, and its row is a success", [r["status"] for r in good], ["success"])
    check("nothing is left listed as live", getattr(sync, "_LIVE_RUNS", {}), {})

    print("\nTwo old rows left at 'running' with nothing behind them (as reported)")
    await clear()
    old = [await sync.start_sync_run(BAD, "org_full") for _ in range(2)]
    seen = await panel()
    check("the panel lists both", len(seen), 2)
    check("and says neither is running", [seen[str(r)].get("dead") for r in old], [True, True])
    check("the club's Cancel says cancelled, not 'requested'", await club_cancel(BAD), "cancelled")
    check("one press closes both", [r["status"] for r in await rows(BAD)], ["cancelled", "cancelled"])
    check("the panel is empty", await panel(), {})
    check("a second press says there is nothing to cancel", await club_cancel(BAD), 409)

    await clear()
    a, b = [await sync.start_sync_run(BAD, "org_recent") for _ in range(2)]
    check("the panel's Clear closes the one pressed", await panel_cancel(a), "cancelled")
    check("and only that one", {r["id"]: r["status"] for r in await rows(BAD)}, {a: "cancelled", b: "running"})
    check("pressing it again says it has finished", await panel_cancel(a), 409)

    print("\nA live sync, with a dead row from an earlier try beside it")
    await clear()
    dead = await sync.start_sync_run(GOOD, "org_full")
    gate["hold"], gate["reached"] = asyncio.Event(), asyncio.Event()
    task = asyncio.create_task(sync.sync_organisation(str(GOOD), kind="org_full"))
    await asyncio.wait_for(gate["reached"].wait(), 20)
    live = next(r["id"] for r in await rows(GOOD) if r["id"] != dead)
    seen = await panel()
    check("the panel tells them apart", (seen[str(live)].get("dead"), seen[str(dead)].get("dead")), (False, True))
    check("Cancel on the live one is a request", await panel_cancel(live), "cancel_requested")
    st = {r["id"]: (r["status"], r["control"]) for r in await rows(GOOD)}
    check("it is still running until its next checkpoint", st[live], ("running", "cancel"))
    check("the panel says it is stopping", (await panel())[str(live)].get("cancelling"), True)
    check("Clear on the dead one is immediate", await panel_cancel(dead), "cancelled")
    gate["hold"].set()
    try:
        await asyncio.wait_for(task, 20)
        ended = "finished"
    except sync.SyncControlSignal as sig:
        ended = sig.action
    check("the live sync stops at its checkpoint", ended, "cancel")
    check("and its row says cancelled, not error", {r["id"]: r["status"] for r in await rows(GOOD)},
          {live: "cancelled", dead: "cancelled"})
    gate["hold"] = None

    print("\nThe gap before a sync's task starts, and jobs that are not club syncs")
    await clear()
    from app.routers.organisations import _org_sync_running
    _org_sync_running.add(str(GOOD))
    r = await sync.start_sync_run(GOOD, "org_full")
    check("a club held by Sync Now is not called dead", (await panel())[str(r)].get("dead"), False)
    _org_sync_running.discard(str(GOOD))
    await clear()
    g = await sync.start_sync_run(GOOD, "competition_grouping")
    seen = (await panel())[str(g)]
    check("a grouping job offers no Cancel and is not called dead", (seen.get("can_cancel"), seen.get("dead")), (False, False))
    check("and cannot be cancelled by id", await panel_cancel(g), 409)
    check("so it is left alone", (await rows(GOOD))[0]["status"], "running")

    await engine.dispose()
    print(f"\n{PASS} passed, {FAIL} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
