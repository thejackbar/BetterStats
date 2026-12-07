"""BetterAdmin > Payments: the club's merchant account for taking card payments.

A club connects ONE or BOTH of:

* **Stripe**: the club's OWN, existing Stripe account. The admin logs in to Stripe and approves BetterCricket
  (Stripe Connect OAuth), so card payments land in the club's own Stripe balance and bank account and the club keeps
  its own Stripe dashboard and fees. Nothing is created under the platform's Stripe account. The link lives on
  ``organisations.stripe_connect_*`` and is made at ``public_stripe_connect.stripe_oauth_callback``.
* **Square**: the club's Square account (OAuth), plus the location sales are taken at. The connection is
  ``merch_square_connections``, which is ONE row per club shared with the BetterMerch till mirror and
  BetterFees' Square import, so connecting here is connecting there.

What is taken through it: a player paying what they owe from their own page, teamwear orders, merch
storefront orders and event registrations. Anyone
who owes the club money is paid the same way, into the same account.

This router is the club's setup screen only. It is not behind the member portal flag the older Stripe Connect
screen sits behind (that one is Super Admin only); it needs BetterAdmin and the fees permission, like the rest
of the money screens. The money paths themselves read the connection through ``services/online_pay.merchant``.
"""
from __future__ import annotations

import logging
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from stripe import error as stripe_error
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.capabilities import MANAGE_FEES, require_cap
from app.config.settings import settings
from app.models.db import Organisation, User, get_db
from app.routers.auth import get_current_club
from app.routers.merch import sign_square_state
from app.services import merchant_payouts, online_pay, payments_report, rate_limit, square_client, square_sync, stripe_connect_client

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/club-admin/payments", tags=["club-admin-payments"])
_require = Depends(require_cap(MANAGE_FEES))

# Where the Stripe hosted onboarding and Square's authorise page send the browser back to.
RETURN_PATH = "/admin/clubhouse/payments"


def _stripe_refusal(e: Exception, what: str) -> HTTPException:
    """Stripe said no. Say what it said (its own message is written for the account holder), and log it, so the
    club sees the reason and not a bare "Internal Server Error"."""
    logger.warning("Stripe refused %s: %s", what, e)
    reason = getattr(e, "user_message", None) or str(e) or "Stripe did not accept the request."
    return HTTPException(status_code=502, detail=f"Stripe said: {reason}")


def _stripe_status(club: Organisation) -> dict:
    return {
        "configured": bool(settings.stripe_configured and settings.stripe_oauth_configured),
        "connected": bool(club.stripe_connect_account_id),
        "details_submitted": bool(club.stripe_connect_details_submitted),
        "charges_enabled": bool(club.stripe_connect_charges_enabled),
        "payouts_enabled": bool(club.stripe_connect_payouts_enabled),
    }


def _square_status(conn) -> dict:
    has = bool(conn and conn.access_token)
    return {
        "configured": settings.square_configured,
        "connected": has,
        "environment": (conn.environment if conn else settings.square_environment),
        "merchant_id": conn.merchant_id if conn else None,
        "location_id": conn.location_id if conn else None,
        "location_name": conn.location_name if conn else None,
        "needs_location": bool(has and not conn.location_id),
        # A connection made before card payments were asked for reads sales but cannot take money.
        "needs_reconnect": bool(has and not conn.can_take_payments),
        "can_take_payments": bool(has and conn.can_take_payments and conn.location_id),
        # Made before card deposits (migration 414) asked Square for PAYOUTS_READ: payments work, deposits cannot be read.
        "can_read_deposits": merchant_payouts.square_can_read(conn),
    }


async def _open_links(db: AsyncSession, club: Organisation) -> dict:
    rows = (await db.execute(text(
        "SELECT provider, COUNT(*) FROM online_payments WHERE organisation_id = :o AND status = 'open' "
        "AND created_at > NOW() - INTERVAL '7 days' GROUP BY provider"), {"o": club.id})).fetchall()
    return {p: int(n) for p, n in rows}


async def _full_status(db: AsyncSession, club: Organisation) -> dict:
    conn = await square_sync.get_connection(db, club.id)
    ready = await online_pay.merchant(db, club)
    return {
        "stripe": _stripe_status(club),
        "square": _square_status(conn),
        "ready": {"stripe": ready["stripe"], "square": ready["square"], "available": ready["available"]},
        # Card links still waiting to be paid, so a disconnect can say what it would strand.
        "open_links": await _open_links(db, club),
    }


@router.get("/status", dependencies=[_require])
async def status(club: Organisation = Depends(get_current_club), db: AsyncSession = Depends(get_db)):
    return await _full_status(db, club)


# ── The payments report ─────────────────────────────────────────────────────

@router.get("/report", dependencies=[_require])
async def report(
    period: str = "this_month",
    start: Optional[date] = None,
    end: Optional[date] = None,
    q: Optional[str] = None,
    team_id: Optional[str] = None,
    card_only: bool = False,
    category: Optional[str] = None,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Every payment the club received in a period, whoever paid (players, members who do not play, people outside
    the club), for fees and fines, events, merchandise or teamwear (card checkouts, and the fee and fines payments the
    club recorded), with the date, reference, membership tier, balance owing now, merchant fee and net. Filter
    by name, team and what the payment was for. Opening it also reads a few merchant fees the processors had not posted yet."""
    try:
        s, e, label = payments_report.resolve_period(
            period, start, end, payments_report.today_local(), getattr(club, "diary_start_month", None) or 7)
        try:
            await online_pay.backfill_fees(db, club)
        except Exception:
            logger.exception("payments report: fee read-back failed")
            await db.rollback()
        out = await payments_report.build(db, club, start=s, end=e, q=q, team_id=team_id, card_only=card_only, category=category)
        out["categories"] = [{"key": k, "label": v} for k, v in payments_report.CATEGORIES.items()]
    except payments_report.ReportError as ex:
        raise HTTPException(status_code=422, detail=str(ex))
    out["period"] = {"key": period if period in payments_report.PERIODS else "this_month",
                     "start": s.isoformat(), "end": e.isoformat(), "label": label}
    return out


# ── Card deposits: what each Stripe or Square deposit was made of ──────────

@router.get("/deposits", dependencies=[_require])
async def deposits(
    period: str = "this_month",
    start: Optional[date] = None,
    end: Optional[date] = None,
    provider: Optional[str] = None,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """The club's Stripe and Square deposits arriving in a period, each with its card payments, fees, refunds and
    net, plus the card payments not yet paid out. Read only: the deposits are refreshed by POST /deposits/refresh
    and once a day."""
    try:
        s, e, label = payments_report.resolve_period(
            period, start, end, payments_report.today_local(), getattr(club, "diary_start_month", None) or 7)
    except payments_report.ReportError as ex:
        raise HTTPException(status_code=422, detail=str(ex))
    out = await merchant_payouts.deposits(db, club, start=s, end=e, provider=provider)
    out["awaiting"] = await merchant_payouts.awaiting(db, club)
    out["connections"] = await merchant_payouts.connection_state(db, club)
    out["period"] = {"key": period if period in payments_report.PERIODS else "this_month",
                     "start": s.isoformat(), "end": e.isoformat(), "label": label}
    return out


@router.post("/deposits/refresh", dependencies=[_require])
async def refresh_deposits(club: Organisation = Depends(get_current_club), db: AsyncSession = Depends(get_db)):
    """Read the club's deposits from Stripe and Square now. Limited so it cannot be hammered."""
    rate_limit.enforce(f"deposits-refresh:{club.id}", 3, 120)
    return {"result": await merchant_payouts.sync_club(db, club)}


@router.get("/deposits/{payout_id}", dependencies=[_require])
async def deposit_detail(payout_id: str, club: Organisation = Depends(get_current_club), db: AsyncSession = Depends(get_db)):
    """One deposit, line by line: each player payment it carried (who, what for, gross, fee, net), and anything
    else in it (a refund, a fee, a sale taken outside BetterCricket)."""
    try:
        return await merchant_payouts.deposit_detail(db, club, payout_id)
    except merchant_payouts.PayoutError as e:
        raise HTTPException(status_code=404, detail=str(e))


# ── Stripe ──────────────────────────────────────────────────────────────────

@router.post("/stripe/connect")
async def stripe_connect(current_user: User = Depends(require_cap(MANAGE_FEES)),
                         club: Organisation = Depends(get_current_club)):
    """Where to send the admin to log in to the club's OWN Stripe account and approve BetterCricket. Nothing is
    created under the platform's Stripe account: the account stays the club's. Stripe sends the browser back to
    the public callback (routers/public_stripe_connect), which keeps the account id."""
    try:
        url = stripe_connect_client.oauth_authorize_url(stripe_connect_client.sign_oauth_state(club.id, current_user.id))
    except stripe_connect_client.StripeNotConfigured:
        raise HTTPException(status_code=503, detail="Stripe login isn't set up on this platform yet. Ask BetterSports support.")
    return {"url": url}


@router.post("/stripe/refresh", dependencies=[_require])
async def stripe_refresh(club: Organisation = Depends(get_current_club), db: AsyncSession = Depends(get_db)):
    """Re-reads the account's onboarding state from Stripe: used on return from the hosted flow, ahead of
    the account.updated webhook."""
    if not club.stripe_connect_account_id:
        raise HTTPException(status_code=422, detail="Connect Stripe first")
    try:
        account = await stripe_connect_client.retrieve_account(club.stripe_connect_account_id)
    except stripe_connect_client.StripeNotConfigured as e:
        raise HTTPException(status_code=503, detail=str(e))
    except stripe_error.StripeError as e:
        raise _stripe_refusal(e, "reading the account")
    club.stripe_connect_details_submitted = bool(account.details_submitted)
    club.stripe_connect_charges_enabled = bool(account.charges_enabled)
    club.stripe_connect_payouts_enabled = bool(account.payouts_enabled)
    await db.commit()
    return await _full_status(db, club)


@router.post("/stripe/dashboard-link", dependencies=[_require])
async def stripe_dashboard_link(club: Organisation = Depends(get_current_club)):
    if not club.stripe_connect_account_id:
        raise HTTPException(status_code=422, detail="Connect Stripe first")
    try:
        return {"url": await stripe_connect_client.create_login_link(club.stripe_connect_account_id)}
    except stripe_connect_client.StripeNotConfigured as e:
        raise HTTPException(status_code=503, detail=str(e))
    except Exception:
        # A club's own (standard) Stripe account has no login link: it signs in at Stripe as it always does.
        return {"url": "https://dashboard.stripe.com/"}


@router.post("/stripe/disconnect", dependencies=[_require])
async def stripe_disconnect(club: Organisation = Depends(get_current_club), db: AsyncSession = Depends(get_db)):
    """Unlinks the account from this club and withdraws BetterCricket's access to it. The Stripe account is the
    club's own and is left exactly as it was."""
    if club.stripe_connect_account_id:
        try:
            await stripe_connect_client.oauth_deauthorize(club.stripe_connect_account_id)
        except Exception as e:
            logger.info("Stripe deauthorize skipped for %s: %s", club.id, e)  # not an OAuth link, or already revoked
    club.stripe_connect_account_id = None
    club.stripe_connect_details_submitted = False
    club.stripe_connect_charges_enabled = False
    club.stripe_connect_payouts_enabled = False
    await db.commit()
    return await _full_status(db, club)


# ── Square ──────────────────────────────────────────────────────────────────

@router.get("/square/connect-url")
async def square_connect_url(current_user: User = Depends(require_cap(MANAGE_FEES)),
                             club: Organisation = Depends(get_current_club)):
    if not settings.square_configured:
        raise HTTPException(status_code=400, detail="Square is not configured on this server")
    # `ret` sends the browser back to this screen (the shared callback otherwise returns to BetterMerch).
    return {"url": square_client.authorize_url(sign_square_state(club.id, current_user.id, ret="payments"))}


@router.get("/square/locations", dependencies=[_require])
async def square_locations(club: Organisation = Depends(get_current_club), db: AsyncSession = Depends(get_db)):
    conn = await square_sync.get_connection(db, club.id)
    if not conn or not conn.access_token:
        raise HTTPException(status_code=400, detail="Connect Square first")
    try:
        token = await square_sync.ensure_fresh_token(db, conn)
        locs = await square_client.list_locations(token)
    except square_client.SquareError as e:
        raise HTTPException(status_code=502, detail=str(e))
    return {"locations": [{"id": l.get("id"), "name": l.get("name"), "status": l.get("status")} for l in locs]}


class LocationIn(BaseModel):
    location_id: str
    location_name: Optional[str] = None


@router.post("/square/location", dependencies=[_require])
async def square_set_location(body: LocationIn, club: Organisation = Depends(get_current_club),
                              db: AsyncSession = Depends(get_db)):
    conn = await square_sync.get_connection(db, club.id)
    if not conn or not conn.access_token:
        raise HTTPException(status_code=400, detail="Connect Square first")
    conn.location_id = body.location_id
    conn.location_name = body.location_name
    await db.commit()
    return await _full_status(db, club)


@router.post("/square/disconnect", dependencies=[_require])
async def square_disconnect(club: Organisation = Depends(get_current_club), db: AsyncSession = Depends(get_db)):
    """Drops the Square connection. It is shared with the BetterMerch till mirror and the fee import, so
    those stop too; the screen says so before this is called."""
    conn = await square_sync.get_connection(db, club.id)
    if conn:
        if conn.access_token:
            try:
                await square_client.revoke_token(conn.access_token)
            except Exception:
                pass  # best effort; our stored copy goes either way
        await db.delete(conn)
        await db.commit()
    return await _full_status(db, club)
