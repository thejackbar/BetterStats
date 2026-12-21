"""BetterComms Campaigns: a club that registers again after its trial lapsed starts a rolling campaign afresh.

Reported: Melville Cricket Club registered again on 18/12/2026 and its contacts got none of the Trial
Nurturing emails. A lapsed club registers onto its old row, so a campaign whose entry segment describes
history ("started a self-serve trial") either had it on the "leave alone" list made at activation (a club
leaves that list only by stopping qualifying, which a history rule never does) or had already enrolled it
once (one rolling enrolment per club, ever). Either way the new registration changed nothing.

This drives the SHIPPED engine and route bodies against a real Postgres, with a provider that records every
message. The registration is the same row the self-serve submit writes (``self_serve_idempotency_keys``,
status ``completed``).

    python -m verification.verify_campaign_reregistration
    VERIFY_CONTROL=old python -m verification.verify_campaign_reregistration   # must FAIL the re-entry checks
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

DB_URL = os.environ.get("VERIFY_DATABASE_URL", "postgresql+asyncpg://postgres:pw@127.0.0.1:5432/verify_rereg")
os.environ["DATABASE_URL"] = DB_URL

from sqlalchemy import func, select, text  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402

from app.models.db import (  # noqa: E402
    Base, ClubMembership, CommsCampaign, CommsContact, CommsSegment, CommsSequenceBaseline,
    CommsSequenceEnrolment, CommsSequenceEvent, CommsTemplate, MarketingClub, Organisation,
    OrgModuleSubscription, SelfServeIdempotencyKey, User,
)
from app.services import comms_sequences as eng  # noqa: E402
from verification._legacy_timing import immediate_first_email  # noqa: E402
immediate_first_email(eng)

from app.routers import comms_sequences as rt  # noqa: E402

logging.getLogger('app.services.comms_sequences').setLevel(logging.CRITICAL)
CONTROL = os.environ.get("VERIFY_CONTROL", "")
PASS: list[str] = []
FAIL: list[str] = []

if CONTROL == "old":
    # Control: the engine as it was, blind to a new registration.
    async def _none(s, club_ids):
        return {}
    eng.latest_registrations = _none


def check(name: str, ok: bool, detail="") -> None:
    (PASS if ok else FAIL).append(name if ok else f"{name} — {detail}")
    print(f"  {'PASS' if ok else 'FAIL'}  {name}{'' if ok else f'  ({detail})'}")


class FakeProvider:
    name = "fake"

    def __init__(self):
        self.sent: list = []

    async def send(self, msg):
        self.sent.append(msg)
        return SimpleNamespace(ok=True, message_id=f"msg-{len(self.sent)}", error=None)

    def to(self) -> list:
        return sorted(m.to_email for m in self.sent)


class _NoTask:
    def add_done_callback(self, *_):
        pass


def _shim_create_task(coro):
    coro.close()
    return _NoTask()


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
    rt.asyncio = SimpleNamespace(create_task=_shim_create_task)

    async with Session() as db:
        outreach = Organisation(id=uuid.uuid4(), name="BetterCricket", slug="bettercricket", is_marketing_outreach=True)
        db.add(outreach)
        staff = User(id=uuid.uuid4(), username="staff", email="staff@bettercricket.test", display_name="Staff")
        db.add(staff)
        await db.flush()
        ctx = (staff, outreach)
        clubs: dict = {}

        async def run(sid, provider, at=None):
            await db.commit()
            r = await eng.run_sequence(sid, provider=provider, force_scan=True, now=at)
            db.expunge_all()
            return r

        async def register(label, at):
            """What routers/self_serve_trial.submit writes on a completed registration."""
            db.add(SelfServeIdempotencyKey(idempotency_key=f"k-{label}-{at.timestamp()}", email=f"x@{label}.test",
                                           status="completed", org_id=clubs[label]["org"].id, created_at=at))
            await db.commit()

        async def make_club(label, *, registered_at):
            org = Organisation(id=uuid.uuid4(), name=f"{label} CC", slug=f"{label.lower()}-cc",
                               onboarding_method="self_serve_trial")
            db.add(org)
            await db.flush()
            mc = MarketingClub(id=uuid.uuid4(), name=f"{label} CC", grassroots_guid=f"g-{label}",
                               existing_org_id=org.id, utm_code=f"{label.lower()}-cc", state="WA")
            db.add(mc)
            db.add(OrgModuleSubscription(id=uuid.uuid4(), organisation_id=org.id, module_key="core",
                                         status="trial", trial_ends_at=now0 + dt.timedelta(days=10)))
            u = User(id=uuid.uuid4(), username=f"admin-{label}", email=f"admin.{label.lower()}@club.test",
                     display_name=f"{label} Admin")
            db.add(u)
            await db.flush()
            db.add(ClubMembership(club_id=org.id, user_id=u.id, role="club_admin", is_primary_admin=True))
            db.add(CommsContact(id=uuid.uuid4(), organisation_id=outreach.id, email=u.email, name=u.display_name,
                                marketing_club_id=mc.id, source="admin", role="Club Admin"))
            await db.flush()
            clubs[label] = {"org": org, "mc": mc}
            await register(label, registered_at)

        long_ago = now0 - dt.timedelta(days=180)
        # Melville-shaped: registered in June, still matches "started a self-serve trial" when the campaign starts.
        await make_club("Baselined", registered_at=long_ago)
        # Enrolled in an earlier run of this campaign and went through it.
        await make_club("Finished", registered_at=long_ago)
        # Part-way through the campaign when it registers again.
        await make_club("Midway", registered_at=long_ago)
        # An ordinary club: its one registration is older than its enrolment. Must never be enrolled twice.
        await make_club("Steady", registered_at=long_ago)

        entry = CommsSegment(id=uuid.uuid4(), organisation_id=outreach.id, name="Started a self-serve trial",
                             definition={"match": "all", "rules": [
                                 {"field": "trial_kind", "op": "in", "value": ["self_serve_trial"]}]})
        welcome = CommsTemplate(id=uuid.uuid4(), organisation_id=outreach.id, name="Welcome",
                                subject="Welcome to BetterCricket, {{club}}", html="<p>Hi {{first_name}}</p>")
        later = CommsTemplate(id=uuid.uuid4(), organisation_id=outreach.id, name="Later",
                              subject="A month in", html="<p>Later</p>")
        db.add_all([entry, welcome, later])
        await db.commit()

        def body(name):
            return rt.SequenceIn(
                name=name, goal_kind="none", entry_segment_id=str(entry.id), recipient_mode="primary_admin",
                schedule_mode="rolling", send_time="09:00",
                steps=[{"name": "Welcome", "anchor": "enrolment", "offset_days": 0,
                        "variants": [{"template_id": str(welcome.id)}]},
                       {"name": "A month in", "anchor": "previous_step", "offset_days": 30,
                        "variants": [{"template_id": str(later.id)}]}])

        # ── Earlier run: Finished, Midway and Steady go through it ──────────────────
        print("\n── Earlier enrolments ──")
        seq = await rt.create_sequence(body("Trial Nurturing"), ctx=ctx, db=db)
        sid = seq["id"]
        p0 = FakeProvider()
        # Baselined is left alone at activation; the other three are enrolled now (include existing).
        await rt.activate_sequence(sid, rt.ActivateIn(include_existing=True), ctx=ctx, db=db)
        await db.execute(text("DELETE FROM comms_sequence_enrolments"))
        db.add(CommsSequenceBaseline(sequence_id=uuid.UUID(sid), unit_key=f"club:{clubs['Baselined']['mc'].id}",
                                     created_at=now0 - dt.timedelta(days=7)))
        await run(sid, p0, at=now0 - dt.timedelta(days=60))
        check("the first pass emails the three enrolled clubs and leaves the baseline club alone",
              p0.to() == ["admin.finished@club.test", "admin.midway@club.test", "admin.steady@club.test"], p0.to())
        # Finished completes its run; Midway stays part-way.
        fin = (await db.execute(select(CommsSequenceEnrolment).where(
            CommsSequenceEnrolment.unit_key == f"club:{clubs['Finished']['mc'].id}"))).scalar_one()
        fin.status, fin.next_step, fin.ended_at = "completed", 2, now0 - dt.timedelta(days=20)
        for lab in ("Midway", "Steady"):
            e_ = (await db.execute(select(CommsSequenceEnrolment).where(
                CommsSequenceEnrolment.unit_key == f"club:{clubs[lab]['mc'].id}"))).scalar_one()
            e_.last_step_at = now0 - dt.timedelta(days=2)   # its second email is weeks away
            e_.next_due_at = now0 + dt.timedelta(days=28)
        await db.commit()

        p1 = FakeProvider()
        await run(sid, p1)
        check("before anyone registers again, nobody is emailed the welcome a second time",
              "admin.steady@club.test" not in p1.to() and "admin.baselined@club.test" not in p1.to(), p1.to())

        # ── They register again ──────────────────────────────────────────────────
        print("\n── A club registers again ──")
        for lab in ("Baselined", "Finished", "Midway"):
            await register(lab, now0 - dt.timedelta(minutes=5))
        p2 = FakeProvider()
        await run(sid, p2)
        check("a club on the 'leave alone' list that registers again is welcomed",
              "admin.baselined@club.test" in p2.to(), p2.to())
        check("a club that already finished the campaign is welcomed again after registering again",
              "admin.finished@club.test" in p2.to(), p2.to())
        check("a club part-way through the campaign starts it afresh with the welcome",
              "admin.midway@club.test" in p2.to(), p2.to())
        check("a club that did not register again gets nothing", "admin.steady@club.test" not in p2.to(), p2.to())

        E = CommsSequenceEnrolment
        mid_rows = (await db.execute(select(E).where(E.unit_key == f"club:{clubs['Midway']['mc'].id}")
                                     .order_by(E.enrolled_at))).scalars().all()
        check("the earlier part-way run is stopped and kept, not deleted",
              len(mid_rows) == 2 and mid_rows[0].status == "stopped" and mid_rows[1].status == "active",
              [(r.status, r.cycle) for r in mid_rows])
        cyc = mid_rows[-1].cycle if mid_rows else ""
        check("the fresh run is marked as a re-registration with its Perth date",
              eng.is_reregistration(cyc) and cyc.endswith(
                  (now0 - dt.timedelta(minutes=5)).astimezone(eng.ZoneInfo("Australia/Perth")).date().isoformat()), cyc)
        cancelled = await db.scalar(select(func.count(CommsSequenceEvent.id)).where(
            CommsSequenceEvent.enrolment_id == mid_rows[0].id, CommsSequenceEvent.event_type == "cancelled")) \
            if mid_rows else 0
        check("the stopped run records its remaining step as cancelled", cancelled == 1, cancelled)
        base_left = await db.scalar(select(func.count()).select_from(CommsSequenceBaseline).where(
            CommsSequenceBaseline.sequence_id == uuid.UUID(sid)))
        check("the club that registered again is off the 'leave alone' list", base_left == 0, base_left)
        enrolled_ev = (await db.execute(select(CommsSequenceEvent.reason).where(
            CommsSequenceEvent.enrolment_id == mid_rows[-1].id, CommsSequenceEvent.event_type == "enrolled"))).scalar() \
            if mid_rows else None
        check("the log says why the club entered again", bool(enrolled_ev) and "registered again" in enrolled_ev,
              enrolled_ev)
        camps = (await db.execute(select(CommsCampaign.name).where(
            CommsCampaign.name.like("Trial Nurturing · Welcome%")))).scalars().all()
        check("the second welcome gets its own Emails row, named for the re-registration",
              len(camps) == 2 and any("registered again" in n for n in camps), camps)

        # ── No repeats ───────────────────────────────────────────────────────────
        print("\n── It happens once per registration ──")
        p3 = FakeProvider()
        await run(sid, p3)
        check("the next pass enrols nobody again", p3.sent == [], p3.to())
        n_enrol = await db.scalar(select(func.count(E.id)).where(E.sequence_id == uuid.UUID(sid)))
        check("one new enrolment per club that registered again", n_enrol == 3 + 3, n_enrol)

    await engine.dispose()
    print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
