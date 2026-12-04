"""Verification for event registrations split into adults and kids (migration 407),
against a real Postgres, through the SHIPPED route bodies in routers/events.py.

What it proves:
  * A public registration with adults and kids stores both, and quantity is their
    sum, so capacity and price (per person) read the right total.
  * Zero adults and zero kids is refused; a kids-only registration is allowed.
  * An older page that sends only `quantity` still registers, and its mix stays
    unknown (adults/kids NULL), never guessed.
  * The admin list rolls up adults, kids and the unsplit people separately and
    leaves cancelled registrations out.
  * Editing adults or kids recomputes quantity; a pre-split registration can be
    split by editing it.

event_registrations is built from the main.py lifespan DDL column for column
(plus migration 180's ALTERs), then migration 407's statements run on top.

Run:      DATABASE_URL=postgresql+asyncpg://... python verification/verify_event_adults_kids.py
Control:  git stash push backend/app   (keep this file)
          DATABASE_URL=... python verification/verify_event_adults_kids.py   # split checks fail
          git stash pop
"""
from __future__ import annotations

import asyncio
import os
import sys
import uuid
from datetime import datetime, timezone, timedelta
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("SECRET_KEY", "verify-secret-key-for-tests-only")

from fastapi import HTTPException  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker  # noqa: E402
from sqlalchemy.schema import CreateTable  # noqa: E402

from app.models.db import Organisation, ClubEvent  # noqa: E402
from app.routers import events as R  # noqa: E402

URL = os.environ["DATABASE_URL"]
FAILS: list[str] = []


def check(ok: bool, label: str, got=None):
    print(("PASS " if ok else "FAIL ") + label + ("" if ok else f"   (got {got!r})"))
    if not ok:
        FAILS.append(label)


async def setup(engine):
    async with engine.begin() as conn:
        await conn.execute(text("DROP TABLE IF EXISTS event_registrations, club_events, organisations CASCADE"))
        for t in (Organisation.__table__, ClubEvent.__table__):
            await conn.execute(CreateTable(t, include_foreign_key_constraints=[]))
        # main.py lifespan, verbatim, then migration 180.
        await conn.execute(text("""
            CREATE TABLE IF NOT EXISTS event_registrations (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                organisation_id UUID NOT NULL REFERENCES organisations(id) ON DELETE CASCADE,
                event_id UUID NOT NULL REFERENCES club_events(id) ON DELETE CASCADE,
                full_name TEXT NOT NULL,
                email TEXT,
                phone TEXT,
                quantity INTEGER NOT NULL DEFAULT 1,
                amount_cents INTEGER NOT NULL DEFAULT 0,
                payment_status TEXT NOT NULL DEFAULT 'free',
                notes TEXT,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )"""))
        await conn.execute(text("ALTER TABLE event_registrations ADD COLUMN IF NOT EXISTS stripe_checkout_session_id TEXT"))
        await conn.execute(text("ALTER TABLE event_registrations ADD COLUMN IF NOT EXISTS stripe_payment_intent_id TEXT"))
        try:
            from app.services.event_headcount_ddl import STATEMENTS
        except ImportError:  # control run: the previous commit has no migration 407
            STATEMENTS = []
        for _ in range(2):  # the lifespan re-runs it on every boot
            for s in STATEMENTS:
                await conn.execute(text(s))


async def expect_422(coro):
    try:
        await coro
    except HTTPException as e:
        return e.status_code == 422, e.detail
    except Exception as e:  # noqa: BLE001 — reported as a failed check, never a crash
        return False, f"{type(e).__name__}: {e}"
    return False, "no error"


async def safe(coro) -> dict:
    """Run a route body; an error comes back as {'error': ...} so the run reports it."""
    try:
        return await coro
    except Exception as e:  # noqa: BLE001
        return {"error": f"{type(e).__name__}: {getattr(e, 'detail', e)}"}


async def main():
    engine = create_async_engine(URL)
    await setup(engine)
    S = async_sessionmaker(engine, expire_on_commit=False)
    org_id = uuid.uuid4()
    club = SimpleNamespace(id=org_id)
    start = datetime.now(timezone.utc) + timedelta(days=20)
    async with S() as db:
        db.add(Organisation(id=org_id, name="Test CC", slug="test-cc"))
        await db.flush()
        xmas = ClubEvent(organisation_id=org_id, title="Xmas Party", starts_at=start, is_ticketed=True,
                         ticket_price_cents=1000, capacity=12, registration_open=True)
        free = ClubEvent(organisation_id=org_id, title="Working Bee", starts_at=start, registration_open=True)
        db.add_all([xmas, free])
        await db.commit()
        xid, fid = str(xmas.id), str(free.id)

    # 1. Public: 2 adults, 3 kids on a priced event (club has no Stripe: manual follow-up).
    async with S() as db:
        r = await safe(R.public_register(xid, R.PublicRegistrationCreate(full_name="Sam Smith", adults=2, kids=3, quantity=5), db))
    check(r.get("adults") == 2 and r.get("kids") == 3, "public: adults and kids stored", r)
    check(r.get("quantity") == 5, "public: quantity is adults + kids", r)
    check(r.get("amount_cents") == 5000, "public: price is per person over the total", r)

    # 2. Quantity comes from the split, not from a stale total the page also sent.
    async with S() as db:
        r = await safe(R.public_register(xid, R.PublicRegistrationCreate(full_name="Kids Only", adults=0, kids=2, quantity=9), db))
    check(r.get("quantity") == 2 and r.get("adults") == 0 and r.get("kids") == 2, "public: kids-only allowed, split wins over quantity", r)

    # 3. Nobody at all is refused.
    async with S() as db:
        ok, d = await expect_422(R.public_register(fid, R.PublicRegistrationCreate(full_name="Nobody", adults=0, kids=0), db))
    check(ok, "public: zero adults and zero kids is refused", d)

    # 4. Capacity counts the split total: 7 of 12 taken, 3 + 3 = 6 > 5 left.
    async with S() as db:
        ok, d = await expect_422(R.public_register(xid, R.PublicRegistrationCreate(full_name="Big Family", adults=3, kids=3), db))
    check(ok and "5" in str(d), "public: capacity reads adults + kids", d)
    # ...and the positive control: 2 + 3 fits exactly.
    async with S() as db:
        r = await safe(R.public_register(xid, R.PublicRegistrationCreate(full_name="Fits", adults=2, kids=3), db))
    check(r.get("quantity") == 5, "public: a split that fits capacity is taken", r)

    # 5. An older page sending only quantity still works, mix unknown.
    async with S() as db:
        legacy = await safe(R.public_register(fid, R.PublicRegistrationCreate(full_name="Old Page", quantity=4), db))
    check(legacy.get("quantity") == 4, "legacy: quantity-only registration still works", legacy)
    check(legacy.get("adults") is None and legacy.get("kids") is None, "legacy: mix is not guessed", legacy)

    # 6. Admin manual RSVP with a split, and one that gets cancelled.
    async with S() as db:
        a = await safe(R.create_registration(fid, R.RegistrationCreate(full_name="Phone RSVP", adults=1, kids=1), None, club, db))
    check(a.get("adults") == 1 and a.get("kids") == 1 and a.get("quantity") == 2, "admin: manual RSVP takes adults and kids", a)
    async with S() as db:
        c = await safe(R.create_registration(fid, R.RegistrationCreate(full_name="Pulled Out", adults=5, kids=5), None, club, db))
        await safe(R.update_registration(fid, c.get("id", str(uuid.uuid4())), R.RegistrationPatch(payment_status="cancelled"), None, club, db))

    async with S() as db:
        lst = await safe(R.list_registrations(fid, None, club, db))
    hc = lst.get("headcount")
    check(hc == {"adults": 1, "kids": 1, "not_split": 4}, "admin list: headcount rolls up, cancelled left out", hc)
    check(lst.get("registered_count") == 6, "admin list: registered total unchanged in meaning", lst.get("registered_count"))
    async with S() as db:
        lst = await safe(R.list_registrations(xid, None, club, db))
    check(lst.get("headcount") == {"adults": 4, "kids": 8, "not_split": 0}, "admin list: priced event headcount", lst.get("headcount"))

    # 7. Edits recompute quantity.
    async with S() as db:
        e = await safe(R.update_registration(fid, a.get("id", ""), R.RegistrationPatch(kids=3), None, club, db))
    check(e.get("adults") == 1 and e.get("kids") == 3 and e.get("quantity") == 4, "edit: changing kids recomputes quantity", e)
    async with S() as db:
        e = await safe(R.update_registration(fid, legacy.get("id", ""), R.RegistrationPatch(adults=2, kids=2), None, club, db))
    check(e.get("adults") == 2 and e.get("kids") == 2 and e.get("quantity") == 4, "edit: a pre-split registration can be split", e)
    async with S() as db:
        ok, d = await expect_422(R.update_registration(fid, a.get("id", ""), R.RegistrationPatch(adults=0, kids=0), None, club, db))
    check(ok, "edit: emptying both sides is refused", d)
    async with S() as db:
        e = await safe(R.update_registration(fid, a.get("id", ""), R.RegistrationPatch(notes="vego"), None, club, db))
    check(e.get("quantity") == 4 and e.get("kids") == 3, "edit: a patch without adults/kids leaves them alone", e)

    await engine.dispose()
    print(f"\n{len(FAILS)} failed" if FAILS else "\nALL PASS")
    sys.exit(1 if FAILS else 0)


asyncio.run(main())
