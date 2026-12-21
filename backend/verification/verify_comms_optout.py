"""Opt out the current contacts of a segment, on a club's behalf.

Asked for: the committee at a club asked never to be emailed by BetterCricket. Future committee members may
feel differently, so only the people who are there now are opted out, and a contact added later is a new
person who is emailed as usual.

Drives the shipped route bodies and engine against a real Postgres. Time is passed in as the engine's ``now``.

    python -m verification.verify_comms_optout
    VERIFY_CONTROL=noop python -m verification.verify_comms_optout   # the action opts out nobody: must FAIL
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
    Base, ClubMembership, CommsContact, CommsSegment, CommsSegmentMember, CommsTemplate, MarketingClubContact, MarketingClub, Organisation,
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


from app.routers import comms as cm  # noqa: E402
from app.services import comms_optout  # noqa: E402

if CONTROL == "noop":
    async def _none(db, club, seg):
        return []
    comms_optout.segment_contacts = _none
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

        # The schema comes from the models, which already carry the new columns; audit_logs is raw SQL.
        await db.execute(text("""CREATE TABLE IF NOT EXISTS audit_logs (id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id UUID, user_id UUID, action TEXT, target_type TEXT, target_id TEXT, details JSONB,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW())"""))
        await club("Alpha")
        await club("Bravo")
        # The Directory's own record of each person, which is where an opt-out has to live for good.
        mcs = {m.name: m for m in (await db.execute(select(MarketingClub))).scalars().all()}
        for c in (await db.execute(select(CommsContact))).scalars().all():
            db.add(MarketingClubContact(id=uuid.uuid4(), marketing_club_id=c.marketing_club_id, full_name=c.name or c.email,
                                        email=c.email, source="playhq", subscribed=True))
        alpha_mc = mcs["Alpha CC"]
        seg_alpha = CommsSegment(id=uuid.uuid4(), organisation_id=outreach.id, name="Alpha committee asked not to be emailed",
                                 definition={"match": "all", "rules": []})
        everyone = CommsSegment(id=uuid.uuid4(), organisation_id=outreach.id, name="All trials",
                                definition={"match": "all", "rules": [{"field": "trial_days_left", "op": "gte", "value": 0}]})
        db.add_all([seg_alpha, everyone])
        await db.flush()
        alpha_contacts = (await db.execute(select(CommsContact).where(CommsContact.marketing_club_id == alpha_mc.id))).scalars().all()
        alpha_emails = {c.email for c in alpha_contacts}
        for c in alpha_contacts:
            db.add(CommsSegmentMember(segment_id=seg_alpha.id, contact_id=c.id))
        # A hand-picked segment with members and no rules resolves to those members alone.
        seg_alpha.definition = {"match": "all", "rules": []}
        tpl = CommsTemplate(id=uuid.uuid4(), organisation_id=outreach.id, name="One", subject="Email One", html="<p>One</p>")
        db.add(tpl)
        await db.commit()

        async def call(seg, **kw):
            return await cm.opt_out_segment_contacts(str(seg.id), cm.OptOutSegmentIn(**kw), user=staff, club=outreach, db=db)

        async def state():
            db.expunge_all()
            rows = (await db.execute(select(CommsContact))).scalars().all()
            return {r.email: r for r in rows}

        REASON = "The committee asked not to be emailed by BetterCricket"
        print("\n── Preview ──")
        pv = await call(seg_alpha, reason=REASON)
        check("the preview counts the contacts and the club, and changes nothing", pv["contacts"] == 3 and pv["clubs"] == 1 and pv["applied"] is False, pv)
        check("the preview names who would be opted out", len(pv["sample"]) == 3 and all(x["club"] == "Alpha CC" for x in pv["sample"]), pv["sample"])
        st = await state()
        check("nobody is changed by a preview", all(c.subscribed for c in st.values()))

        print("\n── Guards ──")
        for label, kw, code in (("a reason is required", dict(reason=" "), 422),
                                ("apply needs the count the preview showed", dict(reason=REASON, apply=True), 422),
                                ("a stale count opts out nobody", dict(reason=REASON, apply=True, expected_count=7), 409)):
            try:
                await call(seg_alpha, **kw)
                check(label, False, "no error")
            except HTTPException as e:
                check(label, e.status_code == code, e.status_code)
        check("none of the guards changed anyone", all(c.subscribed for c in (await state()).values()))
        other = Organisation(id=uuid.uuid4(), name="Elsewhere", slug="elsewhere")
        db.add(other)
        await db.flush()
        foreign = CommsSegment(id=uuid.uuid4(), organisation_id=other.id, name="Theirs", definition={"match": "all", "rules": []})
        db.add(foreign)
        await db.commit()
        try:
            await call(foreign, reason=REASON)
            check("another organisation's segment is not found", False, "found")
        except HTTPException as e:
            check("another organisation's segment is not found", e.status_code == 404, e.status_code)

        print("\n── Applying ──")
        try:
            res = await call(seg_alpha, reason=REASON, apply=True, expected_count=3)
        except HTTPException as e:      # the control run: the action finds nobody, so the count the person confirmed is refused
            res = {"applied": False, "contacts": 0, "clubs": 0, "error": e.detail}
        check("applying reports who was opted out", res["applied"] and res["contacts"] == 3 and res["clubs"] == 1, res)
        st = await state()
        check("every current contact at the club is opted out, with when, why and by whom",
              all(not st[e].subscribed and st[e].unsubscribed_at and st[e].unsubscribe_reason == REASON and st[e].unsubscribed_by == "Staff" for e in alpha_emails),
              {e: (st[e].subscribed, st[e].unsubscribe_reason) for e in alpha_emails})
        check("the other club is untouched", all(c.subscribed and not c.unsubscribe_reason for e, c in st.items() if e not in alpha_emails))
        dir_rows = (await db.execute(select(MarketingClubContact))).scalars().all()
        check("the opt-out is also recorded on the Directory contact, so a re-crawl cannot bring them back",
              sum(1 for d in dir_rows if not d.subscribed) == 3 and all((not d.subscribed) == (d.email in alpha_emails) for d in dir_rows),
              [(d.email, d.subscribed) for d in dir_rows])
        log = (await db.execute(text("SELECT details FROM audit_logs WHERE action = 'comms.contacts_opted_out'"))).scalars().all()
        check("the action is in the activity log with the reason, the count and the ids", len(log) == 1 and log[0].get("reason") == REASON
              and log[0].get("contacts") == 3 and len(log[0].get("contact_ids", [])) == 3, log)
        again = await call(seg_alpha, reason=REASON)
        check("running it again finds nobody left to change", again["contacts"] == 0, again)
        try:
            res2 = await call(seg_alpha, reason=REASON, apply=True, expected_count=0)
        except HTTPException as e:
            res2 = {"contacts": -1, "error": e.detail}
        check("applying again changes nothing", res2["contacts"] == 0 and len([1 for c in (await state()).values() if c.unsubscribed_by == "Staff"]) == 3, res2)

        print("\n── A later contact at the same club is a new person ──")
        db.add(CommsContact(id=uuid.uuid4(), organisation_id=outreach.id, email="new.secretary.alpha@club.test", name="New Secretary",
                            marketing_club_id=alpha_mc.id, source="api", role="Secretary"))
        await db.commit()
        check("the new contact can be emailed", (await state())["new.secretary.alpha@club.test"].subscribed is True)
        body = rt.SequenceIn(name="After opt out", goal_kind="none", entry_segment_id=str(everyone.id), recipient_mode="all_contacts",
                             schedule_mode="rolling", send_time="09:00",
                             steps=[{"name": "Hello", "anchor": "enrolment", "offset_days": 0, "variants": [{"template_id": str(tpl.id)}]}])
        created = await rt.create_sequence(body, ctx=ctx, db=db)
        await rt.activate_sequence(created["id"], rt.ActivateIn(include_existing=True), ctx=ctx, db=db)
        prov = FakeProvider()
        await db.commit()
        await eng.run_sequence(uuid.UUID(created["id"]), provider=prov)
        got = sorted(m.to_email for m in prov.sent)
        check("a campaign emails the new contact at the club and none of the people who opted out",
              "new.secretary.alpha@club.test" in got and not (set(got) & alpha_emails), got)
        check("the club that did not opt out is emailed as usual",
              {"president.bravo@club.test", "primary.bravo@club.test", "second.bravo@club.test"} <= set(got), got)

        print("\n── Putting one back ──")
        one = sorted(alpha_emails)[0]
        cid = str((await state())[one].id)
        await cm.update_contact(cid, cm.ContactUpdate(subscribed=True), _=staff, club=outreach, db=db)
        st = await state()
        check("subscribing a person again clears why and by whom", st[one].subscribed and st[one].unsubscribe_reason is None and st[one].unsubscribed_by is None)
        check("the others stay opted out", sum(1 for e in alpha_emails if not st[e].subscribed) == 2)

    print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
