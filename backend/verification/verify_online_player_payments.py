"""Verification: paying what you owe the club by card, through the club's own merchant account.

Asked for: (1) a player who owes money can settle it online from the Club admin section of their page, only
when the club holds BetterAdmin and has a Stripe or Square merchant connected; (2) the Fines master can take
a card payment for a player at the fines session, only when a merchant is connected; (3) BetterAdmin has a
screen to connect Stripe or Square as that merchant.

Drives the SHIPPED route bodies and services (`services/online_pay`, `routers/public_player_pay`,
`routers/fines`, `routers/club_payments`, `routers/public_availability.get_my_profile`) against a real
Postgres. Only the two outside services are stubbed (Stripe Checkout and the Square payment link), and the
stubs record what they were asked for, so "the amount on the wire" is asserted, not assumed.

CONTROL MODE (`--control`): `online_pay.record_paid` is swapped for a naive recorder with no claim and no
dedupe reference. The replay and read-back checks must FAIL (a payment recorded twice) and nothing may crash.

Run:  DATABASE_URL=postgresql+asyncpg://... python verification/verify_online_player_payments.py [--control]
"""
from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import sys
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("SECRET_KEY", "verify-secret-key-for-tests-only")

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import verify_selection_same_day as base
from app.models.db import (
    FeeMember, FeeMemberSeason, FeePayment, FeeSchedule, Grade, MerchSquareConnection, Organisation, Player,
    Season, Team, User,
)

CONTROL = "--control" in sys.argv
engine = create_async_engine(os.environ["DATABASE_URL"], echo=False)
Session = async_sessionmaker(engine, expire_on_commit=False)
check = base.check


async def main():
    await base.build_schema()
    from app.services import fines_ddl, online_pay_ddl
    import importlib
    later = [importlib.import_module(f"app.services.{m}") for m in ("fines_note_ddl", "fines_cap_ddl")
             if importlib.util.find_spec(f"app.services.{m}")]
    async with engine.begin() as conn:
        for _ in range(2):  # the lifespan re-runs every list on every boot
            for stmt in fines_ddl.STATEMENTS + [x for m in later for x in m.STATEMENTS] + online_pay_ddl.STATEMENTS:
                await conn.execute(text(stmt))
        for mod in ("selection_lock_ddl", "team_sides_ddl", "fixture_side_ddl", "fixture_pin_ddl", "audit_ddl",
                    "availability_maybe_ddl", "player_dashboard_custom_ddl", "player_registration_ddl", "player_contact_ddl",
                    "player_action_photo_ddl", "player_cards_ddl", "player_card_swaps_ddl", "player_card_social_ddl",
                    "player_card_community_ddl", "player_card_packs_ddl", "player_card_designs_ddl", "player_card_gifts_ddl",
                    "player_card_photos_ddl", "player_card_looks_ddl", "player_card_challenges_ddl", "player_card_winner_ddl"):
            try:
                m = __import__(f"app.services.{mod}", fromlist=["STATEMENTS"])
            except ImportError:
                continue
            for stmt in m.STATEMENTS:
                await conn.execute(text(stmt))

    import app.routers.club_payments as cp
    import app.routers.fines as fr
    import app.routers.public_availability as pa
    import app.routers.public_player_pay as ppp
    import app.routers.public_square as psq
    import app.services.online_pay as op
    from app.services import player_dashboard
    import app.services.square_client as sqc
    import app.services.square_sync as sqs
    import app.services.stripe_connect_client as scc
    from app.config.settings import settings
    from jose import jwt as jose_jwt
    from starlette.requests import Request

    # ── the two outside services, stubbed and recording ─────────────────────
    stripe_calls: list[dict] = []
    stripe_paid = {"on": False, "amount": 0}
    square_calls: list[dict] = []
    square_order = {"state": "OPEN", "tenders": []}

    async def fake_stripe_create(**kw):
        stripe_calls.append(kw)
        n = len(stripe_calls)
        return SimpleNamespace(id=f"cs_test_{n}", url=f"https://stripe.test/pay/cs_test_{n}")

    async def fake_stripe_get(account, session_id):
        return SimpleNamespace(id=session_id, payment_status="paid" if stripe_paid["on"] else "unpaid",
                               amount_total=stripe_paid["amount"], payment_intent=f"pi_{session_id}")

    async def fake_square_link(token, **kw):
        square_calls.append(kw)
        n = len(square_calls)
        return {"id": f"link_{n}", "url": f"https://square.test/pay/{n}", "order_id": f"order_{n}"}

    async def fake_square_order(token, order_id):
        return {"id": order_id, **square_order}

    async def fake_token(db, conn):
        return "tok"

    scc.create_player_balance_checkout_session = fake_stripe_create
    scc.retrieve_checkout_session = fake_stripe_get
    sqc.create_payment_link = fake_square_link
    sqc.retrieve_order = fake_square_order
    sqs.ensure_fresh_token = fake_token
    settings.stripe_secret_key, settings.stripe_publishable_key = "sk_test_x", "pk_test_x"
    settings.square_app_id, settings.square_app_secret = "sq-app", "sq-secret"

    if CONTROL:
        real_record = op.record_paid

        async def naive_record(db, club, payment_id, *, paid_cents, ref):
            """No claim and a fresh reference each time, so a replay is recorded again."""
            row = (await db.execute(text("SELECT lines, player_id, provider FROM online_payments WHERE id = :i"),
                                    {"i": payment_id})).mappings().first()
            plan = row["lines"] if not isinstance(row["lines"], str) else json.loads(row["lines"])
            for ln in plan:
                if ln["kind"] == "fines":
                    await db.execute(text(
                        "INSERT INTO fine_payments (organisation_id, team_id, player_id, amount, paid_on, method) "
                        "VALUES (:o, :t, :p, :a, :d, 'Card')"),
                        {"o": club.id, "t": ln["team_id"], "p": row["player_id"], "a": ln["amount"], "d": date.today()})
                else:
                    db.add(FeePayment(member_season_id=uuid.UUID(ln["member_season_id"]), organisation_id=club.id,
                                      amount=ln["amount"], paid_at=date.today(), kind=ln["kind"], method="Stripe",
                                      source="stripe_connect", external_ref=f"naive:{uuid.uuid4()}"))
            await db.execute(text("UPDATE online_payments SET status='paid', completed_at=NOW() WHERE id = :i"), {"i": payment_id})
            await db.commit()
            return True
        op.record_paid = naive_record

    org, other_org, uid, season, grade, t1, t_other = (uuid.uuid4() for _ in range(7))
    ids = {n: uuid.uuid4() for n in ("sam", "ann", "stranger")}
    token = "tok-" + uuid.uuid4().hex
    pin_phones = {"sam": "0400000011", "ann": "0400000022"}

    async with Session() as db:
        db.add(Organisation(id=org, name="Pay CC", slug=f"pay-{org.hex[:8]}", module_overrides=["select", "fees"],
                            availability_link_token=token, availability_self_service_enabled=True,
                            availability_require_pin=True,
                            player_dashboard_modules=player_dashboard.store(["fees", "fines"])))
        db.add(Organisation(id=other_org, name="Elsewhere CC", slug=f"els-{other_org.hex[:8]}", module_overrides=["select", "fees"]))
        db.add(User(id=uid, username=f"u{uid.hex[:8]}", email=f"{uid.hex[:6]}@x.com", password_hash="x", display_name="Fi Fines"))
        db.add(Season(id=season, organisation_id=org, name="Summer 26/27", year=2026))
        await db.flush()
        db.add(Grade(id=grade, season_id=season, name="1st Grade", grassroots_id=str(grade)))
        await db.flush()
        db.add(Team(id=t1, organisation_id=org, name="1st XI", sequence=1, grade_id=grade))
        db.add(Team(id=t_other, organisation_id=other_org, name="Their XI", sequence=1))
        await db.flush()
        for k, nm in (("sam", "Sam Sledge"), ("ann", "Ann Anchor")):
            db.add(Player(id=ids[k], organisation_id=org, name=nm, gender="male", is_player=True, status="active", phone=pin_phones[k]))
        db.add(Player(id=ids["stranger"], organisation_id=other_org, name="Sid Elsewhere", gender="male", is_player=True, status="active"))
        await db.flush()
        for k in ("sam", "ann"):
            await db.execute(text("INSERT INTO team_members (team_id, player_id, organisation_id) VALUES (:t, :p, :o)"),
                             {"t": t1, "p": ids[k], "o": org})
        sched = FeeSchedule(id=uuid.uuid4(), organisation_id=org, season_id=season, name="Senior", membership_amount=100, match_day_rate=0)
        db.add(sched)
        fm = FeeMember(id=uuid.uuid4(), organisation_id=org, player_id=ids["sam"], full_name="Sam Sledge")
        db.add(fm)
        await db.flush()
        ms = FeeMemberSeason(id=uuid.uuid4(), member_id=fm.id, season_id=season, organisation_id=org, fee_schedule_id=sched.id)
        db.add(ms)
        await db.flush()
        # The club's own hand-typed payments: money in that no code may touch.
        manual_fee = FeePayment(id=uuid.uuid4(), member_season_id=ms.id, organisation_id=org, amount=40,
                                paid_at=date.today(), kind="membership", method="Cash")
        db.add(manual_fee)
        await db.execute(text("INSERT INTO fine_settings (team_id, organisation_id, enabled, payid) VALUES (:t, :o, true, 'pay@x.org')"), {"t": t1, "o": org})
        await db.execute(text("INSERT INTO fine_entries (organisation_id, team_id, player_id, reason, amount, fined_on) VALUES (:o,:t,:p,'Dropped catch',25,:d)"),
                         {"o": org, "t": t1, "p": ids["sam"], "d": date.today() - timedelta(days=7)})
        await db.execute(text("INSERT INTO fine_entries (organisation_id, team_id, player_id, reason, amount, fined_on) VALUES (:o,:t,:p,'Late',0.50,:d)"),
                         {"o": org, "t": t1, "p": ids["ann"], "d": date.today() - timedelta(days=7)})
        await db.execute(text("INSERT INTO fine_payments (organisation_id, team_id, player_id, amount, paid_on, method) VALUES (:o,:t,:p,5,:d,'Cash')"),
                         {"o": org, "t": t1, "p": ids["sam"], "d": date.today()})
        await db.commit()
        ms_id = ms.id
        manual_fee_id = manual_fee.id

    def req_for(pid):
        c = jose_jwt.encode({"club": str(org), "pid": str(pid), "typ": "avail",
                             "exp": datetime.now(timezone.utc) + timedelta(days=1)},
                            settings.secret_key, algorithm=settings.algorithm)
        return Request({"type": "http", "headers": [(b"cookie", f"{pa.COOKIE_NAME}={c}".encode())]})

    async def admin(fn, *args, club_id=org, **kw):
        async with Session() as db:
            club = await db.get(Organisation, club_id)
            user = await db.get(User, uid)
            try:
                return await fn(*args, db=db, club=club, user=user, **kw), None
            except HTTPException as e:
                return None, e

    async def profile(pid):
        async with Session() as db:
            return await pa.get_my_profile(token, req_for(pid), None, db)

    async def sql(q, **p):
        async with Session() as db:
            return (await db.execute(text(q), p)).fetchall()

    async def set_org(**kw):
        async with Session() as db:
            o = await db.get(Organisation, org)
            for k, v in kw.items():
                setattr(o, k, v)
            await db.commit()

    async def call(coro):
        try:
            return await coro, None
        except HTTPException as e:
            return None, e
        except op.PayError as e:
            return None, e

    def code(err):
        return getattr(err, "status_code", None) or getattr(err, "status", None)

    async def start(pid, provider, keys=None):
        async with Session() as db:
            club = await db.get(Organisation, org)
            player = await db.get(Player, pid)
            return await call(op.start_for_player(db, club, player, provider=provider, keys=keys))

    # ── A. DDL ──────────────────────────────────────────────────────────────
    print("\n# A. The DDL is idempotent and the pieces are there")
    check("online_payments exists with its unique external index", len(await sql(
        "SELECT 1 FROM pg_indexes WHERE indexname = 'uq_online_payments_external'")), 1)
    check("fine_payments gained source and external_ref and the unique reference index",
          (len(await sql("SELECT 1 FROM information_schema.columns WHERE table_name='fine_payments' AND column_name IN ('source','external_ref')")),
           len(await sql("SELECT 1 FROM pg_indexes WHERE indexname = 'uq_fine_payments_external_ref'"))), (2, 1))

    # ── B. who is offered what ──────────────────────────────────────────────
    print("\n# B. The offer: BetterAdmin, a merchant, and something owing")
    prof = await profile(ids["sam"])
    check("Sam owes 60 of membership and 20 of fines", (prof["fees"]["membership_outstanding"], prof["fines"][0]["owing"]), (60.0, 20.0))
    check("no merchant connected: no offer, however much is owed", prof["pay_online"], None)
    async with Session() as db:
        m = await op.merchant(db, await db.get(Organisation, org))
    check("merchant(): nothing ready", (m["stripe"], m["square"], m["available"]), (False, False, False))

    await set_org(stripe_connect_account_id="acct_test", stripe_connect_charges_enabled=True)
    async with Session() as db:
        m = await op.merchant(db, await db.get(Organisation, org))
    check("Stripe connected and charging: Stripe is ready, Square is not", (m["stripe"], m["square"]), (True, False))
    await set_org(stripe_connect_charges_enabled=False)
    async with Session() as db:
        m = await op.merchant(db, await db.get(Organisation, org))
    check("a Stripe account not yet charging is not ready", m["stripe"], False)
    await set_org(stripe_connect_charges_enabled=True)

    prof = await profile(ids["sam"])
    offer = prof["pay_online"] or {}
    check("with a merchant: the offer lists membership and the squad's fines",
          ([l["key"] for l in offer.get("lines", [])], [l["amount"] for l in offer.get("lines", [])], offer.get("total")),
          (["membership", f"fines:{t1}"], [60.0, 20.0], 80.0))
    check("the offer says which merchants are on", offer.get("providers"), {"stripe": True, "square": False})

    await set_org(module_overrides=["select"])
    prof = await profile(ids["sam"])
    check("a club without BetterAdmin is never offered it, merchant or not", prof["pay_online"], None)
    await set_org(module_overrides=["select", "fees"])

    prof_ann = await profile(ids["ann"])
    check("a player who owes fifty cents is offered it (the screen greys it under the $1 minimum)",
          (prof_ann["pay_online"] or {}).get("total"), 0.5)

    # ── C. opening a checkout ───────────────────────────────────────────────
    print("\n# C. Opening a card payment from the page")
    res, err = await start(ids["sam"], "stripe")
    check("all owing: one Stripe session for 80.00 on the club's account", (len(stripe_calls), stripe_calls[-1]["amount_cents"], stripe_calls[-1]["connected_account_id"]) if stripe_calls else None,
          (1, 8000, "acct_test"))
    check("the session carries the payment id the webhook reads back", stripe_calls[-1]["payment_id"], (res or {}).get("id"))
    check("the player comes back to their own page, with the payment named in the address",
          (f"/playerdash/{token}?paid=stripe&payment={(res or {}).get('id')}" in stripe_calls[-1]["success_url"]), True)
    first_id = (res or {}).get("id")
    rows = await sql("SELECT status, amount, source, provider FROM online_payments WHERE id = :i", i=uuid.UUID(first_id))
    check("one open row, source dashboard, 80.00", (rows[0][0], float(rows[0][1]), rows[0][2], rows[0][3]), ("open", 80.0, "dashboard", "stripe"))

    res2, err = await start(ids["sam"], "stripe", keys=["membership"])
    check("ticking only membership opens 60.00", stripe_calls[-1]["amount_cents"], 6000)
    async with Session() as db:
        club = await db.get(Organisation, org)
        player = await db.get(Player, ids["sam"])
        body = ppp.PayIn.model_validate({"provider": "stripe", "keys": ["membership"], "amount": 1})
        await call(op.start_for_player(db, club, player, provider=body.provider, keys=body.keys))
    check("a figure sent from the page is ignored: the server reads the ledgers", stripe_calls[-1]["amount_cents"], 6000)
    res, err = await start(ids["sam"], "stripe", keys=["nonsense"])
    check("a key that is not owing is 'nothing owing', not a payment", code(err), 409)
    res, err = await start(ids["sam"], "square")
    check("Square is refused while it is not connected", code(err), 409)
    res, err = await start(ids["sam"], "paypal")
    check("an unknown provider is a 404", code(err), 404)
    res, err = await start(ids["ann"], "stripe")
    check("under $1 is refused with a reason", (code(err), "directly" in str(err)), (422, True))
    n_before = len(stripe_calls)
    async with Session() as db:
        club = await db.get(Organisation, org)
        player = await db.get(Player, ids["sam"])
        club.module_overrides = ["select"]
        res, err = await call(op.start_for_player(db, club, player, provider="stripe"))
    check("the server refuses a club without BetterAdmin even if the page asks", (code(err), len(stripe_calls)), (404, n_before))

    # ── D. recorded once ────────────────────────────────────────────────────
    print("\n# D. The Stripe webhook records it once")
    async def deliver(payment_id, cents, pi="pi_first"):
        async with Session() as db:
            await op.stripe_completed(db, await db.get(Organisation, org), {
                "id": "cs_test_1", "payment_status": "paid", "amount_total": cents, "payment_intent": pi,
                "metadata": {"purpose": "player_balance", "payment_id": str(payment_id), "org_id": str(org)}})
    await deliver(first_id, 8000)
    fp = await sql("SELECT amount, kind, method, source, external_ref FROM fee_payments WHERE member_season_id = :m AND source = 'stripe_connect'", m=ms_id)
    check("a 60.00 Stripe membership payment is in the fee ledger", [(float(r[0]), r[1], r[2]) for r in fp], [(60.0, "membership", "Stripe")])
    fn = await sql("SELECT amount, method, source, team_id FROM fine_payments WHERE source IS NOT NULL")
    check("a 20.00 card payment is in the squad's pot", [(float(r[0]), r[1], r[3]) for r in fn], [(20.0, "Card (Stripe)", t1)])
    prof = await profile(ids["sam"])
    check("Sam owes nothing now, and the offer is gone", (prof["fees"]["total_outstanding"], prof["fines"][0]["owing"], prof["pay_online"]), (0.0, 0.0, None))
    check("the row reads paid", (await sql("SELECT status FROM online_payments WHERE id = :i", i=uuid.UUID(first_id)))[0][0], "paid")

    await deliver(first_id, 8000)  # Stripe replays a webhook
    fp2 = await sql("SELECT count(*) FROM fee_payments WHERE member_season_id = :m AND source = 'stripe_connect'", m=ms_id)
    fn2 = await sql("SELECT count(*) FROM fine_payments WHERE source IS NOT NULL")
    check("a replayed webhook records nothing more", (fp2[0][0], fn2[0][0]), (1, 1))
    check("Sam's balance is still nothing after the replay", (await profile(ids["sam"]))["fees"]["total_outstanding"], 0.0)

    kept = await sql("SELECT amount, method, source FROM fee_payments WHERE id = :i", i=manual_fee_id)
    check("the club's hand-typed fee payment is untouched", (float(kept[0][0]), kept[0][1], kept[0][2]), (40.0, "Cash", "manual"))
    kept = await sql("SELECT count(*), COALESCE(SUM(amount),0) FROM fine_payments WHERE method = 'Cash'")
    check("and so is the hand-typed fines payment", (kept[0][0], float(kept[0][1])), (1, 5.0))

    # The page asks for it back after the redirect.
    async with Session() as db:
        club = await db.get(Organisation, org)
        st = await call(ppp.status(token, first_id, req_for(ids["sam"]), db))
    check("the page can read its payment back: paid", (st[0] or {}).get("status"), "paid")
    async with Session() as db:
        st = await call(ppp.status(token, first_id, req_for(ids["ann"]), db))
    check("another player cannot read it", code(st[1]), 404)

    # ── E. late webhook: the Fines master's screen reads it back ────────────
    print("\n# E. The Fines master takes a card payment")
    await set_org(module_overrides=["select", "fees"])
    async with Session() as db:
        await db.execute(text("INSERT INTO fine_entries (organisation_id, team_id, player_id, reason, amount, fined_on) VALUES (:o,:t,:p,'Sunnies',15,:d)"),
                         {"o": org, "t": t1, "p": ids["sam"], "d": date.today()})
        await db.commit()
    opts, _ = await admin(fr.online_options)
    check("options: Stripe on, Square off, available", (opts["stripe"], opts["square"], opts["available"]), (True, False, True))
    res, err = await admin(fr.start_online, str(t1), fr.OnlineIn(player_id=str(ids["sam"]), provider="stripe"))
    fines_pay = (res or {}).get("id")
    check("defaults to what they owe: 15.00 on the club's account", (stripe_calls[-1]["amount_cents"], stripe_calls[-1]["connected_account_id"]), (1500, "acct_test"))
    check("it returns the link for the QR code", (res or {}).get("url", "").startswith("https://stripe.test/"), True)
    check("it goes back to the club's site, not a player's page",
          (f"/pay-{org.hex[:8]}?paid=1" in stripe_calls[-1]["success_url"], "/playerdash/" in stripe_calls[-1]["success_url"]), (True, False))
    async with Session() as db:
        st = await call(op.refresh(db, await db.get(Organisation, org), fines_pay, source="fines"))
    check("while unpaid, the screen reads 'open'", (st[0] or {}).get("status"), "open")
    stripe_paid.update(on=True, amount=1500)
    async with Session() as db:
        st = await call(op.refresh(db, await db.get(Organisation, org), fines_pay, source="fines"))
    check("the webhook was late; reading the session back records it", (st[0] or {}).get("status"), "paid")
    rows = await sql("SELECT amount, method, recorded_by FROM fine_payments WHERE source IS NOT NULL AND amount = 15")
    check("recorded as 15.00, by the Fines master who took it", [(float(r[0]), r[1], r[2]) for r in rows], [(15.0, "Card (Stripe)", uid)])
    async with Session() as db:
        await call(op.refresh(db, await db.get(Organisation, org), fines_pay, source="fines"))
    check("reading it back again records nothing more", (await sql("SELECT count(*) FROM fine_payments WHERE amount = 15 AND source IS NOT NULL"))[0][0], 1)
    async with Session() as db:
        st = await call(op.refresh(db, await db.get(Organisation, org), first_id, source="fines"))
    check("a screen cannot read a player's own-page payment", code(st[1]), 404)
    _, err = await admin(fr.start_online, str(t_other), fr.OnlineIn(player_id=str(ids["sam"]), provider="stripe"))
    check("another club's squad is a 404", code(err), 404)
    _, err = await admin(fr.start_online, str(t1), fr.OnlineIn(player_id=str(ids["stranger"]), provider="stripe"))
    check("another club's player is a 404", code(err), 404)
    _, err = await admin(fr.start_online, str(t1), fr.OnlineIn(player_id=str(ids["sam"]), provider="stripe"))
    check("a player who owes nothing needs a typed amount", code(err), 422)
    res, err = await admin(fr.start_online, str(t1), fr.OnlineIn(player_id=str(ids["sam"]), provider="stripe", amount="7.5"))
    check("a typed amount is taken as typed", stripe_calls[-1]["amount_cents"], 750)
    _, err = await admin(fr.start_online, str(t1), fr.OnlineIn(player_id=str(ids["sam"]), provider="stripe", amount="0.5"))
    check("under $1 is refused", code(err), 422)
    _, err = await admin(fr.start_online, str(t1), fr.OnlineIn(player_id=str(ids["sam"]), provider="stripe", amount="-3"))
    check("a negative amount is refused", code(err), 422)
    await set_org(stripe_connect_account_id=None, stripe_connect_charges_enabled=False)
    opts, _ = await admin(fr.online_options)
    check("with no merchant the Fines screen is offered nothing", opts["available"], False)
    _, err = await admin(fr.start_online, str(t1), fr.OnlineIn(player_id=str(ids["sam"]), provider="stripe", amount="9"))
    check("and the server refuses it too", code(err), 409)

    # ── F. Square ───────────────────────────────────────────────────────────
    print("\n# F. Square payment links")
    async with Session() as db:
        db.add(MerchSquareConnection(organisation_id=org, access_token="sq-token", location_id="L1", location_name="Clubrooms", can_take_payments=False))
        await db.commit()
    async with Session() as db:
        m = await op.merchant(db, await db.get(Organisation, org))
    check("a Square connection from before card payments needs reconnecting", (m["square"], m["square_needs_reconnect"]), (False, True))
    async with Session() as db:
        conn = (await db.execute(text("SELECT id FROM merch_square_connections WHERE organisation_id = :o"), {"o": org})).first()
        await db.execute(text("UPDATE merch_square_connections SET can_take_payments = true WHERE organisation_id = :o"), {"o": org})
        await db.commit()
    async with Session() as db:
        m = await op.merchant(db, await db.get(Organisation, org))
    check("reconnected with a location: Square is ready", (m["square"], m["available"]), (True, True))
    async with Session() as db:
        await db.execute(text("INSERT INTO fine_entries (organisation_id, team_id, player_id, reason, amount, fined_on) VALUES (:o,:t,:p,'Late',12,:d)"),
                         {"o": org, "t": t1, "p": ids["sam"], "d": date.today()})
        await db.commit()
    res, err = await start(ids["sam"], "square")
    sq_id = (res or {}).get("id")
    check("a link for 12.00 on the club's location", (square_calls[-1]["amount_cents"], square_calls[-1]["location_id"]) if square_calls else None, (1200, "L1"))
    async with Session() as db:
        n = await op.check_square(db, await db.get(Organisation, org), sq_id)
    check("read back while unpaid: nothing recorded", n, 0)
    square_order.update(state="COMPLETED", tenders=[{"amount_money": {"amount": 1200}}])
    async with Session() as db:
        n = await op.check_square(db, await db.get(Organisation, org), sq_id)
    check("read back once paid: recorded", n, 1)
    async with Session() as db:
        n = await op.check_square(db, await db.get(Organisation, org), sq_id)
    check("the 15 minute job finding it again records nothing more", n, 0)
    rows = await sql("SELECT amount, method FROM fine_payments WHERE method = 'Card (Square)'")
    check("one 12.00 Square payment in the pot", [(float(r[0]), r[1]) for r in rows], [(12.0, "Card (Square)")])

    # ── G. the BetterAdmin setup screen ─────────────────────────────────────
    print("\n# G. BetterAdmin > Payments: connecting the merchant account")
    async with Session() as db:
        club = await db.get(Organisation, org)
        s = await cp.status(club=club, db=db)
    check("status reports Square ready and Stripe not connected", (s["square"]["can_take_payments"], s["stripe"]["connected"], s["ready"]["available"]), (True, False, True))
    check("status counts what is still open", isinstance(s["open_links"], dict), True)
    async with Session() as db:
        club = await db.get(Organisation, org)
        user = await db.get(User, uid)
        r = await cp.square_connect_url(current_user=user, club=club)
    state = r["url"].split("state=")[1].split("&")[0]
    payload = jose_jwt.decode(state, settings.secret_key, algorithms=[settings.algorithm])
    check("Square's connect link asks to come back to this screen", payload.get("ret"), "payments")
    check("the callback returns to Payments for that name", psq._back(True, ret="payments").headers["location"].endswith("/admin/clubhouse/payments?connected=1"), True)
    check("and to BetterMerch for the old link", psq._back(True).headers["location"].endswith("/admin/merch/square?connected=1"), True)
    check("an unknown return name is never followed", psq._back(True, ret="https://evil.test").headers["location"].endswith("/admin/merch/square?connected=1"), True)
    async with Session() as db:
        club = await db.get(Organisation, org)
        club.stripe_connect_account_id = "acct_x"
        club.stripe_connect_charges_enabled = True
        await db.commit()
        s = await cp.stripe_disconnect(club=club, db=db)
    check("disconnecting Stripe clears it and leaves Square", (s["stripe"]["connected"], s["ready"]["stripe"], s["ready"]["square"]), (False, False, True))
    async with Session() as db:
        club = await db.get(Organisation, org)
        s = await cp.square_disconnect(club=club, db=db)
    check("disconnecting Square leaves nothing ready", s["ready"]["available"], False)

    print(f"\n{base.PASS} passed, {base.FAIL} failed")
    for f in base.FAILURES:
        print("  FAIL:", f)
    await engine.dispose()
    sys.exit(1 if base.FAIL else 0)


asyncio.run(main())
