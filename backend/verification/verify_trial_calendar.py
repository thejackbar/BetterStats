"""Trial Summary, Calendar view, through the shipped services and route bodies against a real Postgres.

    createdb verify_trial_calendar
    VERIFY_DATABASE_URL=postgresql+asyncpg://.../verify_trial_calendar \\
        python -m verification.verify_trial_calendar

The ask: a calendar of every listed trial showing the day it started, the days it has run, the days
it still has, each campaign email and each one-off BetterComms email we sent the club (with the
recipient count and the template or step name), the setup steps its own people finished (never one
of our super admins) and the days they used the admin. A control run on the previous commit has no
calendar service and no dated detected steps: it must REPORT both, not crash.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import os
import sys
import uuid

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models.db import Base, ClubMembership, CommsCampaign, CommsContact, CommsRecipient, Organisation, OrgModuleSubscription, User
from app.services.comms_sequence_ddl import STATEMENTS as SEQUENCE_DDL

try:
    from app.services import trial_calendar as tc
except ImportError:  # the control run: the previous commit has no calendar
    tc = None
try:
    from app.routers.trial_summary import get_trial_calendar
except ImportError:
    get_trial_calendar = None

DB_URL = os.environ.get("VERIFY_DATABASE_URL", "postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/verify_trial_calendar")
UTC = dt.timezone.utc
NOW = dt.datetime(2026, 12, 16, 4, 0, tzinfo=UTC)          # midday Wednesday 16 Dec in Perth
START, END = dt.date(2026, 12, 1), dt.date(2026, 12, 31)
PASS: list[str] = []
FAIL: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    (PASS if ok else FAIL).append(name if ok else f"{name} — {detail}")
    print(f"  {'PASS' if ok else 'FAIL'}  {name}{'' if ok else f'  ({detail})'}")


def at(month, day, hour=2, minute=0):
    return dt.datetime(2026, month, day, hour, minute, tzinfo=UTC)


# Copied column for column from the lifespan in app/main.py (raw-SQL tables create_all never makes).
AUDIT_DDL = """CREATE TABLE IF NOT EXISTS audit_logs (
    id SERIAL PRIMARY KEY, created_at TIMESTAMPTZ DEFAULT NOW(), org_id UUID NOT NULL, user_id UUID,
    action TEXT NOT NULL, target_type TEXT, target_id TEXT, details JSONB DEFAULT '{}')"""
USAGE_DDL = """CREATE TABLE IF NOT EXISTS usage_events (
    id BIGSERIAL PRIMARY KEY, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), event_type TEXT NOT NULL DEFAULT 'api',
    method TEXT NOT NULL DEFAULT 'GET', path TEXT NOT NULL DEFAULT '/', route TEXT, status INTEGER NOT NULL DEFAULT 0,
    duration_ms INTEGER, user_id UUID, org_id UUID, ip_hash TEXT, user_agent TEXT, referer TEXT, metadata JSONB DEFAULT '{}',
    visitor_id UUID, utm_source TEXT, utm_medium TEXT, utm_campaign TEXT, utm_content TEXT, utm_id TEXT, click_id TEXT,
    traffic_source TEXT, landing_path TEXT, country TEXT, time_on_page_ms INTEGER)"""
# The wizard's detectors read these three raw tables; only the columns they read.
WIZARD_RAW = [
    "CREATE TABLE IF NOT EXISTS merge_logs (id SERIAL PRIMARY KEY, org_id UUID, undone_at TIMESTAMPTZ)",
    "CREATE TABLE IF NOT EXISTS grade_merge_logs (id SERIAL PRIMARY KEY, org_id UUID, undone_at TIMESTAMPTZ)",
    "CREATE TABLE IF NOT EXISTS player_achievements (id SERIAL PRIMARY KEY, org_id UUID)",
]


def day(cal, org, iso):
    return (((cal or {}).get("clubs") or {}).get(str(org.id)) or {}).get("days", {}).get(iso) or {}


async def main() -> int:
    engine = create_async_engine(DB_URL)
    async with engine.begin() as conn:
        await conn.execute(text("DROP SCHEMA public CASCADE"))
        await conn.execute(text("CREATE SCHEMA public"))
        await conn.run_sync(Base.metadata.create_all)
        for ddl in ["DROP TABLE IF EXISTS usage_events", USAGE_DDL, "DROP TABLE IF EXISTS audit_logs", AUDIT_DDL,
                    *WIZARD_RAW, *SEQUENCE_DDL]:
            await conn.execute(text(ddl))
    Session = async_sessionmaker(engine, expire_on_commit=False)

    async with Session() as db:
        def org(name, **kw):
            o = Organisation(id=uuid.uuid4(), name=name, slug=name.lower().replace(" ", "-"), is_active=True, **kw)
            db.add(o)
            return o

        def sub(o, module, status, *, started=None, ends=None):
            db.add(OrgModuleSubscription(id=uuid.uuid4(), organisation_id=o.id, module_key=module, status=status,
                                         trial_started_at=started, trial_ends_at=ends))

        def user(name, email):
            u = User(id=uuid.uuid4(), username=name, email=email, password_hash="x", display_name=name.title(),
                     failed_login_count=0)
            db.add(u)
            return u

        def member(u, o, role="club_admin", primary=False):
            db.add(ClubMembership(id=uuid.uuid4(), user_id=u.id, club_id=o.id, role=role, is_primary_admin=primary))

        outreach = org("BetterCricket Outreach", is_marketing_outreach=True)
        hq = org("HQ")
        alpha = org("Alpha CC", signup_source="self_serve_organic")       # on trial, 10 Dec to 24 Dec
        bravo = org("Bravo CC", signup_source="self_serve_organic")       # trial ended 4 Dec
        charlie = org("Charlie CC", stripe_subscription_id="sub_c")       # paying, trial over in November
        delta = org("Delta CC")                                           # open-ended trial we started
        echo = org("Echo CC")                                             # never trialled: not listed
        await db.flush()
        sub(alpha, "core", "trial", started=at(12, 10), ends=at(12, 24))
        sub(bravo, "core", "trial", started=at(11, 20), ends=at(12, 4))
        sub(charlie, "core", "active", started=at(11, 1), ends=at(11, 15))
        sub(delta, "core", "trial", started=at(12, 14), ends=None)
        sub(echo, "core", "active")

        admin = user("alphaadmin", "Admin@Alpha.example")
        helper = user("alphahelper", "helper@alpha.example")
        staff = user("hq", "hq@bettersports.example")
        await db.flush()
        member(admin, alpha, primary=True)
        member(helper, alpha, role="selector")
        member(staff, alpha, role="super_admin")                          # our super admin, seated at the club

        async def directory_club(o):
            i = uuid.uuid4()
            await db.execute(text("INSERT INTO marketing_clubs (id, grassroots_guid, name, existing_org_id) VALUES (:i, :g, :n, :o)"),
                             {"i": i, "g": f"g-{i}", "n": o.name, "o": o.id})
            return i
        mc_alpha = await directory_club(alpha)
        mc_echo = await directory_club(echo)

        def contact(o, email, mc=None):
            c = CommsContact(id=uuid.uuid4(), organisation_id=o.id, email=email, source="manual", marketing_club_id=mc)
            db.add(c)
            return c
        sec = contact(outreach, "sec@alpha.example", mc_alpha)
        pres = contact(outreach, "pres@alpha.example", mc_alpha)
        loose = contact(outreach, "admin@alpha.example")                  # no Directory link: matched as a member
        hqc = contact(outreach, "hq@bettersports.example")                # our own super admin
        echoc = contact(outreach, "sec@echo.example", mc_echo)
        own = contact(alpha, "admin@alpha.example")
        await db.flush()

        # ── campaign steps (BetterComms Campaigns) ──────────────────────────────────────────
        seq_id = uuid.uuid4()
        await db.execute(text("INSERT INTO comms_sequences (id, organisation_id, name, status) VALUES (:i, :o, 'Trial journey', 'active')"),
                         {"i": seq_id, "o": outreach.id})
        enr = {}
        for o, mc in ((alpha, mc_alpha), (echo, mc_echo)):
            enr[o.name] = uuid.uuid4()
            await db.execute(text("INSERT INTO comms_sequence_enrolments (id, sequence_id, organisation_id, unit_key, marketing_club_id) "
                                  "VALUES (:i, :s, :o, :k, :mc)"), {"i": enr[o.name], "s": seq_id, "o": outreach.id, "k": f"mc:{mc}", "mc": mc})
        step_camp = CommsCampaign(id=uuid.uuid4(), organisation_id=outreach.id, subject="Welcome to your trial", name="Trial journey · step 1",
                                  status="sent", sent_at=at(12, 10, 3))
        db.add(step_camp)
        await db.flush()

        async def seq_event(o, when, step, step_name, tpl, etype="sent", camp=None, c=None):
            await db.execute(text("INSERT INTO comms_sequence_events (id, sequence_id, enrolment_id, organisation_id, step, step_name, event_type, "
                                  "template_name, created_at, campaign_id, contact_id) VALUES (:id, :s, :e, :o, :st, :sn, :t, :tn, :at, :camp, :c)"),
                             {"id": uuid.uuid4(), "s": seq_id, "e": enr[o.name], "o": outreach.id, "st": step, "sn": step_name, "t": etype, "tn": tpl,
                              "at": when, "camp": camp, "c": c})
        await seq_event(alpha, at(12, 10, 3), 0, "Day 0: Welcome", "Trial welcome, getting started", camp=step_camp.id, c=sec.id)
        await seq_event(alpha, at(12, 10, 3), 0, "Day 0: Welcome", "Trial welcome, getting started", camp=step_camp.id, c=pres.id)
        await seq_event(alpha, at(12, 10, 3), 0, "Day 0: Welcome", "Trial welcome, getting started", etype="failed")
        # 15:30 UTC on 13 Dec is 23:30 in Perth (13th) but 02:30 on the 14th in Melbourne.
        await seq_event(alpha, at(12, 13, 15, 30), 1, "Day 3: Your history", "Bring in your old seasons")
        await seq_event(alpha, at(11, 30, 16, 30), 9, "Early bird", "Before December")     # 1 Dec 00:30 Perth
        await seq_event(alpha, at(12, 31, 16, 30), 9, "New year", "Happy new year")         # 1 Jan 00:30 Perth
        await seq_event(echo, at(12, 10, 3), 0, "Day 0: Welcome", "Trial welcome, getting started")
        # The campaign step also wrote recipients on its comms_campaigns row: they must not show twice.
        for c in (sec, pres):
            db.add(CommsRecipient(id=uuid.uuid4(), campaign_id=step_camp.id, organisation_id=outreach.id, contact_id=c.id,
                                  email=c.email, status="sent", sent_at=at(12, 10, 3)))

        # ── one-off BetterComms emails ───────────────────────────────────────────────────
        news = CommsCampaign(id=uuid.uuid4(), organisation_id=outreach.id, subject="What's new in December", name="December newsletter",
                             status="sent", sent_at=at(12, 4, 1))
        webinar = CommsCampaign(id=uuid.uuid4(), organisation_id=outreach.id, subject="Webinar: selection night", name="  ",
                                status="sent", sent_at=at(12, 11, 9))
        theirs = CommsCampaign(id=uuid.uuid4(), organisation_id=alpha.id, subject="Alpha's own newsletter", name="Our news",
                               status="sent", sent_at=at(12, 5, 1))
        db.add_all([news, webinar, theirs])
        await db.flush()

        def rcpt(camp, c, status="sent", sent=None):
            db.add(CommsRecipient(id=uuid.uuid4(), campaign_id=camp.id, organisation_id=camp.organisation_id, contact_id=c.id,
                                  email=c.email, status=status, sent_at=sent))
        rcpt(news, sec, sent=at(12, 4, 1))
        rcpt(news, pres, status="failed")
        rcpt(news, loose, sent=at(12, 4, 1))
        rcpt(news, hqc, sent=at(12, 4, 1))
        rcpt(news, echoc, sent=at(12, 4, 1))
        rcpt(webinar, sec)                                                # no per-recipient time: the email's own
        rcpt(theirs, own, sent=at(12, 5, 1))

        # ── setup steps ─────────────────────────────────────────────────────────────────
        async def log(o, action, step, when, who=None):
            await db.execute(text("INSERT INTO audit_logs (org_id, user_id, action, target_type, target_id, created_at) "
                                  "VALUES (:o, :u, :a, 'wizard_step', :s, :at)"),
                             {"o": o.id, "u": who.id if who else None, "a": action, "s": step, "at": when})
        await log(alpha, "setup_wizard_step_done", "branding", at(12, 11), admin)
        await log(alpha, "setup_wizard_step_done", "branding", at(12, 15), admin)          # again: first one counts
        await log(alpha, "setup_wizard_step_done", "invite_admin", at(12, 12), staff)      # our work: hidden
        await log(alpha, "setup_wizard_step_detected", "full_rebuild", at(12, 12, 6))
        await log(alpha, "setup_wizard_step_done", "sponsors", at(11, 20), admin)          # before the window
        await log(alpha, "setup_wizard_step_skipped", "squads", at(12, 13), admin)         # a skip is not done

        # ── admin use ────────────────────────────────────────────────────────────────────
        for who, when, path in ((admin, at(12, 13, 15, 30), "/admin/selection"), (admin, at(12, 13, 15, 40), "/admin/selection/board"),
                                (helper, at(12, 13, 15, 45), "/admin/players"), (admin, at(12, 14, 2), "/admin/fees?x=1"),
                                *[(staff, at(12, 13, 3), "/admin/settings")] * 6):
            await db.execute(text("INSERT INTO usage_events (created_at, event_type, path, user_id) VALUES (:at, 'page_view', :p, :u)"),
                             {"at": when, "p": path, "u": who.id})
        await db.commit()

        print("\nThe Calendar payload")
        if tc is None:
            check("a calendar service exists (services/trial_calendar.py)", False, "missing: the Calendar view has nothing to read")
            cal = None
        else:
            cal = await tc.build_calendar(db, START, END, now=NOW)
            check("the window and today are Perth days", (cal["start"], cal["end"], cal["today"]) == ("2026-12-01", "2026-12-31", "2026-12-16"),
                  str((cal["start"], cal["end"], cal["today"])))
        listed = set((cal or {}).get("clubs", {}))
        check("lists exactly the clubs the list holds", listed == {str(o.id) for o in (alpha, bravo, charlie, delta)},
              f"got {sorted(listed)}")
        check("...a club that never trialled is not listed, even though we emailed it", str(echo.id) not in listed or not listed,
              "Echo CC listed")
        check("...and the listing can hold a club (control for the line above)", str(alpha.id) in listed, "Alpha missing")

        trial = lambda o: (((cal or {}).get("clubs") or {}).get(str(o.id)) or {}).get("trial") or {}
        check("a running trial: its start and the list's end date", (trial(alpha).get("start"), trial(alpha).get("end")) == ("2026-12-10", "2026-12-24"),
              str(trial(alpha)))
        check("an ended trial ends on the list's ended date", trial(bravo).get("end") == "2026-12-04" and trial(bravo).get("end_from") == "list",
              str(trial(bravo)))
        check("a paying club with its trial over: the latest module trial end, marked as such",
              trial(charlie).get("end") == "2026-11-15" and trial(charlie).get("end_from") == "latest_module_trial", str(trial(charlie)))
        check("an open-ended trial has no end and says so", trial(delta).get("end") is None and trial(delta).get("open_ended") is True,
              str(trial(delta)))

        print("\nEmails")
        e10 = day(cal, alpha, "2026-12-10").get("emails") or []
        camp10 = [e for e in e10 if e.get("kind") == "campaign"]
        check("a campaign step shows on its day with its recipients (failed sends not counted)",
              len(camp10) == 1 and camp10[0]["recipients"] == 2 and camp10[0]["step_name"] == "Day 0: Welcome"
              and camp10[0]["template_name"] == "Trial welcome, getting started", str(e10))
        check("...the campaign step's own comms_campaigns row is not counted again as a one-off",
              not [e for e in e10 if e.get("kind") == "one_off"], str(e10))
        check("a send at 23:30 Perth is on that Perth day, not Melbourne's next day",
              [e.get("step_name") for e in day(cal, alpha, "2026-12-13").get("emails") or []] == ["Day 3: Your history"]
              and not day(cal, alpha, "2026-12-14").get("emails"), f"13th {day(cal, alpha, '2026-12-13').get('emails')}, 14th {day(cal, alpha, '2026-12-14').get('emails')}")
        check("the window's edges are Perth midnights (00:30 on 1 Dec in, 00:30 on 1 Jan out)",
              [e.get("step_name") for e in day(cal, alpha, "2026-12-01").get("emails") or []] == ["Early bird"]
              and not any(e.get("step_name") == "New year" for d in ((cal or {}).get("clubs", {}).get(str(alpha.id), {}).get("days", {})).values()
                          for e in d["emails"]), str(day(cal, alpha, "2026-12-01")))
        e4 = day(cal, alpha, "2026-12-04").get("emails") or []
        check("a one-off email counts the Directory contact and the club member, not the failed send or our super admin",
              len(e4) == 1 and e4[0].get("kind") == "one_off" and e4[0]["recipients"] == 2 and e4[0]["name"] == "December newsletter", str(e4))
        e11 = day(cal, alpha, "2026-12-11").get("emails") or []
        check("a one-off email with a blank name is named by its subject, dated by the email's send time",
              [e.get("name") for e in e11] == ["Webinar: selection night"], str(e11))
        check("the club's own newsletter to its members is never one of ours", not day(cal, alpha, "2026-12-05").get("emails"),
              str(day(cal, alpha, "2026-12-05")))
        check("one-off emails are readable when an outreach org is designated", (cal or {}).get("one_off_emails_readable") is True, str((cal or {}).get("one_off_emails_readable")))

        print("\nSetup steps")
        s11 = day(cal, alpha, "2026-12-11").get("steps") or []
        check("a step the club ticked shows on the first day it was done, by its title",
              [(s["key"], s["how"]) for s in s11] == [("branding", "ticked")] and s11[0]["title"] == "Logo, colours and player names", str(s11))
        check("...not again on a later tick", not day(cal, alpha, "2026-12-15").get("steps"), str(day(cal, alpha, "2026-12-15").get("steps")))
        s12 = day(cal, alpha, "2026-12-12").get("steps") or []
        check("a step found done by the wizard shows as found, and our super admin's tick is hidden",
              [(s["key"], s["how"]) for s in s12] == [("full_rebuild", "found")], str(s12))
        check("a skip is not a step done", not day(cal, alpha, "2026-12-13").get("steps"), str(day(cal, alpha, "2026-12-13").get("steps")))

        print("\nAdmin use")
        a13 = day(cal, alpha, "2026-12-13").get("activity") or {}
        check("page views by the club's own people on a Perth day, never a super admin's",
              (a13.get("views"), a13.get("people")) == (3, 2), str(a13))
        check("...with the areas they used most", a13.get("areas") == ["selection", "players"], str(a13.get("areas")))
        check("a day with no use has no activity", day(cal, alpha, "2026-12-12").get("activity") is None, str(day(cal, alpha, "2026-12-12")))

        print("\nThe route")
        if get_trial_calendar is None:
            check("GET /club-admin/super/trial-summary/calendar exists", False, "missing")
        else:
            r = await get_trial_calendar(start=START, end=END, _=staff, db=db)
            check("the route returns the calendar", str(alpha.id) in r["clubs"], str(list(r)))
            for bad, why in (((END, START), "end before start"), ((START, START + dt.timedelta(days=70)), "too wide")):
                try:
                    await get_trial_calendar(start=bad[0], end=bad[1], _=staff, db=db)
                    check(f"a bad window is refused ({why})", False, "accepted")
                except HTTPException as e:
                    check(f"a bad window is refused ({why})", e.status_code == 400, str(e.status_code))

        print("\nThe wizard dates the steps it finds done")
        from app.routers import onboarding_wizard as ow
        delta.website_enabled = True
        await db.commit()
        await ow.get_flow(club=delta, db=db)
        await ow.get_flow(club=delta, db=db)                              # a second open finds nothing new
        rows = (await db.execute(text("SELECT target_id, user_id FROM audit_logs WHERE org_id = :o AND action = 'setup_wizard_step_detected'"),
                                 {"o": delta.id})).all()
        check("opening the Setup page logs each newly found step once, with no user", [(r[0], r[1]) for r in rows] == [("website", None)],
              str(rows))
        stored = (await db.execute(text("SELECT completed_steps FROM onboarding_wizard_state WHERE organisation_id = :o"), {"o": delta.id})).scalar()
        check("...and the step is still saved as done", "website" in (stored or []), str(stored))
        if tc is not None:
            cal2 = await tc.build_calendar(db, START, END, now=dt.datetime.now(UTC))
            found = [s for d in cal2["clubs"][str(delta.id)]["days"].values() for s in d["steps"]]
            today = tc.local_day(dt.datetime.now(UTC)).isoformat()
            in_window = START.isoformat() <= today <= END.isoformat()
            check("...and the calendar places it" + ("" if in_window else " (skipped: today is outside December 2026)"),
                  (not in_window) or [(s["key"], s["how"]) for s in found] == [("website", "found")], str(found))

    await engine.dispose()
    print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
    for f in FAIL:
        print("  FAIL", f)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
