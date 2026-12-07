"""Card deposits: what each Stripe or Square deposit to the club's bank was made of, and which deposit carried each
player's card payment.

A processor does not pay each card payment into the bank on its own. It pays out a batch a few days later, less
its fees, and the batch can also hold refunds, adjustments and sales the club took outside BetterCricket. So the
amount that reaches the bank never matches the payments recorded against players one for one. This module copies
what the processor says (``merchant_payouts`` and ``merchant_payout_lines``, migration 415) and matches each line
to the BetterCricket record it was, whoever paid: a player settling fees or fines, a member paying through the
member portal, a teamwear order, a merch shop order or an event ticket (players, members who do not play, and
people outside the club alike). ``SOURCES`` lists them.

* Stripe: the club's payouts, and for each one the balance transactions it settled (gross, fee, net). A charge or
  refund names its payment intent, which every one of those records keeps.
* Square: the location's payouts and their entries. An entry names a Square payment id. A player's payment keeps
  it (``merchant_payment_id``); anything else is matched through the payment's order (a teamwear order keeps the
  Square order id), read back from Square once per unknown payment, a bounded number per run.

What is stored is a mirror of the processor's own records, re-read from it. Nothing here changes what a player
owes: that came from the payment itself when it was paid (``online_pay.record_paid``). A line that is not one of
ours (a sale at the bar on the same Square account, say) is kept and labelled, never dropped, so a deposit's lines
always add up to what reached the bank. Fees are worked out as gross minus net, whatever sign a processor uses.

Reading is bounded (a page cap per run) and runs when the club asks, or once a day for clubs with a merchant.
"""
from __future__ import annotations

import json
import logging
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Optional

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config.settings import settings
from app.models.db import MerchSquareConnection, Organisation
from app.services.session_safety import rollback_keeping

logger = logging.getLogger(__name__)

FIRST_SYNC_DAYS = 180   # how far back the first read goes
RESYNC_DAYS = 45        # later reads look at payouts created this recently (a status moves: in transit, then paid)
MAX_PAGES = 10          # pages of 100 per list per run: bounded, polite
PERTH = "Australia/Perth"

STRIPE_STATUS = {"paid": "paid", "pending": "in_transit", "in_transit": "in_transit", "canceled": "canceled", "failed": "failed"}
SQUARE_STATUS = {"SENT": "in_transit", "PAID": "paid", "FAILED": "failed"}
KIND_WORD = {"charge": "Card payment", "refund": "Refund", "fee": "Fee", "adjustment": "Adjustment", "other": "Other"}


class PayoutError(Exception):
    pass


def _g(obj, key, default=None):
    """Read a field from a Stripe object, a dict, or nothing."""
    if obj is None or isinstance(obj, str):
        return default
    try:
        val = obj.get(key, default)
    except Exception:
        val = getattr(obj, key, default)
    return default if val is None else val


def _cents(v) -> Decimal:
    return (Decimal(int(v or 0)) / 100).quantize(Decimal("0.01"))


def _stripe_kind(t: str) -> str:
    t = (t or "").lower()
    if t in ("charge", "payment"):
        return "charge"
    if "refund" in t:
        return "refund"
    if t.endswith("_fee") or t.endswith("fee") or "fee" in t:
        return "fee"
    if t in ("adjustment",) or "dispute" in t:
        return "adjustment"
    return "other"


def _square_kind(t: str) -> str:
    t = (t or "").upper()
    if t == "CHARGE":
        return "charge"
    if "REFUND" in t:
        return "refund"
    if "FEE" in t:
        return "fee"
    if "ADJUSTMENT" in t or "DISPUTE" in t or "RESERVE" in t or "HOLD" in t:
        return "adjustment"
    return "other"


def square_can_read(conn: Optional[MerchSquareConnection]) -> bool:
    """A Square connection can read deposits once it was made with the PAYOUTS_READ scope (migration 415)."""
    return bool(conn and conn.access_token and conn.location_id and "PAYOUTS_READ" in (conn.scopes or ""))


async def _square_conn(db: AsyncSession, club) -> Optional[MerchSquareConnection]:
    return (await db.execute(
        select(MerchSquareConnection).where(MerchSquareConnection.organisation_id == club.id))).scalar_one_or_none()


# ── storing ─────────────────────────────────────────────────────────────────

async def _upsert_payout(db: AsyncSession, club, *, provider: str, external_id: str, status: str,
                         arrival: Optional[date], amount: Decimal, currency: Optional[str],
                         created_at: Optional[datetime]) -> tuple[uuid.UUID, str]:
    row = (await db.execute(text(
        "INSERT INTO merchant_payouts (organisation_id, provider, external_id, status, arrival_date, amount, currency, "
        "provider_created_at) VALUES (:o, :p, :x, :s, :a, :m, :c, :t) "
        "ON CONFLICT (organisation_id, provider, external_id) DO UPDATE SET status = EXCLUDED.status, "
        "arrival_date = EXCLUDED.arrival_date, amount = EXCLUDED.amount, currency = EXCLUDED.currency, synced_at = NOW() "
        "RETURNING id, lines_status"),
        {"o": club.id, "p": provider, "x": external_id, "s": status, "a": arrival, "m": amount,
         "c": (currency or "").upper() or None, "t": created_at})).first()
    return row[0], row[1]


async def _put_line(db: AsyncSession, club, payout_id, *, external_id: str, kind: str, provider_type: str,
                    gross: Decimal, net: Decimal, description: Optional[str], payment_ref: Optional[str],
                    source: Optional[tuple], occurred_at: Optional[datetime]) -> None:
    kind_, sid = source if source else (None, None)
    await db.execute(text(
        "INSERT INTO merchant_payout_lines (payout_id, organisation_id, external_id, kind, provider_type, gross, fee, net, "
        "description, payment_ref, online_payment_id, source_kind, source_id, occurred_at) "
        "VALUES (:pid, :o, :x, :k, :pt, :g, :f, :n, :d, :r, :op, :sk, :si, :t) "
        "ON CONFLICT (payout_id, external_id) DO UPDATE SET kind = EXCLUDED.kind, provider_type = EXCLUDED.provider_type, "
        "gross = EXCLUDED.gross, fee = EXCLUDED.fee, net = EXCLUDED.net, description = EXCLUDED.description, "
        "payment_ref = EXCLUDED.payment_ref, "
        "online_payment_id = COALESCE(EXCLUDED.online_payment_id, merchant_payout_lines.online_payment_id), "
        "source_kind = COALESCE(EXCLUDED.source_kind, merchant_payout_lines.source_kind), "
        "source_id = COALESCE(EXCLUDED.source_id, merchant_payout_lines.source_id), "
        "occurred_at = EXCLUDED.occurred_at"),
        {"pid": payout_id, "o": club.id, "x": external_id, "k": kind, "pt": provider_type, "g": gross,
         "f": gross - net, "n": net, "d": (description or "")[:300] or None, "r": payment_ref,
         "op": sid if kind_ == "player_payment" else None, "sk": kind_, "si": sid, "t": occurred_at})


async def _mark_lines(db: AsyncSession, payout_id, status: str) -> None:
    await db.execute(text(
        "UPDATE merchant_payouts SET lines_status = :s, lines_synced_at = NOW() WHERE id = :i"),
        {"s": status, "i": payout_id})


# What a deposit line can be, and how each is named on the screens.
SOURCES = {
    "player_payment": "Fees and fines",
    "member_fee": "Fees and fines",
    "teamwear": "Teamwear",
    "merch": "Merchandise",
    "event": "Events",
}


async def _stripe_refs(db: AsyncSession, club) -> dict:
    """{Stripe payment intent: (source kind, record id)} for every card payment BetterCricket took for the club."""
    rows = (await db.execute(text(
        "SELECT merchant_reference, 'player_payment', id FROM online_payments WHERE organisation_id = :o "
        "  AND provider = 'stripe' AND status = 'paid' AND merchant_reference IS NOT NULL "
        "UNION ALL SELECT substring(external_ref from 8), 'member_fee', id FROM fee_payments WHERE organisation_id = :o "
        "  AND source = 'stripe_connect' AND external_ref LIKE 'stripe:%' "
        "UNION ALL SELECT reference, 'teamwear', id FROM teamwear_payments WHERE organisation_id = :o "
        "  AND source = 'stripe' AND voided_at IS NULL AND reference IS NOT NULL "
        "UNION ALL SELECT stripe_payment_intent_id, 'merch', id FROM merch_orders WHERE organisation_id = :o "
        "  AND stripe_payment_intent_id IS NOT NULL "
        "UNION ALL SELECT stripe_payment_intent_id, 'event', id FROM event_registrations WHERE organisation_id = :o "
        "  AND stripe_payment_intent_id IS NOT NULL"), {"o": club.id})).fetchall()
    return {r[0]: (r[1], r[2]) for r in rows}


async def _square_refs(db: AsyncSession, club) -> tuple[dict, dict]:
    """({Square payment id: source}, {Square order id: source}) for the club's Square card payments."""
    by_pay = {r[0]: (r[1], r[2]) for r in (await db.execute(text(
        "SELECT merchant_payment_id, 'player_payment', id FROM online_payments WHERE organisation_id = :o "
        "AND provider = 'square' AND status = 'paid' AND merchant_payment_id IS NOT NULL"), {"o": club.id})).fetchall()}
    by_order = {r[0]: (r[1], r[2]) for r in (await db.execute(text(
        "SELECT provider_order_id, 'player_payment', id FROM online_payments WHERE organisation_id = :o "
        "  AND provider = 'square' AND status = 'paid' AND provider_order_id IS NOT NULL "
        "UNION ALL SELECT reference, 'teamwear', id FROM teamwear_payments WHERE organisation_id = :o "
        "  AND source = 'square' AND voided_at IS NULL AND reference IS NOT NULL"), {"o": club.id})).fetchall()}
    return by_pay, by_order


ORDER_LOOKUPS = 100   # Square payments read back per run to find their order


class _SquareResolver:
    """Find the BetterCricket record behind a Square payment id: directly, or through its order (read once)."""

    def __init__(self, token: str, by_pay: dict, by_order: dict):
        self.token, self.by_pay, self.by_order = token, by_pay, by_order
        self.cache: dict = {}
        self.lookups = 0

    async def __call__(self, payment_id: Optional[str]):
        if not payment_id:
            return None
        if payment_id in self.by_pay:
            return self.by_pay[payment_id]
        if payment_id in self.cache:
            return self.cache[payment_id]
        if self.lookups >= ORDER_LOOKUPS:
            return None
        self.lookups += 1
        from app.services import square_client
        try:
            order_id = (await square_client.retrieve_payment(self.token, payment_id)).get("order_id")
        except Exception:
            logger.info("square payment read failed for %s", payment_id)
            return None
        self.cache[payment_id] = self.by_order.get(order_id) if order_id else None
        return self.cache[payment_id]


async def _rematch(db: AsyncSession, club, provider: str, resolve) -> int:
    """Lines already stored without a match, looked at again: a record can arrive after the deposit was read."""
    rows = (await db.execute(text(
        "SELECT l.id, l.payment_ref FROM merchant_payout_lines l JOIN merchant_payouts p ON p.id = l.payout_id "
        "WHERE p.organisation_id = :o AND p.provider = :p AND l.source_kind IS NULL AND l.payment_ref IS NOT NULL "
        "AND l.kind IN ('charge', 'refund') AND p.created_at > NOW() - make_interval(days => :d)"),
        {"o": club.id, "p": provider, "d": FIRST_SYNC_DAYS})).fetchall()
    n = 0
    for line_id, ref in rows:
        src = await resolve(ref)
        if src:
            await db.execute(text(
                "UPDATE merchant_payout_lines SET source_kind = :k, source_id = :i, "
                "online_payment_id = CASE WHEN :k = 'player_payment' THEN CAST(:i AS UUID) ELSE online_payment_id END "
                "WHERE id = :l"), {"k": src[0], "i": src[1], "l": line_id})
            n += 1
    return n


# ── Stripe ──────────────────────────────────────────────────────────────────

async def _stripe_lines(acct: str, payout_id: str) -> list:
    from app.services import stripe_connect_client as scc
    out, after = [], None
    for _ in range(MAX_PAGES):
        page = await scc.list_payout_transactions(acct, payout_id, starting_after=after)
        data = list(_g(page, "data", []) or [])
        out += data
        if not _g(page, "has_more", False) or not data:
            break
        after = _g(data[-1], "id")
    return out


async def _sync_stripe(db: AsyncSession, club, days: int) -> dict:
    from stripe import error as stripe_error
    from app.services import stripe_connect_client as scc
    acct = club.stripe_connect_account_id
    since = int((datetime.now(timezone.utc) - timedelta(days=days)).timestamp())
    payouts, after = [], None
    for _ in range(MAX_PAGES):
        page = await scc.list_payouts(acct, created_gte=since, starting_after=after)
        data = list(_g(page, "data", []) or [])
        payouts += data
        if not _g(page, "has_more", False) or not data:
            break
        after = _g(data[-1], "id")
    refs = await _stripe_refs(db, club)
    read = 0
    for p in payouts:
        arrival = datetime.fromtimestamp(int(_g(p, "arrival_date")), timezone.utc).date() if _g(p, "arrival_date") else None
        created = datetime.fromtimestamp(int(_g(p, "created")), timezone.utc) if _g(p, "created") else None
        pid, lines_status = await _upsert_payout(
            db, club, provider="stripe", external_id=_g(p, "id"), status=STRIPE_STATUS.get(_g(p, "status"), _g(p, "status") or "unknown"),
            arrival=arrival, amount=_cents(_g(p, "amount", 0)), currency=_g(p, "currency"), created_at=created)
        if lines_status == "complete":
            continue
        if _g(p, "automatic", True) is False:
            await _mark_lines(db, pid, "unavailable")  # Stripe lists a payout's transactions for automatic payouts only
            continue
        try:
            txns = await _stripe_lines(acct, _g(p, "id"))
        except stripe_error.InvalidRequestError:
            await _mark_lines(db, pid, "unavailable")
            continue
        except Exception:
            logger.exception("stripe payout lines failed for %s", _g(p, "id"))
            await _mark_lines(db, pid, "error")
            continue
        for bt in txns:
            t = _g(bt, "type", "") or ""
            if t.startswith("payout"):
                continue  # the payout itself, not something it carried
            src = _g(bt, "source")
            ref = _g(src, "payment_intent")
            await _put_line(
                db, club, pid, external_id=_g(bt, "id"), kind=_stripe_kind(t), provider_type=t,
                gross=_cents(_g(bt, "amount", 0)), net=_cents(_g(bt, "net", 0)), description=_g(bt, "description"),
                payment_ref=ref, source=refs.get(ref) if ref else None,
                occurred_at=datetime.fromtimestamp(int(_g(bt, "created")), timezone.utc) if _g(bt, "created") else None)
        await _mark_lines(db, pid, "complete")
        read += 1

    async def resolve(ref):
        return refs.get(ref)
    rematched = await _rematch(db, club, "stripe", resolve)
    await db.commit()
    return {"payouts": len(payouts), "read": read, "rematched": rematched}


# ── Square ──────────────────────────────────────────────────────────────────

def _square_payment_id(entry: dict) -> Optional[str]:
    for key, val in (entry or {}).items():
        if key.endswith("_details") and isinstance(val, dict) and val.get("payment_id"):
            return val["payment_id"]
    return None


async def backfill_square_payment_ids(db: AsyncSession, club, token: str, limit: int = 50) -> int:
    """Square deposit lines name a payment id; a card payment taken before migration 415 only kept its order id.
    Read the order back for those (a few at a time) and keep the payment id it was paid with."""
    from app.services import square_client
    rows = (await db.execute(text(
        "SELECT id, provider_order_id FROM online_payments WHERE organisation_id = :o AND provider = 'square' "
        "AND status = 'paid' AND merchant_payment_id IS NULL AND provider_order_id IS NOT NULL "
        "ORDER BY completed_at DESC LIMIT :l"), {"o": club.id, "l": limit})).fetchall()
    n = 0
    for op_id, order_id in rows:
        try:
            ids = square_client.order_payment_ids(await square_client.retrieve_order(token, order_id))
        except Exception:
            logger.exception("square order read failed for %s", order_id)
            continue
        if ids:
            await db.execute(text("UPDATE online_payments SET merchant_payment_id = :m WHERE id = :i"), {"m": ids[0], "i": op_id})
            n += 1
    return n


async def _sync_square(db: AsyncSession, club, conn: MerchSquareConnection, days: int) -> dict:
    from app.services import square_client
    from app.services.square_sync import ensure_fresh_token
    token = await ensure_fresh_token(db, conn)
    begin = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    payouts, cursor = [], None
    for _ in range(MAX_PAGES):
        body = await square_client.list_payouts(token, location_id=conn.location_id, begin_time=begin, cursor=cursor)
        payouts += body.get("payouts") or []
        cursor = body.get("cursor")
        if not cursor:
            break
    await backfill_square_payment_ids(db, club, token)
    by_pay, by_order = await _square_refs(db, club)
    resolve = _SquareResolver(token, by_pay, by_order)
    read = 0
    for p in payouts:
        arrival = date.fromisoformat(p["arrival_date"][:10]) if p.get("arrival_date") else None
        created = datetime.fromisoformat(p["created_at"].replace("Z", "+00:00")) if p.get("created_at") else None
        money = p.get("amount_money") or {}
        pid, lines_status = await _upsert_payout(
            db, club, provider="square", external_id=p["id"], status=SQUARE_STATUS.get(p.get("status"), (p.get("status") or "unknown").lower()),
            arrival=arrival, amount=_cents(money.get("amount")), currency=money.get("currency"), created_at=created)
        if lines_status == "complete":
            continue
        try:
            entries, ecur = [], None
            for _ in range(MAX_PAGES):
                body = await square_client.list_payout_entries(token, p["id"], cursor=ecur)
                entries += body.get("payout_entries") or []
                ecur = body.get("cursor")
                if not ecur:
                    break
        except Exception:
            logger.exception("square payout entries failed for %s", p["id"])
            await _mark_lines(db, pid, "error")
            continue
        for e in entries:
            t = e.get("type") or ""
            ref = _square_payment_id(e)
            occurred = datetime.fromisoformat(e["effective_at"].replace("Z", "+00:00")) if e.get("effective_at") else None
            await _put_line(
                db, club, pid, external_id=e["id"], kind=_square_kind(t), provider_type=t,
                gross=_cents((e.get("gross_amount_money") or {}).get("amount")),
                net=_cents((e.get("net_amount_money") or {}).get("amount")),
                description=t.replace("_", " ").capitalize() if t else None,
                payment_ref=ref, source=await resolve(ref) if ref and _square_kind(t) in ("charge", "refund") else None,
                occurred_at=occurred)
        await _mark_lines(db, pid, "complete")
        read += 1
    rematched = await _rematch(db, club, "square", resolve)
    await db.commit()
    return {"payouts": len(payouts), "read": read, "rematched": rematched}


# ── running a read ──────────────────────────────────────────────────────────

async def sync_club(db: AsyncSession, club: Organisation, *, days: Optional[int] = None) -> dict:
    """Read the club's deposits from each connected processor. Never raises: each processor answers with what it
    read, or the reason it could not."""
    out: dict = {"stripe": None, "square": None}
    if club.stripe_connect_account_id and settings.stripe_configured:
        had = (await db.execute(text(
            "SELECT 1 FROM merchant_payouts WHERE organisation_id = :o AND provider = 'stripe' LIMIT 1"), {"o": club.id})).first()
        try:
            out["stripe"] = await _sync_stripe(db, club, days or (RESYNC_DAYS if had else FIRST_SYNC_DAYS))
        except Exception as e:
            logger.exception("stripe deposits read failed for %s", club.id)
            # A rollback expires every loaded object; keep the club readable (CLAUDE.md rule 12).
            await rollback_keeping(db, club)
            out["stripe"] = {"error": getattr(e, "user_message", None) or "Stripe could not be read just now. Try again later."}
    conn = await _square_conn(db, club)
    if conn is not None and conn.access_token:
        if not square_can_read(conn):
            out["square"] = {"needs_reconnect": True}
        else:
            had = (await db.execute(text(
                "SELECT 1 FROM merchant_payouts WHERE organisation_id = :o AND provider = 'square' LIMIT 1"), {"o": club.id})).first()
            try:
                out["square"] = await _sync_square(db, club, conn, days or (RESYNC_DAYS if had else FIRST_SYNC_DAYS))
            except Exception:
                logger.exception("square deposits read failed for %s", club.id)
                await rollback_keeping(db, club, conn)
                out["square"] = {"error": "Square could not be read just now. Try again later."}
    return out


async def run_daily() -> int:
    """The daily job: every BetterAdmin club with a merchant connected, read again. Each club fails on its own."""
    from app.auth.modules import MODULE_FEES, org_has_module
    from app.models.db import async_session_maker as AsyncSessionLocal
    async with AsyncSessionLocal() as db:
        ids = (await db.execute(text(
            "SELECT id FROM organisations WHERE stripe_connect_account_id IS NOT NULL "
            "UNION SELECT organisation_id FROM merch_square_connections WHERE access_token IS NOT NULL"))).scalars().all()
    n = 0
    for oid in ids:
        try:
            async with AsyncSessionLocal() as db:
                club = await db.get(Organisation, oid)
                if club is None or not org_has_module(club, MODULE_FEES):
                    continue
                await sync_club(db, club)
                n += 1
        except Exception:
            logger.exception("daily deposits read failed for %s", oid)
    return n


# ── reading for the screens ─────────────────────────────────────────────────

def _money(v) -> float:
    return float(Decimal(str(v or 0)).quantize(Decimal("0.01")))


def _totals(lines: list[dict]) -> dict:
    """Charges, fees, refunds, other and net for a set of lines. Fees are the processor's fees on each line plus
    any line that is itself a fee, shown as a positive cost."""
    charges = sum((Decimal(str(l["gross"])) for l in lines if l["kind"] == "charge"), Decimal(0))
    fees = sum((Decimal(str(l["fee"])) for l in lines), Decimal(0)) - sum(
        (Decimal(str(l["net"])) for l in lines if l["kind"] == "fee"), Decimal(0))
    refunds = sum((Decimal(str(l["gross"])) for l in lines if l["kind"] == "refund"), Decimal(0))
    other = sum((Decimal(str(l["net"])) for l in lines if l["kind"] in ("adjustment", "other")), Decimal(0))
    net = sum((Decimal(str(l["net"])) for l in lines), Decimal(0))
    return {"charges": _money(charges), "fees": _money(fees), "refunds": _money(refunds), "other": _money(other), "net": _money(net)}


async def deposits(db: AsyncSession, club: Organisation, *, start: date, end: date, provider: Optional[str] = None) -> dict:
    """The club's deposits arriving in a period, newest first, each with what it was made of."""
    q = ("SELECT id, provider, external_id, status, arrival_date, amount, currency, lines_status, synced_at "
         "FROM merchant_payouts WHERE organisation_id = :o AND arrival_date BETWEEN :s AND :e")
    params: dict = {"o": club.id, "s": start, "e": end}
    if provider in ("stripe", "square"):
        q += " AND provider = :p"
        params["p"] = provider
    q += " ORDER BY arrival_date DESC, provider_created_at DESC NULLS LAST"
    payouts = (await db.execute(text(q), params)).mappings().all()
    lines_by: dict = {}
    if payouts:
        for l in (await db.execute(text(
            "SELECT payout_id, kind, gross, fee, net, source_kind FROM merchant_payout_lines "
            "WHERE payout_id = ANY(CAST(:ids AS uuid[]))"), {"ids": [p["id"] for p in payouts]})).mappings().all():
            lines_by.setdefault(l["payout_id"], []).append(dict(l))
    out = []
    for p in payouts:
        lines = lines_by.get(p["id"], [])
        t = _totals(lines)
        complete = p["lines_status"] == "complete"
        ours = [l for l in lines if l["kind"] == "charge" and l["source_kind"]]
        by_kind: dict = {}
        for l in ours:
            label = SOURCES.get(l["source_kind"], "Other")
            by_kind[label] = by_kind.get(label, 0) + 1
        out.append({
            "id": str(p["id"]), "provider": p["provider"], "reference": p["external_id"], "status": p["status"],
            "arrival_date": p["arrival_date"].isoformat() if p["arrival_date"] else None, "amount": _money(p["amount"]),
            "currency": p["currency"], "lines_status": p["lines_status"], **t,
            # BetterCricket payments in it, whoever paid, counted by what they were for.
            "bc_payments": len(ours), "by_category": by_kind,
            "other_charges": sum(1 for l in lines if l["kind"] == "charge" and not l["source_kind"]),
            "lines": len(lines),
            # The lines must add up to what reached the bank; if they ever do not, the screen says so.
            "ties": (abs(Decimal(str(t["net"])) - Decimal(str(p["amount"]))) < Decimal("0.005")) if complete else None,
        })
    return {"deposits": out, "totals": {
        "count": len(out), "amount": _money(sum(Decimal(str(d["amount"])) for d in out)),
        "charges": _money(sum(Decimal(str(d["charges"])) for d in out)),
        "fees": _money(sum(Decimal(str(d["fees"])) for d in out)),
    }}


# Every card payment BetterCricket took, from every feature, as (kind, id, amount, when).
_CARD_PAYMENTS_SQL = (
    "SELECT 'player_payment' AS kind, id, COALESCE(paid_amount, amount) AS amount, completed_at AS at FROM online_payments "
    "  WHERE organisation_id = :o AND status = 'paid' "
    "UNION ALL SELECT 'member_fee', id, amount, created_at FROM fee_payments "
    "  WHERE organisation_id = :o AND source = 'stripe_connect' AND external_ref LIKE 'stripe:%' "
    "UNION ALL SELECT 'teamwear', id, amount, created_at FROM teamwear_payments "
    "  WHERE organisation_id = :o AND source IN ('stripe', 'square') AND voided_at IS NULL "
    "UNION ALL SELECT 'merch', id, total_cents / 100.0, created_at FROM merch_orders "
    "  WHERE organisation_id = :o AND stripe_payment_intent_id IS NOT NULL AND status NOT IN ('pending_payment', 'cancelled') "
    "UNION ALL SELECT 'event', id, amount_cents / 100.0, created_at FROM event_registrations "
    "  WHERE organisation_id = :o AND stripe_payment_intent_id IS NOT NULL AND payment_status = 'paid'"
)


async def awaiting(db: AsyncSession, club: Organisation) -> dict:
    """Card payments, from any feature and anyone, that no deposit we have read has carried yet. Only the window the
    deposits are read over is looked at, so a payment from before then is never shown as waiting forever."""
    rows = (await db.execute(text(
        f"SELECT x.kind, COUNT(*), COALESCE(SUM(x.amount), 0) FROM ({_CARD_PAYMENTS_SQL}) x "
        "WHERE x.at > NOW() - make_interval(days => :d) AND NOT EXISTS (SELECT 1 FROM merchant_payout_lines l "
        "WHERE l.source_kind = x.kind AND l.source_id = x.id AND l.kind = 'charge') GROUP BY x.kind"),
        {"o": club.id, "d": FIRST_SYNC_DAYS})).fetchall()
    by: dict = {}
    for kind, n, amount in rows:
        label = SOURCES.get(kind, "Other")
        cur = by.setdefault(label, {"count": 0, "amount": 0.0})
        cur["count"] += int(n)
        cur["amount"] = _money(Decimal(str(cur["amount"])) + Decimal(str(amount)))
    return {"count": sum(v["count"] for v in by.values()),
            "amount": _money(sum(Decimal(str(v["amount"])) for v in by.values())), "by_category": by}


async def describe_sources(db: AsyncSession, club: Organisation, pairs: list) -> dict:
    """{(kind, id): {"payer", "what", "category", "player_id"}} for BetterCricket records, read from the records
    themselves (who paid is whoever the feature recorded: a player, a member, or someone outside the club)."""
    out: dict = {}
    by_kind: dict = {}
    for kind, sid in pairs:
        if kind and sid:
            by_kind.setdefault(kind, set()).add(sid)
    o = club.id
    if by_kind.get("player_payment"):
        for r in (await db.execute(text(
            "SELECT op.id, op.lines, op.player_id, pl.name, pl.display_name_override FROM online_payments op "
            "LEFT JOIN players pl ON pl.id = op.player_id AND pl.organisation_id = :o "
            "WHERE op.organisation_id = :o AND op.id = ANY(CAST(:ids AS uuid[]))"), {"o": o, "ids": list(by_kind["player_payment"])})).fetchall():
            plan = r[1] if not isinstance(r[1], str) else json.loads(r[1])
            out[("player_payment", r[0])] = {
                "payer": r[4] or r[3] or "Unknown player", "player_id": str(r[2]) if r[2] else None,
                "what": ", ".join(l.get("label") or "" for l in (plan or []) if l.get("label")) or "Fees and fines",
                "category": SOURCES["player_payment"]}
    if by_kind.get("member_fee"):
        for r in (await db.execute(text(
            "SELECT fp.id, fp.kind, m.full_name, m.player_id FROM fee_payments fp "
            "JOIN fee_member_seasons ms ON ms.id = fp.member_season_id JOIN fee_members m ON m.id = ms.member_id "
            "WHERE fp.organisation_id = :o AND fp.id = ANY(CAST(:ids AS uuid[]))"), {"o": o, "ids": list(by_kind["member_fee"])})).fetchall():
            out[("member_fee", r[0])] = {
                "payer": r[2] or "Member", "player_id": str(r[3]) if r[3] else None,
                "what": f"{'Match fees' if r[1] == 'match_day' else 'Membership'} (member portal)", "category": SOURCES["member_fee"]}
    if by_kind.get("teamwear"):
        for r in (await db.execute(text(
            "SELECT tp.id, o.reference, o.contact_name, o.placed_by_player_id FROM teamwear_payments tp "
            "JOIN teamwear_orders o ON o.id = tp.order_id WHERE tp.organisation_id = :o AND tp.id = ANY(CAST(:ids AS uuid[]))"),
            {"o": o, "ids": list(by_kind["teamwear"])})).fetchall():
            out[("teamwear", r[0])] = {"payer": r[2] or "Teamwear order", "player_id": str(r[3]) if r[3] else None,
                                       "what": f"Teamwear order {r[1]}", "category": SOURCES["teamwear"]}
    if by_kind.get("merch"):
        for r in (await db.execute(text(
            "SELECT id, customer_name FROM merch_orders WHERE organisation_id = :o AND id = ANY(CAST(:ids AS uuid[]))"),
            {"o": o, "ids": list(by_kind["merch"])})).fetchall():
            out[("merch", r[0])] = {"payer": r[1] or "Shop customer", "player_id": None, "what": "Merch shop order",
                                    "category": SOURCES["merch"]}
    if by_kind.get("event"):
        for r in (await db.execute(text(
            "SELECT er.id, er.full_name, ev.title FROM event_registrations er JOIN club_events ev ON ev.id = er.event_id "
            "WHERE er.organisation_id = :o AND er.id = ANY(CAST(:ids AS uuid[]))"), {"o": o, "ids": list(by_kind["event"])})).fetchall():
            out[("event", r[0])] = {"payer": r[1] or "Guest", "player_id": None, "what": f"Event: {r[2]}",
                                    "category": SOURCES["event"]}
    return out


async def deposit_detail(db: AsyncSession, club: Organisation, payout_id) -> dict:
    try:
        pid = uuid.UUID(str(payout_id))
    except ValueError:
        raise PayoutError("Deposit not found")
    p = (await db.execute(text(
        "SELECT id, provider, external_id, status, arrival_date, amount, currency, lines_status, synced_at "
        "FROM merchant_payouts WHERE id = :i AND organisation_id = :o"), {"i": pid, "o": club.id})).mappings().first()
    if p is None:
        raise PayoutError("Deposit not found")
    rows = (await db.execute(text(
        "SELECT id, kind, provider_type, gross, fee, net, description, payment_ref, occurred_at, source_kind, source_id "
        "FROM merchant_payout_lines WHERE payout_id = :i ORDER BY occurred_at NULLS LAST, external_id"), {"i": pid})).mappings().all()
    described = await describe_sources(db, club, [(r["source_kind"], r["source_id"]) for r in rows])
    lines = []
    for r in rows:
        src = described.get((r["source_kind"], r["source_id"])) if r["source_kind"] else None
        lines.append({
            "id": str(r["id"]), "kind": r["kind"], "kind_label": KIND_WORD.get(r["kind"], "Other"),
            "date": r["occurred_at"].isoformat() if r["occurred_at"] else None,
            "gross": _money(r["gross"]), "fee": _money(r["fee"]), "net": _money(r["net"]),
            "reference": r["payment_ref"], "ours": src is not None,
            "category": src["category"] if src else None,
            "payer": src["payer"] if src else None, "player_id": src["player_id"] if src else None,
            "what": src["what"] if src else None,
            "description": r["description"] if not src else None,
        })
    t = _totals([{"kind": l["kind"], "gross": l["gross"], "fee": l["fee"], "net": l["net"]} for l in lines])
    complete = p["lines_status"] == "complete"
    return {
        "id": str(p["id"]), "provider": p["provider"], "reference": p["external_id"], "status": p["status"],
        "arrival_date": p["arrival_date"].isoformat() if p["arrival_date"] else None, "amount": _money(p["amount"]),
        "currency": p["currency"], "lines_status": p["lines_status"], **t,
        "ties": (abs(Decimal(str(t["net"])) - Decimal(str(p["amount"]))) < Decimal("0.005")) if complete else None,
        "difference": _money(Decimal(str(p["amount"])) - Decimal(str(t["net"]))) if complete else None,
        "lines": lines,
    }


async def deposits_for_sources(db: AsyncSession, club: Organisation, pairs: list) -> dict:
    """{(kind, id): [each deposit line for that record, with its deposit]} for the payments report: which deposit
    carried a payment (usually one; a later refund can add another), and the fee the processor took on it."""
    if not pairs:
        return {}
    kinds = [k for k, _ in pairs]
    ids = [i for _, i in pairs]
    rows = (await db.execute(text(
        "SELECT l.source_kind, l.source_id, p.id, p.provider, p.external_id, p.status, p.arrival_date, l.kind, l.gross, l.fee, l.net "
        "FROM merchant_payout_lines l JOIN merchant_payouts p ON p.id = l.payout_id "
        "JOIN unnest(CAST(:kinds AS text[]), CAST(:ids AS uuid[])) AS w(k, i) ON w.k = l.source_kind AND w.i = l.source_id "
        "WHERE p.organisation_id = :o ORDER BY p.arrival_date NULLS LAST"),
        {"o": club.id, "kinds": kinds, "ids": ids})).fetchall()
    out: dict = {}
    for kind, sid, dep_id, prov, ext, status, arrival, lkind, gross, fee, net in rows:
        out.setdefault((kind, sid), []).append({
            "id": str(dep_id), "provider": prov, "reference": ext, "status": status, "kind": lkind,
            "arrival_date": arrival.isoformat() if arrival else None,
            "gross": _money(gross), "fee": _money(fee), "net": _money(net)})
    return out


async def connection_state(db: AsyncSession, club: Organisation) -> dict:
    """What the deposits screen needs to say about each processor: connected, readable, when last read."""
    conn = await _square_conn(db, club)
    last = {p: s for p, s in (await db.execute(text(
        "SELECT provider, MAX(synced_at) FROM merchant_payouts WHERE organisation_id = :o GROUP BY provider"),
        {"o": club.id})).fetchall()}
    return {
        "stripe": {"connected": bool(club.stripe_connect_account_id),
                   "last_read": last["stripe"].isoformat() if last.get("stripe") else None},
        "square": {"connected": bool(conn and conn.access_token), "can_read": square_can_read(conn),
                   "last_read": last["square"].isoformat() if last.get("square") else None},
        "never_read": not last,
    }
