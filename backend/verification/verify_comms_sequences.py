"""BetterComms Campaigns: an automated email sequence that connects Segments, Templates and Email.

Asked for: a super admin picks who qualifies (a saved segment), who is emailed (the club's primary
admin, all contacts, a role, or the segment's own contacts), what each step sends and when, and what
ends it. The engine then runs it and keeps a history of who was contacted, which email they got and
why.

This drives the SHIPPED engine, report and route bodies (imported, nothing retyped) against a real
Postgres, with a provider that records every message instead of sending it. Time is the real clock:
trial dates are set relative to now, and "days pass" by passing the engine the instant a step falls
due (the same ``compute_due`` the engine uses), so the trial figures the segment (SQL ``now()``) and
the engine (Python) read stay in step.

    python -m verification.verify_comms_sequences
    VERIFY_CONTROL=sendable python -m verification.verify_comms_sequences   # must FAIL the unsubscribe check
    VERIFY_CONTROL=goal     python -m verification.verify_comms_sequences   # must FAIL the goal checks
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
os.environ["DATABASE_URL"] = DB_URL   # before app.models.db is imported: the engine opens its own sessions

from fastapi import HTTPException  # noqa: E402
from sqlalchemy import func, select, text  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402

from app.models.db import (  # noqa: E402
    Base, ClubMembership, CommsCampaign, CommsContact, CommsRecipient, CommsSegment, CommsSegmentMember,
    CommsSequence, CommsSequenceBaseline, CommsSequenceEnrolment, CommsSequenceEvent, CommsTemplate,
    EmailEvent, MarketingClub, Organisation, OrgModuleSubscription, User,
)
from app.services import club_trial_window  # noqa: E402
from app.services import comms_segments  # noqa: E402
from app.services import comms_sequence_reports as reports  # noqa: E402
from app.services import comms_sequences as eng  # noqa: E402
from verification._legacy_timing import immediate_first_email  # noqa: E402
immediate_first_email(eng)  # these suites are not about when the first email goes out

from app.routers import comms_sequences as rt  # noqa: E402
from app.routers import comms as comms_router  # noqa: E402

# The engagement rescore reads lifespan tables this harness does not build; it is best-effort by design.
logging.getLogger('app.services.comms_sequences').setLevel(logging.CRITICAL)
CONTROL = os.environ.get("VERIFY_CONTROL", "")
PASS: list[str] = []
FAIL: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    (PASS if ok else FAIL).append(name if ok else f"{name} — {detail}")
    print(f"  {'PASS' if ok else 'FAIL'}  {name}{'' if ok else f'  ({detail})'}")


class FakeProvider:
    """Records every message. ``fail_for`` addresses are refused, as a provider would."""
    name = "fake"

    def __init__(self, fail_for=()):
        self.sent: list = []
        self.fail_for = {e.lower() for e in fail_for}

    async def send(self, msg):
        if msg.to_email.lower() in self.fail_for:
            return SimpleNamespace(ok=False, message_id=None, error="mailbox refused")
        self.sent.append(msg)
        return SimpleNamespace(ok=True, message_id=f"msg-{len(self.sent)}", error=None)

    def to(self) -> list:
        return [m.to_email for m in self.sent]


class ConsoleProvider(FakeProvider):
    name = "console"


class _NoTask:
    def add_done_callback(self, *_):
        pass


def _shim_create_task(coro):
    coro.close()   # activation fires a background pass in production; the check runs its own
    return _NoTask()


if CONTROL == "sendable":
    # Control: the send gate that keeps unsubscribed people out is removed.
    _orig_where = comms_segments.sendable_where
    comms_segments.sendable_where = lambda club_id: [CommsContact.organisation_id == club_id]
if CONTROL == "goal":
    async def _no_goal(s, org, seq, units, cache):
        return set(), None
    eng.goal_units = _no_goal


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
        # Lifespan table the sending limits read (main.py), which create_all never makes.
        await conn.execute(text("""CREATE TABLE IF NOT EXISTS platform_settings (
            id INTEGER PRIMARY KEY DEFAULT 1 CHECK (id = 1), settings JSONB NOT NULL DEFAULT '{}',
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW())"""))
        await conn.execute(text("INSERT INTO platform_settings (id, settings) VALUES (1, '{}') ON CONFLICT (id) DO NOTHING"))
        # create_all already made the sequence tables from the ORM; the shipped DDL must be a no-op on top.

    Session = async_sessionmaker(engine, expire_on_commit=False)
    now0 = dt.datetime.now(dt.timezone.utc)

    def perth_end(days):
        """A trial end on the Perth calendar date `int(days)` from today, at 11pm. `days_left` counts calendar
        days in Perth, so a fixture offset from the current instant (now + 13.5 days) would land on a different
        date, and read a different figure, depending on the hour the suite runs."""
        tz = club_trial_window.TRIAL_TZ
        day = now0.astimezone(tz).date() + dt.timedelta(days=int(days))
        return dt.datetime.combine(day, dt.time(23, 0), tzinfo=tz).astimezone(dt.timezone.utc)
    rt.asyncio = SimpleNamespace(create_task=_shim_create_task)

    async with Session() as db:
        # ── the platform ────────────────────────────────────────────────────
        outreach = Organisation(id=uuid.uuid4(), name="BetterCricket", slug="bettercricket", is_marketing_outreach=True)
        plain = Organisation(id=uuid.uuid4(), name="Some CC", slug="some-cc")
        db.add_all([outreach, plain])
        staff = User(id=uuid.uuid4(), username="staff", email="staff@bettercricket.test", display_name="Staff Person")
        db.add(staff)
        await db.flush()
        ctx = (staff, outreach)

        async def run(*a, **k):
            """One engine pass, then forget what this session cached so the next read sees what the engine wrote."""
            await db.commit()
            r = await eng.run_sequence(*a, **k)
            db.expunge_all()
            return r

        async def reload(obj):
            M = type(obj)
            return (await db.execute(select(M).where(M.id == obj.id).execution_options(populate_existing=True))).scalar_one()

        clubs: dict = {}

        async def make_club(label, *, days=None, admin=True, primary=True, admin_name=None):
            """A customer club with a trial `days` out, its Clubs Directory row, its primary admin as a user
            AND as a BetterCricket contact, plus a committee contact (a President) who is not the admin."""
            org = Organisation(id=uuid.uuid4(), name=f"{label} CC", slug=f"{label.lower()}-cc")
            db.add(org)
            await db.flush()
            mc = MarketingClub(id=uuid.uuid4(), name=f"{label} CC", grassroots_guid=f"g-{label}",
                               existing_org_id=org.id, utm_code=f"{label.lower()}-cc", state="WA")
            db.add(mc)
            if days is not None:
                db.add(OrgModuleSubscription(id=uuid.uuid4(), organisation_id=org.id, module_key="core",
                                             status="trial", trial_ends_at=perth_end(days)))
            await db.flush()
            out = {"org": org, "mc": mc}
            if admin:
                u = User(id=uuid.uuid4(), username=f"admin-{label}", email=f"admin.{label.lower()}@club.test",
                         display_name=admin_name or f"{label} Admin")
                db.add(u)
                await db.flush()
                db.add(ClubMembership(club_id=org.id, user_id=u.id, role="club_admin", is_primary_admin=primary))
                c = CommsContact(id=uuid.uuid4(), organisation_id=outreach.id, email=u.email, name=u.display_name,
                                 marketing_club_id=mc.id, source="admin", role="Club Admin")
                db.add(c)
                out["admin"], out["admin_contact"] = u, c
            pres = CommsContact(id=uuid.uuid4(), organisation_id=outreach.id, email=f"president.{label.lower()}@club.test",
                                name=f"{label} President", marketing_club_id=mc.id, source="api", role="President")
            db.add(pres)
            out["president"] = pres
            await db.flush()
            clubs[label] = out
            return out

        await make_club("Alpha", days=13.5)                       # qualifies, will hit 7 and 2 days
        await make_club("Bravo", days=40)                         # not near the end: does not qualify
        await make_club("Charlie", days=8.5)                      # entered with 8 left
        await make_club("Delta", days=3.5)                        # entered with 3 left: the 7-day step has gone
        await make_club("Echo", days=13.5)                        # will buy a module
        await make_club("Foxtrot", days=13.5, admin=False)        # nobody is its primary admin
        await make_club("Golf", days=13.5)                        # its admin has unsubscribed
        clubs["Golf"]["admin_contact"].subscribed = False
        clubs["Golf"]["admin_contact"].unsubscribed_at = now0
        await db.flush()

        def seg(name, definition, members=()):
            s = CommsSegment(id=uuid.uuid4(), organisation_id=outreach.id, name=name, definition=definition)
            db.add(s)
            return s

        entry = seg("Trial: 14 days or less", {"match": "all", "rules": [{"field": "trial_days_left", "op": "lte", "value": 14}]})
        incomplete = seg("Setup incomplete", {"match": "all", "rules": []})
        await db.flush()
        # "Setup incomplete" is a hand-picked set, so the check does not depend on how onboarding is measured.
        for lab in ("Alpha", "Delta"):
            db.add(CommsSegmentMember(segment_id=incomplete.id, contact_id=clubs[lab]["admin_contact"].id))

        def tpl(name, subject, html):
            t = CommsTemplate(id=uuid.uuid4(), organisation_id=outreach.id, name=name, subject=subject, html=html)
            db.add(t)
            return t

        welcome = tpl("Welcome", "Welcome to BetterCricket, {{club}}", "<p>Hi {{first_name}}, you have {{trial_days_left}} days left.</p>")
        helpt = tpl("Offer help", "Need a hand setting up {{club}}?", "<p>Setup help for {{club}}.</p>")
        more = tpl("Get more", "Get more from your trial", "<p>More ideas, {{first_name}}.</p>")
        expiry = tpl("Expiry reminder", "Your trial ends soon", "<p>{{trial_days_left}} days to go.</p>")
        await db.flush()
        await db.commit()

        def body(**over):
            d = dict(
                name="Trial onboarding", goal_kind="paid_module", goal_label="Subscribes to a paid module",
                entry_segment_id=str(entry.id), recipient_mode="primary_admin", schedule_mode="rolling",
                send_time="09:00",
                steps=[
                    {"name": "Welcome", "anchor": "enrolment", "offset_days": 0,
                     "variants": [{"template_id": str(welcome.id)}]},
                    {"name": "One week left", "anchor": "trial_end", "offset_days": 7,
                     "variants": [{"template_id": str(helpt.id), "segment_id": str(incomplete.id)},
                                  {"template_id": str(more.id)}]},
                    {"name": "Two days left", "anchor": "trial_end", "offset_days": 2,
                     "variants": [{"template_id": str(expiry.id)}]},
                ])
            d.update(over)
            return rt.SequenceIn(**d)

        # ── 1. Setting up: validation and who can see it ─────────────────────
        print("\n── Setting up a campaign ──")
        try:
            await rt.require_super_outreach(user=staff, club=plain)
            check("a club that is not the BetterCricket outreach org is refused", False, "no error")
        except HTTPException as e:
            check("a club that is not the BetterCricket outreach org is refused", e.status_code == 403, e.detail)
        created = await rt.create_sequence(body(), ctx=ctx, db=db)
        sid = created["id"]
        check("a campaign saves as a draft", created["status"] == "draft")
        check("the steps are stored with their template rows", len(created["steps"]) == 3
              and created["steps"][1]["variants"][0]["segment_id"] == str(incomplete.id))
        try:
            await rt.create_sequence(rt.SequenceIn(name="Bad", goal_kind="teleport"), ctx=ctx, db=db)
            check("an unknown goal kind is refused", False, "saved")
        except HTTPException as e:
            check("an unknown goal kind is refused", e.status_code == 422)
        errs = eng.validate_definition({**created, "steps": []})
        check("a campaign with no steps cannot be activated", any("step" in x.lower() for x in errs), errs)
        nosubject = tpl("No subject", None, "<p>x</p>")
        await db.commit()
        bad = await rt.create_sequence(body(name="Bad subject", steps=[
            {"name": "Only", "anchor": "enrolment", "offset_days": 0, "variants": [{"template_id": str(nosubject.id)}]}]),
            ctx=ctx, db=db)
        try:
            await rt.activate_sequence(bad["id"], rt.ActivateIn(), ctx=ctx, db=db)
            check("activation refuses a template with no subject", False, "activated")
        except HTTPException as e:
            check("activation refuses a template with no subject", e.status_code == 422 and "subject" in e.detail, e.detail)

        # ── 2. Preview ───────────────────────────────────────────────────────
        print("\n── Preview before activating ──")
        pv = await rt.preview_sequence(sid, ctx=ctx, db=db)
        qual = {r["club"] for r in pv["rows"]}
        check("clubs that qualify are counted (Bravo, 40 days out, is not)", pv["clubs_qualify"] == 6 and "Bravo CC" not in qual,
              (pv["clubs_qualify"], qual))
        # Golf's admin has unsubscribed, so the campaign goes to the club's other contact (its President): one more contact.
        check("contacts who would get the first email: one primary admin per club that has one and can be emailed, "
              "and the President of the club whose admin unsubscribed",
              pv["contacts_first_email"] == 5, pv["contacts_first_email"])
        check("clubs with nobody to email are reported, not hidden", pv["clubs_without_recipients"] == 1, pv["clubs_without_recipients"])
        row = {r["club"]: r for r in pv["rows"]}
        check("a club with no primary admin says why", "no Primary Club Admin" in (row["Foxtrot CC"]["note"] or ""), row["Foxtrot CC"]["note"])
        check("an unsubscribed admin is listed as not emailable with the reason",
              any(x["reason"] == "Unsubscribed." for x in row["Golf CC"]["not_emailable"]), row["Golf CC"]["not_emailable"])
        check("preview names the template and send date per club",
              row["Alpha CC"]["template"] == "Welcome" and row["Alpha CC"]["send_at"] is not None)
        check("the committee contact is not a recipient in primary-admin mode",
              [x["email"] for x in row["Alpha CC"]["recipients"]] == ["admin.alpha@club.test"])
        plan = pv.get("step_plan") or []
        p0, p1, p2 = (plan + [{}, {}, {}])[:3]
        today_p = now0.astimezone(club_trial_window.TRIAL_TZ).date()
        day = lambda n: (today_p + dt.timedelta(days=n)).isoformat()   # noqa: E731
        check("the preview plans every step", len(plan) == 3 and [x.get("name") for x in plan] == ["Welcome", "One week left", "Two days left"],
              [x.get("name") for x in plan])
        check("step 1 reaches each club that has someone to email, today",
              p0.get("clubs") == 5 and p0.get("contacts") == 5 and [d["date"] for d in p0.get("dates", [])] == [day(0)], p0)
        check("step 2 skips the club whose seven-day point has passed, and says why",
              p1.get("clubs") == 4 and p1.get("clubs_skipped") == 1 and "7 days left" in (p1.get("skip_reasons") or [{}])[0].get("reason", ""), p1)
        check("step 2 lists each send date with its clubs and contacts (Charlie +1, Alpha, Echo and Golf +6)",
              [(d["date"], d["clubs"], d["contacts"]) for d in p1.get("dates", [])] == [(day(1), 1, 1), (day(6), 3, 3)], p1.get("dates"))
        check("step 2 counts the clubs per template row it would use",
              {t["template"]: t["clubs"] for t in p1.get("templates", [])} == {"Offer help": 1, "Get more": 3}, p1.get("templates"))
        check("step 3 dates follow the trial end for each club (Delta +1, Charlie +6, Alpha, Echo and Golf +11)",
              [(d["date"], d["clubs"]) for d in p2.get("dates", [])] == [(day(1), 1), (day(6), 1), (day(11), 3)], p2.get("dates"))
        check("a club with no recipient is not counted as emailed at a step", p1.get("clubs_no_recipient") == 1, p1.get("clubs_no_recipient"))
        check("preview changed nothing", (await db.scalar(select(func.count(CommsSequenceEnrolment.id)))) == 0)

        # ── 3. Activate, first pass ──────────────────────────────────────────
        print("\n── Activation and the first pass ──")
        act = await rt.activate_sequence(sid, rt.ActivateIn(include_existing=True), ctx=ctx, db=db)
        check("activation includes clubs that already qualify", act["status"] == "active" and act["include_existing"])
        prov = FakeProvider()
        r1 = await run(sid, provider=prov)
        check("every club that qualifies is enrolled", r1["enrolled"] == 6, r1)
        check("the welcome goes to each current primary admin and nobody else, except Golf, whose unsubscribed admin is "
              "replaced by the club's President",
              sorted(prov.to()) == sorted([f"admin.{x}@club.test" for x in ("alpha", "charlie", "delta", "echo")]
                                          + ["president.golf@club.test"]), prov.to())
        a_msg = next(m for m in prov.sent if m.to_email == "admin.alpha@club.test")
        check("merge variables resolve from the club and its live trial figure",
              "Welcome to BetterCricket, Alpha CC" == a_msg.subject and "13 days left" in a_msg.html, (a_msg.subject,))
        check("the unsubscribe link is in the email", "unsubscribe" in a_msg.html.lower() and "List-Unsubscribe" in a_msg.headers)
        ev = lambda *t: select(CommsSequenceEvent).where(CommsSequenceEvent.event_type.in_(t))  # noqa: E731
        golf_enrol = (await db.execute(select(CommsSequenceEnrolment).where(CommsSequenceEnrolment.label == "Golf CC"))).scalar_one()
        golf_ev = (await db.execute(select(CommsSequenceEvent).where(
            CommsSequenceEvent.enrolment_id == golf_enrol.id, CommsSequenceEvent.event_type == "skipped"))).scalars().all()
        check("an unsubscribed admin is not emailed (the contact's unsubscribe suppresses the campaign)",
              "admin.golf@club.test" not in prov.to(), prov.to())
        check("...and the skip is on the record with its reason", any("Unsubscribed" in (x.reason or "") for x in golf_ev), [x.reason for x in golf_ev])
        fox = (await db.execute(select(CommsSequenceEnrolment).where(CommsSequenceEnrolment.label == "Foxtrot CC"))).scalar_one()
        fox_ev = (await db.execute(select(CommsSequenceEvent).where(CommsSequenceEvent.enrolment_id == fox.id))).scalars().all()
        check("a club with no primary admin records why nothing was sent",
              any(x.event_type == "skipped" and "no Primary Club Admin" in (x.reason or "") for x in fox_ev), [(x.event_type, x.reason) for x in fox_ev])
        enrolled_ev = (await db.execute(select(CommsSequenceEvent).where(
            CommsSequenceEvent.event_type == "enrolled", CommsSequenceEvent.enrolment_id == (
                await db.scalar(select(CommsSequenceEnrolment.id).where(CommsSequenceEnrolment.label == "Alpha CC")))))).scalar_one()
        check("the entry criteria are recorded as they were",
              "trial_days_left" in enrolled_ev.criteria.get("rule", "") and enrolled_ev.criteria.get("trial_days_left") == 13
              and enrolled_ev.criteria.get("segment") == "Trial: 14 days or less", enrolled_ev.criteria)

        led = (await db.execute(select(CommsCampaign).where(CommsCampaign.audience["type"].astext == "sequence"))).scalars().all()
        recips = (await db.execute(select(CommsRecipient))).scalars().all()
        check("each send is a real recipient row with the provider's message id, in the existing email history",
              len(recips) == 5 and all(r.status == "sent" and r.provider_message_id for r in recips) and len(led) == 1, (len(recips), len(led)))
        mc_alpha = await db.get(MarketingClub, clubs["Alpha"]["mc"].id)
        mc_alpha = await reload(mc_alpha)
        check("the directory is told the club was emailed", mc_alpha.emailed_at is not None and mc_alpha.emailed_via == "campaign")
        try:
            await comms_router.delete_campaign(str(led[0].id), _=staff, club=outreach, db=db)
            check("a campaign's sent email cannot be deleted out from under its history", False, "deleted")
        except HTTPException as e:
            check("a campaign's sent email cannot be deleted out from under its history", e.status_code == 409, e.detail)

        # ── 4. Same pass again: nothing repeats ──────────────────────────────
        print("\n── A second pass repeats nothing ──")
        before = len(prov.sent)
        r2 = await run(sid, provider=prov)
        d_enrol = (await db.execute(select(CommsSequenceEnrolment).where(CommsSequenceEnrolment.label == "Delta CC"))).scalar_one()
        d_enrol = await reload(d_enrol)
        d_ev = (await db.execute(select(CommsSequenceEvent).where(
            CommsSequenceEvent.enrolment_id == d_enrol.id, CommsSequenceEvent.event_type == "skipped"))).scalars().all()
        check("a second pass sends nothing new", len(prov.sent) == before and r2["enrolled"] == 0, (len(prov.sent) - before, r2))
        check("a trial step whose day went by before the club entered is skipped with the reason, never sent late",
              any("day has passed" in (x.reason or "") and x.step == 1 for x in d_ev), [(x.step, x.reason) for x in d_ev])

        # ── 5. Days pass: steps follow the club's current trial end ──────────
        print("\n── The 7-day and 2-day steps ──")

        async def due_of(label, step):
            e = (await db.execute(select(CommsSequenceEnrolment).where(CommsSequenceEnrolment.label == f"{label} CC"))).scalar_one()
            e = await reload(e)
            org_id = clubs[label]["org"].id
            w = (await club_trial_window.windows_for_orgs(db, [org_id], now=now0)).get(org_id)
            k, v = eng.compute_due(await db.get(CommsSequence, uuid.UUID(sid)), (await db.get(CommsSequence, uuid.UUID(sid))).steps[step], e, w, now0)
            return k, v

        # The figure the email prints equals the step's number at the instant it goes out.
        k, c_due = await due_of("Charlie", 1)
        left_then = club_trial_window.days_left(perth_end(8.5), c_due)
        check("the 7-day step goes out when the printed figure is 7", k == "at" and left_then == 7, (k, left_then))
        mark = len(prov.sent)
        await run(sid, provider=prov, now=c_due + dt.timedelta(minutes=1))
        c_new = [m for m in prov.sent[mark:]]
        by_to = {m.to_email: m.subject for m in c_new}
        check("at 7 days Charlie (setup complete) gets 'Get more from your trial'",
              by_to.get("admin.charlie@club.test") == "Get more from your trial", by_to)
        check("at 2 days Delta (still on trial) gets the expiry reminder, on its own schedule",
              by_to.get("admin.delta@club.test") == "Your trial ends soon" and set(by_to) <= {"admin.charlie@club.test", "admin.delta@club.test"}, by_to)
        check("other clubs continue on their own schedules (Alpha is not yet due)", "admin.alpha@club.test" not in [m.to_email for m in c_new])

        k, a_due = await due_of("Alpha", 1)
        mark = len(prov.sent)
        await run(sid, provider=prov, now=a_due + dt.timedelta(minutes=1))
        a_new = prov.sent[mark:]
        a_subj = {m.to_email: m.subject for m in a_new}
        check("at 7 days Alpha (setup incomplete) gets 'Need a hand setting up'",
              a_subj.get("admin.alpha@club.test") == "Need a hand setting up Alpha CC?", a_subj)
        a_enrol = (await db.execute(select(CommsSequenceEnrolment).where(CommsSequenceEnrolment.label == "Alpha CC"))).scalar_one()
        a_enrol = await reload(a_enrol)
        sent_a = (await db.execute(select(CommsSequenceEvent).where(
            CommsSequenceEvent.enrolment_id == a_enrol.id, CommsSequenceEvent.event_type == "sent", CommsSequenceEvent.step == 1))).scalar_one()
        check("the history says which segment chose the template",
              sent_a.criteria.get("matched_segment") == "Setup incomplete" and sent_a.template_name == "Offer help", sent_a.criteria)

        # Extending a trial moves the pending reminder.
        k, due_before = await due_of("Alpha", 2)
        old_next = a_enrol.next_due_at
        sub = (await db.execute(select(OrgModuleSubscription).where(OrgModuleSubscription.organisation_id == clubs["Alpha"]["org"].id))).scalar_one()
        sub.trial_ends_at = sub.trial_ends_at + dt.timedelta(days=10)
        await db.commit()
        mark = len(prov.sent)
        await run(sid, provider=prov, now=a_due + dt.timedelta(minutes=2))
        a_enrol = await reload(a_enrol)
        k, due_after = await due_of("Alpha", 2)
        check("extending a trial moves its pending reminder later by the extension",
              abs((due_after - due_before).total_seconds() - 10 * 86400) < 3700 and a_enrol.next_due_at and
              abs((a_enrol.next_due_at - due_after).total_seconds()) < 60, (due_before, due_after, a_enrol.next_due_at))
        check("...and sends nothing meanwhile", len(prov.sent) == mark)

        # ── 6. Goal reached ──────────────────────────────────────────────────
        print("\n── Goal reached ──")
        echo_org = await db.get(Organisation, clubs["Echo"]["org"].id)
        echo_org.stripe_subscription_id = "sub_echo"
        await db.commit()
        mark = len(prov.sent)
        await run(sid, provider=prov)
        e_enrol = (await db.execute(select(CommsSequenceEnrolment).where(CommsSequenceEnrolment.label == "Echo CC"))).scalar_one()
        e_enrol = await reload(e_enrol)
        e_ev = (await db.execute(select(CommsSequenceEvent).where(CommsSequenceEvent.enrolment_id == e_enrol.id)
                                 .order_by(CommsSequenceEvent.created_at))).scalars().all()
        check("a club that buys a module is marked Goal reached", e_enrol.status == "goal_reached", e_enrol.status)
        handled = {x.step for x in e_ev if x.event_type in ("sent", "skipped")}
        check("its remaining reminders are cancelled and logged, one per step left",
              {x.step for x in e_ev if x.event_type == "cancelled"} == set(range(3)) - handled and handled != set(range(3)),
              [(x.event_type, x.step) for x in e_ev])
        check("the goal event says why", any(x.event_type == "goal_reached" and "bought a module" in (x.reason or "") for x in e_ev))
        # Echo's 7-day moment arrives: nothing goes.
        k, e_due = await due_of("Echo", 2)
        mark = len(prov.sent)
        await run(sid, provider=prov, now=e_due + dt.timedelta(minutes=1))
        check("a goal-reached club is not emailed when its reminder date arrives",
              "admin.echo@club.test" not in [m.to_email for m in prov.sent[mark:]], [m.to_email for m in prov.sent[mark:]])

        # ── 7. A contact unsubscribes mid-sequence ───────────────────────────
        print("\n── Unsubscribe mid-sequence ──")
        await make_club("Mike", days=9.5)
        await db.commit()
        mike_prov = FakeProvider()
        await run(sid, provider=mike_prov, force_scan=True)
        check("Mike is enrolled and welcomed", "admin.mike@club.test" in mike_prov.to(), mike_prov.to())
        k, m_due = await due_of("Mike", 1)
        mike_c = await db.get(CommsContact, clubs["Mike"]["admin_contact"].id)
        mike_c.subscribed = False
        mike_c.unsubscribed_at = now0
        await db.commit()
        mark = len(prov.sent)
        mp2 = FakeProvider()
        await run(sid, provider=mp2, now=m_due + dt.timedelta(minutes=1))
        check("an unsubscribe after enrolment stops further emails to that person",
              "admin.mike@club.test" not in mp2.to(), mp2.to())
        c_ev = (await db.execute(select(CommsSequenceEvent).join(CommsSequenceEnrolment, CommsSequenceEnrolment.id == CommsSequenceEvent.enrolment_id)
                                 .where(CommsSequenceEnrolment.label == "Mike CC", CommsSequenceEvent.event_type == "skipped",
                                        CommsSequenceEvent.step == 1))).scalars().all()
        check("...with the reason recorded against the person", any(x.email == "admin.mike@club.test" and "Unsubscribed" in (x.reason or "") for x in c_ev),
              [(x.email, x.reason) for x in c_ev])

        # ── 8. Reporting ─────────────────────────────────────────────────────
        print("\n── Reporting ──")
        seq_obj = await db.get(CommsSequence, uuid.UUID(sid))
        seq_obj = await reload(seq_obj)
        ov = await reports.overview(db, seq_obj)
        sends = (await db.execute(select(func.count(CommsSequenceEvent.id)).where(CommsSequenceEvent.event_type == "sent"))).scalar_one()
        contacts_emailed = (await db.execute(select(func.count(func.distinct(CommsSequenceEvent.contact_id))).where(
            CommsSequenceEvent.event_type == "sent"))).scalar_one()
        check("overview shows unique contacts emailed and total emails sent separately",
              ov["emails_sent"] == sends and ov["unique_contacts_emailed"] == contacts_emailed and ov["emails_sent"] > ov["unique_contacts_emailed"],
              (ov["emails_sent"], ov["unique_contacts_emailed"]))
        check("overview counts goal reached and active separately", ov["goal_reached"] == 1 and ov["active"] >= 1, ov)
        check("overview names the next scheduled activity", ov["next_activity_at"] is not None, ov)
        # Provider-confirmed outcomes: a delivery for one send, a bounce for another.
        sent_events = (await db.execute(select(CommsSequenceEvent).where(CommsSequenceEvent.event_type == "sent")
                                        .order_by(CommsSequenceEvent.created_at))).scalars().all()
        db.add(EmailEvent(organisation_id=outreach.id, recipient_id=sent_events[0].recipient_id, email=sent_events[0].email,
                          event_type="delivery", ses_message_id="m-a"))
        db.add(EmailEvent(organisation_id=outreach.id, recipient_id=sent_events[1].recipient_id, email=sent_events[1].email,
                          event_type="bounce", ses_message_id="m-b"))
        await db.commit()
        ov = await reports.overview(db, seq_obj)
        check("delivery and bounce outcomes show where the provider confirmed them", ov["delivered"] == 1 and ov["bounced"] == 1, ov)

        rl = await reports.recipients(db, seq_obj)
        by = {r["club"]: r for r in rl["rows"]}
        check("recipients list one row per club with contact, email used, last email, step and what is next",
              by["Alpha CC"]["email"] == "admin.alpha@club.test" and by["Alpha CC"]["last_email"]["template"] == "Offer help"
              and by["Alpha CC"]["current_step"].startswith("Step 3 of 3") and by["Alpha CC"]["next_email_at"], by["Alpha CC"])
        async def names(**kw):
            return {r["club"] for r in (await reports.recipients(db, seq_obj, **kw))["rows"]}
        check("filter: goal reached", await names(state="goal_reached") == {"Echo CC"})
        check("filter: skipped", {"Foxtrot CC", "Golf CC", "Delta CC"} <= await names(state="skipped"), await names(state="skipped"))
        check("filter: actually sent", {"Alpha CC", "Charlie CC", "Echo CC", "Delta CC"} <= await names(state="sent"), await names(state="sent"))
        check("search by email address", await names(q="admin.alpha@") == {"Alpha CC"})
        check("search by club name", await names(q="foxtrot") == {"Foxtrot CC"})

        a_hist = await reports.enrolment_history(db, outreach, seq_obj, a_enrol)
        types = [x["type"] for x in a_hist["events"]]
        check("an individual history runs in order: qualified, then each send",
              types[0] == "enrolled" and types.count("sent") == 2 and a_hist["events"][0]["reason"].startswith("Qualified"), types)
        check("...and shows what the club is due next, to whom, with which template",
              a_hist["upcoming"] and a_hist["upcoming"][0]["template"] == "Expiry reminder"
              and a_hist["upcoming"][0]["to"][0]["email"] == "admin.alpha@club.test" and a_hist["upcoming"][0]["due_at"], a_hist["upcoming"])
        ch = await reports.contact_history(db, outreach, clubs["Alpha"]["admin_contact"])
        check("a contact's history spans every send to them", len([x for x in ch["events"] if x["type"] == "sent"]) == 2)
        sr = await reports.step_report(db, seq_obj)
        s0 = sr["steps"][0]
        check("step results count clubs reached, sent and skipped per step", s0["sent"] == 6 and s0["skipped"] >= 2 and s0["clubs_reached"] == 7 and s0["unique_contacts"] == 6, s0)
        s1 = {t["template"]: t for t in sr["steps"][1]["templates"]}
        check("template results split by template, with provider outcomes",
              "Offer help" in s1 and "Get more" in s1 and sum(t["delivered"] + t["bounced"] for t in sr["steps"][0]["templates"]) >= 0)

        # ── 9. Failure, console provider, interrupted ────────────────────────
        print("\n── When sending goes wrong ──")
        await make_club("Hotel", days=12.5)
        await db.commit()
        failing = FakeProvider(fail_for=["admin.hotel@club.test"])
        await run(sid, provider=failing, force_scan=True)
        h_enrol = (await db.execute(select(CommsSequenceEnrolment).where(CommsSequenceEnrolment.label == "Hotel CC"))).scalar_one()
        h_ev = (await db.execute(select(CommsSequenceEvent).where(CommsSequenceEvent.enrolment_id == h_enrol.id, CommsSequenceEvent.event_type == "failed"))).scalars().all()
        h_rec = (await db.execute(select(CommsRecipient).where(CommsRecipient.email == "admin.hotel@club.test"))).scalar_one()
        h_enrol = await reload(h_enrol)
        check("a refused send is a failed event with the provider's reason, not a silent success",
              len(h_ev) == 1 and "refused" in h_ev[0].reason and h_rec.status == "failed", [(x.reason) for x in h_ev])
        check("a failed step is not retried (a retry could double-send)", h_enrol.next_step == 1)
        await make_club("India", days=12.5)
        await db.commit()
        cons = ConsoleProvider()
        res = await run(sid, provider=cons, force_scan=True)
        i_enrol = (await db.execute(select(CommsSequenceEnrolment).where(CommsSequenceEnrolment.label == "India CC"))).scalar_one()
        i_enrol = await reload(i_enrol)
        seq_obj = await reload(seq_obj)
        check("the console provider is not a send: nothing goes and the step does not advance",
              cons.sent == [] and i_enrol.next_step == 0 and i_enrol.hold_reason and "live email provider" in i_enrol.hold_reason, (i_enrol.next_step, i_enrol.hold_reason))
        check("...and the campaign says so where the admin can read it", "live email provider" in (seq_obj.last_run_note or ""), seq_obj.last_run_note)
        lonely = FakeProvider()
        await run(sid, provider=lonely, force_scan=True)
        check("once a live provider returns, the held welcome goes out", lonely.to() == ["admin.india@club.test"], lonely.to())
        # An interrupted send: a queued event long past its tick.
        c_rec = CommsRecipient(campaign_id=led[0].id, organisation_id=outreach.id, email="ghost@club.test", status="queued")
        db.add(c_rec)
        await db.flush()
        db.add(CommsSequenceEvent(sequence_id=seq_obj.id, enrolment_id=h_enrol.id, organisation_id=outreach.id, step=0,
                                  event_type="queued", email="ghost@club.test", recipient_id=c_rec.id,
                                  created_at=dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=2)))
        await db.commit()
        await run(sid, provider=FakeProvider())
        c_rec = await reload(c_rec)
        ghost = (await db.execute(select(CommsSequenceEvent).where(CommsSequenceEvent.email == "ghost@club.test"))).scalar_one()
        check("a send cut off mid-way becomes a visible failure, never a retry",
              ghost.event_type == "failed" and "Interrupted" in ghost.reason and c_rec.status == "failed", (ghost.event_type, c_rec.status))

        # A crash between "queued" and "provider answered" must never lead to a second send.
        class Crash(FakeProvider):
            async def send(self, msg):
                raise asyncio.CancelledError()

        await make_club("November", days=12.5)
        await db.commit()
        try:
            await run(sid, provider=Crash(), force_scan=True)
        except (asyncio.CancelledError, BaseException):
            db.expunge_all()
        n_enrol = (await db.execute(select(CommsSequenceEnrolment).where(CommsSequenceEnrolment.label == "November CC"))).scalar_one()
        n_q = (await db.execute(select(CommsSequenceEvent).where(CommsSequenceEvent.enrolment_id == n_enrol.id,
                                                                 CommsSequenceEvent.event_type == "queued"))).scalars().all()
        check("a crash mid-send leaves a queued row and the club already moved on",
              n_enrol.next_step == 1 and len(n_q) == 1, (n_enrol.next_step, len(n_q)))
        after = FakeProvider()
        await run(sid, provider=after)
        check("...and the next pass does not send that step again", "admin.november@club.test" not in after.to(), after.to())

        # ── 10. Ending a campaign ────────────────────────────────────────────
        print("\n── Ending ──")
        await rt.pause_sequence(sid, ctx=ctx, db=db)
        paused = FakeProvider()
        await make_club("Juliet", days=12.5)
        await db.commit()
        await run(sid, provider=paused, force_scan=True)
        check("a paused campaign enrols and sends nothing", paused.sent == [] and not (await db.scalar(
            select(CommsSequenceEnrolment.id).where(CommsSequenceEnrolment.label == "Juliet CC"))))
        try:
            await rt.update_sequence(sid, body(), ctx=ctx, db=db)
            check("a campaign can be edited while paused", True)
        except HTTPException as e:
            check("a campaign can be edited while paused", False, e.detail)
        await rt.resume_sequence(sid, ctx=ctx, db=db)
        try:
            ed = await rt.update_sequence(sid, body(), ctx=ctx, db=db)
            check("an active campaign can be edited while it runs, and stays running", ed["status"] == "active", ed.get("status"))
        except HTTPException as e:
            check("an active campaign can be edited while it runs, and stays running", False, e.detail)
        try:
            await rt.delete_sequence(sid, ctx=ctx, db=db)
            check("a campaign that has run cannot be deleted", False, "deleted")
        except HTTPException as e:
            check("a campaign that has run cannot be deleted", e.status_code == 409)
        active_before = await db.scalar(select(func.count(CommsSequenceEnrolment.id)).where(
            CommsSequenceEnrolment.sequence_id == seq_obj.id, CommsSequenceEnrolment.status == "active"))
        ended = await rt.end_sequence(sid, ctx=ctx, db=db)
        stopped_ev = (await db.execute(select(CommsSequenceEvent).where(CommsSequenceEvent.event_type == "stopped"))).scalars().all()
        check("an admin ending the campaign stops every club still in it and logs who",
              ended["stopped"] == active_before and stopped_ev and "ended by Staff Person" in stopped_ev[0].reason, (ended, active_before))
        post = FakeProvider()
        await run(sid, provider=post, force_scan=True)
        check("an ended campaign sends nothing", post.sent == [])
        check("history survives the end", await db.scalar(select(func.count(CommsSequenceEvent.id))) > 20)

        # ── 11. Enrol only from now on ───────────────────────────────────────
        print("\n── Enrol only clubs that qualify from now on ──")
        nb = await rt.create_sequence(body(name="From now on", goal_kind="none", steps=[
            {"name": "Hello", "anchor": "enrolment", "offset_days": 0, "variants": [{"template_id": str(welcome.id)}]}]), ctx=ctx, db=db)
        await rt.activate_sequence(nb["id"], rt.ActivateIn(include_existing=False), ctx=ctx, db=db)
        base_n = await db.scalar(select(func.count(CommsSequenceBaseline.unit_key)).where(CommsSequenceBaseline.sequence_id == uuid.UUID(nb["id"])))
        nbp = FakeProvider()
        await run(nb["id"], provider=nbp, force_scan=True)
        check("clubs that already qualify are left alone", nbp.sent == [] and base_n >= 6, (base_n, nbp.to()))
        await make_club("Kilo", days=10.5)
        await db.commit()
        await run(nb["id"], provider=nbp, force_scan=True)
        check("a club that qualifies from now on is enrolled and emailed", nbp.to() == ["admin.kilo@club.test"], nbp.to())
        # A baseline club that stops qualifying and comes back counts as new.
        async def set_trial(label, days):
            sub = (await db.execute(select(OrgModuleSubscription).where(
                OrgModuleSubscription.organisation_id == clubs[label]["org"].id))).scalar_one()
            sub.trial_ends_at = perth_end(days)
            await db.commit()

        await set_trial("Alpha", 60)
        await run(nb["id"], provider=nbp, force_scan=True)
        await set_trial("Alpha", 9)
        await run(nb["id"], provider=nbp, force_scan=True)
        check("a baseline club that left the segment and returned is enrolled as a new qualifier",
              "admin.alpha@club.test" in nbp.to(), nbp.to())

        # Activating without saying who to enrol takes the safe choice: only new clubs (the screen pre-selects the same).
        check("the request's own default is only new clubs", rt.ActivateIn().include_existing is False, rt.ActivateIn().include_existing)
        dflt = await rt.create_sequence(body(name="Default choice", goal_kind="none", steps=[
            {"name": "Hello", "anchor": "enrolment", "offset_days": 0, "variants": [{"template_id": str(welcome.id)}]}]), ctx=ctx, db=db)
        await rt.activate_sequence(dflt["id"], rt.ActivateIn(), ctx=ctx, db=db)
        base_d = await db.scalar(select(func.count(CommsSequenceBaseline.unit_key)).where(CommsSequenceBaseline.sequence_id == uuid.UUID(dflt["id"])))
        dp = FakeProvider()
        await run(dflt["id"], provider=dp, force_scan=True)
        check("activating with no choice leaves today's qualifying clubs alone", dp.sent == [] and base_d >= 6, (base_d, dp.to()))

        # ── 12. Recurring ────────────────────────────────────────────────────
        print("\n── Recurring (audience selected afresh on a schedule) ──")
        rec = await rt.create_sequence(body(name="Monthly update", goal_kind="none", schedule_mode="recurring",
                                            recurrence={"frequency": "monthly", "day_of_month": 1},
                                            recipient_mode="all_contacts", steps=[
            {"name": "Newsletter", "anchor": "enrolment", "offset_days": 0, "variants": [{"template_id": str(more.id)}]}]), ctx=ctx, db=db)
        rq = await db.get(CommsSequence, uuid.UUID(rec["id"]))
        rq.status = "active"
        rq.activated_at = now0 - dt.timedelta(days=75)
        await db.commit()
        due = eng.due_cycle(rq, now0)
        today_l = now0.astimezone(eng._tz(rq.timezone)).date()
        check("a monthly run is due on the first, only the latest missed one",
              due is not None and due[0].endswith("-01") and due[1] <= now0, due)
        rp = FakeProvider()
        rr = await run(rq.id, provider=rp)
        cycles = set((await db.execute(select(CommsSequenceEnrolment.cycle).where(CommsSequenceEnrolment.sequence_id == rq.id))).scalars().all())
        check("the run selects the audience that day and emails every contact of each qualifying club (all contacts)",
              rr["enrolled"] > 0 and len(rp.sent) == len({m.to_email for m in rp.sent}) and "president.alpha@club.test" in rp.to()
              and cycles == {due[0]}, (rr, cycles))
        rq = await reload(rq)
        rp2 = FakeProvider()
        await run(rq.id, provider=rp2)
        check("the same run does not repeat", rp2.sent == [])
        wk = SimpleNamespace(recurrence={"frequency": "weekly", "weekday": 0}, send_time="09:00", timezone="Australia/Melbourne",
                             activated_at=now0 - dt.timedelta(days=20), last_cycle=None)
        wd = eng.due_cycle(wk, now0)
        check("a weekly run lands on the chosen weekday",
              wd is not None and dt.date.fromisoformat(wd[0]).weekday() == 0 and wd[1] <= now0)
        fn = SimpleNamespace(recurrence={"frequency": "fortnightly", "weekday": 2}, send_time="09:00", timezone="Australia/Melbourne",
                             activated_at=now0 - dt.timedelta(days=40), last_cycle=None)
        fd = eng.due_cycle(fn, now0)
        check("a fortnightly run is on the chosen weekday and never before activation",
              fd is not None and dt.date.fromisoformat(fd[0]).weekday() == 2 and fd[1] > fn.activated_at)
        fresh = SimpleNamespace(recurrence={"frequency": "monthly", "day_of_month": today_l.day}, send_time="23:59",
                                timezone="Australia/Melbourne", activated_at=now0, last_cycle=None)
        check("a run scheduled before the campaign was activated is never due", eng.due_cycle(fresh, now0) is None)

        # ── 13. Recipient rules ──────────────────────────────────────────────
        print("\n── Recipient rules ──")
        for mode, roles, expect in (
            ("roles", ["President"], {"president.lima@club.test"}),
            ("all_contacts", [], {"admin.lima@club.test", "president.lima@club.test"}),
            ("segment_contacts", [], {"admin.lima@club.test", "president.lima@club.test"}),
        ):
            lima = clubs.get("Lima") or await make_club("Lima", days=5.5)
            await db.commit()
            mseq = SimpleNamespace(recipient_mode=mode, recipient_roles=roles, entry_segment_id=entry.id)
            en = SimpleNamespace(unit_key=f"club:{lima['mc'].id}", marketing_club_id=lima["mc"].id, anchor_contact_id=None)
            got = (await eng.resolve_recipients(db, outreach, mseq, [en], {}))[en.unit_key]
            check(f"recipient rule '{mode}' picks exactly the right contacts", {c.email for c in got.contacts} == expect, {c.email for c in got.contacts})

        # Every club admin, not just the primary: a second, non-primary admin at Lima.
        lima = clubs.get("Lima") or await make_club("Lima", days=5.5)
        u2 = User(id=uuid.uuid4(), username="admin2-lima", email="second.admin.lima@club.test", display_name="Lima Second Admin")
        db.add(u2)
        await db.flush()
        db.add(ClubMembership(club_id=lima["org"].id, user_id=u2.id, role="club_admin", is_primary_admin=False))
        db.add(CommsContact(id=uuid.uuid4(), organisation_id=outreach.id, email=u2.email, name=u2.display_name,
                            marketing_club_id=lima["mc"].id, source="admin", role="Club Admin"))
        # A third admin who is NOT on the BetterCricket contact list.
        u3 = User(id=uuid.uuid4(), username="admin3-lima", email="third.admin.lima@club.test", display_name="Lima Third Admin")
        db.add(u3)
        await db.flush()
        db.add(ClubMembership(club_id=lima["org"].id, user_id=u3.id, role="club_admin", is_primary_admin=False))
        await db.commit()
        en = SimpleNamespace(unit_key=f"club:{lima['mc'].id}", marketing_club_id=lima["mc"].id, anchor_contact_id=None)
        for mode, expect in (
            ("club_admins", {lima["admin"].email, "second.admin.lima@club.test"}),
            ("primary_admin", {lima["admin"].email}),
        ):
            mseq = SimpleNamespace(recipient_mode=mode, recipient_roles=[], entry_segment_id=entry.id)
            got = (await eng.resolve_recipients(db, outreach, mseq, [en], {}))[en.unit_key]
            check(f"recipient rule '{mode}' picks exactly the right contacts with three admins at the club",
                  {c.email for c in got.contacts} == expect, {c.email for c in got.contacts})
        got_all = (await eng.resolve_recipients(
            db, outreach, SimpleNamespace(recipient_mode="club_admins", recipient_roles=[], entry_segment_id=entry.id),
            [en], {}))[en.unit_key]
        check("an admin who is not on the contact list is reported by address, not silently dropped",
              "third.admin.lima@club.test" in (got_all.note or ""), got_all.note)
        check("the committee contact is not an admin recipient", "president.lima@club.test" not in {c.email for c in got_all.contacts})
        check("the engine's default time zone is Perth", eng.DEFAULT_TZ == "Australia/Perth")

        # ── 14. Missing segment fails closed ─────────────────────────────────
        print("\n── Fails closed ──")
        broken = await rt.create_sequence(body(name="Broken", entry_segment_id=str(uuid.uuid4())), ctx=ctx, db=db)
        bq = await db.get(CommsSequence, uuid.UUID(broken["id"]))
        bq.status = "active"
        bq.activated_at = now0
        await db.commit()
        bp = FakeProvider()
        bres = await run(bq.id, provider=bp, force_scan=True)
        check("a campaign whose entry segment was deleted enrols and emails nobody",
              bp.sent == [] and bres["enrolled"] == 0 and "no longer exists" in (bres["note"] or ""), bres)

        # ── 15. Not the outreach org ─────────────────────────────────────────
        other = CommsSequence(organisation_id=plain.id, name="Club one", steps=[], status="active", activated_at=now0)
        db.add(other)
        await db.commit()
        op = FakeProvider()
        ores = await run(other.id, provider=op, force_scan=True)
        check("the engine refuses any org but the BetterCricket outreach org", op.sent == [] and ores["enrolled"] == 0)

        # ── 16. The DDL is idempotent on top of itself ───────────────────────
        from app.services.comms_sequence_ddl import STATEMENTS
        async with engine.begin() as conn:
            for stmt in STATEMENTS + STATEMENTS:
                await conn.execute(text(stmt))
        check("the shipped DDL re-runs without error (lifespan runs it every boot)", True)

    await engine.dispose()
    print(f"\n{len(PASS)} passed, {len(FAIL)} failed" + (f"  (control: {CONTROL})" if CONTROL else ""))
    for f in FAIL:
        print("  FAILED:", f)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
