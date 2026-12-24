"""Campaigns: the optional "Leave when" rule, and taking one club out by hand.

Asked for: a campaign can name a segment that is checked before every email, for every club in it. A club that
matches is not enrolled, and one already in the campaign leaves with its remaining emails cancelled, without being
counted as reaching the goal. The rule is optional. Separately, a Super Admin can remove one club from one campaign;
nothing else about the club changes and it is not enrolled in that campaign again.

Drives the shipped engine, routes and reports against a real Postgres with a provider that records every message.
Time is passed in as the engine's ``now``. Every "nothing went" check sits beside a club that still got the email.

    python -m verification.verify_comms_leave_rule
    VERIFY_CONTROL=no_leave python -m verification.verify_comms_leave_rule   # rule and removal switched off: must FAIL

The control also runs unchanged against the commit before the feature (new names are read presence-safe).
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


if CONTROL == "no_leave":
    async def _nobody(*a, **k):
        return set(), None, None
    if hasattr(eng, "leave_units"):
        eng.leave_units = _nobody
    if hasattr(eng, "remove_enrolment"):
        eng.remove_enrolment = lambda *a, **k: True
    if hasattr(eng, "removed_keys"):
        async def _none(*a, **k):
            return set()
        eng.removed_keys = _none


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
        try:
            from app.services.comms_campaign_leave_ddl import STATEMENTS as LEAVE_DDL
        except ImportError:
            LEAVE_DDL = []
        for stmt in TEASER_DDL + SEQ_DDL + ENTRY_SNAP_DDL + TYPE_DDL + LEAVE_DDL + LEAVE_DDL:   # twice: idempotent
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
        mcs: dict = {}
        people: dict = {}

        async def club(label, *, tags=(), admin_unsubscribed=False):
            """A club on trial: an admin (account and contact) and a President (contact only). ``tags`` go on the admin."""
            org = Organisation(id=uuid.uuid4(), name=f"{label} CC", slug=f"{label.lower()}-cc")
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
            a = CommsContact(id=uuid.uuid4(), organisation_id=outreach.id, email=u.email, name=u.display_name,
                             marketing_club_id=mc.id, source="admin", role="Club Admin",
                             subscribed=not admin_unsubscribed, tags=list(tags))
            p = CommsContact(id=uuid.uuid4(), organisation_id=outreach.id, email=f"president.{label.lower()}@club.test",
                             name=f"{label} President", marketing_club_id=mc.id, source="api", role="President",
                             subscribed=True, tags=[])
            db.add_all([a, p])
            await db.flush()
            mcs[label], people[label] = mc, a

        async def tag(label, *tags):
            people[label].tags = list(tags)
            await db.commit()

        await club("Alpha")                              # never matches: the club beside the leavers
        await club("Bravo")                              # matches the rule after its first email
        await club("Charlie", tags=("leaver",))          # matches before the campaign starts
        await club("Delta", admin_unsubscribed=True)     # its only matching person has unsubscribed
        await club("Echo")                               # reaches the goal AND matches the rule in the same pass
        await db.commit()

        def seg_of(name, rules):
            g = CommsSegment(id=uuid.uuid4(), organisation_id=outreach.id, name=name, definition={"match": "all", "rules": rules})
            db.add(g)
            return g
        trials = seg_of("All trials", [{"field": "trial_days_left", "op": "gte", "value": 0}])
        leavers = seg_of("Trial is over", [{"field": "tag", "op": "is", "value": "leaver"}])
        winners = seg_of("Won", [{"field": "tag", "op": "is", "value": "won"}])
        doomed = seg_of("Doomed", [{"field": "tag", "op": "is", "value": "leaver"}])
        tpls = {}
        for k in ("One", "Two", "Three", "Other1", "Other2"):
            t = CommsTemplate(id=uuid.uuid4(), organisation_id=outreach.id, name=k, subject=f"Email {k}", html=f"<p>{k}</p>")
            db.add(t)
            tpls[k] = t
        await db.commit()

        def step(tpl, anchor="enrolment", days=0):
            return {"name": tpl, "anchor": anchor, "offset_days": days, "variants": [{"template_id": str(tpls[tpl].id)}]}

        def body(name, steps, **kw):
            return rt.SequenceIn(name=name, goal_kind=kw.pop("goal_kind", "none"), entry_segment_id=str(trials.id),
                                 recipient_mode="all_contacts", steps=steps, **kw)

        async def enrolments(seq_id, label):
            return (await db.execute(select(CommsSequenceEnrolment).where(
                CommsSequenceEnrolment.sequence_id == seq_id,
                CommsSequenceEnrolment.marketing_club_id == mcs[label].id)
                .order_by(CommsSequenceEnrolment.enrolled_at)
                .execution_options(populate_existing=True))).scalars().all()

        async def enrolment(seq_id, label):
            rows = await enrolments(seq_id, label)
            return rows[-1] if rows else None

        def has(msgs, word):
            return sorted({m.to_email.split("@")[0].split(".")[1] for m in msgs})

        three = [step("One"), step("Two", "previous_step", 1), step("Three", "previous_step", 1)]

        print("\n── Setting the rule ──")
        main_c = await rt.create_sequence(body("Trial Nurturing", three, goal_kind="segment", goal_segment_id=str(winners.id),
                                               leave_segment_id=str(leavers.id)), ctx=ctx, db=db)
        check("the rule is stored and returned", main_c.get("leave_segment_id") == str(leavers.id), main_c.get("leave_segment_id"))
        plain = await rt.create_sequence(body("No rule", [step("Other1"), step("Other2", "previous_step", 1)]), ctx=ctx, db=db)
        check("a campaign without one has no rule (it is optional)", plain.get("leave_segment_id", "absent") is None, plain.get("leave_segment_id", "absent"))
        saved = await rt.update_sequence(main_c["id"], body("Trial Nurturing", three, goal_kind="segment", goal_segment_id=str(winners.id)), ctx=ctx, db=db)
        check("a save that does not mention the rule leaves it alone", saved.get("leave_segment_id") == str(leavers.id), saved.get("leave_segment_id"))
        dup = await rt.duplicate_sequence(main_c["id"], ctx=ctx, db=db)
        three = saved["steps"]   # with their ids, as the screen sends them back on a live save
        check("a duplicate keeps the rule", dup.get("leave_segment_id") == str(leavers.id), dup.get("leave_segment_id"))
        bad = await rt.create_sequence(body("Broken", three, leave_segment_id=str(uuid.uuid4())), ctx=ctx, db=db)
        try:
            await rt.activate_sequence(bad["id"], rt.ActivateIn(include_existing=True), ctx=ctx, db=db)
            check("a campaign whose rule points at a missing segment cannot be activated", False, "activated")
        except HTTPException as e:
            check("a campaign whose rule points at a missing segment cannot be activated",
                  e.status_code == 422 and "Leave when" in str(e.detail), e.detail)

        for sq in (main_c, plain):
            await rt.activate_sequence(sq["id"], rt.ActivateIn(include_existing=True), ctx=ctx, db=db)
        await db.commit()
        sid, pid = uuid.UUID(main_c["id"]), uuid.UUID(plain["id"])

        print("\n── First pass ──")
        p1 = FakeProvider()
        for q in (sid, pid):
            await eng.run_sequence(q, provider=p1, now=now0, force_scan=True)
        who = sorted({m.to_email for m in p1.sent if "Email One" in m.subject})
        check("clubs that do not match get the first email",
              who == ["admin.alpha@club.test", "admin.bravo@club.test", "admin.echo@club.test", "president.alpha@club.test",
                      "president.bravo@club.test", "president.delta@club.test", "president.echo@club.test"], who)
        check("a club that already matches the rule is not enrolled", await enrolment(sid, "Charlie") is None,
              getattr(await enrolment(sid, "Charlie"), "status", None))
        check("the same club IS enrolled in the campaign that has no rule",
              getattr(await enrolment(pid, "Charlie"), "status", None) == "active")

        print("\n── Removing one club by hand ──")
        day2 = now0 + dt.timedelta(days=2)
        plain_row = await db.get(eng.CommsSequence, pid)
        ea2 = await enrolment(pid, "Alpha")
        rep = await reports.recipients(db, plain_row, limit=200)
        ra = next(r for r in rep["rows"] if r["club"] == "Alpha CC")
        check("a club in the campaign can be removed", ra.get("can_remove") is True, ra.get("can_remove", "absent"))
        remove = getattr(rt, "remove_enrolment", None)
        res = await remove(plain["id"], str(ea2.id), ctx=ctx, db=db) if remove else None
        check("the route removes it", (res or {}).get("status") == "removed", res)
        ea2 = await enrolment(pid, "Alpha")
        check("its run ends as Removed, naming who did it",
              ea2.status == "removed" and ea2.end_reason == "Removed by Staff" and ea2.next_due_at is None,
              (ea2.status, ea2.end_reason, ea2.next_due_at))
        evs = (await db.execute(select(CommsSequenceEvent).where(CommsSequenceEvent.enrolment_id == ea2.id))).scalars().all()
        check("its remaining email is cancelled", [e.step_name for e in evs if e.event_type == "cancelled"] == ["Other2"],
              [(e.event_type, e.step_name) for e in evs])
        logged = (await db.execute(text("SELECT details FROM audit_logs WHERE action = 'comms_campaign_club_removed'"))).all()
        check("the removal is in the audit log", len(logged) == 1 and logged[0][0].get("club") == "Alpha CC", logged)
        p6 = FakeProvider()
        await eng.run_sequence(pid, provider=p6, now=day2, force_scan=True)
        got = sorted({m.to_email for m in p6.sent})
        check("the next pass sends it nothing", not [g for g in got if "alpha" in g], got)
        check("and still emails the clubs beside it", {"admin.charlie@club.test", "admin.bravo@club.test"} <= set(got), got)
        check("it is not enrolled again by the scan", [e.status for e in await enrolments(pid, "Alpha")] == ["removed"],
              [e.status for e in await enrolments(pid, "Alpha")])
        rep = await reports.recipients(db, plain_row, limit=200)
        ra = next(r for r in rep["rows"] if r["club"] == "Alpha CC")
        check("Recipients shows Removed and offers no second removal",
              ra["current_step"] == "Removed" and ra.get("can_remove") is False and ra["next_email_at"] is None, ra)
        ov = await reports.overview(db, plain_row, now=day2)
        check("the Overview counts it", ov.get("removed") == 1, ov.get("removed", "absent"))
        try:
            await remove(plain["id"], str(ea2.id), ctx=ctx, db=db)
            check("removing it twice is refused", False, "accepted")
        except HTTPException as e:
            check("removing it twice is refused", e.status_code == 409, e.detail)
        except TypeError:
            check("removing it twice is refused", False, "no route")
        check("the club's place in its other campaign is untouched",
              (await enrolment(sid, "Alpha")).status == "active", (await enrolment(sid, "Alpha")).status)
        still = (await db.execute(select(CommsContact.subscribed).where(CommsContact.id == people["Alpha"].id))).scalar()
        check("its contacts are not changed", still is True, still)

        print("\n── Clubs start matching the rule ──")
        await tag("Bravo", "leaver")
        await tag("Delta", "leaver")            # the tagged person is unsubscribed: only an ungated read sees them
        await tag("Echo", "leaver", "won")      # goal and rule together
        day2 = now0 + dt.timedelta(days=2)
        p2 = FakeProvider()
        s2 = await eng.run_sequence(sid, provider=p2, now=day2, force_scan=True)
        who = sorted({m.to_email for m in p2.sent})
        check("the second email goes only to the club that does not match",
              who == ["admin.alpha@club.test", "president.alpha@club.test"], who)
        eb = await enrolment(sid, "Bravo")
        check("Bravo left: stopped, nothing scheduled", eb.status == "stopped" and eb.next_due_at is None, (eb.status, eb.next_due_at))
        check("with the reason on its record", eb.end_reason == "Met the leave rule", eb.end_reason)
        evs = (await db.execute(select(CommsSequenceEvent).where(CommsSequenceEvent.enrolment_id == eb.id))).scalars().all()
        check("both emails it had left are cancelled", sorted(e.step_name for e in evs if e.event_type == "cancelled") == ["Three", "Two"],
              sorted((e.event_type, e.step_name) for e in evs))
        stop = [e for e in evs if e.event_type == "stopped"]
        check("the stop names the segment", len(stop) == 1 and "Trial is over" in (stop[0].reason or ""), [e.reason for e in stop])
        check("it is not recorded as a goal", not [e for e in evs if e.event_type == "goal_reached"])
        ed = await enrolment(sid, "Delta")
        check("a club whose matching person has unsubscribed still leaves", ed.status == "stopped", ed.status)
        ee = await enrolment(sid, "Echo")
        check("a club that reached the goal in the same pass is a goal, not a leaver", ee.status == "goal_reached", ee.status)
        check("the pass reports how many left", (s2 or {}).get("left") == 2, s2)
        check("Alpha is still in, waiting for its third email",
              (await enrolment(sid, "Alpha")).status == "active" and (await enrolment(sid, "Alpha")).next_step == 2)
        seq_row = await db.get(eng.CommsSequence, sid)
        rep = await reports.recipients(db, seq_row, limit=200)
        rb = next(r for r in rep["rows"] if r["club"] == "Bravo CC")
        check("Recipients shows it stopped with the reason and no next email",
              rb["current_step"] == "Stopped" and rb["end_reason"] == "Met the leave rule" and rb["next_email_at"] is None, rb)

        print("\n── Coming and going ──")
        await tag("Bravo")
        await tag("Charlie")
        p3 = FakeProvider()
        await eng.run_sequence(sid, provider=p3, now=day2 + dt.timedelta(hours=1), force_scan=True)
        check("a club that left is not brought back when it stops matching",
              [e.status for e in await enrolments(sid, "Bravo")] == ["stopped"], [e.status for e in await enrolments(sid, "Bravo")])
        check("a club that was kept out is enrolled once it stops matching",
              getattr(await enrolment(sid, "Charlie"), "status", None) == "active")

        print("\n── The rule's segment is deleted ──")
        await rt.update_sequence(main_c["id"], body("Trial Nurturing", three, goal_kind="segment", goal_segment_id=str(winners.id),
                                                    leave_segment_id=str(doomed.id)), ctx=ctx, db=db)
        await db.execute(text("DELETE FROM comms_segments WHERE id = :i"), {"i": doomed.id})
        await db.commit()
        day3 = day2 + dt.timedelta(days=2)
        p4 = FakeProvider()
        s4 = await eng.run_sequence(sid, provider=p4, now=day3, force_scan=True)
        check("nothing is sent while the rule cannot be checked", not p4.sent, sorted({m.to_email for m in p4.sent}))
        check("the campaign says why", "Leave when" in ((s4 or {}).get("note") or ""), (s4 or {}).get("note"))
        ea = await enrolment(sid, "Alpha")
        check("the email is held, not skipped", ea.status == "active" and ea.next_step == 2 and bool(ea.hold_reason),
              (ea.status, ea.next_step, ea.hold_reason))
        cleared = await rt.update_sequence(main_c["id"], body("Trial Nurturing", three, goal_kind="segment",
                                                              goal_segment_id=str(winners.id), leave_segment_id=None), ctx=ctx, db=db)
        check("sending null clears the rule", cleared.get("leave_segment_id", "absent") is None, cleared.get("leave_segment_id", "absent"))
        p5 = FakeProvider()
        await eng.run_sequence(sid, provider=p5, now=day3 + dt.timedelta(minutes=20), force_scan=True)
        check("with the rule cleared the held email goes out",
              sorted({m.to_email for m in p5.sent if "Email Three" in m.subject}) == ["admin.alpha@club.test", "president.alpha@club.test"],
              sorted({m.to_email for m in p5.sent}))

    await engine.dispose()
    print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
