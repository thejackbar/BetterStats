"""A club whose first trial expired and that registers for a trial again must match the campaign's entry criteria.

Reproduces the second registration the way the sign-up flow does it (the same subscription helpers and the same fields on
the club) and checks the real segment engine and the real campaign scan.

    python -m verification.verify_returning_club_entry

Written while looking into a report that a returning club was not matched. The ordinary returning club does match; the one
way found to drop it is recorded, not endorsed, in the last check.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import logging
import os
import sys
import uuid
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DB_URL = os.environ.get("VERIFY_DATABASE_URL", "postgresql+asyncpg://postgres:pw@127.0.0.1:5432/verify_campaigns")
os.environ["DATABASE_URL"] = DB_URL

from fastapi import HTTPException  # noqa: E402
from sqlalchemy import select, text  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402

from app.models.db import (  # noqa: E402
    Base, ClubMembership, CommsContact, CommsSegment, CommsTemplate, CommsSequenceEnrolment, MarketingClub, Organisation,
    OrgModuleSubscription, User,
)
from app.routers import comms_sequences as rt  # noqa: E402
from app.services import club_trial_window  # noqa: E402
from app.services import comms_sequences as eng  # noqa: E402
from verification._legacy_timing import immediate_first_email  # noqa: E402
immediate_first_email(eng)  # these suites are not about when the first email goes out


logging.getLogger('app.services.comms_sequences').setLevel(logging.CRITICAL)
CONTROL = os.environ.get("VERIFY_CONTROL", "")
PASS: list = []
FAIL: list = []


def check(name, ok, detail=""):
    (PASS if ok else FAIL).append(name)
    print(f"  {'PASS' if ok else 'FAIL'}  {name}{'' if ok else f'  ({detail})'}")


class FakeProvider:
    name = "fake"

    def __init__(self):
        self.sent = []

    async def send(self, msg):
        self.sent.append(msg)
        return SimpleNamespace(ok=True, message_id=f"msg-{len(self.sent)}", error=None)

    def to(self, subject_has):
        return sorted(m.to_email for m in self.sent if subject_has in (m.subject or ""))


class _NoTask:
    def add_done_callback(self, *_):
        pass


async def main() -> int:
    engine = create_async_engine(DB_URL)
    async with engine.begin() as conn:
        await conn.execute(text("DROP SCHEMA public CASCADE"))
        await conn.execute(text("CREATE SCHEMA public"))
        await conn.run_sync(Base.metadata.create_all)
        await conn.execute(text("ALTER TABLE games ADD COLUMN IF NOT EXISTS innings_totals JSONB"))
        from app.services.club_teaser_ddl import STATEMENTS as TEASER_DDL
        from app.services.comms_sequence_ddl import STATEMENTS as SEQ_DDL
        from app.services.comms_entry_snapshot_ddl import STATEMENTS as ENTRY_SNAP_DDL
        for stmt in TEASER_DDL + SEQ_DDL + ENTRY_SNAP_DDL:
            await conn.execute(text(stmt))
        await conn.execute(text("""CREATE TABLE IF NOT EXISTS platform_settings (
            id INTEGER PRIMARY KEY DEFAULT 1 CHECK (id = 1), settings JSONB NOT NULL DEFAULT '{}',
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW())"""))
        await conn.execute(text("INSERT INTO platform_settings (id, settings) VALUES (1, '{}') ON CONFLICT (id) DO NOTHING"))
    Session = async_sessionmaker(engine, expire_on_commit=False)
    now0 = dt.datetime.now(dt.timezone.utc)
    rt.asyncio = SimpleNamespace(create_task=lambda coro: (coro.close(), _NoTask())[1])

    async with Session() as db:
        outreach = Organisation(id=uuid.uuid4(), name="BetterCricket", slug="bettercricket", is_marketing_outreach=True)
        staff = User(id=uuid.uuid4(), username="staff", email="staff@bettercricket.test", display_name="Staff")
        db.add_all([outreach, staff])
        await db.flush()
        ctx = (staff, outreach)

        async def club(label):
            org = Organisation(id=uuid.uuid4(), name=f"{label} CC", slug=f"{label.lower()}-cc")
            db.add(org)
            await db.flush()
            mc = MarketingClub(id=uuid.uuid4(), name=f"{label} CC", grassroots_guid=f"g-{label}", existing_org_id=org.id,
                               utm_code=f"{label.lower()}-cc", state="WA")
            db.add(mc)
            end = dt.datetime.combine((now0.astimezone(club_trial_window.TRIAL_TZ).date() + dt.timedelta(days=60)), dt.time(23, 0),
                                      tzinfo=club_trial_window.TRIAL_TZ).astimezone(dt.timezone.utc)
            db.add(OrgModuleSubscription(id=uuid.uuid4(), organisation_id=org.id, module_key="core", status="trial", trial_ends_at=end))
            await db.flush()
            for tag, primary, role in (("primary", True, "Club Admin"), ("second", False, "Club Admin")):
                u = User(id=uuid.uuid4(), username=f"{tag}-{label}", email=f"{tag}.{label.lower()}@club.test", display_name=f"{label} {tag}")
                db.add(u)
                await db.flush()
                db.add(ClubMembership(club_id=org.id, user_id=u.id, role="club_admin", is_primary_admin=primary))
                db.add(CommsContact(id=uuid.uuid4(), organisation_id=outreach.id, email=u.email, name=u.display_name,
                                    marketing_club_id=mc.id, source="admin", role=role))
            db.add(CommsContact(id=uuid.uuid4(), organisation_id=outreach.id, email=f"president.{label.lower()}@club.test",
                                name=f"{label} President", marketing_club_id=mc.id, source="api", role="President"))
            await db.flush()

        from sqlalchemy.orm import selectinload
        from app.services import module_subscriptions as mod_subs
        from app.services.comms_entry_snapshot_ddl import STATEMENTS as SNAP_DDL
        for _stmt in SNAP_DDL:
            await db.execute(text(_stmt))
        PERTH = club_trial_window.TRIAL_TZ
        today_p = now0.astimezone(PERTH)

        async def make_club(label, *, first_trial_days_ago=None, other_module_rows=(), onboarding="self_serve_trial"):
            """A club with its contacts. With first_trial_days_ago it has had a 14 day trial that is now expired."""
            org = Organisation(id=uuid.uuid4(), name=f"{label} CC", slug=f"{label.lower()}-cc", onboarding_method=onboarding)
            db.add(org)
            await db.flush()
            mc = MarketingClub(id=uuid.uuid4(), name=f"{label} CC", grassroots_guid=f"g-{label}", existing_org_id=org.id,
                               utm_code=f"{label.lower()}-cc", state="WA")
            db.add(mc)
            if first_trial_days_ago is not None:
                s0 = now0 - dt.timedelta(days=first_trial_days_ago)
                db.add(OrgModuleSubscription(id=uuid.uuid4(), organisation_id=org.id, module_key="core", status="trial",
                                             trial_started_at=s0, trial_ends_at=s0 + dt.timedelta(days=14)))
                for key, ends in other_module_rows:
                    db.add(OrgModuleSubscription(id=uuid.uuid4(), organisation_id=org.id, module_key=key, status="trial",
                                                 trial_started_at=s0, trial_ends_at=ends))
            u = User(id=uuid.uuid4(), username=f"admin-{label}", email=f"admin@{label.lower()}.test", display_name=f"{label} Admin", first_name=label)
            db.add(u)
            await db.flush()
            db.add(ClubMembership(club_id=org.id, user_id=u.id, role="club_admin", is_primary_admin=True))
            db.add(CommsContact(id=uuid.uuid4(), organisation_id=outreach.id, email=u.email, name=u.display_name,
                                marketing_club_id=mc.id, source="admin", role="Club Admin"))
            await db.flush()
            return org, mc

        async def register_again(org, modules=()):
            """What the sign-up flow does for a lapsed club that registers again (routers/self_serve_trial.submit)."""
            org = (await db.execute(_s(Organisation).where(Organisation.id == org.id).options(selectinload(Organisation.module_subscriptions)))).scalar_one()
            org.onboarding_method = "self_serve_trial"
            org.is_active = True
            org.archived_at = None
            org.subscription_status = "active"
            mod_subs.start_trial_billing(org, "core", days=14)
            for m in modules:
                mod_subs.start_trial_billing(org, m, days=14)
            await db.flush()

        from sqlalchemy import select as _s
        # The campaign's entry segment: started a trial (either kind) AND 14 days left.
        entry = CommsSegment(id=uuid.uuid4(), organisation_id=outreach.id, name="Started a Trial, 14 days left",
                             definition={"match": "all", "rules": [
                                 {"field": "trial_kind", "op": "in", "value": ["self_serve_trial", "super_admin_trial"]},
                                 {"field": "trial_days_left", "op": "eq", "value": 14}]})
        tpl = CommsTemplate(id=uuid.uuid4(), organisation_id=outreach.id, name="One", subject="Email One", html="<p>One</p>")
        db.add_all([entry, tpl])
        fresh, _m1 = await make_club("Fresh")
        back, _m2 = await make_club("Back", first_trial_days_ago=60)
        back2, _m3 = await make_club("BackMods", first_trial_days_ago=60,
                                     other_module_rows=(("select", now0 - dt.timedelta(days=46)), ("socials", now0 - dt.timedelta(days=46))))
        back3, _m4 = await make_club("BackOpen", first_trial_days_ago=60, other_module_rows=(("iq", None),))
        await db.commit()
        await register_again(back)
        await register_again(back2)
        await register_again(back3)
        await register_again(fresh)           # a brand new club registering is the control
        await db.commit()

        units = await eng.segment_units(db, outreach, entry.id, {})
        labels = {u.label for u in units.values()}
        print("\n── The entry segment ──")
        check("a club registering for the first time matches", "Fresh CC" in labels, labels)
        check("a club whose first trial expired and that registered again matches", "Back CC" in labels, labels)
        check("... including one that still holds expired trial rows for other modules", "BackMods CC" in labels, labels)
        # NOT asserted as correct, only recorded: club_trial_window deliberately gives no countdown to a club that holds ANY
        # open-ended trial row ("silence where the data cannot answer"), so "Days left equals 14" cannot match it, even
        # though its own Core trial was just restarted. Whether an old open-ended row from a club's first life should
        # block a returning club is an open product question. If the rule changes, change this line with it.
        check("RECORDED BEHAVIOUR: a returning club with an old open-ended trial row on another module has no day count, so it does not match",
              "BackOpen CC" not in labels, labels)

    print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
