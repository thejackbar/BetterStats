"""Campaigns: a running campaign can be edited.

Asked for: change any element of a campaign's setup at any time. Clubs already part-way through must not
be resent an email or skipped one when steps are added, removed or reordered, an edit must never send by
itself, and a campaign that cannot send is not saved.

Drives the shipped engine and route bodies against a real Postgres. Time is passed in as the engine's ``now``.

    python -m verification.verify_comms_live_edit
    VERIFY_CONTROL=no_refresh python -m verification.verify_comms_live_edit   # stored next-due times not refreshed on save: must FAIL
    VERIFY_CONTROL=by_position python -m verification.verify_comms_live_edit   # clubs tracked by position: must FAIL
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


if CONTROL == "no_refresh":
    async def _no_refresh(*a, **k):
        return 0
    eng.refresh_due_times = _no_refresh
if CONTROL == "by_position":
    eng.remap_next_step = lambda old, new, i, had=frozenset(): i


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



        from sqlalchemy import select as _s
        from app.models.db import CommsSequenceBaseline, CommsSequenceEnrolment as E
        # A segment holding Alpha's contacts only, for the entry-segment change.
        alpha_only = CommsSegment(id=uuid.uuid4(), organisation_id=outreach.id, name="Alpha only", definition={"match": "all", "rules": []})
        db.add(alpha_only)
        await db.flush()
        for c in (await db.execute(_s(CommsContact).where(CommsContact.email.like("%.alpha@club.test")))).scalars():
            db.add(CommsSegmentMember(segment_id=alpha_only.id, contact_id=c.id))
        await db.commit()

        async def go(sid_, **kw):
            """One engine pass. A failure is a failed check, not a crash, so the control run reports the
            resend that the one-email-per-step rule would reject."""
            try:
                return await eng.run_sequence(uuid.UUID(sid_), **kw)
            except Exception as ex:  # noqa: BLE001
                check("a pass runs without error", False, str(ex).splitlines()[0][:120])

        def step(name, days, tpl, sid=None):
            d = {"name": name, "anchor": "enrolment", "offset_days": days, "recipient_mode": None, "recipient_roles": [],
                 "variants": [{"template_id": str(tpls[tpl].id)}]}
            if sid:
                d["id"] = sid
            return d

        def body_of(steps, **kw):
            return rt.SequenceIn(**{"name": "Live edit", "goal_kind": "none", "entry_segment_id": str(everyone.id),
                                    "recipient_mode": "primary_admin", "schedule_mode": "rolling", "send_time": "09:00",
                                    "timezone": "Australia/Perth", "steps": steps, **kw})

        async def clubs_at():
            db.expunge_all()
            rows = (await db.execute(_s(E).where(E.sequence_id == uuid.UUID(sid)).order_by(E.label))).scalars().all()
            return {r.label: (r.next_step, r.status) for r in rows}

        created = await rt.create_sequence(body_of([step("A", 0, "One"), step("B", 2, "Two"), step("C", 4, "Three")]), ctx=ctx, db=db)
        sid = created["id"]
        sid1 = sid
        ids = [x["id"] for x in created["steps"]]
        check("every step gets a stable id", len(set(ids)) == 3 and all(ids), ids)
        await rt.activate_sequence(sid, rt.ActivateIn(include_existing=True), ctx=ctx, db=db)
        prov = FakeProvider()
        await db.commit()
        await go(sid, provider=prov)
        await go(sid, provider=prov, now=now0 + dt.timedelta(days=3))
        check("set up: both clubs had A and B and now wait for C", (await clubs_at()) == {"Alpha CC": (2, "active"), "Bravo CC": (2, "active")}
              and len(prov.sent) == 4, (await clubs_at(), len(prov.sent)))

        print("\n── Saving a running campaign ──")
        fresh = await rt.get_sequence(sid, ctx=ctx, db=db)
        A, B, C = fresh["steps"]
        # 1. A new first email, a rename and a new template for the step they are waiting for.
        X = step("Welcome pack", 0, "Four")
        r = await rt.update_sequence(sid, body_of([X, A, B, {**C, "name": "Last chance", "variants": [{"template_id": str(tpls["Four"].id)}]}]), ctx=ctx, db=db)
        check("a running campaign saves", r["status"] == "active" and [s["name"] for s in r["steps"]] == ["Welcome pack", "A", "B", "Last chance"], r.get("status"))
        check("the steps they already had keep their ids", [s["id"] for s in r["steps"][1:]] == ids, [s["id"] for s in r["steps"]])
        check("clubs follow the step they wait for (C is now fourth)", (await clubs_at()) == {"Alpha CC": (3, "active"), "Bravo CC": (3, "active")}, await clubs_at())
        check("the save says how many clubs moved", r["impact"]["clubs_in_campaign"] == 2 and r["impact"]["clubs_moved"] == 2, r["impact"])
        n0 = len(prov.sent)
        await go(sid, provider=prov, now=now0 + dt.timedelta(days=3, hours=1))
        check("the save sent nothing, and the new first email is not sent to clubs already past it", len(prov.sent) == n0, len(prov.sent) - n0)
        await go(sid, provider=prov, now=now0 + dt.timedelta(days=5))
        last = [m for m in prov.sent[n0:]]
        check("the waiting step goes out once, with its new template, to the right people",
              len(last) == 2 and all("Email Four" in (m.subject or "") for m in last), [m.subject for m in last])
        check("the clubs have finished and nobody was resent an earlier email",
              (await clubs_at()) == {"Alpha CC": (4, "completed"), "Bravo CC": (4, "completed")} and len(prov.sent) == 6, (await clubs_at(), len(prov.sent)))

        print("\n── Removing steps ──")
        # Campaign 1's clubs finished on D. Remove B (which both clubs received): its results stay in the report.
        c1 = await rt.get_sequence(sid1, ctx=ctx, db=db)
        sidx = {x["name"]: x for x in c1["steps"]}
        await rt.update_sequence(sid1, body_of([sidx["Welcome pack"], sidx["A"], sidx["Last chance"]]), ctx=ctx, db=db)
        res = await rt.steps(sid1, ctx=ctx, db=db)
        rem = [x for x in res["steps"] if x.get("removed")]
        check("a removed step keeps its results in the report, labelled removed",
              len(rem) == 1 and rem[0]["name"] == "B (removed)" and rem[0]["sent"] == 2, [(x["name"], x["sent"]) for x in res["steps"]])
        check("the steps that remain keep their own results (A reached both clubs)",
              next(x for x in res["steps"] if x["name"] == "A")["clubs_reached"] == 2, [(x["name"], x["clubs_reached"]) for x in res["steps"]])

        print("\n── Removing and reordering under clubs part-way ──")
        c2 = await rt.create_sequence(body_of([step("A", 0, "One"), step("B", 2, "Two"), step("C", 4, "Three")], name="Edit two"), ctx=ctx, db=db)
        sid = c2["id"]
        await rt.activate_sequence(sid, rt.ActivateIn(include_existing=True), ctx=ctx, db=db)
        p2 = FakeProvider()
        await db.commit()
        await go(sid, provider=p2)       # A sent, both clubs wait for B
        a2, b2, cc2 = c2["steps"]
        await rt.update_sequence(sid, body_of([a2, cc2], name="Edit two"), ctx=ctx, db=db)    # B removed
        check("remove the step they wait for: clubs take the next step after it (C)", (await clubs_at())["Alpha CC"] == (1, "active"), await clubs_at())
        await rt.update_sequence(sid, body_of([cc2, a2], name="Edit two"), ctx=ctx, db=db)    # C moved before A
        check("reorder: clubs follow the step they wait for (C is first now)", (await clubs_at())["Alpha CC"] == (0, "active"), await clubs_at())
        r = await rt.update_sequence(sid, body_of([a2], name="Edit two"), ctx=ctx, db=db)     # C removed: only A is left, which they had
        check("a step they already had is never sent again: they have nothing left and finish",
              (await clubs_at())["Alpha CC"][0] == 1 and r["impact"]["clubs_finishing"] == 2, (await clubs_at(), r["impact"]))
        n1 = len(p2.sent)
        await go(sid, provider=p2, now=now0 + dt.timedelta(days=9))
        check("they finish without being sent anything", len(p2.sent) == n1 and (await clubs_at())["Alpha CC"][1] == "completed", (len(p2.sent) - n1, await clubs_at()))

        print("\n── Safety ──")
        c3 = await rt.create_sequence(body_of([step("A", 0, "One"), step("B", 2, "Two")], name="Safety"), ctx=ctx, db=db)
        sid = c3["id"]
        await rt.activate_sequence(sid, rt.ActivateIn(include_existing=True), ctx=ctx, db=db)
        p3 = FakeProvider()
        await db.commit()
        await go(sid, provider=p3)
        before = await rt.get_sequence(sid, ctx=ctx, db=db)
        try:
            await rt.update_sequence(sid, body_of([{**before["steps"][0], "variants": []}, before["steps"][1]], name="Safety"), ctx=ctx, db=db)
            check("a running campaign is not saved if it could not send", False, "saved")
        except HTTPException as e:
            after = await rt.get_sequence(sid, ctx=ctx, db=db)
            check("a running campaign is not saved if it could not send (422, nothing changed)",
                  e.status_code == 422 and after["steps"] == before["steps"], e.detail)
        try:
            await rt.update_sequence(sid, body_of([before["steps"][0]], name="Safety", entry_segment_id=None), ctx=ctx, db=db)
            check("a running campaign cannot lose its entry segment", False, "saved")
        except HTTPException as e:
            check("a running campaign cannot lose its entry segment", e.status_code == 422, e.detail)
        # Entry segment change: the default leaves the clubs that qualify under the new segment alone.
        n = len(p3.sent)
        r = await rt.update_sequence(sid, body_of(before["steps"], name="Safety", entry_segment_id=str(alpha_only.id)), ctx=ctx, db=db)
        db.expunge_all()
        from sqlalchemy import func
        base = await db.scalar(_s(func.count(CommsSequenceBaseline.unit_key)).where(CommsSequenceBaseline.sequence_id == uuid.UUID(sid)))
        check("changing the entry segment writes a baseline for the clubs that already qualify under it (default: leave alone)", base == 1, base)
        # A club newly in the new segment IS enrolled.
        d = await rt.update_sequence(sid, body_of(before["steps"], name="Safety", entry_segment_id=str(everyone.id), include_existing=True), ctx=ctx, db=db)
        base = await db.scalar(_s(func.count(CommsSequenceBaseline.unit_key)).where(CommsSequenceBaseline.sequence_id == uuid.UUID(sid)))
        check("choosing to include them clears the baseline", base == 0 and d["include_existing"] is True, base)
        # Switching to a recurring schedule must not run a past cycle on the spot. Age the activation so a
        # past daily run really exists.
        await db.execute(text("UPDATE comms_sequences SET activated_at = activated_at - interval '10 days' WHERE id = :i"), {"i": sid})
        await db.commit()
        db.expunge_all()
        before_sched = await rt.get_sequence(sid, ctx=ctx, db=db)
        rr = await rt.update_sequence(sid, body_of(before["steps"], name="Safety", schedule_mode="recurring",
                                                   recurrence={"frequency": "daily"}), ctx=ctx, db=db)
        p3b = FakeProvider()
        await go(sid, provider=p3b)
        db.expunge_all()
        from app.models.db import CommsSequence as CSq
        st = await db.get(CSq, uuid.UUID(sid))
        check("switching to recurring marks the past run as done and says so", st.last_cycle is not None and any("skipped" in n for n in rr["impact"]["notes"]), (st.last_cycle, rr["impact"]))
        check("switching to recurring sends nothing on the spot", p3b.sent == [], [m.to_email for m in p3b.sent])

        print("\n── Locking ──")
        # While a save holds the campaign, a pass waits for it instead of racing it.
        async with Session() as holder:
            from app.models.db import CommsSequence as CS
            await holder.execute(_s(CS).where(CS.id == uuid.UUID(sid)).with_for_update())
            task = asyncio.create_task(eng.run_sequence(uuid.UUID(sid), provider=FakeProvider()))
            await asyncio.sleep(1.0)
            waiting = not task.done()
            await holder.rollback()
        await asyncio.wait_for(task, 20)
        check("a pass waits while a save holds the campaign, then carries on", waiting and task.done(), waiting)

        print("\n── Ended and legacy ──")
        await rt.end_sequence(sid, ctx=ctx, db=db)
        try:
            await rt.update_sequence(sid, body_of(before["steps"], name="Safety"), ctx=ctx, db=db)
            check("an ended campaign stays closed", False, "saved")
        except HTTPException as e:
            check("an ended campaign stays closed", e.status_code == 409, e.status_code)
        # A campaign saved before steps had ids reads as legacy-N and keeps every club's place when first saved.
        c4 = await rt.create_sequence(body_of([step("A", 0, "One"), step("B", 2, "Two")], name="Legacy"), ctx=ctx, db=db)
        sid = c4["id"]
        await rt.activate_sequence(sid, rt.ActivateIn(include_existing=True), ctx=ctx, db=db)
        await db.commit()
        await go(sid, provider=FakeProvider())
        await db.execute(text("UPDATE comms_sequences SET steps = (SELECT jsonb_agg(e - 'id') FROM jsonb_array_elements(steps) e) WHERE id = :i"), {"i": sid})
        await db.commit()
        db.expunge_all()
        old = await rt.get_sequence(sid, ctx=ctx, db=db)
        check("an old campaign's steps read as legacy ids", [x["id"] for x in old["steps"]] == ["legacy-0", "legacy-1"], [x["id"] for x in old["steps"]])
        r = await rt.update_sequence(sid, body_of(old["steps"], name="Legacy"), ctx=ctx, db=db)
        check("saving an old campaign keeps every club where it was", r["impact"]["clubs_moved"] == 0 and [x["id"] for x in r["steps"]] == ["legacy-0", "legacy-1"], r["impact"])


        print("\n── A new send time is reported at once ──")
        PERTH = dt.timezone(dt.timedelta(hours=8))
        ctime = await rt.create_sequence(body_of([step("A", 0, "One"), step("B", 3, "Two")], name="Timing edit"), ctx=ctx, db=db)
        sidt = ctime["id"]
        await rt.activate_sequence(sidt, rt.ActivateIn(include_existing=True), ctx=ctx, db=db)
        pt = FakeProvider()
        await db.commit()
        await go(sidt, provider=pt, now=now0)
        sent_at_setup = len(pt.sent)
        ov0 = await rt.overview(sidt, ctx=ctx, db=db)
        t0 = dt.datetime.fromisoformat(ov0["next_activity_at"].replace("Z", "+00:00")).astimezone(PERTH)
        check("set up: the next email is due at the campaign's send time, 09:00", (t0.hour, t0.minute) == (9, 0), t0)
        cur = await rt.get_sequence(sidt, ctx=ctx, db=db)
        r = await rt.update_sequence(sidt, body_of(cur["steps"], name="Timing edit", send_time="10:00"), ctx=ctx, db=db)
        ov1 = await rt.overview(sidt, ctx=ctx, db=db)
        t1 = dt.datetime.fromisoformat(ov1["next_activity_at"].replace("Z", "+00:00")).astimezone(PERTH)
        check("after changing the send time to 10:00 the Overview reports 10:00 straight away (no wait for a background pass)", (t1.hour, t1.minute) == (10, 0) and t1.date() == t0.date(), (t0, t1))
        check("the save says it recalculated the clubs' next email time", r["impact"].get("rescheduled", 0) >= 2, r["impact"])
        db.expunge_all()
        rows_t = (await db.execute(_s(E).where(E.sequence_id == uuid.UUID(sidt)))).scalars().all()
        check("every waiting club carries the new time (what Recipients shows)", rows_t and all(x.next_due_at == t1.astimezone(dt.timezone.utc) for x in rows_t), [x.next_due_at for x in rows_t])
        r2 = await rt.update_sequence(sidt, body_of(cur["steps"], name="Timing edit", send_time="10:00", timezone="Australia/Adelaide"), ctx=ctx, db=db)
        ov2 = await rt.overview(sidt, ctx=ctx, db=db)
        t2 = dt.datetime.fromisoformat(ov2["next_activity_at"].replace("Z", "+00:00")).astimezone(dt.timezone(dt.timedelta(hours=10, minutes=30)))
        check("changing the time zone is reported at once too (10:00 Adelaide)", (t2.hour, t2.minute) == (10, 0), t2)
        # Changing the step's own delay moves the time at once as well.
        steps_b = [dict(cur["steps"][0]), {**cur["steps"][1], "offset_days": 5}]
        r3 = await rt.update_sequence(sidt, body_of(steps_b, name="Timing edit", send_time="10:00", timezone="Australia/Adelaide"), ctx=ctx, db=db)
        ov3 = await rt.overview(sidt, ctx=ctx, db=db)
        t3 = dt.datetime.fromisoformat(ov3["next_activity_at"].replace("Z", "+00:00"))
        check("none of these saves sent an email", len(pt.sent) == sent_at_setup and sent_at_setup > 0, (len(pt.sent), sent_at_setup))
        check("changing a step's delay from 3 days to 5 moves the reported time two days later at once", (t3 - dt.datetime.fromisoformat(ov2["next_activity_at"].replace("Z", "+00:00"))) == dt.timedelta(days=2), (ov2["next_activity_at"], ov3["next_activity_at"]))

    print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
