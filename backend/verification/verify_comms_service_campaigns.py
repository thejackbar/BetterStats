"""Campaigns: Marketing and Service types, the recipient fallback, the Log note, the cannot-be-emailed report, and the
trial registration choice for an address that unsubscribed from marketing.

Asked for: a Marketing campaign never writes to an unsubscribed person, but when the person it chose (the Primary Club
Admin) has unsubscribed it goes to the club's other Club Admins, then to the club's other contacts, and the Log says
why. A Service campaign (no promotion) still reaches someone who unsubscribed from marketing, and stops for a bounce,
a complaint, an exclusion or a suppressed address. A person who registers for a trial with an unsubscribed address is
offered one optional tick; unticked tags them so a Service campaign can pick that one person only.

Drives the shipped engine, report, route and service bodies against a real Postgres with a provider that records every
message. Time is passed in as the engine's ``now``.

    python -m verification.verify_comms_service_campaigns
    VERIFY_CONTROL=no_service_gate python -m verification.verify_comms_service_campaigns   # every campaign Marketing: must FAIL
    VERIFY_CONTROL=no_fallback     python -m verification.verify_comms_service_campaigns   # no fallback: must FAIL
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
    Base, ClubMembership, CommsContact, CommsSegment, CommsSequenceEvent, CommsTemplate, EmailSuppression,
    MarketingClub, MarketingClubContact, Organisation, OrgModuleSubscription, User,
)
from app.routers import comms_sequences as rt  # noqa: E402
from app.services import club_trial_window  # noqa: E402
from app.services import comms_sequence_reports as reports  # noqa: E402
from app.services import comms_sequences as eng  # noqa: E402
from app.services import trial_marketing_optin as optin  # noqa: E402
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
        return SimpleNamespace(ok=True, message_id=f"msg-{len(self.sent)}", error=None)

    def to(self, subject_has):
        return sorted(m.to_email for m in self.sent if subject_has in (m.subject or ""))


class _NoTask:
    def add_done_callback(self, *_):
        pass


if CONTROL == "no_service_gate":
    eng.is_service = lambda seq: False
if CONTROL == "no_fallback":
    async def _none(*a, **k):
        return None
    eng._fallback_recipients = _none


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

        contacts: dict = {}

        async def club(label, *, admins=("primary", "second"), president=True, unsub=(), bounced=(), tagged=(), accounts=True):
            """A club on trial. ``admins`` have an account AND a contact; the named ones are unsubscribed / bounced / tagged."""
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

            def contact(tag, email, name, role, source):
                c = CommsContact(id=uuid.uuid4(), organisation_id=outreach.id, email=email, name=name,
                                 marketing_club_id=mc.id, source=source, role=role,
                                 subscribed=tag not in unsub and tag not in bounced, bounced=tag in bounced,
                                 tags=["trial_service_only"] if tag in tagged else [])
                db.add(c)
                contacts[(label, tag)] = c

            for tag in admins:
                u = User(id=uuid.uuid4(), username=f"{tag}-{label}", email=f"{tag}.{label.lower()}@club.test", display_name=f"{label} {tag}")
                db.add(u)
                await db.flush()
                if accounts:
                    db.add(ClubMembership(club_id=org.id, user_id=u.id, role="club_admin", is_primary_admin=(tag == "primary")))
                contact(tag, u.email, u.display_name, "Club Admin", "admin")
            if president:
                contact("president", f"president.{label.lower()}@club.test", f"{label} President", "President", "api")
            await db.flush()

        await club("Alpha", unsub=("primary",))                                    # primary out, second admin fine
        await club("Bravo", unsub=("primary", "second"))                           # both admins out, president fine
        await club("Charlie", admins=("primary",), president=False, unsub=("primary",))   # the only contact, out
        await club("Delta", unsub=("primary", "second", "president"))              # everyone out
        await club("Echo", unsub=("primary",), tagged=("primary",))                # declined opt-in: tagged; colleagues fine
        await club("Foxtrot", admins=(), unsub=(), accounts=False)                 # no Club Admin at all, only a President
        await club("Golf", admins=("primary",), president=False, unsub=(), bounced=("primary",))  # only contact has bounced
        await club("Hotel", unsub=())                                              # everyone fine (control club)
        await db.commit()

        everyone = CommsSegment(id=uuid.uuid4(), organisation_id=outreach.id, name="All trials",
                                definition={"match": "all", "rules": [{"field": "trial_days_left", "op": "gte", "value": 0}]})
        svc_seg = CommsSegment(id=uuid.uuid4(), organisation_id=outreach.id, name="Service only",
                               definition={"match": "all", "rules": [{"field": "tag", "op": "is", "value": "trial_service_only"},
                                                                     {"field": "trial_days_left", "op": "gte", "value": 0}]})
        db.add_all([everyone, svc_seg])
        tpls = {}
        for k in ("Market", "Help"):
            t = CommsTemplate(id=uuid.uuid4(), organisation_id=outreach.id, name=k, subject=f"Email {k}", html=f"<p>{k}</p>")
            db.add(t)
            tpls[k] = t
        await db.commit()

        def step(tpl):
            return {"name": tpl, "anchor": "enrolment", "offset_days": 0, "variants": [{"template_id": str(tpls[tpl].id)}]}

        print("\n── Campaign type ──")
        mk = await rt.create_sequence(rt.SequenceIn(name="Trial Nurturing", goal_kind="none", entry_segment_id=str(everyone.id),
                                                    recipient_mode="primary_admin", steps=[step("Market")]), ctx=ctx, db=db)
        check("a new campaign is Marketing unless Service is chosen", mk["category"] == "marketing", mk.get("category"))
        sv = await rt.create_sequence(rt.SequenceIn(name="Service Only", category="service", goal_kind="none",
                                                    entry_segment_id=str(svc_seg.id), recipient_mode="segment_contacts",
                                                    steps=[step("Help")]), ctx=ctx, db=db)
        check("choosing Service is stored", sv["category"] == "service", sv.get("category"))
        try:
            await rt.create_sequence(rt.SequenceIn(name="Odd", category="spam", goal_kind="none"), ctx=ctx, db=db)
            check("an unknown type is refused", False, "accepted")
        except HTTPException as e:
            check("an unknown type is refused", e.status_code == 422, e.detail)
        logged = (await db.execute(text("SELECT details FROM audit_logs WHERE action = 'comms_campaign_type_changed'"))).all()
        check("choosing Service is recorded in the audit log", len(logged) == 1 and logged[0][0]["to"] == "service", logged)
        saved = await rt.update_sequence(mk["id"], rt.SequenceIn(name="Trial Nurturing", goal_kind="none", entry_segment_id=str(everyone.id),
                                                                recipient_mode="primary_admin", steps=[step("Market")]), ctx=ctx, db=db)
        check("saving without a type leaves the type alone", saved["category"] == "marketing")
        dup = await rt.duplicate_sequence(sv["id"], ctx=ctx, db=db)
        check("a duplicate keeps the type", dup["category"] == "service", dup.get("category"))

        print("\n── Service gate: who is in the entry segment ──")
        seq_s = await db.get(eng.CommsSequence, uuid.UUID(sv["id"]))
        seq_m = await db.get(eng.CommsSequence, uuid.UUID(mk["id"]))
        su = await eng.segment_units(db, outreach, svc_seg.id, {"__service__": True}) or {}
        mu = await eng.segment_units(db, outreach, svc_seg.id, {}) or {}
        labels_s = sorted(u.label for u in su.values())
        check("a Service entry segment keeps the tagged person who unsubscribed from marketing",
              labels_s == ["Echo CC"], labels_s)
        check("the same segment read as Marketing has nobody in it", not mu, [u.label for u in mu.values()])

        print("\n── Marketing: fallback ──")
        await rt.activate_sequence(mk["id"], rt.ActivateIn(include_existing=True), ctx=ctx, db=db)
        await db.commit()
        prov = FakeProvider()
        await eng.run_sequence(uuid.UUID(mk["id"]), provider=prov)
        got = prov.to("Email Market")
        unsub_addrs = {c.email for c in contacts.values() if not c.subscribed}
        check("a Marketing campaign never emails an unsubscribed address", not (set(got) & unsub_addrs), sorted(set(got) & unsub_addrs))
        check("Alpha: the unsubscribed Primary Club Admin's club goes to its other Club Admin",
              "second.alpha@club.test" in got and "president.alpha@club.test" not in got and "primary.alpha@club.test" not in got, got)
        check("Bravo: both Club Admins unsubscribed, so it goes to the club's other contacts",
              "president.bravo@club.test" in got, got)
        check("Echo: the colleague who is still subscribed gets the Marketing email", "second.echo@club.test" in got and "president.echo@club.test" not in got, got)
        check("Foxtrot: a club with no Club Admin is NOT a fallback case, nothing goes", not [g for g in got if "foxtrot" in g], got)
        check("Hotel: a club where nothing is wrong still gets exactly its Primary Club Admin",
              [g for g in got if "hotel" in g] == ["primary.hotel@club.test"], got)
        check("Charlie, Delta and Golf have nobody who can be emailed, so nothing goes",
              not [g for g in got if any(k in g for k in ("charlie", "delta", "golf"))], got)

        print("\n── Marketing: the Log says why ──")
        lg = await reports.campaign_log(db, seq_m, limit=200)
        by = {(r["club"], r["email"], r["result"]): r for r in lg["rows"]}
        sent_alpha = by.get(("Alpha CC", "second.alpha@club.test", "sent"))
        check("the email sent instead carries the reason in the Log",
              bool(sent_alpha) and "The Primary Club Admin (primary.alpha@club.test) has unsubscribed, so this went to the club's other Club Admins." in (sent_alpha["reason"] or ""),
              sent_alpha and sent_alpha["reason"])
        sent_bravo = by.get(("Bravo CC", "president.bravo@club.test", "sent"))
        check("a fallback to other contacts says so", bool(sent_bravo) and "other contacts" in (sent_bravo["reason"] or ""), sent_bravo and sent_bravo["reason"])
        skipped = by.get(("Alpha CC", "primary.alpha@club.test", "skipped"))
        check("the unsubscribed person still has their Skipped / Unsubscribed row", bool(skipped) and skipped["reason"] == "Unsubscribed.", skipped)
        check("a normal send has no fallback note", (by.get(("Hotel CC", "primary.hotel@club.test", "sent")) or {}).get("reason") == "Sent.",
              (by.get(("Hotel CC", "primary.hotel@club.test", "sent")) or {}).get("reason"))
        check("the Log row carries the campaign type", sent_alpha and sent_alpha["campaign_type"] == "marketing")
        csv_text = await reports.campaign_log_csv(db, seq_m)
        check("the CSV has a Type column and the reason", "Type" in csv_text.splitlines()[0] and "has unsubscribed, so this went to" in csv_text)

        print("\n── Service: who is emailed ──")
        await rt.activate_sequence(sv["id"], rt.ActivateIn(include_existing=True), ctx=ctx, db=db)
        await db.commit()
        prov2 = FakeProvider()
        await eng.run_sequence(uuid.UUID(sv["id"]), provider=prov2)
        got2 = prov2.to("Email Help")
        check("the tagged person who unsubscribed from marketing gets the Service email", got2 == ["primary.echo@club.test"], got2)
        check("their colleagues, who did not decline, do not get the Service email", "second.echo@club.test" not in got2 and "president.echo@club.test" not in got2, got2)
        lg2 = await reports.campaign_log(db, seq_s, limit=50)
        check("Service rows are typed Service in the Log", lg2["rows"] and all(r["campaign_type"] == "service" for r in lg2["rows"]), lg2["rows"][:1])
        check("a Service email has no fallback note", all("unsubscribed, so this went" not in (r["reason"] or "") for r in lg2["rows"]))

        print("\n── Service still stops for an address that cannot be written to ──")
        c = contacts[("Echo", "primary")]
        for what, mutate, undo in (
                ("a bounce", lambda: setattr(c, "bounced", True), lambda: setattr(c, "bounced", False)),
                ("a complaint", lambda: setattr(c, "complained", True), lambda: setattr(c, "complained", False)),
                ("an exclusion", lambda: setattr(c, "excluded", True), lambda: setattr(c, "excluded", False))):
            mutate()
            await db.flush()
            units = await eng.segment_units(db, outreach, svc_seg.id, {"__service__": True}) or {}
            check(f"{what} keeps even a Service campaign away", not units, [u.label for u in units.values()])
            undo()
            await db.flush()
        db.add(EmailSuppression(email=c.email, reason="complaint"))
        await db.flush()
        units = await eng.segment_units(db, outreach, svc_seg.id, {"__service__": True}) or {}
        check("the global suppression list keeps even a Service campaign away", not units)
        await db.execute(text("DELETE FROM email_suppressions"))
        units = await eng.segment_units(db, outreach, svc_seg.id, {"__service__": True}) or {}
        check("with none of those, the same person is back in (the checks above can pass)", bool(units))
        await db.commit()

        print("\n── Cannot-be-emailed report ──")
        rep = await reports.unreachable(db, outreach, seq_m)
        by_club = {r["club"]: r for r in rep["rows"]}
        check("Charlie (the club's only contact has unsubscribed) is reported with that reason",
              by_club.get("Charlie CC", {}).get("reason_code") == "only_contact_unsubscribed", by_club.get("Charlie CC"))
        check("Delta (every contact unsubscribed) is reported as nobody reachable",
              by_club.get("Delta CC", {}).get("reason_code") == "nobody_reachable", by_club.get("Delta CC"))
        check("Golf (the only contact bounced) is reported as nobody reachable, not as unsubscribed",
              by_club.get("Golf CC", {}).get("reason_code") == "nobody_reachable", by_club.get("Golf CC"))
        check("a club that can be emailed is not listed", not {"Alpha CC", "Bravo CC", "Hotel CC", "Echo CC"} & set(by_club), sorted(by_club))
        check("each row names the people and why they cannot be emailed",
              by_club["Charlie CC"]["contacts"] and by_club["Charlie CC"]["contacts"][0]["why"] == "Unsubscribed.", by_club.get("Charlie CC"))
        rep_s = await reports.unreachable(db, outreach, seq_s)
        check("the Service campaign's report is about the Service gate", rep_s["service"] is True and rep_s["count"] == 0, rep_s)

        print("\n── Registration choice ──")
        await db.commit()
        e_primary = contacts[("Charlie", "primary")]
        check("a verified address that unsubscribed is offered the choice", await optin.is_marketing_unsubscribed(db, e_primary.email))
        check("a subscribed address is not", not await optin.is_marketing_unsubscribed(db, contacts[("Hotel", "primary")].email))
        check("a bounced address is not", not await optin.is_marketing_unsubscribed(db, contacts[("Golf", "primary")].email))
        check("an address unknown to us is not", not await optin.is_marketing_unsubscribed(db, "nobody@nowhere.test"))
        db.add(MarketingClubContact(id=uuid.uuid4(), marketing_club_id=e_primary.marketing_club_id, email=e_primary.email,
                                    subscribed=False, full_name="Charlie"))
        await db.flush()
        res = await optin.apply_choice(db, e_primary.email.upper(), True)
        await db.commit()
        db.expunge_all()
        re_c = await db.get(CommsContact, e_primary.id)
        check("ticking re-subscribes the contact", res["resubscribed"] and re_c.subscribed and re_c.unsubscribed_at is None, res)
        mirrored = (await db.execute(select(MarketingClubContact.subscribed).where(MarketingClubContact.email == e_primary.email))).scalar()
        check("the Directory copy is re-subscribed too", mirrored is True, mirrored)
        entry = (await db.execute(text("SELECT details FROM audit_logs WHERE action = 'comms.contact_resubscribed'"))).all()
        check("the re-subscribe is audit-logged with its source and time",
              len(entry) == 1 and entry[0][0]["source"] == "trial_registration" and entry[0][0]["at"], entry)
        d_primary = contacts[("Delta", "primary")]
        res2 = await optin.apply_choice(db, d_primary.email, None)
        await db.commit()
        db.expunge_all()
        d_c = await db.get(CommsContact, d_primary.id)
        check("leaving it unticked keeps them unsubscribed and tags the contact",
              res2["tagged"] and not d_c.subscribed and "trial_service_only" in (d_c.tags or []), (res2, d_c.tags))
        res3 = await optin.apply_choice(db, d_primary.email, None)
        await db.commit()
        db.expunge_all()
        d_c = await db.get(CommsContact, d_primary.id)
        check("answering twice does not double the tag", (d_c.tags or []).count("trial_service_only") == 1, d_c.tags)
        res4 = await optin.apply_choice(db, contacts[("Hotel", "primary")].email, False)
        check("a subscribed address is left completely alone", res4["matched"] == 0 and not res4["tagged"], res4)

    print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
