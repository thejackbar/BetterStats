"""Stripe Connect webhook (unauthenticated) — account onboarding status +
completed member fee payments for CLUB-connected Stripe accounts.

A SEPARATE endpoint from /public/stripe/webhook (BetterCricket's own platform
billing) — register this URL in the Stripe dashboard under Connect →
Webhooks (not the regular Webhooks page), signed with its own endpoint
secret (STRIPE_CONNECT_WEBHOOK_SECRET). Deploy at
https://betterat.cricket/api/public/stripe-connect/webhook (nginx strips
/api, so it resolves at /public/stripe-connect/webhook here).

Trust comes from Stripe's own request signature, verified locally — same
"verify the signature, not a login" posture as /public/stripe/webhook and
routers/public_ses.py.
"""
from __future__ import annotations

import logging
import uuid
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from stripe import error as stripe_error

from app.config.settings import settings
from app.models.db import Organisation, get_db
from app.services import stripe_connect_billing, stripe_connect_client

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/public/stripe-connect", tags=["public-stripe-connect"])

_HANDLERS = {
    "account.updated": stripe_connect_billing.handle_account_updated,
    "checkout.session.completed": stripe_connect_billing.handle_checkout_completed,
}


@router.post("/webhook")
async def stripe_connect_webhook(request: Request, db: AsyncSession = Depends(get_db)):
    payload = await request.body()
    sig_header = request.headers.get("stripe-signature")
    if not sig_header:
        raise HTTPException(status_code=400, detail="missing Stripe-Signature header")

    try:
        event = stripe_connect_client.construct_connect_webhook_event(payload, sig_header)
    except stripe_connect_client.StripeNotConfigured:
        raise HTTPException(status_code=503, detail="Stripe Connect webhook not configured")
    except stripe_error.SignatureVerificationError:
        raise HTTPException(status_code=400, detail="invalid Stripe signature")

    handler = _HANDLERS.get(event["type"])
    if handler is None:
        return JSONResponse({"status": "ignored", "type": event["type"]})

    # Connect events carry the connected account id at the top level (not
    # inside data.object) — every handler needs it to resolve which club the
    # event belongs to.
    account_id = event.get("account")
    if not account_id:
        return JSONResponse({"status": "ignored", "type": event["type"], "reason": "no account"})

    try:
        await handler(db, event["data"]["object"], account_id)
    except Exception:
        logger.exception("Stripe Connect webhook handler failed for event %s (%s)", event.get("id"), event["type"])
        raise HTTPException(status_code=500, detail="webhook handler error")

    return JSONResponse({"status": "ok", "type": event["type"]})


# ── A club linking its OWN Stripe account (BetterAdmin > Card payments) ─────────────────────────────

def _oauth_back(error: str | None = None) -> RedirectResponse:
    base = settings.public_base_url.rstrip("/")
    path = "/admin/clubhouse/payments"
    if error:
        return RedirectResponse(url=f"{base}{path}?stripe_error={quote(error)}", status_code=302)
    return RedirectResponse(url=f"{base}{path}?stripe=return", status_code=302)


@router.get("/oauth/callback")
async def stripe_oauth_callback(code: str | None = None, state: str | None = None, error: str | None = None,
                                error_description: str | None = None, db: AsyncSession = Depends(get_db)):
    """Stripe sends the club's browser back here after it logged in and approved. The signed state names the
    club (and expires), so no session is needed. We keep the account id and read its state; the money then
    goes straight to the club's own Stripe account. Public, like the Square callback."""
    if error == "access_denied":
        # The admin pressed Return at Stripe, or declined. Stripe's own wording ("The user denied your request")
        # reads like a refusal by Stripe, so say what actually happened.
        return _oauth_back("The user cancelled the Stripe Connect process.")
    if error or not code or not state:
        return _oauth_back(error_description or "Stripe did not link the account.")
    try:
        org_id, _ = stripe_connect_client.read_oauth_state(state)
        org = await db.get(Organisation, uuid.UUID(org_id))
    except (ValueError, TypeError):
        return _oauth_back("That link has expired. Start again from Card payments.")
    if org is None:
        return _oauth_back("That link has expired. Start again from Card payments.")
    try:
        account_id = await stripe_connect_client.oauth_exchange(code)
        account = await stripe_connect_client.retrieve_account(account_id)
    except stripe_error.StripeError as e:
        logger.warning("Stripe OAuth refused for %s: %s", org_id, e)
        return _oauth_back(getattr(e, "user_message", None) or str(e) or "Stripe did not link the account.")
    except Exception:
        logger.exception("Stripe OAuth failed for %s", org_id)
        return _oauth_back("Stripe did not link the account. Try again.")
    taken = (await db.execute(select(Organisation.id).where(
        Organisation.stripe_connect_account_id == account_id, Organisation.id != org.id))).first()
    if taken is not None:
        return _oauth_back("That Stripe account is already linked to another club.")
    org.stripe_connect_account_id = account_id
    org.stripe_connect_details_submitted = bool(account.details_submitted)
    org.stripe_connect_charges_enabled = bool(account.charges_enabled)
    org.stripe_connect_payouts_enabled = bool(account.payouts_enabled)
    await db.commit()
    return _oauth_back()
