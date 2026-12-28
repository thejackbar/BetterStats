"""A trial registration by someone who unsubscribed from BetterCricket marketing.

Asked for: registration is never blocked. Once the emailed code is verified, an address that unsubscribed from marketing
is offered ONE optional, unticked choice. Ticked, the address is subscribed again (contact, Directory copy, audit log).
Unticked or unanswered, it stays unsubscribed and the contact is tagged ``trial_service_only`` so a Service campaign
whose entry segment is "tag is trial_service_only" can email that one person, while colleagues who never unsubscribed
stay with the Marketing campaign.

Runs the SHIPPED public ``submit`` and ``check_verification_code`` route bodies against a real Postgres with the
admin-list sync live. Only outbound edges are stubbed (Cricket Australia, the address lookup, the email code table).

    python -m verification.verify_trial_marketing_optin
    VERIFY_CONTROL=no_choice python -m verification.verify_trial_marketing_optin    # the answer is ignored: must FAIL
"""

from __future__ import annotations

import asyncio
import datetime as dt
import os
import sys
import uuid

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

DB_URL = os.environ.get(
    "VERIFY_DATABASE_URL", "postgresql+asyncpg://postgres@127.0.0.1:55432/verify_trial_mkt_optin")
# Set before app.models.db is imported: run_sync and the CRM task open their own sessions
# through async_session_maker, which is built from settings at import time.
os.environ["DATABASE_URL"] = DB_URL

from fastapi import BackgroundTasks, HTTPException, Response  # noqa: E402
from sqlalchemy import func, select, text  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402
from starlette.requests import Request  # noqa: E402

import app.models.db as mdb  # noqa: E402
from app.models.db import (  # noqa: E402
    Base, ClubMembership, CommsContact, CommsSegment, CommsSegmentMember, EmailSuppression, MarketingClub,
    MarketingClubContact, Organisation, SelfServeAcknowledgement, User,
)
from app.routers import organisations as orgs_router  # noqa: E402
from app.routers import public_self_serve as pss  # noqa: E402
from app.routers import self_serve_trial as sst  # noqa: E402
from app.services import admin_contact_list as acl  # noqa: E402
from app.services import comms_segments, crm_rules  # noqa: E402


CONTROL = os.environ.get("VERIFY_CONTROL", "")
if CONTROL == "no_choice":
    async def _ignored(db, email, opt_in, *, org_id=None):
        return {"matched": 0, "resubscribed": False, "tagged": False}
    sst.trial_marketing_optin.apply_choice = _ignored

PASS: list[str] = []
FAIL: list[str] = []
NOW = dt.datetime.now(dt.timezone.utc)
PW = "Str0ng!Passw0rd#1"


def check(name: str, ok: bool, detail: str = "") -> None:
    (PASS if ok else FAIL).append(name if ok else f"{name} — {detail}")
    print(f"  {'PASS' if ok else 'FAIL'}  {name}{'' if ok else f'  ({detail})'}")


def fake_request(ip: str) -> Request:
    return Request({"type": "http", "method": "POST", "path": "/", "query_string": b"",
                    "headers": [(b"user-agent", b"verify"), (b"x-real-ip", ip.encode())],
                    "client": (ip, 1234)})


async def safe(coro):
    """The reply, or a marker when the route refuses: a control run REPORTS, it does not crash."""
    try:
        return await coro
    except HTTPException as e:
        return {"_http": e.status_code, "_detail": e.detail}
    except Exception as e:  # noqa: BLE001 - a control run must report, not crash
        return {"_error": f"{type(e).__name__}: {e}"[:200]}


USAGE_DDL = """CREATE TABLE IF NOT EXISTS usage_events (
    id BIGSERIAL PRIMARY KEY, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), event_type TEXT NOT NULL DEFAULT 'api',
    method TEXT NOT NULL, path TEXT NOT NULL, route TEXT, status INTEGER NOT NULL DEFAULT 0, duration_ms INTEGER,
    user_id UUID, org_id UUID, ip_hash TEXT, user_agent TEXT, referer TEXT, metadata JSONB DEFAULT '{}',
    visitor_id UUID)"""


async def main() -> int:
    engine = create_async_engine(DB_URL)
    async with engine.begin() as conn:
        await conn.execute(text("DROP SCHEMA public CASCADE"))
        await conn.execute(text("CREATE SCHEMA public"))
        await conn.run_sync(Base.metadata.create_all)
        await conn.execute(text(USAGE_DDL))
        await conn.execute(text("""CREATE TABLE IF NOT EXISTS audit_logs (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(), org_id UUID, user_id UUID, action TEXT, target_type TEXT,
            target_id TEXT, details JSONB, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW())"""))
        await conn.execute(text("""CREATE TABLE IF NOT EXISTS platform_settings (
            id INTEGER PRIMARY KEY DEFAULT 1 CHECK (id = 1), settings JSONB NOT NULL DEFAULT '{}',
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW())"""))
        await conn.execute(text("INSERT INTO platform_settings (id, settings) "
                                "VALUES (1, '{\"default_trial_days\": 14}') ON CONFLICT (id) DO NOTHING"))
        # Lifespan DDL (main.py), not on the ORM model: the shared "not played" predicate reads it.
        await conn.execute(text("ALTER TABLE games ADD COLUMN IF NOT EXISTS innings_totals JSONB"))
    Session = async_sessionmaker(engine, expire_on_commit=False)
    async with Session() as db:
        await crm_rules.seed_defaults(db)
        await db.commit()
    mdb.async_session_maker = Session

    # ── outbound edges only ──────────────────────────────────────────────────
    async def ca_org(org_id):
        return {"id": org_id, "name": "x"}
    sst.playhq_client.get_organisation = ca_org

    async def no_address(db, *, org_id, name):
        return None
    sst._resolve_club_address = no_address

    async def is_verified(db, email):
        return True
    sst.verification.is_verified = is_verified
    pss.record_event_bg = lambda **_k: None

    async def onboard(db, background_tasks, org_id, org_name="", auto_yearbooks=False):
        """`_onboard_club_core` minus the Cricket Australia sync: same org row, and the same
        best-effort link back to an existing Directory row by name (organisations.py)."""
        org = Organisation(id=uuid.UUID(org_id), name=org_name, slug=f"c-{org_id[:8]}", is_active=True)
        db.add(org)
        await db.flush()
        mc = await db.scalar(select(MarketingClub).where(
            MarketingClub.existing_org_id.is_(None), func.lower(MarketingClub.name) == org_name.lower()))
        if mc is not None:
            mc.existing_org_id = org.id
        await db.commit()
        return org, uuid.uuid4(), org_name
    orgs_router._onboard_club_core = onboard

    # ── BetterCricket's own outreach org, and a club that IS in the Directory ─
    async with Session() as db:
        outreach = Organisation(id=uuid.uuid4(), name="BetterCricket", slug="bc-outreach",
                                is_active=True, is_marketing_outreach=True)
        db.add(outreach)
        known = MarketingClub(grassroots_guid=f"g-{uuid.uuid4()}", name="Known CC", kind="club",
                              status="target", source="api")
        db.add(known)
        await db.commit()
        outreach_id, known_mc_id = outreach.id, known.id

    async def register(name: str, email: str, first="Sam", mobile=None, ip="198.51.100.40", key=None):
        """Run the public submit, then everything it queued. Returns (reply, org_id)."""
        org_id = str(uuid.uuid4())
        async with Session() as db:
            db.add(SelfServeAcknowledgement(id=uuid.uuid4(), email=email, club_name=name,
                                            terms_version="x", privacy_version="x", accepted_at=NOW))
            await db.commit()
        kw = dict(idempotency_key=key or f"k-{uuid.uuid4()}", org_id=org_id, name=name, first_name=first,
                  email=email, password=PW, confirm_password=PW, modules=[], visitorId=str(uuid.uuid4()))
        if mobile:
            kw["mobile_number"] = mobile
        bg = BackgroundTasks()
        async with Session() as db:
            res = await safe(pss.submit(pss.PublicSubmitRequest(**kw), fake_request(ip), Response(), bg, db))
        # What the response would have started afterwards: background tasks in order, then the
        # fire-and-forget admin-list sync.
        try:
            await bg()
        except Exception as e:  # noqa: BLE001
            print(f"    (background task raised: {type(e).__name__}: {e})")
        if acl._tasks:
            await asyncio.gather(*list(acl._tasks), return_exceptions=True)
        return res, org_id

    async def contact_rows(email: str):
        async with Session() as db:
            return (await db.execute(select(CommsContact).where(
                CommsContact.organisation_id == outreach_id, CommsContact.email == email))).scalars().all()

    async def on_admin_segment(contact_id) -> bool:
        async with Session() as db:
            seg = (await db.execute(select(CommsSegment).where(
                CommsSegment.organisation_id == outreach_id, CommsSegment.name == acl.LIST_NAME))).scalar_one_or_none()
            if seg is None:
                return False
            return (await db.scalar(select(func.count(CommsSegmentMember.id)).where(
                CommsSegmentMember.segment_id == seg.id, CommsSegmentMember.contact_id == contact_id))) == 1

    async def segment_audience() -> set:
        """What BetterComms resolves that segment to when somebody sends to it."""
        async with Session() as db:
            seg = (await db.execute(select(CommsSegment).where(
                CommsSegment.organisation_id == outreach_id, CommsSegment.name == acl.LIST_NAME))).scalar_one_or_none()
            if seg is None:
                return set()
            outreach = await db.get(Organisation, outreach_id)
            static = list((await db.execute(select(CommsSegmentMember.contact_id).where(
                CommsSegmentMember.segment_id == seg.id))).scalars().all())
            rows = await comms_segments.resolve_contacts(db, outreach, seg.definition or {}, static_ids=static)
            return {c.email for c in rows}

    async def unsub_contact(email, name="Sam"):
        async with Session() as db:
            mc = MarketingClub(grassroots_guid=f"g-{uuid.uuid4()}", name=f"{name} CC", kind="club", status="target", source="api")
            db.add(mc)
            await db.flush()
            db.add(CommsContact(organisation_id=outreach_id, email=email, name=name, source="import", marketing_club_id=mc.id,
                                subscribed=False, unsubscribed_at=NOW, unsubscribe_reason="Clicked unsubscribe"))
            db.add(MarketingClubContact(marketing_club_id=mc.id, email=email, full_name=name, subscribed=False,
                                        unsubscribed_at=NOW))
            await db.commit()
            return mc.name

    async def state(email):
        async with Session() as db:
            c = (await db.execute(select(CommsContact).where(CommsContact.organisation_id == outreach_id,
                                                              func.lower(CommsContact.email) == email))).scalars().all()
            d = (await db.execute(select(MarketingClubContact).where(func.lower(MarketingClubContact.email) == email))).scalars().all()
            a = (await db.execute(text("SELECT action, details FROM audit_logs WHERE details->>'email' = :e ORDER BY created_at"), {"e": email})).all()
        return c, d, a

    async def check_code(email):
        async with Session() as db:
            async def ok(db, e, code):
                return sst.verification.VerifyOutcome.OK
            real = sst.verification.check_code
            sst.verification.check_code = ok
            try:
                return await safe(sst.check_verification_code(sst.CheckCodeRequest(email=email, code="123456"), db))
            finally:
                sst.verification.check_code = real

    async def register_with(name, email, opt_in, ip):
        org_id = str(uuid.uuid4())
        async with Session() as db:
            db.add(SelfServeAcknowledgement(id=uuid.uuid4(), email=email, club_name=name,
                                            terms_version="x", privacy_version="x", accepted_at=NOW))
            await db.commit()
        kw = dict(idempotency_key=f"k-{uuid.uuid4()}", org_id=org_id, name=name, first_name="Sam", email=email,
                  password=PW, confirm_password=PW, modules=[], visitorId=str(uuid.uuid4()))
        if opt_in is not None:
            kw["marketing_opt_in"] = opt_in
        bg = BackgroundTasks()
        async with Session() as db:
            res = await safe(pss.submit(pss.PublicSubmitRequest(**kw), fake_request(ip), Response(), bg, db))
        try:
            await bg()
        except Exception as e:  # noqa: BLE001
            print(f"    (background task raised: {type(e).__name__}: {e})")
        if acl._tasks:
            await asyncio.gather(*list(acl._tasks), return_exceptions=True)
        return res

    print("the verified address is told whether it unsubscribed")
    await unsub_contact("tick@a.example", "Tick")
    await unsub_contact("skip@b.example", "Skip")
    await unsub_contact("none@c.example", "None")
    async with Session() as db:
        db.add(CommsContact(organisation_id=outreach_id, email="subbed@d.example", name="Subbed", source="import"))
        await db.commit()
    r = await check_code("tick@a.example")
    check("an unsubscribed address is flagged once the code checks out", r.get("verified") is True and r.get("marketing_unsubscribed") is True, str(r))
    r = await check_code("subbed@d.example")
    check("a subscribed address is not", r.get("verified") is True and r.get("marketing_unsubscribed") is False, str(r))
    r = await check_code("stranger@e.example")
    check("an address we have never seen is not", r.get("verified") is True and r.get("marketing_unsubscribed") is False, str(r))

    print("ticked: subscribed again")
    res = await register_with("Tick CC", "tick@a.example", True, "198.51.100.50")
    check("the registration completes", res.get("status") == "completed", str(res)[:300])
    c, d, a = await state("tick@a.example")
    check("the contact is subscribed again, with the reason cleared",
          len(c) == 1 and c[0].subscribed and c[0].unsubscribed_at is None and c[0].unsubscribe_reason is None, [(x.subscribed, x.unsubscribe_reason) for x in c])
    check("...the Directory copy too", d and all(x.subscribed for x in d), [(x.subscribed) for x in d])
    check("...and it is on the audit log with its source", any(x[0] == "comms.contact_resubscribed" and x[1].get("source") == "trial_registration" for x in a), a)
    check("...and it carries no Service Only tag", "trial_service_only" not in (c[0].tags or []), c[0].tags)

    print("unticked: stays unsubscribed, tagged")
    res = await register_with("Skip CC", "skip@b.example", False, "198.51.100.51")
    check("the registration completes", res.get("status") == "completed", str(res)[:300])
    c, d, a = await state("skip@b.example")
    check("the contact stays unsubscribed", len(c) == 1 and not c[0].subscribed, [(x.subscribed) for x in c])
    check("...is tagged for the Service campaign", "trial_service_only" in (c[0].tags or []), c[0].tags)
    check("...the Directory copy stays unsubscribed", d and not any(x.subscribed for x in d), [(x.subscribed) for x in d])
    check("...and the choice is on the audit log", any(x[0] == "comms.contact_service_only" for x in a), a)
    check("...their own account still works: an admin user was created", res.get("user_id") is not None and res.get("returning_admin") is False, str(res)[:200])

    print("not answered behaves as unticked")
    res = await register_with("None CC", "none@c.example", None, "198.51.100.52")
    c, d, a = await state("none@c.example")
    check("the registration completes and the contact stays unsubscribed and tagged",
          res.get("status") == "completed" and not c[0].subscribed and "trial_service_only" in (c[0].tags or []), (str(res)[:120], c[0].tags))

    print("a subscribed registrant is untouched")
    res = await register_with("Subbed CC", "subbed@d.example", False, "198.51.100.53")
    c, d, a = await state("subbed@d.example")
    check("a subscribed address is not tagged or changed", res.get("status") == "completed" and c[0].subscribed and not (c[0].tags or []) and not a, (c[0].tags, a))

    print("the tagged person is reachable by a Service entry segment")
    async with Session() as db:
        outreach = await db.get(Organisation, outreach_id)
        got_s = await comms_segments.resolve_contacts(db, outreach, {"match": "all", "rules": [{"field": "tag", "op": "is", "value": "trial_service_only"}]}, service=True)
        got_m = await comms_segments.resolve_contacts(db, outreach, {"match": "all", "rules": [{"field": "tag", "op": "is", "value": "trial_service_only"}]})
    check("a Service gate finds them, the Marketing gate does not",
          {x.email for x in got_s} == {"skip@b.example", "none@c.example"} and not got_m, ({x.email for x in got_s}, {x.email for x in got_m}))

    print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
