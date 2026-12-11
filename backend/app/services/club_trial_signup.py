"""The person who signed a club up for its trial, as two email merge variables.

``{{trial_signup_name}}``   their first and last name
``{{trial_signup_email}}``  their email address

They describe the CLUB (who registered it), not the person being emailed, so a campaign step that goes to
every contact at the club still names the one person who started the trial. ``{{name}}`` and ``{{email}}``
stay the recipient's own.

Who that is, in order (the same order the CRM uses to seed a deal's contact):

1. The registering admin on the club's directory row: the ``marketing_club_contacts`` row with
   ``source = 'self_serve_trial'``. It carries the name and email typed into the sign-up form.
2. The club's Primary Club Admin account. A club a super admin set up from All Clubs has no sign-up form, so
   the person who runs it is the Primary Club Admin.
3. The longest-standing Club Admin account, when nobody is flagged primary.

Nothing is guessed: a club with none of these, or one with no BetterCricket account, resolves both to blank, and
the name is blank when the account has none (the email still prints). A super admin can set either per contact on
the contact's record (they are in ``comms.EDITABLE_MERGE_KEYS``), which wins over what is derived here; blank
reverts to it.
"""
from __future__ import annotations

from typing import Iterable, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import ClubMembership, MarketingClub, MarketingClubContact, User

VAR_KEYS = ("trial_signup_name", "trial_signup_email")
BLANK_VARS = {k: "" for k in VAR_KEYS}


def _full_name(first: Optional[str], last: Optional[str], display: Optional[str]) -> str:
    """First and last name when the account has them, else its display name, else blank."""
    both = " ".join(p for p in ((first or "").strip(), (last or "").strip()) if p)
    return both or (display or "").strip()


async def vars_by_club_ids(session: AsyncSession, club_ids: Iterable) -> dict:
    """``{marketing_club.id: {trial_signup_name, trial_signup_email}}`` for a batch, in two reads.
    Every id gets an entry, so a template never goes out with a raw token in it."""
    ids = [i for i in dict.fromkeys(club_ids or ()) if i]
    out = {i: dict(BLANK_VARS) for i in ids}
    if not ids:
        return out

    # 1. The registering admin typed into the self-serve form.
    reg = (await session.execute(
        select(MarketingClubContact.marketing_club_id, MarketingClubContact.full_name, MarketingClubContact.email)
        .where(MarketingClubContact.marketing_club_id.in_(ids), MarketingClubContact.source == "self_serve_trial")
        .order_by((MarketingClubContact.email.isnot(None)).desc(), MarketingClubContact.created_at.asc())
    )).all()
    done: set = set()
    for cid, full_name, email in reg:
        if cid in done or not ((email or "").strip() or (full_name or "").strip()):
            continue
        done.add(cid)
        out[cid] = {"trial_signup_name": (full_name or "").strip(), "trial_signup_email": (email or "").strip()}

    # 2 and 3. The club's own admin accounts: the primary one first, then the longest-standing.
    rest = [i for i in ids if i not in done]
    if rest:
        rows = (await session.execute(
            select(MarketingClub.id, User.first_name, User.last_name, User.display_name, User.email)
            .join(ClubMembership, ClubMembership.club_id == MarketingClub.existing_org_id)
            .join(User, User.id == ClubMembership.user_id)
            .where(MarketingClub.id.in_(rest), ClubMembership.role == "club_admin")
            .order_by(ClubMembership.is_primary_admin.desc(), ClubMembership.created_at.asc())
        )).all()
        for cid, first, last, display, email in rows:
            if cid in done:
                continue
            done.add(cid)
            out[cid] = {"trial_signup_name": _full_name(first, last, display), "trial_signup_email": (email or "").strip()}
    return out


async def vars_for_marketing_club(session: AsyncSession, club) -> dict:
    if club is None or getattr(club, "id", None) is None:
        return dict(BLANK_VARS)
    return (await vars_by_club_ids(session, [club.id])).get(club.id, dict(BLANK_VARS))
