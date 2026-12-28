"""Opt out the CURRENT contacts of a segment, on a club's behalf.

Asked for: the committee at a club asked never to be emailed by BetterCricket. Future committee members
may feel differently, so this is NOT a block on the club. It opts out the people who are there now, one
contact at a time, exactly as if each had clicked the unsubscribe link, and records who asked and why. A
contact added to the club later is a new contact and is subscribed as usual.

A segment is the set of contacts. Build it however suits (a named club, a state, hand-picked people), see
the preview, confirm. Only contacts who can be emailed today are touched, so applying it twice changes
nothing the second time.
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import CommsContact, CommsSegment, CommsSegmentMember, MarketingClub, MarketingClubContact
from app.services import comms_lists, comms_segments
from app.services.audit_log import log_activity
from app.services.marketing_org import org_is_outreach

SAMPLE = 8
MAX_REASON = 300


async def segment_contacts(db: AsyncSession, club, seg: CommsSegment) -> list[CommsContact]:
    """The contacts who can be emailed from this segment right now (it already excludes anyone opted out,
    bounced, suppressed or hidden, so this is exactly who the action would change)."""
    static = list((await db.execute(select(CommsSegmentMember.contact_id).where(
        CommsSegmentMember.segment_id == seg.id))).scalars().all())
    return await comms_segments.resolve_contacts(db, club, seg.definition or {}, static_ids=static,
                                                 _seen=frozenset({seg.id}))


async def preview(db: AsyncSession, club, seg: CommsSegment) -> dict:
    contacts = await segment_contacts(db, club, seg)
    club_ids = {c.marketing_club_id for c in contacts if c.marketing_club_id}
    names: dict = {}
    if club_ids:
        names = {i: n for i, n in (await db.execute(
            select(MarketingClub.id, MarketingClub.name).where(MarketingClub.id.in_(club_ids)))).all()}
    return {
        "contacts": len(contacts),
        "clubs": len(club_ids),
        "no_club": sum(1 for c in contacts if not c.marketing_club_id),
        "sample": [{"name": c.name, "email": c.email, "club": names.get(c.marketing_club_id)}
                   for c in sorted(contacts, key=lambda c: ((names.get(c.marketing_club_id) or "~").lower(), c.email))[:SAMPLE]],
    }


async def apply(db: AsyncSession, club, seg: CommsSegment, user, reason: str, expected: int) -> dict:
    """Opt the segment's current contacts out. ``expected`` is the count the person saw in the preview: if the
    segment has changed since, nothing is done (a stale preview must never opt out a different set)."""
    contacts = await segment_contacts(db, club, seg)
    if len(contacts) != expected:
        return {"stale": True, "contacts": len(contacts)}
    now = datetime.now(timezone.utc)
    who = (getattr(user, "display_name", None) or getattr(user, "username", None) or getattr(user, "email", None) or "an admin").strip()
    for c in contacts:
        c.subscribed = False
        c.unsubscribed_at = now
        c.unsubscribe_reason = reason
        c.unsubscribed_by = who
        c.updated_at = now
    emails = sorted({(c.email or "").lower() for c in contacts if c.email})
    mirrored = 0
    if org_is_outreach(club):
        # The Directory is where the opt-out must live for good, so a re-crawl or a re-export never brings
        # the person back subscribed. Same mirror the unsubscribe link makes, by address.
        for i in range(0, len(emails), 1000):
            res = await db.execute(
                update(MarketingClubContact)
                .where(func.lower(MarketingClubContact.email).in_(emails[i:i + 1000]),
                       MarketingClubContact.subscribed.is_(True))
                .values(subscribed=False, unsubscribed_at=now, updated_at=func.now()))
            mirrored += res.rowcount or 0
    await comms_lists.auto_remove_from_all_lists(db, contact_ids=[c.id for c in contacts])
    club_ids = {c.marketing_club_id for c in contacts if c.marketing_club_id}
    await log_activity(
        db, org_id=club.id, user_id=getattr(user, "id", None), action="comms.contacts_opted_out",
        target_type="comms_segment", target_id=str(seg.id),
        details={"segment": seg.name, "reason": reason, "contacts": len(contacts), "clubs": len(club_ids),
                 "directory_contacts_updated": mirrored,
                 # Enough to put every one back, one at a time, from the contact's own Subscribed switch.
                 "contact_ids": [str(c.id) for c in contacts][:5000]})
    await db.commit()
    return {"stale": False, "contacts": len(contacts), "clubs": len(club_ids), "directory_contacts_updated": mirrored}
