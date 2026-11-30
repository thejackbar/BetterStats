"""Paying what you owe the club by card, through the club's own merchant account.

Two doors, one engine:

* the player's own page (``routers/public_player_pay``): the "Club admin" section offers what the player
  owes (membership, match fees, each squad's fines) and a button per merchant the club has connected;
* the Fines master (``routers/fines``): at the fines session they open a card payment for one player, show
  its QR code or link, and the screen waits for it to land.

The merchant is whatever the club connected in BetterAdmin > Payments: Stripe Connect
(``organisations.stripe_connect_*``) or Square (``merch_square_connections``). The money goes straight to the
club. Nothing here holds a balance. What a player owes is still derived from the fee and fine ledgers; a
checkout row (``online_payments``) only fixes the PLAN at the moment the link was made (how much goes to
which ledger) and is recorded into those ledgers once, when the provider reports it paid:

* a Stripe Checkout Session is read from its webhook (``stripe_connect_billing``) or, when the webhook is late,
  by reading the session back;
* a Square payment link has no webhook here, so it is read back when the player returns, when the Fines
  master's screen polls, and every 15 minutes (``run_square_checks``).

Recording is idempotent three ways: the row is claimed ``open`` to ``paid`` in the same transaction as its
ledger rows, ``fee_payments.external_ref`` and ``fine_payments.external_ref`` are unique per club, and a
replayed webhook finds the row already ``paid``. Rows are never deleted; a payment recorded in error is voided
or removed by the club in the ledger as before. A club's hand-typed payments are never touched.
"""
from __future__ import annotations

import json
import logging
import uuid
from datetime import date, timedelta, datetime, timezone
from decimal import Decimal
from typing import Optional

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.modules import MODULE_ADMIN, expand_billing_module, org_has_module
from app.config.settings import settings
from app.models.db import FeeMember, FeeMemberSeason, FeePayment, MerchSquareConnection, Organisation, Player
from app.services import fees as fee_service
from app.services import fines as fines_svc
from app.services import player_dashboard

logger = logging.getLogger(__name__)

# Card processors reject very small charges. Under this the player pays the club directly.
MIN_CARD = Decimal("1.00")
SOURCES = ("dashboard", "fines")
# A link nobody paid is read for a week at most (Stripe's own session lapses after a day).
SQUARE_READ_DAYS = 7
STRIPE_LIFE = timedelta(days=1)
SQUARE_LIFE = timedelta(days=SQUARE_READ_DAYS)
METHOD_NAME = {"stripe": "Stripe", "square": "Square"}
FEE_SOURCE = {"stripe": "stripe_connect", "square": "square_link"}


class PayError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _dec(v) -> Decimal:
    return Decimal(str(v or 0)).quantize(Decimal("0.01"))


def money(v) -> str:
    return f"${_dec(v):,.2f}"


# ── the club's merchant account ─────────────────────────────────────────────

def betteradmin(club: Organisation) -> bool:
    """Whether the club holds BetterAdmin (the fees, comms, merch and CRM bundle moves as one)."""
    return any(org_has_module(club, m) for m in expand_billing_module(MODULE_ADMIN))


async def _square_conn(db: AsyncSession, club) -> Optional[MerchSquareConnection]:
    return (await db.execute(
        select(MerchSquareConnection).where(MerchSquareConnection.organisation_id == club.id)
    )).scalar_one_or_none()


async def merchant(db: AsyncSession, club: Organisation) -> dict:
    """Which card merchants the club has ready to take a payment. ``square_needs_reconnect`` is a Square
    connection made before card payments were asked for: it reads sales but cannot take money."""
    stripe_ok = bool(settings.stripe_configured and club.stripe_connect_account_id and club.stripe_connect_charges_enabled)
    conn = await _square_conn(db, club)
    has_token = bool(conn and conn.access_token)
    square_ok = bool(settings.square_configured and has_token and conn.location_id and conn.can_take_payments)
    return {
        "stripe": stripe_ok,
        "square": square_ok,
        "square_needs_reconnect": bool(has_token and not conn.can_take_payments),
        "square_needs_location": bool(has_token and conn.can_take_payments and not conn.location_id),
        "available": stripe_ok or square_ok,
    }


# ── what a player owes, as payable lines ────────────────────────────────────

def lines_from(fees: Optional[dict], fines: Optional[list]) -> list[dict]:
    """The payable lines from the figures the page already holds: membership, match fees, one per squad's
    fines. Only what is owing (more than zero); credit is never a line. ``key`` is what the page sends back."""
    out: list[dict] = []
    if fees and fees.get("on_record"):
        if (fees.get("membership_outstanding") or 0) > 0:
            out.append({"key": "membership", "kind": "membership", "label": "Membership",
                        "amount": float(_dec(fees["membership_outstanding"]))})
        if (fees.get("match_fee_outstanding") or 0) > 0:
            out.append({"key": "match_day", "kind": "match_day", "label": "Match fees",
                        "amount": float(_dec(fees["match_fee_outstanding"]))})
    for f in fines or []:
        if (f.get("owing") or 0) > 0 and f.get("team_id"):
            out.append({"key": f"fines:{f['team_id']}", "kind": "fines", "team_id": f["team_id"],
                        "label": f"Fines: {f['squad']}", "amount": float(_dec(f["owing"]))})
    return out


async def current_lines(db: AsyncSession, club: Organisation, player: Player) -> list[dict]:
    """What the player owes right now, read the way their page reads it, and only for the modules the
    club serves them (fees needs the PIN on; fines needs the squad to have Fines on)."""
    served = player_dashboard.served_modules(club)
    fees = await player_dashboard.fees_owing(db, club, player) if "fees" in served else None
    fines = await fines_svc.player_fines(db, club.id, player.id) if "fines" in served else None
    return lines_from(fees, fines)


async def dashboard_offer(db: AsyncSession, club: Organisation, fees, fines) -> Optional[dict]:
    """What the player's page shows under "Pay online": null unless the club holds BetterAdmin, has a
    merchant ready and the player owes something."""
    if not betteradmin(club):
        return None
    lines = lines_from(fees, fines)
    if not lines:
        return None
    m = await merchant(db, club)
    if not m["available"]:
        return None
    return {"providers": {"stripe": m["stripe"], "square": m["square"]}, "lines": lines,
            "total": float(sum(_dec(l["amount"]) for l in lines)), "minimum": float(MIN_CARD)}


# ── opening a checkout ──────────────────────────────────────────────────────

def _site(club: Organisation) -> str:
    base = settings.public_base_url.rstrip("/")
    return f"{base}/{club.slug}" if getattr(club, "slug", None) else base


def _dashboard_link(club: Organisation) -> str:
    base = settings.public_base_url.rstrip("/")
    return f"{base}/playerdash/{club.availability_link_token}" if club.availability_link_token else _site(club)


async def _fee_member_season_id(db: AsyncSession, club, player) -> Optional[uuid.UUID]:
    from app.services import fees as fee_service
    member = (await db.execute(select(FeeMember).where(
        FeeMember.organisation_id == club.id, FeeMember.player_id == player.id))).scalar_one_or_none()
    if member is None:
        return None
    snap = await fee_service.member_financial_snapshot(db, club.id, member.id)
    if snap is None:
        return None
    return (await db.execute(select(FeeMemberSeason.id).where(
        FeeMemberSeason.member_id == member.id, FeeMemberSeason.season_id == snap["season_id"]))).scalar_one_or_none()


async def _open(db: AsyncSession, club: Organisation, *, player: Player, provider: str, plan: list[dict],
                source: str, created_by, ok_url: str, cancel_url: str, label: str) -> dict:
    if provider not in METHOD_NAME:
        raise PayError("Unknown payment method", 404)
    if source not in SOURCES:
        raise PayError("Unknown payment source", 400)
    total = sum((_dec(l["amount"]) for l in plan), Decimal("0"))
    if total < MIN_CARD:
        raise PayError(f"Card payments start at {money(MIN_CARD)}. Pay this one to the club directly.", 422)
    if total > fines_svc.MAX_AMOUNT:
        raise PayError("That amount is too large", 422)
    m = await merchant(db, club)
    if not m[provider]:
        raise PayError(f"Card payment through {METHOD_NAME[provider]} isn't set up for this club.", 409)

    payment_id = uuid.uuid4()
    ok_url = ok_url.replace("{id}", str(payment_id))
    cancel_url = cancel_url.replace("{id}", str(payment_id))
    cents = int((total * 100).to_integral_value())
    description = f"{club.name}: {label}"[:250]
    ext_id = provider_order = url = None
    if provider == "stripe":
        from app.services import stripe_connect_client
        cs = await stripe_connect_client.create_player_balance_checkout_session(
            connected_account_id=club.stripe_connect_account_id, payment_id=str(payment_id), org_id=str(club.id),
            description=description, amount_cents=cents, success_url=ok_url, cancel_url=cancel_url)
        ext_id, url = cs.id, cs.url
    else:
        from app.services import square_client
        from app.services.square_sync import ensure_fresh_token
        conn = await _square_conn(db, club)
        token = await ensure_fresh_token(db, conn)
        link = await square_client.create_payment_link(
            token, location_id=conn.location_id, name=description, amount_cents=cents,
            currency=settings.stripe_currency or "aud", idempotency_key=str(payment_id), redirect_url=ok_url,
            reference=f"{player.display_name}: {label}"[:500])
        if not link.get("url"):
            raise PayError("Square did not return a payment page. Try again.", 502)
        ext_id, provider_order, url = link.get("id"), link.get("order_id"), link["url"]

    await db.execute(text(
        "INSERT INTO online_payments (id, organisation_id, player_id, source, provider, external_id, "
        "provider_order_id, url, amount, lines, created_by) VALUES (CAST(:id AS UUID), CAST(:o AS UUID), "
        "CAST(:p AS UUID), :s, :pr, :x, :po, :u, :a, CAST(:l AS JSONB), CAST(:by AS UUID))"),
        {"id": str(payment_id), "o": str(club.id), "p": str(player.id), "s": source, "pr": provider, "x": ext_id,
         "po": provider_order, "u": url, "a": total, "by": str(created_by) if created_by else None,
         "l": json.dumps([{**l, "amount": str(_dec(l["amount"]))} for l in plan])})
    await db.commit()
    return {"id": str(payment_id), "url": url, "amount": float(total), "provider": provider, "status": "open"}


def parse_pay_amount(value, total: Decimal) -> Decimal:
    """The amount a player chose to pay: the whole of what is ticked unless they typed less. Never under the
    card minimum, never more than they owe (a Fines master can take more; a player paying themselves cannot)."""
    if value in (None, ""):
        return total
    try:
        amt = Decimal(str(value)).quantize(Decimal("0.01"))
    except Exception:
        raise PayError("Enter an amount like 25 or 12.50", 422)
    if amt < MIN_CARD:
        raise PayError(f"Card payments start at {money(MIN_CARD)}.", 422)
    if amt > total:
        raise PayError(f"That is more than the {money(total)} you owe.", 422)
    return amt


def spread(lines: list[dict], amount: Decimal) -> list[dict]:
    """What each payable line takes of a part payment: lines in their listed order (membership, match fees,
    then each squad's fines), each filled before the next. A line that takes nothing is left out."""
    left = amount
    out = []
    for l in lines:
        take = min(_dec(l["amount"]), left)
        if take > 0:
            out.append({**l, "amount": float(take)})
            left -= take
    return out


async def start_for_player(db: AsyncSession, club: Organisation, player: Player, *, provider: str,
                           keys: Optional[list[str]] = None, amount=None) -> dict:
    """The player's own page: pay some or all of what they owe. The amounts are read again here from the
    ledgers, never taken from the page, so a stale page cannot pay the wrong figure. ``amount`` is how much
    of it they chose to pay now: absent means everything ticked, and it can be reduced to any amount from
    $1.00 up. The ledgers then show exactly that much less owing, because what is owed is derived from them."""
    if not betteradmin(club):
        raise PayError("Online payment isn't available for this club.", 404)
    lines = await current_lines(db, club, player)
    if keys:
        wanted = set(keys)
        lines = [l for l in lines if l["key"] in wanted]
    if not lines:
        raise PayError("There is nothing owing to pay.", 409)
    total = sum((_dec(l["amount"]) for l in lines), Decimal("0"))
    chosen = parse_pay_amount(amount, total)
    lines = spread(lines, chosen)
    plan = []
    for l in lines:
        row = {"kind": l["kind"], "amount": l["amount"], "label": l["label"]}
        if l["kind"] == "fines":
            row["team_id"] = l["team_id"]
        else:
            msid = await _fee_member_season_id(db, club, player)
            if msid is None:
                raise PayError("No fees are recorded for you this season.", 409)
            row["member_season_id"] = str(msid)
        plan.append(row)
    back = _dashboard_link(club)
    label = ", ".join(l["label"] for l in lines)
    # {id} is filled in by _open once the checkout has one, so the page can read this exact payment back.
    return await _open(
        db, club, player=player, provider=provider, plan=plan, source="dashboard", created_by=None,
        ok_url=f"{back}?paid={provider}&payment={{id}}", cancel_url=back, label=f"{label} ({player.display_name})")


async def start_for_fines(db: AsyncSession, club: Organisation, user, *, team_id, player_id, provider: str,
                          amount=None) -> dict:
    """The Fines master takes a card payment for one player into one squad's pot. ``amount`` defaults to what
    the player owes; a typed amount is allowed (more than they owe becomes credit, as for any payment)."""
    row = (await db.execute(text(
        "SELECT t.id, COALESCE(NULLIF(t.short_name, ''), t.name) AS name FROM teams t "
        "WHERE t.id = :t AND t.organisation_id = :org"), {"t": team_id, "org": club.id})).mappings().first()
    if row is None:
        raise PayError("Squad not found", 404)
    player = (await db.execute(select(Player).where(
        Player.id == player_id, Player.organisation_id == club.id))).scalar_one_or_none()
    if player is None:
        raise PayError("That player isn't in this club", 404)
    if amount in (None, ""):
        mine = (await fines_svc.squad_totals(db, club.id, row["id"])).get(player.id, {"fined": 0.0, "paid": 0.0})
        owing = _dec(mine["fined"]) - _dec(mine["paid"])
        if owing <= 0:
            raise PayError("They owe nothing in this squad. Enter an amount to take.", 422)
        amt = owing
    else:
        try:
            amt = fines_svc.parse_amount(amount)
        except ValueError as e:
            raise PayError(str(e), 422)
    plan = [{"kind": "fines", "team_id": str(row["id"]), "amount": str(amt), "label": f"Fines: {row['name']}"}]
    site = _site(club)
    return await _open(
        db, club, player=player, provider=provider, plan=plan, source="fines",
        created_by=getattr(user, "id", None), ok_url=f"{site}?paid=1", cancel_url=site,
        label=f"Fines: {row['name']} ({player.display_name})")


# ── recording a paid checkout ───────────────────────────────────────────────

def _allocate(lines: list[dict], paid: Decimal) -> list[tuple[dict, Decimal]]:
    """Spread what was paid over the planned lines in order. Normally it equals the plan to the cent. If it
    ever differs, the earlier lines are filled first and any surplus rides on the last (credit, as for any
    overpayment)."""
    out: list[tuple[dict, Decimal]] = []
    left = paid
    for ln in lines:
        take = min(_dec(ln["amount"]), left)
        if take > 0:
            out.append((ln, take))
            left -= take
    if left > 0 and out:
        ln, amt = out[-1]
        out[-1] = (ln, amt + left)
    return out


async def record_paid(db: AsyncSession, club: Organisation, payment_id, *, paid_cents: int, ref: str) -> bool:
    """Claim the row and write its ledger rows in one transaction. False when it was already paid (a
    replayed webhook, a second read-back) or nothing was collected."""
    if paid_cents <= 0:
        return False
    claimed = (await db.execute(text(
        "UPDATE online_payments SET status = 'paid', completed_at = NOW(), paid_amount = :pa, merchant_reference = :ref "
        "WHERE id = CAST(:i AS UUID) AND organisation_id = CAST(:o AS UUID) AND status = 'open' "
        "RETURNING provider, player_id, created_by, lines"),
        {"i": str(payment_id), "o": str(club.id), "pa": Decimal(paid_cents) / 100, "ref": ref})).mappings().first()
    if claimed is None:
        return False
    provider = claimed["provider"]
    paid = Decimal(paid_cents) / 100
    # The club's day, not the server's: the same clock the fee ledger and the payments report use.
    today = datetime.now(fee_service.FEE_TZ).date()
    plan = claimed["lines"]
    if isinstance(plan, str):  # a raw SQL read hands JSONB back as text
        plan = json.loads(plan)
    for ln, amount in _allocate(list(plan or []), paid):
        eref = f"playerpay:{provider}:{ref}:{ln['kind']}" + (f":{ln['team_id']}" if ln["kind"] == "fines" else "")
        if ln["kind"] == "fines":
            await db.execute(text(
                "INSERT INTO fine_payments (organisation_id, team_id, player_id, amount, paid_on, method, note, "
                "recorded_by, source, external_ref) VALUES (CAST(:o AS UUID), CAST(:t AS UUID), CAST(:p AS UUID), "
                ":a, :d, :m, :n, CAST(:by AS UUID), :s, :x) "
                "ON CONFLICT (organisation_id, external_ref) WHERE external_ref IS NOT NULL DO NOTHING"),
                {"o": str(club.id), "t": ln["team_id"], "p": str(claimed["player_id"]), "a": amount, "d": today,
                 "m": f"Card ({METHOD_NAME[provider]})", "n": "Paid online",
                 "by": str(claimed["created_by"]) if claimed["created_by"] else None,
                 "s": FEE_SOURCE[provider], "x": eref})
        else:
            try:
                async with db.begin_nested():
                    db.add(FeePayment(
                        member_season_id=uuid.UUID(str(ln["member_season_id"])), organisation_id=club.id,
                        amount=amount, paid_at=today, kind=ln["kind"], method=METHOD_NAME[provider],
                        source=FEE_SOURCE[provider], external_ref=eref, notes="Paid online from the player page"))
            except IntegrityError:
                pass  # already recorded under this reference
    await db.commit()
    await capture_fee(db, club, payment_id)  # best effort, after the money is safely recorded
    return True


async def stripe_completed(db: AsyncSession, club: Organisation, data_object: dict) -> None:
    """Webhook: a player balance Checkout Session completed."""
    pid = (data_object.get("metadata") or {}).get("payment_id")
    if not pid or data_object.get("payment_status") not in (None, "paid"):
        return
    ref = data_object.get("payment_intent") or data_object.get("id")
    await record_paid(db, club, pid, paid_cents=int(data_object.get("amount_total") or 0), ref=str(ref))


# ── the merchant's fee ──────────────────────────────────────────────────────

FEE_ATTEMPTS = 12                     # a fee is read this many times, then left as "pending"
FEE_RETRY_AFTER = timedelta(minutes=30)


async def capture_fee(db: AsyncSession, club: Organisation, payment_id) -> Optional[Decimal]:
    """Read the processing fee the processor took on a paid checkout and store it. Best effort and never
    raises: the money is already recorded, and a fee that is not posted yet stays NULL (shown as pending) and
    is tried again later (``backfill_fees``). Zero is a real fee; NULL is "not known"."""
    try:
        row = (await db.execute(text(
            "SELECT id, provider, merchant_reference, provider_order_id FROM online_payments "
            "WHERE id = CAST(:i AS UUID) AND organisation_id = CAST(:o AS UUID) AND status = 'paid'"),
            {"i": str(payment_id), "o": str(club.id)})).mappings().first()
        if row is None:
            return None
        cents = None
        if row["provider"] == "stripe" and club.stripe_connect_account_id and (row["merchant_reference"] or "").startswith("pi_"):
            from app.services import stripe_connect_client
            cents = await stripe_connect_client.retrieve_payment_fee(club.stripe_connect_account_id, row["merchant_reference"])
        elif row["provider"] == "square" and row["provider_order_id"]:
            from app.services import square_client
            from app.services.square_sync import ensure_fresh_token
            conn = await _square_conn(db, club)
            if conn is not None and conn.access_token:
                token = await ensure_fresh_token(db, conn)
                order = await square_client.retrieve_order(token, row["provider_order_id"])
                total, seen = 0, False
                for pid in square_client.order_payment_ids(order):
                    c = square_client.payment_fee_cents(await square_client.retrieve_payment(token, pid))
                    if c is not None:
                        total, seen = total + c, True
                cents = total if seen else None
        fee = (Decimal(cents) / 100).quantize(Decimal("0.01")) if cents is not None else None
        await db.execute(text(
            "UPDATE online_payments SET merchant_fee = COALESCE(:f, merchant_fee), fee_checked_at = NOW(), "
            "fee_attempts = fee_attempts + 1 WHERE id = CAST(:i AS UUID)"), {"f": fee, "i": str(row["id"])})
        await db.commit()
        return fee
    except Exception:
        logger.exception("merchant fee read failed for %s", payment_id)
        try:
            await db.rollback()
        except Exception:
            pass
        return None


async def backfill_fees(db: AsyncSession, club: Organisation, *, limit: int = 8) -> int:
    """Read the fee for card payments that still have none: a few at a time, each at most every half hour
    and at most ``FEE_ATTEMPTS`` times. Run when the payments report is opened. Returns how many were read."""
    rows = (await db.execute(text(
        "SELECT id FROM online_payments WHERE organisation_id = CAST(:o AS UUID) AND status = 'paid' "
        "AND merchant_fee IS NULL AND fee_attempts < :n "
        "AND (fee_checked_at IS NULL OR fee_checked_at < NOW() - make_interval(secs => :s)) "
        "ORDER BY completed_at DESC LIMIT :l"),
        {"o": str(club.id), "n": FEE_ATTEMPTS, "s": FEE_RETRY_AFTER.total_seconds(), "l": limit})).scalars().all()
    got = 0
    for pid in rows:
        if await capture_fee(db, club, pid) is not None:
            got += 1
    return got


# ── reading a checkout back ─────────────────────────────────────────────────

def _view(row) -> dict:
    status = row["status"]
    if status == "open":
        life = STRIPE_LIFE if row["provider"] == "stripe" else SQUARE_LIFE
        if datetime.now(timezone.utc) - row["created_at"] > life:
            status = "expired"
    return {"id": str(row["id"]), "status": status, "amount": float(row["amount"]), "provider": row["provider"],
            "url": row["url"] if status == "open" else None}


async def _row(db: AsyncSession, club, payment_id, player_id=None, source=None):
    try:
        pid = uuid.UUID(str(payment_id))
    except ValueError:
        raise PayError("Payment not found", 404)
    q = "SELECT * FROM online_payments WHERE id = :i AND organisation_id = :o"
    params = {"i": pid, "o": club.id}
    if player_id is not None:
        q += " AND player_id = :p"
        params["p"] = player_id
    if source is not None:
        q += " AND source = :src"
        params["src"] = source
    row = (await db.execute(text(q), params)).mappings().first()
    if row is None:
        raise PayError("Payment not found", 404)
    return row


async def refresh(db: AsyncSession, club: Organisation, payment_id, *, player_id=None, source=None) -> dict:
    """The status of one checkout, reading it back from the provider first if it is still open. Never raises
    for a provider hiccup: it answers with what it knows (still open)."""
    row = await _row(db, club, payment_id, player_id, source)
    if row["status"] == "open" and row["external_id"]:
        try:
            if row["provider"] == "stripe" and club.stripe_connect_account_id:
                from app.services import stripe_connect_client
                cs = await stripe_connect_client.retrieve_checkout_session(club.stripe_connect_account_id, row["external_id"])
                if getattr(cs, "payment_status", None) == "paid":
                    await record_paid(db, club, row["id"], paid_cents=int(getattr(cs, "amount_total", 0) or 0),
                                      ref=str(getattr(cs, "payment_intent", None) or cs.id))
            elif row["provider"] == "square":
                await check_square(db, club, row["id"])
        except Exception:
            logger.exception("online payment read-back failed for %s", row["id"])
            await db.rollback()
        row = await _row(db, club, payment_id, player_id, source)
    return _view(row)


async def check_square(db: AsyncSession, club: Organisation, payment_id=None) -> int:
    """Read open Square payment links back and record any that were paid. Returns how many were recorded."""
    from app.services import square_client
    from app.services.square_sync import ensure_fresh_token
    q = ("SELECT id, provider_order_id FROM online_payments WHERE organisation_id = CAST(:o AS UUID) "
         "AND provider = 'square' AND status = 'open' AND provider_order_id IS NOT NULL "
         f"AND created_at > NOW() - INTERVAL '{SQUARE_READ_DAYS} days'")
    params = {"o": str(club.id)}
    if payment_id:
        q += " AND id = CAST(:i AS UUID)"
        params["i"] = str(payment_id)
    rows = (await db.execute(text(q), params)).mappings().all()
    if not rows:
        return 0
    conn = await _square_conn(db, club)
    if conn is None or not conn.access_token:
        return 0
    token = await ensure_fresh_token(db, conn)
    n = 0
    for r in rows:
        try:
            order = await square_client.retrieve_order(token, r["provider_order_id"])
        except Exception:
            logger.exception("online payment square check failed for %s", r["provider_order_id"])
            continue
        cents = square_client.order_paid_cents(order)
        if cents > 0 and await record_paid(db, club, r["id"], paid_cents=cents, ref=str(order.get("id") or r["provider_order_id"])):
            n += 1
    return n


async def run_square_checks() -> int:
    """The 15 minute job: every club with an open Square link, read back."""
    from app.models.db import async_session_maker as AsyncSessionLocal
    total = 0
    async with AsyncSessionLocal() as db:
        orgs = (await db.execute(text(
            "SELECT DISTINCT organisation_id FROM online_payments WHERE provider = 'square' AND status = 'open' "
            f"AND created_at > NOW() - INTERVAL '{SQUARE_READ_DAYS} days'"))).scalars().all()
    for oid in orgs:
        try:
            async with AsyncSessionLocal() as db:
                club = await db.get(Organisation, oid)
                if club is not None:
                    total += await check_square(db, club)
        except Exception:
            logger.exception("online payment square checks failed for %s", oid)
    return total
