"""Campaigns: each email step can have its own recipients.

Asked for: the welcome goes to the Primary Club Admin, the second email to every Club Admin, the third to
every contact at the club. A step with no rule of its own keeps using the campaign's default, which is also
what a campaign saved before this existed does.

Drives the shipped engine, report and route bodies against a real Postgres with a provider that records every
message. Time is passed in as the engine's ``now``.

    python -m verification.verify_comms_step_recipients
    VERIFY_CONTROL=campaign_rule python -m verification.verify_comms_step_recipients   # step rules ignored: must FAIL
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
    Base, ClubMembership, CommsContact, CommsSegment, CommsTemplate, MarketingClub, Organisation,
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


if CONTROL == "campaign_rule":
    _orig = eng.step_recipient_rule
    eng.step_recipient_rule = lambda seq, step: (seq.recipient_mode, list(seq.recipient_roles or []))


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

        await club("Alpha")
        await club("Bravo")
        everyone = CommsSegment(id=uuid.uuid4(), organisation_id=outreach.id, name="All trials",
                                definition={"match": "all", "rules": [{"field": "trial_days_left", "op": "gte", "value": 0}]})
        db.add(everyone)
        tpls = {}
        for k in ("One", "Two", "Three", "Four"):
            t = CommsTemplate(id=uuid.uuid4(), organisation_id=outreach.id, name=k, subject=f"Email {k}", html=f"<p>{k}</p>")
            db.add(t)
            tpls[k] = t
        await db.commit()

        def step(name, days, tpl, mode=None, roles=()):
            return {"name": name, "anchor": "enrolment", "offset_days": days, "recipient_mode": mode, "recipient_roles": list(roles),
                    "variants": [{"template_id": str(tpls[tpl].id)}]}

        body = rt.SequenceIn(
            name="Per step", goal_kind="none", entry_segment_id=str(everyone.id), recipient_mode="primary_admin",
            schedule_mode="rolling", send_time="09:00",
            steps=[step("Welcome", 0, "One"),                                         # no rule: the campaign default
                   step("Admins", 2, "Two", "club_admins"),
                   step("Everyone", 4, "Three", "all_contacts"),
                   step("Presidents", 6, "Four", "roles", ["President"])])
        created = await rt.create_sequence(body, ctx=ctx, db=db)
        sid = created["id"]
        print("\n── Saving ──")
        st = created["steps"]
        check("a step's own rule is stored and a step with none stores null",
              st[0]["recipient_mode"] is None and st[1]["recipient_mode"] == "club_admins" and st[3]["recipient_roles"] == ["President"],
              [(x.get("recipient_mode"), x.get("recipient_roles")) for x in st])
        junk = await rt.create_sequence(rt.SequenceIn(name="Junk", goal_kind="none", entry_segment_id=str(everyone.id), steps=[
            {**step("A", 0, "One"), "recipient_mode": "teleport"}]), ctx=ctx, db=db)
        check("an unknown step rule falls back to the campaign default instead of being stored", junk["steps"][0]["recipient_mode"] is None)
        errs = eng.validate_definition({**created, "steps": [{**step("R", 0, "One", "roles"), "recipient_roles": []}]})
        check("a roles step with no role chosen cannot be activated", any("role" in e.lower() for e in errs), errs)

        print("\n── Preview ──")
        pv = await rt.preview_sequence(sid, ctx=ctx, db=db)
        plan = {p["name"]: p for p in pv["step_plan"]}
        check("the welcome would reach one contact per club (the Primary Club Admin)", plan["Welcome"]["contacts"] == 2, plan["Welcome"])
        check("the second email would reach every Club Admin", plan["Admins"]["contacts"] == 4 and plan["Admins"]["recipient_mode"] == "club_admins", plan["Admins"])
        check("the third email would reach every contact at the club", plan["Everyone"]["contacts"] == 6, plan["Everyone"])
        check("a roles step reaches only the contacts with that role", plan["Presidents"]["contacts"] == 2 and plan["Presidents"]["recipient_roles"] == ["President"], plan["Presidents"])
        check("the first-email figure follows the first step's rule", pv["contacts_first_email"] == 2, pv["contacts_first_email"])

        print("\n── Sending ──")
        await rt.activate_sequence(sid, rt.ActivateIn(include_existing=True), ctx=ctx, db=db)
        prov = FakeProvider()
        await db.commit()
        await eng.run_sequence(uuid.UUID(sid), provider=prov)
        check("the welcome goes to each Primary Club Admin only",
              prov.to("Email One") == ["primary.alpha@club.test", "primary.bravo@club.test"], prov.to("Email One"))
        await eng.run_sequence(uuid.UUID(sid), provider=prov, now=now0 + dt.timedelta(days=3))
        check("the second email goes to every Club Admin, not the President",
              prov.to("Email Two") == sorted(f"{t}.{c}@club.test" for t in ("primary", "second") for c in ("alpha", "bravo")), prov.to("Email Two"))
        await eng.run_sequence(uuid.UUID(sid), provider=prov, now=now0 + dt.timedelta(days=5))
        check("the third email goes to every contact at each club", len(prov.to("Email Three")) == 6, prov.to("Email Three"))
        await eng.run_sequence(uuid.UUID(sid), provider=prov, now=now0 + dt.timedelta(days=7))
        check("a roles step goes only to the chosen role",
              prov.to("Email Four") == ["president.alpha@club.test", "president.bravo@club.test"], prov.to("Email Four"))

        print("\n── History ──")
        # An enrolment still waiting shows who each remaining step will go to.
        late = await rt.create_sequence(rt.SequenceIn(**{**body.model_dump(), "name": "Pending"}), ctx=ctx, db=db)
        await rt.activate_sequence(late["id"], rt.ActivateIn(include_existing=True), ctx=ctx, db=db)
        await db.commit()
        await eng.run_sequence(uuid.UUID(late["id"]), provider=FakeProvider())
        db.expunge_all()
        from app.models.db import CommsSequenceEnrolment as E
        e0 = (await db.execute(select(E).where(E.sequence_id == uuid.UUID(late["id"])).order_by(E.unit_key))).scalars().first()
        hist = await rt.enrolment(late["id"], str(e0.id), ctx=ctx, db=db)
        up = {u["step_name"]: u for u in (hist or {}).get("upcoming", [])}
        check("an enrolment's upcoming steps show who each one goes to",
              hist is not None and len(up.get("Admins", {}).get("to", [])) == 2 and len(up.get("Everyone", {}).get("to", [])) == 3
              and up.get("Presidents", {}).get("recipient_mode") == "roles", {k: len(v.get("to", [])) for k, v in up.items()})

    print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
