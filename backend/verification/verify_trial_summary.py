"""Better HQ > Reporting > Trial Summary, through the shipped service against a real Postgres.

    createdb verify_trial_summary
    VERIFY_DATABASE_URL=postgresql+asyncpg://.../verify_trial_summary \\
        python -m verification.verify_trial_summary

The ask: one table of every club that signed up, showing when, what it is trialling, how much it
has used the platform and when its trial ends, so new sign-ups and trials about to end can be
followed up. A control run on the previous commit has no service and must REPORT, not crash.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import os
import sys
import uuid

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.auth import modules as mods
from app.models.db import (Base, ClubMembership, CommsContact, MarketingClubContact, OnboardingWizardState, Organisation,
                           OrgModuleSubscription, Player, SyncRun, User)

try:
    from app.services import trial_summary as ts
except ImportError:  # the control run: the previous commit has no such module
    ts = None

DB_URL = os.environ.get("VERIFY_DATABASE_URL", "postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/verify_trial_summary")
NOW = dt.datetime.now(dt.timezone.utc)
D = dt.timedelta(days=1)
PASS: list[str] = []
FAIL: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    (PASS if ok else FAIL).append(name if ok else f"{name} — {detail}")
    print(f"  {'PASS' if ok else 'FAIL'}  {name}{'' if ok else f'  ({detail})'}")


USAGE_DDL = """CREATE TABLE IF NOT EXISTS usage_events (
    id BIGSERIAL PRIMARY KEY, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), event_type TEXT NOT NULL DEFAULT 'api',
    method TEXT NOT NULL DEFAULT 'GET', path TEXT NOT NULL DEFAULT '/', route TEXT, status INTEGER NOT NULL DEFAULT 0,
    duration_ms INTEGER, user_id UUID, org_id UUID, ip_hash TEXT, user_agent TEXT, referer TEXT, metadata JSONB DEFAULT '{}',
    visitor_id UUID, utm_source TEXT, utm_medium TEXT, utm_campaign TEXT, utm_content TEXT, utm_id TEXT, click_id TEXT,
    traffic_source TEXT, landing_path TEXT, country TEXT, time_on_page_ms INTEGER)"""


async def main() -> int:
    engine = create_async_engine(DB_URL)
    async with engine.begin() as conn:
        await conn.execute(text("DROP SCHEMA public CASCADE"))
        await conn.execute(text("CREATE SCHEMA public"))
        await conn.run_sync(Base.metadata.create_all)
        await conn.execute(text("DROP TABLE IF EXISTS usage_events"))
        await conn.execute(text(USAGE_DDL))
    Session = async_sessionmaker(engine, expire_on_commit=False)

    async with Session() as db:
        def org(name, **kw):
            o = Organisation(id=uuid.uuid4(), name=name, slug=name.lower().replace(" ", "-"), is_active=True, **kw)
            db.add(o)
            return o

        def sub(o, module, status, *, started=None, ends=None):
            db.add(OrgModuleSubscription(id=uuid.uuid4(), organisation_id=o.id, module_key=module, status=status,
                                         trial_started_at=started, trial_ends_at=ends))

        def user(name, email, last_login=None):
            u = User(id=uuid.uuid4(), username=name, email=email, password_hash="x", display_name=name.title(),
                     failed_login_count=0, last_login_at=last_login)
            db.add(u)
            return u

        def member(u, o, role="club_admin", primary=False):
            db.add(ClubMembership(id=uuid.uuid4(), user_id=u.id, club_id=o.id, role=role, is_primary_admin=primary))

        soon = org("Soon CC", signup_source="self_serve_ad",
                   signup_attribution={"utm_source": "bettercricket", "utm_medium": "email", "utm_id": "SOON1", "has_signal": True})
        later = org("Later CC")                                           # put on a trial by us
        lapsed = org("Lapsed CC", signup_source="self_serve_organic")
        paying = org("Paying CC", stripe_subscription_id="sub_x")
        archived = org("Archived CC", archived_at=NOW - 2 * D)
        open_ended = org("Open CC")
        never = org("Never Trialled CC")                                  # not a sign-up, not a trial
        quiet = org("Quiet CC", signup_source="self_serve_organic")       # no member with an email
        await db.flush()

        sub(soon, "core", "trial", started=NOW - 12 * D, ends=NOW + 2 * D)
        sub(soon, "select", "trial", started=NOW - 12 * D, ends=NOW + 2 * D)
        sub(later, "core", "trial", started=NOW - 4 * D, ends=NOW + 10 * D)
        sub(lapsed, "core", "trial", started=NOW - 30 * D, ends=NOW - 16 * D)
        sub(paying, "core", "active", started=NOW - 60 * D, ends=NOW - 46 * D)
        sub(paying, "iq", "trial", started=NOW - 3 * D, ends=NOW + 11 * D)
        sub(archived, "core", "trial", started=NOW - 10 * D, ends=NOW + 4 * D)
        sub(open_ended, "core", "trial", started=NOW - 1 * D, ends=None)
        sub(never, "core", "active")
        sub(quiet, "core", "trial", started=NOW - 2 * D, ends=NOW + 12 * D)
        for name, o, at in (("k-soon", soon, NOW - 12 * D), ("k-lapsed", lapsed, NOW - 30 * D), ("k-quiet", quiet, NOW - 2 * D)):
            await db.execute(text("INSERT INTO self_serve_idempotency_keys (idempotency_key, email, status, org_id, created_at) "
                                  "VALUES (:k, 'x@x.example', 'completed', :o, :at)"), {"k": name, "o": o.id, "at": at})

        admin = user("soonadmin", "admin@soon.example", NOW - 1 * D)
        helper = user("soonhelper", "helper@soon.example", NOW - 3 * D)
        staff = user("hq", "hq@bettersports.example", NOW)
        hq = org("HQ")
        await db.flush()
        member(admin, soon, primary=True)
        member(helper, soon, role="selector")
        member(staff, hq, role="super_admin")
        staff.active_club_id = soon.id                                    # a super admin looking at the club
        quiet_user = User(id=uuid.uuid4(), username="quietone", email=None, password_hash="x", failed_login_count=0)
        db.add(quiet_user)
        await db.flush()
        member(quiet_user, quiet)
        mc = await db.execute(text("INSERT INTO marketing_clubs (id, grassroots_guid, name, existing_org_id) VALUES (:i, 'g-q', 'Quiet CC', :o) RETURNING id"),
                              {"i": uuid.uuid4(), "o": quiet.id})
        db.add(MarketingClubContact(id=uuid.uuid4(), marketing_club_id=mc.scalar(), full_name="Quiet Secretary",
                                    email="sec@quiet.example", role_rank=1, source="playhq"))

        # Activity: the admin on three days (two inside the last 7), mostly selection; the helper once;
        # the super admin a lot (must not count).
        for who, ago, path in ((admin, 9 * D, "/admin/selection"), (admin, 2 * D, "/admin/selection/board"),
                               (admin, 2 * D, "/admin/players"), (admin, 1 * D, "/admin/selection?x=1"),
                               (helper, 1 * D, "/admin/availability")) + tuple((staff, 1 * D, "/admin/fees") for _ in range(20)):
            await db.execute(text("INSERT INTO usage_events (created_at, event_type, path, user_id) VALUES (:at, 'page_view', :p, :u)"),
                             {"at": NOW - ago, "p": path, "u": who.id})
        for i in range(3):
            db.add(Player(id=uuid.uuid4(), name=f"P{i}", organisation_id=soon.id))
        db.add(SyncRun(id=uuid.uuid4(), org_id=soon.id, kind="full", status="success", completed_at=NOW - 11 * D, stats={}))

        # ── the Club column, Signed up and Activity details ─────────────────────────────────────
        def person(first, last, email, *, display=None, username=None):
            u = User(id=uuid.uuid4(), username=username or f"{first}{last}".lower(), email=email, password_hash="x",
                     display_name=display, first_name=first, last_name=last, failed_login_count=0)
            db.add(u)
            return u

        async def directory(o, *contacts, suburb=None, state=None):
            mcid = uuid.uuid4()
            await db.execute(text("INSERT INTO marketing_clubs (id, grassroots_guid, name, existing_org_id, suburb, state) "
                                  "VALUES (:i, :g, :n, :o, :sub, :st)"),
                             {"i": mcid, "g": f"g-{mcid}", "n": o.name, "o": o.id, "sub": suburb, "st": state})
            for full, email, role, rank, src, former in contacts:
                db.add(MarketingClubContact(id=uuid.uuid4(), marketing_club_id=mcid, full_name=full, email=email, role=role,
                                            role_rank=rank, source=src, former_at=(NOW - 5 * D) if former else None))

        roles = org("Roles CC", signup_source="self_serve_organic", suburb="Applecross", state="WA")
        offlist = org("Offlist CC")
        byname = org("Byname CC")
        nocomm = org("Nocommittee CC")
        await db.flush()
        for o in (roles, offlist, byname, nocomm):
            sub(o, "core", "trial", started=NOW - 20 * D, ends=NOW + 6 * D)
        sub(roles, "select", "trial", started=NOW - 20 * D, ends=NOW + 6 * D)

        jane = person("Jane", "Smith", "jane@roles.example")
        bob = person("Bob", "Jones", "bob@roles.example")
        sel = person("Sel", "Ector", "sel@roles.example")
        sam = person("Sam", "Lee", "sam@offlist.example")
        raj = person("Raj", "Patel", "rajp@gmail.example")
        nina = person("Nina", "Park", "nina@nocommittee.example")
        await db.flush()
        member(jane, roles, primary=True)
        member(bob, roles)
        member(sel, roles, role="selector")                       # not a club admin: not counted
        member(sam, offlist, primary=True)
        member(raj, byname, primary=True)
        member(nina, nocomm, primary=True)

        # PlayHQ's listed committee (source 'api'). Roles CC: Jane is the President. Bob appears only as
        # a rep-typed contact, the club mailbox and a former officer must not count either.
        await directory(roles,
                        ("Jane Smith", "jane@roles.example", "President", 1, "api", False),
                        ("Pat Treasurer", "pat@roles.example", "Treasurer", 3, "api", False),
                        ("Club mailbox", "club@roles.example", "Club Contact", 5, "api", False),
                        ("Old Officer", "old@roles.example", "Secretary", 2, "api", True),
                        ("Bob Jones", "bob@roles.example", "Secretary", 99, "manual", False),
                        suburb="Elsewhere", state="VIC")
        # Offlist CC: a committee is listed and the admin is not on it (a former listing does not count).
        await directory(offlist,
                        ("Other Person", "other@offlist.example", "President", 1, "api", False),
                        ("Sam Lee", "sam@offlist.example", "Secretary", 2, "api", True),
                        suburb="Fremantle", state="WA")
        # Byname CC: the Secretary signed up under a personal address.
        await directory(byname, ("Raj Patel", "raj@byname.example", "Secretary", 2, "api", False))
        # Nocommittee CC: the Directory knows the club but PlayHQ lists nobody.
        await directory(nocomm)

        # Registered twice (a trial, then again); an unfinished attempt must not count.
        for k, at, st in (("r1", NOW - 90 * D, "completed"), ("r2", NOW - 20 * D, "completed"), ("r3", NOW - 19 * D, "validated")):
            await db.execute(text("INSERT INTO self_serve_idempotency_keys (idempotency_key, email, status, org_id, created_at) "
                                  "VALUES (:k, 'x@x.example', :st, :o, :at)"), {"k": k, "o": roles.id, "at": at, "st": st})

        # Seasons: two from CA with data, one by hand with data, and two empty ones that must not count.
        rp = Player(id=uuid.uuid4(), name="Rp1", organisation_id=roles.id, email="rp1@x.example", phone="0412 345 678")
        db.add(rp)
        db.add(Player(id=uuid.uuid4(), name="Rp2", organisation_id=roles.id, email="rp2@x.example"))
        db.add(Player(id=uuid.uuid4(), name="Rp3", organisation_id=roles.id, email="   ", phone=""))   # blanks are not contacts
        db.add(Player(id=uuid.uuid4(), name="Rp4", organisation_id=roles.id))
        await db.flush()
        seasons = {}
        for key, gid in (("s1", "ca-1"), ("s2", "ca-2"), ("s3", None), ("s4", "ca-4"), ("s5", None)):
            sid = uuid.uuid4()
            seasons[key] = sid
            await db.execute(text("INSERT INTO seasons (id, organisation_id, grassroots_id, name) VALUES (:i, :o, :g, :n)"),
                             {"i": sid, "o": roles.id, "g": gid, "n": f"Season {key}"})
        for key in ("s1", "s2"):
            await db.execute(text("INSERT INTO player_season_stats (player_id, season_id) VALUES (:p, :s)"),
                             {"p": rp.id, "s": seasons[key]})
        await db.execute(text("INSERT INTO manual_games (id, organisation_id, season_id) VALUES (:i, :o, :s)"),
                         {"i": uuid.uuid4(), "o": roles.id, "s": seasons["s3"]})
        for em in ("a@import.example", "b@import.example"):
            db.add(CommsContact(id=uuid.uuid4(), organisation_id=roles.id, email=em, source="import"))
        db.add(CommsContact(id=uuid.uuid4(), organisation_id=roles.id, email="m@typed.example", source="manual"))

        # Setup progress: two steps done, one not applicable, and a stored key the registry no longer has.
        from app.routers.onboarding_wizard import _applicable_groups
        step_keys = [st["key"] for g in _applicable_groups({"select"}) for st in g["steps"]]
        setup_expect = {"keys": step_keys}
        db.add(OnboardingWizardState(organisation_id=roles.id, completed_steps=[step_keys[0], step_keys[1], "retired_step"],
                                     skipped_steps=[], na_steps=[step_keys[2]]))
        await db.commit()

    async with Session() as db:
        res = await ts.build_summary(db, NOW) if ts else {}
    rows = {c.get("name"): c for c in (res or {}).get("clubs", [])}

    def r(name):
        return rows.get(name, {})

    print("who is listed")
    check("a self-serve sign-up is listed", "Soon CC" in rows, str(sorted(rows)))
    check("a club we put on a trial ourselves is listed", "Later CC" in rows)
    check("a club that never signed up or trialled is not", "Never Trialled CC" not in rows and len(rows) >= 7, str(sorted(rows)))
    check("newest sign-up first", list(rows)[:1] == ["Open CC"], str(list(rows)))

    print("status and trial end")
    check("a trial ending in 2 days is on trial and ending soon",
          r("Soon CC").get("status") == "on_trial" and r("Soon CC").get("ending_soon") is True and r("Soon CC").get("days_left") == 2,
          str({k: r("Soon CC").get(k) for k in ("status", "ending_soon", "days_left")}))
    check("a trial ending in 10 days is not ending soon",
          r("Later CC").get("status") == "on_trial" and r("Later CC").get("ending_soon") is False and r("Later CC").get("days_left") == 10)
    check("a lapsed trial reads as ended, with its end date",
          r("Lapsed CC").get("status") == "trial_ended" and (r("Lapsed CC").get("trial_ended_at") or "")[:10] == (NOW - 16 * D).date().isoformat())
    check("a club paying for one module and trialling another is paying, with the trial's end shown",
          r("Paying CC").get("status") == "paying" and (r("Paying CC").get("trial_ends_at") or "")[:10] == (NOW + 11 * D).date().isoformat())
    check("an archived club says so", r("Archived CC").get("status") == "archived")
    check("an open-ended trial has no end date and says so",
          r("Open CC").get("trial_ends_at") is None and r("Open CC").get("trial_open_ended") is True)

    print("what they are trialling")
    names = {m.get("name"): m.get("status") for m in r("Soon CC").get("modules", [])}
    check("both trial modules are named as the club's Account page names them",
          names == {"BetterStats": "trial", "BetterSelect": "trial"}, str(names))
    if ts:
        async with Session() as db:
            from sqlalchemy import select
            from sqlalchemy.orm import selectinload
            o = (await db.execute(select(Organisation).options(selectinload(Organisation.module_subscriptions))
                                  .where(Organisation.name == "Paying CC"))).scalar_one()
            account = {p["name"]: p["status"] for p in mods.account_plan_status(o, NOW) if p["status"] != "never_trialed"}
        check("the module statuses match account_plan_status exactly",
              {m["name"]: m["status"] for m in r("Paying CC").get("modules", [])} == account, str(account))
    else:
        check("the module statuses match account_plan_status exactly", False, "no service")

    print("sign-up")
    check("the sign-up date is the registration's own timestamp",
          (r("Soon CC").get("signed_up_at") or "")[:10] == (NOW - 12 * D).date().isoformat() and r("Soon CC").get("signed_up_from") == "registration")
    check("a club set up by us dates from its first trial start, and says so",
          r("Later CC").get("signed_up_from") == "trial_start" and r("Later CC").get("signup_channel") == "Set up by us")
    check("where a self-serve sign-up came from is read from its stored attribution",
          (r("Soon CC").get("origin") or {}).get("channel") == "email", str(r("Soon CC").get("origin")))

    print("activity: the club's own people only")
    act = r("Soon CC").get("activity") or {}
    check("page views count the club's people and not the super admin", act.get("views") == 5, str(act))
    check("active days are counted across the whole trial", act.get("active_days") == 3, str(act))
    check("...and in the last 7 days", act.get("active_days_recent") == 2 and act.get("views_recent") == 4, str(act))
    check("two people used it", act.get("active_people") == 2, str(act))
    check("the most-used area is first", (act.get("top_areas") or [{}])[0].get("area") == "selection", str(act.get("top_areas")))
    check("the super admin's own area never appears", all(a.get("area") != "fees" for a in act.get("top_areas") or []))
    check("members exclude the super admin", r("Soon CC").get("members") == 2, str(r("Soon CC").get("members")))
    check("last sign-in is the club's, not the super admin's (who signed in today)",
          (r("Soon CC").get("last_login_at") or "")[:10] == (NOW - 1 * D).date().isoformat(), str(r("Soon CC").get("last_login_at")))
    check("a club with no activity reads zero, not missing", (r("Later CC").get("activity") or {}).get("views") == 0)
    check("players and the last good sync are reported",
          (r("Soon CC").get("data") or {}).get("players") == 3 and ((r("Soon CC").get("data") or {}).get("last_sync_at") or "")[:10] == (NOW - 11 * D).date().isoformat())

    print("contact")
    check("the primary admin is the contact", r("Soon CC").get("admin_email") == "admin@soon.example"
          and r("Soon CC").get("contact_source") == "club_admin")
    check("a club with no member email falls back to the Club Directory, and says so",
          r("Quiet CC").get("admin_email") == "sec@quiet.example" and r("Quiet CC").get("contact_source") == "club_directory",
          str({k: r("Quiet CC").get(k) for k in ("admin_email", "contact_source")}))


    print("the Club column: admin, committee role, how many admins, where")
    ra = r("Roles CC").get("admin") or {}
    check("the lead admin is shown by first and last name", ra.get("name") == "Jane Smith", str(ra))
    check("a role PlayHQ lists for them is shown (matched by email)", ra.get("role") == "President" and ra.get("on_committee") is True, str(ra))
    check("how many club admin users the club has (a selector is not one)", ra.get("count") == 2, str(ra))
    check("a rep-typed contact, the club mailbox and a former officer are not committee roles",
          not any(x in str(ra.get("role")) for x in ("Contact", "Secretary")) and ra.get("role") == "President")
    ol = r("Offlist CC").get("admin") or {}
    check("an admin not on the listed committee is flagged, not given a role (a former listing does not count)",
          ol.get("role") is None and ol.get("on_committee") is False and ol.get("committee_listed") is True, str(ol))
    bn = r("Byname CC").get("admin") or {}
    check("the Secretary who signed up under another address is found by full name",
          bn.get("role") == "Secretary" and bn.get("on_committee") is True and bn.get("matched_by") == "name", str(bn))
    nc = r("Nocommittee CC").get("admin") or {}
    check("a club with no listed committee says there is nothing to check against, rather than 'not on it'",
          nc.get("committee_listed") is False and nc.get("on_committee") is None and nc.get("role") is None, str(nc))
    sa = r("Soon CC").get("admin") or {}
    check("an admin known only by the name they typed shows that", sa.get("name") == "Soonadmin" and sa.get("count") == 1, str(sa))
    check("an admin with no name at all falls back to the username", (r("Quiet CC").get("admin") or {}).get("name") == "quietone",
          str(r("Quiet CC").get("admin")))
    check("the town and state are the club's own where it has them (not the Directory's)",
          (r("Roles CC").get("town"), r("Roles CC").get("state")) == ("Applecross", "WA"), str((r("Roles CC").get("town"), r("Roles CC").get("state"))))
    check("...and the Club Directory's where the club has none",
          (r("Offlist CC").get("town"), r("Offlist CC").get("state")) == ("Fremantle", "WA"), str((r("Offlist CC").get("town"), r("Offlist CC").get("state"))))
    check("a club with no address anywhere has none, not a guess", (r("Soon CC").get("town"), r("Soon CC").get("state")) == (None, None))
    check("the contact is unchanged (the existing fields still read as before)",
          r("Roles CC").get("admin_email") == "jane@roles.example" and r("Roles CC").get("contact_source") == "club_admin")

    print("signed up: registered more than once")
    rg = r("Roles CC").get("registrations") or {}
    check("two completed registrations are counted, an unfinished attempt is not", rg.get("count") == 2, str(rg))
    check("the first and the latest are dated",
          (rg.get("first_at") or "")[:10] == (NOW - 90 * D).date().isoformat() and (rg.get("latest_at") or "")[:10] == (NOW - 20 * D).date().isoformat(), str(rg))
    check("the sign-up date is still the first registration", (r("Roles CC").get("signed_up_at") or "")[:10] == (NOW - 90 * D).date().isoformat())
    check("one registration is a count of one", (r("Soon CC").get("registrations") or {}).get("count") == 1, str(r("Soon CC").get("registrations")))
    check("a club we set up has none", (r("Later CC").get("registrations") or {}).get("count") == 0, str(r("Later CC").get("registrations")))

    print("activity: history, setup, player contacts")
    hh = r("Roles CC").get("history") or {}
    check("seasons that hold data are counted by origin: 2 from CA, 1 by hand or imported",
          (hh.get("seasons"), hh.get("synced"), hh.get("manual")) == (3, 2, 1), str(hh))
    check("empty seasons are not history", hh.get("seasons") == 3)
    check("a club with no seasons reads zero, not missing", (r("Soon CC").get("history") or {}).get("seasons") == 0)
    st = r("Roles CC").get("setup") or {}
    total = len(setup_expect["keys"]) - 1                 # one step marked not applicable
    check("setup: steps done over the steps for the modules it trialled, less not-applicable ones",
          st.get("done") == 2 and st.get("total") == total, f"{st} expected 2/{total}")
    check("...a stored step the registry no longer has is not counted", st.get("done") == 2)
    sst_ = r("Soon CC").get("setup") or {}
    check("a club that never opened setup is 0 of its steps, not missing", sst_.get("done") == 0 and (sst_.get("total") or 0) > 0, str(sst_))
    dd = r("Roles CC").get("data") or {}
    check("players with an email and with a mobile are counted (blank strings are not)",
          (dd.get("players_with_email"), dd.get("players_with_mobile"), dd.get("players")) == (2, 1, 4), str(dd))
    check("imported email contacts are counted apart from typed ones", dd.get("emails_imported") == 2, str(dd))
    check("a club with no player contacts reads zero",
          ((r("Soon CC").get("data") or {}).get("players_with_email"), (r("Soon CC").get("data") or {}).get("players_with_mobile")) == (0, 0))

    await engine.dispose()
    print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
