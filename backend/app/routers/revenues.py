"""Revenues: what clubs have paid BetterCricket, for the few people allowed to see it.

Being a super admin is not enough. ``require_revenue_viewer`` also checks the username
against auth/revenue_access.REVENUE_VIEWERS, and the page and its menu tile only follow
what /auth/me says that check would answer.
"""
from __future__ import annotations

import uuid
from datetime import date
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.revenue_access import may_view_revenues
from app.models.db import User, get_db
from app.routers.auth import require_super_admin
from app.services import manual_payments, revenues

router = APIRouter(prefix="/club-admin/super/revenues", tags=["revenues"])


async def require_revenue_viewer(user: User = Depends(require_super_admin)) -> User:
    if not may_view_revenues(user.username, "super_admin"):
        raise HTTPException(status_code=403, detail="You do not have access to Revenues")
    return user


@router.get("")
async def get_revenues(
    basis: Literal["fy", "season"] = "fy",
    _: User = Depends(require_revenue_viewer),
    db: AsyncSession = Depends(get_db),
):
    return await revenues.build(db, basis)


class PaymentIn(BaseModel):
    organisation_id: uuid.UUID
    paid_on: date
    amount_cents: int
    gst_included: bool = True
    method: str
    modules: list[str]
    covers_until: Optional[date] = None
    reference: Optional[str] = Field(None, max_length=200)
    note: Optional[str] = Field(None, max_length=1000)
    set_active: bool = False
    allow_duplicate: bool = False


@router.post("/payments")
async def record_payment(
    body: PaymentIn, user: User = Depends(require_revenue_viewer), db: AsyncSession = Depends(get_db),
):
    """Record a payment received outside Stripe."""
    try:
        row, switched = await manual_payments.record(db, **body.model_dump(), user_id=user.id)
    except manual_payments.LooksRecorded as e:
        raise HTTPException(status_code=409, detail=str(e))
    except manual_payments.Refused as e:
        raise HTTPException(status_code=422, detail=str(e))
    out = {"id": str(row.id), "set_active": switched}
    await db.commit()
    return out


@router.post("/payments/{payment_id}/void")
async def void_payment(
    payment_id: uuid.UUID, user: User = Depends(require_revenue_viewer), db: AsyncSession = Depends(get_db),
):
    """Take a payment recorded by mistake out of the figures. The row is kept. The club's modules are
    left as they are."""
    row = await manual_payments.void(db, payment_id, user.id)
    if row is None:
        raise HTTPException(status_code=404, detail="Payment not found")
    await db.commit()
    return {"id": str(payment_id), "voided": True}
