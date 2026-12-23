"""Revenues: what clubs have paid BetterCricket, for the few people allowed to see it.

Being a super admin is not enough. ``require_revenue_viewer`` also checks the username
against auth/revenue_access.REVENUE_VIEWERS, and the page and its menu tile only follow
what /auth/me says that check would answer.
"""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.revenue_access import may_view_revenues
from app.models.db import User, get_db
from app.routers.auth import require_super_admin
from app.services import revenues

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
