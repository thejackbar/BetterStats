"""BetterComms merge variables {{trial_signup_name}} and {{trial_signup_email}}: the person who signed the club up.

Asked for: two new merge variables a Super Admin can put in a template for a club, the first and last name and the
email address of the person who signed up for the trial. They describe the club, not the recipient, so an email to
the club's President still names the person who started the trial.

Drives the shipped service, the template editor's variable list, the preview/test-send resolver and the real campaign
send path against a real Postgres, with a provider that records the rendered message.

    python -m verification.verify_trial_signup_vars
    VERIFY_CONTROL=nosignup python -m verification.verify_trial_signup_vars    # variables not supplied: must FAIL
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
    Base, ClubMembership, CommsContact, CommsSegment, CommsTemplate, MarketingClub, MarketingClubContact,
    Organisation, OrgModuleSubscription, User,
)
from app.routers import comms as C  # noqa: E402
from app.routers import comms_sequences as rt  # noqa: E402
from app.services import club_trial_signup, club_trial_window  # noqa: E402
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


class _NoTask:
    def add_done_callback(self, *_):
        pass


if CONTROL == "nosignup":
    async def _none(session, club_ids):
        return {i: dict(club_trial_signup.BLANK_VARS) for i in club_ids if i}
    club_trial_signup.vars_by_club_ids = _none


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
        clubs = {}

        async def club(label, *, with_org=True, admins=(), self_serve=None):
            """admins: (first, last, display, email, primary, age_rank). self_serve: (full_name, email)."""
            org = None
            if with_org:
                org = Organisation(id=uuid.uuid4(), name=f"{label} CC", slug=f"{label.lower()}-cc")
                db.add(org)
                await db.flush()
            mc = MarketingClub(id=uuid.uuid4(), name=f"{label} CC", grassroots_guid=f"g-{label}",
                               existing_org_id=org.id if org else None, utm_code=f"{label.lower()}-cc", state="WA")
            db.add(mc)
            await db.flush()
            if org:
                end = dt.datetime.combine(now0.astimezone(club_trial_window.TRIAL_TZ).date() + dt.timedelta(days=10),
                                          dt.time(23, 0), tzinfo=club_trial_window.TRIAL_TZ).astimezone(dt.timezone.utc)
                db.add(OrgModuleSubscription(id=uuid.uuid4(), organisation_id=org.id, module_key="core", status="trial", trial_ends_at=end))
            for n, (first, last, display, email, primary, age) in enumerate(admins):
                u = User(id=uuid.uuid4(), username=f"{label}-{n}", email=email, display_name=display, first_name=first, last_name=last)
                db.add(u)
                await db.flush()
                db.add(ClubMembership(club_id=org.id, user_id=u.id, role="club_admin", is_primary_admin=primary,
                                      created_at=now0 - dt.timedelta(days=age)))
            if self_serve:
                db.add(MarketingClubContact(id=uuid.uuid4(), marketing_club_id=mc.id, full_name=self_serve[0], email=self_serve[1],
                                            source="self_serve_trial"))
            # The people an outreach campaign emails: a President (not the sign-up person) and the sign-up admin's contact.
            db.add(CommsContact(id=uuid.uuid4(), organisation_id=outreach.id, email=f"president.{label.lower()}@club.test",
                                name=f"{label} President", marketing_club_id=mc.id, source="api", role="President"))
            await db.flush()
            clubs[label] = mc

        await club("Selfserve", admins=[("Pat", "Other", "Pat Other", "pat.other@club.test", True, 5)],
                   self_serve=("Sam Rivers", "sam.rivers@club.test"))
        await club("Superadmin", admins=[("Jo", "Bloggs", "Jo B", "jo.bloggs@club.test", True, 3),
                                         ("Kim", "Second", "Kim Second", "kim.second@club.test", False, 9)])
        await club("Displayonly", admins=[(None, None, "Chris Mackinnon", "chris@club.test", True, 1)])
        await club("Noprimary", admins=[("Newer", "Admin", "Newer Admin", "newer@club.test", False, 1),
                                        ("Oldest", "Admin", "Oldest Admin", "oldest@club.test", False, 30)])
        await club("Noaccount", with_org=False)
        await club("Noname", admins=[(None, None, None, "only.email@club.test", True, 1)])
        await db.commit()

        print("\n── Who signed up ──")
        v = await club_trial_signup.vars_by_club_ids(db, [m.id for m in clubs.values()])
        g = lambda lab: (v[clubs[lab].id]["trial_signup_name"], v[clubs[lab].id]["trial_signup_email"])  # noqa: E731
        check("a self-serve club names the person who filled in the sign-up form, not another admin",
              g("Selfserve") == ("Sam Rivers", "sam.rivers@club.test"), g("Selfserve"))
        check("a club a super admin set up names its Primary Club Admin by first and last name",
              g("Superadmin") == ("Jo Bloggs", "jo.bloggs@club.test"), g("Superadmin"))
        check("an account with only a display name prints that name", g("Displayonly") == ("Chris Mackinnon", "chris@club.test"), g("Displayonly"))
        check("with nobody flagged primary, the longest-standing Club Admin is used", g("Noprimary") == ("Oldest Admin", "oldest@club.test"), g("Noprimary"))
        check("a club with no BetterCricket account resolves both to blank, not to a guess", g("Noaccount") == ("", ""), g("Noaccount"))
        check("an account with no name still prints its email and a blank name", g("Noname") == ("", "only.email@club.test"), g("Noname"))
        check("every club in the batch gets an entry", set(v) == {m.id for m in clubs.values()})

        print("\n── The template editor ──")
        names = {x["name"] for x in C.MERGE_VARIABLES}
        check("both variables are in the editor's list for the outreach context", {"trial_signup_name", "trial_signup_email"} <= names)
        check("they are offered only in the BetterCricket outreach context",
              all(x["marketing_only"] for x in C.MERGE_VARIABLES if x["name"].startswith("trial_signup"))
              and "trial_signup_name" in C._context_var_keys(outreach) and "trial_signup_name" not in C._context_var_keys(Organisation(name="x", slug="x")))
        warn = C.campaign_warnings("Hi {{trial_signup_name}}", "<p>{{trial_signup_email}} {{nonsense}}</p>", {})
        check("a template using them raises no unknown-variable warning (a real typo still does)",
              not any("trial_signup" in w for w in warn) and any("nonsense" in w for w in warn), warn)

        print("\n── Preview and test send ──")
        mc = clubs["Selfserve"]
        president = (await db.execute(select(CommsContact).where(CommsContact.email == "president.selfserve@club.test"))).scalar_one()
        sv = await C._send_vars(db, president, mc)
        check("the preview and test send resolve them for the recipient's club", sv.get("trial_signup_name") == "Sam Rivers" and sv.get("trial_signup_email") == "sam.rivers@club.test", sv)
        resolved = C._resolved_vars(president, mc, outreach, await C._trial_vars(db, mc))
        check("the contact view agrees", resolved.get("trial_signup_email") == "sam.rivers@club.test", resolved.get("trial_signup_email"))

        print("\n── Editing them on a contact ──")
        detail = await C.get_contact(str(president.id), _=staff, club=outreach, db=db)
        check("the contact record offers them as editable, and the computed trial figures and links as read-only",
              {"trial_signup_name", "trial_signup_email", "first_name"} <= set(detail["editable"])
              and not ({"trial_days_left", "trial_end_date", "teaser_url", "club_page_url", "unsubscribe_url"} & set(detail["editable"])), detail["editable"])
        await C.update_contact(str(president.id), C.ContactUpdate(merge_vars={"trial_signup_name": "Hand Typed", "trial_signup_email": "typed@x.test", "trial_days_left": "99"}),
                               _=staff, club=outreach, db=db)
        db.expunge_all()
        president = (await db.execute(select(CommsContact).where(CommsContact.email == "president.selfserve@club.test"))).scalar_one()
        check("an edit is saved to the contact (the database, not just the screen)",
              (president.merge_vars or {}).get("trial_signup_name") == "Hand Typed" and (president.merge_vars or {}).get("trial_signup_email") == "typed@x.test", president.merge_vars)
        check("a computed figure sent in the same request is still not stored", "trial_days_left" not in (president.merge_vars or {}), president.merge_vars)
        mc = await db.get(MarketingClub, clubs["Selfserve"].id)
        sv = await C._send_vars(db, president, mc)
        check("the preview and test send then use the edited values", sv.get("trial_signup_name") == "Hand Typed" and sv.get("trial_signup_email") == "typed@x.test", sv)
        check("the contact view shows the edited values and the stored override", C._resolved_vars(president, mc, outreach, await C._trial_vars(db, mc)).get("trial_signup_name") == "Hand Typed")
        detail = await C.get_contact(str(president.id), _=staff, club=outreach, db=db)
        check("the editor gets the stored override back so it can show it", detail["overrides"].get("trial_signup_name") == "Hand Typed", detail["overrides"])
        other = (await db.execute(select(CommsContact).where(CommsContact.email == "president.superadmin@club.test"))).scalar_one()
        check("another contact at another club is unaffected", (await C._send_vars(db, other, await db.get(MarketingClub, clubs["Superadmin"].id))).get("trial_signup_name") == "Jo Bloggs")
        sample = await C._sample_dir_vars(db, outreach)
        check("the sample club in the editor shows a made-up person, so the layout can be checked", bool(sample and sample.get("trial_signup_name")), sample)

        print("\n── A real send ──")
        everyone = CommsSegment(id=uuid.uuid4(), organisation_id=outreach.id, name="All trials",
                                definition={"match": "all", "rules": [{"field": "trial_days_left", "op": "gte", "value": 0}]})
        tpl = CommsTemplate(id=uuid.uuid4(), organisation_id=outreach.id, name="Signup person", subject="Hello {{club}}",
                            html="<p>Signed up by {{trial_signup_name}} ({{trial_signup_email}}). You are {{name}} ({{email}}).</p>")
        db.add_all([everyone, tpl])
        await db.commit()
        created = await rt.create_sequence(rt.SequenceIn(
            name="Signup vars", goal_kind="none", entry_segment_id=str(everyone.id), recipient_mode="roles", recipient_roles=["President"],
            schedule_mode="rolling", send_time="09:00",
            steps=[{"name": "One", "anchor": "enrolment", "offset_days": 0, "variants": [{"template_id": str(tpl.id)}]}]), ctx=ctx, db=db)
        await rt.activate_sequence(created["id"], rt.ActivateIn(include_existing=True), ctx=ctx, db=db)
        await db.commit()
        prov = FakeProvider()
        await eng.run_sequence(uuid.UUID(created["id"]), provider=prov)
        by_to = {m.to_email: m for m in prov.sent}
        m = by_to.get("president.selfserve@club.test")
        check("an email to the club's President uses the edited sign-up person, and keeps the President as {{name}}/{{email}}",
              m is not None and "Signed up by Hand Typed (typed@x.test)" in m.html and "You are Selfserve President (president.selfserve@club.test)" in m.html,
              (m.html if m else "no message")[:300])
        await C.update_contact(str(president.id), C.ContactUpdate(merge_vars={"trial_signup_name": "", "trial_signup_email": "  "}), _=staff, club=outreach, db=db)
        db.expunge_all()
        president = (await db.execute(select(CommsContact).where(CommsContact.email == "president.selfserve@club.test"))).scalar_one()
        check("clearing the boxes reverts to who signed the club up",
              "trial_signup_name" not in (president.merge_vars or {}) and (await C._send_vars(db, president, await db.get(MarketingClub, clubs["Selfserve"].id))).get("trial_signup_name") == "Sam Rivers", president.merge_vars)
        m2 = by_to.get("president.superadmin@club.test")
        check("a super-admin-created club's email names its Primary Club Admin",
              m2 is not None and "Signed up by Jo Bloggs (jo.bloggs@club.test)" in m2.html, (m2.html if m2 else "no message")[:200])
        m3 = by_to.get("president.noaccount@club.test")
        check("a club with no account sends with the variables blank, never a raw {{token}}",
              m3 is None or ("Signed up by  ()" in m3.html and "{{" not in m3.html), (m3.html if m3 else "")[:200])

    print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
