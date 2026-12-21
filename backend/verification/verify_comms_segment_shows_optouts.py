"""A segment keeps listing the people who opted out, marked as unsubscribed.

Reported: a "Specific club" segment showed 1 club and 3 contacts; after "Unsubscribe these" it showed 0 and 0, so the
contacts could not be found again. A segment SCREEN must list everyone who matches and say who can be emailed, while
everything that SENDS (campaign entry, the send audience, the CSV export) keeps the strict "can be emailed" rule.

    python -m verification.verify_comms_segment_shows_optouts
    VERIFY_CONTROL=sendable_only python -m verification.verify_comms_segment_shows_optouts   # old behaviour: must FAIL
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
    Base, ClubMembership, CommsContact, CommsSegment, CommsSegmentMember, CommsTemplate, MarketingClubContact, EmailSuppression, MarketingClub, Organisation,
    OrgModuleSubscription, User,
)
from app.routers import comms_sequences as rt  # noqa: E402
from app.services import club_trial_window  # noqa: E402
from app.services import comms_sequences as eng  # noqa: E402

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

from app.services import comms_segments  # noqa: E402

if CONTROL == "sendable_only":
    _orig_resolve = comms_segments.resolve_contacts

    async def _forced(*a, **k):
        k["sendable_only"] = True
        return await _orig_resolve(*a, **k)
    comms_segments.resolve_contacts = _forced
    _orig_count = comms_segments.count

    async def _forced_count(*a, **k):
        k["sendable_only"] = True
        return await _orig_count(*a, **k)
    comms_segments.count = _forced_count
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

        await db.execute(text("""CREATE TABLE IF NOT EXISTS audit_logs (id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id UUID, user_id UUID, action TEXT, target_type TEXT, target_id TEXT, details JSONB,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW())"""))
        await club("Alpha")
        await club("Bravo")
        mcs = {m.name: m for m in (await db.execute(select(MarketingClub))).scalars().all()}
        for c in (await db.execute(select(CommsContact))).scalars().all():
            db.add(MarketingClubContact(id=uuid.uuid4(), marketing_club_id=c.marketing_club_id, full_name=c.name or c.email,
                                        email=c.email, source="playhq", subscribed=True))
        alpha, bravo = mcs["Alpha CC"], mcs["Bravo CC"]
        # The user's own segment: a "Specific club" rule.
        seg = CommsSegment(id=uuid.uuid4(), organisation_id=outreach.id, name="Alpha only",
                           definition={"match": "all", "rules": [{"field": "club_is", "op": "in", "value": [str(alpha.id)]}]})
        bseg = CommsSegment(id=uuid.uuid4(), organisation_id=outreach.id, name="Bravo only",
                            definition={"match": "all", "rules": [{"field": "club_is", "op": "in", "value": [str(bravo.id)]}]})
        db.add_all([seg, bseg])
        tpl = CommsTemplate(id=uuid.uuid4(), organisation_id=outreach.id, name="One", subject="Email One", html="<p>One</p>")
        db.add(tpl)
        await db.commit()

        async def resolve(segment):
            return await cm.resolve_segment(cm.SegmentIn(name="", definition=segment.definition), _=staff, club=outreach, db=db)

        print("\n── Before anyone opts out ──")
        before = await resolve(seg)
        check("the segment shows 3 contacts at 1 club, all reachable",
              before["count"] == 3 and before["clubs"] == 1 and before["clubs_matching"] == 1 and before["reachable"] == 3 and before["not_emailable"] == 0, {k: before.get(k) for k in ("count", "clubs", "clubs_matching", "reachable", "not_emailable")})

        print("\n── After 'Unsubscribe these' ──")
        pv = await cm.opt_out_segment_contacts(str(seg.id), cm.OptOutSegmentIn(reason="Committee asked not to be emailed"), user=staff, club=outreach, db=db)
        await cm.opt_out_segment_contacts(str(seg.id), cm.OptOutSegmentIn(reason="Committee asked not to be emailed", apply=True, expected_count=pv["contacts"]), user=staff, club=outreach, db=db)
        db.expunge_all()
        after = await resolve(seg)
        check("the segment still shows the same 3 contacts at 1 club", after["count"] == 3 and after["clubs_matching"] == 1 and len(after["member_ids"]) == 3,
              {k: after.get(k) for k in ("count", "clubs_matching")})
        check("it says none can be emailed and why, and still counts the club it spans",
              after["reachable"] == 0 and after["clubs"] == 0 and after["clubs_matching"] == 1 and after["not_emailable"] == 3 and after["unsubscribed"] == 3,
              {k: after[k] for k in ("reachable", "clubs", "clubs_matching", "not_emailable", "unsubscribed")})
        rows = after["contacts"]
        check("each contact is listed, marked unsubscribed, with who asked and why",
              len(rows) == 3 and all(r["subscribed"] is False and r["unsubscribe_reason"] == "Committee asked not to be emailed" and r["unsubscribed_by"] == "Staff" and r["unsubscribed_at"] for r in rows),
              [(r["email"], r["subscribed"], r.get("unsubscribe_reason")) for r in rows])
        check("an opted-out person is not also tagged as suppressed (that is the bounce / complaint / global flag)", all(r["suppressed"] is False for r in rows))
        check("the 'not in this segment' tile still adds up from the people who can be emailed", after["universe"] == 3 and after["out_count"] == 3, (after["universe"], after["out_count"]))
        size = await cm.segment_size(str(seg.id), _=staff, club=outreach, db=db)
        check("the segment's size in the list rail is still 3", size["count"] == 3, size)
        prev = await cm.preview_segment(cm.SegmentIn(name="", definition=seg.definition), _=staff, club=outreach, db=db)
        check("the unsaved-draft counter says 3", prev["count"] == 3, prev["count"])

        print("\n── Sending stays strict ──")
        sendable = await comms_segments.resolve_contacts(db, outreach, seg.definition)
        check("the default audience (what a send uses) is empty: nobody who opted out can be emailed", sendable == [], [c.email for c in sendable])
        units = await eng.segment_units(db, outreach, seg.id, {})
        check("a campaign entry segment finds no club there", not units, units and list(units))
        csv_resp = await cm.export_segment_csv(str(seg.id), _=staff, club=outreach, db=db)
        check("the CSV export (which leaves the system) lists nobody who opted out", csv_resp.body.decode().strip().count("\n") == 0, csv_resp.body.decode()[:120])
        again = await cm.opt_out_segment_contacts(str(seg.id), cm.OptOutSegmentIn(reason="Committee asked not to be emailed"), user=staff, club=outreach, db=db)
        check("running Unsubscribe these again finds nobody left to change", again["contacts"] == 0, again)

        print("\n── Blocked for another reason ──")
        bravo_rows = await resolve(bseg)
        victim = bravo_rows["contacts"][0]["email"]
        db.add(EmailSuppression(id=uuid.uuid4(), email=victim, reason="hard_bounce", source="ses"))
        await db.commit()
        db.expunge_all()
        b = await resolve(bseg)
        row = next((r for r in b["contacts"] if r["email"] == victim), {})
        check("a globally suppressed contact is still listed, flagged suppressed, and counted as not emailable",
              b["count"] == 3 and b["reachable"] == 2 and b["not_emailable"] == 1 and row.get("suppressed") is True and row.get("subscribed") is True, (b["count"], b["reachable"], row.get("suppressed")))
        check("one club still matches and an email can still land there", b["clubs_matching"] == 1 and b["clubs"] == 1)

    print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
