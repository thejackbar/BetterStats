"""Payments a club made outside Stripe, typed in on the Revenues page.

A bank transfer leaves nothing in Stripe, so until one is recorded here nothing says the club
paid. Kept apart from ``billing_invoices``, which is a mirror of Stripe: these rows earn no sales
commission and do not appear in the club's own billing history.

A row is never edited or deleted. A mistake is voided, which keeps who and when.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.auth.modules import PAID_STATUSES, STATUS_ACTIVE, billing_key_for
from app.models.db import ManualPayment, Organisation
from app.services import billing_pricing, module_subscriptions
from app.services.invoice_billing import perth_today

METHODS = {
    "bank_transfer": "Bank transfer (EFT)",
    "cash": "Cash",
    "cheque": "Cheque",
    "card": "Card, outside Stripe",
    "other": "Other",
}
YEARLY_PRICE = {m["key"]: m["price"] for m in [billing_pricing.CORE, *billing_pricing.PRICED_MODULES, billing_pricing.FANTASY]}
EARLIEST = date(2020, 1, 1)
MAX_CENTS = 10_000_000


class Refused(ValueError):
    """The payment cannot be recorded as sent."""


class LooksRecorded(Refused):
    """The same club, day and amount is already recorded."""


def a_year_after(day: date) -> date:
    try:
        return day.replace(year=day.year + 1)
    except ValueError:  # 29 February
        return day.replace(year=day.year + 1, day=28)


async def record(
    session: AsyncSession, *, organisation_id: uuid.UUID, paid_on: date, amount_cents: int, gst_included: bool,
    method: str, modules: list[str], covers_until: date | None, reference: str | None, note: str | None,
    set_active: bool, allow_duplicate: bool, user_id, today: date | None = None,
) -> tuple[ManualPayment, list[str]]:
    """Record one payment and, if asked, switch its modules to Active. Returns the row and the
    modules switched. Caller commits."""
    today = today or perth_today()
    covers_until = covers_until or a_year_after(paid_on)
    if method not in METHODS:
        raise Refused("Pick how the club paid")
    if not 0 < amount_cents <= MAX_CENTS:
        raise Refused("Enter the amount received")
    if not EARLIEST <= paid_on <= today:
        raise Refused("The payment date must be today or earlier")
    if covers_until <= paid_on:
        raise Refused("The date it covers until must be after the payment date")
    # One payer order whatever order they were ticked in.
    keys = [k for k in YEARLY_PRICE if k in set(modules)]
    if not keys or len(keys) != len(set(modules)):
        raise Refused("Pick the modules this payment was for")

    org = await session.get(Organisation, organisation_id, options=[selectinload(Organisation.module_subscriptions)],
                            with_for_update={"of": Organisation})
    if org is None or org.workspace_kind is not None or org.is_marketing_outreach:
        raise Refused("Club not found")
    if not allow_duplicate:
        same = (await session.execute(select(ManualPayment.id).where(
            ManualPayment.organisation_id == org.id, ManualPayment.paid_on == paid_on,
            ManualPayment.amount_cents == amount_cents, ManualPayment.voided_at.is_(None),
        ).limit(1))).first()
        if same:
            raise LooksRecorded("A payment of that amount on that day is already recorded for this club")

    row = ManualPayment(
        organisation_id=org.id, paid_on=paid_on, amount_cents=amount_cents,
        amount_ex_tax_cents=round(amount_cents / 1.1) if gst_included else amount_cents,
        # The prices of the day, so a later price change does not re-split an old payment.
        method=method, modules={k: YEARLY_PRICE[k] * 100 for k in keys}, covers_until=covers_until,
        reference=(reference or "").strip() or None, note=(note or "").strip() or None, recorded_by_user_id=user_id,
    )
    session.add(row)
    switched = _switch_on(org, keys, covers_until) if set_active and covers_until > today else []
    await session.flush()
    return row, switched


def _switch_on(org, keys: list[str], renewal: date) -> list[str]:
    """Active with this renewal date, except a module Stripe or a BetterCricket invoice bills:
    that one's status and date belong to its own payments. A renewal date only moves forward."""
    done = []
    for key in keys:
        rows = [s for s in org.module_subscriptions if billing_key_for(s.module_key) == key]
        if any(s.billing_source and s.status in PAID_STATUSES for s in rows):
            continue
        current = max((s.renewal_date for s in rows if s.renewal_date), default=None)
        module_subscriptions.set_status_billing(org, key, STATUS_ACTIVE, renewal_date=max(renewal, current or renewal))
        done.append(key)
    return done


async def void(session: AsyncSession, payment_id: uuid.UUID, user_id) -> ManualPayment | None:
    row = await session.get(ManualPayment, payment_id)
    if row is not None and row.voided_at is None:
        row.voided_at = datetime.now(timezone.utc)
        row.voided_by_user_id = user_id
    return row


async def live(session: AsyncSession) -> list[ManualPayment]:
    return list((await session.execute(select(ManualPayment).where(ManualPayment.voided_at.is_(None)))).scalars())
