"""BetterAdmin > Payments report: every payment the club received in a period, whoever paid.

One row per payment received, from the three places money comes in:

* a card checkout (``online_payments`` that came back paid): the date it landed, the processor's reference,
  what it covered, the merchant fee the processor took and the net the club kept;
* a membership or match fee payment the club recorded (``fee_payments``: cash, bank transfer, a Square sale
  matched by hand), no merchant fee;
* a payment into a squad's fines pot (``fine_payments``), no merchant fee.

The ledger rows a card checkout wrote are NOT listed again (their ``external_ref`` starts ``playerpay:``): the
checkout is the one payment the player made, however many ledgers it fed.

Nothing here is stored. The membership tier and the balance owing are derived on read, the balance with the
SAME ``fees.outstanding_by_member`` the Accounts screen and the audiences use, plus the fines ledger, so this
report cannot disagree with them. A card payment's fee is NULL until the processor has posted it, and a NULL fee
is reported as pending and left out of the net, never read as zero.
"""
from __future__ import annotations

import json
import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Optional

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import Organisation
from app.services import fees as fee_service

PERIODS = ("today", "this_week", "last_week", "this_month", "last_month", "this_season", "custom")
MAX_ROWS = 5000
MAX_SPAN_DAYS = 1100
KIND_LABEL = {"membership": "Membership", "match_day": "Match fees"}
# What a payment was for. Payments come from players, members who do not play and people outside the club alike.
CATEGORIES = {"fees_fines": "Fees and fines", "events": "Events", "merch": "Merchandise", "teamwear": "Teamwear"}
TZ = "Australia/Perth"


class ReportError(Exception):
    pass


def _dec(v) -> Decimal:
    return Decimal(str(v or 0)).quantize(Decimal("0.01"))


def today_local() -> date:
    return fee_service.fee_settled_before()  # today in Perth: the one clock the fee ledger uses


def season_start(today: date, start_month: int) -> date:
    """The most recent first day of the club's season month on or before today. The season month is the
    club's own setting (``organisations.diary_start_month``, the Club Diary's season)."""
    m = start_month if isinstance(start_month, int) and 1 <= start_month <= 12 else 7
    y = today.year if today.month >= m else today.year - 1
    return date(y, m, 1)


def resolve_period(period: str, start: Optional[date], end: Optional[date], today: date, season_month: int):
    """(start, end, label) for a named period, or the typed range. Weeks run Monday to Sunday. A reversed
    custom range is turned the right way round; one over ~3 years is refused."""
    p = period if period in PERIODS else "this_month"
    if p == "today":
        return today, today, "Today"
    if p == "this_week":
        mon = today - timedelta(days=today.weekday())
        return mon, mon + timedelta(days=6), "This week"
    if p == "last_week":
        mon = today - timedelta(days=today.weekday() + 7)
        return mon, mon + timedelta(days=6), "Last week"
    if p == "this_month":
        first = today.replace(day=1)
        nxt = (first + timedelta(days=32)).replace(day=1)
        return first, nxt - timedelta(days=1), "This month"
    if p == "last_month":
        last = today.replace(day=1) - timedelta(days=1)
        return last.replace(day=1), last, "Last month"
    if p == "this_season":
        return season_start(today, season_month), today, "This season"
    if start is None or end is None:
        raise ReportError("Pick a start and an end date.")
    if start > end:
        start, end = end, start
    if (end - start).days > MAX_SPAN_DAYS:
        raise ReportError("That range is too long. Pick up to three years at a time.")
    return start, end, "Custom range"


def _deposit_fields(r: dict, deposits_of: dict) -> dict:
    """For a card payment: the deposit(s) that carried it, and in one word where it is. A payment recorded by hand
    never went through a processor, so it has neither."""
    if not r["card"]:
        return {"deposits": [], "deposit_status": None}
    deps = deposits_of.get(r["source"], [])
    charge = [d for d in deps if d["kind"] == "charge"]
    if not charge:
        status = "awaiting"
    elif all(d["status"] == "paid" for d in charge):
        status = "deposited"
    else:
        status = "in_transit"
    return {"deposits": [{k: v for k, v in d.items() if k not in ("gross", "fee", "net")} for d in deps], "deposit_status": status}


def _fee_from_deposit(r: dict, deposits_of: dict) -> Optional[Decimal]:
    """The processor's fee on a card payment, from the deposit line that carried it, when we have read it."""
    charge = [d for d in deposits_of.get(r["source"], []) if d["kind"] == "charge"]
    if not charge:
        return None
    return sum((Decimal(str(d["fee"])) for d in charge), Decimal(0)).quantize(Decimal("0.01"))


async def build(db: AsyncSession, club: Organisation, *, start: date, end: date, q: Optional[str] = None,
                team_id: Optional[str] = None, card_only: bool = False, category: Optional[str] = None) -> dict:
    org = club.id
    rows: list[dict] = []

    # ── card checkouts ──
    for r in (await db.execute(text(
        "SELECT id, player_id, provider, merchant_reference, provider_order_id, amount, paid_amount, "
        "merchant_fee, completed_at, lines FROM online_payments "
        "WHERE organisation_id = :o AND status = 'paid' "
        "AND (completed_at AT TIME ZONE :tz)::date BETWEEN :s AND :e"),
            {"o": org, "tz": TZ, "s": start, "e": end})).mappings().all():
        lines = r["lines"] if not isinstance(r["lines"], str) else json.loads(r["lines"])
        what = ", ".join(l.get("label") or KIND_LABEL.get(l.get("kind"), "Payment") for l in lines or [])
        rows.append({
            "key": f"card:{r['id']}", "kind": "card", "card": True, "source": ("player_payment", r["id"]), "category": "fees_fines",
            "date": r["completed_at"].astimezone(fee_service.FEE_TZ).date(),
            "player_id": r["player_id"], "member_id": None, "fallback_name": None,
            "amount": _dec(r["paid_amount"] if r["paid_amount"] is not None else r["amount"]),
            "fee": _dec(r["merchant_fee"]) if r["merchant_fee"] is not None else None,
            "method": "Stripe" if r["provider"] == "stripe" else "Square",
            "reference": r["merchant_reference"] or r["provider_order_id"] or "",
            "description": what,
            "tier": None,
        })

    # ── fee payments the club recorded ──
    for r in (await db.execute(text(
        "SELECT fp.id, fp.amount, fp.paid_at, fp.kind, fp.method, fp.bank_ref, fp.notes, fp.source, fp.external_ref, m.id AS member_id, "
        "m.player_id, m.full_name, fs.name AS tier FROM fee_payments fp "
        "JOIN fee_member_seasons ms ON ms.id = fp.member_season_id "
        "JOIN fee_members m ON m.id = ms.member_id "
        "LEFT JOIN fee_schedule fs ON fs.id = ms.fee_schedule_id "
        "WHERE fp.organisation_id = :o AND fp.amount > 0 AND fp.paid_at BETWEEN :s AND :e "
        "AND (fp.external_ref IS NULL OR fp.external_ref NOT LIKE 'playerpay:%')"),
            {"o": org, "s": start, "e": end})).mappings().all():
        # A member who paid through the member portal paid by card on the club's Stripe: a processor fee applies.
        portal = r["source"] == "stripe_connect" and (r["external_ref"] or "").startswith("stripe:")
        rows.append({
            "key": f"fee:{r['id']}", "kind": "fee", "card": portal, "source": ("member_fee", r["id"]) if portal else None,
            "category": "fees_fines", "date": r["paid_at"], "player_id": r["player_id"],
            "member_id": r["member_id"], "fallback_name": r["full_name"], "amount": _dec(r["amount"]),
            "fee": None if portal else Decimal("0.00"),
            "method": "Stripe" if portal else (r["method"] or "Recorded by the club"),
            "reference": (r["external_ref"][7:] if portal else (r["bank_ref"] or "")),
            "description": " · ".join(x for x in [KIND_LABEL.get(r["kind"], "Fees"), "member portal" if portal else (r["notes"] or "").strip()] if x),
            "tier": r["tier"],
        })

    # ── payments into a squad's fines pot ──
    for r in (await db.execute(text(
        "SELECT p.id, p.player_id, p.amount, p.paid_on, p.method, p.note, "
        "COALESCE(NULLIF(t.short_name, ''), t.name) AS squad FROM fine_payments p JOIN teams t ON t.id = p.team_id "
        "WHERE p.organisation_id = :o AND p.amount > 0 AND p.voided_at IS NULL AND p.paid_on BETWEEN :s AND :e "
        "AND (p.external_ref IS NULL OR p.external_ref NOT LIKE 'playerpay:%')"),
            {"o": org, "s": start, "e": end})).mappings().all():
        rows.append({
            "key": f"fine:{r['id']}", "kind": "fine", "card": False, "source": None, "category": "fees_fines",
            "date": r["paid_on"], "player_id": r["player_id"], "member_id": None,
            "fallback_name": None, "amount": _dec(r["amount"]), "fee": Decimal("0.00"), "method": r["method"] or "Recorded by the club",
            "reference": "", "description": " · ".join(x for x in [f"Fines: {r['squad']}", (r["note"] or "").strip()] if x), "tier": None,
        })

    # ── teamwear payments (card or bank) ──
    for r in (await db.execute(text(
        "SELECT tp.id, tp.amount, tp.paid_on, tp.method, tp.source, tp.reference, o.reference AS order_ref, "
        "o.contact_name, o.placed_by_player_id FROM teamwear_payments tp JOIN teamwear_orders o ON o.id = tp.order_id "
        "WHERE tp.organisation_id = :o AND tp.voided_at IS NULL AND tp.amount > 0 AND tp.paid_on BETWEEN :s AND :e"),
            {"o": org, "s": start, "e": end})).mappings().all():
        card = r["source"] in ("stripe", "square")
        rows.append({
            "key": f"teamwear:{r['id']}", "kind": "teamwear", "card": card, "source": ("teamwear", r["id"]) if card else None,
            "category": "teamwear", "date": r["paid_on"], "player_id": r["placed_by_player_id"], "member_id": None,
            "fallback_name": r["contact_name"], "amount": _dec(r["amount"]), "fee": None if card else Decimal("0.00"),
            "method": {"stripe": "Stripe", "square": "Square"}.get(r["source"], (r["method"] or "bank").capitalize()),
            "reference": r["reference"] or "", "description": f"Teamwear order {r['order_ref']}", "tier": None,
        })

    # ── merch shop orders ──
    for r in (await db.execute(text(
        "SELECT id, customer_name, member_id, total_cents, stripe_payment_intent_id, created_at FROM merch_orders "
        "WHERE organisation_id = :o AND status NOT IN ('pending_payment', 'cancelled') AND total_cents > 0 "
        "AND (created_at AT TIME ZONE :tz)::date BETWEEN :s AND :e"), {"o": org, "tz": TZ, "s": start, "e": end})).mappings().all():
        card = bool(r["stripe_payment_intent_id"])
        rows.append({
            "key": f"merch:{r['id']}", "kind": "merch", "card": card, "source": ("merch", r["id"]) if card else None,
            "category": "merch", "date": r["created_at"].astimezone(fee_service.FEE_TZ).date(), "player_id": None,
            "member_id": r["member_id"], "fallback_name": r["customer_name"], "amount": _dec(Decimal(r["total_cents"]) / 100),
            "fee": None if card else Decimal("0.00"), "method": "Stripe" if card else "Recorded by the club",
            "reference": r["stripe_payment_intent_id"] or "", "description": "Merch shop order", "tier": None,
        })

    # ── event tickets ──
    for r in (await db.execute(text(
        "SELECT er.id, er.full_name, er.quantity, er.amount_cents, er.stripe_payment_intent_id, er.created_at, ev.title "
        "FROM event_registrations er JOIN club_events ev ON ev.id = er.event_id "
        "WHERE er.organisation_id = :o AND er.payment_status = 'paid' AND er.amount_cents > 0 "
        "AND (er.created_at AT TIME ZONE :tz)::date BETWEEN :s AND :e"), {"o": org, "tz": TZ, "s": start, "e": end})).mappings().all():
        card = bool(r["stripe_payment_intent_id"])
        qty = int(r["quantity"] or 1)
        rows.append({
            "key": f"event:{r['id']}", "kind": "event", "card": card, "source": ("event", r["id"]) if card else None,
            "category": "events", "date": r["created_at"].astimezone(fee_service.FEE_TZ).date(), "player_id": None,
            "member_id": None, "fallback_name": r["full_name"], "amount": _dec(Decimal(r["amount_cents"]) / 100),
            "fee": None if card else Decimal("0.00"), "method": "Stripe" if card else "Recorded by the club",
            "reference": r["stripe_payment_intent_id"] or "",
            "description": f"Event: {r['title']}" + (f" ({qty} tickets)" if qty > 1 else ""), "tier": None,
        })

    teams_all = [{"id": str(i), "name": n} for i, n in (await db.execute(text(
        "SELECT id, COALESCE(NULLIF(short_name, ''), name) FROM teams WHERE organisation_id = :o "
        "AND COALESCE(is_active, true) ORDER BY sequence NULLS LAST, name"), {"o": org})).fetchall()]

    # ── who the players are: names, teams, tier, what they still owe ──
    pids = sorted({r["player_id"] for r in rows if r["player_id"]}, key=str)
    names: dict = {}
    teams_of: dict = {}
    if pids:
        for pid, name, override in (await db.execute(text(
            "SELECT id, name, display_name_override FROM players WHERE organisation_id = :o AND id = ANY(CAST(:ids AS uuid[]))"),
                {"o": org, "ids": pids})).fetchall():
            names[pid] = override or name
        for pid, tname in (await db.execute(text(
            "SELECT tm.player_id, COALESCE(NULLIF(t.short_name, ''), t.name) FROM team_members tm "
            "JOIN teams t ON t.id = tm.team_id WHERE t.organisation_id = :o AND COALESCE(t.is_active, true) "
            "AND tm.player_id = ANY(CAST(:ids AS uuid[])) ORDER BY t.sequence NULLS LAST, t.name"),
                {"o": org, "ids": pids})).fetchall():
            teams_of.setdefault(pid, []).append(tname)

    team_players: Optional[set] = None
    if team_id:
        try:
            tid = uuid.UUID(str(team_id))
        except ValueError:
            raise ReportError("Unknown team")
        team_players = {pid for (pid,) in (await db.execute(text(
            "SELECT tm.player_id FROM team_members tm JOIN teams t ON t.id = tm.team_id "
            "WHERE t.id = :t AND t.organisation_id = :o"), {"t": tid, "o": org})).fetchall()}

    # The member behind each player, for the tier and the fee balance.
    season = await fee_service.latest_season_id(db, org)
    member_of: dict = {}
    tier_of: dict = {}
    owing_fees: dict = {}
    if season is not None:
        for mid, pid, tier in (await db.execute(text(
            "SELECT m.id, m.player_id, fs.name FROM fee_members m "
            "LEFT JOIN fee_member_seasons ms ON ms.member_id = m.id AND ms.season_id = :s "
            "LEFT JOIN fee_schedule fs ON fs.id = ms.fee_schedule_id WHERE m.organisation_id = :o"),
                {"o": org, "s": season})).fetchall():
            if pid:
                member_of[pid] = mid
            tier_of[mid] = tier
        owing_fees = await fee_service.outstanding_by_member(db, season)
    owing_fines: dict = {}
    if pids:
        for pid, bal in (await db.execute(text(
            "SELECT player_id, COALESCE(SUM(f), 0) - COALESCE(SUM(p), 0) FROM ("
            " SELECT player_id, amount AS f, 0::numeric AS p FROM fine_entries WHERE organisation_id = :o AND voided_at IS NULL"
            "  AND player_id = ANY(CAST(:ids AS uuid[]))"
            " UNION ALL SELECT player_id, 0::numeric, amount FROM fine_payments WHERE organisation_id = :o AND voided_at IS NULL"
            "  AND player_id = ANY(CAST(:ids AS uuid[]))) x GROUP BY player_id"), {"o": org, "ids": pids})).fetchall():
            owing_fines[pid] = bal

    # Which deposit carried each card payment (card deposits, migration 414).
    from app.services import merchant_payouts
    deposits_of = await merchant_payouts.deposits_for_sources(db, club, [r["source"] for r in rows if r["card"] and r["source"]])
    for r in rows:
        if r["card"] and r["fee"] is None:
            r["fee"] = _fee_from_deposit(r, deposits_of)   # else stays pending until the processor posts it

    needle = (q or "").strip().lower()
    out: list[dict] = []
    for r in rows:
        name = names.get(r["player_id"]) or r["fallback_name"] or "Unknown"
        if needle and needle not in name.lower():
            continue
        if card_only and not r["card"]:
            continue
        if category in CATEGORIES and r["category"] != category:
            continue
        if team_players is not None and r["player_id"] not in team_players:
            continue
        mid = r["member_id"] or member_of.get(r["player_id"])
        fees_bal = max(float(owing_fees.get(mid, 0) or 0), 0.0) if mid else 0.0
        fines_bal = max(float(owing_fines.get(r["player_id"], 0) or 0), 0.0) if r["player_id"] else 0.0
        fee = r["fee"]
        out.append({
            "id": r["key"], "date": r["date"].isoformat(), "player_id": str(r["player_id"]) if r["player_id"] else None,
            "player": name, "teams": teams_of.get(r["player_id"], []),
            "tier": r["tier"] or tier_of.get(mid),
            "reference": r["reference"], "description": r["description"], "method": r["method"], "card": r["card"],
            "category": r["category"], "category_label": CATEGORIES[r["category"]],
            # Only someone the club knows as a player (or a fee-paying member) has teams, a tier and a balance.
            "is_player": bool(r["player_id"] and r["player_id"] in names),
            "amount": float(r["amount"]), "fee": float(fee) if fee is not None else None,
            "net": float(r["amount"] - fee) if fee is not None else None, "fee_pending": fee is None,
            # Someone the club has no player or member record for (a shop customer, an event guest) owes nothing here.
            "balance_owing": round(fees_bal + fines_bal, 2) if (mid or r["player_id"] in names) else None,
            **_deposit_fields(r, deposits_of),
        })
    out.sort(key=lambda x: (x["date"], x["player"].lower()), reverse=True)
    truncated = len(out) > MAX_ROWS
    out = out[:MAX_ROWS]

    gross = sum(Decimal(str(x["amount"])) for x in out)
    fees = sum(Decimal(str(x["fee"])) for x in out if x["fee"] is not None)
    known_gross = sum(Decimal(str(x["amount"])) for x in out if x["fee"] is not None)
    pending = [x for x in out if x["fee_pending"]]
    return {
        "rows": out, "truncated": truncated, "teams": teams_all,
        "totals": {
            "count": len(out), "gross": float(gross), "fees": float(fees),
            # Net is over the payments whose fee is known: a fee not yet posted is not zero.
            "net": float(known_gross - fees), "pending_count": len(pending),
            "pending_amount": float(sum(Decimal(str(x["amount"])) for x in pending)),
        },
    }
