"""Segments: the "ended early" trial state.

Asked for on BetterAdmin Campaigns: a "Leave when" rule of "BetterStats trial expired" takes EVERY club out
when its trial ends, so a step timed for after the trial never sends. What is wanted is the club whose trial
was cut short. A trial that ran out and one that was ended leave the same row; a removed module leaves none.

This drives the SHIPPED services/module_subscriptions functions (the ones the Super Admin routes call) on a
real Postgres session, commits, then reads the shipped segment engine.

    python -m verification.verify_trial_ended_early
    VERIFY_CONTROL=no_record python -m verification.verify_trial_ended_early    (the writer switched off)
"""

from __future__ import annotations

import asyncio
import datetime as dt
import os
import sys
import uuid

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import selectinload

from app.models.db import Base, CommsContact, MarketingClub, Organisation
from app.services import comms_segments, module_subscriptions as ms, trial_early_end
from app.services.trial_early_end_ddl import STATEMENTS as EARLY_DDL

DB_URL = os.environ.get(
    "VERIFY_DATABASE_URL", "postgresql+asyncpg://postgres@127.0.0.1:55432/verify_trial_early")
CONTROL = os.environ.get("VERIFY_CONTROL", "")
if CONTROL == "no_record":
    trial_early_end.note = lambda *a, **k: False

PASS: list[str] = []
FAIL: list[str] = []


def check(name: str, ok: bool, detail="") -> None:
    (PASS if ok else FAIL).append(name)
    print(f"  {'PASS' if ok else 'FAIL'}  {name}{'' if ok else f'  ({detail})'}")


NOW = dt.datetime.now(dt.timezone.utc)
D = dt.timedelta


async def names(db, org, rules) -> set:
    rows = await comms_segments.resolve_contacts(db, org, {"match": "all", "rules": rules})
    return {c.email.split("@")[0] for c in rows}


def mt(value, op="eq"):
    return {"field": "module_trial", "op": op, "value": value}


async def main() -> int:
    engine = create_async_engine(DB_URL)
    async with engine.begin() as conn:
        await conn.execute(text("DROP SCHEMA public CASCADE"))
        await conn.execute(text("CREATE SCHEMA public"))
        await conn.run_sync(Base.metadata.create_all)
        # The shipped DDL, twice: it runs on every boot and must not fail on a table that exists.
        for _ in range(2):
            for stmt in EARLY_DDL:
                await conn.execute(text(stmt))

    Session = async_sessionmaker(engine, expire_on_commit=False)
    async with Session() as db:
        outreach = Organisation(id=uuid.uuid4(), name="BetterCricket", slug="bettercricket",
                                is_marketing_outreach=True)
        db.add(outreach)
        ids: dict[str, uuid.UUID] = {}

        async def club(label, onboarded=True):
            org_id = None
            if onboarded:
                org = Organisation(id=uuid.uuid4(), name=f"{label} CC", slug=f"{label}-cc")
                db.add(org)
                org_id = ids[label] = org.id
            await db.flush()
            mc = MarketingClub(id=uuid.uuid4(), name=f"{label} CC", grassroots_guid=f"g-{label}",
                               existing_org_id=org_id, utm_code=f"{label}-cc")
            db.add(mc)
            await db.flush()
            db.add(CommsContact(id=uuid.uuid4(), organisation_id=outreach.id, email=f"{label}@example.com",
                                marketing_club_id=mc.id, source="directory"))
            await db.commit()

        async def load(label):
            return (await db.execute(
                select(Organisation).where(Organisation.id == ids[label])
                .options(selectinload(Organisation.module_subscriptions))
                .execution_options(populate_existing=True))).scalar_one()

        async def trial(label, modules=("core", "select", "admin"), start=NOW - D(days=3), end=NOW + D(days=11)):
            org = await load(label)
            for m in modules:
                ms.start_trial_billing(org, m, start=start, end=end, now=start)
            await db.commit()
            return await load(label)

        LABELS = ["screen-update", "screen-restart", "screen-extend", "running", "end-moved", "removed", "cancelled", "ran-out", "removed-after-expiry",
                  "extended-after", "bought-after", "moved-later", "shortened-future", "all-ended",
                  "moved-back-then-forward", "never"]
        for label in LABELS:
            await club(label)
        await club("prospect", onboarded=False)

        # THE SCREEN'S OWN PATH. The Super Admin club screen's trial "Update" re-posts the trial with
        # its stored start (cut to the minute by the date input) and the edited end, through
        # start_trial_billing. It never calls set_trial_end_billing.
        START = NOW - D(days=3)
        org = await trial("screen-update", start=START)
        ms.start_trial_billing(org, "core", start=START.replace(second=0, microsecond=0),
                               end=NOW - D(minutes=5), days=14)
        # The same button used to start the trial afresh, shorter than what was left. A new trial.
        org = await trial("screen-restart", modules=("core",), start=START, end=NOW + D(days=20))
        ms.start_trial_billing(org, "core", start=NOW, end=NOW + D(days=7), days=14)
        # And used to push the end out.
        org = await trial("screen-extend", modules=("core",), start=START)
        ms.start_trial_billing(org, "core", start=START.replace(second=0, microsecond=0),
                               end=NOW + D(days=40), days=14)
        # A trial on every module, left alone.
        await trial("running")
        # THE CASE: BetterStats ended by moving its end date to the past; the others run on.
        org = await trial("end-moved")
        ms.set_trial_end_billing(org, "core", NOW - D(minutes=5), now=NOW)
        # BetterStats removed while its trial was running.
        org = await trial("removed")
        ms.remove_billing(org, "core", now=NOW)
        # BetterStats trial cancelled while running (the row stays, status cancelled).
        org = await trial("cancelled")
        ms.set_status_billing(org, "core", "cancelled", now=NOW)
        # A trial that ran its full course. Nobody ended it.
        await trial("ran-out", modules=("core",), start=NOW - D(days=20), end=NOW - D(days=6))
        # Removed, but only after it had already run out: nothing was cut short.
        org = await trial("removed-after-expiry", modules=("core",), start=NOW - D(days=20), end=NOW - D(days=6))
        ms.remove_billing(org, "core", now=NOW)
        # Ended early, then given back by the sales "Extend trial" action.
        org = await trial("extended-after", modules=("core",))
        ms.set_trial_end_billing(org, "core", NOW - D(minutes=5), now=NOW)
        await db.commit()
        org = await load("extended-after")
        ms.extend_trial_for_org(org, days=7, reset_start=True, now=NOW + D(seconds=1))
        # Removed while running, then bought.
        org = await trial("bought-after", modules=("core",))
        ms.remove_billing(org, "core", now=NOW)
        await db.commit()
        org = await load("bought-after")
        ms.set_status_billing(org, "core", "active", now=NOW)
        # End date moved LATER. Not an early end.
        org = await trial("moved-later", modules=("core",))
        ms.set_trial_end_billing(org, "core", NOW + D(days=30), now=NOW)
        # End date moved earlier but still ahead: running today, cut short once that day passes.
        org = await trial("shortened-future", modules=("core",))
        ms.set_trial_end_billing(org, "core", NOW + D(days=2), now=NOW)
        # Every module ended early, so no trial is running at the club at all.
        org = await trial("all-ended", modules=("core", "select"))
        ms.set_trial_end_billing(org, "core", NOW - D(minutes=5), now=NOW)
        ms.set_trial_end_billing(org, "select", NOW - D(minutes=5), now=NOW)
        # Ended early, then the end date was put forward again, and THAT date has since passed.
        org = await trial("moved-back-then-forward", modules=("core",))
        ms.set_trial_end_billing(org, "core", NOW - D(minutes=5), now=NOW)
        await db.commit()
        org = await load("moved-back-then-forward")
        ms.set_trial_end_billing(org, "core", NOW + D(days=5), now=NOW)
        await db.commit()
        # Time passes: that later end is now in the past. Only the dates are aged; no record is touched.
        await db.execute(text("UPDATE module_trial_early_ends SET ended_at = ended_at - interval '9 days' "
                              "WHERE organisation_id = :o"), {"o": ids["moved-back-then-forward"]})
        await db.execute(text("UPDATE org_module_subscriptions SET trial_ends_at = trial_ends_at - interval '9 days', "
                              "trial_started_at = trial_started_at - interval '9 days' WHERE organisation_id = :o"),
                         {"o": ids["moved-back-then-forward"]})
        await db.commit()

        recs = {(str(o), m, h) for o, m, h in (await db.execute(text(
            "SELECT organisation_id, module_key, how FROM module_trial_early_ends"))).all()}
        by = lambda label: {(m, h) for o, m, h in recs if o == str(ids[label])}

        print("\n── What gets recorded ──")
        check("moving a running trial's end to the past records it", by("end-moved") == {("core", "end_moved")}, by("end-moved"))
        check("the club screen's trial Update with an earlier end records it",
              by("screen-update") == {("core", "end_moved")}, by("screen-update"))
        check("the same button starting a fresh, shorter trial records nothing",
              by("screen-restart") == set(), by("screen-restart"))
        check("the same button pushing the end out records nothing",
              by("screen-extend") == set(), by("screen-extend"))
        check("removing a module with a running trial records it", by("removed") == {("core", "removed")}, by("removed"))
        check("cancelling a running trial records it", by("cancelled") == {("core", "cancelled")}, by("cancelled"))
        check("a trial that ran out records nothing", by("ran-out") == set(), by("ran-out"))
        check("removing a module whose trial had already run out records nothing",
              by("removed-after-expiry") == set(), by("removed-after-expiry"))
        check("moving the end LATER records nothing", by("moved-later") == set(), by("moved-later"))
        check("a trial left alone records nothing", by("running") == set(), by("running"))

        print("\n── Module trial: BetterStats ended early ──")
        early = await names(db, outreach, [mt("core:ended_early")])
        check("ended early is exactly the clubs whose BetterStats trial was cut short",
              early == {"screen-update", "end-moved", "removed", "cancelled", "all-ended"}, sorted(early))
        expired = await names(db, outreach, [mt("core:expired")])
        check("a full-length trial that ran out is expired and NOT ended early (the after-trial steps keep it)",
              "ran-out" in expired and "ran-out" not in early, (sorted(expired), sorted(early)))
        check("extending the trial afterwards gives it back", "extended-after" not in early
              and "extended-after" in await names(db, outreach, [mt("core:in_trial")]))
        check("buying the module afterwards is not an early end", "bought-after" not in early)
        check("an end moved back and then forward again is an ordinary expiry once it passes",
              "moved-back-then-forward" not in early and "moved-back-then-forward" in expired, sorted(early))
        check("an end moved earlier but still ahead is still running today",
              "shortened-future" not in early and "shortened-future" in await names(db, outreach, [mt("core:in_trial")]))
        check("the other modules are untouched: BetterSelect is not ended early for the reported club",
              "end-moved" not in await names(db, outreach, [mt("select:ended_early")]))
        got = await names(db, outreach, [mt("core:ended_early", op="neq")])
        everyone = set(LABELS) | {"prospect"}
        check("is not ended early is every other club", got == everyone - early, sorted(got ^ (everyone - early)))

        # The day the shortened trial's new end passes.
        await db.execute(text("UPDATE module_trial_early_ends SET ended_at = ended_at - interval '3 days' "
                              "WHERE organisation_id = :o"), {"o": ids["shortened-future"]})
        await db.execute(text("UPDATE org_module_subscriptions SET trial_ends_at = trial_ends_at - interval '3 days' "
                              "WHERE organisation_id = :o"), {"o": ids["shortened-future"]})
        await db.commit()
        check("once that earlier end passes, it reads ended early",
              "shortened-future" in await names(db, outreach, [mt("core:ended_early")]))

        print("\n── Club trial ended early ──")
        got = await names(db, outreach, [{"field": "trial_status", "op": "eq", "value": "ended_early"}])
        check("club level: nothing running now and a trial was cut short",
              got == {"all-ended", "shortened-future"}, sorted(got))
        check("a club with other modules still on trial is not 'club trial ended early'",
              "end-moved" not in got and "removed" not in got)

    await engine.dispose()
    print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
