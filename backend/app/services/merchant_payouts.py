"""Card deposits: what each Stripe or Square deposit to the club's bank was made of, and which deposit carried each
player's card payment.

A processor does not pay each card payment into the bank on its own. It pays out a batch a few days later, less
its fees, and the batch can also hold refunds, adjustments and sales the club took outside BetterCricket. So the
amount that reaches the bank never matches the payments recorded against players one for one. This module copies
what the processor says (``merchant_payouts`` and ``merchant_payout_lines``, migration 413) and matches each line
to the BetterCricket card payment it was:

* Stripe: the club's payouts, and for each one the balance transactions it settled (gross, fee, net). A charge or
  refund names its payment intent, which is the ``merchant_reference`` we kept when the player paid.
* Square: the location's payouts and their entries. A charge or refund entry names its Square payment id, which
  we keep on the card payment as ``merchant_payment_id``.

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
    """A Square connection can read deposits once it was made with the PAYOUTS_READ scope (migration 413)."""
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
                    online_payment_id, occurred_at: Optional[datetime]) -> None:
    await db.execute(text(
        "INSERT INTO merchant_payout_lines (payout_id, organisation_id, external_id, kind, provider_type, gross, fee, net, "
        "description, payment_ref, online_payment_id, occurred_at) VALUES (:pid, :o, :x, :k, :pt, :g, :f, :n, :d, :r, :op, :t) "
        "ON CONFLICT (payout_id, external_id) DO UPDATE SET kind = EXCLUDED.kind, provider_type = EXCLUDED.provider_type, "
        "gross = EXCLUDED.gross, fee = EXCLUDED.fee, net = EXCLUDED.net, description = EXCLUDED.description, "
        "payment_ref = EXCLUDED.payment_ref, "
        "online_payment_id = COALESCE(EXCLUDED.online_payment_id, merchant_payout_lines.online_payment_id), "
        "occurred_at = EXCLUDED.occurred_at"),
        {"pid": payout_id, "o": club.id, "x": external_id, "k": kind, "pt": provider_type, "g": gross,
         "f": gross - net, "n": net, "d": (description or "")[:300] or None, "r": payment_ref,
         "op": online_payment_id, "t": occurred_at})


async def _mark_lines(db: AsyncSession, payout_id, status: str) -> None:
    await db.execute(text(
        "UPDATE merchant_payouts SET lines_status = :s, lines_synced_at = NOW() WHERE id = :i"),
        {"s": status, "i": payout_id})


async def _ref_map(db: AsyncSession, club, provider: str) -> dict:
    """{processor reference: card payment id} for the club's paid card payments on one processor."""
    col = "merchant_reference" if provider == "stripe" else "merchant_payment_id"
    rows = (await db.execute(text(
        f"SELECT {col}, id FROM online_payments WHERE organisation_id = :o AND provider = :p AND status = 'paid' "
        f"AND {col} IS NOT NULL"), {"o": club.id, "p": provider})).fetchall()
    return {r[0]: r[1] for r in rows}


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
    refs = await _ref_map(db, club, "stripe")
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
                payment_ref=ref, online_payment_id=refs.get(ref) if ref else None,
                occurred_at=datetime.fromtimestamp(int(_g(bt, "created")), timezone.utc) if _g(bt, "created") else None)
        await _mark_lines(db, pid, "complete")
        read += 1
    await db.commit()
    return {"payouts": len(payouts), "read": read}


# ── Square ──────────────────────────────────────────────────────────────────

def _square_payment_id(entry: dict) -> Optional[str]:
    for key, val in (entry or {}).items():
        if key.endswith("_details") and isinstance(val, dict) and val.get("payment_id"):
            return val["payment_id"]
    return None


async def backfill_square_payment_ids(db: AsyncSession, club, token: str, limit: int = 50) -> int:
    """Square deposit lines name a payment id; a card payment taken before migration 413 only kept its order id.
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
    refs = await _ref_map(db, club, "square")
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
                payment_ref=ref, online_payment_id=refs.get(ref) if ref else None, occurred_at=occurred)
        await _mark_lines(db, pid, "complete")
        read += 1
    await db.commit()
    return {"payouts": len(payouts), "read": read}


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
            "SELECT payout_id, kind, gross, fee, net, online_payment_id FROM merchant_payout_lines "
            "WHERE payout_id = ANY(CAST(:ids AS uuid[]))"), {"ids": [p["id"] for p in payouts]})).mappings().all():
            lines_by.setdefault(l["payout_id"], []).append(dict(l))
    out = []
    for p in payouts:
        lines = lines_by.get(p["id"], [])
        t = _totals(lines)
        complete = p["lines_status"] == "complete"
        out.append({
            "id": str(p["id"]), "provider": p["provider"], "reference": p["external_id"], "status": p["status"],
            "arrival_date": p["arrival_date"].isoformat() if p["arrival_date"] else None, "amount": _money(p["amount"]),
            "currency": p["currency"], "lines_status": p["lines_status"], **t,
            "player_payments": sum(1 for l in lines if l["kind"] == "charge" and l["online_payment_id"]),
            "other_charges": sum(1 for l in lines if l["kind"] == "charge" and not l["online_payment_id"]),
            "lines": len(lines),
            # The lines must add up to what reached the bank; if they ever do not, the screen says so.
            "ties": (abs(Decimal(str(t["net"])) - Decimal(str(p["amount"]))) < Decimal("0.005")) if complete else None,
        })
    return {"deposits": out, "totals": {
        "count": len(out), "amount": _money(sum(Decimal(str(d["amount"])) for d in out)),
        "charges": _money(sum(Decimal(str(d["charges"])) for d in out)),
        "fees": _money(sum(Decimal(str(d["fees"])) for d in out)),
    }}


async def awaiting(db: AsyncSession, club: Organisation) -> dict:
    """Card payments the processor has not yet paid out in any deposit we have read."""
    rows = (await db.execute(text(
        "SELECT op.provider, COUNT(*), COALESCE(SUM(COALESCE(op.paid_amount, op.amount)), 0) FROM online_payments op "
        "WHERE op.organisation_id = :o AND op.status = 'paid' AND NOT EXISTS (SELECT 1 FROM merchant_payout_lines l "
        "WHERE l.online_payment_id = op.id AND l.kind = 'charge') GROUP BY op.provider"), {"o": club.id})).fetchall()
    by = {p: {"count": int(n), "amount": _money(a)} for p, n, a in rows}
    return {"count": sum(v["count"] for v in by.values()),
            "amount": _money(sum(Decimal(str(v["amount"])) for v in by.values())), "by_provider": by}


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
        "SELECT l.id, l.kind, l.provider_type, l.gross, l.fee, l.net, l.description, l.payment_ref, l.occurred_at, "
        "l.online_payment_id, op.lines AS covered, op.completed_at, op.player_id, "
        "pl.name AS player_name, pl.display_name_override AS player_override "
        "FROM merchant_payout_lines l LEFT JOIN online_payments op ON op.id = l.online_payment_id "
        "LEFT JOIN players pl ON pl.id = op.player_id AND pl.organisation_id = :o "
        "WHERE l.payout_id = :i ORDER BY l.occurred_at NULLS LAST, l.external_id"), {"i": pid, "o": club.id})).mappings().all()
    lines = []
    for r in rows:
        covered = r["covered"]
        if isinstance(covered, str):
            covered = json.loads(covered)
        ours = r["online_payment_id"] is not None
        lines.append({
            "id": str(r["id"]), "kind": r["kind"], "kind_label": KIND_WORD.get(r["kind"], "Other"),
            "date": r["occurred_at"].isoformat() if r["occurred_at"] else None,
            "gross": _money(r["gross"]), "fee": _money(r["fee"]), "net": _money(r["net"]),
            "reference": r["payment_ref"], "ours": ours,
            "player": (r["player_override"] or r["player_name"]) if ours else None,
            "player_id": str(r["player_id"]) if ours and r["player_id"] else None,
            "covered": ", ".join(l.get("label") or "" for l in (covered or []) if l.get("label")) if ours else None,
            "description": r["description"] if not ours else None,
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


async def deposits_for_payments(db: AsyncSession, club: Organisation, online_payment_ids: list) -> dict:
    """{card payment id: [the deposits that carried it]} for the payments report. Usually one; a later refund can
    add another."""
    if not online_payment_ids:
        return {}
    rows = (await db.execute(text(
        "SELECT l.online_payment_id, p.id, p.provider, p.external_id, p.status, p.arrival_date, l.kind "
        "FROM merchant_payout_lines l JOIN merchant_payouts p ON p.id = l.payout_id "
        "WHERE p.organisation_id = :o AND l.online_payment_id = ANY(CAST(:ids AS uuid[])) "
        "ORDER BY p.arrival_date NULLS LAST"), {"o": club.id, "ids": list(online_payment_ids)})).fetchall()
    out: dict = {}
    for op_id, dep_id, prov, ext, status, arrival, kind in rows:
        out.setdefault(op_id, []).append({
            "id": str(dep_id), "provider": prov, "reference": ext, "status": status, "kind": kind,
            "arrival_date": arrival.isoformat() if arrival else None})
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
