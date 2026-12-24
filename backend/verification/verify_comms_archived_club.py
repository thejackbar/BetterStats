"""Campaigns and the send gate: an archived club gets nothing more.

Reported: a club in the Trial Nurturing campaign asked to be taken off BetterCricket. It was archived and its admin
removed, and the campaign kept emailing it. Nothing in the engine looked at the club again after it was enrolled.

Asked for: a club that is archived leaves every campaign it is in at the next pass, with the reason on its record and
its remaining emails cancelled; it is never enrolled while archived; and nobody at it passes the send gate, for a
campaign, a one-off email or a Service email. Restoring the club makes its people sendable again and does not reopen
the campaign run that was stopped. Clubs that were not archived, and a contact with no club, are untouched.

Drives the shipped engine, report and gate against a real Postgres with a provider that records every message. Time
is passed in as the engine's ``now``. Every "nothing went" check is paired with a check that the same club was
emailed before it was archived, and that a club beside it still is.

    python -m verification.verify_comms_archived_club
    VERIFY_CONTROL=no_archive_check python -m verification.verify_comms_archived_club   # the old behaviour: must FAIL

The control also runs unchanged against the commit before the fix (the new names are read presence-safe).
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

from sqlalchemy import select, text  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402

from app.models.db import (  # noqa: E402
    Base, ClubMembership, CommsContact, CommsSegment, CommsSequenceEnrolment, CommsSequenceEvent, CommsTemplate,
    MarketingClub, Organisation, OrgModuleSubscription, User,
)
from app.routers import comms_sequences as rt  # noqa: E402
from app.services import club_trial_window  # noqa: E402
from app.services import comms_segments as seg  # noqa: E402
from app.services import comms_sequence_reports as reports  # noqa: E402
from app.services import comms_sequences as eng  # noqa: E402
from verification._legacy_timing import immediate_first_email  # noqa: E402
immediate_first_email(eng)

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
        return SimpleNamespace(ok=True, message_id=f"msg-{uuid.uuid4()}", error=None)

    def to(self, subject_has):
        return sorted(m.to_email for m in self.sent if subject_has in (m.subject or ""))


class _NoTask:
    def add_done_callback(self, *_):
        pass


if CONTROL == "no_archive_check":
    async def _nobody(*a, **k):
        return set()
    if hasattr(eng, "archived_units"):
        eng.archived_units = _nobody
    if hasattr(seg, "_club_not_archived"):
        seg._club_not_archived = lambda: []
    if hasattr(seg, "archived_club_ids"):
        seg.archived_club_ids = lambda: select(MarketingClub.id).where(text("false"))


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
        from app.services.comms_campaign_type_ddl import STATEMENTS as TYPE_DDL
        for stmt in TEASER_DDL + SEQ_DDL + ENTRY_SNAP_DDL + TYPE_DDL:
            await conn.execute(text(stmt))
        await conn.execute(text("""CREATE TABLE IF NOT EXISTS platform_settings (
            id INTEGER PRIMARY KEY DEFAULT 1 CHECK (id = 1), settings JSONB NOT NULL DEFAULT '{}',
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW())"""))
        await conn.execute(text("INSERT INTO platform_settings (id, settings) VALUES (1, '{}') ON CONFLICT (id) DO NOTHING"))
        await conn.execute(text("""CREATE TABLE IF NOT EXISTS audit_logs (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(), org_id UUID, user_id UUID, action TEXT, target_type TEXT,
            target_id TEXT, details JSONB, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW())"""))
    Session = async_sessionmaker(engine, expire_on_commit=False)
    now0 = dt.datetime.now(dt.timezone.utc)
    rt.asyncio = SimpleNamespace(create_task=lambda coro: (coro.close(), _NoTask())[1])

    async with Session() as db:
        outreach = Organisation(id=uuid.uuid4(), name="BetterCricket", slug="bettercricket", is_marketing_outreach=True)
        staff = User(id=uuid.uuid4(), username="staff", email="staff@bettercricket.test", display_name="Staff")
        db.add_all([outreach, staff])
        await db.flush()
        ctx = (staff, outreach)
        orgs: dict = {}
        mcs: dict = {}

        async def club(label, *, archived=False):
            """A club on trial with a Primary Club Admin (account and contact) and a President (contact only)."""
            org = Organisation(id=uuid.uuid4(), name=f"{label} CC", slug=f"{label.lower()}-cc",
                               archived_at=now0 if archived else None)
            db.add(org)
            await db.flush()
            mc = MarketingClub(id=uuid.uuid4(), name=f"{label} CC", grassroots_guid=f"g-{label}", existing_org_id=org.id,
                               utm_code=f"{label.lower()}-cc", state="VIC")
            db.add(mc)
            end = dt.datetime.combine((now0.astimezone(club_trial_window.TRIAL_TZ).date() + dt.timedelta(days=60)),
                                      dt.time(23, 0), tzinfo=club_trial_window.TRIAL_TZ).astimezone(dt.timezone.utc)
            db.add(OrgModuleSubscription(id=uuid.uuid4(), organisation_id=org.id, module_key="core", status="trial",
                                         trial_ends_at=end))
            u = User(id=uuid.uuid4(), username=f"admin-{label}", email=f"admin.{label.lower()}@club.test",
                     display_name=f"{label} Admin")
            db.add(u)
            await db.flush()
            db.add(ClubMembership(club_id=org.id, user_id=u.id, role="club_admin", is_primary_admin=True))
            for email, name, role, source in ((u.email, u.display_name, "Club Admin", "admin"),
                                              (f"president.{label.lower()}@club.test", f"{label} President", "President", "api")):
                db.add(CommsContact(id=uuid.uuid4(), organisation_id=outreach.id, email=email, name=name,
                                    marketing_club_id=mc.id, source=source, role=role, subscribed=True))
            await db.flush()
            orgs[label], mcs[label] = org, mc

        await club("Alpha")                    # stays live throughout: the club beside the archived one
        await club("Bravo")                    # archived after its first email
        await club("Charlie", archived=True)   # already archived when the campaign starts
        solo = CommsContact(id=uuid.uuid4(), organisation_id=outreach.id, email="solo@nowhere.test", name="Solo",
                            subscribed=True, tags=["lead"])
        db.add(solo)
        await db.commit()

        trials = CommsSegment(id=uuid.uuid4(), organisation_id=outreach.id, name="All trials",
                              definition={"match": "all", "rules": [{"field": "trial_days_left", "op": "gte", "value": 0}]})
        db.add(trials)
        tpls = {}
        for k in ("One", "Two", "Three", "Admin1", "Admin2"):
            t = CommsTemplate(id=uuid.uuid4(), organisation_id=outreach.id, name=k, subject=f"Email {k}", html=f"<p>{k}</p>")
            db.add(t)
            tpls[k] = t
        await db.commit()

        def step(tpl, anchor="enrolment", days=0):
            return {"name": tpl, "anchor": anchor, "offset_days": days, "variants": [{"template_id": str(tpls[tpl].id)}]}

        everyone = await rt.create_sequence(rt.SequenceIn(
            name="Trial Nurturing", goal_kind="none", entry_segment_id=str(trials.id), recipient_mode="all_contacts",
            steps=[step("One"), step("Two", "previous_step", 1), step("Three", "previous_step", 1)]), ctx=ctx, db=db)
        admins = await rt.create_sequence(rt.SequenceIn(
            name="Admins only", goal_kind="none", entry_segment_id=str(trials.id), recipient_mode="primary_admin",
            steps=[step("Admin1"), step("Admin2", "previous_step", 1)]), ctx=ctx, db=db)
        for sq in (everyone, admins):
            await rt.activate_sequence(sq["id"], rt.ActivateIn(include_existing=True), ctx=ctx, db=db)
        await db.commit()
        sid, aid = uuid.UUID(everyone["id"]), uuid.UUID(admins["id"])

        async def enrolment(seq_id, label):
            return (await db.execute(select(CommsSequenceEnrolment).where(
                CommsSequenceEnrolment.sequence_id == seq_id,
                CommsSequenceEnrolment.marketing_club_id == mcs[label].id)
                .execution_options(populate_existing=True))).scalars().first()

        async def gate(where):
            return sorted((await db.execute(select(CommsContact.email).where(*where(outreach.id)))).scalars().all())

        print("\n── Before anything is archived: the campaign works ──")
        p1 = FakeProvider()
        for q in (sid, aid):
            await eng.run_sequence(q, provider=p1, now=now0, force_scan=True)
        got = p1.to("Email One")
        check("Alpha and Bravo both get the first email, at every contact",
              got == ["admin.alpha@club.test", "admin.bravo@club.test", "president.alpha@club.test", "president.bravo@club.test"], got)
        check("the admins-only campaign reaches both Primary Club Admins",
              p1.to("Email Admin1") == ["admin.alpha@club.test", "admin.bravo@club.test"], p1.to("Email Admin1"))
        check("a club that was already archived is never enrolled",
              await enrolment(sid, "Charlie") is None and await enrolment(aid, "Charlie") is None,
              getattr(await enrolment(sid, "Charlie"), "status", None))
        check("and is sent nothing", not [m.to_email for m in p1.sent if "charlie" in m.to_email],
              [m.to_email for m in p1.sent if "charlie" in m.to_email])

        print("\n── The send gate ──")
        ok = await gate(seg.sendable_where)
        check("live clubs' people and the club-less contact pass the gate",
              {"admin.alpha@club.test", "president.alpha@club.test", "admin.bravo@club.test", "solo@nowhere.test"} <= set(ok), ok)
        check("nobody at the archived club passes the gate", not [e for e in ok if "charlie" in e], ok)
        check("nor the Service gate", not [e for e in await gate(seg.service_where) if "charlie" in e])
        shown = await gate(seg.matching_where)
        check("the segment screen still lists them (it shows who matches, not who is sent to)",
              "admin.charlie@club.test" in shown, shown)

        print("\n── Bravo asks to leave and is archived, as All Clubs does it ──")
        orgs["Bravo"].archived_at = now0 + dt.timedelta(hours=1)
        # Their admin account is removed too. The contact row stays, as it does in production.
        await db.execute(text("DELETE FROM club_memberships WHERE club_id = :o"), {"o": orgs["Bravo"].id})
        await db.commit()
        day2 = now0 + dt.timedelta(days=1, hours=2)
        p2 = FakeProvider()
        summaries = {}
        for q in (sid, aid):
            summaries[q] = await eng.run_sequence(q, provider=p2, now=day2, force_scan=True)
        two = p2.to("Email Two")
        check("the second email still goes to the club that was not archived",
              two == ["admin.alpha@club.test", "president.alpha@club.test"], two)
        check("NOTHING goes to anybody at the archived club (the reported fault)",
              not [m.to_email for m in p2.sent if "bravo" in m.to_email], [m.to_email for m in p2.sent if "bravo" in m.to_email])
        check("the admins-only campaign still reaches Alpha's admin", p2.to("Email Admin2") == ["admin.alpha@club.test"], p2.to("Email Admin2"))
        check("the pass reports the club it stopped", (summaries[sid] or {}).get("archived") == 1, summaries[sid])

        print("\n── What the campaign records ──")
        eb = await enrolment(sid, "Bravo")
        check("Bravo's run is stopped, not left waiting", eb.status == "stopped" and eb.next_due_at is None,
              (eb.status, eb.next_due_at))
        check("with the reason on it", eb.end_reason == "Club archived", eb.end_reason)
        evs = (await db.execute(select(CommsSequenceEvent).where(CommsSequenceEvent.enrolment_id == eb.id)
                                .order_by(CommsSequenceEvent.created_at))).scalars().all()
        cancelled = sorted(e.step_name for e in evs if e.event_type == "cancelled")
        check("both emails it had left are recorded as cancelled", cancelled == ["Three", "Two"], cancelled)
        stopped = [e for e in evs if e.event_type == "stopped"]
        check("the stop says the club was archived",
              len(stopped) == 1 and "archived" in (stopped[0].reason or ""), [e.reason for e in stopped])
        check("it is not recorded as a skipped or failed send",
              not [e for e in evs if e.event_type in ("skipped", "failed") and e.created_at >= day2],
              [(e.event_type, e.reason) for e in evs])
        ea = await enrolment(sid, "Alpha")
        check("Alpha is still in the campaign, waiting for its third email",
              ea.status == "active" and ea.next_step == 2, (ea.status, ea.next_step))
        ebad = await enrolment(aid, "Bravo")
        check("the admins-only campaign stopped Bravo too, with the same reason",
              ebad.status == "stopped" and ebad.end_reason == "Club archived", (ebad.status, ebad.end_reason))
        seq_row = await db.get(eng.CommsSequence, sid)
        ov = await reports.overview(db, seq_row, now=day2)
        check("the Overview counts it as stopped", ov.get("stopped") == 1, ov.get("stopped"))

        print("\n── Later passes ──")
        day3 = day2 + dt.timedelta(days=1, hours=1)
        p3 = FakeProvider()
        for q in (sid, aid):
            await eng.run_sequence(q, provider=p3, now=day3, force_scan=True)
        check("the third email goes to Alpha only",
              p3.to("Email Three") == ["admin.alpha@club.test", "president.alpha@club.test"], p3.to("Email Three"))
        check("the archived club is not enrolled again by the next scan",
              len((await db.execute(select(CommsSequenceEnrolment.id).where(
                  CommsSequenceEnrolment.sequence_id == sid,
                  CommsSequenceEnrolment.marketing_club_id == mcs["Bravo"].id))).all()) == 1)
        check("the pass said nothing about Bravo a second time",
              len((await db.execute(select(CommsSequenceEvent.id).where(
                  CommsSequenceEvent.enrolment_id == eb.id, CommsSequenceEvent.event_type == "stopped"))).all()) == 1)

        print("\n── One-off emails and Python-side counts agree with the gate ──")
        ok = await gate(seg.sendable_where)
        check("Bravo's people no longer pass the gate, so an Emails-screen send skips them",
              not [e for e in ok if "bravo" in e], ok)
        rows = (await db.execute(select(CommsContact).where(CommsContact.organisation_id == outreach.id)
                                 .execution_options(populate_existing=True))).scalars().all()
        ids = await seg.sendable_ids(db, rows)
        by_email = {c.email: c.id for c in rows}
        check("sendable_ids agrees with the SQL gate",
              {e for e, i in by_email.items() if i in ids} == set(ok), sorted(e for e, i in by_email.items() if i in ids))
        check("the club-less contact is still sendable", "solo@nowhere.test" in ok, ok)

        print("\n── Restoring the club ──")
        orgs["Bravo"].archived_at = None
        await db.commit()
        ok = await gate(seg.sendable_where)
        check("its people pass the gate again, with nothing to undo", "president.bravo@club.test" in ok, ok)
        p4 = FakeProvider()
        await eng.run_sequence(sid, provider=p4, now=day3 + dt.timedelta(hours=1), force_scan=True)
        eb = await enrolment(sid, "Bravo")
        check("the stopped run is not reopened and nothing is sent by the restore itself",
              eb.status == "stopped" and not p4.sent, (eb.status, [m.to_email for m in p4.sent]))

        print("\n── Archiving takes effect at once, without waiting for a pass ──")
        await club("Delta")
        await club("Echo")
        await db.commit()
        later = await rt.create_sequence(rt.SequenceIn(
            name="Later", goal_kind="none", entry_segment_id=str(trials.id), recipient_mode="all_contacts",
            steps=[step("One"), step("Two", "previous_step", 5)]), ctx=ctx, db=db)
        quiet = await rt.create_sequence(rt.SequenceIn(
            name="Quiet", goal_kind="none", entry_segment_id=str(trials.id), recipient_mode="all_contacts",
            steps=[step("One"), step("Two", "previous_step", 5)]), ctx=ctx, db=db)
        t0 = day3 + dt.timedelta(hours=2)
        p5 = FakeProvider()
        for sq in (later, quiet):
            await rt.activate_sequence(sq["id"], rt.ActivateIn(include_existing=True), ctx=ctx, db=db)
            await db.commit()
            await eng.run_sequence(uuid.UUID(sq["id"]), provider=p5, now=t0, force_scan=True)
        lid, qid = uuid.UUID(later["id"]), uuid.UUID(quiet["id"])
        later_row = await db.get(eng.CommsSequence, lid)

        async def row(label):
            await db.refresh(later_row)
            rep = await reports.recipients(db, later_row, limit=200)
            return next((r for r in rep["rows"] if r["club"] == f"{label} CC"), None) or {}

        r = await row("Delta")
        check("an enrolled club shows its next email on Recipients",
              bool(r.get("next_email_at")) and (r.get("current_step") or "").startswith("Step 2 of 2"), r)

        # Echo is archived straight in the database, as if the pass had not run yet.
        orgs["Echo"].archived_at = t0
        await db.commit()
        r = await row("Echo")
        check("a club archived since the last pass shows no email still to come",
              r.get("next_email_at") is None and r.get("current_step") == "Leaving: club archived",
              (r.get("next_email_at"), r.get("current_step")))
        r = await row("Delta")
        check("the club beside it still shows its next email", bool(r.get("next_email_at")), r)

        # Delta is archived through the button's own route body.
        from app.routers import club_admin as ca
        res = await ca.archive_club(str(orgs["Delta"].id), current_user=staff, db=db)
        ed, edq = await enrolment(lid, "Delta"), await enrolment(qid, "Delta")
        check("the archive button ends the club's run in every campaign there and then",
              ed.status == "stopped" and edq.status == "stopped" and ed.end_reason == "Club archived",
              (ed.status, edq.status, ed.end_reason))
        check("and says how many it ended", (res or {}).get("campaign_runs_stopped") == 2, res)
        r = await row("Delta")
        check("Recipients shows it stopped, with the reason and no next email",
              r.get("current_step") == "Stopped" and r.get("end_reason") == "Club archived" and r.get("next_email_at") is None, r)
        again = await ca.archive_club(str(orgs["Delta"].id), current_user=staff, db=db)
        check("archiving it twice changes nothing", (again or {}).get("status") == "already_archived", again)

        print("\n── A paused campaign has no pass of its own ──")
        await db.execute(text("UPDATE comms_sequences SET status = 'paused' WHERE id = :i"), {"i": qid})
        await db.commit()
        eq = await enrolment(qid, "Echo")
        check("Echo is still waiting in the paused campaign", eq.status == "active", eq.status)
        if hasattr(eng, "stop_archived_enrolments") and CONTROL != "no_archive_check":
            async with Session() as s2:
                n = await eng.stop_archived_enrolments(s2, now=t0)
                await s2.commit()
        eq = await enrolment(qid, "Echo")
        check("the sweep every tick starts with ends it there too",
              eq.status == "stopped" and eq.end_reason == "Club archived", (eq.status, eq.end_reason))
        ok_q = await enrolment(qid, "Alpha")
        check("and leaves a live club in the paused campaign alone", ok_q.status == "active", ok_q.status)

    await engine.dispose()
    print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
