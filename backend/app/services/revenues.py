"""What BetterCricket has been paid: by year, by module and by club.

Read by one page (Better HQ > CRM > Revenues) that only the people in
auth/revenue_access.REVENUE_VIEWERS may open. Everything is derived on read from ``billing_invoices``
(Stripe), ``manual_payments`` (typed in on this page) and the modules clubs hold.

What each figure is:

* Revenue is money received through Stripe, on a card or a BetterCricket invoice, plus
  payments recorded by hand, counted on the day it was paid (Perth), before GST.
* A payment is split across modules in proportion to the invoice's own lines. Stripe
  takes a discount off the invoice as a whole, so each module carries its share of it.
* ARR is what paid modules renew at: list price, since the bundle discount is for the
  first payment only. A module is paid if Stripe or a BetterCricket invoice bills it, or
  if a payment recorded by hand still covers it. The rest were set Active by hand and are
  kept apart, because nothing here says whether that club paid.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only, selectinload

from app.auth.modules import (
    ACTIVE_STATUSES, BILLABLE_MODULE_NAMES, BILLABLE_MODULES, DEFAULT_STATUS, PAID_STATUSES,
    STATUS_PAST_DUE, billing_key_for,
)
from app.models.db import BillingInvoice, Organisation, User
from app.services import manual_payments
from app.services.invoice_billing import METHOD_INVOICE, PERTH, perth_today

OTHER = "other"
MODULE_NAMES = {**BILLABLE_MODULE_NAMES, OTHER: "Not matched to a module"}
YEARLY_PRICE = manual_payments.YEARLY_PRICE

# Stripe words a line "1 × BetterCricket — BetterSocials (at $149.00 / year)" or
# "Remaining time on BetterCricket — BetterSocials after 15 Oct 2026".
_ALIASES = {**{name: key for key, name in BILLABLE_MODULE_NAMES.items()}, "BetterClubhouse": "admin"}
_MODULE_RE = re.compile("|".join(sorted(_ALIASES, key=len, reverse=True)))

_REASONS = {
    "subscription_create": "First payment",
    "subscription_update": "Module added",
    "subscription_cycle": "Renewal",
}


def period_for(day: date, basis: str) -> dict:
    """The year ``day`` falls in. Tax year: July to June. Season: September to April,
    with May to August as its own period so every payment lands somewhere and the
    columns still add up to the total."""
    if basis == "season":
        if 5 <= day.month <= 8:
            return {"key": f"off-{day.year}", "label": f"May to Aug {day.year}", "start": date(day.year, 5, 1)}
        first = day.year if day.month >= 9 else day.year - 1
        start = date(first, 9, 1)
    else:
        first = day.year if day.month >= 7 else day.year - 1
        start = date(first, 7, 1)
    label = f"{first}-{(first + 1) % 100:02d}"
    return {"key": label, "label": label, "start": start}


def paid_on(inv) -> date:
    """The Perth day an invoice was paid. ``paid_at`` is Stripe's own answer, stored
    since migration 430. Before it, a card payment was recorded as it happened
    (``created_at``) and a BetterCricket invoice was last touched when it was paid."""
    when = inv.paid_at or (inv.updated_at if inv.billing_method == METHOD_INVOICE else inv.created_at)
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return when.astimezone(PERTH).date()


def _lines(inv) -> dict[str, int]:
    """Module -> cents on the invoice, before discount and GST."""
    out: dict[str, int] = {}
    for li in inv.line_items or []:
        found = _MODULE_RE.search(li.get("name") or "")
        key = _ALIASES[found.group(0)] if found else OTHER
        out[key] = out.get(key, 0) + round(float(li.get("price") or 0) * 100)
    return out


def ex_gst_cents(inv) -> tuple[int, bool]:
    """(cents before GST, whether that had to be worked out). Payments recorded before
    migration 278 carry no figure: they are the total less 10%, unless the lines add
    up to exactly what was paid, which means no GST was charged."""
    if inv.amount_ex_tax_cents is not None:
        return inv.amount_ex_tax_cents, False
    net = sum(_lines(inv).values()) - (inv.bundle_discount_cents or 0) - (inv.coupon_discount_cents or 0)
    if net > 0 and abs(net - inv.amount_paid) <= 1:
        return inv.amount_paid, True
    return round(inv.amount_paid / 1.1), True


def split_by_module(lines: dict[str, int], cents: int) -> dict[str, int]:
    """``cents`` shared over the payment's modules. Always adds back to ``cents``."""
    lines = {k: v for k, v in lines.items() if v > 0}
    total = sum(lines.values())
    if not total:
        return {OTHER: cents}
    out = {k: round(cents * v / total) for k, v in lines.items()}
    out[max(lines, key=lines.get)] += cents - sum(out.values())
    return out


def _counts_for_arr(org) -> bool:
    return bool(
        org.is_active and org.archived_at is None and org.workspace_kind is None
        and not org.is_marketing_outreach
        and (org.subscription_status or DEFAULT_STATUS) in ACTIVE_STATUSES
    )


def _held(org, covered: dict[str, date], today: date) -> dict[str, dict]:
    """Billable module -> how a club that holds it as paid is paying for it: 'billed' (Stripe or a
    BetterCricket invoice), 'direct' (a recorded payment still covers it) or 'hand' (no payment known).
    ``covered`` is module -> the last day a recorded payment runs to."""
    out: dict[str, dict] = {}
    if not _counts_for_arr(org):
        return out
    for row in org.module_subscriptions or []:
        key = billing_key_for(row.module_key)
        if row.status not in PAID_STATUSES or key not in YEARLY_PRICE:
            continue
        cur = out.setdefault(key, {"billed": False, "past_due": False, "renews": None})
        cur["billed"] = cur["billed"] or row.billing_source in ("stripe", "invoice")
        cur["past_due"] = cur["past_due"] or row.status == STATUS_PAST_DUE
        cur["renews"] = min(filter(None, (cur["renews"], row.renewal_date)), default=None)
    for key, cur in out.items():
        until = covered.get(key)
        cur["how"] = "billed" if cur["billed"] else "direct" if until and until >= today else "hand"
    return out


def _add(bucket: dict, key: str, cents: int) -> None:
    bucket[key] = bucket.get(key, 0) + cents


async def build(session: AsyncSession, basis: str = "fy") -> dict:
    today = perth_today()
    invoices = (await session.execute(
        select(BillingInvoice).where(BillingInvoice.status.in_(("paid", "open")))
    )).scalars().all()
    orgs = (await session.execute(
        select(Organisation).options(
            # Not the whole row: an organisation carries its logo.
            load_only(Organisation.id, Organisation.name, Organisation.is_active, Organisation.archived_at,
                      Organisation.workspace_kind, Organisation.is_marketing_outreach,
                      Organisation.subscription_status),
            selectinload(Organisation.module_subscriptions),
        ).order_by(Organisation.name)
    )).scalars().all()

    recorded = await manual_payments.live(session)
    covered: dict = {}
    for p in recorded:
        mine = covered.setdefault(p.organisation_id, {})
        for key in p.modules:
            mine[key] = max(mine.get(key, p.covers_until), p.covers_until)
    names = dict((await session.execute(
        select(User.id, User.username).where(User.id.in_({p.recorded_by_user_id for p in recorded} - {None}))
    )).all())

    current = period_for(today, basis)
    periods = {current["key"]: {**current, "payments": 0, "clubs": set(), "ex": 0, "inc": 0}}
    modules = {k: {"by_period": {}, "total": 0, "paying": 0, "hand": 0} for k in [*BILLABLE_MODULES, OTHER]}
    by_club: dict = {}
    estimated = 0

    def club_row(org_id):
        return by_club.setdefault(org_id, {"by_period": {}, "ex": 0, "inc": 0, "modules": {}, "payments": [], "unpaid": []})

    def add_payment(org_id, day: date, ex: int, inc: int, lines: dict[str, int], detail: dict) -> None:
        found = period_for(day, basis)
        p = periods.setdefault(found["key"], {**found, "payments": 0, "clubs": set(), "ex": 0, "inc": 0})
        p["payments"] += 1
        p["clubs"].add(org_id)
        p["ex"] += ex
        p["inc"] += inc
        club = club_row(org_id)
        _add(club["by_period"], p["key"], ex)
        club["ex"] += ex
        club["inc"] += inc
        split = split_by_module(lines, ex)
        for key, cents in split.items():
            _add(modules[key]["by_period"], p["key"], cents)
            modules[key]["total"] += cents
            _add(club["modules"].setdefault(key, {}), p["key"], cents)
        club["payments"].append({
            "date": day.isoformat(), "ex_cents": ex, "inc_cents": inc,
            "modules": [MODULE_NAMES[k] for k in MODULE_NAMES if k in split], **detail,
        })

    for inv in invoices:
        if inv.status == "open":
            if inv.amount_due > 0:
                raised = inv.created_at if inv.created_at.tzinfo else inv.created_at.replace(tzinfo=timezone.utc)
                club_row(inv.organisation_id)["unpaid"].append({
                    "date": raised.astimezone(PERTH).date().isoformat(), "inc_cents": inv.amount_due,
                })
            continue
        if inv.amount_paid <= 0:
            continue
        ex, guessed = ex_gst_cents(inv)
        estimated += guessed
        add_payment(inv.organisation_id, paid_on(inv), ex, inv.amount_paid, _lines(inv), {
            "id": str(inv.id), "recorded": False, "estimated": guessed,
            "reason": _REASONS.get(inv.billing_reason or "", "Payment"), "coupon": inv.coupon_code,
            "method": "Stripe invoice" if inv.billing_method == METHOD_INVOICE else "Card",
        })
    for row in recorded:
        add_payment(row.organisation_id, row.paid_on, row.amount_ex_tax_cents, row.amount_cents, row.modules, {
            "id": str(row.id), "recorded": True, "estimated": False, "reason": "Recorded by hand", "coupon": None,
            "method": manual_payments.METHODS.get(row.method, row.method), "reference": row.reference, "note": row.note,
            "covers_until": row.covers_until.isoformat(), "recorded_by": names.get(row.recorded_by_user_id),
        })

    clubs = []
    arr = direct_arr = hand_arr = past_due_arr = paying_clubs = direct_clubs = hand_clubs = 0
    order = {k: i for i, k in enumerate(MODULE_NAMES)}
    for org in orgs:
        held = _held(org, covered.get(org.id, {}), today)
        money = by_club.get(org.id)
        if not held and money is None:
            continue
        money = money or club_row(org.id)
        club_arr = club_direct = club_hand = 0
        for key, h in held.items():
            price = YEARLY_PRICE[key] * 100
            modules[key]["hand" if h["how"] == "hand" else "paying"] += 1
            if h["how"] != "hand":
                club_arr += price
                club_direct += price if h["how"] == "direct" else 0
                past_due_arr += price if h["past_due"] else 0
            else:
                club_hand += price
        arr += club_arr
        hand_arr += club_hand
        direct_arr += club_direct
        paying_clubs += bool(club_arr)
        direct_clubs += bool(club_direct)
        hand_clubs += bool(club_hand)
        clubs.append({
            "org_id": str(org.id), "name": org.name,
            "by_period": money["by_period"], "total_cents": money["ex"], "total_inc_cents": money["inc"],
            "arr_cents": club_arr, "hand_arr_cents": club_hand,
            "past_due": any(h["past_due"] and h["how"] == "billed" for h in held.values()),
            # Nothing was billed, so nothing is owed: a super admin picked the status.
            "past_due_by_hand": any(h["past_due"] and h["how"] != "billed" for h in held.values()),
            # Recorded payments that have run out on a module the club still holds.
            "lapsed_on": max((covered[org.id][k].isoformat() for k, h in held.items()
                              if h["how"] == "hand" and k in covered.get(org.id, {})), default=None),
            "renews": min((h["renews"].isoformat() for h in held.values() if h["renews"]), default=None),
            "modules": [
                {
                    "key": k, "name": MODULE_NAMES[k], "by_period": money["modules"].get(k, {}),
                    "total_cents": sum(money["modules"].get(k, {}).values()),
                    "arr_cents": YEARLY_PRICE[k] * 100 if k in held else 0,
                    "held": held[k]["how"] if k in held else None,
                }
                for k in sorted({*held, *money["modules"]}, key=order.get)
            ],
            "payments": sorted(money["payments"], key=lambda x: x["date"], reverse=True),
            "unpaid": sorted(money["unpaid"], key=lambda x: x["date"]),
        })
    clubs.sort(key=lambda c: (-c["total_cents"], c["name"].lower()))

    ordered = sorted(periods.values(), key=lambda p: p["start"])
    return {
        "basis": basis,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "current_period": current["key"],
        "periods": [
            {"key": p["key"], "label": p["label"], "payments": p["payments"], "clubs": len(p["clubs"]),
             "ex_cents": p["ex"], "inc_cents": p["inc"]}
            for p in ordered
        ],
        "all_time": {
            "payments": sum(p["payments"] for p in ordered),
            "clubs": len({c for p in ordered for c in p["clubs"]}),
            "ex_cents": sum(p["ex"] for p in ordered), "inc_cents": sum(p["inc"] for p in ordered),
            "estimated_payments": estimated,
        },
        "recurring": {
            "arr_cents": arr, "mrr_cents": round(arr / 12), "clubs": paying_clubs,
            "direct_arr_cents": direct_arr, "direct_clubs": direct_clubs,
            "past_due_arr_cents": past_due_arr, "hand_arr_cents": hand_arr, "hand_clubs": hand_clubs,
        },
        "modules": [
            {"key": k, "name": MODULE_NAMES[k], "by_period": m["by_period"], "total_cents": m["total"],
             "clubs": m["paying"], "arr_cents": m["paying"] * YEARLY_PRICE.get(k, 0) * 100,
             "mrr_cents": round(m["paying"] * YEARLY_PRICE.get(k, 0) * 100 / 12),
             "hand_clubs": m["hand"], "hand_arr_cents": m["hand"] * YEARLY_PRICE.get(k, 0) * 100}
            for k, m in modules.items() if k != OTHER or m["total"]
        ],
        "clubs": clubs,
        # For the Record a payment form. ``held`` is what the club has now, billed or not.
        "methods": [{"key": k, "label": v} for k, v in manual_payments.METHODS.items()],
        "prices": [{"key": k, "name": MODULE_NAMES[k], "cents": v * 100} for k, v in YEARLY_PRICE.items()],
        "all_clubs": [
            {"id": str(o.id), "name": o.name, "held": sorted({
                billing_key_for(s.module_key) for s in o.module_subscriptions or [] if s.status in ACTIVE_STATUSES
            } & set(YEARLY_PRICE))}
            for o in orgs if o.archived_at is None and o.workspace_kind is None and not o.is_marketing_outreach
        ],
    }
