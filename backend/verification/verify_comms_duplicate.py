"""Campaigns: Duplicate an existing campaign, and rename one in any state.

The copy is a new DRAFT with the same setup (goal, entry segment, who receives each email, schedule, time zone, every
email step) and nothing the original did: no clubs, enrolments, baseline, history or run state. The original is untouched.

    python -m verification.verify_comms_duplicate
    VERIFY_CONTROL=no_duplicate python -m verification.verify_comms_duplicate   # no duplicate route: must FAIL
    VERIFY_CONTROL=no_rename python -m verification.verify_comms_duplicate      # no rename route: must FAIL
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
    Base, ClubMembership, CommsContact, CommsSegment, CommsSegmentMember, CommsTemplate, MarketingClub, Organisation,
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


if CONTROL == "no_duplicate" and hasattr(rt, "duplicate_sequence"):
    delattr(rt, "duplicate_sequence")
if CONTROL == "no_rename" and hasattr(rt, "rename_sequence"):
    delattr(rt, "rename_sequence")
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



        from sqlalchemy import func, select as _s
        from app.models.db import CommsSequence, CommsSequenceBaseline, CommsSequenceEnrolment as E, CommsSequenceEvent as V

        def step(name, days, tpl, mode=None, roles=()):
            return {"name": name, "anchor": "enrolment", "offset_days": days, "recipient_mode": mode, "recipient_roles": list(roles),
                    "variants": [{"template_id": str(tpls[tpl].id)}]}

        body = rt.SequenceIn(name="Trial onboarding", description="Welcome series", goal_kind="paid_module", goal_label="Subscribes",
                             entry_segment_id=str(everyone.id), recipient_mode="club_admins", schedule_mode="rolling",
                             send_time="17:30", timezone="Australia/Perth",
                             steps=[step("Welcome", 0, "One"), step("Follow up", 3, "Two", "roles", ["President"]),
                                    step("Last chance", 6, "Three", "all_contacts")])
        orig = await rt.create_sequence(body, ctx=ctx, db=db)
        sid = orig["id"]
        await rt.activate_sequence(sid, rt.ActivateIn(include_existing=False), ctx=ctx, db=db)
        prov = FakeProvider()
        await db.commit()
        await eng.run_sequence(uuid.UUID(sid), provider=prov, force_scan=True)
        # Give it a past: something the copy must NOT inherit.
        db.expunge_all()
        n_base = await db.scalar(_s(func.count(CommsSequenceBaseline.unit_key)).where(CommsSequenceBaseline.sequence_id == uuid.UUID(sid)))
        check("set up: the original is running and has a baseline of clubs it left alone", n_base >= 2, n_base)

        if not hasattr(rt, "duplicate_sequence"):
            check("the duplicate route exists", False, "absent")
            print(f"\n{len(PASS)} passed, {len(FAIL)} failed (control run: everything else depends on the route)")
            return 1

        print("\n── Duplicating ──")
        before = await rt.get_sequence(sid, ctx=ctx, db=db)
        cp = await rt.duplicate_sequence(sid, ctx=ctx, db=db)
        check("the copy is a new draft named after the original", cp["id"] != sid and cp["status"] == "draft" and cp["name"] == "Trial onboarding (copy)", (cp["status"], cp["name"]))
        keys = ("description", "goal_kind", "goal_label", "entry_segment_id", "recipient_mode", "recipient_roles", "schedule_mode", "recurrence", "send_time", "timezone")
        check("it keeps the whole setup: goal, entry segment, recipients, schedule, send time and zone",
              all(cp[k] == before[k] for k in keys), {k: (cp[k], before[k]) for k in keys if cp[k] != before[k]})
        strip = lambda steps: [{k: v for k, v in st.items() if k != "id"} for st in steps]
        check("it keeps every email step, with its template, timing and its own recipient rule", strip(cp["steps"]) == strip(before["steps"]) and len(cp["steps"]) == 3,
              (strip(cp["steps"]), strip(before["steps"])))
        check("each step has a fresh id, not the original's", set(x["id"] for x in cp["steps"]).isdisjoint(x["id"] for x in before["steps"]) and all(x["id"] for x in cp["steps"]))

        print("\n── Nothing the original did is copied ──")
        db.expunge_all()
        cid = uuid.UUID(cp["id"])
        n_enrol = await db.scalar(_s(func.count(E.id)).where(E.sequence_id == cid))
        n_events = await db.scalar(_s(func.count(V.id)).where(V.sequence_id == cid))
        n_bl = await db.scalar(_s(func.count(CommsSequenceBaseline.unit_key)).where(CommsSequenceBaseline.sequence_id == cid))
        row = await db.get(CommsSequence, cid)
        check("no clubs, enrolments, history or baseline", (n_enrol, n_events, n_bl) == (0, 0, 0), (n_enrol, n_events, n_bl))
        check("no activation, end or run state", row.activated_at is None and row.ended_at is None and row.last_run_at is None
              and row.last_cycle is None and row.last_scan_at is None, (row.activated_at, row.last_run_at))
        after = await rt.get_sequence(sid, ctx=ctx, db=db)
        check("the original is untouched and still running", after["status"] == "active" and after["steps"] == before["steps"] and after["name"] == "Trial onboarding", after["status"])

        print("\n── Names, states and use ──")
        cp2 = await rt.duplicate_sequence(sid, ctx=ctx, db=db)
        cp3 = await rt.duplicate_sequence(cp["id"], ctx=ctx, db=db)
        check("a second copy gets the next free name", cp2["name"] == "Trial onboarding (copy 2)", cp2["name"])
        check("a copy of a copy is named after the copy", cp3["name"] == "Trial onboarding (copy) (copy)", cp3["name"])
        await rt.end_sequence(sid, ctx=ctx, db=db)
        cp4 = await rt.duplicate_sequence(sid, ctx=ctx, db=db)
        check("an ended campaign can be duplicated into a fresh draft", cp4["status"] == "draft" and cp4["name"] == "Trial onboarding (copy 3)", (cp4["status"], cp4["name"]))
        try:
            await rt.duplicate_sequence(str(uuid.uuid4()), ctx=ctx, db=db)
            check("a campaign that does not exist is a 404", False, "no error")
        except HTTPException as e:
            check("a campaign that does not exist is a 404", e.status_code == 404, e.status_code)
        # The copy is a real campaign: it can be previewed, edited and activated on its own, and enrols its own clubs.
        pv = await rt.preview_sequence(cp["id"], ctx=ctx, db=db)
        check("the copy can be previewed", pv["blocking"] == [] and pv["clubs_qualify"] >= 2, (pv["blocking"], pv["clubs_qualify"]))
        await rt.activate_sequence(cp["id"], rt.ActivateIn(include_existing=True), ctx=ctx, db=db)
        p2 = FakeProvider()
        await db.commit()
        await eng.run_sequence(uuid.UUID(cp["id"]), provider=p2, force_scan=True)
        db.expunge_all()
        n_copy = await db.scalar(_s(func.count(E.id)).where(E.sequence_id == cid))
        n_orig = await db.scalar(_s(func.count(E.id)).where(E.sequence_id == uuid.UUID(sid)))
        check("activated, the copy enrols its own clubs and the original's enrolments are unchanged", n_copy >= 2 and n_orig == 0, (n_copy, n_orig))


        print("\n── Renaming, in any state ──")
        if not hasattr(rt, "rename_sequence"):
            check("the rename route exists", False, "absent")
            print(f"\n{len(PASS)} passed, {len(FAIL)} failed (control run: the rename checks depend on the route)")
            return 1
        db.expunge_all()
        draft_id = cp2["id"]                        # a draft
        running_id = cp["id"]                       # activated above, so it is running
        ended_id = sid                              # ended above
        before_run = await rt.get_sequence(running_id, ctx=ctx, db=db)
        r1 = await rt.rename_sequence(draft_id, rt.RenameIn(name="  Trial Nurturing - Group1  "), ctx=ctx, db=db)
        check("a draft can be renamed (surrounding spaces trimmed)", r1["name"] == "Trial Nurturing - Group1", r1["name"])
        r2 = await rt.rename_sequence(running_id, rt.RenameIn(name="Trial Nurturing - Group2"), ctx=ctx, db=db)
        after_run = await rt.get_sequence(running_id, ctx=ctx, db=db)
        check("a RUNNING campaign can be renamed, and stays running with the same steps",
              r2["name"] == "Trial Nurturing - Group2" and after_run["status"] == "active" and after_run["steps"] == before_run["steps"], (after_run["status"],))
        check("renaming does not move updated_at (the Setup form restarts when it does)", after_run["updated_at"] == before_run["updated_at"], (before_run["updated_at"], after_run["updated_at"]))
        db.expunge_all()
        n_after = await db.scalar(_s(func.count(E.id)).where(E.sequence_id == uuid.UUID(running_id)))
        check("renaming touches no club", n_after >= 2, n_after)
        r3 = await rt.rename_sequence(ended_id, rt.RenameIn(name="Trial onboarding (ended)"), ctx=ctx, db=db)
        check("an ended campaign can be renamed too", r3["name"] == "Trial onboarding (ended)" and r3["status"] == "ended", (r3["name"], r3["status"]))
        same = await rt.rename_sequence(draft_id, rt.RenameIn(name="Trial Nurturing - Group1"), ctx=ctx, db=db)
        check("saving the same name is fine and changes nothing", same["name"] == "Trial Nurturing - Group1")
        for label, rid, nm, code in (("a name another campaign already has is a 409", draft_id, "Trial Nurturing - Group2", 409),
                                     ("an empty name is a 422", draft_id, "   ", 422),
                                     ("a very long name is a 422", draft_id, "x" * 201, 422),
                                     ("an unknown campaign is a 404", str(uuid.uuid4()), "Anything", 404)):
            try:
                await rt.rename_sequence(rid, rt.RenameIn(name=nm), ctx=ctx, db=db)
                check(label, False, "no error")
            except HTTPException as e:
                check(label, e.status_code == code, e.status_code)
        still = await rt.get_sequence(draft_id, ctx=ctx, db=db)
        check("a refused rename leaves the name as it was", still["name"] == "Trial Nurturing - Group1", still["name"])

    print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
