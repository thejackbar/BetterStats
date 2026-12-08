"""Verification: card deposits. For each Stripe or Square deposit to the club's bank, what it was made of; for each
player's card payment, which deposit carried it.

Drives the SHIPPED services and route bodies (`services/merchant_payouts`, `routers/club_payments` deposits routes,
`services/payments_report`) against a real Postgres. Only Stripe and Square are stubbed, with responses shaped like
theirs (Stripe payouts and balance transactions with an expanded source; Square payouts and payout entries).

Payments come from players, members who do not play and people outside the club, for fees and fines, teamwear,
the merch shop and events. Each kind is put through the same deposits and must be named for what it was.

CONTROL MODE (`--control`): line matching is switched off (the reference maps answer nothing), as if deposits were
only listed. Every "this line is that payment" and "this payment went in that deposit" check must FAIL; nothing may
crash.

Run:  DATABASE_URL=postgresql+asyncpg://... python verification/verify_card_deposits.py [--control]
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("SECRET_KEY", "verify-secret-key-for-tests-only")

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import verify_selection_same_day as base
from app.models.db import (ClubEvent, EventRegistration, FeeMember, FeeMemberSeason, FeePayment, FeeSchedule, MerchOrder,
                           MerchSquareConnection, Organisation, Player, Season, Team, User)

CONTROL = "--control" in sys.argv
engine = create_async_engine(os.environ["DATABASE_URL"], echo=False)
Session = async_sessionmaker(engine, expire_on_commit=False)
check = base.check


def ts(d: date) -> int:
    return int(datetime(d.year, d.month, d.day, 2, tzinfo=timezone.utc).timestamp())


async def main():
    await base.build_schema()
    from app.services import fines_ddl, fines_cap_ddl, online_pay_ddl, online_pay_report_ddl, merchant_payouts_ddl
    async with engine.begin() as conn:
        for _ in range(2):  # the lifespan re-runs every list on every boot
            for stmt in (fines_ddl.STATEMENTS + fines_cap_ddl.STATEMENTS + online_pay_ddl.STATEMENTS
                         + online_pay_report_ddl.STATEMENTS + merchant_payouts_ddl.STATEMENTS):
                await conn.execute(text(stmt))
        for mod in ("teamwear_ddl",):
            m = __import__(f"app.services.{mod}", fromlist=["STATEMENTS"])
            for stmt in m.STATEMENTS:
                await conn.execute(text(stmt))

    import stripe
    import app.routers.club_payments as cp
    import app.services.merchant_payouts as mp
    import app.services.payments_report as pr
    import app.services.square_client as sqc
    import app.services.square_sync as sqs
    import app.services.stripe_connect_client as scc
    from app.config.settings import settings
    from app.services import rate_limit
    settings.stripe_secret_key, settings.stripe_publishable_key = "sk_test_x", "pk_test_x"

    if CONTROL:
        async def no_stripe(db, club):
            return {}

        async def no_square(db, club):
            return {}, {}
        mp._stripe_refs, mp._square_refs = no_stripe, no_square

    today = datetime.now(ZoneInfo("Australia/Perth")).date()
    d1, d2, d3 = today - timedelta(days=10), today - timedelta(days=6), today - timedelta(days=2)

    # ── the processors' records ──
    calls = {"stripe_lines": 0, "square_entries": 0, "orders": 0}
    stripe_payouts = [
        {"id": "po_1", "status": "paid", "arrival_date": ts(d1), "created": ts(d1 - timedelta(days=2)), "amount": 23121, "currency": "aud", "automatic": True},
        {"id": "po_2", "status": "in_transit", "arrival_date": ts(d3), "created": ts(d3 - timedelta(days=2)), "amount": 5850, "currency": "aud", "automatic": True},
        {"id": "po_manual", "status": "paid", "arrival_date": ts(d2), "created": ts(d2), "amount": 2000, "currency": "aud", "automatic": False},
    ]
    stripe_txns = {
        # Sam's 80.00 (fee 1.59), a 25.00 sale the club took on Stripe outside BetterCricket (fee 0.75 → but see the
        # refund), and the payout itself, which is not a line of the deposit.
        "po_1": [
            {"id": "txn_a", "type": "charge", "amount": 8000, "fee": 159, "net": 7841, "created": ts(d1 - timedelta(days=4)),
             "description": "Card payment", "source": {"id": "ch_a", "object": "charge", "payment_intent": "pi_sam"}},
            {"id": "txn_b", "type": "charge", "amount": 2700, "fee": 100, "net": 2600, "created": ts(d1 - timedelta(days=4)),
             "description": "Raffle tickets", "source": {"id": "ch_b", "object": "charge", "payment_intent": "pi_raffle"}},
            # A member who does not play paying through the member portal, a parent's teamwear order and a guest's merch
            # shop order: all BetterCricket payments, none of them a player's balance payment.
            {"id": "txn_portal", "type": "charge", "amount": 5000, "fee": 120, "net": 4880, "created": ts(d1 - timedelta(days=4)),
             "description": "Membership", "source": {"id": "ch_p", "object": "charge", "payment_intent": "pi_portal"}},
            {"id": "txn_tw", "type": "charge", "amount": 4500, "fee": 110, "net": 4390, "created": ts(d1 - timedelta(days=4)),
             "description": "Teamwear", "source": {"id": "ch_t", "object": "charge", "payment_intent": "pi_tw"}},
            {"id": "txn_merch", "type": "charge", "amount": 3500, "fee": 90, "net": 3410, "created": ts(d1 - timedelta(days=4)),
             "description": "Shop", "source": {"id": "ch_m", "object": "charge", "payment_intent": "pi_merch"}},
            {"id": "txn_po", "type": "payout", "amount": -23121, "fee": 0, "net": -23121, "created": ts(d1), "source": "po_1"},
        ],
        # Bea's 60.00 (fee 1.30), and a refund of 0.70 on Sam's payment.
        "po_2": [
            {"id": "txn_c", "type": "charge", "amount": 6000, "fee": 130, "net": 5870, "created": ts(d3 - timedelta(days=3)),
             "description": "Card payment", "source": {"id": "ch_c", "object": "charge", "payment_intent": "pi_bea"}},
            {"id": "txn_r", "type": "refund", "amount": -20, "fee": 0, "net": -20, "created": ts(d3 - timedelta(days=3)),
             "description": "Refund", "source": {"id": "re_1", "object": "refund", "payment_intent": "pi_sam"}},
        ],
    }

    async def fake_payouts(acct, *, created_gte, starting_after=None):
        return {"data": stripe_payouts, "has_more": False}

    async def fake_txns(acct, payout_id, starting_after=None):
        calls["stripe_lines"] += 1
        if payout_id == "po_manual":
            raise stripe.error.InvalidRequestError("payout parameter only for automatic payouts", param="payout")
        return {"data": stripe_txns.get(payout_id, []), "has_more": False}

    square_payouts = [{"id": "sqpo_1", "status": "PAID", "arrival_date": d2.isoformat(), "created_at": f"{(d2 - timedelta(days=2)).isoformat()}T01:00:00Z",
                       "amount_money": {"amount": 6695, "currency": "AUD"}}]
    square_entries = {"sqpo_1": [
        {"id": "ent_1", "type": "CHARGE", "effective_at": f"{(d2 - timedelta(days=3)).isoformat()}T03:00:00Z",
         "gross_amount_money": {"amount": 1200}, "fee_amount_money": {"amount": -30}, "net_amount_money": {"amount": 1170},
         "type_charge_details": {"payment_id": "sqpay_sam"}},
        {"id": "ent_2", "type": "CHARGE", "effective_at": f"{(d2 - timedelta(days=3)).isoformat()}T04:00:00Z",
         "gross_amount_money": {"amount": 2700}, "fee_amount_money": {"amount": -70}, "net_amount_money": {"amount": 2630},
         "type_charge_details": {"payment_id": "sqpay_bar"}},
        {"id": "ent_3", "type": "FEE", "effective_at": f"{(d2 - timedelta(days=2)).isoformat()}T04:00:00Z",
         "gross_amount_money": {"amount": -30}, "fee_amount_money": {"amount": 0}, "net_amount_money": {"amount": -30}},
        # A teamwear order paid on a Square link: Square names the payment; the order it belongs to is read back.
        {"id": "ent_tw", "type": "CHARGE", "effective_at": f"{(d2 - timedelta(days=3)).isoformat()}T05:00:00Z",
         "gross_amount_money": {"amount": 3000}, "fee_amount_money": {"amount": -75}, "net_amount_money": {"amount": 2925},
         "type_charge_details": {"payment_id": "sqpay_tw"}},
    ]}

    async def fake_sq_payment(token, payment_id):
        calls["payments"] = calls.get("payments", 0) + 1
        return {"id": payment_id, "order_id": {"sqpay_tw": "sqord_tw", "sqpay_bar": "sqord_bar"}.get(payment_id)}

    async def fake_sq_payouts(token, *, location_id, begin_time=None, cursor=None):
        return {"payouts": square_payouts}

    async def fake_sq_entries(token, payout_id, cursor=None):
        calls["square_entries"] += 1
        return {"payout_entries": square_entries.get(payout_id, [])}

    async def fake_order(token, order_id):
        calls["orders"] += 1
        return {"id": order_id, "state": "COMPLETED", "tenders": [{"id": "sqpay_sam", "payment_id": "sqpay_sam", "amount_money": {"amount": 1200}}]}

    async def fake_token(db, conn):
        return "tok"

    scc.list_payouts, scc.list_payout_transactions = fake_payouts, fake_txns
    sqc.list_payouts, sqc.list_payout_entries, sqc.retrieve_order = fake_sq_payouts, fake_sq_entries, fake_order
    sqc.retrieve_payment = fake_sq_payment
    sqs.ensure_fresh_token = fake_token

    # ── the club ──
    org, other, uid, season = (uuid.uuid4() for _ in range(4))
    ids = {n: uuid.uuid4() for n in ("sam", "bea", "sid")}
    async with Session() as db:
        db.add(Organisation(id=org, name="Deposit CC", slug=f"dep-{org.hex[:8]}", module_overrides=["select", "fees"],
                            stripe_connect_account_id="acct_club", stripe_connect_charges_enabled=True))
        db.add(Organisation(id=other, name="Elsewhere CC", slug=f"els-{other.hex[:8]}", module_overrides=["select", "fees"]))
        db.add(User(id=uid, username=f"u{uid.hex[:8]}", email=f"{uid.hex[:6]}@x.com", password_hash="x", display_name="Tess Treasurer"))
        db.add(Season(id=season, organisation_id=org, name="Summer 26/27", year=2026))
        await db.flush()
        db.add(Player(id=ids["sam"], organisation_id=org, name="Sam Sledge", gender="male", is_player=True, status="active"))
        db.add(Player(id=ids["bea"], organisation_id=org, name="Bea Bowler", gender="female", is_player=True, status="active"))
        db.add(Player(id=ids["sid"], organisation_id=other, name="Sid Elsewhere", gender="male", is_player=True, status="active"))
        await db.flush()
        db.add(MerchSquareConnection(organisation_id=org, access_token="sq", location_id="L1", can_take_payments=True,
                                     scopes="MERCHANT_PROFILE_READ ORDERS_READ ORDERS_WRITE PAYMENTS_WRITE PAYMENTS_READ PAYOUTS_READ"))
        sched = FeeSchedule(id=uuid.uuid4(), organisation_id=org, season_id=season, name="Senior", membership_amount=100, match_day_rate=0)
        db.add(sched)
        fm = FeeMember(id=uuid.uuid4(), organisation_id=org, player_id=ids["sam"], full_name="Sam Sledge")
        db.add(fm)
        await db.flush()
        ms = FeeMemberSeason(id=uuid.uuid4(), member_id=fm.id, season_id=season, organisation_id=org, fee_schedule_id=sched.id)
        db.add(ms)
        await db.flush()
        db.add(FeePayment(member_season_id=ms.id, organisation_id=org, amount=20, paid_at=today, kind="membership", method="Cash"))
        pays = {}
        for key, pid, prov, ref, order, amount, when in (
            ("sam_stripe", ids["sam"], "stripe", "pi_sam", None, 80, d1 - timedelta(days=4)),
            ("bea_stripe", ids["bea"], "stripe", "pi_bea", None, 60, d3 - timedelta(days=3)),
            ("sam_square", ids["sam"], "square", "sqord_sam", "sqord_sam", 12, d2 - timedelta(days=3)),
            ("bea_waiting", ids["bea"], "stripe", "pi_new", None, 15, today),
        ):
            pays[key] = uuid.uuid4()
            await db.execute(text(
                "INSERT INTO online_payments (id, organisation_id, player_id, source, provider, external_id, provider_order_id, amount, "
                "paid_amount, merchant_reference, lines, status, completed_at) VALUES (:id, :o, :p, 'dashboard', :pr, :x, :po, :a, :a, :r, "
                "CAST(:l AS JSONB), 'paid', :t)"),
                {"id": pays[key], "o": org, "p": pid, "pr": prov, "x": f"x_{key}", "po": order, "a": amount, "r": ref,
                 "l": json.dumps([{"kind": "membership", "amount": str(amount), "label": "Membership" if key != "sam_square" else "Fines: 1st XI"}]),
                 "t": datetime(when.year, when.month, when.day, 3, tzinfo=timezone.utc)})
        # A member who does not play, paying her membership through the member portal (on the club's Stripe).
        nm = FeeMember(id=uuid.uuid4(), organisation_id=org, player_id=None, full_name="Nora Member")
        db.add(nm)
        await db.flush()
        nms = FeeMemberSeason(id=uuid.uuid4(), member_id=nm.id, season_id=season, organisation_id=org, fee_schedule_id=sched.id)
        db.add(nms)
        await db.flush()
        portal = FeePayment(id=uuid.uuid4(), member_season_id=nms.id, organisation_id=org, amount=50, paid_at=d1 - timedelta(days=4),
                            kind="membership", method="Stripe", source="stripe_connect", external_ref="stripe:pi_portal")
        db.add(portal)
        # A parent's teamwear order paid on Stripe, and Sam's teamwear order paid on a Square link.
        tw = {}
        for key, contact, placed, ref, src, pref, amount, when in (
            ("tw_stripe", "Pat Parent", None, "TW-0007", "stripe", "pi_tw", 45, d1 - timedelta(days=4)),
            ("tw_square", "Sam Sledge", ids["sam"], "TW-0008", "square", "sqord_tw", 30, d2 - timedelta(days=3)),
        ):
            oid = uuid.uuid4()
            await db.execute(text("INSERT INTO teamwear_orders (id, organisation_id, placed_by_player_id, contact_name, reference) "
                                  "VALUES (:i, :o, :p, :c, :r)"), {"i": oid, "o": org, "p": placed, "c": contact, "r": ref})
            tw[key] = uuid.uuid4()
            await db.execute(text("INSERT INTO teamwear_payments (id, organisation_id, order_id, amount, method, source, paid_on, reference, external_ref) "
                                  "VALUES (:i, :o, :ord, :a, 'card', :s, :d, :r, :x)"),
                             {"i": tw[key], "o": org, "ord": oid, "a": amount, "s": src, "d": when, "r": pref, "x": f"{src}:{pref}"})
        # A guest buying from the merch shop, and a visitor's event tickets (not paid out yet).
        merch = MerchOrder(id=uuid.uuid4(), organisation_id=org, customer_name="Gail Guest", status="paid", total_cents=3500,
                           stripe_payment_intent_id="pi_merch", created_at=datetime(d1.year, d1.month, d1.day, 1, tzinfo=timezone.utc) - timedelta(days=4))
        db.add(merch)
        ev = ClubEvent(id=uuid.uuid4(), organisation_id=org, title="Presentation night", starts_at=datetime.now(timezone.utc) + timedelta(days=20))
        db.add(ev)
        await db.flush()
        reg = EventRegistration(id=uuid.uuid4(), organisation_id=org, event_id=ev.id, full_name="Ivy Visitor", quantity=2, amount_cents=6000,
                                payment_status="paid", stripe_payment_intent_id="pi_event", created_at=datetime.now(timezone.utc) - timedelta(hours=2))
        db.add(reg)
        # Another club's deposit, which must never show.
        await db.execute(text(
            "INSERT INTO merchant_payouts (organisation_id, provider, external_id, status, arrival_date, amount, lines_status) "
            "VALUES (:o, 'stripe', 'po_theirs', 'paid', :d, 999, 'complete')"), {"o": other, "d": d1})
        await db.commit()

    async def sql(q, **p):
        async with Session() as db:
            return (await db.execute(text(q), p)).fetchall()

    async def club():
        db = Session()
        return db, await db.get(Organisation, org)

    async def route(fn, *args, **kw):
        async with Session() as db:
            c = await db.get(Organisation, kw.pop("club_id", org))
            try:
                return await fn(*args, club=c, db=db, **kw), None
            except HTTPException as e:
                return None, e

    # ── A. reading the deposits ──
    print("\n# A. Reading the deposits from Stripe and Square")
    async with Session() as db:
        res = await mp.sync_club(db, await db.get(Organisation, org))
    check("Stripe: three payouts listed, two read line by line (the manual one cannot be)", (res["stripe"] or {}).get("payouts"), 3)
    check("Square: one payout read", (res["square"] or {}).get("payouts"), 1)
    rows = await sql("SELECT external_id, status, amount, lines_status FROM merchant_payouts WHERE organisation_id = :o ORDER BY external_id", o=org)
    check("each deposit is kept with its status and what reached the bank",
          [(r[0], r[1], float(r[2]), r[3]) for r in rows],
          [("po_1", "paid", 231.21, "complete"), ("po_2", "in_transit", 58.5, "complete"),
           ("po_manual", "paid", 20.0, "unavailable"), ("sqpo_1", "paid", 66.95, "complete")])
    lines = {r[0]: r for r in await sql("SELECT external_id, kind, gross, fee, net, online_payment_id, payment_ref, source_kind, source_id FROM merchant_payout_lines WHERE organisation_id = :o", o=org)}
    check("the payout itself is not a line of the deposit", "txn_po" in lines, False)
    check("Sam's 80.00 Stripe payment is matched, with Stripe's 1.59 fee and 78.41 net",
          (lines["txn_a"][1], float(lines["txn_a"][2]), float(lines["txn_a"][3]), float(lines["txn_a"][4]), lines["txn_a"][5]),
          ("charge", 80.0, 1.59, 78.41, pays["sam_stripe"]))
    check("a sale the club took on Stripe outside BetterCricket is kept, and is not matched to anyone",
          (lines["txn_b"][1], lines["txn_b"][5]), ("charge", None))
    check("a refund on Sam's payment is a refund line tied to his payment", (lines["txn_r"][1], float(lines["txn_r"][4]), lines["txn_r"][5]), ("refund", -0.2, pays["sam_stripe"]))
    check("Square: the fee is gross minus net, whatever sign Square uses (12.00 gross, 11.70 net: 0.30)",
          (float(lines["ent_1"][3]), float(lines["ent_3"][4]), lines["ent_3"][1]), (0.3, -0.3, "fee"))
    check("Square: Sam's payment id was read back from his order, and his payment matched",
          (lines["ent_1"][5], (await sql("SELECT merchant_payment_id FROM online_payments WHERE id = :i", i=pays["sam_square"]))[0][0]),
          (pays["sam_square"], "sqpay_sam"))
    check("Square: a sale at the bar on the same account is kept and unmatched", (lines["ent_2"][5], lines["ent_2"][7]), (None, None))
    check("a member who does not play, paying through the member portal, is matched to her fee payment", (lines["txn_portal"][7], lines["txn_portal"][8]), ("member_fee", portal.id))
    check("a parent's Stripe teamwear payment is matched to the teamwear payment", (lines["txn_tw"][7], lines["txn_tw"][8]), ("teamwear", tw["tw_stripe"]))
    check("a guest's merch shop order is matched to the order", (lines["txn_merch"][7], lines["txn_merch"][8]), ("merch", merch.id))
    check("a Square teamwear payment is matched through its order, read back from Square once",
          (lines["ent_tw"][7], lines["ent_tw"][8], calls.get("payments", 0) <= 2), ("teamwear", tw["tw_square"], True))
    check("a player's balance payment is still marked as one", (lines["txn_a"][7], lines["ent_1"][7]), ("player_payment", "player_payment"))

    print("\n# B. Reading again is safe and cheap")
    before = dict(calls)
    stripe_payouts[1]["status"] = "paid"
    async with Session() as db:
        await mp.sync_club(db, await db.get(Organisation, org))
    check("no line is stored twice", (await sql("SELECT count(*) FROM merchant_payout_lines WHERE organisation_id = :o", o=org))[0][0], len(lines))
    check("a deposit already read line by line is not read again (nor the manual one Stripe cannot itemise)", (calls["stripe_lines"] - before["stripe_lines"], calls["square_entries"] - before["square_entries"]), (0, 0))
    check("...but its status moves on (in transit, then paid)", (await sql("SELECT status FROM merchant_payouts WHERE external_id = 'po_2'"))[0][0], "paid")
    stripe_payouts[1]["status"] = "in_transit"
    async with Session() as db:
        await mp.sync_club(db, await db.get(Organisation, org))

    # ── C. the deposits list ──
    print("\n# C. The deposits report")
    out, _ = await route(cp.deposits, period="custom", start=today - timedelta(days=30), end=today)
    deps = {d["reference"]: d for d in out["deposits"]}
    check("the club's four deposits, newest first, never another club's", [d["reference"] for d in out["deposits"]], ["po_2", "po_manual", "sqpo_1", "po_1"])
    po1 = deps["po_1"]
    check("po_1: charges 237.00, fees 5.79, net 231.21, which is what reached the bank", (po1["charges"], po1["fees"], po1["net"], po1["amount"], po1["ties"]), (237.0, 5.79, 231.21, 231.21, True))
    check("po_1: four BetterCricket payments, from players, members and outsiders, and one other charge", (po1["bc_payments"], po1["other_charges"]), (4, 1))
    check("...counted by what they were for", po1["by_category"], {"Fees and fines": 2, "Teamwear": 1, "Merchandise": 1})
    po2 = deps["po_2"]
    check("po_2: a refund of 0.20 shows, and it still ties to the bank", (po2["refunds"], po2["net"], po2["ties"], po2["status"]), (-0.2, 58.5, True, "in_transit"))
    check("Square's deposit: fees include the separate fee line (0.30 + 0.70 + 0.75 + 0.30)", (deps["sqpo_1"]["fees"], deps["sqpo_1"]["ties"]), (2.05, True))
    check("a manual Stripe payout says its lines cannot be read, with no tie claimed", (deps["po_manual"]["lines_status"], deps["po_manual"]["ties"]), ("unavailable", None))
    check("payments not yet in any deposit, from any feature: Bea's 15.00 and Ivy's event tickets", (out["awaiting"]["count"], out["awaiting"]["amount"]), (2, 75.0))
    check("...by what they were for", out["awaiting"]["by_category"], {"Fees and fines": {"count": 1, "amount": 15.0}, "Events": {"count": 1, "amount": 60.0}})
    out_s, _ = await route(cp.deposits, period="custom", start=today - timedelta(days=30), end=today, provider="square")
    check("filter by processor", [d["reference"] for d in out_s["deposits"]], ["sqpo_1"])
    out_p, _ = await route(cp.deposits, period="custom", start=d1, end=d1)
    check("a period shows only deposits arriving in it", [d["reference"] for d in out_p["deposits"]], ["po_1"])
    check("the screen is told who is connected and when deposits were last read",
          (out["connections"]["stripe"]["connected"], out["connections"]["square"]["can_read"], bool(out["connections"]["stripe"]["last_read"])), (True, True, True))

    # ── D. one deposit, line by line ──
    print("\n# D. One deposit, line by line")
    det, _ = await route(cp.deposit_detail, deps["po_1"]["id"])
    by = {l["reference"]: l for l in det["lines"]}
    check("Sam's line names him and what he paid for", (by.get("pi_sam", {}).get("payer"), by.get("pi_sam", {}).get("what"), by.get("pi_sam", {}).get("ours"), by.get("pi_sam", {}).get("category")), ("Sam Sledge", "Membership", True, "Fees and fines"))
    check("the member portal line names the member (not a player) and what she paid", (by.get("pi_portal", {}).get("payer"), by.get("pi_portal", {}).get("what"), by.get("pi_portal", {}).get("player_id")), ("Nora Member", "Membership (member portal)", None))
    check("the teamwear line names who ordered and the order", (by.get("pi_tw", {}).get("payer"), by.get("pi_tw", {}).get("what"), by.get("pi_tw", {}).get("category")), ("Pat Parent", "Teamwear order TW-0007", "Teamwear"))
    check("the merch line names the shop customer", (by.get("pi_merch", {}).get("payer"), by.get("pi_merch", {}).get("what"), by.get("pi_merch", {}).get("category")), ("Gail Guest", "Merch shop order", "Merchandise"))
    check("the other charge says it is not from BetterCricket, with Stripe's description", (by.get("pi_raffle", {}).get("ours"), by.get("pi_raffle", {}).get("payer"), by.get("pi_raffle", {}).get("description")), (False, None, "Raffle tickets"))
    dsq, _ = await route(cp.deposit_detail, deps["sqpo_1"]["id"])
    bsq = {l["reference"]: l for l in dsq["lines"]}
    check("on Square's deposit the teamwear payment is named, matched through its order", (bsq.get("sqpay_tw", {}).get("payer"), bsq.get("sqpay_tw", {}).get("what")), ("Sam Sledge", "Teamwear order TW-0008"))
    check("the detail ties to the bank with no difference", (det["ties"], det["difference"]), (True, 0.0))
    _, err = await route(cp.deposit_detail, deps["po_1"]["id"], club_id=other)
    check("another club cannot open this deposit", getattr(err, "status_code", None), 404)
    theirs = (await sql("SELECT id FROM merchant_payouts WHERE external_id = 'po_theirs'"))[0][0]
    _, err = await route(cp.deposit_detail, str(theirs))
    check("and this club cannot open theirs", getattr(err, "status_code", None), 404)
    async with Session() as db:
        await db.execute(text("UPDATE merchant_payouts SET amount = 100.00 WHERE external_id = 'po_1'"))
        await db.commit()
    det, _ = await route(cp.deposit_detail, deps["po_1"]["id"])
    check("if the lines ever do not add up to the deposit, the report says so and by how much", (det["ties"], det["difference"]), (False, -131.21))
    async with Session() as db:
        await db.execute(text("UPDATE merchant_payouts SET amount = 231.21 WHERE external_id = 'po_1'"))
        await db.commit()

    # ── E. the payments report knows the deposit ──
    print("\n# E. Each player payment knows its deposit")
    async with Session() as db:
        rep = await pr.build(db, await db.get(Organisation, org), start=today - timedelta(days=30), end=today)
    rows_ = {(r["player"], r["amount"], r["method"]): r for r in rep["rows"]}
    sam80 = rows_.get(("Sam Sledge", 80.0, "Stripe"), {})
    check("Sam's 80.00 went in po_1 (paid) and his refund in po_2", ([d["reference"] for d in sam80.get("deposits", [])], sam80.get("deposit_status")), (["po_1", "po_2"], "deposited"))
    bea60 = rows_.get(("Bea Bowler", 60.0, "Stripe"), {})
    check("Bea's 60.00 is in a deposit still in transit", ([d["reference"] for d in bea60.get("deposits", [])], bea60.get("deposit_status")), (["po_2"], "in_transit"))
    check("Sam's Square 12.00 went in Square's deposit", ([d["reference"] for d in rows_.get(("Sam Sledge", 12.0, "Square"), {}).get("deposits", [])]), ["sqpo_1"])
    check("Bea's 15.00 today is awaiting deposit", rows_.get(("Bea Bowler", 15.0, "Stripe"), {}).get("deposit_status"), "awaiting")
    check("a cash payment has no deposit at all", (rows_.get(("Sam Sledge", 20.0, "Cash"), {}).get("deposit_status"), rows_.get(("Sam Sledge", 20.0, "Cash"), {}).get("deposits")), (None, []))

    print("\n# E2. The payments report covers everyone who paid, for anything")
    nora = rows_.get(("Nora Member", 50.0, "Stripe"), {})
    check("a member portal payment is a card payment, with the fee Stripe took on it and its deposit",
          (nora.get("card"), nora.get("fee"), nora.get("net"), [d["reference"] for d in nora.get("deposits", [])], nora.get("category")),
          (True, 1.2, 48.8, ["po_1"], "fees_fines"))
    check("...a member who does not play has a tier and a balance but no teams", (nora.get("is_player"), nora.get("tier"), nora.get("balance_owing") is not None, nora.get("teams")), (False, "Senior", True, []))
    pat = rows_.get(("Pat Parent", 45.0, "Stripe"), {})
    check("a parent's teamwear payment: category, fee and net from its deposit, no balance", (pat.get("category"), pat.get("fee"), pat.get("net"), pat.get("deposit_status"), pat.get("balance_owing")), ("teamwear", 1.1, 43.9, "deposited", None))
    gail = rows_.get(("Gail Guest", 35.0, "Stripe"), {})
    check("a guest's merch order: category, fee and deposit", (gail.get("category"), gail.get("fee"), [d["reference"] for d in gail.get("deposits", [])]), ("merch", 0.9, ["po_1"]))
    ivy = rows_.get(("Ivy Visitor", 60.0, "Stripe"), {})
    check("a visitor's event tickets not paid out yet: awaiting, fee pending", (ivy.get("category"), ivy.get("description"), ivy.get("deposit_status"), ivy.get("fee_pending")), ("events", "Event: Presentation night (2 tickets)", "awaiting", True))
    sqtw = rows_.get(("Sam Sledge", 30.0, "Square"), {})
    check("Sam's Square teamwear payment shows the Square deposit and its fee", ([d["reference"] for d in sqtw.get("deposits", [])], sqtw.get("fee")), (["sqpo_1"], 0.75))
    async with Session() as db:
        only_events = await pr.build(db, await db.get(Organisation, org), start=today - timedelta(days=30), end=today, category="events")
        only_merch = await pr.build(db, await db.get(Organisation, org), start=today - timedelta(days=30), end=today, category="merch")
    check("filter by what it was for: events", [r["player"] for r in only_events["rows"]], ["Ivy Visitor"])
    check("filter by what it was for: merchandise", [r["player"] for r in only_merch["rows"]], ["Gail Guest"])

    # ── F. Square without the permission ──
    print("\n# F. A Square connection made before deposits")
    async with Session() as db:
        await db.execute(text("UPDATE merch_square_connections SET scopes = 'MERCHANT_PROFILE_READ ORDERS_READ ORDERS_WRITE PAYMENTS_WRITE' WHERE organisation_id = :o"), {"o": org})
        await db.commit()
    before = calls["square_entries"]
    async with Session() as db:
        res = await mp.sync_club(db, await db.get(Organisation, org))
    check("it is not read, and the result says it needs reconnecting", (res["square"], calls["square_entries"] == before), ({"needs_reconnect": True}, True))
    st, _ = await route(cp.status)
    check("the Card payments status says Square cannot read deposits", st["square"]["can_read_deposits"], False)

    # ── G. refresh and failures ──
    print("\n# G. Refresh, and a processor that fails")
    async def boom(*a, **k):
        raise stripe.error.APIConnectionError("network down")
    scc.list_payouts = boom
    async with Session() as db:
        res = await mp.sync_club(db, await db.get(Organisation, org))
    check("a Stripe failure is a message, not an error page", isinstance((res["stripe"] or {}).get("error"), str), True)
    scc.list_payouts = fake_payouts
    rate_limit._buckets.clear() if hasattr(rate_limit, "_buckets") else None
    r1, e1 = await route(cp.refresh_deposits)
    check("Refresh runs a read and answers with what it read", ("result" in (r1 or {}), e1), (True, None))
    errs = []
    for _ in range(4):
        _, e = await route(cp.refresh_deposits)
        errs.append(getattr(e, "status_code", None))
    check("Refresh cannot be hammered", 429 in errs, True)
    check("nothing about a deposit changed what anyone owes: the card payments are as they were",
          (await sql("SELECT count(*) FROM online_payments WHERE organisation_id = :o AND status = 'paid'", o=org))[0][0], 4)

    print(f"\n{base.PASS} passed, {base.FAIL} failed")
    for f in base.FAILURES:
        print("  FAIL:", f)
    await engine.dispose()
    sys.exit(1 if base.FAIL else 0)


asyncio.run(main())
