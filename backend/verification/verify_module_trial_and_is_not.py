"""Segments: "Module trial" (one module's trial) and "is not" on the pick-one club fields.

Asked for on BetterAdmin, Segments: find a club that started a trial on every module and then had
only its BetterStats trial ended. "Club trial" reads the club as a whole (its latest end date), so
it says "running" for that club, and no field could say "not".

Runs the SHIPPED segment engine against a real Postgres. Against the previous commit the new field
and op are unknown, so the conditions drop and the checks fail.

    python -m verification.verify_module_trial_and_is_not
"""

from __future__ import annotations

import asyncio
import datetime as dt
import os
import sys
import uuid

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.auth.modules import expand_billing_module
from app.models.db import Base, CommsContact, MarketingClub, Organisation, OrgModuleSubscription
from app.services import comms_segments

DB_URL = os.environ.get(
    "VERIFY_DATABASE_URL", "postgresql+asyncpg://postgres@127.0.0.1:55432/verify_module_trial")

PASS: list[str] = []
FAIL: list[str] = []


def check(name: str, ok: bool, detail="") -> None:
    (PASS if ok else FAIL).append(name)
    print(f"  {'PASS' if ok else 'FAIL'}  {name}{'' if ok else f'  ({detail})'}")


NOW = dt.datetime.now(dt.timezone.utc)
LIVE = NOW + dt.timedelta(days=10)
PAST = NOW - dt.timedelta(days=2)
ADMIN = list(expand_billing_module("admin"))
OTHERS = ["select", "socials", "iq", "fantasy", *ADMIN]


async def names(db, org, rules, match="all") -> set:
    rows = await comms_segments.resolve_contacts(db, org, {"match": match, "rules": rules})
    return {c.email.split("@")[0] for c in rows}


def mt(value, op="eq", conj="and"):
    return {"field": "module_trial", "op": op, "value": value, "conj": conj}


async def main() -> int:
    engine = create_async_engine(DB_URL)
    async with engine.begin() as conn:
        await conn.execute(text("DROP SCHEMA public CASCADE"))
        await conn.execute(text("CREATE SCHEMA public"))
        await conn.run_sync(Base.metadata.create_all)

    Session = async_sessionmaker(engine, expire_on_commit=False)
    async with Session() as db:
        outreach = Organisation(id=uuid.uuid4(), name="BetterCricket", slug="bettercricket",
                                is_marketing_outreach=True)
        db.add(outreach)
        await db.flush()

        every = [(k, "trial", LIVE) for k in OTHERS]
        clubs = {
            # Every module on trial and running.
            "all-live": ([("core", "trial", LIVE)] + every, "WA"),
            # THE REPORTED CASE: all modules started, only BetterStats ended early.
            "stats-ended": ([("core", "trial", PAST)] + every, "WA"),
            # The same, but BetterStats was taken off the club (its row is deleted).
            "stats-removed": (every, "WA"),
            # BetterStats bought while the others are still on trial.
            "stats-bought": ([("core", "active", None)] + every, "VIC"),
            # Everything has run out.
            "all-expired": ([("core", "trial", PAST), ("select", "trial", PAST)], "VIC"),
            # BetterAdmin is several keys: one has run out, another still runs.
            "admin-part": ([(ADMIN[0], "trial", PAST), (ADMIN[1], "trial", LIVE)], "WA"),
            "admin-expired": ([(k, "trial", PAST) for k in ADMIN], "WA"),
            # A trial with no end date is running.
            "open-ended": ([("core", "trial", None)], "WA"),
            # Onboarded, never trialled.
            "never": ([], "WA"),
        }
        for label, (subs, state) in clubs.items():
            org = Organisation(id=uuid.uuid4(), name=f"{label} CC", slug=f"{label}-cc")
            db.add(org)
            await db.flush()
            for module, status, ends in subs:
                db.add(OrgModuleSubscription(id=uuid.uuid4(), organisation_id=org.id,
                                             module_key=module, status=status, trial_ends_at=ends))
            mc = MarketingClub(id=uuid.uuid4(), name=f"{label} CC", grassroots_guid=f"g-{label}",
                               existing_org_id=org.id, utm_code=f"{label}-cc", state=state)
            db.add(mc)
            await db.flush()
            db.add(CommsContact(id=uuid.uuid4(), organisation_id=outreach.id,
                                email=f"{label}@example.com", marketing_club_id=mc.id, source="directory"))
        # In the directory, never onboarded: no organisation at all.
        mc = MarketingClub(id=uuid.uuid4(), name="Prospect CC", grassroots_guid="g-prospect",
                           utm_code="prospect-cc", state="WA")
        db.add(mc)
        await db.flush()
        db.add(CommsContact(id=uuid.uuid4(), organisation_id=outreach.id, email="prospect@example.com",
                            marketing_club_id=mc.id, source="directory"))
        # A hand-added contact with no club. A fact about a club must never match it, negated or not.
        db.add(CommsContact(id=uuid.uuid4(), organisation_id=outreach.id, email="noclub@example.com",
                            source="manual"))
        await db.commit()

        ALL_CLUBS = set(clubs) | {"prospect"}

        print("\n── Module trial: BetterStats ──")
        running = await names(db, outreach, [mt("core:in_trial")])
        check("running now: the clubs whose BetterStats trial has not ended",
              running == {"all-live", "open-ended"}, sorted(running))
        expired = await names(db, outreach, [mt("core:expired")])
        check("expired: a BetterStats trial row past its end",
              expired == {"stats-ended", "all-expired"}, sorted(expired))
        none = await names(db, outreach, [mt("core:none")])
        check("no trial on record: removed, bought, never trialled, never onboarded",
              none == {"stats-removed", "stats-bought", "admin-part", "admin-expired", "never", "prospect"},
              sorted(none))
        check("the three states split every club exactly once",
              running | expired | none == ALL_CLUBS and not (running & expired or running & none or expired & none),
              sorted((running | expired | none) ^ ALL_CLUBS))

        print("\n── The reported case ──")
        club_running = await names(db, outreach, [{"field": "trial_status", "op": "eq", "value": "in_trial"}])
        check("Club trial alone cannot see it: the club still reads as running",
              {"stats-ended", "stats-removed", "all-live"} <= club_running, sorted(club_running))
        got = await names(db, outreach, [
            {"field": "trial_status", "op": "eq", "value": "in_trial"}, mt("core:in_trial", op="neq")])
        check("club trial running AND BetterStats trial is not running",
              got == {"stats-ended", "stats-removed", "stats-bought", "admin-part"}, sorted(got))
        check("a club with every trial running is not in it", "all-live" not in got and "all-live" in running)
        got = await names(db, outreach, [
            {"field": "trial_status", "op": "eq", "value": "in_trial"}, mt("core:expired")])
        check("club trial running AND BetterStats trial expired is the ended-early club only",
              got == {"stats-ended"}, sorted(got))

        print("\n── BetterAdmin is several keys ──")
        got = await names(db, outreach, [mt("admin:in_trial")])
        check("running if any of its keys is running",
              got == {"all-live", "stats-ended", "stats-removed", "stats-bought", "admin-part"}, sorted(got))
        got = await names(db, outreach, [mt("admin:expired")])
        check("expired only when none of its keys is running", got == {"admin-expired"}, sorted(got))

        print("\n── is not ──")
        got = await names(db, outreach, [mt("core:in_trial", op="neq")])
        check("is not running: every other club, never the no-club contact",
              got == ALL_CLUBS - running, sorted(got ^ (ALL_CLUBS - running)))
        got = await names(db, outreach, [{"field": "trial_status", "op": "neq", "value": "in_trial"}])
        check("Club trial is not running: expired, never trialled and never onboarded",
              got == {"all-expired", "admin-expired", "never", "prospect"}, sorted(got))
        is_wa = await names(db, outreach, [{"field": "club_state", "op": "eq", "value": "WA"}])
        not_wa = await names(db, outreach, [{"field": "club_state", "op": "neq", "value": "WA"}])
        check("Club state is / is not split the clubs",
              not_wa == {"stats-bought", "all-expired"} and is_wa | not_wa == ALL_CLUBS and not is_wa & not_wa,
              (sorted(is_wa), sorted(not_wa)))
        got = await names(db, outreach, [{"field": "customer_status", "op": "neq", "value": "none"}])
        check("Customer status is not 'not a customer': the onboarded clubs",
              got == set(clubs), sorted(got ^ set(clubs)))
        got = await names(db, outreach, [
            {"field": "tag", "op": "has", "value": "nothing-has-this"}, mt("core:in_trial", op="neq", conj="or")])
        check("under OR the no-club contact still does not match a negated club fact",
              "noclub" not in got and got == ALL_CLUBS - running, sorted(got))

        print("\n── Unpicked and unknown values ──")
        everyone = await names(db, outreach, [])
        check("(the no-club contact is in the audience with no rules, so its absence above is real)",
              "noclub" in everyone, sorted(everyone))
        for bad in ("core:", ":expired", "nonsense:in_trial", "core:nonsense", ""):
            for op in ("eq", "neq"):
                got = await names(db, outreach, [mt(bad, op=op)])
                check(f"half-picked value {bad!r} with {op} is no condition, not its opposite",
                      got == ALL_CLUBS, sorted(got ^ ALL_CLUBS))
        got = await names(db, outreach, [{"field": "is_subscriber", "op": "neq", "value": "yes"}])
        base = await names(db, outreach, [{"field": "is_subscriber", "op": "eq", "value": "yes"}])
        check("'is not' on a field that is not negatable is read as 'is'", got == base, (sorted(got), sorted(base)))

    await engine.dispose()
    print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
