"""Segments -> "Days left in trial": a club that signed up TODAY reads 14, and "equal to" exists.

Reported: a segment of clubs that signed up today (14 days left) came back with 4 clubs where the
Trial Summary showed 2. "Days left" was the FLOOR of the elapsed hours, so nobody could ever read 14
(a trial of exactly 14 days has already lost some hours by the time anybody looks), and everybody who
signed up in the last 24 hours read 13: today's signups and yesterday's together. It is now the
calendar days to the end date in Perth, the same figure the Trial Summary and {{trial_days_left}} use.

Runs the SHIPPED engine, summary row builder and campaign scheduler against a real Postgres.

    VERIFY_DATABASE_URL=postgresql+asyncpg://postgres:pw@127.0.0.1:5432/verify_trial_days python -m verification.verify_trial_days_calendar
"""
from __future__ import annotations

import asyncio
import datetime as dt
import os
import sys
import uuid
from types import SimpleNamespace
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models.db import Base, CommsContact, MarketingClub, Organisation, OrgModuleSubscription
from app.services import club_trial_window as ctw
from app.services import comms_segments, comms_sequences, crm as crm_service, trial_summary
from app.routers.comms import _send_vars

DB_URL = os.environ.get("VERIFY_DATABASE_URL", "postgresql+asyncpg://postgres:pw@127.0.0.1:5432/verify_trial_days")
PASS: list[str] = []
FAIL: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    (PASS if ok else FAIL).append(name if ok else f"{name} ({detail})")
    print(f"  {'PASS' if ok else 'FAIL'}  {name}{'' if ok else f'  ({detail})'}")


# Read through getattr so a control run on the previous commit reports instead of crashing.
TZ = getattr(ctw, "TRIAL_TZ", ZoneInfo("Australia/Perth"))
NOW = dt.datetime.now(dt.timezone.utc)
TODAY = NOW.astimezone(TZ).date()


def perth(day_offset: int, hour: int, minute: int = 0) -> dt.datetime:
    local = dt.datetime.combine(TODAY + dt.timedelta(days=day_offset), dt.time(hour, minute), tzinfo=TZ)
    return local.astimezone(dt.timezone.utc)


async def main() -> int:
    engine = create_async_engine(DB_URL)
    async with engine.begin() as conn:
        await conn.execute(text("DROP SCHEMA public CASCADE"))
        await conn.execute(text("CREATE SCHEMA public"))
        await conn.run_sync(Base.metadata.create_all)
        from app.services.club_teaser_ddl import STATEMENTS as TEASER_DDL
        for stmt in TEASER_DDL:
            await conn.execute(text(stmt))
    Session = async_sessionmaker(engine, expire_on_commit=False)

    async with Session() as db:
        outreach = Organisation(id=uuid.uuid4(), name="BetterCricket", slug="bettercricket", is_marketing_outreach=True)
        db.add(outreach)
        await db.flush()
        # Trial ends, as Perth wall-clock. A 14-day trial started this morning ends on today + 14.
        ends = {
            "today-early": perth(14, 6),        # signed up at 6am Perth today
            "today-late": perth(14, 23, 30),    # signed up at 11:30pm Perth today (ends late on day 14)
            "yesterday-pm": perth(13, 18),      # signed up yesterday evening: well inside 24 hours
            "two-days-ago": perth(12, 9),
            "next-week": perth(7, 12),
            "ends-today": perth(0, 23, 59),
            "expired-3": NOW - dt.timedelta(days=3.2),
        }
        # A club with a late-ending module and an early-ending one: the later one stands.
        multi = [("core", perth(14, 8)), ("select", perth(9, 8))]
        contacts, mclubs = {}, {}
        for label, end in list(ends.items()) + [("multi", None)]:
            org = Organisation(id=uuid.uuid4(), name=f"{label} CC", slug=f"{label}-cc")
            db.add(org)
            await db.flush()
            for module, e in (multi if label == "multi" else [("core", end)]):
                db.add(OrgModuleSubscription(id=uuid.uuid4(), organisation_id=org.id, module_key=module,
                                             status="trial", trial_ends_at=e))
            mc = MarketingClub(id=uuid.uuid4(), name=f"{label} CC", grassroots_guid=f"g-{label}",
                               existing_org_id=org.id, utm_code=f"{label}-cc")
            db.add(mc)
            await db.flush()
            c = CommsContact(id=uuid.uuid4(), organisation_id=outreach.id, email=f"{label}@example.com",
                             name=label, marketing_club_id=mc.id, source="directory")
            db.add(c)
            contacts[label], mclubs[label] = c, mc
        await db.commit()

    async def who(op, n):
        async with Session() as db:
            o = await db.get(Organisation, outreach.id)
            got = await comms_segments.resolve_contacts(db, o, {"match": "all", "rules": [
                {"field": "trial_days_left", "op": op, "value": n}]})
            return {c.name for c in got}

    print("a club that signed up today reads 14")
    check("equal to 14 is exactly the clubs whose trial ends 14 days out, whatever the hour",
          await who("eq", 14) == {"today-early", "today-late", "multi"}, sorted(await who("eq", 14)))
    check("equal to 13 is yesterday's signup and not today's", await who("eq", 13) == {"yesterday-pm"},
          sorted(await who("eq", 13)))
    check("at least 14 is today's signups (it used to be nobody)", await who("gte", 14) == {"today-early", "today-late", "multi"})
    check("at least 13 is today's and yesterday's together",
          await who("gte", 13) == {"today-early", "today-late", "multi", "yesterday-pm"})
    check("at most 7 reaches the clubs ending within a week", await who("lte", 7) == {"next-week", "ends-today"},
          sorted(await who("lte", 7)))
    check("equal to 0 is the club ending later today and not the one that has finished",
          await who("eq", 0) == {"ends-today"}, sorted(await who("eq", 0)))
    check("a finished trial is never in a days-left answer, whatever the number",
          "expired-3" not in await who("lte", 999) and "expired-3" not in await who("eq", -1))
    check("a club with several module trials counts from the LAST one, as before",
          "multi" in await who("eq", 14) and "multi" not in await who("eq", 9))

    print("the figure the email prints is the figure the segment uses")
    async with Session() as db:
        for label, want in [("today-early", "14"), ("today-late", "14"), ("yesterday-pm", "13"),
                            ("next-week", "7"), ("ends-today", "0")]:
            v = await _send_vars(db, contacts[label], mclubs[label])
            check(f"{label}: {{{{trial_days_left}}}} prints {want}", v.get("trial_days_left") == want,
                  repr(v.get("trial_days_left")))
        v = await _send_vars(db, contacts["expired-3"], mclubs["expired-3"])
        check("a finished trial prints no days left, never 0", v.get("trial_days_left") == "")

    print("the Sales workspace and CRM card agree")
    async with Session() as db:
        by_club = await crm_service.trial_days_remaining_by_club(db, {m.id: m for m in mclubs.values()})
        mins = {label: (min(by_club[mclubs[label].id].values()) if by_club.get(mclubs[label].id) else None)
                for label in mclubs}
        for label, want in [("today-early", 14), ("today-late", 14), ("yesterday-pm", 13), ("next-week", 7), ("ends-today", 0)]:
            check(f"{label}: the card's countdown reads {want}", mins[label] == want, mins[label])
        check("a finished trial is negative, so the card can show EXPIRED rather than a countdown",
              mins["expired-3"] is not None and mins["expired-3"] < 0, mins["expired-3"])
        check("a club with several module trials keeps one figure per module (the card shows the soonest)",
              sorted(by_club.get(mclubs["multi"].id, {}).values()) == [9, 14], by_club.get(mclubs["multi"].id))

    print("All Clubs agrees")
    try:
        from app.routers.club_admin import _module_subs_payload
    except ImportError:
        _module_subs_payload = None
    def sub(module, status, ends):
        return OrgModuleSubscription(id=uuid.uuid4(), organisation_id=uuid.uuid4(), module_key=module, status=status, trial_ends_at=ends)
    def rows_for(*subs):
        return {r["module"]: r for r in _module_subs_payload(SimpleNamespace(module_subscriptions=list(subs)))}
    if _module_subs_payload is None:
        check("the All Clubs payload exists", False, "import failed")
    else:
        r = rows_for(sub("core", "trial", ends["today-early"]))["core"]
        check("a trial row carries the same figure the segment uses (14 for a signup today)", r.get("trial_days_left") == 14, r.get("trial_days_left"))
        r = rows_for(sub("core", "trial", ends["yesterday-pm"]))["core"]
        check("and 13 for yesterday's", r.get("trial_days_left") == 13, r.get("trial_days_left"))
        r = rows_for(sub("core", "trial", ends["expired-3"]))["core"]
        check("a finished trial is negative", (r.get("trial_days_left") or 0) < 0, r.get("trial_days_left"))
        r = rows_for(sub("core", "active", None))["core"]
        check("a paying module has no trial figure", "trial_days_left" in r and r["trial_days_left"] is None, r.get("trial_days_left", "<absent>"))

    print("the Trial Summary agrees")
    for label in ("today-early", "today-late", "yesterday-pm", "ends-today"):
        plan = [{"status": "trial", "trial_ends_at": ends[label].isoformat()}]
        row = trial_summary.club_status(SimpleNamespace(archived_at=None, is_active=True, subscription_status="",
                                                        stripe_subscription_id=None), plan, NOW)
        want = (ends[label].astimezone(TZ).date() - TODAY).days
        check(f"{label}: summary days_left == {want}", row["days_left"] == want, row["days_left"])

    print("campaign steps follow the same day")
    seq = SimpleNamespace(timezone="Australia/Perth", send_time="09:00")
    enrol = SimpleNamespace(enrolled_at=NOW, last_step_at=None)
    win = ctw.TrialWindow(ends["today-early"], now=NOW)
    kind, at = comms_sequences.compute_due(seq, {"anchor": "trial_end", "offset_days": 7}, enrol, win, NOW)
    want_day = TODAY + dt.timedelta(days=7)
    check("a '7 days left' step goes out on the Perth date that reads 7, at the send time",
          kind == "at" and at.astimezone(TZ).date() == want_day and at.astimezone(TZ).hour == 9, (kind, at))
    check("and the figure that email prints is 7", ctw.days_left(ctw.TrialWindow(ends["today-early"]).ends_at, at) == 7)
    kind, at = comms_sequences.compute_due(seq, {"anchor": "trial_end", "offset_days": 14}, enrol, win, NOW)
    check("a '14 days left' step for a club that signed up this morning is due today",
          kind == "at" and at.astimezone(TZ).date() == TODAY, (kind, at))
    kind, why = comms_sequences.compute_due(seq, {"anchor": "trial_end", "offset_days": 15}, enrol, win, NOW)
    check("a '15 days left' step has already gone by and is skipped with the reason", kind == "skip" and "passed" in why, (kind, why))
    early = ctw.TrialWindow(perth(5, 6), now=NOW)
    kind, why = comms_sequences.compute_due(seq, {"anchor": "trial_end", "offset_days": 0}, enrol, early, NOW)
    check("a '0 days left' step is skipped when the trial ends before the send time that day",
          kind == "skip" and "before" in why, (kind, why))

    print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
    if FAIL:
        print("FAILED:\n  " + "\n  ".join(FAIL))
    await engine.dispose()
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
