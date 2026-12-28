"""A person who unsubscribed from BetterCricket marketing, then registers for a trial with the same address.

Registration is never blocked and the account and security emails (sign-in code, password reset, invites) never consult
the marketing flag. What this module decides is only what happens to the MARKETING flag, and it is the person's choice:

  * After the emailed code is verified (so only the owner of the mailbox ever learns the address was unsubscribed),
    the wizard shows one optional, unticked line: do they want trial tips and BetterCricket news again?
  * Ticked: the address is subscribed again. The contact, the Directory copy and the audit log all say so.
  * Unticked (or not answered): they stay unsubscribed and the contact is tagged ``trial_service_only``. A Service
    campaign whose entry segment is "Has tag is trial_service_only" plus the trial rules then picks that person ONLY,
    while colleagues at the club who are still subscribed go through the Marketing campaign as usual.

Only an address that could be written to is offered the choice. A complaint, an exclusion, a hard bounce or the global
suppression list is not something a tick can undo, so nothing is shown and nothing changes for those.
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import exists, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import CommsContact, EmailSuppression, MarketingClubContact
from app.services.audit_log import log_activity
from app.services.marketing_org import get_outreach_org

SERVICE_ONLY_TAG = "trial_service_only"
SOURCE = "trial_registration"


async def _unsubscribed_contacts(db: AsyncSession, org, email: str) -> list[CommsContact]:
    """The outreach org's contacts at this address that are unsubscribed from marketing and could otherwise be emailed."""
    email = (email or "").strip().lower()
    if not email or org is None:
        return []
    return list((await db.execute(select(CommsContact).where(
        CommsContact.organisation_id == org.id,
        func.lower(CommsContact.email) == email,
        CommsContact.subscribed.is_(False),
        CommsContact.bounced.is_(False), CommsContact.complained.is_(False), CommsContact.excluded.is_(False),
        ~exists().where(func.lower(EmailSuppression.email) == email),
    ))).scalars().all())


async def is_marketing_unsubscribed(db: AsyncSession, email: str) -> bool:
    """True when the opt-in line should be shown for this address. Call only after the address is verified."""
    org = await get_outreach_org(db)
    return bool(await _unsubscribed_contacts(db, org, email))


async def apply_choice(db: AsyncSession, email: str, opt_in: bool | None, *, org_id=None) -> dict:
    """Record the registrant's answer. Does not commit: it rides in the registration's own transaction.

    Returns ``{"matched": n, "resubscribed": bool, "tagged": bool}``."""
    org = await get_outreach_org(db)
    contacts = await _unsubscribed_contacts(db, org, email)
    if not contacts:
        return {"matched": 0, "resubscribed": False, "tagged": False}
    now = datetime.now(timezone.utc)
    addr = (email or "").strip().lower()
    if opt_in:
        for c in contacts:
            c.subscribed = True
            c.unsubscribed_at = None
            c.unsubscribe_reason = None
            c.unsubscribed_by = None
            c.tags = [t for t in (c.tags or []) if t != SERVICE_ONLY_TAG]
            c.updated_at = now
        await db.execute(
            update(MarketingClubContact)
            .where(func.lower(MarketingClubContact.email) == addr, MarketingClubContact.subscribed.is_(False))
            .values(subscribed=True, unsubscribed_at=None, updated_at=func.now()))
        await log_activity(
            db, org_id=org.id, user_id=None, action="comms.contact_resubscribed", target_type="comms_contact",
            target_id=str(contacts[0].id),
            details={"source": SOURCE, "at": now.isoformat(), "email": addr, "club_org_id": str(org_id) if org_id else None,
                     "contact_ids": [str(c.id) for c in contacts]})
        return {"matched": len(contacts), "resubscribed": True, "tagged": False}
    for c in contacts:
        tags = list(c.tags or [])
        if SERVICE_ONLY_TAG not in tags:
            tags.append(SERVICE_ONLY_TAG)
            c.tags = tags
            c.updated_at = now
    await log_activity(
        db, org_id=org.id, user_id=None, action="comms.contact_service_only", target_type="comms_contact",
        target_id=str(contacts[0].id),
        details={"source": SOURCE, "at": now.isoformat(), "email": addr, "tag": SERVICE_ONLY_TAG,
                 "club_org_id": str(org_id) if org_id else None, "contact_ids": [str(c.id) for c in contacts]})
    return {"matched": len(contacts), "resubscribed": False, "tagged": True}
