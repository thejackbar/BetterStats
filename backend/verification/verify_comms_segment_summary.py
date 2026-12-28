"""Campaigns: the entry-segment summary on Setup, and the preview's count of finished trials.

Asked for: choosing an entry segment shows how many clubs and contacts it qualifies, and the Preview
says plainly when clubs that qualify have a trial that has already finished (a "Started a trial"
segment describes history, so it also holds expired trials).

Drives the shipped service and route bodies against a real Postgres.

    python -m verification.verify_comms_segment_summary
    VERIFY_CONTROL=nosummary python -m verification.verify_comms_segment_summary   # must FAIL (old code has no summary)
"""
from __future__ import annotations

import asyncio
import datetime as dt
import os
import sys
import uuid

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DB_URL = os.environ.get("VERIFY_DATABASE_URL", "postgresql+asyncpg://postgres:pw@127.0.0.1:5432/verify_campaigns")
os.environ["DATABASE_URL"] = DB_URL

from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402

from app.models.db import (  # noqa: E402
    Base, ClubMembership, CommsContact, CommsSegment, CommsTemplate, MarketingClub, Organisation,
    OrgModuleSubscription, User,
)
from app.routers import comms_sequences as rt  # noqa: E402
from app.services import comms_sequence_reports as reports  # noqa: E402

PASS: list = []
FAIL: list = []


def check(name, ok, detail=""):
    (PASS if ok else FAIL).append(name)
    print(f"  {'PASS' if ok else 'FAIL'}  {name}{'' if ok else f'  ({detail})'}")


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
    now = dt.datetime.now(dt.timezone.utc)

    async with Session() as db:
        outreach = Organisation(id=uuid.uuid4(), name="BetterCricket", slug="bettercricket", is_marketing_outreach=True)
        staff = User(id=uuid.uuid4(), username="staff", email="staff@bettercricket.test", display_name="Staff")
        db.add_all([outreach, staff])
        await db.flush()
        ctx = (staff, outreach)

        async def club(label, trial_end, status="trial", contacts=1):
            org = Organisation(id=uuid.uuid4(), name=f"{label} CC", slug=f"{label.lower()}-cc", onboarding_method="self_serve_trial")
            db.add(org)
            await db.flush()
            mc = MarketingClub(id=uuid.uuid4(), name=f"{label} CC", grassroots_guid=f"g-{label}", existing_org_id=org.id,
                               utm_code=f"{label.lower()}-cc", state="WA")
            db.add(mc)
            if trial_end is not None:
                db.add(OrgModuleSubscription(id=uuid.uuid4(), organisation_id=org.id, module_key="core",
                                             status=status, trial_ends_at=trial_end))
            await db.flush()
            for i in range(contacts):
                u = User(id=uuid.uuid4(), username=f"{label}{i}", email=f"{label.lower()}{i}@club.test", display_name=f"{label} {i}")
                db.add(u)
                await db.flush()
                db.add(ClubMembership(club_id=org.id, user_id=u.id, role="club_admin", is_primary_admin=(i == 0)))
                db.add(CommsContact(id=uuid.uuid4(), organisation_id=outreach.id, email=u.email, name=u.display_name,
                                    marketing_club_id=mc.id, source="admin", role="Club Admin"))
            await db.flush()

        await club("Live1", now + dt.timedelta(days=10), contacts=2)
        await club("Live2", now + dt.timedelta(days=3))
        await club("Gone1", now - dt.timedelta(days=104))
        await club("Gone2", now - dt.timedelta(days=20), contacts=3)

        # A history rule (every club here was onboarded as a self-serve trial) and a "trialling now" rule.
        hist = CommsSegment(id=uuid.uuid4(), organisation_id=outreach.id, name="Started a Trial",
                            definition={"match": "all", "rules": [{"field": "trial_kind", "op": "in", "value": ["self_serve_trial"]}]})
        live = CommsSegment(id=uuid.uuid4(), organisation_id=outreach.id, name="Trialling now",
                            definition={"match": "all", "rules": [{"field": "trial_days_left", "op": "gte", "value": 0}]})
        db.add_all([hist, live])
        t = CommsTemplate(id=uuid.uuid4(), organisation_id=outreach.id, name="Welcome", subject="Hi {{club}}", html="<p>Hi</p>")
        db.add(t)
        await db.commit()

        print("\n── Entry segment summary ──")
        summary_fn = getattr(reports, "segment_summary", None)
        s1 = await summary_fn(db, outreach, str(hist.id)) if summary_fn else {}
        check("a history segment counts every club, finished trials included", s1.get("clubs") == 4, s1)
        check("contacts are the people reachable by email across those clubs", s1.get("contacts") == 7, s1)
        check("it says how many of those clubs are in a running trial", s1.get("clubs_in_trial") == 2, s1)
        check("it says how many have a finished trial", s1.get("clubs_trial_ended") == 2, s1)
        s2 = await summary_fn(db, outreach, str(live.id)) if summary_fn else {}
        check("a trialling-now segment counts only the live clubs", s2.get("clubs") == 2 and s2.get("clubs_trial_ended") == 0, s2)
        check("its contacts are only theirs", s2.get("contacts") == 3, s2)
        s3 = await summary_fn(db, outreach, str(uuid.uuid4())) if summary_fn else {}
        check("a segment that no longer exists reports a problem, not 'everyone'", "problem" in s3 and "clubs" not in s3, s3)
        s4 = await summary_fn(db, outreach, "not-a-uuid") if summary_fn else {}
        check("a malformed id reports a problem too", "problem" in s4, s4)
        routed = await rt.segment_summary(segment_id=str(live.id), ctx=ctx, db=db) if hasattr(rt, "segment_summary") else {}
        check("the route returns the same figures", routed.get("clubs") == 2, routed)

        print("\n── Preview and finished trials ──")
        def body(seg):
            return rt.SequenceIn(name=f"Nurture {seg.name}", goal_kind="paid_module", goal_label="Subscribes",
                                 entry_segment_id=str(seg.id), recipient_mode="primary_admin", schedule_mode="rolling",
                                 send_time="09:00", steps=[{"name": "Welcome", "anchor": "enrolment", "offset_days": 0,
                                                            "variants": [{"template_id": str(t.id)}]}])
        c1 = await rt.create_sequence(body(hist), ctx=ctx, db=db)
        p1 = await rt.preview_sequence(c1["id"], ctx=ctx, db=db)
        check("preview counts the clubs that would start with a finished trial", p1.get("trial_ended_clubs") == 2, p1.get("trial_ended_clubs"))
        check("preview still lists all four qualifying clubs", p1["clubs_qualify"] == 4 and p1["clubs_to_enrol"] == 4, p1["clubs_qualify"])
        c2 = await rt.create_sequence(body(live), ctx=ctx, db=db)
        p2 = await rt.preview_sequence(c2["id"], ctx=ctx, db=db)
        check("a trialling-now segment shows none", p2.get("trial_ended_clubs") == 0 and p2["clubs_qualify"] == 2, p2.get("trial_ended_clubs"))

    print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
