"""Automated emails to a club on a trial are stopped (Campaigns excepted).

Asked for after a club admin who signed up for a trial received the daily notification digest (a long list of
milestones): stop that email and every automated email associated with trials that is not a BetterAdmin Campaign.

Runs the real scan, digest and lifecycle code against a real Postgres with a provider that records every message:

  * a TRIAL club, a PAYING club (converted from a trial) and a LEGACY club (never trialled), each with an admin;
  * the notification digest: the trial club is queued nothing and emailed nothing, still has the notification in the
    app, and anything already queued for email is closed out as skipped (so a later subscription does not flood it);
    the paying and legacy clubs are emailed exactly as before;
  * the six trial lifecycle emails: nothing leaves, from the scan or by calling the sender directly, and the daily job
    is no longer scheduled;
  * a club that subscribes is emailed normally from that day.

    python -m verification.verify_trial_emails_stopped
    VERIFY_CONTROL=not_stopped python -m verification.verify_trial_emails_stopped   # stop disabled: must FAIL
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
DB_URL = os.environ.get("VERIFY_DATABASE_URL", "postgresql+asyncpg://postgres:pw@127.0.0.1:5432/verify_trial_stop")
os.environ["DATABASE_URL"] = DB_URL

from sqlalchemy import select, text  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402

from app.models.db import Base, ClubMembership, Organisation, OrgModuleSubscription, User  # noqa: E402
from app.services import email_service, notification_scan, trial_email_stop, trial_lifecycle  # noqa: E402
from app.services import notifications as notif  # noqa: E402

logging.getLogger().setLevel(logging.CRITICAL)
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
        return SimpleNamespace(ok=True, message_id=f"m{len(self.sent)}", error=None)

    def to(self, email):
        return [m for m in self.sent if m.to_email == email]


if CONTROL == "not_stopped":
    trial_email_stop.LIFECYCLE_EMAILS_STOPPED = False

    async def _never(session, org_id):
        return False
    trial_email_stop.is_trial_club = _never


async def main() -> int:
    engine = create_async_engine(DB_URL)
    async with engine.begin() as conn:
        await conn.execute(text("DROP SCHEMA public CASCADE"))
        await conn.execute(text("CREATE SCHEMA public"))
        await conn.run_sync(Base.metadata.create_all)
        from app.services.notification_ddl import STATEMENTS as NOTIF_DDL
        for stmt in NOTIF_DDL:
            await conn.execute(text(stmt))
        await conn.execute(text("""CREATE TABLE IF NOT EXISTS trial_lifecycle_nudges (
            id UUID PRIMARY KEY, organisation_id UUID NOT NULL REFERENCES organisations(id) ON DELETE CASCADE,
            module_key TEXT, nudge_type TEXT NOT NULL, dedupe_key TEXT NOT NULL UNIQUE, sent_at TIMESTAMPTZ NOT NULL DEFAULT NOW())"""))
    Session = async_sessionmaker(engine, expire_on_commit=False)
    now = dt.datetime.now(dt.timezone.utc)
    prov = FakeProvider()
    email_service.get_email_provider = lambda: prov

    # One fixed milestone per club, standing in for the real sources, which need a decade of scorecards.
    async def fake_source(session, org_id, cfg):
        return [{"dedupe_key": f"milestone:test:{org_id}", "title": "Nicholas Markovski reached 1,000 career runs",
                 "body": "Passed on 8 Dec 2026.", "link": "/admin/players"}]
    notification_scan.SOURCES = {"milestone_achieved": fake_source}

    orgs: dict = {}
    async with Session() as db:
        async def club(label, subs):
            org = Organisation(id=uuid.uuid4(), name=f"{label} Cricket Club", slug=f"{label.lower()}-cc")
            db.add(org)
            await db.flush()
            for key, status, started, ends in subs:
                db.add(OrgModuleSubscription(id=uuid.uuid4(), organisation_id=org.id, module_key=key, status=status,
                                             trial_started_at=started, trial_ends_at=ends))
            u = User(id=uuid.uuid4(), username=f"admin-{label.lower()}", email=f"admin@{label.lower()}.test",
                     display_name=f"{label} Admin", first_name=label)
            db.add(u)
            await db.flush()
            db.add(ClubMembership(club_id=org.id, user_id=u.id, role="club_admin", is_primary_admin=True))
            orgs[label] = (org, u)

        await club("Trial", [("core", "trial", now - dt.timedelta(days=1), now + dt.timedelta(days=13))])
        await club("Paying", [("core", "active", now - dt.timedelta(days=60), now - dt.timedelta(days=46))])
        await club("Legacy", [("core", "active", None, None)])
        await db.commit()

    print("\n── Who counts as a trial club ──")
    async with Session() as db:
        got = {k: await trial_email_stop.is_trial_club(db, o.id) for k, (o, _u) in orgs.items()}
    # (the control run forces False for everyone, so these checks fail there for the trial club)
    check("a club on a trial is a trial club", got["Trial"] is True, got)
    check("a club that converted to a paid subscription is not", got["Paying"] is False, got)
    check("a club that never trialled is not", got["Legacy"] is False, got)

    print("\n── The notification digest (the email that was received) ──")
    async with Session() as db:
        for label in ("Trial", "Paying", "Legacy"):
            org = await db.get(Organisation, orgs[label][0].id)
            stats = await notification_scan.scan_org(db, org)
            await db.commit()
            await notification_scan.dispatch_emails(db, org)
            await db.commit()
    check("the trial club's admin is not emailed the digest", prov.to("admin@trial.test") == [], [m.subject for m in prov.to("admin@trial.test")])
    check("a paying club's admin still is", len(prov.to("admin@paying.test")) == 1 and "reached 1,000 career runs" in prov.to("admin@paying.test")[0].html,
          [m.subject for m in prov.to("admin@paying.test")])
    check("a club that never trialled still is", len(prov.to("admin@legacy.test")) == 1)
    async with Session() as db:
        rows = (await db.execute(text("""SELECT n.organisation_id, d.channel, d.status FROM notification_deliveries d
                                         JOIN notifications n ON n.id = d.notification_id"""))).all()
    t_id = orgs["Trial"][0].id
    t_rows = [r for r in rows if r[0] == t_id]
    check("the trial club still gets the notification in the app (the bell)", any(r[1] == "in_app" for r in t_rows), t_rows)
    check("and no email delivery was ever queued for it", not any(r[1] == "email" for r in t_rows), t_rows)

    print("\n── Notifications queued for email before the stop ──")
    async with Session() as db:
        nid = (await db.execute(text("""INSERT INTO notifications (organisation_id, event_key, dedupe_key, severity, title, body)
                                        VALUES (:o, 'milestone_achieved', 'old-1', 'info', 'Old news', 'x') RETURNING id"""), {"o": str(t_id)})).scalar()
        await db.execute(text("INSERT INTO notification_deliveries (notification_id, user_id, channel, status) VALUES (:n, :u, 'email', 'pending')"),
                         {"n": str(nid), "u": str(orgs["Trial"][1].id)})
        await db.commit()
        before = len(prov.sent)
        org = await db.get(Organisation, t_id)
        stats = await notification_scan.dispatch_emails(db, org)
        await db.commit()
        st = (await db.execute(text("SELECT status, error FROM notification_deliveries WHERE notification_id = :n"), {"n": str(nid)})).first()
    check("an email already queued for a trial club is not sent", len(prov.sent) == before, len(prov.sent) - before)
    check("it is closed out as skipped with the reason, not left pending", st and st[0] == "skipped" and "trial" in (st[1] or ""), st)

    print("\n── A club that subscribes is emailed from that day, without a flood of old news ──")
    async with Session() as db:
        for sub in (await db.execute(select(OrgModuleSubscription).where(OrgModuleSubscription.organisation_id == t_id))).scalars():
            sub.status = "active"
        await db.commit()
        before = len(prov.sent)
        org = await db.get(Organisation, t_id)
        await db.execute(text("DELETE FROM notifications WHERE organisation_id = :o AND dedupe_key = :k"), {"o": str(t_id), "k": f"milestone:test:{t_id}"})
        await db.commit()
        await notification_scan.scan_org(db, org)
        await db.commit()
        await notification_scan.dispatch_emails(db, org)
        await db.commit()
    got_after = prov.sent[before:]
    check("after it subscribes the digest goes out again", len(got_after) == 1 and "reached 1,000 career runs" in got_after[0].html, [m.subject for m in got_after])
    check("and the old, skipped news is not in it", "Old news" not in got_after[0].html if got_after else False)

    print("\n── The six trial lifecycle emails ──")
    async with Session() as db:
        # A fresh trial club, so there is something for every lifecycle email to say.
        org = Organisation(id=uuid.uuid4(), name="Fresh Cricket Club", slug="fresh-cc")
        db.add(org)
        await db.flush()
        db.add(OrgModuleSubscription(id=uuid.uuid4(), organisation_id=org.id, module_key="core", status="trial",
                                     trial_started_at=now - dt.timedelta(hours=5), trial_ends_at=now + dt.timedelta(days=2)))
        u = User(id=uuid.uuid4(), username="admin-fresh", email="admin@fresh.test", display_name="Fresh Admin", first_name="Fresh")
        db.add(u)
        await db.flush()
        db.add(ClubMembership(club_id=org.id, user_id=u.id, role="club_admin", is_primary_admin=True))
        await db.commit()
        before = len(prov.sent)
        res = await trial_lifecycle.scan_and_send(db)
        res2 = await trial_lifecycle._run_lifecycle_events(db)
        sent_direct = await trial_lifecycle._send({"email": "admin@fresh.test", "first_name": "Fresh"}, "Your BetterStats trial is live", "<p>x</p>", "x")
    lifecycle = [m for m in prov.sent[before:] if m.to_email == "admin@fresh.test"]
    check("the daily scan sends nothing, and says it is stopped", lifecycle == [] and res.get("stopped") is True, ([m.subject for m in lifecycle], res))
    check("the lifecycle events scan sends nothing when called directly", sum(res2.values()) == 0 and lifecycle == [], res2)
    check("the sender itself refuses, so no other caller can send one", sent_direct is False and lifecycle == [], sent_direct)
    src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app/jobs/scheduler.py")).read()
    check("the daily job is no longer scheduled", 'id="daily_trial_lifecycle_nudges"' not in src)

    print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
