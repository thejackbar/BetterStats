"""A module set Active by hand stays "set by hand" through a backend restart.

Found on Kalamunda Cricket Club: BetterStats paid by bank transfer and set Active by
hand, BetterSocials then bought on a card. Each boot re-ran a one-off backfill and
stamped BetterStats as billed through Stripe. The next add-on would have put it in
the subscription's billing_keys, so every renewal extended it unpaid.

Real Postgres, the shipped DDL list, checkout route and repair script. Only the
Stripe network calls are stubbed.

    python -m verification.verify_billing_source_boot
"""
from __future__ import annotations

import asyncio
import os
import sys
import uuid
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DB_URL = os.environ.get("VERIFY_DATABASE_URL", "postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/bs_billing_source")
os.environ["DATABASE_URL"] = DB_URL

from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402
from sqlalchemy.orm import selectinload  # noqa: E402

from app.models.db import Base, ClubMembership, Organisation, OrgModuleSubscription, User  # noqa: E402

FAILS: list[str] = []
RENEWS = date.today() + timedelta(days=200)


def check(name: str, ok: bool, detail: str = "") -> None:
    if not ok:
        FAILS.append(name)
    print(f"  {'PASS' if ok else 'FAIL'}  {name}{'' if ok else f'  ({detail})'}")


async def main() -> int:
    engine = create_async_engine(DB_URL)
    async with engine.begin() as conn:
        await conn.execute(text("DROP SCHEMA public CASCADE"))
        await conn.execute(text("CREATE SCHEMA public"))
        await conn.run_sync(Base.metadata.create_all)
        # Raw-SQL lifespan tables, column for column.
        await conn.execute(text("CREATE TABLE IF NOT EXISTS stripe_products (billing_key TEXT NOT NULL, "
                                "stripe_product_id TEXT NOT NULL, stripe_mode TEXT NOT NULL DEFAULT 'unknown', "
                                "PRIMARY KEY (billing_key, stripe_mode))"))
        await conn.execute(text("CREATE TABLE IF NOT EXISTS audit_logs (id SERIAL PRIMARY KEY, "
                                "created_at TIMESTAMPTZ DEFAULT NOW(), org_id UUID NOT NULL, user_id UUID, "
                                "action TEXT NOT NULL, target_type TEXT, target_id TEXT, details JSONB DEFAULT '{}')"))
        await conn.execute(text("INSERT INTO stripe_products VALUES ('iq', 'prod_iq', 'live')"))
    Session = async_sessionmaker(engine, expire_on_commit=False)

    from app.routers import billing as br, club_admin as ca
    from app.services import invoice_billing_ddl as ddl, stripe_client

    async def boot():
        async with engine.begin() as conn:
            for stmt in ddl.STATEMENTS:
                await conn.execute(text(stmt))

    async def club(name, sub_id, rows):
        async with Session() as db:
            org = Organisation(id=uuid.uuid4(), name=name, slug=name.lower(), stripe_subscription_id=sub_id,
                               billing_method="card")
            user = User(id=uuid.uuid4(), username=f"u-{name}", email=f"{name.lower()}@club.test", display_name="Pat")
            db.add_all([org, user])
            await db.flush()
            db.add(ClubMembership(club_id=org.id, user_id=user.id, role="club_admin", is_primary_admin=True))
            for key, source in rows.items():
                db.add(OrgModuleSubscription(organisation_id=org.id, module_key=key, status="active",
                                             renewal_date=RENEWS, billing_source=source))
            await db.commit()
            return org.id, user

    async def load(db, oid):
        return await db.get(Organisation, oid, options=[selectinload(Organisation.module_subscriptions)],
                            populate_existing=True)

    async def sources(oid):
        async with Session() as db:
            return {r.module_key: r.billing_source for r in (await load(db, oid)).module_subscriptions}

    ADMIN = ("fees", "comms", "merch", "crm")
    print("\n── A restart ─────────────────────────────────────────────────")
    hand, user = await club("Hand", "sub_hand", {"core": None, "socials": "stripe"})
    await boot()
    await boot()
    got = await sources(hand)
    check("BetterStats set by hand is still set by hand", got["core"] is None, str(got))
    check("the module bought on a card is still Stripe-billed", got["socials"] == "stripe", str(got))

    added: list[dict] = []

    async def add_modules(db, sub_id, existing, new):
        added.append({"existing": sorted(existing), "new": sorted(new)})
        return {"current_period_end": int(datetime.now(timezone.utc).timestamp()) + 86400 * 200}

    stripe_client.add_modules_to_subscription = add_modules
    ca._sync_club_to_crm = lambda *a, **k: None
    async with Session() as db:
        await br.create_checkout_session(br.QuoteIn(module_keys=["iq"]), current_user=user,
                                         club=await load(db, hand), db=db)
    check("so its next add-on does not put BetterStats on the subscription",
          bool(added) and added[-1]["existing"] == ["socials"], str(added))

    print("\n── The migration's one-off backfill ───────────────────────────")
    old, _ = await club("Old", "sub_old", {"core": None})
    async with engine.begin() as conn:
        for stmt in getattr(ddl, "ONE_OFF_BACKFILL", []):
            await conn.execute(text(stmt))
    check("migration 308 still stamps a card club's modules", (await sources(old))["core"] == "stripe")

    print("\n── The repair ────────────────────────────────────────────────")
    try:
        from app.scripts import repair_billing_source as repair
    except ImportError:
        check("the repair script exists", False)
        return report()
    repair.async_session_maker = Session
    async with engine.begin() as conn:
        await conn.execute(text("DELETE FROM organisations"))

    def named(n):
        return {"price": {"product": {"id": f"prod_{n}", "name": f"BetterCricket — {n}", "metadata": {}}}}

    def sub(*items, status="active", meta=""):
        return {"status": status, "items": {"data": list(items)}, "metadata": {"billing_keys": meta}}

    subs = {
        "sub_kal": sub(named("BetterSocials"), meta="socials"),
        "sub_all": sub(named("BetterStats"), named("BetterAdmin"), {"price": {"product": "prod_iq"}}, meta="admin,core,iq"),
        "sub_adm": sub(named("BetterStats"), meta="admin,core"),
        "sub_odd": sub(named("Mystery")),
        "sub_dead": sub(named("BetterSocials"), status="canceled"),
    }

    async def retrieve(sub_id):
        if sub_id not in subs:
            raise RuntimeError("No such subscription")
        return subs[sub_id]

    stripe_client.retrieve_subscription_with_products = retrieve
    S = "stripe"
    kal, _ = await club("Kal", "sub_kal", {"core": S, "socials": S})
    full, _ = await club("Full", "sub_all", {"core": S, "iq": S, **{k: S for k in ADMIN}})
    adm, _ = await club("Adm", "sub_adm", {"core": S, **{k: S for k in ADMIN}})
    odd, _ = await club("Odd", "sub_odd", {"core": S})
    dead, _ = await club("Dead", "sub_dead", {"core": S})
    gone, _ = await club("Gone", "sub_gone", {"core": S})
    nosub, _ = await club("Nosub", None, {"core": None})

    n = await repair.run("all", False)
    check("the dry run finds Kal's BetterStats and Adm's BetterAdmin", n == 2, str(n))
    check("and writes nothing", (await sources(kal))["core"] == S)
    await repair.run("full", True)
    check("a run for one club leaves the others alone", (await sources(kal))["core"] == S)
    await repair.run("all", True)
    check("BetterStats that Stripe does not bill goes back to set by hand",
          await sources(kal) == {"core": None, "socials": S}, str(await sources(kal)))
    got = await sources(adm)
    check("all of BetterAdmin moves together", got == {"core": S, **{k: None for k in ADMIN}}, str(got))
    check("a club Stripe bills for everything is untouched", set((await sources(full)).values()) == {S})
    for label, oid in (("an unknown line", odd), ("a cancelled subscription", dead), ("an unreadable one", gone)):
        check(f"{label} is skipped, not guessed", (await sources(oid))["core"] == S)
    async with Session() as db:
        row = next(r for r in (await load(db, kal)).module_subscriptions if r.module_key == "core")
        check("status and renewal date are kept", (row.status, row.renewal_date) == ("active", RENEWS))
        logged = (await db.execute(text("SELECT count(*) FROM audit_logs WHERE action = 'billing_source_repair'"))).scalar()
    check("each correction is in the audit log", logged == 2, str(logged))
    await boot()
    check("and the correction survives the next restart", (await sources(kal))["core"] is None)
    check("a second run finds nothing", await repair.run("all", True) == 0)
    return report()


def report() -> int:
    print(f"\n{len(FAILS)} failed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
