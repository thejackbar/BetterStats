"""Campaigns: the first email goes out at the send time (today if it is still ahead, otherwise tomorrow), and "only new
clubs meeting the criteria" means clubs that started qualifying TODAY.

Asked for: as soon as a campaign runs, a club that already meets the entry criteria today and whose first email is set to
"0 days after the club joins" gets it at the send time today if that time is still in the future, otherwise at the send
time the next day. "Only new clubs" must include a club that started qualifying earlier today, and leave alone only the
clubs that were already qualifying at the start of today.

Runs the shipped engine, report and route bodies against a real Postgres. Time is the engine's ``now``.

    python -m verification.verify_comms_first_email_timing
    VERIFY_CONTROL=old_timing python -m verification.verify_comms_first_email_timing   # offset 0 is immediate: must FAIL
    VERIFY_CONTROL=next_day python -m verification.verify_comms_first_email_timing     # after the send time wait until tomorrow: must FAIL
    VERIFY_CONTROL=no_snapshot python -m verification.verify_comms_first_email_timing  # no start-of-day record: must FAIL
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


from zoneinfo import ZoneInfo  # noqa: E402
from app.services import comms_entry_snapshots as snaps  # noqa: E402

if CONTROL == "old_timing":
    _orig_due = eng.compute_due

    def _old_due(seq, step, enrol, window, now):
        if (step.get("anchor") or "enrolment") == "enrolment" and int(step.get("offset_days") or 0) == 0:
            return "at", enrol.enrolled_at
        return _orig_due(seq, step, enrol, window, now)
    eng.compute_due = _old_due
if CONTROL == "next_day":      # the first version of the rule: after the send time, wait for the next day's send time
    _orig_due2 = eng.compute_due

    def _next_day_due(seq, step, enrol, window, now):
        kind, val = _orig_due2(seq, step, enrol, window, now)
        if kind == "at" and (step.get("anchor") or "enrolment") == "enrolment" and int(step.get("offset_days") or 0) == 0 and val == enrol.enrolled_at:
            tz = eng._tz(seq.timezone)
            at_ = eng.parse_send_time(seq.send_time)
            return "at", eng._local_instant(enrol.enrolled_at.astimezone(tz).date() + dt.timedelta(days=1), at_, tz)
        return kind, val
    eng.compute_due = _next_day_due
if CONTROL == "no_snapshot":
    async def _none(session, seq, now=None):
        return None
    snaps.start_of_today = _none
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



        from sqlalchemy import select as _s, text as _t
        from app.services.comms_entry_snapshot_ddl import STATEMENTS as SNAP_DDL
        for _stmt in SNAP_DDL:      # the same DDL the migration and the lifespan run
            await db.execute(_t(_stmt))
        await db.commit()
        from app.models.db import CommsSequence, CommsSequenceBaseline, CommsSequenceEnrolment as E

        PERTH = ZoneInfo("Australia/Perth")
        today_p = dt.datetime.now(PERTH).date()
        D = today_p + dt.timedelta(days=1)          # a fixed "today" for the clock-driven checks, after every real timestamp

        def at(day, h, m=0, s=0, tz=PERTH):
            return dt.datetime(day.year, day.month, day.day, h, m, s, tzinfo=tz).astimezone(dt.timezone.utc)

        def step(name, days, tpl, anchor="enrolment"):
            return {"name": name, "anchor": anchor, "offset_days": days, "recipient_mode": None, "recipient_roles": [],
                    "variants": [{"template_id": str(tpls[tpl].id)}]}

        def seq_ns(tz="Australia/Perth", send="17:30"):
            return SimpleNamespace(timezone=tz, send_time=send)

        def due(anchor, offset, enrolled, last_step=None, tz="Australia/Perth"):
            e = SimpleNamespace(enrolled_at=enrolled, last_step_at=last_step)
            kind, val = eng.compute_due(seq_ns(tz), {"anchor": anchor, "offset_days": offset}, e, None, enrolled)
            return val

        print("\n── The rule itself (send time 17:30, Perth) ──")
        check("enrolled 10:00: the email goes at 17:30 the same day", due("enrolment", 0, at(D, 10)) == at(D, 17, 30), due("enrolment", 0, at(D, 10)))
        check("enrolled 00:00: still 17:30 the same day", due("enrolment", 0, at(D, 0)) == at(D, 17, 30))
        check("enrolled 17:29:59: 17:30 the same day", due("enrolment", 0, at(D, 17, 29, 59)) == at(D, 17, 30))
        check("enrolled exactly 17:30: the time is not ahead, so it is due straight away, today", due("enrolment", 0, at(D, 17, 30)) == at(D, 17, 30))
        check("enrolled 17:45: due straight away, today (not tomorrow)", due("enrolment", 0, at(D, 17, 45)) == at(D, 17, 45))
        check("enrolled 23:59: still today, straight away", due("enrolment", 0, at(D, 23, 59)) == at(D, 23, 59))
        check("a weekend makes no difference: after the send time it is due straight away on that day",
              due("enrolment", 0, at(dt.date(2026, 12, 19), 18)) == at(dt.date(2026, 12, 19), 18) and due("enrolment", 0, at(dt.date(2026, 12, 20), 18)) == at(dt.date(2026, 12, 20), 18))
        check("the campaign's own time zone decides the day (Adelaide)",
              due("enrolment", 0, at(D, 9, tz=ZoneInfo("Australia/Adelaide")), tz="Australia/Adelaide") == at(D, 17, 30, tz=ZoneInfo("Australia/Adelaide")))
        syd = ZoneInfo("Australia/Sydney")
        dst_eve = dt.date(2026, 10, 3)          # clocks go forward the next morning
        got = due("enrolment", 0, at(dst_eve, 9, tz=syd), tz="Australia/Sydney").astimezone(syd)
        check("on the day before a daylight saving change the send time is still 17:30 local", (got.date(), got.hour, got.minute) == (dst_eve, 17, 30), got)
        got2 = due("enrolment", 0, at(dst_eve, 18, tz=syd), tz="Australia/Sydney").astimezone(syd)
        check("and after it, the club is due that same evening", (got2.date(), got2.hour) == (dst_eve, 18), got2)
        prev = at(D, 11, 7)
        check("0 days after the PREVIOUS email stays immediate", due("previous_step", 0, at(D, 9), last_step=prev) == prev, due("previous_step", 0, at(D, 9), last_step=prev))
        check("steps with days still use the send time on that day", due("enrolment", 3, at(D, 10)) == at(D + dt.timedelta(days=3), 17, 30))

        async def make_campaign(name, **kw):
            body = rt.SequenceIn(name=name, goal_kind="none", entry_segment_id=str(everyone.id), recipient_mode="primary_admin",
                                 schedule_mode="rolling", send_time="17:30", timezone="Australia/Perth",
                                 steps=[step("Welcome", 0, "One"), step("Next", 3, "Two")], **kw)
            return await rt.create_sequence(body, ctx=ctx, db=db)

        async def go(sid_, **kw):
            try:
                return await eng.run_sequence(uuid.UUID(sid_), **kw)
            except Exception as ex:  # noqa: BLE001
                check("a pass runs without error", False, str(ex).splitlines()[0][:120])

        print("\n── The engine, activated before the send time ──")
        c1 = await make_campaign("Morning start")
        await rt.activate_sequence(c1["id"], rt.ActivateIn(include_existing=True), ctx=ctx, db=db)
        p1 = FakeProvider()
        await db.commit()
        await go(c1["id"], provider=p1, now=at(D, 10), force_scan=True)
        db.expunge_all()
        rows = (await db.execute(_s(E).where(E.sequence_id == uuid.UUID(c1["id"])).order_by(E.label))).scalars().all()
        check("both clubs that qualify today are enrolled straight away", len(rows) == 2, len(rows))
        check("nothing goes out at 10:00: the email waits for the send time", p1.sent == [], [m.to_email for m in p1.sent])
        check("each club's first email is due at 17:30 today", all(r.next_due_at == at(D, 17, 30) for r in rows), [r.next_due_at for r in rows])
        await go(c1["id"], provider=p1, now=at(D, 17, 25))
        check("at 17:25 still nothing", p1.sent == [])
        await go(c1["id"], provider=p1, now=at(D, 17, 35))
        check("after 17:30 the first email goes to each club, once", sorted(m.to_email for m in p1.sent) == ["primary.alpha@club.test", "primary.bravo@club.test"], [m.to_email for m in p1.sent])

        print("\n── The engine, activated after the send time ──")
        c2 = await make_campaign("Evening start")
        await rt.activate_sequence(c2["id"], rt.ActivateIn(include_existing=True), ctx=ctx, db=db)
        p2 = FakeProvider()
        await db.commit()
        await go(c2["id"], provider=p2, now=at(D, 18), force_scan=True)
        check("activated at 18:00, after the 17:30 send time, both clubs are emailed that same evening",
              sorted(m.to_email for m in p2.sent) == ["primary.alpha@club.test", "primary.bravo@club.test"], [m.to_email for m in p2.sent])
        await go(c2["id"], provider=p2, now=at(D + dt.timedelta(days=1), 17, 35))
        check("and nothing is sent a second time the next day", len(p2.sent) == 2, len(p2.sent))

        print("\n── After the send time, the email waits for the data it needs, today, and not for tomorrow ──")
        from app.services import club_page_images
        picture = {"ready": False}
        _orig_vars = club_page_images.vars_by_club_ids

        async def fake_vars(session, ids):
            return {i: {"club_page_url": "https://betterat.cricket/club", "club_page_image_url": ("https://x/pic.png" if picture["ready"] else "")} for i in ids}
        club_page_images.vars_by_club_ids = fake_vars
        pic_tpl = CommsTemplate(id=uuid.uuid4(), organisation_id=outreach.id, name="With picture", subject="Your club page",
                                html='<p>Look</p><img src="{{club_page_image_url}}">')
        db.add(pic_tpl)
        await db.commit()
        body_p = rt.SequenceIn(name="With picture", goal_kind="none", entry_segment_id=str(everyone.id), recipient_mode="primary_admin",
                               schedule_mode="rolling", send_time="17:30", timezone="Australia/Perth",
                               steps=[{"name": "Welcome", "anchor": "enrolment", "offset_days": 0, "recipient_mode": None, "recipient_roles": [],
                                       "variants": [{"template_id": str(pic_tpl.id)}]}])
        cpic = await rt.create_sequence(body_p, ctx=ctx, db=db)
        await rt.activate_sequence(cpic["id"], rt.ActivateIn(include_existing=True), ctx=ctx, db=db)
        pp = FakeProvider()
        await db.commit()
        await go(cpic["id"], provider=pp, now=at(D, 18), force_scan=True)
        check("at 18:00, with the home page picture not drawn yet, nothing goes out", pp.sent == [], [m.to_email for m in pp.sent])
        db.expunge_all()
        held = (await db.execute(_s(E).where(E.sequence_id == uuid.UUID(cpic["id"])))).scalars().all()
        check("the clubs are held for the picture, not rescheduled for tomorrow", len(held) == 2 and all(r.hold_reason and "picture" in r.hold_reason for r in held)
              and all(r.next_due_at == at(D, 18) for r in held), [(r.hold_reason, r.next_due_at) for r in held])
        picture["ready"] = True
        await go(cpic["id"], provider=pp, now=at(D, 18, 20))
        check("the moment the picture exists it goes out, the same evening", len(pp.sent) == 2 and all("pic.png" in m.html for m in pp.sent), [m.to_email for m in pp.sent])
        # And if the picture never arrives, the existing 24 hour limit still lets it go.
        picture["ready"] = False
        cpic2 = await rt.create_sequence(rt.SequenceIn(**{**body_p.model_dump(), "name": "With picture 2"}), ctx=ctx, db=db)
        await rt.activate_sequence(cpic2["id"], rt.ActivateIn(include_existing=True), ctx=ctx, db=db)
        pp2 = FakeProvider()
        await db.commit()
        await go(cpic2["id"], provider=pp2, now=at(D, 18), force_scan=True)
        await go(cpic2["id"], provider=pp2, now=at(D, 18) + dt.timedelta(hours=club_page_images.WAIT_HOURS, minutes=5))
        check("a picture that never arrives holds it for the usual limit and then it goes without", len(pp2.sent) == 2, len(pp2.sent))
        club_page_images.vars_by_club_ids = _orig_vars

        print("\n── A club that newly qualifies later gets the same rule ──")
        c3 = await make_campaign("Rolling")
        await rt.activate_sequence(c3["id"], rt.ActivateIn(include_existing=True), ctx=ctx, db=db)
        p3 = FakeProvider()
        await db.commit()
        await go(c3["id"], provider=p3, now=at(D, 8, 55), force_scan=True)
        await club("Charlie")
        await db.commit()
        await go(c3["id"], provider=p3, now=at(D, 9), force_scan=True)
        db.expunge_all()
        ch = (await db.execute(_s(E).where(E.sequence_id == uuid.UUID(c3["id"]), E.label == "Charlie CC"))).scalars().first()
        check("a club that qualifies at 09:00 is enrolled and due at 17:30 that day", ch is not None and ch.next_due_at == at(D, 17, 30), ch and ch.next_due_at)

        print("\n── 'Only new clubs' = clubs that started qualifying today ──")
        units = await eng.segment_units(db, outreach, everyone.id, {})
        ukeys = {u.label: k for k, u in units.items()}
        alpha_key, bravo_key = ukeys["Alpha CC"], ukeys["Bravo CC"]
        real_now = dt.datetime.now(dt.timezone.utc)

        async def snapshot(keys, day=None, taken=None, tz="Australia/Perth", seg=None):
            await db.execute(_t("DELETE FROM comms_entry_snapshots WHERE segment_id = :s AND tz = :tz"), {"s": str((seg or everyone).id), "tz": tz})
            await db.execute(_t("INSERT INTO comms_entry_snapshots (segment_id, tz, day, taken_at, unit_keys) VALUES (:s, :tz, :d, :at, CAST(:k AS jsonb))"),
                             {"s": str((seg or everyone).id), "tz": tz, "d": day or dt.datetime.now(PERTH).date(),
                              "at": taken or (real_now + dt.timedelta(minutes=1)), "k": __import__("json").dumps(sorted(keys))})
            await db.commit()

        # Alpha and Charlie were qualifying at the start of today; Bravo started qualifying since.
        charlie_key = ukeys["Charlie CC"]
        await snapshot([alpha_key, charlie_key])
        c4 = await make_campaign("Only new")
        pv = await rt.preview_sequence(c4["id"], only_new=True, ctx=ctx, db=db)
        check("the preview of 'only new' shows just the club that started qualifying today",
              pv["clubs_to_enrol"] == 1 and pv["left_alone"] == 2 and pv["enrol_basis"] == "start_of_today" and pv["rows"][0]["club"] == "Bravo CC", (pv["clubs_to_enrol"], pv["left_alone"], pv["enrol_basis"]))
        pv_all = await rt.preview_sequence(c4["id"], only_new=False, ctx=ctx, db=db)
        check("'any club' still shows everyone who qualifies", pv_all["clubs_to_enrol"] >= 2 and pv_all["only_new"] is False, pv_all["clubs_to_enrol"])
        act = await rt.activate_sequence(c4["id"], rt.ActivateIn(include_existing=False), ctx=ctx, db=db)
        check("activating says what it did: two clubs left alone, one new today", act.get("basis") == "start_of_today" and act.get("left_alone") == 2 and act.get("new_today") == 1, act)
        p4 = FakeProvider()
        await db.commit()
        await go(c4["id"], provider=p4, now=real_now, force_scan=True)
        db.expunge_all()
        labels = {r.label for r in (await db.execute(_s(E).where(E.sequence_id == uuid.UUID(c4["id"])))).scalars().all()}
        check("the club that started qualifying today is enrolled, the one qualifying since before today is left alone",
              "Bravo CC" in labels and "Alpha CC" not in labels and "Charlie CC" not in labels, labels)

        # No record for today: the safe behaviour, everyone qualifying is left alone.
        await db.execute(_t("DELETE FROM comms_entry_snapshots"))
        await db.commit()
        c5 = await make_campaign("No record")
        pv5 = await rt.preview_sequence(c5["id"], only_new=True, ctx=ctx, db=db)
        check("with no start-of-day record, nobody is enrolled and it says why", pv5["clubs_to_enrol"] == 0 and pv5["enrol_basis"] == "activation_moment", (pv5["clubs_to_enrol"], pv5["enrol_basis"]))
        # A record from yesterday is not today's.
        await snapshot([alpha_key], day=dt.datetime.now(PERTH).date() - dt.timedelta(days=1))
        pv6 = await rt.preview_sequence(c5["id"], only_new=True, ctx=ctx, db=db)
        check("yesterday's record is not used", pv6["enrol_basis"] == "activation_moment" and pv6["clubs_to_enrol"] == 0, pv6["enrol_basis"])
        # A segment edited after the record was taken: the edit may be what brought clubs in.
        await snapshot([alpha_key], taken=real_now - dt.timedelta(hours=1))
        pv7 = await rt.preview_sequence(c5["id"], only_new=True, ctx=ctx, db=db)
        check("a segment edited after the record was taken falls back to leaving everyone alone", pv7["enrol_basis"] == "activation_moment" and pv7["clubs_to_enrol"] == 0, (pv7["enrol_basis"], pv7["clubs_to_enrol"]))

        print("\n── The nightly record ──")
        await db.execute(_t("DELETE FROM comms_entry_snapshots"))
        await db.commit()
        n0 = await snaps.take_all(db, now=at(D, 0, 10))
        n1 = await snaps.take_all(db, now=at(D, 0, 40))
        n2 = await snaps.take_all(db, now=at(D, 5, 0))
        rec = (await db.execute(_t("SELECT unit_keys FROM comms_entry_snapshots"))).scalars().all()
        check("just after local midnight it records the entry segment once", n0["taken"] >= 1 and len(rec) >= 1 and alpha_key in rec[0] and bravo_key in rec[0], (n0, len(rec)))
        check("running it again the same night adds nothing", n1["taken"] == 0 and n1["already"] >= 1, n1)
        check("outside the first hour of the day it records nothing (it would describe the middle of the day)", n2["taken"] == 0 and n2["skipped_late"] >= 1, n2)
        sod = await snaps.start_of_today(db, SimpleNamespace(entry_segment_id=everyone.id, timezone="Australia/Perth"), at(D, 10))
        check("that record is then what 'already qualifying today' means", sod is not None and alpha_key in sod and bravo_key in sod, sod)
        none_yet = await snaps.start_of_today(db, SimpleNamespace(entry_segment_id=everyone.id, timezone="Australia/Perth"), at(D + dt.timedelta(days=2), 10))
        check("a day with no record gives no answer", none_yet is None)
        src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app/jobs/scheduler.py")).read()
        check("the hourly job that takes the record is scheduled", 'id="comms_entry_snapshots_tick"' in src)

    print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
