"""Revenues: who may open it, and that every figure adds up.

Asked for: revenue in aggregate, by club and module, by year and all time, on a page only the
super users elton, eltonb and jack can open. Real Postgres, the shipped router over HTTP and the
shipped webhook writer; only who is signed in is overridden.

    python -m verification.verify_revenues
"""
from __future__ import annotations

import asyncio
import os
import sys
import uuid
from datetime import date, datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DB_URL = os.environ.get("VERIFY_DATABASE_URL", "postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/bs_revenues")
os.environ["DATABASE_URL"] = DB_URL

import httpx  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from sqlalchemy import select, text  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402
from sqlalchemy.pool import NullPool  # noqa: E402

from app.models.db import (  # noqa: E402
    Base, BillingInvoice, ClubMembership, Organisation, OrgModuleSubscription, User, get_db,
)

FAILS: list[str] = []
COUNT = [0]


def check(name: str, ok: bool, detail: str = "") -> None:
    COUNT[0] += 1
    if not ok:
        FAILS.append(name)
    print(f"  {'PASS' if ok else 'FAIL'}  {name}{'' if ok else f'  ({detail})'}")


def at(y, m, d, h=2):
    return datetime(y, m, d, h, tzinfo=timezone.utc)


def line(name, price, prefix="1 × ", tail=" (at $1.00 / year)"):
    return {"name": f"{prefix}BetterCricket — {name}{tail}", "price": price}


async def main() -> int:
    engine = create_async_engine(DB_URL, poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.execute(text("DROP SCHEMA public CASCADE"))
        await conn.execute(text("CREATE SCHEMA public"))
        await conn.run_sync(Base.metadata.create_all)
        # Raw-SQL lifespan tables /auth/me reads.
        from app.services import access_ddl, association_access_ddl, club_link_ddl
        for ddl in (club_link_ddl, association_access_ddl, access_ddl):
            for stmt in ddl.STATEMENTS:
                await conn.execute(text(stmt))
    Session = async_sessionmaker(engine, expire_on_commit=False)

    from app.auth.revenue_access import may_view_revenues
    from app.routers import auth, revenues as router_mod
    from app.services import revenues, stripe_billing

    users: dict[str, User] = {}
    async with Session() as db:
        home = Organisation(id=uuid.uuid4(), name="Home", slug="home", is_marketing_outreach=True)
        db.add(home)
        await db.flush()
        for username, role in (("elton", "super_admin"), ("eltonb", "super_admin"), ("jack", "super_admin"),
                               ("sam", "super_admin"), ("rep", "sales"), ("clubadmin", "club_admin")):
            u = User(id=uuid.uuid4(), username=username, display_name=username)
            db.add(u)
            await db.flush()
            db.add(ClubMembership(club_id=home.id, user_id=u.id, role=role))
            users[username] = u
        await db.commit()

    app = FastAPI()
    app.include_router(router_mod.router)

    async def _db():
        async with Session() as s:
            yield s

    app.dependency_overrides[get_db] = _db
    who = {"u": None}
    app.dependency_overrides[auth.get_current_user] = lambda: who["u"]
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")

    async def get(username, qs=""):
        who["u"] = users[username]
        return await client.get(f"/club-admin/super/revenues{qs}")

    print("\n── Who may open it ───────────────────────────────────────────")
    for name in ("elton", "eltonb", "jack"):
        r = await get(name)
        check(f"{name} is allowed", r.status_code == 200, str(r.status_code))
    for name in ("sam", "rep", "clubadmin"):
        r = await get(name)
        check(f"{name} is refused", r.status_code == 403 and "periods" not in r.text, f"{r.status_code} {r.text[:80]}")
    check("a club admin who is called jack is not enough", not may_view_revenues("jack", "club_admin"))
    check("nor is a near miss or no name", not any(may_view_revenues(n, "super_admin") for n in ("jackb", "elton ", "", None)))
    async with Session() as db:
        flags = {n: (await auth._build_me(await db.get(User, u.id), db)).get("can_view_revenues") for n, u in users.items()}
    check("/auth/me tells the menu the same thing",
          flags == {"elton": True, "eltonb": True, "jack": True, "sam": False, "rep": False, "clubadmin": False}, str(flags))
    app.dependency_overrides.pop(auth.get_current_user)
    r = await client.get("/club-admin/super/revenues")
    check("signed out is refused", r.status_code in (401, 403), str(r.status_code))
    app.dependency_overrides[auth.get_current_user] = lambda: who["u"]

    r = (await get("jack")).json()
    check("with no payments it is empty, not broken",
          r["all_time"]["ex_cents"] == 0 and len(r["periods"]) == 1 and r["recurring"]["arr_cents"] == 0, str(r)[:200])

    print("\n── The figures ───────────────────────────────────────────────")
    async with Session() as db:
        async def club(name, rows, **kw):
            org = Organisation(id=uuid.uuid4(), name=name, slug=name.lower(), is_active=True, **kw)
            db.add(org)
            await db.flush()
            for key, (status, source) in rows.items():
                db.add(OrgModuleSubscription(organisation_id=org.id, module_key=key, status=status,
                                             billing_source=source, renewal_date=date(2027, 9, 1)))
            return org

        def inv(org, when, paid, ex, lines, status="paid", **kw):
            db.add(BillingInvoice(organisation_id=org.id, stripe_invoice_id=f"in_{uuid.uuid4().hex}", status=status,
                                  amount_due=kw.pop("due", paid), amount_paid=paid, amount_ex_tax_cents=ex, line_items=lines,
                                  created_at=when, updated_at=kw.pop("updated", when), **kw))

        S = ("active", "stripe")
        admin = {k: S for k in ("fees", "comms", "merch", "crm")}
        # $399 + $149 less a $48 bundle = $500; then an add-on prorated to $99.99 in the next tax year.
        a = await club("Alpha", {"core": S, "socials": S, **admin})
        inv(a, at(2026, 3, 1), 55000, 50000, [line("BetterStats", 399), line("BetterSocials", 149)], bundle_discount_cents=4800)
        inv(a, at(2026, 8, 1), 10999, 9999, [line("BetterAdmin", 99.99, "Remaining time on ", " after 1 Aug 2026")])
        # 30 June 11pm Perth and 1 July 1am Perth are different tax years.
        b = await club("Bravo", {"core": ("past_due", "stripe"), "iq": ("trial", None)})
        inv(b, datetime(2026, 6, 30, 15, tzinfo=timezone.utc), 43890, None, [line("BetterStats", 399)])
        inv(b, datetime(2026, 6, 30, 17, tzinfo=timezone.utc), 1100, 1000, [{"name": "Something odd", "price": 10}])
        inv(b, at(2026, 10, 1), 0, None, [line("BetterSocials", 149)], status="open", due=16390)
        inv(b, at(2026, 10, 2), 0, 0, [line("BetterStats", 399)], status="void", due=43890)
        # Raised in June, paid in September, before paid_at existed.
        c = await club("Charlie", {"core": ("active", "invoice"), "select": ("active", None)})
        inv(c, at(2026, 6, 10), 43890, 39900, [line("BetterStats", 399, "", "")], billing_method="invoice", updated=at(2026, 9, 5))
        await club("Hand", {"core": ("active", None)})
        await club("Trial", {"core": ("trial", None)})
        # Left: keeps its history, adds no ARR.
        d = await club("Gone", {"core": S}, archived_at=at(2026, 11, 1))
        inv(d, at(2025, 9, 1), 39900, None, [line("BetterStats", 399)])  # no GST charged
        await db.commit()
        ids = {"b": b.id}

    fy = (await get("elton", "?basis=fy")).json()
    se = (await get("elton", "?basis=season")).json()
    P = {p["key"]: p for p in fy["periods"]}
    check("tax years: 2025-26 holds Alpha's first, Bravo's 30 June and Gone's",
          (P["2025-26"]["payments"], P["2025-26"]["ex_cents"]) == (3, 50000 + 39900 + 39900), str(P["2025-26"]))
    check("2026-27 holds the add-on, Bravo's 1 July and Charlie's, filed when it was paid",
          (P["2026-27"]["payments"], P["2026-27"]["ex_cents"]) == (3, 9999 + 1000 + 39900), str(P["2026-27"]))
    ex = 50000 + 9999 + 39900 + 1000 + 39900 + 39900
    check("all time is every payment", (fy["all_time"]["ex_cents"], fy["all_time"]["payments"], fy["all_time"]["clubs"]) == (ex, 6, 4),
          str(fy["all_time"]))
    check("with GST is what was charged", fy["all_time"]["inc_cents"] == 55000 + 10999 + 43890 + 1100 + 43890 + 39900)
    check("the two payments with no stored figure are counted as worked out", fy["all_time"]["estimated_payments"] == 2)
    check("the season view has the same total", se["all_time"]["ex_cents"] == ex and sum(p["ex_cents"] for p in se["periods"]) == ex)
    SP = {p["key"]: p for p in se["periods"]}
    check("September to April is a season", SP["2025-26"]["ex_cents"] == 50000 + 39900 and SP["2026-27"]["ex_cents"] == 39900, str(SP))
    check("May to August sits on its own", SP["off-2026"]["ex_cents"] == 39900 + 1000 + 9999 and SP["off-2026"]["label"] == "May to Aug 2026", str(SP))
    order = [p["key"] for p in se["periods"]]
    check("periods run oldest first", order[:3] == ["2025-26", "off-2026", "2026-27"], str(order))

    M = {m["key"]: m for m in fy["modules"]}
    for data, label in ((fy, "tax year"), (se, "season")):
        ok = all(sum(m["by_period"].get(p["key"], 0) for m in data["modules"]) == p["ex_cents"]
                 == sum(cl["by_period"].get(p["key"], 0) for cl in data["clubs"]) for p in data["periods"])
        check(f"{label}: the modules and the clubs each add up to every period", ok)
    check("a discount is shared across the invoice", M["socials"]["total_cents"] == round(50000 * 149 / 548), str(M["socials"]))
    check("a prorated line is matched to its module", M["admin"]["total_cents"] == 9999)
    check("a line that names no module is shown as unmatched, not dropped", M.get("other", {}).get("total_cents") == 1000)

    R = fy["recurring"]
    check("ARR is the Stripe-billed modules at list price", R["arr_cents"] == (399 + 149 + 149 + 399 + 399) * 100, str(R))
    check("BetterAdmin's four rows count once", M["admin"]["clubs"] == 1)
    check("MRR is a twelfth", R["mrr_cents"] == round(R["arr_cents"] / 12))
    check("past due ARR is called out", R["past_due_arr_cents"] == 39900)
    check("set by hand is kept apart", (R["hand_arr_cents"], R["hand_clubs"]) == ((149 + 399) * 100, 2), str(R))
    C = {cl["name"]: cl for cl in fy["clubs"]}
    check("a trial is not listed", "Trial" not in C and "Home" not in C, str(list(C)))
    check("an archived club keeps its history and adds no ARR", C["Gone"]["total_cents"] == 39900 and C["Gone"]["arr_cents"] == 0)
    check("a club with nothing recorded is listed", C["Hand"]["payments"] == [] and C["Hand"]["hand_arr_cents"] == 39900)
    check("an open invoice shows as unpaid and is not revenue; a void one does not show",
          [u["inc_cents"] for u in C["Bravo"]["unpaid"]] == [16390], str(C["Bravo"]["unpaid"]))
    check("each club's modules add up to the club", all(sum(m["total_cents"] for m in cl["modules"]) == cl["total_cents"] for cl in fy["clubs"]))
    r = await get("jack", "?basis=calendar")
    check("an unknown year type is refused", r.status_code == 422)

    print("\n── The paid date ─────────────────────────────────────────────")
    paid = int(at(2027, 7, 3).timestamp())
    payload = {"id": "in_late", "status": "open", "amount_due": 100, "amount_paid": 0, "lines": {"data": []}}
    async with Session() as db:
        org = await db.get(Organisation, ids["b"])
        await stripe_billing._upsert_invoice(db, org, payload, at(2027, 6, 20))
        await db.commit()
        row = (await db.execute(select(BillingInvoice).where(BillingInvoice.stripe_invoice_id == "in_late"))).scalar_one()
        check("an open invoice has no paid date", row.paid_at is None)
        done = {**payload, "status": "paid", "amount_paid": 100, "status_transitions": {"paid_at": paid}}
        await stripe_billing._upsert_invoice(db, org, done, at(2027, 7, 4))
        await db.commit()
        check("paying it stores Stripe's own time", row.paid_at == at(2027, 7, 3), str(row.paid_at))
        row.created_at = at(2027, 6, 20)
        check("so it is filed in the year it was paid", revenues.period_for(revenues.paid_on(row), "fy")["key"] == "2027-28")
        await stripe_billing._upsert_invoice(db, org, {**done, "status_transitions": {"paid_at": paid + 999999}}, at(2027, 9, 1))
        check("a replayed event does not move it", row.paid_at == at(2027, 7, 3))
        old = (await db.execute(select(BillingInvoice).where(BillingInvoice.organisation_id == org.id,
                                                            BillingInvoice.amount_paid == 1100))).scalar_one()
        await stripe_billing._upsert_invoice(db, org, {"id": old.stripe_invoice_id, "status": "paid", "amount_paid": 1100}, at(2027, 9, 1))
        check("an old payment replayed without a time keeps its original date", old.paid_at is None, str(old.paid_at))
        await db.rollback()

    print(f"\n{COUNT[0] - len(FAILS)} passed, {len(FAILS)} failed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
