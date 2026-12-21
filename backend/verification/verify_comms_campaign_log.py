"""Campaigns: the campaign log.

Asked for: a full, searchable log of which clubs and contacts received which email, from which template and
segment, each date, searchable by date, date range, club, contact, template and segment.

Drives the shipped engine and route bodies against a real Postgres. Time is passed in as the engine's ``now``.

    python -m verification.verify_comms_campaign_log
    VERIFY_CONTROL=no_log python -m verification.verify_comms_campaign_log   # log route absent: must FAIL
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


if CONTROL == "no_log":
    for _n in ("campaign_log", "campaign_log_csv"):
        if hasattr(rt, _n):
            delattr(rt, _n)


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


        # A segment that picks a different template for Alpha's contacts only.
        picked = CommsSegment(id=uuid.uuid4(), organisation_id=outreach.id, name="Alpha picks", definition={"match": "all", "rules": []})
        db.add(picked)
        await db.flush()
        from sqlalchemy import select as _s
        for c in (await db.execute(_s(CommsContact).where(CommsContact.email.like("%.alpha@club.test")))).scalars():
            db.add(CommsSegmentMember(segment_id=picked.id, contact_id=c.id))
        await db.commit()

        def step(name, days, variants, mode=None):
            return {"name": name, "anchor": "enrolment", "offset_days": days, "recipient_mode": mode, "recipient_roles": [],
                    "variants": variants}

        body = rt.SequenceIn(
            name="Log test", goal_kind="none", entry_segment_id=str(everyone.id), recipient_mode="primary_admin",
            schedule_mode="rolling", send_time="09:00", timezone="Australia/Adelaide",
            steps=[step("Welcome", 0, [{"template_id": str(tpls["One"].id), "segment_id": str(picked.id)},
                                       {"template_id": str(tpls["Two"].id)}]),
                   step("Follow up", 3, [{"template_id": str(tpls["Three"].id)}], "club_admins")])
        created = await rt.create_sequence(body, ctx=ctx, db=db)
        sid = created["id"]
        await rt.activate_sequence(sid, rt.ActivateIn(include_existing=True), ctx=ctx, db=db)
        prov = FakeProvider()
        await db.commit()
        await eng.run_sequence(uuid.UUID(sid), provider=prov)
        await eng.run_sequence(uuid.UUID(sid), provider=prov, now=now0 + dt.timedelta(days=4))
        # The engine stamps events with the wall clock, so place the follow-ups where the clock said they went: 4 days on.
        await db.execute(text("UPDATE comms_sequence_events SET created_at = created_at + interval '4 days' "
                              "WHERE sequence_id = :s AND step_name = 'Follow up'"), {"s": sid})
        await db.commit()

        EMPTY = {"total": -1, "rows": [], "totals": {"sent": -1, "failed": -1, "skipped": -1, "clubs": -1, "contacts": -1}, "facets": {"templates": [], "steps": [], "segments": []}}

        async def log(**kw):
            if not hasattr(rt, "campaign_log"):
                return EMPTY  # control run: no log route, so every check below must report a failure rather than crash
            return await rt.campaign_log(sid, ctx=ctx, db=db, **{"date_from": "", "date_to": "", "club": "", "contact": "",
                                         "template": "", "segment": "", "step": "", "result": "", "limit": 200, "offset": 0, **kw})

        print("\n── Log ──")
        if not hasattr(rt, "campaign_log"):
            check("the log route exists", False, "absent")
            print(f"\n{len(PASS)} passed, {len(FAIL)} failed (control run: everything else depends on the log route)")
            return 1
        allr = await log()
        check("the log lists every email: 2 welcomes + 4 follow-ups", allr["total"] == 6 and allr["totals"]["sent"] == 6, allr["totals"])
        check("totals count clubs and contacts", allr["totals"]["clubs"] == 2 and allr["totals"]["contacts"] == 4, allr["totals"])
        r0 = allr["rows"][0]
        check("each row names club, contact, email, step, template, result",
              all(r0.get(k) for k in ("club", "contact_name", "email", "step_name", "template", "result", "at")), r0)
        check("newest first", [r["at"] for r in allr["rows"]] == sorted((r["at"] for r in allr["rows"]), reverse=True))
        welcomes = {r["club"]: r for r in allr["rows"] if r["step_name"] == "Welcome"}
        check("the template row's segment is recorded: Alpha's welcome came through the segment, Bravo's the default row",
              welcomes["Alpha CC"]["segment"] == "Alpha picks" and welcomes["Alpha CC"]["template"] == "One"
              and welcomes["Bravo CC"]["segment"] is None and welcomes["Bravo CC"]["template"] == "Two",
              {k: (v["segment"], v["template"]) for k, v in welcomes.items()})
        check("the entry segment is recorded", all(r["entry_segment"] == "All trials" for r in allr["rows"]), r0)
        check("delivery status is shown for sent emails", all(r["delivery"] for r in allr["rows"]), r0)

        print("\n── Filters ──")
        check("club filter", (await log(club="alph"))["total"] == 3 and all(r["club"] == "Alpha CC" for r in (await log(club="alph"))["rows"]))
        check("contact filter by email", (await log(contact="second.bravo"))["total"] == 1)
        check("contact filter by name", (await log(contact="Alpha President"))["total"] == 0)
        check("template filter", (await log(template="Three"))["total"] == 4 and (await log(template="One"))["total"] == 1)
        sg = await log(segment="Alpha picks")
        check("segment filter matches the template row's segment (Alpha welcome) ", any(r["step_name"] == "Welcome" and r["club"] == "Alpha CC" for r in sg["rows"]), sg["total"])
        check("segment filter also matches the entry segment", (await log(segment="All trials"))["total"] == 6)
        check("segment filter that matches nothing is empty", (await log(segment="Nope"))["total"] == 0)
        check("step filter", (await log(step="Welcome"))["total"] == 2 and (await log(step="Follow up"))["total"] == 4)
        check("result filter", (await log(result="sent"))["total"] == 6 and (await log(result="failed"))["total"] == 0)
        check("filters combine", (await log(club="Bravo", step="Follow up"))["total"] == 2)
        check("paging keeps the total", (lambda p: p["total"] == 6 and len(p["rows"]) == 2)(await log(limit=2, offset=0)))
        check("facets list templates, steps and segments",
              set(allr["facets"]["templates"]) == {"One", "Two", "Three"} and allr["facets"]["steps"] == ["Welcome", "Follow up"]
              and set(allr["facets"]["segments"]) == {"All trials", "Alpha picks"}, allr["facets"])

        check("the log reports Perth time even for an Adelaide campaign", allr["timezone"] == "Australia/Perth", allr["timezone"])
        print("\n── Dates (always Perth time) ──")
        perth = dt.timezone(dt.timedelta(hours=8))
        d_first = allr["rows"][-1]["at"]
        first_local = dt.datetime.fromisoformat(d_first.replace("Z", "+00:00")).astimezone(perth).date()
        last_local = dt.datetime.fromisoformat(allr["rows"][0]["at"].replace("Z", "+00:00")).astimezone(perth).date()
        check("from/to on the first day returns only that day", (await log(date_from=str(first_local), date_to=str(first_local)))["total"] == 2,
              (await log(date_from=str(first_local), date_to=str(first_local)))["total"])
        check("a range covering both days returns everything", (await log(date_from=str(first_local), date_to=str(last_local)))["total"] == 6)
        check("a day before the campaign is empty", (await log(date_to=str(first_local - dt.timedelta(days=1))))["total"] == 0)
        check("from alone is open ended", (await log(date_from=str(last_local)))["total"] == 4)
        for bad in ({"date_from": "9/12/2026"}, {"result": "bounced"}, {"date_from": "2026-12-10", "date_to": "2026-12-01"}):
            try:
                await log(**bad)
                check(f"bad filter {bad} is a 422", False, "no error")
            except HTTPException as e:
                check(f"bad filter {bad} is a 422", e.status_code == 422, e.status_code)

        print("\n── CSV ──")
        if not hasattr(rt, "campaign_log_csv"):
            check("the CSV route exists", False, "absent")
            print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
            return 1
        resp = await rt.campaign_log_csv(sid, ctx=ctx, db=db, **{"date_from": "", "date_to": "", "club": "Bravo", "contact": "",
                                         "template": "", "segment": "", "step": "", "result": ""})
        txt = resp.body.decode()
        lines = txt.strip().splitlines()
        check("CSV has a header and one line per filtered email", len(lines) == 1 + 3, lines[:2])
        check("CSV is a download named for the campaign", "log-test-log.csv" in resp.headers["content-disposition"], resp.headers)
        check("CSV carries the template and segment columns", "Template" in lines[0] and "Entry segment" in lines[0] and "Two" in txt)
        # A contact name that a spreadsheet would run as a formula is quoted.
        evil = await db.execute(select(CommsContact).where(CommsContact.email == "president.bravo@club.test"))
        c = evil.scalars().first()
        from app.models.db import CommsSequenceEvent as V
        ev = (await db.execute(select(V).where(V.sequence_id == uuid.UUID(sid), V.event_type == "sent"))).scalars().first()
        ev.contact_name = "=HYPERLINK(\"http://x\")"
        await db.commit()
        txt2 = (await rt.campaign_log_csv(sid, ctx=ctx, db=db, **{"date_from": "", "date_to": "", "club": "", "contact": "",
                                          "template": "", "segment": "", "step": "", "result": ""})).body.decode()
        d0, t0 = lines[1].split(",")[:2]
        want = dt.datetime.fromisoformat(next(r for r in allr["rows"] if r["club"] == "Bravo CC")["at"].replace("Z", "+00:00")).astimezone(perth)
        check("CSV date and time are Perth hh:mm", (d0, t0) == (want.strftime("%Y-%m-%d"), want.strftime("%H:%M")), (d0, t0, want))
        check("a formula-looking cell is neutralised", "'=HYPERLINK" in txt2 and ",=HYPERLINK" not in txt2)

    print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
