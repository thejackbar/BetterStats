"""Paying what you owe the club by card, from the player's own page (``/playerdash/:token``).

Same trust model as the rest of the link (routers/public_availability): the token names the club and the
PIN cookie names the person. The amounts are read again on the server from the fee and fine ledgers, so the
page only says WHICH lines (membership, match fees, a squad's fines), never how much. Offered only to a club
that holds BetterAdmin and has connected a merchant (BetterAdmin > Payments). See services/online_pay.
"""
from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import get_db
from app.routers.public_availability import _club_for_token, _player_for_session
from app.services import online_pay, rate_limit

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/public/availability", tags=["public-player-pay"])

START_LIMIT = 10
START_WINDOW = 10 * 60


class PayIn(BaseModel):
    provider: str
    keys: Optional[list[str]] = None
    # How much of what is ticked to pay now. Absent is all of it; it can be reduced to $1.00 or more.
    amount: Optional[float | str] = None


@router.post("/{token}/me/pay")
async def start(token: str, body: PayIn, request: Request, db: AsyncSession = Depends(get_db)):
    club = await _club_for_token(db, token, need_select=False)
    player = await _player_for_session(db, request, club)
    rate_limit.enforce(f"player-pay:{player.id}", START_LIMIT, START_WINDOW)
    try:
        return await online_pay.start_for_player(db, club, player, provider=body.provider, keys=body.keys, amount=body.amount)
    except online_pay.PayError as e:
        raise HTTPException(status_code=e.status, detail=str(e))
    except Exception:
        logger.exception("player pay %s failed for %s", body.provider, player.id)
        await db.rollback()
        raise HTTPException(status_code=502, detail="The card payment page could not be opened. Try again, or pay the club directly.")


@router.get("/{token}/me/pay/{payment_id}")
async def status(token: str, payment_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    """Where one of this player's card payments is, reading it back from the provider if it is still open.
    The page calls it on return from the payment page and then reloads what they owe."""
    club = await _club_for_token(db, token, need_select=False)
    player = await _player_for_session(db, request, club)
    rate_limit.enforce(f"player-pay-status:{player.id}", 60, 60)
    try:
        return await online_pay.refresh(db, club, payment_id, player_id=player.id)
    except online_pay.PayError as e:
        raise HTTPException(status_code=e.status, detail=str(e))
