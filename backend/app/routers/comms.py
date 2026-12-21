"""BetterComms — bulk email to a club's member database (part of BetterAdmin).

A Mailchimp-style send tool, scoped to the caller's club (``get_current_club``)
and gated by the ``MANAGE_COMMS`` capability + the ``comms`` module entitlement
(applied where the router is mounted in main.py).

Three surfaces:
  * **Contacts** — the club's audience. Built from players / fee members (reuse
    existing emails), CSV/paste import, or manual entry. Deduped per club by
    email; ``subscribed`` is the suppression gate.
  * **Campaigns** — compose → preview → test → send. The send runs as a
    detached background task (network kept out of the DB session, like sync),
    writing a per-recipient delivery row for the history view.
  * **Settings** — sender name / reply-to / the Spam Act footer.

Compliance (Spam Act 2003) is baked in, not optional: every send appends a
sender-identification footer + a working one-click unsubscribe link that needs
no login, and every send skips unsubscribed / bounced contacts.
"""
from __future__ import annotations

import asyncio
import csv
import html as html_lib
import io
import logging
import re
import uuid
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from typing import List, Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Response
from jose import jwt
from pydantic import BaseModel
from sqlalchemy import select, func, or_, text, update, exists, distinct, case
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.natural_order import natural_key
from app.auth.capabilities import require_cap, MANAGE_COMMS
from app.auth.modules import MODULE_COMMS, STATUS_TRIAL
from app.config.settings import settings
from sqlalchemy.orm import selectinload

from app.models.db import (
    User, Organisation, Player, ClubMembership, Team,
    CommsContact, CommsCampaign, CommsRecipient, CommsSegment, CommsSegmentMember, CommsTemplate,
    CommsList, CommsListMember, EmailSuppression, EmailEvent, CommsLimitRequest,
    MarketingClub, MarketingClubContact,
    async_session_maker, get_db,
)
from app.routers.auth import get_current_user, get_current_club, require_super_admin
from app.services.marketing_org import get_outreach_org, org_is_outreach
from app.services import comms_optout
from app.services import email_suppression as suppress
from app.services import comms_segments
from app.services import club_page_images, club_teaser_images, club_trial_signup, club_trial_window
from app.services import comms_contacts
from app.services import comms_lists
from app.services import directory
from app.services import comms_limits
from app.services import club_requests
from app.services import ses_tenants
from app.services import crm as crm_service
from app.services.club_directory import CA_EMAIL_DOMAINS, club_visit_stats
from app.services import name_format
from app.services.send_rate_limiter import send_limiter
from app.services.email_service import EmailMessage, get_email_provider, provider_status, email_is_live

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/club-admin/comms", tags=["club-admin-comms"])

_require = Depends(require_cap(MANAGE_COMMS))

# Hold detached send tasks so they aren't garbage-collected mid-flight (same
# pattern as the hard-refresh / dossier builders).
_SEND_TASKS: set[asyncio.Task] = set()

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
UNSUB_TYP = "comms_unsub"


# ─── helpers ─────────────────────────────────────────────────────────────────

def _norm_email(raw: Optional[str]) -> Optional[str]:
    e = (raw or "").strip().lower()
    return e if _EMAIL_RE.match(e) else None


def _first_name(name: Optional[str], email: Optional[str]) -> str:
    # A club stores players surname-first ("Barendse, Elton"), so derive the given
    # name format-aware (the part after the comma) rather than the first token.
    fn = name_format.first_name(name)
    if fn:
        return fn
    # Fall back to the email local-part ONLY when an email is supplied. Passing
    # email="" (or None) disables the fallback, so the greeting resolves blank —
    # what BetterCricket outreach wants for a directory contact that has only an
    # email and no officer name (better a blank than greeting them "Syasirsibtain").
    if email:
        return (email.split("@", 1)[0] or "there").replace(".", " ").split()[0].title()
    return ""


def _dir_fields(c: CommsContact, mc: "Optional[MarketingClub]") -> dict:
    """The five Clubs Directory fields resolved for one contact: a per-contact
    merge_vars override wins, then the linked directory club. Blank for an ordinary
    (non-directory) contact. Used so the Lists editor can search and filter on
    club / association / country / utm_code / state / website."""
    mv = _marketing_vars(mc)
    ov = c.merge_vars or {}

    def pick(key):
        v = ov.get(key)
        if v is not None and str(v).strip() != "":
            return str(v).strip()
        return mv.get(key, "") or ""

    return {k: pick(k) for k in ("club", "association", "country", "utm_code", "state", "website")}


async def _mc_map(db: AsyncSession, contacts) -> dict:
    """Batch-load the MarketingClub for a set of contacts, keyed by id."""
    ids = {c.marketing_club_id for c in contacts if c.marketing_club_id}
    if not ids:
        return {}
    rows = (await db.execute(select(MarketingClub).where(MarketingClub.id.in_(ids)))).scalars().all()
    return {m.id: m for m in rows}


def _email_on_ca_domain(email: Optional[str]) -> bool:
    """True if the address is on a Cricket Australia / state-body domain — the same
    rule the Clubs Directory 'cricket_au' filter uses (host or a subdomain)."""
    e = (email or "").strip().lower()
    at = e.rfind("@")
    if at < 0:
        return False
    host = e[at + 1:]
    return any(host == d or host.endswith("." + d) for d in CA_EMAIL_DOMAINS)


_REP_RE = re.compile(r"\b(rep|represent)", re.I)


def _dir_flags(club_name: str, email: Optional[str], mc: "Optional[MarketingClub]") -> dict:
    """The Clubs Directory categorical filters resolved for one contact, mirroring
    services/club_directory._filter_conditions so the BetterComms Lists/Contacts
    include/exclude chips match the directory exactly."""
    name = (club_name or "").lower()
    ca = _email_on_ca_domain(email) or (mc is not None and _email_on_ca_domain(getattr(mc, "contact_email", None)))
    return {
        "is_junior": "junior" in name,
        "is_carnival": "carnival" in name,
        "is_school": "school" in name,
        "is_rep": bool(_REP_RE.search(club_name or "")),
        "is_cricket_au": bool(ca),
        # The directory 'already-emailed' state: the linked club has an outreach send.
        "emailed": bool(mc is not None and getattr(mc, "emailed_at", None)),
    }


def _contact_out(c: CommsContact, mc: "Optional[MarketingClub]" = None,
                 suppressed: bool = False, visit_stats: "Optional[dict]" = None) -> dict:
    complained = bool(getattr(c, "complained", False))
    dir_fields = _dir_fields(c, mc)
    # Only meaningful for a directory-linked contact (marketing_club_id set —
    # i.e. the marketing-outreach org context; null for an ordinary club's own
    # members). engagement_score/_tier read straight off the cached column
    # (see MarketingClub.engagement_score); views/visitors come from the
    # caller's batched club_visit_stats() lookup, keyed by club id.
    vs = (visit_stats or {}).get(str(mc.id)) if mc is not None else None
    return {
        "id": str(c.id),
        "email": c.email,
        "name": c.name,
        "source": c.source,
        "subscribed": c.subscribed,
        "bounced": c.bounced,
        # When the address unsubscribed / hard-bounced (nullable — we don't always
        # have the moment). Powers the "Unsubscribed on …" / "Bounced on …" hover.
        "unsubscribed_at": c.unsubscribed_at.isoformat() if c.unsubscribed_at else None,
        "unsubscribe_reason": c.unsubscribe_reason,
        "unsubscribed_by": c.unsubscribed_by,
        "bounced_at": c.bounced_at.isoformat() if c.bounced_at else None,
        "complained": complained,
        "excluded": c.excluded,
        # True if the address can't receive a send: bounced / complaint / admin
        # exclusion, or on the global suppression list (passed in by the caller).
        "suppressed": bool(c.bounced or complained or c.excluded or suppressed),
        "player_id": str(c.player_id) if c.player_id else None,
        # The committee role the Clubs Directory last knew this person by
        # (migration 295). Blank for an ordinary club's own members. Kept after
        # the directory prunes a departed officer, so a list built on it still
        # reads "Secretary" for the person who was one when we last heard.
        "role": (c.role or "") if hasattr(c, "role") else "",
        # The stored {{first_name}} override (what Set First Name writes). Surfaced
        # so a nameless contact can still read as its set first name in the list.
        "first_name": str((c.merge_vars or {}).get("first_name") or "").strip(),
        **dir_fields,
        **_dir_flags(dir_fields.get("club", ""), c.email, mc),
        "marketing_club_id": str(mc.id) if mc is not None else None,
        "club_engagement_score": mc.engagement_score if mc is not None else None,
        "club_engagement_tier": mc.engagement_tier if mc is not None else None,
        "club_views": (vs or {}).get("views"),
        "club_visitors": (vs or {}).get("visitors"),
    }


_VAR_TOKEN_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_]+)\s*\}\}")
_UTM_LABELS = {"utm_source": "Source", "utm_medium": "Medium", "utm_campaign": "Campaign"}


def campaign_warnings(subject: str, body_html: str, utm: dict) -> list[str]:
    """Consistency checks between a template's {{variables}} and the email's UTM
    section. Org-independent (uses the full known-variable set) so it can run on a
    stored campaign for the list as well as live in the editor.

    (a) any {{var}} that isn't a known merge variable won't be replaced; and
    (b) if the template substitutes {{utm_source|medium|campaign}} but the matching
        UTM-section value is blank, the link gets an empty tag.
    """
    known = {v["name"] for v in MERGE_VARIABLES} | {"club_name"}
    used = set(_VAR_TOKEN_RE.findall(f"{subject or ''} {body_html or ''}"))
    warnings = [f"Unknown variable {{{{{v}}}}} — it won't be replaced." for v in sorted(used - known)]
    u = utm or {}
    for key, label in _UTM_LABELS.items():
        if key in used and not str(u.get(key) or "").strip():
            warnings.append(f"Template uses {{{{{key}}}}} but no {label} is set in UTM link tracking.")
    return warnings


def _campaign_out(c: CommsCampaign, engagement: "Optional[dict]" = None,
                  club_stats: "Optional[dict]" = None) -> dict:
    return {
        "id": str(c.id),
        "subject": c.subject,
        "name": getattr(c, "name", None),
        "description": getattr(c, "description", None),
        "preheader": c.preheader,
        "body_html": c.body_html,
        "audience": c.audience or {},
        "utm": c.utm or {},
        "template_id": str(c.template_id) if c.template_id else None,
        "warnings": campaign_warnings(c.subject, c.body_html, c.utm or {}),
        "status": c.status,
        "stats": c.stats or {},
        "error": c.error,
        "sent_at": c.sent_at.isoformat() if c.sent_at else None,
        "created_at": c.created_at.isoformat() if c.created_at else None,
        # Per-campaign deliverability (sent / bounced / unsub+complaint), when the
        # caller has computed it (both the list and single-campaign endpoints do).
        "engagement": engagement,
        # How many distinct directory clubs are behind this campaign's recipients
        # and its delivered recipients — beside the person counts on the summary
        # tiles. Only the single-campaign endpoint computes it; blank for a
        # club's own send (no directory clubs), so the tile draws no club line.
        "club_stats": club_stats,
    }


def _from_address(org: Organisation) -> str:
    """The From address for a send. SES puts the per-club local-part on the
    verified per-silo domain (clubs vs BetterCricket marketing), so no per-club
    AWS setup is needed; other providers keep the configured platform address."""
    if (settings.email_provider or "").strip().lower() == "ses":
        domain = settings.ses_marketing_domain if org_is_outreach(org) else settings.ses_club_domain
        # A configured local-part wins; otherwise fall back to the slug. Sanitised
        # to the chars valid before an @ (SES rejects the send otherwise).
        raw = getattr(org, "comms_from_local", None) or org.slug or "club"
        local = re.sub(r"[^a-z0-9._-]", "", str(raw).lower()) or "club"
        if domain:
            return f"{local}@{domain}"
    return settings.email_from_address


def _sender(org: Organisation) -> tuple[str, str, Optional[str], str]:
    """(from_name, from_email, reply_to, footer) for a club, with fallbacks."""
    from_name = (org.comms_from_name or org.name or settings.email_from_name).strip()
    from_email = _from_address(org)
    reply_to = (org.comms_reply_to or org.contact_email or settings.email_reply_to or "").strip() or None
    footer = (org.comms_sender_footer or org.name or "").strip()
    return from_name, from_email, reply_to, footer


def _unsub_token(org_id, cid, campaign_id=None) -> str:
    payload = {"org": str(org_id), "cid": str(cid), "typ": UNSUB_TYP}
    if campaign_id is not None:
        payload["cam"] = str(campaign_id)   # so an unsubscribe attributes to its campaign
    return jwt.encode(payload, settings.secret_key, algorithm=settings.algorithm)


def _unsub_url(token: str) -> str:
    # nginx strips /api → backend route /public/comms/unsubscribe/{token}
    return f"{settings.public_base_url.rstrip('/')}/api/public/comms/unsubscribe/{token}"


_OPTIONAL_BLOCK_RE = re.compile(r"<!--\s*if:([a-zA-Z0-9_]+)\s*-->(.*?)<!--\s*/if\s*-->", re.S)


def _merge(text: str, ctx: dict) -> str:
    """Replace every ``{{key}}`` token with its value from ``ctx``. Any amount
    of whitespace either side of the key is tolerated (``{{ key }}``,
    ``{{  key  }}``) — a plain single-space-only .replace() used to leave a
    stray-padded token untouched, silently passing it through to the sent
    email."""
    out = text or ""
    # Optional blocks: ``<!--if:key-->...<!--/if-->`` stays only when ``key`` has a
    # value, and is dropped whole (markup, copy and picture) when it is blank. This
    # is how a welcome email shows the club's home-page picture when one has been
    # drawn and goes out without that section when it has not. A key the context
    # does not know is treated as blank, so the section can never leak.
    out = _OPTIONAL_BLOCK_RE.sub(
        lambda m: m.group(2) if str(ctx.get(m.group(1)) or "").strip() else "", out)
    for k, v in ctx.items():
        out = re.sub(r"\{\{\s*" + re.escape(k) + r"\s*\}\}", str(v), out)
    return out


def _body_to_html(body: str) -> str:
    """The compose box may hold plain text or simple HTML. If there's no markup,
    escape it and turn line breaks into <br> so paragraphs survive."""
    b = body or ""
    if "<" in b and ">" in b:
        return b  # author supplied HTML
    return html_lib.escape(b).replace("\n", "<br>\n")


def _html_to_text(html: str) -> str:
    t = re.sub(r"<br\s*/?>", "\n", html or "", flags=re.I)
    t = re.sub(r"</p>", "\n\n", t, flags=re.I)
    t = re.sub(r"<[^>]+>", "", t)
    return html_lib.unescape(t).strip()


_UTM_KEYS = ("utm_source", "utm_medium", "utm_campaign", "utm_content", "utm_term")
_HREF_RE = re.compile(r'(href=["\'])([^"\']+)(["\'])', re.I)


def _is_full_doc(html: str) -> bool:
    """A pasted/imported template is a full HTML document; the compose box is a
    fragment. Full docs render as-is (no double club shell)."""
    low = (html or "").lower()
    return "<html" in low or "<body" in low


def _apply_utm(html: str, utm: dict, utm_code: Optional[str] = None) -> str:
    """Append the campaign's UTM tags to every outbound http(s) link, leaving the
    unsubscribe link, mailto/tel and anchors alone. Only the BetterCricket
    marketing-outreach org uses this (see _render_parts).

    When ``utm_code`` is given (the recipient club's per-club code) it is added as
    ``utm_id`` so a later anonymous site visit from this link can be tied back to
    the club — that's what powers the "visited the pricing page" segment AND the
    engagement score. utm_id is appended independently of the campaign's own
    utm_source/medium/campaign params (which ARE skipped on a link an operator
    already hand-tagged, to avoid duplicating those): the two serve different
    purposes, so a template that hand-places {{utm_source}}={{utm_code}} in its own
    link (a documented merge-var pattern) must not silently lose per-club
    attribution just because utm_source was already present. Confirmed missing:
    a club whose campaign link only carried utm_source scored zero engagement
    despite 54 real visitors, because the old skip condition ("already has
    utm_source=") suppressed utm_id too."""
    params = [(k, str(v).strip()) for k in _UTM_KEYS if (v := (utm or {}).get(k)) and str(v).strip()]
    code = str(utm_code or "").strip()
    if not params and not code:
        return html

    def repl(m):
        url = m.group(2)
        low = url.lower()
        if not low.startswith(("http://", "https://")) or "/public/comms/unsubscribe/" in low:
            return m.group(0)
        # Each UTM key is added independently, skipped only if THAT key is
        # already on the link — not gated behind utm_source alone. A template
        # that hand-places {{utm_source}}={{utm_code}} (the documented
        # per-club merge-var pattern) used to suppress utm_campaign/medium/
        # content too, since the old check ("skip the whole campaign_qs block
        # if utm_source= is already present") couldn't tell "already has ITS
        # OWN utm_source" apart from "already has every campaign param". That
        # silently dropped utm_campaign on exactly the links utm_id-per-club
        # attribution most needs it on — a visit tagged with a club's utm_code
        # then couldn't be traced back to which campaign sent it.
        parts = [f"{k}={quote(v, safe='')}" for k, v in params if f"{k}=" not in low]
        if code and "utm_id=" not in low:
            parts.append(f"utm_id={quote(code, safe='')}")
        if not parts:
            return m.group(0)
        sep = "&" if "?" in url else "?"
        return f"{m.group(1)}{url}{sep}{'&'.join(parts)}{m.group(3)}"

    return _HREF_RE.sub(repl, html)


def _unsub_sentence_html(club_name: str, unsub_url: str, marketing: bool) -> str:
    """The mandatory unsubscribe sentence with the word 'unsubscribe' as the link.
    Marketing (BetterCricket Clubs Directory) and a club's own member email get
    different wording."""
    club = html_lib.escape(club_name or "your club")
    link = (f'<a href="{unsub_url}" style="color:#6b7280;text-decoration:underline;">'
            'unsubscribe</a>')
    if marketing:
        return (f"You are receiving this email because you are listed as a committee "
                f"member or club officer for {club}. If you no longer wish to receive "
                f"emails from BetterCricket, you can {link} at any time.")
    return (f"You are receiving this email because you are a member or associate of "
            f"{club}. If you no longer wish to receive emails from {club}, you can "
            f"{link} at any time.")


def _unsub_sentence_text(club_name: str, unsub_url: str, marketing: bool) -> str:
    club = club_name or "your club"
    if marketing:
        return (f"You are receiving this email because you are listed as a committee "
                f"member or club officer for {club}. If you no longer wish to receive "
                f"emails from BetterCricket, you can unsubscribe at any time: {unsub_url}")
    return (f"You are receiving this email because you are a member or associate of {club}. "
            f"If you no longer wish to receive emails from {club}, you can unsubscribe at "
            f"any time: {unsub_url}")


_FOOTER_FONT_STACK = "-apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif"


def _footer_block(footer: str, unsub_url: str, club_name: str, marketing: bool) -> str:
    """The mandatory sender-id + unsubscribe footer, injected into a full-HTML
    template before </body>. Sets an explicit sans-serif stack rather than
    relying on inheritance: _inject_footer appends this block right before
    </body> as a SIBLING of the template's own content table, not a
    descendant of it, so `font-family:inherit` (the old approach) only ever
    reached the <body> tag itself — and most full-HTML templates set a
    font-family on their content table, not on <body>, leaving the footer to
    fall back to the email client's default serif font. The unsubscribe link
    can never be removed by the author (Spam Act 2003)."""
    safe_footer = html_lib.escape(footer).replace("\n", "<br>") if footer else ""
    # A blank line between the sender-id block and the unsubscribe sentence.
    prefix = f"{safe_footer}<br><br>" if safe_footer else ""
    sentence = _unsub_sentence_html(club_name, unsub_url, marketing)
    return (
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        'style="margin-top:8px;"><tr><td align="center" '
        'style="padding:14px 28px;border-top:1px solid #e5e7eb;color:#6b7280;'
        f'font-size:12px;line-height:1.5;font-family:{_FOOTER_FONT_STACK};text-align:center;">'
        f'{prefix}{sentence}</td></tr></table>'
    )


def _inject_footer(full_html: str, footer: str, unsub_url: str, club_name: str, marketing: bool) -> str:
    block = _footer_block(footer, unsub_url, club_name, marketing)
    if re.search(r"</body>", full_html, flags=re.I):
        return re.sub(r"</body>", block + "</body>", full_html, count=1, flags=re.I)
    return full_html + block


def _email_logo_src(org: Organisation) -> str | None:
    """Absolute, email-safe logo URL for the banner, or ``None`` when there's no logo.

    Two things stop a stored logo from rendering in a recipient's inbox, and this
    fixes both:
    - It's stored as a site-relative path (``/api/images/organisations/…``); a mail
      client has no page origin to resolve that against, so we make it absolute
      against the public base URL.
    - The stored bytes may be WebP, which many mail clients (Outlook, some Gmail
      proxies) won't render; ``?format=png`` asks the image endpoint to transcode.
    Already-absolute ``http(s)://`` logo URLs are left as-is."""
    u = (org.logo_url or "").strip()
    if not u:
        return None
    if u.startswith("http://") or u.startswith("https://"):
        return u
    abs_url = f"{settings.public_base_url.rstrip('/')}/{u.lstrip('/')}"
    return f"{abs_url}{'&' if '?' in abs_url else '?'}format=png"


def _wrap_html(org: Organisation, inner: str, footer: str, unsub_url: str, club_name: str) -> str:
    accent = org.accent_color or "#243352"
    name = html_lib.escape(org.name or "Our Club")
    logo_src = _email_logo_src(org)
    logo = (
        f'<img src="{html_lib.escape(logo_src)}" alt="" height="40" '
        f'style="height:40px;max-height:40px;display:block">'
        if logo_src else f'<strong style="color:#fff;font-size:18px">{name}</strong>'
    )
    safe_footer = html_lib.escape(footer).replace("\n", "<br>") if footer else name
    return f"""\
<!doctype html><html><body style="margin:0;padding:0;background:#f3f4f6;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#f3f4f6;padding:24px 0;">
<tr><td align="center">
<table role="presentation" width="600" cellpadding="0" cellspacing="0" style="max-width:600px;width:100%;background:#ffffff;border-radius:10px;overflow:hidden;font-family:-apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif;">
  <tr><td style="background:{accent};padding:18px 28px;">{logo}</td></tr>
  <tr><td style="padding:28px;color:#1f2937;font-size:15px;line-height:1.6;">{inner}</td></tr>
  <tr><td style="padding:18px 28px;border-top:1px solid #e5e7eb;color:#6b7280;font-size:12px;line-height:1.5;">
    {safe_footer}<br><br>
    {_unsub_sentence_html(club_name, unsub_url, org_is_outreach(org))}
  </td></tr>
</table>
</td></tr></table></body></html>"""


def _marketing_vars(mc: Optional[MarketingClub]) -> dict:
    """Per-recipient merge variables drawn from the linked Clubs Directory club —
    so a BetterCricket outreach email can personalise with the prospect club's own
    name / association / UTM code. Empty for an ordinary (non-directory) contact."""
    if mc is None:
        return {}
    assoc = (mc.association_name or "").strip()
    if not assoc and isinstance(mc.associations, list):
        assoc = next((a.get("name") for a in mc.associations
                      if isinstance(a, dict) and a.get("name")), "") or ""
    return {
        "club": mc.name or "",
        "association": assoc,
        "country": mc.country or "",
        "utm_code": mc.utm_code or "",
        "state": mc.state or "",
        "website": mc.website_url or "",
    }


# The merge variables BetterComms understands, for the editor reference. The
# club/association/utm_code set only resolves for BetterCricket directory contacts.
MERGE_VARIABLES = [
    {"name": "first_name", "desc": "Recipient's first name", "marketing_only": False},
    {"name": "name", "desc": "Recipient's full name", "marketing_only": False},
    {"name": "email", "desc": "Recipient's email address", "marketing_only": False},
    {"name": "club", "desc": "The recipient's club name", "marketing_only": False},
    {"name": "unsubscribe_url", "desc": "One-click unsubscribe link (also added to the footer automatically)", "marketing_only": False},
    {"name": "association", "desc": "The recipient club's primary association", "marketing_only": True},
    {"name": "utm_code", "desc": "The recipient club's unique UTM code, for link tracking", "marketing_only": True},
    {"name": "state", "desc": "The recipient club's state", "marketing_only": True},
    {"name": "website", "desc": "The recipient club's website", "marketing_only": True},
    {"name": "trial_days_left", "desc": "Days until the recipient club's trial ends (blank if it isn't on a trial)", "marketing_only": True},
    {"name": "trial_days_since_expiry", "desc": "Days since the recipient club's trial expired (blank if it hasn't)", "marketing_only": True},
    {"name": "trial_end_date", "desc": "The date the recipient club's trial ends or ended, e.g. 14 September 2026", "marketing_only": True},
    {"name": "trial_signup_name", "desc": "First and last name of the person who signed the club up for its trial (the Primary Club Admin for a club a super admin set up). Blank if the club has no BetterCricket account", "marketing_only": True},
    {"name": "trial_signup_email", "desc": "Email address of the person who signed the club up for its trial. Not the recipient's own address, which is {{email}}", "marketing_only": True},
    {"name": "teaser_url", "desc": "Link to the recipient club's own season page (blank if the club has no snapshot yet). Opens a page where tapping anything invites them to claim the club", "marketing_only": True},
    {"name": "teaser_image_url", "desc": "Address of the recipient club's season picture, for an image in the email (blank until the picture has been drawn). Put it inside a link to {{teaser_url}}", "marketing_only": True},
    {"name": "club_page_url", "desc": "Link to the recipient club's live BetterCricket home page (blank if the club has no public page). Typed as text in the body it becomes a live link showing the address", "marketing_only": True},
    {"name": "club_page_image_url", "desc": "Address of a picture of the recipient club's live home page, for an image in the email (blank until it has been drawn). Put it on a line of its own and the email shows the picture, linked to the club's home page, or nothing if there is no picture yet. For your own layout, use it inside <img src=\"...\">, and wrap the section in <!--if:club_page_image_url--> ... <!--/if--> to leave it out when there is no picture", "marketing_only": True},
    {"name": "utm_source", "desc": "Source from this email's UTM section (place inside a link)", "marketing_only": True},
    {"name": "utm_medium", "desc": "Medium from this email's UTM section (place inside a link)", "marketing_only": True},
    {"name": "utm_campaign", "desc": "Campaign from this email's UTM section (place inside a link)", "marketing_only": True},
]

# Merge-variable keys a user can override per contact (stored in
# comms_contacts.merge_vars). name/email live in their own columns and are edited
# directly; unsubscribe_url is per-recipient and never editable.
EDITABLE_MERGE_KEYS = ("first_name", "club", "association", "utm_code", "state", "website",
                       # The sign-up person is derived from the club's admin accounts, which can be wrong or out of
                       # date (the form was filled in by a colleague), so a super admin can set it per contact.
                       "trial_signup_name", "trial_signup_email")


def _apply_overrides(base: dict, overrides: "Optional[dict]") -> dict:
    """Lay a contact's own merge_vars on top of the club-derived defaults. The ONE
    place that rule lives, so the preview, the test send and the real send can't
    drift apart. Only EDITABLE_MERGE_KEYS may be overridden — the trial figures are
    computed facts about the club's subscription, and a hand-typed "days left"
    would print a number the segment behind the audience disagrees with. (The sign-up
    person has no segment behind it, so it can be overridden.)"""
    merged = dict(base)
    for k, v in (overrides or {}).items():
        if k in EDITABLE_MERGE_KEYS and v is not None and str(v).strip() != "":
            merged[k] = v
    return merged


async def _trial_vars(db: AsyncSession, mc: "Optional[MarketingClub]") -> dict:
    """The recipient club's trial countdown / expiry figures, or nothing at all
    for a contact with no directory club (a club emailing its own members has no
    prospect trial to report, so the variables simply don't apply there)."""
    if mc is None:
        return {}
    # The teaser link and picture ride along with the trial figures: both are
    # computed facts about the recipient's club, resolved in one place for the
    # preview, the test send and the real send, and neither is overridable.
    return {**await club_trial_window.vars_for_marketing_club(db, mc),
            **await club_teaser_images.vars_for_marketing_club(db, mc),
            **await club_page_images.vars_for_marketing_club(db, mc),
            **await club_trial_signup.vars_for_marketing_club(db, mc)}


def _contact_vars(mc: "Optional[MarketingClub]", overrides: "Optional[dict]",
                  trial_vars: "Optional[dict]" = None) -> dict:
    """The per-recipient extra merge vars: the linked directory club's fields and
    its trial window, with the contact's own overrides laid on top.

    THE one definition — the preview, the test send and the real send all call it,
    so a preview cannot show a different email from the one that goes out. The
    only thing the send does differently is fetch the trial figures for the whole
    batch at once instead of one at a time.
    """
    return _apply_overrides({**_marketing_vars(mc), **(trial_vars or {})}, overrides)


async def _send_vars(db: AsyncSession, c: "CommsContact",
                     mc: "Optional[MarketingClub]") -> dict:
    """:func:`_contact_vars` for a single contact, fetching its club's trial
    window itself. Used by the preview and the test send."""
    return _contact_vars(mc, c.merge_vars, await _trial_vars(db, mc))


async def _sample_dir_vars(db: AsyncSession, org: Organisation) -> Optional[dict]:
    """Directory merge vars for a preview / test in the BetterCricket outreach
    context. Uses a REAL club from the Clubs Directory when one exists, so
    {{club}} / {{association}} / {{utm_code}} render as a real club instead of a
    made-up 'Sample Cricket Club' (a real send resolves these per recipient). Only
    applies to the outreach org; a normal club has no directory vars."""
    if not org_is_outreach(org):
        return None
    mc = (await db.execute(
        select(MarketingClub).where(MarketingClub.detail_fetched_at.isnot(None))
        # A club with a drawn teaser picture first, so the preview can show it.
        .order_by(text("EXISTS (SELECT 1 FROM club_teaser_snapshots t WHERE "
                       "t.marketing_club_id = marketing_clubs.id AND t.status = 'ok' "
                       "AND t.image_version IS NOT NULL) DESC"), MarketingClub.name)
        .limit(1))).scalars().first()
    if mc:
        return {**_marketing_vars(mc), **await _trial_vars(db, mc)}
    # A made-up club has no real trial, and the sample must not imply one — the
    # figures render blank here exactly as they will for a recipient not on a
    # trial, so the preview shows the honest worst case rather than a number.
    return {"club": "Sample Cricket Club", "association": "Sample Association",
            "utm_code": "sample-cricket-club", "state": "WA", "website": "https://example.com",
            **club_trial_window.BLANK_TRIAL_VARS, **club_teaser_images.BLANK_TEASER_VARS,
            **club_page_images.BLANK_VARS,
            # A made-up club has no sign-up, so the sample shows a made-up person: it keeps the layout honest
            # without implying a trial the way a day count would.
            "trial_signup_name": "Alex Sample", "trial_signup_email": "alex.sample@example.com"}


def _context_var_keys(org: Organisation) -> list:
    """The merge variables that apply in this org's context, in display order.
    The club/association/utm_code set only makes sense for BetterCricket directory
    outreach, so a normal club just sees the universal ones."""
    keys = ["first_name", "name", "email", "club"]
    if org_is_outreach(org):
        keys += ["association", "utm_code", "state", "website",
                 "trial_days_left", "trial_days_since_expiry", "trial_end_date",
                 "trial_signup_name", "trial_signup_email",
                 "teaser_url", "teaser_image_url", "club_page_url", "club_page_image_url"]
    keys.append("unsubscribe_url")
    return keys


def _resolved_vars(c: CommsContact, mc: Optional[MarketingClub], org: Organisation,
                   trial_vars: Optional[dict] = None) -> dict:
    """Every merge variable resolved for one contact: a per-contact override wins,
    then the linked directory club, then a sensible default. Used by both the
    contact-detail view and the actual send, so they always agree — regardless of
    whether the contact was added manually, imported, or exported."""
    ov = c.merge_vars or {}
    mv = _marketing_vars(mc)

    def pick(key, default):
        v = ov.get(key)
        return v if (v is not None and str(v).strip() != "") else default

    name = (c.name or "").strip()
    # BetterCricket outreach contacts often have only an email (no officer name).
    # There we DON'T guess a name from the email local-part — {{name}} and
    # {{first_name}} resolve blank until a super admin sets them (Set First Name).
    # A club's own members keep the friendly email-local-part fallback.
    fn_email = None if org_is_outreach(org) else c.email
    return {
        "first_name": pick("first_name", _first_name(c.name, fn_email)),
        "name": name or _first_name(c.name, fn_email),
        "email": c.email,
        "club": pick("club", mv.get("club") or (org.name or "")),
        "association": pick("association", mv.get("association", "")),
        "utm_code": pick("utm_code", mv.get("utm_code", "")),
        "state": pick("state", mv.get("state", "")),
        "website": pick("website", mv.get("website", "")),
        # Computed from the club's subscription rows, never overridable per
        # contact — see _apply_overrides. The sign-up person is the exception: a
        # per-contact value wins over the derived one.
        **(trial_vars if mc is not None else {}),
        **{k: ov[k] for k in ("trial_signup_name", "trial_signup_email")
           if mc is not None and ov.get(k) is not None and str(ov.get(k)).strip() != ""},
    }


def _render_parts(org: Organisation, *, subject: str, body_html: str, utm: dict,
                  email: str, name: Optional[str], unsub_url: str, footer: str,
                  extra_vars: Optional[dict] = None) -> tuple[str, str, str]:
    """(subject, html, text) for one recipient. A full-HTML template renders as-is
    with the mandatory unsubscribe footer injected; a fragment gets the club shell.
    UTM tagging of links is applied ONLY for the BetterCricket marketing org."""
    # Outreach: no email-local-part fallback (a directory contact with no officer
    # name greets blank, not "Syasirsibtain"). A per-recipient first_name override
    # from merge_vars still wins via extra_vars below. A club keeps the fallback.
    fn_email = None if org_is_outreach(org) else email
    ctx = {
        "first_name": _first_name(name, fn_email),
        "name": (name or "").strip() or _first_name(name, fn_email),
        "email": email,
        # {{club}} is the single club variable: the recipient's club. Defaults to
        # the sending org's name (a club emailing its own members), and is
        # overridden below with the directory club for a BetterCricket contact.
        "club": org.name or "",
        # {{club_name}} is kept as a silent back-compat alias (no longer advertised)
        # so older templates that used it still resolve.
        "club_name": org.name or "",
        # Lets a template invite unsubscribe inline in the body/subject as well as
        # the automatic footer, e.g. "…or [unsubscribe]({{unsubscribe_url}})".
        "unsubscribe_url": unsub_url,
    }
    if extra_vars:
        # Per-recipient directory vars (club / association / utm_code …) override
        # the defaults (e.g. {{club}} → the prospect club's name).
        ctx.update(extra_vars)
    apply_utm = org_is_outreach(org)  # UTM is a BetterCricket-marketing-only feature
    if apply_utm:
        # Expose the email's UTM-section values as merge variables, so a template
        # can build hrefs by hand, e.g.
        #   ?utm_source={{utm_code}}&utm_medium={{utm_medium}}&utm_campaign={{utm_campaign}}
        u = utm or {}
        ctx.setdefault("utm_source", str(u.get("utm_source") or ""))
        ctx.setdefault("utm_medium", str(u.get("utm_medium") or ""))
        ctx.setdefault("utm_campaign", str(u.get("utm_campaign") or ""))
    subject = _merge(subject or "", ctx)
    club_name = ctx.get("club") or org.name or ""
    unsub_text = _unsub_sentence_text(club_name, unsub_url, apply_utm)
    text_tail = f"\n\n—\n{footer}\n{unsub_text}" if footer else f"\n\n—\n{unsub_text}"
    link_code = str(ctx.get("utm_code") or "").strip() if apply_utm else ""
    if _is_full_doc(body_html):
        merged = _merge(club_page_images.embed_club_page(body_html or ""), ctx)
        if apply_utm:
            merged = _apply_utm(merged, utm, link_code)
        html = _inject_footer(merged, footer, unsub_url, club_name, apply_utm)
        text = _html_to_text(merged) + text_tail
    else:
        inner = _merge(club_page_images.embed_club_page(_body_to_html(body_html or "")), ctx)
        if apply_utm:
            inner = _apply_utm(inner, utm, link_code)
        html = _wrap_html(org, inner, footer, unsub_url, club_name)
        text = _html_to_text(inner) + text_tail
    return subject, html, text


def _ses_config_set(org: Organisation) -> str:
    """The configuration set this org sends on (context-based). Same rule the
    tenant provisioner associates: outreach → campaigns, club → transactional."""
    return ses_tenants.config_set_for(org)


def _ses_tenant(org: Organisation) -> Optional[str]:
    """The SES tenant to attribute the send to, only when tenant sends are enabled
    and the org has been provisioned. Off ⇒ None ⇒ an untenanted (account) send."""
    if settings.ses_tenant_sends_enabled and getattr(org, "ses_tenant_name", None):
        return org.ses_tenant_name
    return None


def _render(org: Organisation, campaign: CommsCampaign, *, email: str, name: Optional[str],
            unsub_url: str, footer: str, extra_vars: Optional[dict] = None) -> EmailMessage:
    subject, html, text = _render_parts(
        org, subject=campaign.subject or "", body_html=campaign.body_html or "",
        utm=(campaign.utm or {}), email=email, name=name, unsub_url=unsub_url, footer=footer,
        extra_vars=extra_vars)
    return EmailMessage(
        to_email=email, to_name=name, subject=subject, html=html, text=text,
        from_email=_from_address(org),
        from_name=_sender(org)[0],
        reply_to=_sender(org)[2],
        headers={
            "List-Unsubscribe": f"<{unsub_url}>",
            "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
        },
        # Context config set: the outreach org sends on the campaign stream, a
        # normal club on the transactional stream (both carry event destinations).
        configuration_set=(_ses_config_set(org) or None),
        tenant=_ses_tenant(org),
    )


async def _campaign_or_404(db: AsyncSession, club: Organisation, cid: str) -> CommsCampaign:
    try:
        u = uuid.UUID(cid)
    except (ValueError, TypeError):
        raise HTTPException(status_code=422, detail="Invalid campaign id")
    c = await db.get(CommsCampaign, u)
    if not c or c.organisation_id != club.id:
        raise HTTPException(status_code=404, detail="Campaign not found")
    return c


async def reconcile_contacts_from_directory(db: AsyncSession, club: Organisation) -> int:
    """Bring contacts up to date with the live Clubhouse Directory.

    There is no sync step in Comms and no button to press. Comms works on the
    Directory, which is itself a live read (every BetterStats player, plus
    anyone imported or added by hand in Clubhouse), so anyone the club can see
    there is reachable here as soon as they have an email address. Filling that
    address in is the club's job, on the Directory, which is why the Directory
    is where the No-email filter lives.

    `comms_contacts` still exists, because a row is what carries the things the
    Directory has no opinion about: an unsubscribe, a bounce, a complaint, list
    membership and send history. This reconciles that spine against the
    Directory rather than asking an admin to remember to.

    Only MISSING addresses are written. Steady state is two reads and no write,
    which is what makes it safe to call on the read path. A person whose email
    changed gains a contact at the new address and keeps the old one, since the
    old address may carry a suppression or a send history worth keeping.

    `_upsert_contact` is what stops this resurrecting anyone who opted out.
    """
    if org_is_outreach(club):
        return 0   # BetterCricket's own outreach list is not a club directory
    people = await directory.list_people(db, club.id)
    wanted: dict[str, dict] = {}
    for p in people:
        email = _norm_email(p.get("email") or "")
        if email and email not in wanted:
            wanted[email] = p
    if not wanted:
        return 0
    existing = set((await db.execute(select(CommsContact.email).where(
        CommsContact.organisation_id == club.id,
        CommsContact.email.in_(list(wanted)),
    ))).scalars().all())
    missing = [e for e in wanted if e not in existing]
    if not missing:
        return 0

    def _u(v):
        return uuid.UUID(v) if isinstance(v, str) and v else (v or None)

    for email in missing:
        p = wanted[email]
        await _upsert_contact(
            db, club, email, p.get("name"),
            "player" if p.get("player_id") else "member",
            player_id=_u(p.get("player_id")), member_id=_u(p.get("member_id")),
        )
    await db.commit()
    return len(missing)


async def _resolve_audience(db: AsyncSession, club: Organisation, audience: dict) -> list[CommsContact]:
    """Sendable contacts matching the chosen audience: subscribed, not bounced /
    complained / excluded per club, and not on the global suppression list (a
    hard bounce or complaint blocks the address across every club).

    Reconciles against the Directory first, so someone added to the club this
    morning is a valid target this afternoon with nothing to press."""
    await reconcile_contacts_from_directory(db, club)
    atype = (audience or {}).get("type", "all")
    if atype == "segment":
        seg_id = (audience or {}).get("segment_id")
        if not seg_id:
            return []
        try:
            sid = uuid.UUID(str(seg_id))
        except (ValueError, TypeError):
            return []
        seg = await db.get(CommsSegment, sid)
        if not seg or seg.organisation_id != club.id:
            return []
        static = list((await db.execute(
            select(CommsSegmentMember.contact_id).where(CommsSegmentMember.segment_id == seg.id)
        )).scalars().all())
        return await comms_segments.resolve_contacts(db, club, seg.definition, static_ids=static,
                                                     _seen=frozenset({seg.id}))
    if atype == "saved_list":
        try:
            lid = uuid.UUID(str((audience or {}).get("list_id")))
        except (ValueError, TypeError):
            return []
        # Lists→Segments merge: a historical campaign still names a list_id.
        # Prefer the segment that list migrated into, so the audience is the live
        # (editable) migrated segment; fall back to the list's own members for a
        # list that predates the migration back-link.
        seg = (await db.execute(select(CommsSegment).where(
            CommsSegment.organisation_id == club.id,
            CommsSegment.legacy_list_id == lid))).scalars().first()
        if seg:
            static = list((await db.execute(
                select(CommsSegmentMember.contact_id).where(CommsSegmentMember.segment_id == seg.id)
            )).scalars().all())
            return await comms_segments.resolve_contacts(db, club, seg.definition, static_ids=static,
                                                         _seen=frozenset({seg.id}))
        member_ids = select(CommsListMember.contact_id).where(CommsListMember.list_id == lid)
        base = select(CommsContact).where(
            *comms_segments.sendable_where(club.id), CommsContact.id.in_(member_ids))
        rows = (await db.execute(base.order_by(CommsContact.email))).scalars().all()
        seen, out = set(), []
        for c in rows:
            if c.email in seen:
                continue
            seen.add(c.email)
            out.append(c)
        return out
    base = select(CommsContact).where(*comms_segments.sendable_where(club.id))
    if atype == "list":
        ids = []
        for raw in (audience.get("contact_ids") or []):
            try:
                ids.append(uuid.UUID(str(raw)))
            except (ValueError, TypeError):
                continue
        if not ids:
            return []
        base = base.where(CommsContact.id.in_(ids))
    elif atype == "squad":
        try:
            team_id = uuid.UUID(str(audience.get("team_id")))
        except (ValueError, TypeError):
            return []
        squad_pids = select(Player.id).where(
            Player.organisation_id == club.id, Player.squad_team_id == team_id
        )
        base = base.where(CommsContact.player_id.in_(squad_pids))
    # else "all"
    rows = (await db.execute(base.order_by(CommsContact.email))).scalars().all()
    # dedupe by email (defensive — unique constraint should already guarantee it)
    seen, out = set(), []
    for c in rows:
        if c.email in seen:
            continue
        seen.add(c.email)
        out.append(c)
    return out


# ─── Contacts ────────────────────────────────────────────────────────────────

# The contact list is loaded in one shot and filtered client-side (search, facets,
# directory chips), so it's capped for a sane page weight. Set high enough to cover
# the whole BetterCricket outreach directory, so Lists/Contacts can select every
# contact — not just the first slice. (A future scale step is server-side paging.)
CONTACTS_LIST_CAP = 50000


@router.get("/contacts")
async def list_contacts(
    query: str = "",
    subscribed: Optional[bool] = None,
    _: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    # No sync button: reading the club's people reconciles them first, so this
    # screen and the Lists picker always show the live Directory.
    await reconcile_contacts_from_directory(db, club)
    stmt = select(CommsContact).where(CommsContact.organisation_id == club.id)
    if query.strip():
        like = f"%{query.strip().lower()}%"
        # Match the contact's own fields plus its linked Clubs Directory fields
        # (club / association / utm_code / state / website) — an OR across all of
        # them, so a search finds a contact by any one.
        stmt = stmt.outerjoin(MarketingClub, MarketingClub.id == CommsContact.marketing_club_id).where(or_(
            func.lower(CommsContact.email).like(like),
            func.lower(func.coalesce(CommsContact.name, "")).like(like),
            func.lower(func.coalesce(MarketingClub.name, "")).like(like),
            func.lower(func.coalesce(MarketingClub.association_name, "")).like(like),
            func.lower(func.coalesce(MarketingClub.country, "")).like(like),
            func.lower(func.coalesce(MarketingClub.utm_code, "")).like(like),
            func.lower(func.coalesce(MarketingClub.state, "")).like(like),
            func.lower(func.coalesce(MarketingClub.website_url, "")).like(like),
        ))
    if subscribed is not None:
        stmt = stmt.where(CommsContact.subscribed.is_(subscribed))
    rows = (await db.execute(stmt.order_by(CommsContact.name.nullslast(), CommsContact.email).limit(CONTACTS_LIST_CAP))).scalars().all()
    mc_map = await _mc_map(db, rows)
    # Page-view/visitor counts for every linked club in ONE batched query (not
    # per-contact) — only non-empty for directory-linked contacts (the
    # marketing-outreach org context).
    visit_stats = await club_visit_stats(db, list(mc_map.keys())) if mc_map else {}
    # Which of these addresses are on the global suppression list (one lookup).
    emails = [c.email.lower() for c in rows if c.email]
    supp_emails = set()
    if emails:
        supp_emails = set((await db.execute(
            select(func.lower(EmailSuppression.email)).where(
                func.lower(EmailSuppression.email).in_(emails))
        )).scalars().all())

    counts = (await db.execute(
        select(
            func.count(CommsContact.id),
            func.count(CommsContact.id).filter(CommsContact.subscribed.is_(True),
                                               CommsContact.bounced.is_(False),
                                               CommsContact.excluded.is_(False)),
            func.count(CommsContact.id).filter(CommsContact.subscribed.is_(False)),
            func.count(CommsContact.id).filter(CommsContact.bounced.is_(True)),
            func.count(CommsContact.id).filter(CommsContact.excluded.is_(True)),
        ).where(CommsContact.organisation_id == club.id)
    )).one()
    return {
        "contacts": [_contact_out(c, mc_map.get(c.marketing_club_id),
                                  suppressed=(c.email or "").lower() in supp_emails,
                                  visit_stats=visit_stats) for c in rows],
        "summary": {"total": counts[0], "subscribed": counts[1], "unsubscribed": counts[2],
                    "bounced": counts[3], "excluded": counts[4]},
        "cap": CONTACTS_LIST_CAP,
    }


class ContactCreate(BaseModel):
    email: str
    name: Optional[str] = None


async def _upsert_contact(db: AsyncSession, club: Organisation, email: str, name: Optional[str],
                          source: str, player_id=None, member_id=None) -> str:
    """Insert or update a contact by (org, email). Returns 'added' | 'updated'.
    Never resurrects a suppressed address — see services/comms_contacts, which is
    the one copy of that rule now it is called from outside a request too."""
    return await comms_contacts.upsert_contact(
        db, club.id, email, name, source, player_id=player_id, member_id=member_id)


@router.post("/contacts")
async def create_contact(
    data: ContactCreate,
    _: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    email = _norm_email(data.email)
    if not email:
        raise HTTPException(status_code=422, detail="A valid email is required")
    result = await _upsert_contact(db, club, email, (data.name or "").strip() or None, "manual")
    await db.commit()
    return {"status": result, "email": email}


class ContactUpdate(BaseModel):
    name: Optional[str] = None
    email: Optional[str] = None
    subscribed: Optional[bool] = None
    # Per-contact merge-variable overrides (EDITABLE_MERGE_KEYS). Keys present are
    # applied; a blank value reverts that variable to its derived default.
    merge_vars: Optional[dict] = None


@router.patch("/contacts/{contact_id}")
async def update_contact(
    contact_id: str,
    data: ContactUpdate,
    _: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    try:
        c = await db.get(CommsContact, uuid.UUID(contact_id))
    except (ValueError, TypeError):
        raise HTTPException(status_code=422, detail="Invalid contact id")
    if not c or c.organisation_id != club.id:
        raise HTTPException(status_code=404, detail="Contact not found")
    if data.name is not None:
        c.name = data.name.strip() or None
    if data.email is not None:
        new_email = _norm_email(data.email)
        if not new_email:
            raise HTTPException(status_code=422, detail="A valid email is required")
        if new_email != c.email:
            dup = await db.scalar(select(CommsContact.id).where(
                CommsContact.organisation_id == club.id,
                func.lower(CommsContact.email) == new_email,
                CommsContact.id != c.id))
            if dup:
                raise HTTPException(status_code=409, detail="Another contact already uses that email")
            c.email = new_email
    if data.merge_vars is not None:
        # Authoritative for the keys present: set non-empty, drop blank (revert to
        # default). Keys not present are left untouched.
        merged = dict(c.merge_vars or {})
        for k in EDITABLE_MERGE_KEYS:
            if k in data.merge_vars:
                val = str(data.merge_vars.get(k) or "").strip()
                if val:
                    merged[k] = val
                else:
                    merged.pop(k, None)
        c.merge_vars = merged
    if data.subscribed is not None:
        c.subscribed = data.subscribed
        c.unsubscribed_at = None if data.subscribed else datetime.now(timezone.utc)
        if data.subscribed:
            c.unsubscribe_reason = None
            c.unsubscribed_by = None
    c.updated_at = datetime.now(timezone.utc)
    await db.commit()
    return {"status": "ok"}


@router.delete("/contacts/{contact_id}")
async def delete_contact(
    contact_id: str,
    _: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    try:
        c = await db.get(CommsContact, uuid.UUID(contact_id))
    except (ValueError, TypeError):
        raise HTTPException(status_code=422, detail="Invalid contact id")
    if not c or c.organisation_id != club.id:
        raise HTTPException(status_code=404, detail="Contact not found")
    # If this contact came from the Club Directory export, flip its source
    # marketing contact back to not-exported so the directory can re-offer it.
    if c.marketing_club_id and c.email:
        await db.execute(
            update(MarketingClubContact)
            .where(MarketingClubContact.marketing_club_id == c.marketing_club_id,
                   func.lower(MarketingClubContact.email) == c.email.lower())
            .values(exported_at=None, updated_at=func.now()))
    await db.delete(c)
    await db.commit()
    return {"status": "ok"}


class BulkDeleteContactsIn(BaseModel):
    contact_ids: List[str]


@router.post("/contacts/bulk-delete")
async def bulk_delete_contacts(
    data: BulkDeleteContactsIn,
    _: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Delete many contacts at once (the ids a super admin ticked in the list —
    filtered or not). Org-scoped; ids that aren't this org's are ignored. Mirrors
    the single delete: a directory-sourced contact flips its source marketing
    contact back to not-exported so the directory can re-offer it."""
    ids = []
    for raw in (data.contact_ids or []):
        try:
            ids.append(uuid.UUID(str(raw)))
        except (ValueError, TypeError):
            continue
    if not ids:
        return {"deleted": 0}
    contacts = []
    for i in range(0, len(ids), 5000):  # chunk so a huge selection stays under the bind-param cap
        contacts.extend((await db.execute(select(CommsContact).where(
            CommsContact.organisation_id == club.id,
            CommsContact.id.in_(ids[i:i + 5000]),
        ))).scalars().all())
    for c in contacts:
        if c.marketing_club_id and c.email:
            await db.execute(
                update(MarketingClubContact)
                .where(MarketingClubContact.marketing_club_id == c.marketing_club_id,
                       func.lower(MarketingClubContact.email) == c.email.lower())
                .values(exported_at=None, updated_at=func.now()))
        await db.delete(c)
    await db.commit()
    return {"deleted": len(contacts)}


class RemoveFromListsIn(BaseModel):
    contact_ids: List[str]


@router.post("/contacts/remove-from-all-lists")
async def remove_contacts_from_all_lists(
    data: RemoveFromListsIn,
    _: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Drop the given contacts from every static list they belong to (the Contacts
    page's "Remove from all lists" bulk action for unsubscribed contacts). This is
    a manual, explicit action, so it runs regardless of the club's
    auto-remove setting. Org-scoped; ids that aren't this org's are ignored. The
    contacts themselves are kept — only their list memberships are removed."""
    contacts, removed = await comms_lists.remove_from_all_lists(
        db, data.contact_ids, club.id)
    await db.commit()
    return {"contacts": contacts, "removed": removed}


class ContactImport(BaseModel):
    text: str  # pasted emails / "Name <email>" / CSV "name,email" — one per line


@router.post("/contacts/import")
async def import_contacts(
    data: ContactImport,
    _: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Bulk add from pasted text. Accepts one entry per line in any of:
    ``email``, ``Name <email>``, ``name,email`` or ``email,name`` (comma/semicolon/tab)."""
    added = updated = invalid = 0
    seen: set[str] = set()
    for line in (data.text or "").splitlines():
        line = line.strip()
        if not line:
            continue
        name, email = _parse_import_line(line)
        email = _norm_email(email)
        if not email or email in seen:
            if not email:
                invalid += 1
            continue
        seen.add(email)
        res = await _upsert_contact(db, club, email, name, "import")
        added += res == "added"
        updated += res == "updated"
    await db.commit()
    return {"added": added, "updated": updated, "invalid": invalid}


def _parse_import_line(line: str) -> tuple[Optional[str], Optional[str]]:
    # "Name <email>"
    m = re.match(r"^(.*?)<([^>]+)>$", line)
    if m:
        return (m.group(1).strip() or None), m.group(2).strip()
    parts = re.split(r"[,;\t]", line)
    parts = [p.strip() for p in parts if p.strip()]
    if len(parts) == 1:
        return None, parts[0]
    # two columns — whichever looks like the email is the email
    if _EMAIL_RE.match(parts[0].lower()):
        return (parts[1] or None), parts[0]
    return (parts[0] or None), parts[1]


class FirstNameFindReplaceIn(BaseModel):
    find: Optional[str] = None   # match against {{name}}; blank = the no-name rows
    replace: str                 # the value to set {{first_name}} to


@router.post("/contacts/first-name-find-replace")
async def first_name_find_replace(
    data: FirstNameFindReplaceIn,
    _: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Find/replace the {{first_name}} merge variable by matching {{name}}. For every
    contact of this org whose {{name}} equals ``find`` (case-insensitive, trimmed;
    a blank ``find`` matches the rows that have no name), set {{first_name}} to
    ``replace``. Used for BetterCricket outreach lists where a row is a generic
    mailbox (e.g. a committee address) — so {{first_name}} can greet them as e.g.
    "Committee Members" instead of falling back to the email local-part."""
    find = (data.find or "").strip()
    value = (data.replace or "").strip()
    if not value:
        raise HTTPException(status_code=422, detail="Enter a replacement first name.")
    find_lower = find.lower()
    # Done in Python over the org's contacts (a bounded set) rather than a raw
    # jsonb_set UPDATE — assigning a fresh merge_vars dict is what SQLAlchemy's
    # change tracking needs to actually persist a JSONB edit (an in-place mutation
    # of the existing dict is NOT detected, so it would silently not save).
    contacts = (await db.execute(
        select(CommsContact).where(CommsContact.organisation_id == club.id)
    )).scalars().all()
    updated = 0
    for c in contacts:
        name = (c.name or "").strip()
        matched = (name == "") if find == "" else (name.lower() == find_lower)
        if not matched:
            continue
        mv = dict(c.merge_vars or {})
        mv["first_name"] = value
        c.merge_vars = mv          # new dict reference ⇒ flagged dirty ⇒ persisted
        updated += 1
    await db.commit()
    return {"updated": updated, "find": find, "replace": value}


# ─── Audience preview ────────────────────────────────────────────────────────

@router.post("/audience/preview")
async def audience_preview(
    audience: dict,
    _: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    contacts = await _resolve_audience(db, club, audience or {"type": "all"})
    return {
        "count": len(contacts),
        "sample": [{"email": c.email, "name": c.name} for c in contacts[:8]],
    }


@router.get("/campaigns/{campaign_id}/preview")
async def preview_campaign(
    campaign_id: str,
    index: int = 0,
    _: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Render the email exactly as the Nth contact in the chosen audience will
    receive it (true merged values + footer), so you can page through real
    recipients. Falls back to a sample when the audience is empty."""
    c = await _campaign_or_404(db, club, campaign_id)
    contacts = await _resolve_audience(db, club, c.audience or {"type": "all"})
    total = len(contacts)
    _, _, _, footer = _sender(club)
    if total == 0:
        sample = await _sample_dir_vars(db, club)
        unsub = _unsub_url(_unsub_token(club.id, uuid.uuid4()))
        subject, html, _ = _render_parts(
            club, subject=c.subject or "", body_html=c.body_html or "", utm=c.utm or {},
            email="sample@example.com", name="Sam Example", unsub_url=unsub, footer=footer,
            extra_vars=sample)
        return {"total": 0, "index": 0, "html": html, "subject": subject, "contact": None}
    idx = max(0, min(index, total - 1))
    ct = contacts[idx]
    mc = await db.get(MarketingClub, ct.marketing_club_id) if ct.marketing_club_id else None
    unsub = _unsub_url(_unsub_token(club.id, ct.id))
    subject, html, _ = _render_parts(
        club, subject=c.subject or "", body_html=c.body_html or "", utm=c.utm or {},
        email=ct.email, name=ct.name, unsub_url=unsub, footer=footer,
        extra_vars=await _send_vars(db, ct, mc))
    return {"total": total, "index": idx, "html": html, "subject": subject,
            "contact": {"name": ct.name, "email": ct.email}}


# ─── Campaigns ───────────────────────────────────────────────────────────────

# Distinct-people counts, keyed on the address, for a set of campaigns.
_EV_BOUNCE = func.count(func.distinct(func.lower(EmailEvent.email))).filter(
    EmailEvent.event_type == "bounce")
# Unsubscribes and spam complaints both remove a person from future sends.
_EV_UNSUB = func.count(func.distinct(func.lower(EmailEvent.email))).filter(
    EmailEvent.event_type.in_(("unsubscribe", "complaint")))


async def _campaign_engagement(db: AsyncSession, campaign_ids: list) -> dict:
    """Per-campaign {sent, bounced, unsub_supp}, keyed by str(campaign_id). One
    grouped query over comms_recipients + one over email_events."""
    out: dict = {}
    if not campaign_ids:
        return out
    for cid, sent in (await db.execute(
        select(CommsRecipient.campaign_id, func.count().label("sent"))
        .where(CommsRecipient.campaign_id.in_(campaign_ids),
               CommsRecipient.status == "sent")
        .group_by(CommsRecipient.campaign_id))).all():
        out.setdefault(str(cid), {})["sent"] = int(sent or 0)
    for cid, bounced, unsub in (await db.execute(
        select(EmailEvent.campaign_id, _EV_BOUNCE.label("b"), _EV_UNSUB.label("u"))
        .where(EmailEvent.campaign_id.in_(campaign_ids))
        .group_by(EmailEvent.campaign_id))).all():
        d = out.setdefault(str(cid), {})
        d["bounced"] = int(bounced or 0)
        d["unsub_supp"] = int(unsub or 0)
    return out


def _engagement_block(c: CommsCampaign, eng_map: dict) -> dict:
    e = eng_map.get(str(c.id), {})
    return {"sent": e.get("sent", int((c.stats or {}).get("sent", 0) or 0)),
            "bounced": e.get("bounced", 0), "unsub_supp": e.get("unsub_supp", 0)}


async def _campaign_club_counts(db: AsyncSession, campaign_id) -> dict:
    """Distinct directory clubs behind one campaign's recipients, and behind its
    DELIVERED recipients (status = 'sent') — for the summary tiles beside the
    person counts. "Club" is the linked directory club (marketing_club_id), the
    same unit `audience_figures` counts, so three officers at one club count
    once and a club's own member (no directory club) counts as no club. One
    grouped query; COUNT(DISTINCT ...) drops the NULLs, so a recipient with no
    linked contact or no club contributes nothing."""
    row = (await db.execute(
        select(
            func.count(distinct(CommsContact.marketing_club_id)),
            func.count(distinct(case(
                (CommsRecipient.status == "sent", CommsContact.marketing_club_id)))),
        )
        .select_from(CommsRecipient)
        .join(CommsContact, CommsContact.id == CommsRecipient.contact_id)
        .where(CommsRecipient.campaign_id == campaign_id)
    )).first()
    return {"recipients": int(row[0] or 0) if row else 0,
            "delivered": int(row[1] or 0) if row else 0}


@router.get("/campaigns")
async def list_campaigns(
    _: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    rows = (await db.execute(select(CommsCampaign).where(
        CommsCampaign.organisation_id == club.id
    ).order_by(CommsCampaign.created_at.desc()).limit(200))).scalars().all()
    eng = await _campaign_engagement(db, [c.id for c in rows])
    return [_campaign_out(c, engagement=_engagement_block(c, eng)) for c in rows]


@router.get("/campaigns/{campaign_id}/recipients")
async def campaign_recipients(
    campaign_id: str,
    only: Optional[str] = None,   # 'unsub_supp' | 'bounced' | None (all)
    _: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Who, by name/email, is behind this campaign's bounced / unsub / spam
    counts — the aggregate on the Emails list has no drill-down today, so a
    "1 unsub/spam" badge can't say WHO. Backed by the exact same email_events
    rows _campaign_engagement counts, so this always explains that number."""
    c = await _campaign_or_404(db, club, campaign_id)
    rows = (await db.execute(
        select(CommsRecipient).where(CommsRecipient.campaign_id == c.id)
        .order_by(CommsRecipient.email)
    )).scalars().all()
    ev_rows = (await db.execute(
        select(EmailEvent.email, EmailEvent.event_type, EmailEvent.event_subtype,
               EmailEvent.reason, EmailEvent.created_at)
        .where(EmailEvent.campaign_id == c.id)
    )).all()
    events_by_email: dict = {}
    for email, etype, subtype, reason, created_at in ev_rows:
        events_by_email.setdefault((email or "").lower(), []).append({
            "type": etype, "subtype": subtype, "reason": reason,
            "at": created_at.isoformat() if created_at else None,
        })

    # When each address was LAST emailed by this org, across EVERY campaign — not
    # just this one — so the row can show the person's real send recency (a later
    # campaign may have emailed them since). A queued / failed row has a NULL
    # sent_at, so MAX naturally ignores it: this is the last time we actually sent.
    last_rows = (await db.execute(
        select(func.lower(CommsRecipient.email), func.max(CommsRecipient.sent_at))
        .where(CommsRecipient.organisation_id == club.id)
        .group_by(func.lower(CommsRecipient.email))
    )).all()
    last_by_email = {em: (mx.isoformat() if mx else None) for em, mx in last_rows}

    # The club each recipient is associated with, for the club column and the
    # Clubs filter. Only a directory-linked (outreach) contact has one; an
    # ordinary club's own member has marketing_club_id NULL, so `club` is blank
    # there — which is why the Clubs filter only shows in the outreach context.
    contact_ids = {r.contact_id for r in rows if r.contact_id}
    contact_by_id: dict = {}
    mc_map: dict = {}
    if contact_ids:
        crows = (await db.execute(
            select(CommsContact).where(CommsContact.id.in_(contact_ids)))).scalars().all()
        contact_by_id = {cc.id: cc for cc in crows}
        mc_map = await _mc_map(db, crows)

    def _club_for(contact_id) -> str:
        cc = contact_by_id.get(contact_id)
        if cc is None:
            return ""
        mc = mc_map.get(cc.marketing_club_id) if cc.marketing_club_id else None
        return _dir_fields(cc, mc).get("club", "") or ""

    def _out(email, name, status, error, sent_at, rid=None, club_name=""):
        evs = sorted(events_by_email.get((email or "").lower(), []), key=lambda e: e["at"] or "")
        types = {e["type"] for e in evs}
        return {
            "id": str(rid) if rid else None, "email": email, "name": name,
            "status": status, "error": error,
            "sent_at": sent_at.isoformat() if sent_at else None,
            # The person's most recent send from this org, any campaign.
            "last_emailed_at": last_by_email.get((email or "").lower()),
            # The directory club this contact belongs to (blank for a club's own
            # member). Drives the club column and the Clubs filter.
            "club": club_name or None,
            "unsubscribed": "unsubscribe" in types, "complained": "complaint" in types,
            "bounced": "bounce" in types, "events": evs,
        }

    out = [_out(r.email, r.name, r.status, r.error, r.sent_at, r.id, _club_for(r.contact_id))
           for r in rows]
    # A recipient row can be missing (e.g. cleaned up since) even though its
    # email_events survive — surface those too, so the drill-down list always
    # accounts for the full aggregate count shown on the Emails list.
    covered = {(r.email or "").lower() for r in rows}
    for email in events_by_email:
        if email not in covered:
            out.append(_out(email, None, None, None, None))

    if only == "unsub_supp":
        out = [o for o in out if o["unsubscribed"] or o["complained"]]
    elif only == "bounced":
        out = [o for o in out if o["bounced"]]
    return {"campaign": {"id": str(c.id), "name": c.name or c.subject}, "recipients": out}


@router.get("/campaigns/engagement")
async def campaigns_engagement(
    _: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Bounced + unsubscribed/suppressed totals for the Settings card: across ALL
    campaigns, and for the most recent sent campaign."""
    all_sent = int((await db.scalar(select(func.count(CommsRecipient.id)).where(
        CommsRecipient.organisation_id == club.id, CommsRecipient.status == "sent"))) or 0)
    all_ev = (await db.execute(
        select(_EV_BOUNCE.label("b"), _EV_UNSUB.label("u"))
        .where(EmailEvent.organisation_id == club.id))).one()
    all_block = {"sent": all_sent, "bounced": int(all_ev[0] or 0),
                 "unsub_supp": int(all_ev[1] or 0)}

    last = (await db.execute(select(CommsCampaign).where(
        CommsCampaign.organisation_id == club.id,
        CommsCampaign.status.in_(("sent", "sending", "error")),
    ).order_by(CommsCampaign.sent_at.desc().nullslast(),
               CommsCampaign.created_at.desc()).limit(1))).scalars().first()
    last_block = None
    if last is not None:
        eng = (await _campaign_engagement(db, [last.id])).get(str(last.id), {})
        last_block = {
            "id": str(last.id),
            "name": last.name or last.subject or "(no subject)",
            "subject": last.subject,
            "sent_at": last.sent_at.isoformat() if last.sent_at else None,
            "sent": eng.get("sent", int((last.stats or {}).get("sent", 0) or 0)),
            "bounced": eng.get("bounced", 0),
            "unsub_supp": eng.get("unsub_supp", 0),
        }
    return {"all": all_block, "last": last_block}


class CampaignIn(BaseModel):
    subject: str = ""
    name: Optional[str] = None
    description: Optional[str] = None
    preheader: Optional[str] = None
    body_html: str = ""
    audience: Optional[dict] = None
    utm: Optional[dict] = None
    template_id: Optional[str] = None


_PERTH = ZoneInfo("Australia/Perth")


def _auto_campaign_name(subject: str, when: datetime) -> str:
    """Auto name for an unnamed Email: subject + a -DDMM-HH:MM timestamp in
    Perth time, e.g. 'Announcement' → 'Announcement-2605-10:30'. The club reads
    this, so it is the club's own day-first date and local clock, not UTC.
    Falls back to 'Email'."""
    base = (subject or "").strip() or "Email"
    # The caller passes a UTC-aware `now`; guard a naive value as UTC too.
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    local = when.astimezone(_PERTH)
    return f"{base}-{local.strftime('%d%m-%H:%M')}"


def _parse_template_id(raw: Optional[str]):
    if not raw:
        return None
    try:
        return uuid.UUID(str(raw))
    except (ValueError, TypeError):
        return None


@router.post("/campaigns")
async def create_campaign(
    data: CampaignIn,
    user: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    c = CommsCampaign(
        organisation_id=club.id,
        subject=(data.subject or "").strip(),
        name=(data.name or "").strip() or None,
        description=(data.description or "").strip() or None,
        preheader=(data.preheader or None),
        body_html=data.body_html or "",
        audience=data.audience or {"type": "all"},
        utm=data.utm or {},
        template_id=_parse_template_id(data.template_id),
        status="draft",
        created_by=user.id,
        stats={},
    )
    db.add(c)
    await db.commit()
    return _campaign_out(c)


@router.get("/campaigns/{campaign_id}")
async def get_campaign(
    campaign_id: str,
    _: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    c = await _campaign_or_404(db, club, campaign_id)
    eng = await _campaign_engagement(db, [c.id])
    clubs = await _campaign_club_counts(db, c.id)
    return _campaign_out(c, engagement=_engagement_block(c, eng), club_stats=clubs)


@router.patch("/campaigns/{campaign_id}")
async def update_campaign(
    campaign_id: str,
    data: CampaignIn,
    _: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    c = await _campaign_or_404(db, club, campaign_id)
    if c.status != "draft":
        raise HTTPException(status_code=409, detail="Only draft campaigns can be edited")
    c.subject = (data.subject or "").strip()
    if data.name is not None:
        c.name = (data.name or "").strip() or None
    if data.description is not None:
        c.description = (data.description or "").strip() or None
    c.preheader = data.preheader or None
    c.body_html = data.body_html or ""
    if data.audience is not None:
        c.audience = data.audience
    if data.utm is not None:
        c.utm = data.utm
    if data.template_id is not None:
        c.template_id = _parse_template_id(data.template_id)
    c.updated_at = datetime.now(timezone.utc)
    await db.commit()
    return _campaign_out(c)


@router.delete("/campaigns/{campaign_id}")
async def delete_campaign(
    campaign_id: str,
    _: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    c = await _campaign_or_404(db, club, campaign_id)
    if c.status == "sending":
        raise HTTPException(status_code=409, detail="Can't delete a campaign while it's sending")
    if (c.audience or {}).get("type") == "sequence":
        # The record of one step of an automated Campaign: deleting it would take the recipient rows,
        # and so the history of who was emailed, with it.
        raise HTTPException(status_code=409, detail="This email was sent by a campaign, which keeps its history.")
    await db.delete(c)
    await db.commit()
    return {"status": "ok"}


class TestSend(BaseModel):
    email: str


@router.post("/campaigns/{campaign_id}/test")
async def send_test(
    campaign_id: str,
    data: TestSend,
    _: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    c = await _campaign_or_404(db, club, campaign_id)
    email = _norm_email(data.email)
    if not email:
        raise HTTPException(status_code=422, detail="A valid email is required")
    _, _, _, footer = _sender(club)
    # Synthetic unsubscribe token (no contact yet) — the public route handles a
    # missing contact gracefully, so the test still shows a real working link.
    unsub = _unsub_url(_unsub_token(club.id, uuid.uuid4()))
    # In the BetterCricket marketing context, render {{club}} etc. the way the real
    # send will: use the FIRST actual recipient of this campaign's audience (their
    # own linked club), falling back to a real directory club, then a labelled
    # sample only if there's nothing to show.
    extra = None
    if org_is_outreach(club):
        audience = await _resolve_audience(db, club, c.audience or {"type": "all"})
        if audience:
            first = audience[0]
            mc = await db.get(MarketingClub, first.marketing_club_id) if first.marketing_club_id else None
            extra = await _send_vars(db, first, mc)
        if not extra:
            extra = await _sample_dir_vars(db, club)
    msg = _render(club, c, email=email, name=None, unsub_url=unsub, footer=footer, extra_vars=extra)
    # A test is delivered identically to the real email (no [TEST] prefix); it just
    # goes only to the address entered here.
    res = await get_email_provider().send(msg)
    if not res.ok:
        raise HTTPException(status_code=502, detail=f"Test send failed: {res.error}")
    return {"status": "ok", "live": get_email_provider().name != "console"}


@router.post("/campaigns/{campaign_id}/send")
async def send_campaign(
    campaign_id: str,
    user: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    c = await _campaign_or_404(db, club, campaign_id)
    if c.status != "draft":
        raise HTTPException(status_code=409, detail=f"Campaign already {c.status}")
    if not (c.subject or "").strip():
        raise HTTPException(status_code=422, detail="Add a subject before sending")
    # An audience must be deliberately chosen — never fall back to "all" on send.
    atype = (c.audience or {}).get("type")
    if atype not in ("all", "segment", "saved_list", "list", "squad"):
        raise HTTPException(status_code=422, detail="Choose an audience before sending")
    contacts = await _resolve_audience(db, club, c.audience)
    if not contacts:
        raise HTTPException(status_code=422, detail="No subscribed contacts match this audience")

    # Sending guards: a suspended club or one whose bounce/complaint rate has
    # tripped the breaker is refused outright (don't even queue). A club that has
    # merely reached its daily cap is allowed — the send loop sends what today's
    # allowance covers and defers the rest to tomorrow (auto-resumed).
    pf = await comms_limits.preflight(db, club)
    if getattr(club, "ses_tenant_paused", False):
        raise HTTPException(status_code=403, detail=pf["blocked"] or
                            "This club's SES tenant is paused — sending is on hold.")
    if pf["tier"] == comms_limits.TIER_SUSPENDED:
        raise HTTPException(status_code=403, detail=pf["blocked"] or
                            "Sending is suspended for this club pending review.")
    if pf["breaker_reason"]:
        raise HTTPException(status_code=403,
                            detail=f"Sending is paused: {pf['breaker_reason']}. "
                                   "Contact BetterCricket to review.")
    if pf["account_remaining"] <= 0:
        raise HTTPException(status_code=429,
                            detail="The platform's daily send limit is reached — try again tomorrow.")

    for ct in contacts:
        db.add(CommsRecipient(
            campaign_id=c.id, organisation_id=club.id, contact_id=ct.id,
            email=ct.email, name=ct.name, status="queued",
        ))
    c.status = "sending"
    # Auto-name an unnamed Email at send: subject + -MMDD-HH:MM.
    if not (c.name or "").strip():
        c.name = _auto_campaign_name(c.subject, datetime.now(timezone.utc))
    c.stats = {"recipients": len(contacts), "sent": 0, "failed": 0, "deferred": 0}
    c.error = None
    await db.commit()

    task = asyncio.create_task(_run_send(str(c.id), str(club.id)))
    _SEND_TASKS.add(task)
    task.add_done_callback(_SEND_TASKS.discard)
    # What the club should expect: today's allowance goes now, the rest waits for
    # the daily resume job (comms_limits.next_resume_at). Without this a capped
    # club believed an urgent reminder had gone to everyone.
    sending_now = min(len(contacts), max(0, pf["allowance"]))
    return {"status": "sending", "recipients": len(contacts),
            "sending_now": sending_now, "deferred": len(contacts) - sending_now,
            "next_batch_at": comms_limits.next_resume_at().isoformat(),
            "allowance": pf["allowance"], "daily_cap": pf["daily_cap"],
            "sent_today": pf["sent_today"],
            "live": get_email_provider().name != "console"}


@router.get("/campaigns/{campaign_id}/status")
async def campaign_status(
    campaign_id: str,
    _: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    c = await _campaign_or_404(db, club, campaign_id)
    return {"status": c.status, "stats": c.stats or {}, "error": c.error}


async def _run_send(campaign_id: str, org_id: str) -> None:
    """Detached send loop. Reads recipient data first, performs the provider
    sends concurrently OUTSIDE the session (async sessions aren't concurrency
    safe), then writes results back sequentially.

    Daily-cap aware: only today's remaining allowance (the tighter of the club
    cap and the account ceiling) is sent now; the overflow is marked ``deferred``
    and the campaign stays ``sending`` so the daily resume job finishes it
    tomorrow. Every provider send is paced through the account-wide rate limiter
    so we stay under the AWS per-second ceiling across all clubs at once."""
    try:
        async with async_session_maker() as s:
            camp = await s.get(CommsCampaign, uuid.UUID(campaign_id))
            org = await s.get(Organisation, uuid.UUID(org_id))
            if not camp or not org or camp.status != "sending":
                return
            _, _, _, footer = _sender(org)
            # Both 'queued' (first run) and 'deferred' (resumed) are sendable;
            # oldest first so a deferred batch keeps its place in line.
            recips = (await s.execute(select(CommsRecipient).where(
                CommsRecipient.campaign_id == camp.id,
                CommsRecipient.status.in_(("queued", "deferred")),
            ).order_by(CommsRecipient.created_at))).scalars().all()
            # Cap to today's allowance; defer the rest to tomorrow.
            allowance = await comms_limits.send_allowance(s, org)
            deferred_rows = recips[allowance:] if allowance < len(recips) else []
            recips = recips[:allowance]
            deferred_count = len(deferred_rows)
            if deferred_rows:
                await s.execute(
                    update(CommsRecipient)
                    .where(CommsRecipient.id.in_([r.id for r in deferred_rows]))
                    .values(status="deferred"))
                await s.commit()
            if not recips:
                # Nothing sendable today (cap already spent) — leave the campaign
                # 'sending' with its deferred tally; the resume job picks it up.
                st = dict(camp.stats or {})
                st["deferred"] = deferred_count
                camp.stats = st
                await s.commit()
                logger.info("BetterComms: campaign %s deferred all %d (cap reached)",
                            campaign_id, deferred_count)
                return
            # Per-recipient directory vars (club / association / utm_code) for any
            # contact exported from the Clubs Directory — one batched lookup.
            mc_vars: dict = {}
            cids = [r.contact_id for r in recips if r.contact_id]
            if cids:
                # Outer join so a contact with no directory club still gets its own
                # per-contact merge_vars overrides applied.
                rows_v = (await s.execute(
                    select(CommsContact.id, CommsContact.merge_vars, MarketingClub)
                    .outerjoin(MarketingClub, MarketingClub.id == CommsContact.marketing_club_id)
                    .where(CommsContact.id.in_(cids))
                )).all()
                # One batched read of every recipient club's trial window, rather
                # than a query per recipient. A directory club with no trial (or
                # never onboarded) still gets an entry, so {{trial_days_left}}
                # renders blank instead of going out as a raw token.
                trial_by_club = await club_trial_window.vars_by_marketing_club(
                    s, [mc for _, _, mc in rows_v if mc is not None])
                # And their teaser link / picture, in one read as well.
                teaser_by_club = await club_teaser_images.vars_by_marketing_club(
                    s, [mc for _, _, mc in rows_v if mc is not None])
                page_by_club = await club_page_images.vars_by_club_ids(
                    s, [mc.id for _, _, mc in rows_v if mc is not None])
                signup_by_club = await club_trial_signup.vars_by_club_ids(
                    s, [mc.id for _, _, mc in rows_v if mc is not None])
                for cid, ov, mc in rows_v:
                    merged = _contact_vars(
                        mc, ov,
                        {**trial_by_club.get(mc.id, club_trial_window.BLANK_TRIAL_VARS),
                         **teaser_by_club.get(mc.id, club_teaser_images.BLANK_TEASER_VARS),
                         **page_by_club.get(mc.id, club_page_images.BLANK_VARS),
                         **signup_by_club.get(mc.id, club_trial_signup.BLANK_VARS)}
                        if mc is not None else None)
                    if merged:
                        mc_vars[cid] = merged
            # Snapshot to plain data so the network phase touches no ORM objects.
            jobs = [{
                "rid": r.id,
                "email": r.email,
                "name": r.name,
                "unsub": _unsub_url(_unsub_token(org.id, r.contact_id or r.id, camp.id)),
                "vars": mc_vars.get(r.contact_id, {}),
            } for r in recips]
            # Pre-render every message while we still hold the org (pure CPU).
            messages = {
                j["rid"]: _render(org, camp, email=j["email"], name=j["name"],
                                  unsub_url=j["unsub"], footer=footer, extra_vars=j["vars"])
                for j in jobs
            }

        provider = get_email_provider()
        sem = asyncio.Semaphore(6)

        async def _send_one(rid, msg):
            async with sem:
                # Pace under the account-wide SES rate ceiling before every send,
                # so all clubs sending at once still can't exceed AWS's per-second
                # limit. The concurrency cap (sem) and the rate cap compose.
                await send_limiter.acquire()
                res = await provider.send(msg)
                return rid, res

        results = await asyncio.gather(*[_send_one(rid, m) for rid, m in messages.items()])

        sent = failed = 0
        async with async_session_maker() as s:
            now = datetime.now(timezone.utc)
            for rid, res in results:
                r = await s.get(CommsRecipient, rid)
                if not r:
                    continue
                if res.ok:
                    r.status = "sent"
                    r.provider_message_id = res.message_id
                    r.sent_at = now
                    sent += 1
                else:
                    r.status = "failed"
                    r.error = (res.error or "")[:500]
                    failed += 1
            camp = await s.get(CommsCampaign, uuid.UUID(campaign_id))
            if camp:
                # Cumulative tallies across runs (a resumed campaign adds to what
                # earlier runs already sent). Recompute from the recipient rows so
                # the numbers stay right regardless of how many resume passes ran.
                totals = (await s.execute(select(
                    func.count(CommsRecipient.id),
                    func.count(CommsRecipient.id).filter(CommsRecipient.status == "sent"),
                    func.count(CommsRecipient.id).filter(CommsRecipient.status == "failed"),
                    func.count(CommsRecipient.id).filter(CommsRecipient.status == "deferred"),
                ).where(CommsRecipient.campaign_id == camp.id))).one()
                total_all, total_sent, total_failed, total_deferred = (int(x) for x in totals)
                camp.stats = {"recipients": total_all, "sent": total_sent,
                              "failed": total_failed, "deferred": total_deferred}
                if total_deferred > 0:
                    # More to go tomorrow — stay 'sending' so the resume job finds it.
                    camp.status = "sending"
                else:
                    camp.status = "sent"
                    camp.sent_at = now
                    if total_failed and not total_sent:
                        camp.status = "error"
                        camp.error = "All sends failed — check the email provider configuration."
            # Reflect a marketing-outreach send back onto the directory: any club
            # whose exported contact was just sent to is flagged emailed_via=
            # 'campaign' so it isn't re-exported. No-op for ordinary club sends
            # (those contacts have no marketing_club_id).
            await s.execute(text("""
                UPDATE marketing_clubs SET emailed_at = :now, emailed_via = 'campaign',
                       updated_at = NOW()
                WHERE emailed_at IS NULL AND id IN (
                    SELECT cc.marketing_club_id FROM comms_recipients r
                    JOIN comms_contacts cc ON cc.id = r.contact_id
                    WHERE r.campaign_id = :cid AND r.status = 'sent'
                      AND cc.marketing_club_id IS NOT NULL)
            """), {"now": now, "cid": uuid.UUID(campaign_id)})
            # Which officers a marketing-outreach send actually reached, per
            # club — the input to the rescore below, so a send moves the club's
            # engagement score straight away rather than at the nightly sweep.
            sent_officers = (await s.execute(text("""
                SELECT DISTINCT cc.marketing_club_id, mcc.id
                FROM comms_recipients r
                JOIN comms_contacts cc ON cc.id = r.contact_id
                JOIN marketing_club_contacts mcc
                  ON mcc.marketing_club_id = cc.marketing_club_id
                 AND lower(mcc.email) = lower(cc.email)
                WHERE r.campaign_id = :cid AND r.status = 'sent'
                  AND cc.marketing_club_id IS NOT NULL
            """), {"cid": uuid.UUID(campaign_id)})).all()
            await s.commit()
        by_club: dict = {}
        for club_id, contact_id in sent_officers:
            by_club.setdefault(club_id, []).append(contact_id)
        # A send is a real signal, so rescore each club it reached and re-check
        # the pipeline promotion right now rather than waiting for the nightly
        # sweep. (This used to route through the retired external-CRM exporter,
        # which cached the score only as a side effect of pushing; the rescore is
        # the whole point and is called directly.)
        for club_id in by_club:
            try:
                async with async_session_maker() as s:
                    mc = await s.get(MarketingClub, club_id)
                    if mc is None:
                        continue
                    org_row = (await s.get(
                        Organisation, mc.existing_org_id,
                        options=[selectinload(Organisation.module_subscriptions)])
                        if mc.existing_org_id else None)
                    await crm_service.sync_engagement_promotion(s, mc, org_row)
                    await s.commit()
            except Exception:  # noqa: BLE001 - a CRM hiccup must never affect the send
                logger.exception("engagement rescore failed for club %s", club_id)
        logger.info("BetterComms: campaign %s sent=%d failed=%d", campaign_id, sent, failed)
    except Exception as e:  # never let the task die silently
        logger.error("BetterComms send failed for %s: %s", campaign_id, e, exc_info=True)
        try:
            async with async_session_maker() as s:
                camp = await s.get(CommsCampaign, uuid.UUID(campaign_id))
                if camp:
                    camp.status = "error"
                    camp.error = f"Unexpected error: {e}"
                    await s.commit()
        except Exception:
            pass


async def resume_deferred_campaigns() -> int:
    """Re-dispatch campaigns that still have deferred recipients (daily job).

    Runs after the AWS quota window rolls over, so each club gets a fresh daily
    allowance. Re-uses ``_run_send`` per campaign, which re-caps to the new
    allowance and defers anything still over — so a very large campaign drains
    over several days without ever breaching a cap. Returns the number of
    campaigns it kicked."""
    kicked = 0
    async with async_session_maker() as s:
        rows = (await s.execute(text("""
            SELECT DISTINCT c.id, c.organisation_id
            FROM comms_campaigns c
            JOIN comms_recipients r ON r.campaign_id = c.id
            WHERE c.status = 'sending' AND r.status = 'deferred'
        """))).all()
    for cid, org_id in rows:
        try:
            await _run_send(str(cid), str(org_id))
            kicked += 1
        except Exception as e:
            logger.error("BetterComms resume failed for %s: %s", cid, e, exc_info=True)
    if kicked:
        logger.info("BetterComms: resumed %d deferred campaign(s)", kicked)
    return kicked


# ─── Sending limits + tier-increase request ──────────────────────────────────

def _limit_request_out(r: CommsLimitRequest) -> dict:
    return {
        "id": str(r.id),
        "current_tier": r.current_tier,
        "requested_tier": r.requested_tier,
        "requested_cap": r.requested_cap,
        "reason": r.reason,
        "status": r.status,
        "requested_at": r.requested_at.isoformat() if r.requested_at else None,
        "decided_at": r.decided_at.isoformat() if r.decided_at else None,
        "decision_note": r.decision_note,
    }


@router.get("/limits")
async def get_limits(
    _: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """The club's current sending tier, today's usage, deliverability and any open
    request — powers the 'Sending limits' card in BetterComms settings."""
    pf = await comms_limits.preflight(db, club)
    open_req = (await db.execute(select(CommsLimitRequest).where(
        CommsLimitRequest.organisation_id == club.id,
        CommsLimitRequest.status == "pending",
    ).order_by(CommsLimitRequest.requested_at.desc()))).scalars().first()
    history = (await db.execute(select(CommsLimitRequest).where(
        CommsLimitRequest.organisation_id == club.id,
    ).order_by(CommsLimitRequest.requested_at.desc()).limit(10))).scalars().all()
    return {
        **pf,
        "next_batch_at": comms_limits.next_resume_at().isoformat(),
        "can_request": pf["tier"] == comms_limits.TIER_SANDBOX and open_req is None,
        "open_request": _limit_request_out(open_req) if open_req else None,
        "history": [_limit_request_out(r) for r in history],
    }


class LimitRequestIn(BaseModel):
    reason: Optional[str] = None
    requested_cap: Optional[int] = None


@router.post("/limits/request")
async def request_limit_increase(
    data: LimitRequestIn,
    user: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """A club asks BetterCricket to lift it out of the sandbox. Queues a
    super-admin decision and records telemetry. One open request at a time.

    Production sending is a paid-only feature: a club trialling BetterAdmin
    (self-serve trial registration, Phase 11 — see
    docs/self-serve-trial-onboarding-plan.md) can't request it, and is invited
    to subscribe instead. get_current_club eager-loads module_subscriptions,
    so this is safe without a fresh query."""
    comms_sub = next((s for s in (club.module_subscriptions or []) if s.module_key == MODULE_COMMS), None)
    if comms_sub is not None and comms_sub.status == STATUS_TRIAL:
        raise HTTPException(
            status_code=402,
            detail=(
                "Production sending limits are only available to subscribers. "
                "BetterAdmin is currently on trial for this club — subscribe to "
                "BetterAdmin to request production sending."
            ),
        )

    tier = comms_limits.normalise_tier(getattr(club, "comms_tier", None))
    if tier == comms_limits.TIER_PRODUCTION:
        raise HTTPException(status_code=409, detail="This club is already on the production tier.")
    if tier == comms_limits.TIER_SUSPENDED:
        raise HTTPException(status_code=409,
                            detail="Sending is suspended pending review — contact BetterCricket directly.")
    existing = (await db.execute(select(CommsLimitRequest).where(
        CommsLimitRequest.organisation_id == club.id,
        CommsLimitRequest.status == "pending",
    ))).scalars().first()
    if existing:
        raise HTTPException(status_code=409, detail="A request is already pending review.")

    req = CommsLimitRequest(
        organisation_id=club.id, current_tier=tier,
        requested_tier=comms_limits.TIER_PRODUCTION,
        requested_cap=(int(data.requested_cap) if data.requested_cap else None),
        reason=(data.reason or "").strip() or None,
        requested_by=user.id,
    )
    db.add(req)
    await db.flush()
    # Telemetry (uniform across every club→BC request).
    metrics = await comms_limits.deliverability_metrics(db, club.id)
    ev = await club_requests.add_request_event(
        db, org_id=club.id, request_type="comms_tier_increase",
        summary=f"BetterComms: {club.name} requests production sending limit",
        detail={"reason": req.reason, "requested_cap": req.requested_cap,
                "current_tier": tier, "metrics": metrics},
        source="bettercomms", requested_by=user.id,
        ref_table="comms_limit_requests", ref_id=req.id)
    await db.commit()
    return {"status": "pending", "request": _limit_request_out(req)}


# ─── Settings ────────────────────────────────────────────────────────────────

@router.get("/settings")
async def get_settings(
    _: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    total = (await db.execute(select(func.count(CommsContact.id)).where(
        CommsContact.organisation_id == club.id, CommsContact.subscribed.is_(True),
        CommsContact.bounced.is_(False),
    ))).scalar_one()
    return {
        "from_name": club.comms_from_name or club.name,
        "reply_to": club.comms_reply_to or club.contact_email or "",
        "sender_footer": club.comms_sender_footer or "",
        # The From local-part (before the @) and the full address it resolves to,
        # so the Settings screen can show a live "from x@domain" preview.
        "from_local": club.comms_from_local or "",
        "from_address": _from_address(club),
        # Auto-remove unsubscribed/bounced contacts from all lists (default on).
        "auto_remove_unsubscribed": bool(club.comms_auto_remove_unsubscribed),
        "provider": provider_status(),
        "subscribed_contacts": total,
    }


class SettingsIn(BaseModel):
    from_name: Optional[str] = None
    reply_to: Optional[str] = None
    sender_footer: Optional[str] = None
    from_local: Optional[str] = None
    auto_remove_unsubscribed: Optional[bool] = None


@router.put("/settings")
async def update_settings(
    data: SettingsIn,
    _: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    org = await db.get(Organisation, club.id)
    if data.from_name is not None:
        org.comms_from_name = data.from_name.strip() or None
    if data.reply_to is not None:
        rt = data.reply_to.strip()
        if rt and not _EMAIL_RE.match(rt.lower()):
            raise HTTPException(status_code=422, detail="Reply-to must be a valid email")
        org.comms_reply_to = rt or None
    if data.sender_footer is not None:
        org.comms_sender_footer = data.sender_footer.strip() or None
    if data.from_local is not None:
        # Sanitise to valid local-part chars; blank reverts to the slug default.
        cleaned = re.sub(r"[^a-z0-9._-]", "", (data.from_local or "").strip().lower())
        org.comms_from_local = cleaned or None
    if data.auto_remove_unsubscribed is not None:
        org.comms_auto_remove_unsubscribed = bool(data.auto_remove_unsubscribed)
    await db.commit()
    return {"status": "ok", "from_address": _from_address(org)}


class TestEmailIn(BaseModel):
    email: str


@router.post("/test-email")
async def send_test_email(
    data: TestEmailIn,
    _: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Send a one-off test email to an address, in the current club/context, via the
    active provider. The way a club admin (or super admin) checks the setup works."""
    email = _norm_email(data.email)
    if not email:
        raise HTTPException(status_code=422, detail="A valid email is required")
    from_name, from_email, reply_to, footer = _sender(club)
    unsub = _unsub_url(_unsub_token(club.id, uuid.uuid4()))
    body = ("<p>This is a test email from BetterComms.</p>"
            "<p>If you can read this, sending is working for "
            f"<strong>{html_lib.escape(club.name or 'your club')}</strong>.</p>")
    subject, html, text = _render_parts(
        club, subject="BetterComms test email", body_html=body, utm={},
        email=email, name=None, unsub_url=unsub, footer=footer)
    msg = EmailMessage(
        to_email=email, subject=subject, html=html, text=text,
        from_email=from_email, from_name=from_name, reply_to=reply_to,
        headers={"List-Unsubscribe": f"<{unsub}>",
                 "List-Unsubscribe-Post": "List-Unsubscribe=One-Click"},
        configuration_set=(_ses_config_set(club) or None),
        tenant=_ses_tenant(club))
    res = await get_email_provider().send(msg)
    if not res.ok:
        raise HTTPException(status_code=502, detail=f"Test send failed: {res.error}")
    live = get_email_provider().name != "console"
    return {"status": "ok", "live": live, "provider": get_email_provider().name,
            "from_address": from_email}


@router.get("/ses-status")
async def ses_status(
    user: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    """Non-secret SES / provider status for the super-admin panel. Credentials live
    in server config and are never returned — only whether they're configured."""
    s = settings
    return {
        "provider": (s.email_provider or "console").strip().lower(),
        "live": email_is_live(),
        "from_address": s.email_from_address,
        "ses": {
            "region": s.ses_region,
            "access_key_configured": bool((s.ses_access_key_id or "").strip()
                                          and (s.ses_secret_access_key or "").strip()),
            "club_domain": s.ses_club_domain,
            "marketing_domain": s.ses_marketing_domain,
            "configuration_set": (s.ses_configuration_set or "").strip() or None,
            "configuration_set_transactional": (s.ses_configuration_set_transactional or "").strip() or None,
            "sns_signature_verification": bool(s.ses_sns_verify_signatures),
            "event_webhook_token_set": bool((s.ses_event_token or "").strip()),
        },
        # Per-club SES tenants (multi-tenancy).
        "tenants": {
            "provisioning_configured": ses_tenants.provisioning_configured(),
            "sends_enabled": bool(s.ses_tenant_sends_enabled),
            "provisioned_clubs": int((await db.execute(select(func.count(Organisation.id)).where(
                Organisation.ses_tenant_provisioned_at.isnot(None)))).scalar() or 0),
            "paused_clubs": int((await db.execute(select(func.count(Organisation.id)).where(
                Organisation.ses_tenant_paused.is_(True)))).scalar() or 0),
        },
        # Back-compat flag for the current UI panel.
        "tenants_enabled": ses_tenants.provisioning_configured(),
    }


@router.post("/ses/provision-tenants")
async def provision_tenants(
    all: bool = False,
    user: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    """Backfill SES tenants across clubs (super admin). Default only provisions
    clubs without a tenant yet; ``all=true`` re-runs the resource associations for
    every club (safe / idempotent)."""
    return await ses_tenants.provision_all(db, only_unprovisioned=not all)


# ─── Context: club vs BetterCricket marketing (super admin) ──────────────────
#
# BetterComms is scoped to the acted-as org (get_current_club), so a super admin
# already manages a club's comms by switching into that club. BetterCricket's own
# Clubs Directory campaigns live on a dedicated "outreach" org (a normal
# organisations row flagged is_marketing_outreach). These endpoints let the
# BetterComms UI surface that outreach org as a first-class choice — switch into
# it with the existing act-as-club mechanism — instead of hunting for it in the
# generic club switcher. Non-super admins see only their own club.

@router.get("/context")
async def comms_context(
    user: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    membership = (await db.execute(
        select(ClubMembership).where(ClubMembership.user_id == user.id)
    )).scalar_one_or_none()
    is_super = bool(membership and membership.role == "super_admin")

    out = {
        "is_super": is_super,
        "current": {
            "id": str(club.id),
            "name": club.name,
            "is_marketing": org_is_outreach(club),
        },
        "marketing_org": None,
    }
    if is_super:
        mk = await get_outreach_org(db)
        if mk:
            out["marketing_org"] = {"id": str(mk.id), "name": mk.name}
    return out


class DesignateMarketingOrg(BaseModel):
    organisation_id: str


@router.post("/marketing-org")
async def set_marketing_org(
    data: DesignateMarketingOrg,
    user: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    """Super-admin: designate which org runs BetterCricket's Clubs Directory
    campaigns. Clears any previous holder first so at most one org is flagged
    (the partial unique index would otherwise reject two true rows)."""
    try:
        target_id = uuid.UUID(data.organisation_id)
    except ValueError:
        raise HTTPException(status_code=422, detail="Invalid organisation id")
    target = await db.get(Organisation, target_id)
    if not target:
        raise HTTPException(status_code=404, detail="Organisation not found")
    await db.execute(
        update(Organisation)
        .where(Organisation.is_marketing_outreach.is_(True),
               Organisation.id != target_id)
        .values(is_marketing_outreach=False))
    target.is_marketing_outreach = True
    await db.commit()
    return {"status": "ok", "marketing_org": {"id": str(target.id), "name": target.name}}


@router.post("/marketing-org/ensure")
async def ensure_marketing_org(
    user: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    """Designate the BetterCricket marketing org, creating a dedicated platform
    org if none exists yet. The outreach org is NOT a real cricket club — turning
    a club into it would co-mingle their audiences — so when nothing is designated
    we mint a dedicated 'BetterCricket' org and flag it. Idempotent: returns the
    existing one if already set."""
    existing = await get_outreach_org(db)
    if existing:
        return {"status": "ok", "created": False,
                "marketing_org": {"id": str(existing.id), "name": existing.name}}
    base = slug = "bettercricket-marketing"
    n = 1
    while await db.scalar(select(Organisation.id).where(Organisation.slug == slug)):
        n += 1
        slug = f"{base}-{n}"
    # Not a real club: a fresh uuid (never synced against Cricket Australia) and
    # is_active False so it stays off public club listings; the super admin reaches
    # it via this context bar / the club switcher, not a login.
    org = Organisation(id=uuid.uuid4(), name="BetterCricket Marketing", slug=slug,
                       is_active=False, is_marketing_outreach=True)
    db.add(org)
    await db.commit()
    await db.refresh(org)
    return {"status": "ok", "created": True,
            "marketing_org": {"id": str(org.id), "name": org.name}}


# ─── Deliverability: suppression + event history (Phase 1) ───────────────────

@router.get("/suppressions")
async def list_suppressions(
    _: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Addresses on the global suppression list that are in THIS club's contacts —
    so a club sees which of its own people are blocked (hard bounce / complaint /
    manual) and why, without seeing other clubs' lists."""
    rows = (await db.execute(
        select(EmailSuppression.email, EmailSuppression.reason,
               EmailSuppression.detail, EmailSuppression.created_at)
        .where(exists().where(
            func.lower(CommsContact.email) == func.lower(EmailSuppression.email),
            CommsContact.organisation_id == club.id))
        .order_by(EmailSuppression.created_at.desc())
    )).all()
    return [{
        "email": r.email, "reason": r.reason, "detail": r.detail,
        "created_at": r.created_at.isoformat() if r.created_at else None,
    } for r in rows]


@router.delete("/suppressions")
async def delete_suppression(
    email: str,
    _: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Un-suppress an address (the member fixed their mailbox). Removes the global
    row and clears this club's per-contact bounced / complained flags so they can
    be emailed again."""
    e = _norm_email(email)
    if not e:
        raise HTTPException(status_code=422, detail="A valid email is required")
    from app.services import privacy_email
    if await privacy_email.is_removed_address(e, db):
        raise HTTPException(status_code=409, detail=(
            "This person asked to be removed and is never emailed. "
            "Contact BetterSports support if that has changed."))
    removed = await suppress.remove_suppression(db, e)
    await db.execute(
        update(CommsContact)
        .where(CommsContact.organisation_id == club.id,
               func.lower(CommsContact.email) == e)
        .values(bounced=False, bounced_at=None, complained=False, complained_at=None))
    await db.commit()
    logger.info("BetterComms: un-suppressed %s for org %s (removed=%d)", e, club.id, removed)
    return {"status": "ok", "removed": removed}


@router.get("/merge-variables")
async def merge_variables(
    _: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """The merge variables a template can use. The club/association/utm_code set
    only resolves for BetterCricket Clubs Directory contacts, so the editor flags
    them and we report whether we're in that context."""
    return {"is_marketing": org_is_outreach(club), "variables": MERGE_VARIABLES}


@router.get("/contacts/{contact_id}")
async def get_contact(
    contact_id: str,
    _: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """One contact's full detail, including the Clubs Directory fields it was
    exported with and the resolved value of every merge variable for this person —
    so you can see exactly what {{club}}, {{utm_code}} etc. will become."""
    try:
        cid = uuid.UUID(contact_id)
    except ValueError:
        raise HTTPException(status_code=422, detail="Invalid contact id")
    c = await db.get(CommsContact, cid)
    if not c or c.organisation_id != club.id:
        raise HTTPException(status_code=404, detail="Contact not found")
    mc = await db.get(MarketingClub, c.marketing_club_id) if c.marketing_club_id else None
    mvars = _marketing_vars(mc)
    resolved = _resolved_vars(c, mc, club, await _trial_vars(db, mc))
    keys = _context_var_keys(club)
    # The full org-context set, resolved (possibly blank) for THIS contact — shown
    # the same way no matter how the contact was added.
    variables = {k: resolved.get(k, "") for k in keys if k != "unsubscribe_url"}
    if "unsubscribe_url" in keys:
        variables["unsubscribe_url"] = "(unique per recipient, added automatically)"
    return {
        "id": str(c.id), "email": c.email, "name": c.name, "source": c.source,
        "subscribed": c.subscribed, "bounced": c.bounced,
        "unsubscribed_at": c.unsubscribed_at.isoformat() if c.unsubscribed_at else None,
        "unsubscribe_reason": c.unsubscribe_reason,
        "unsubscribed_by": c.unsubscribed_by,
        "bounced_at": c.bounced_at.isoformat() if c.bounced_at else None,
        "complained": getattr(c, "complained", False), "excluded": c.excluded,
        "tags": c.tags or [],
        "marketing_club": ({
            "name": mc.name, "association": mvars.get("association", ""),
            "country": mc.country, "utm_code": mc.utm_code, "state": mc.state,
            "website": mc.website_url,
        } if mc else None),
        "variables": variables,
        # Which variables can be edited, and the raw per-contact override stored for
        # each (so the editor shows the override, not the resolved/derived value).
        # Only the keys the save actually keeps: the trial figures, teaser and club page links are computed and
        # show as read-only (auto), instead of offering a box whose value is silently thrown away.
        "editable": [k for k in keys if k in EDITABLE_MERGE_KEYS],
        "overrides": {k: (c.merge_vars or {}).get(k, "") for k in EDITABLE_MERGE_KEYS},
    }


@router.get("/contacts/{contact_id}/events")
async def contact_events(
    contact_id: str,
    _: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Recent delivery events for one contact (delivered / bounce / complaint …)."""
    try:
        cid = uuid.UUID(contact_id)
    except ValueError:
        raise HTTPException(status_code=422, detail="Invalid contact id")
    contact = await db.get(CommsContact, cid)
    if not contact or contact.organisation_id != club.id:
        raise HTTPException(status_code=404, detail="Contact not found")
    rows = (await db.execute(
        select(EmailEvent)
        .where(or_(EmailEvent.contact_id == cid,
                   func.lower(EmailEvent.email) == func.lower(contact.email)))
        .order_by(EmailEvent.created_at.desc())
        .limit(50)
    )).scalars().all()
    return [{
        "event_type": ev.event_type, "event_subtype": ev.event_subtype,
        "reason": ev.reason, "created_at": ev.created_at.isoformat() if ev.created_at else None,
    } for ev in rows]


# ─── Dynamic segments (Phase 2) ──────────────────────────────────────────────

def _segment_out(s: CommsSegment, member_count: int = None) -> dict:
    out = {
        "id": str(s.id), "name": s.name, "definition": s.definition or {},
        # A segment now carries the grouping a list did (Lists→Segments merge):
        # 'manual' vs 'auto' + an origin label for an auto-generated one.
        "source": getattr(s, "source", None) or "manual",
        "origin": getattr(s, "origin", None),
    }
    if member_count is not None:
        out["member_count"] = member_count      # size of the frozen STATIC set
    return out


async def _segment_static_ids(db: AsyncSession, segment_id) -> list:
    """The contact ids in a segment's frozen hand-picked (static) set."""
    return list((await db.execute(
        select(CommsSegmentMember.contact_id).where(CommsSegmentMember.segment_id == segment_id)
    )).scalars().all())


async def _segment_member_count(db: AsyncSession, segment_id) -> int:
    return int((await db.execute(
        select(func.count(CommsSegmentMember.id)).where(CommsSegmentMember.segment_id == segment_id)
    )).scalar_one() or 0)


def _seg_chunks(seq, n=5000):
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


async def _validate_contact_ids(db: AsyncSession, club: Organisation, raw_ids) -> list:
    """Keep only ids that are this club's own contacts — a draft static set (or a
    from-directory selection) arrives from a browser. Chunked so a whole filtered
    directory of ids is a handful of queries."""
    ids = set()
    for raw in (raw_ids or []):
        try:
            ids.add(uuid.UUID(str(raw)))
        except (ValueError, TypeError):
            continue
    if not ids:
        return []
    valid = set()
    for batch in _seg_chunks(list(ids)):
        valid |= set((await db.execute(select(CommsContact.id).where(
            CommsContact.organisation_id == club.id, CommsContact.id.in_(batch)))).scalars().all())
    return list(valid)


@router.get("/segments")
async def list_segments(
    _: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    rows = (await db.execute(
        select(CommsSegment).where(CommsSegment.organisation_id == club.id)
        .order_by(CommsSegment.name)
    )).scalars().all()
    return [_segment_out(s, member_count=await _segment_member_count(db, s.id)) for s in rows]


class SegmentIn(BaseModel):
    name: str
    definition: dict = {}
    # The frozen hand-picked set to preview the UNION against (preview/resolve
    # only — create/update ignore it, since static members are managed through
    # the dedicated member endpoints, immediate like a list's were).
    static_member_ids: Optional[List[str]] = None


def _reject_foreign_rules(club: Organisation, definition: dict) -> None:
    """Refuse to STORE a segment built on the directory fields outside the
    BetterCricket outreach org. The engine already fails such a segment closed on
    read, but a write is where a person is present to be told why — and it stops a
    segment that can only ever resolve to nobody from being saved and sent."""
    rules = (definition or {}).get("rules") or []
    fields = {str(r.get("field")) for r in rules if isinstance(r, dict)}
    if not comms_segments.directory_rules_allowed(club):
        bad = sorted(f for f in fields if f in comms_segments.DIRECTORY_FIELDS)
        if bad:
            raise HTTPException(
                status_code=422,
                detail=f"Not available for this club: {', '.join(bad)}")
    else:
        # The mirror: a club member-attribute field (membership type, tier,
        # squad, role, honour, playing, status) has no meaning in the outreach
        # Directory and must never be stored there.
        badm = sorted(f for f in fields if f in comms_segments.MEMBER_FIELDS)
        if badm:
            raise HTTPException(
                status_code=422,
                detail=f"Not available for the directory: {', '.join(badm)}")


@router.post("/segments")
async def create_segment(
    data: SegmentIn,
    _: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    name = (data.name or "").strip()
    if not name:
        raise HTTPException(status_code=422, detail="A segment name is required")
    _reject_foreign_rules(club, data.definition or {})
    seg = CommsSegment(organisation_id=club.id, name=name, definition=data.definition or {})
    db.add(seg)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=409, detail="A segment with that name already exists")
    await db.refresh(seg)
    return _segment_out(seg)


async def _segment_or_404(db: AsyncSession, club: Organisation, sid: str) -> CommsSegment:
    try:
        u = uuid.UUID(sid)
    except ValueError:
        raise HTTPException(status_code=422, detail="Invalid segment id")
    s = await db.get(CommsSegment, u)
    if not s or s.organisation_id != club.id:
        raise HTTPException(status_code=404, detail="Segment not found")
    return s


class OptOutSegmentIn(BaseModel):
    reason: str
    apply: bool = False
    expected_count: Optional[int] = None


@router.post("/segments/{segment_id}/opt-out-contacts")
async def opt_out_segment_contacts(
    segment_id: str,
    data: OptOutSegmentIn,
    user: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Opt out the contacts who are in this segment TODAY, on a club's behalf (the committee asked not to be
    emailed). Without ``apply`` it only counts and samples. With ``apply`` it needs the ``expected_count``
    the preview showed, so a segment that changed in between opts out nothing. Contacts added to those
    clubs later are not affected: they are new people."""
    seg = await _segment_or_404(db, club, segment_id)
    reason = (data.reason or "").strip()
    if len(reason) < 3 or len(reason) > comms_optout.MAX_REASON:
        raise HTTPException(status_code=422, detail=f"Say why, in a few words (up to {comms_optout.MAX_REASON} characters).")
    if not data.apply:
        return {**await comms_optout.preview(db, club, seg), "applied": False}
    if data.expected_count is None:
        raise HTTPException(status_code=422, detail="Preview first: say how many contacts you expect.")
    res = await comms_optout.apply(db, club, seg, user, reason, data.expected_count)
    if res.get("stale"):
        raise HTTPException(status_code=409, detail=f"This segment now has {res['contacts']} contacts to opt out, not {data.expected_count}. Nobody was changed. Preview it again.")
    return {**res, "applied": True}


@router.put("/segments/{segment_id}")
async def update_segment(
    segment_id: str,
    data: SegmentIn,
    _: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    seg = await _segment_or_404(db, club, segment_id)
    _reject_foreign_rules(club, data.definition or {})
    name = (data.name or "").strip()
    if name:
        seg.name = name
    seg.definition = data.definition or {}
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=409, detail="A segment with that name already exists")
    return _segment_out(seg)


@router.delete("/segments/{segment_id}")
async def delete_segment(
    segment_id: str,
    _: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    seg = await _segment_or_404(db, club, segment_id)
    await db.delete(seg)
    await db.commit()
    return {"status": "ok"}


@router.post("/segments/{segment_id}/duplicate")
async def duplicate_segment(
    segment_id: str,
    _: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Copy a segment whole — its definition (rules AND exclusions) AND its frozen
    static member set. Done server-side because the members live in
    comms_segment_members, which a client-side "create then re-add" would have to
    walk one contact at a time; a duplicate of a hand-picked all-contacts segment
    is the base a difference (…minus these segments) is built on."""
    src = await _segment_or_404(db, club, segment_id)
    name = await _unique_segment_name(db, club.id, f"{src.name} (copy)")
    copy = CommsSegment(organisation_id=club.id, name=name,
                        definition=src.definition or {"match": "all", "rules": []},
                        source=src.source, origin=src.origin)
    db.add(copy)
    await db.flush()
    members = await _segment_static_ids(db, src.id)
    db.add_all([CommsSegmentMember(segment_id=copy.id, contact_id=cid) for cid in members])
    await db.commit()
    await db.refresh(copy)
    return _segment_out(copy, member_count=len(members))


@router.post("/segments/preview")
async def preview_segment(
    data: SegmentIn,
    _: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Live count for an unsaved definition + draft static set (the UNION)."""
    await reconcile_contacts_from_directory(db, club)
    static = await _validate_contact_ids(db, club, data.static_member_ids)
    contacts = await comms_segments.resolve_contacts(db, club, data.definition or {}, static_ids=static,
                                                     sendable_only=False)
    return {
        "count": len(contacts),
        "sample": [{"email": c.email, "name": c.name} for c in contacts[:8]],
    }


def audience_figures(contacts, sendable=None) -> dict:
    """The readout under a segment or a list: how many match, how many can
    actually be emailed, and how many distinct clubs that reaches.

    Computed over the WHOLE audience, never the capped preview slice — the three
    numbers appear in one sentence, so a figure that silently stops at the cap
    would contradict the count beside it.

    A club is a contact's linked Clubs Directory row (``marketing_club_id``),
    which only a BetterCricket outreach contact has; a club's own members carry
    none, so the figure is 0 there and the screen simply doesn't draw it. Counted
    among the REACHABLE contacts only — the question is how many clubs an email
    would actually land at. Mirrors ``clubCount`` in
    frontend/src/pages/admin/clubhouse/crudShell.jsx, which is what the Lists
    screen computes from its own (uncapped) membership rows.
    """
    reachable = [c for c in contacts if (c.email or "").strip()]
    if sendable is not None:
        # A segment SCREEN lists everyone who matches, including people who opted out, so "reachable" is
        # narrowed to those who can be emailed. ``sendable`` is the set of ids ``comms_segments.sendable_ids``
        # let through. `clubs` keeps its meaning (where an email would land); `clubs_matching` is the clubs the
        # segment spans, which is what a person looking for an opted-out committee wants to see.
        reach = [c for c in reachable if c.id in sendable]
        return {
            "reachable": len(reach),
            "other_route": 0,
            "clubs": len({c.marketing_club_id for c in reach if c.marketing_club_id}),
            "clubs_matching": len({c.marketing_club_id for c in contacts if c.marketing_club_id}),
            "not_emailable": len(contacts) - len(reach),
            "unsubscribed": sum(1 for c in contacts if not c.subscribed),
        }
    return {
        "reachable": len(reachable),
        "other_route": 0,   # a comms contact always has an address; kept for shape
        "clubs": len({c.marketing_club_id for c in reachable if c.marketing_club_id}),
    }


@router.post("/segments/resolve")
async def resolve_segment(
    data: SegmentIn,
    _: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """The full matching audience for a definition, enriched with each contact's
    Clubs Directory fields — powers the searchable/filterable audience preview and
    its CSV export. The CONTACT LIST is capped for safety; every figure is exact,
    computed before the cap (see audience_figures)."""
    await reconcile_contacts_from_directory(db, club)
    static = await _validate_contact_ids(db, club, data.static_member_ids)
    # Everyone who MATCHES, including the unsubscribed, so a person who opted out is still found here and marked.
    contacts = await comms_segments.resolve_contacts(db, club, data.definition or {}, static_ids=static,
                                                     sendable_only=False)
    sendable = await comms_segments.sendable_ids(db, contacts)
    # Subscribed and otherwise fine, yet not sendable: the address is on the global suppression list.
    globally_suppressed = {c.id for c in contacts if c.subscribed and not c.bounced and not c.complained
                           and not c.excluded and c.id not in sendable}
    rows = contacts[:5000]
    mc_map = await _mc_map(db, rows)
    # The total sendable population, so the screen's two tiles ("in this segment"
    # / "not in this segment") are drawn from one universe and add up: out =
    # universe − count.
    universe = await comms_segments.sendable_universe(db, club)
    # The "not in this segment" tile is drawn from the SENDABLE population, so subtract only the sendable members.
    return {
        "count": len(contacts),
        "universe": universe,
        "out_count": max(0, universe - len(sendable)),
        # The FULL set of in-segment contact ids (ids only, not the capped rows
        # below). The screen partitions its OWN complete contact list into the
        # "in" and "not in" lists with this — deriving membership from the capped
        # `contacts` sample instead made those lists disagree with the exact
        # counts (a contact past the 5000 cap read as "not in" though it was in).
        "member_ids": [str(c.id) for c in contacts],
        **audience_figures(contacts, sendable),
        "contacts": [_contact_out(c, mc_map.get(c.marketing_club_id), suppressed=c.id in globally_suppressed) for c in rows],
    }


@router.get("/segments/{segment_id}/export.csv")
async def export_segment_csv(
    segment_id: str,
    _: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Download a saved segment's current audience as CSV — same columns as the
    Lists export. The segment re-evaluates on each download, so it always reflects
    who fits today."""
    seg = await _segment_or_404(db, club, segment_id)
    static = await _segment_static_ids(db, seg.id)
    contacts = await comms_segments.resolve_contacts(db, club, seg.definition or {}, static_ids=static,
                                                     _seen=frozenset({seg.id}))
    mc_map = await _mc_map(db, contacts)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Name", "Email", "Club", "Association", "UTM code", "State",
                "Website", "Subscribed"])
    for c in contacts:
        d = _dir_fields(c, mc_map.get(c.marketing_club_id))
        w.writerow([
            c.name or "", c.email or "", d["club"], d["association"],
            d["utm_code"], d["state"], d["website"],
            "yes" if c.subscribed else "no",
        ])
    fname = f"{_csv_safe_filename(seg.name)}.csv"
    return Response(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.get("/segments/options")
async def segment_options(
    _: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Option lists for the segment rule builder, so dropdowns use real values
    instead of guessed vocab. In the BetterCricket Clubs Directory context this
    returns the directory option lists (states, associations) and flags the
    builder to offer the directory field set instead of the club/player one."""
    if org_is_outreach(club):
        states = [s for (s,) in (await db.execute(
            select(MarketingClub.state)
            .join(CommsContact, CommsContact.marketing_club_id == MarketingClub.id)
            .where(CommsContact.organisation_id == club.id, MarketingClub.state.isnot(None))
            .distinct().order_by(MarketingClub.state)
        )).all() if s]
        assocs = [a for (a,) in (await db.execute(
            select(MarketingClub.association_name)
            .join(CommsContact, CommsContact.marketing_club_id == MarketingClub.id)
            .where(CommsContact.organisation_id == club.id, MarketingClub.association_name.isnot(None))
            .distinct().order_by(MarketingClub.association_name)
        )).all() if a]
        countries = [c for (c,) in (await db.execute(
            select(MarketingClub.country)
            .join(CommsContact, CommsContact.marketing_club_id == MarketingClub.id)
            .where(CommsContact.organisation_id == club.id, MarketingClub.country.isnot(None))
            .distinct().order_by(MarketingClub.country)
        )).all() if c]
        return {"context": "directory", "states": states, "associations": assocs,
                "countries": countries}

    teams = sorted(
        (await db.execute(select(Team).where(Team.organisation_id == club.id, Team.is_active.is_(True)))).scalars().all(),
        key=lambda t: natural_key(t.name),
    )
    # The directory-attribute vocab (Lists→Segments merge): the club's own
    # membership types + fee tiers + squads, so the new Active rule fields draw
    # real values rather than guessing. `directory.filter_options` is the same
    # season-scoped read the Directory's own filters use, so the two agree.
    dir_opts = await directory.filter_options(db, club.id)
    mem_types = (await db.execute(text(
        "SELECT id, name FROM membership_types WHERE organisation_id = :org "
        "ORDER BY sort_order, lower(name)"
    ), {"org": club.id})).mappings().all()
    return {
        "context": "club",
        "roles": ["Batter", "Bowler", "All Rounder", "Wicketkeeper", "Wicketkeeper-Batter"],
        # 'other' is offered too — a club records genders beyond male/female, and
        # the Directory's own gender filter carries all three.
        "genders": [["male", "Male"], ["female", "Female"], ["other", "Other"]],
        "teams": [{"id": str(t.id), "name": t.name} for t in teams],
        "membership_types": [{"id": str(r["id"]), "name": r["name"]} for r in mem_types],
        "membership_tiers": dir_opts.get("tiers", []),
        "squads": dir_opts.get("squads", []),
        # Fixed vocabularies — a role/honour is a computed directory segment, not
        # a club-authored value.
        "club_roles": [["volunteer", "Volunteer"], ["committee", "Committee"],
                       ["official", "Official"], ["office_bearer", "Office Bearer"]],
        "honours": [["life_member", "Life member"], ["honorary", "Honorary member"]],
    }


ENTITY_SEARCH_LIMIT = 30


@router.get("/segments/entities")
async def segment_entities(
    kind: str,
    q: str = "",
    ids: str = "",
    _: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Search for the clubs / contacts a `club_is` or `contact_is` rule names,
    and hydrate the ones a saved rule already holds.

    Two jobs in one endpoint because they answer the same question — what is this
    id called — and a saved segment has to render its chosen names before anybody
    types. `ids` is answered whatever `q` is, so a chosen row never disappears
    from the picker just because the search box has moved on.

    Everything is scoped to the acting club's own contacts, so a club id from a
    browser can only ever name a club this org actually holds contacts for.
    """
    if not comms_segments.directory_rules_allowed(club):
        raise HTTPException(status_code=422, detail="Not available for this club")
    if kind not in ("club", "contact"):
        raise HTTPException(status_code=422, detail="Unknown kind")

    picked = []
    for raw in (ids or "").split(","):
        raw = raw.strip()
        if not raw:
            continue
        try:
            picked.append(uuid.UUID(raw))
        except ValueError:
            continue
    term = (q or "").strip()

    def _rows(res):
        return [{"id": str(r[0]), "label": r[1], "hint": r[2] or ""} for r in res]

    if kind == "club":
        base = (
            select(MarketingClub.id, MarketingClub.name, MarketingClub.association_name)
            .join(CommsContact, CommsContact.marketing_club_id == MarketingClub.id)
            .where(CommsContact.organisation_id == club.id)
            .distinct()
        )
        chosen = _rows((await db.execute(
            base.where(MarketingClub.id.in_(picked)).order_by(MarketingClub.name)
        )).all()) if picked else []
        found = base.order_by(MarketingClub.name).limit(ENTITY_SEARCH_LIMIT)
        if term:
            found = found.where(MarketingClub.name.ilike(f"%{term}%"))
        options = _rows((await db.execute(found)).all())
    else:
        base = (
            select(CommsContact.id, CommsContact.name, CommsContact.email)
            .where(CommsContact.organisation_id == club.id)
        )
        chosen = _rows((await db.execute(
            base.where(CommsContact.id.in_(picked)).order_by(CommsContact.email)
        )).all()) if picked else []
        found = base.order_by(CommsContact.email).limit(ENTITY_SEARCH_LIMIT)
        if term:
            like = f"%{term}%"
            found = found.where(or_(CommsContact.name.ilike(like),
                                    CommsContact.email.ilike(like)))
        options = _rows((await db.execute(found)).all())

    for row in options:
        row["label"] = row["label"] or row["hint"] or "(unnamed)"
    for row in chosen:
        row["label"] = row["label"] or row["hint"] or "(unnamed)"
    return {"options": options, "chosen": chosen}


# ─── Segment static members (the frozen hand-picked set) ─────────────────────
# The Lists→Segments merge: a segment carries a frozen set of hand-picked
# contacts alongside its live rules, and its audience is the UNION of the two.
# These mirror the old list-member endpoints; members persist immediately (like
# a list's did) and the live builder previews the union by passing the current
# set to /segments/resolve.

class SegmentMembersIn(BaseModel):
    contact_ids: list[str] = []


@router.get("/segments/{segment_id}/size")
async def segment_size(
    segment_id: str,
    _: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """The audience size ((rules ∪ static) − excluded segments) of a saved
    segment — the live figure the rail shows. Server-side so it reads the stored
    members the caller doesn't hold. The segment's own id seeds the cycle guard,
    so a segment that excludes one that (directly or transitively) excludes it
    back cannot loop."""
    seg = await _segment_or_404(db, club, segment_id)
    static = await _segment_static_ids(db, seg.id)
    n = await comms_segments.count(db, club, seg.definition or {}, static_ids=static,
                                   _seen=frozenset({seg.id}), sendable_only=False)
    return {"count": n}


@router.get("/segments/{segment_id}/members")
async def segment_members(
    segment_id: str,
    _: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    seg = await _segment_or_404(db, club, segment_id)
    rows = (await db.execute(
        select(CommsContact)
        .join(CommsSegmentMember, CommsSegmentMember.contact_id == CommsContact.id)
        .where(CommsSegmentMember.segment_id == seg.id)
        .order_by(CommsContact.email)
    )).scalars().all()
    mc_map = await _mc_map(db, rows)
    return [_contact_out(c, mc_map.get(c.marketing_club_id)) for c in rows]


@router.post("/segments/{segment_id}/members")
async def add_segment_members(
    segment_id: str,
    data: SegmentMembersIn,
    _: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    seg = await _segment_or_404(db, club, segment_id)
    valid = await _validate_contact_ids(db, club, data.contact_ids)
    if not valid:
        return {"added": 0, "count": await _segment_member_count(db, seg.id)}
    existing = set()
    for batch in _seg_chunks(valid):
        existing |= set((await db.execute(select(CommsSegmentMember.contact_id).where(
            CommsSegmentMember.segment_id == seg.id,
            CommsSegmentMember.contact_id.in_(batch)))).scalars().all())
    to_add = [cid for cid in valid if cid not in existing]
    db.add_all([CommsSegmentMember(segment_id=seg.id, contact_id=cid) for cid in to_add])
    await db.commit()
    return {"added": len(to_add), "count": await _segment_member_count(db, seg.id)}


@router.delete("/segments/{segment_id}/members/{contact_id}")
async def remove_segment_member(
    segment_id: str,
    contact_id: str,
    _: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    seg = await _segment_or_404(db, club, segment_id)
    try:
        cid = uuid.UUID(contact_id)
    except ValueError:
        raise HTTPException(status_code=422, detail="Invalid contact id")
    await db.execute(
        CommsSegmentMember.__table__.delete().where(
            CommsSegmentMember.segment_id == seg.id, CommsSegmentMember.contact_id == cid))
    await db.commit()
    return {"status": "ok", "count": await _segment_member_count(db, seg.id)}


@router.post("/segments/{segment_id}/members/remove")
async def remove_segment_members(
    segment_id: str,
    data: SegmentMembersIn,
    _: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Remove several contacts from a segment's static set in one call."""
    seg = await _segment_or_404(db, club, segment_id)
    cids = set()
    for raw in (data.contact_ids or []):
        try:
            cids.add(uuid.UUID(str(raw)))
        except (ValueError, TypeError):
            continue
    removed = 0
    if cids:
        res = await db.execute(
            CommsSegmentMember.__table__.delete().where(
                CommsSegmentMember.segment_id == seg.id,
                CommsSegmentMember.contact_id.in_(cids)))
        removed = res.rowcount or 0
        await db.commit()
    return {"status": "ok", "removed": removed, "count": await _segment_member_count(db, seg.id)}


async def _unique_segment_name(db: AsyncSession, org_id, base: str) -> str:
    """`comms_segments` is unique on (org, name); an auto-generated name collides
    easily. Suffix rather than 409 — the admin asked for a segment, not a lecture."""
    base = (base or "").strip() or "Directory segment"
    taken = set((await db.execute(
        select(CommsSegment.name).where(CommsSegment.organisation_id == org_id))).scalars().all())
    if base not in taken:
        return base
    for n in range(2, 1000):
        cand = f"{base} ({n})"
        if cand not in taken:
            return cand
    return f"{base} ({uuid.uuid4().hex[:6]})"


class SegmentFromDirectoryIn(BaseModel):
    name: str
    keys: List[str]          # the Directory's own person keys, not emails


@router.post("/segments/from-directory")
async def create_segment_from_directory(
    data: SegmentFromDirectoryIn,
    _: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Turn a filtered Directory selection into an auto STATIC segment
    (source='auto', origin='Clubhouse Directory') — the former
    /lists/from-directory, now writing a segment.

    The browser sends person KEYS, never emails: the server re-reads the
    Directory and takes the address from its own data, so a tampered payload
    can't inject a recipient the club doesn't hold. Contacts are upserted through
    `_upsert_contact`, so an unsubscribe or bounce is never resurrected."""
    name = (data.name or "").strip()
    if not name:
        raise HTTPException(status_code=422, detail="A segment name is required")
    wanted = set(data.keys or [])
    if not wanted:
        raise HTTPException(status_code=422, detail="Pick at least one person")

    people = [p for p in await directory.list_people(db, club.id) if p["key"] in wanted]
    no_email = [p for p in people if not _norm_email(p.get("email") or "")]

    emails: list[str] = []
    for p in people:
        email = _norm_email(p.get("email") or "")
        if not email:
            continue

        def _u(v):
            return uuid.UUID(v) if isinstance(v, str) and v else (v or None)
        await _upsert_contact(
            db, club, email, p.get("name"),
            "player" if p.get("player_id") else "member",
            player_id=_u(p.get("player_id")), member_id=_u(p.get("member_id")),
        )
        emails.append(email)

    if not emails:
        raise HTTPException(
            status_code=422,
            detail="None of those people have an email address, so there is nobody to email.",
        )

    await db.flush()
    contact_ids = list((await db.execute(select(CommsContact.id).where(
        CommsContact.organisation_id == club.id, CommsContact.email.in_(set(emails))
    ))).scalars().all())

    final_name = await _unique_segment_name(db, club.id, name)
    seg = CommsSegment(organisation_id=club.id, name=final_name,
                       definition={"match": "all", "rules": []},
                       source="auto", origin=DIRECTORY_ORIGIN)
    db.add(seg)
    await db.flush()
    for cid in contact_ids:
        db.add(CommsSegmentMember(segment_id=seg.id, contact_id=cid))
    await db.commit()
    await db.refresh(seg)
    return {
        "id": str(seg.id), "name": seg.name, "source": "auto", "origin": DIRECTORY_ORIGIN,
        "count": len(contact_ids),
        "selected": len(people),
        "skipped_no_email": len(no_email),
        "skipped_names": [p["name"] for p in no_email[:20]],
    }


# ─── Static lists (Phase 2) — retired write path ─────────────────────────────
# The Lists concept is folded into Segments (see above). The tables are kept for
# history and the `saved_list` campaign audience below; every list has been
# migrated to a pure-static segment. Only the READ endpoints remain, for a
# historical export view — nothing creates or mutates a list any more.

DIRECTORY_ORIGIN = "Clubhouse Directory"


async def _list_or_404(db: AsyncSession, club: Organisation, lid: str) -> CommsList:
    try:
        u = uuid.UUID(lid)
    except ValueError:
        raise HTTPException(status_code=422, detail="Invalid list id")
    lst = await db.get(CommsList, u)
    if not lst or lst.organisation_id != club.id:
        raise HTTPException(status_code=404, detail="List not found")
    return lst


async def _list_count(db: AsyncSession, list_id) -> int:
    return int((await db.execute(
        select(func.count(CommsListMember.id)).where(CommsListMember.list_id == list_id)
    )).scalar_one() or 0)


@router.get("/lists")
async def list_lists(
    _: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    rows = (await db.execute(
        select(CommsList).where(CommsList.organisation_id == club.id).order_by(CommsList.name)
    )).scalars().all()
    out = []
    for l in rows:
        out.append({
            "id": str(l.id), "name": l.name, "count": await _list_count(db, l.id),
            # 'manual' (hand-created) vs 'auto' (minted by another BetterCricket
            # function, e.g. the CRM Sales Pipeline). The Lists page groups them.
            "source": getattr(l, "source", None) or "manual",
            "origin": getattr(l, "origin", None),
        })
    return out


@router.get("/lists/{list_id}/members")
async def list_members(
    list_id: str,
    _: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    await _list_or_404(db, club, list_id)
    rows = (await db.execute(
        select(CommsContact)
        .join(CommsListMember, CommsListMember.contact_id == CommsContact.id)
        .where(CommsListMember.list_id == uuid.UUID(list_id))
        .order_by(CommsContact.email)
    )).scalars().all()
    mc_map = await _mc_map(db, rows)
    return [_contact_out(c, mc_map.get(c.marketing_club_id)) for c in rows]


def _csv_safe_filename(name: str) -> str:
    """A tame ASCII filename for the Content-Disposition header."""
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", (name or "list").strip()).strip("-")
    return (slug or "list").lower()


@router.get("/lists/{list_id}/export.csv")
async def export_list_csv(
    list_id: str,
    _: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Download a list's contacts as CSV — one row per member, with the contact's
    own fields plus the Clubs Directory fields it resolves to."""
    lst = await _list_or_404(db, club, list_id)
    rows = (await db.execute(
        select(CommsContact)
        .join(CommsListMember, CommsListMember.contact_id == CommsContact.id)
        .where(CommsListMember.list_id == lst.id)
        .order_by(CommsContact.name.nullslast(), CommsContact.email)
    )).scalars().all()
    mc_map = await _mc_map(db, rows)

    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Name", "Email", "Club", "Association", "UTM code", "State",
                "Website", "Subscribed"])
    for c in rows:
        d = _dir_fields(c, mc_map.get(c.marketing_club_id))
        w.writerow([
            c.name or "", c.email or "", d["club"], d["association"],
            d["utm_code"], d["state"], d["website"],
            "yes" if c.subscribed else "no",
        ])
    fname = f"{_csv_safe_filename(lst.name)}.csv"
    return Response(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


# ─── Email templates (Phase 3) ───────────────────────────────────────────────

# Built-in starter templates every club gets automatically (seeded at startup,
# see seed_starter_templates below). Fragments (no <html>/<body>), matching
# compose-body style — the send pipeline wraps them in the club's own shell +
# mandatory footer, so they pick up each club's branding automatically.
STARTER_TEMPLATES = [
    {
        "name": "AGM / Club Announcement",
        "html": (
            '<p style="margin:0 0 4px 0; font-family:inherit; font-size:12px; letter-spacing:0.08em; '
            'text-transform:uppercase; color:#8a8a92;">Club Announcement</p>\n'
            '<h1 style="margin:0 0 16px 0; font-family:inherit; font-size:22px; line-height:1.3; '
            'color:#1c1c21; font-weight:700;">Notice of Annual General Meeting</h1>\n\n'
            '<p style="margin:0 0 20px 0;">Hi {{first_name}},<br><br>All members are invited to attend '
            "this year's Annual General Meeting. We'll be reviewing the season, electing committee "
            'positions for next year, and hearing any items members would like to raise.</p>\n\n'
            '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
            'style="border:1px solid #e5e7eb; border-radius:6px; margin:0 0 20px 0;">\n'
            '  <tr>\n'
            '    <td style="padding:14px 16px; font-family:inherit; font-size:13px; color:#8a8a92; '
            'width:110px; border-bottom:1px solid #e5e7eb;">Date</td>\n'
            '    <td style="padding:14px 16px; font-family:inherit; font-size:14px; color:#1c1c21; '
            'font-weight:700; border-bottom:1px solid #e5e7eb;">Wednesday 12 August</td>\n'
            '  </tr>\n'
            '  <tr>\n'
            '    <td style="padding:14px 16px; font-family:inherit; font-size:13px; color:#8a8a92; '
            'border-bottom:1px solid #e5e7eb;">Time</td>\n'
            '    <td style="padding:14px 16px; font-family:inherit; font-size:14px; color:#1c1c21; '
            'font-weight:700; border-bottom:1px solid #e5e7eb;">7:00pm</td>\n'
            '  </tr>\n'
            '  <tr>\n'
            '    <td style="padding:14px 16px; font-family:inherit; font-size:13px; color:#8a8a92;">Location</td>\n'
            '    <td style="padding:14px 16px; font-family:inherit; font-size:14px; color:#1c1c21; '
            'font-weight:700;">Clubrooms, Main Oval</td>\n'
            '  </tr>\n'
            '</table>\n\n'
            '<p style="margin:0 0 24px 0;">If you\'d like to nominate for a committee position or add an '
            'item to the agenda, please reply to this email by Friday 7 August.</p>\n\n'
            '<!-- button fill is a neutral default; the header/logo band above already picks up the '
            "club's accent color automatically -->\n"
            '<table role="presentation" cellpadding="0" cellspacing="0" border="0" style="margin:0 0 24px 0;">\n'
            '<tr><td align="center" bgcolor="#2b2f38" style="border-radius:6px;">\n'
            '  <a href="https://betterat.cricket" target="_blank" style="display:block; padding:12px 24px; '
            'font-family:inherit; font-size:14px; font-weight:700; color:#ffffff;">RSVP to attend</a>\n'
            '</td></tr>\n'
            '</table>\n\n'
            '<p style="margin:0;">Regards,<br>{{club}} Committee</p>\n'
        ),
    },
    {
        "name": "Weekly Newsletter",
        "html": (
            '<p style="margin:0 0 4px 0; font-family:inherit; font-size:12px; letter-spacing:0.08em; '
            'text-transform:uppercase; color:#8a8a92;">Club Newsletter</p>\n'
            '<h1 style="margin:0 0 16px 0; font-family:inherit; font-size:22px; line-height:1.3; '
            'color:#1c1c21; font-weight:700;">This week at {{club}}</h1>\n\n'
            '<p style="margin:0 0 20px 0;">Hi {{first_name}},<br><br>Here\'s a quick round-up of results, '
            "what's coming up, and news from around the club.</p>\n\n"
            '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin:0 0 8px 0;">\n'
            '<tr><td style="border-top:1px solid #e5e7eb; font-size:1px; line-height:1px;">&nbsp;</td></tr>\n'
            '</table>\n\n'
            '<p style="margin:20px 0 12px 0; font-family:inherit; font-size:13px; letter-spacing:0.06em; '
            'text-transform:uppercase; color:#8a8a92; font-weight:700;">Results</p>\n'
            '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
            'style="border:1px solid #e5e7eb; border-radius:6px; margin:0 0 20px 0;">\n'
            '  <tr><td style="padding:14px 16px; font-family:inherit; font-size:14px; color:#1c1c21; '
            'border-bottom:1px solid #e5e7eb;"><strong>1st XI</strong> beat Riverside CC by 34 runs</td></tr>\n'
            '  <tr><td style="padding:14px 16px; font-family:inherit; font-size:14px; color:#1c1c21;">'
            '<strong>2nd XI</strong> lost to Hillview CC by 4 wickets</td></tr>\n'
            '</table>\n\n'
            '<p style="margin:20px 0 12px 0; font-family:inherit; font-size:13px; letter-spacing:0.06em; '
            'text-transform:uppercase; color:#8a8a92; font-weight:700;">Upcoming fixtures</p>\n'
            '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin:0 0 20px 0;">\n'
            '  <tr>\n'
            '    <td style="padding:10px 0; border-bottom:1px solid #e5e7eb; font-family:inherit; '
            'font-size:14px; color:#3f3f46; width:70%;">Sat 25 Jul &mdash; 1st XI vs Coastal CC</td>\n'
            '    <td style="padding:10px 0; border-bottom:1px solid #e5e7eb; font-family:inherit; '
            'font-size:14px; color:#8a8a92; text-align:right;">Home</td>\n'
            '  </tr>\n'
            '  <tr>\n'
            '    <td style="padding:10px 0; font-family:inherit; font-size:14px; color:#3f3f46; width:70%;">'
            'Sat 1 Aug &mdash; 2nd XI vs Riverside CC</td>\n'
            '    <td style="padding:10px 0; font-family:inherit; font-size:14px; color:#8a8a92; '
            'text-align:right;">Away</td>\n'
            '  </tr>\n'
            '</table>\n\n'
            '<p style="margin:20px 0 8px 0; font-family:inherit; font-size:13px; letter-spacing:0.06em; '
            'text-transform:uppercase; color:#8a8a92; font-weight:700;">Club news</p>\n'
            '<p style="margin:0 0 24px 0;">Nets resume Thursday evenings from 6pm at the main oval. All '
            'members welcome &mdash; gear is available to borrow for anyone getting started.</p>\n\n'
            '<!-- button fill is a neutral default; the header/logo band above already picks up the '
            "club's accent color automatically -->\n"
            '<table role="presentation" cellpadding="0" cellspacing="0" border="0" style="margin:0 0 24px 0;">\n'
            '<tr><td align="center" bgcolor="#2b2f38" style="border-radius:6px;">\n'
            '  <a href="https://betterat.cricket" target="_blank" style="display:block; padding:12px 24px; '
            'font-family:inherit; font-size:14px; font-weight:700; color:#ffffff;">View full fixtures &amp; '
            'results</a>\n'
            '</td></tr>\n'
            '</table>\n\n'
            '<p style="margin:0;">See you at the ground,<br>{{club}}</p>\n'
        ),
    },
    {
        "name": "Match Day Selection",
        "html": (
            '<p style="margin:0 0 4px 0; font-family:inherit; font-size:12px; letter-spacing:0.08em; '
            'text-transform:uppercase; color:#8a8a92;">Team Selection</p>\n'
            '<h1 style="margin:0 0 16px 0; font-family:inherit; font-size:22px; line-height:1.3; '
            'color:#1c1c21; font-weight:700;">You\'ve been selected, {{first_name}}</h1>\n\n'
            '<p style="margin:0 0 20px 0;">You\'re in the squad for this weekend\'s match. Details below '
            '&mdash; please confirm your availability as soon as you can.</p>\n\n'
            '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
            'style="border:1px solid #e5e7eb; border-radius:6px; margin:0 0 20px 0;">\n'
            '  <tr>\n'
            '    <td style="padding:14px 16px; font-family:inherit; font-size:13px; color:#8a8a92; '
            'width:110px; border-bottom:1px solid #e5e7eb;">Opponent</td>\n'
            '    <td style="padding:14px 16px; font-family:inherit; font-size:14px; color:#1c1c21; '
            'font-weight:700; border-bottom:1px solid #e5e7eb;">Coastal CC</td>\n'
            '  </tr>\n'
            '  <tr>\n'
            '    <td style="padding:14px 16px; font-family:inherit; font-size:13px; color:#8a8a92; '
            'border-bottom:1px solid #e5e7eb;">Date</td>\n'
            '    <td style="padding:14px 16px; font-family:inherit; font-size:14px; color:#1c1c21; '
            'font-weight:700; border-bottom:1px solid #e5e7eb;">Saturday 25 July</td>\n'
            '  </tr>\n'
            '  <tr>\n'
            '    <td style="padding:14px 16px; font-family:inherit; font-size:13px; color:#8a8a92; '
            'border-bottom:1px solid #e5e7eb;">Report time</td>\n'
            '    <td style="padding:14px 16px; font-family:inherit; font-size:14px; color:#1c1c21; '
            'font-weight:700; border-bottom:1px solid #e5e7eb;">12:00pm</td>\n'
            '  </tr>\n'
            '  <tr>\n'
            '    <td style="padding:14px 16px; font-family:inherit; font-size:13px; color:#8a8a92;">Venue</td>\n'
            '    <td style="padding:14px 16px; font-family:inherit; font-size:14px; color:#1c1c21; '
            'font-weight:700;">Main Oval (home)</td>\n'
            '  </tr>\n'
            '</table>\n\n'
            '<!-- button fill is a neutral default; the header/logo band above already picks up the '
            "club's accent color automatically -->\n"
            '<table role="presentation" cellpadding="0" cellspacing="0" border="0" style="margin:0 0 20px 0;">\n'
            '<tr><td align="center" bgcolor="#2b2f38" style="border-radius:6px;">\n'
            '  <a href="https://betterat.cricket" target="_blank" style="display:block; padding:12px 24px; '
            'font-family:inherit; font-size:14px; font-weight:700; color:#ffffff;">View full team sheet</a>\n'
            '</td></tr>\n'
            '</table>\n\n'
            '<p style="margin:0 0 20px 0;">Can\'t make it? Let your captain know as early as possible so '
            'the team can be adjusted.</p>\n\n'
            '<p style="margin:0;">Good luck,<br>{{club}} Selection Committee</p>\n'
        ),
    },
]


# Starter templates for the BetterCricket outreach org ONLY. They use merge
# variables that mean nothing to an ordinary club ({{teaser_url}} resolves for a
# Club Directory recipient and for nobody else), so they are not in
# STARTER_TEMPLATES, which every club gets.
OUTREACH_STARTER_TEMPLATES = [
    {
        "name": "Club season snapshot",
        "html": (
            '<p style="margin:0 0 4px 0; font-family:inherit; font-size:12px; letter-spacing:0.08em; '
            'text-transform:uppercase; color:#8a8a92;">Your season so far</p>\n'
            '<h1 style="margin:0 0 16px 0; font-family:inherit; font-size:22px; line-height:1.3; '
            'color:#1c1c21; font-weight:700;">{{club}}\'s season is already on BetterCricket</h1>\n\n'
            '<p style="margin:0 0 20px 0;">Hi {{first_name}},<br><br>We took {{club}}\'s season from '
            'Cricket Australia\'s public match data and built it into a page: your top run-scorers and '
            'wicket-takers, your ladder places and your season bests. Tap the picture to see it.</p>\n\n'
            '<!-- Both variables are blank for a club with no snapshot or no picture yet. Send this '
            'only to the audience rule "Club has a teaser snapshot: Snapshot and picture ready". -->\n'
            '<p style="margin:0 0 20px 0;">\n'
            '  <a href="{{teaser_url}}" target="_blank">\n'
            '    <img src="{{teaser_image_url}}" width="560" alt="{{club}}: your season so far on BetterCricket" '
            'style="display:block; width:100%; max-width:560px; height:auto; border:0; border-radius:8px;">\n'
            '  </a>\n'
            '</p>\n\n'
            '<table role="presentation" cellpadding="0" cellspacing="0" border="0" style="margin:0 0 24px 0;">\n'
            '<tr><td align="center" bgcolor="#16c784" style="border-radius:6px;">\n'
            '  <a href="{{teaser_url}}" target="_blank" style="display:block; padding:12px 24px; '
            'font-family:inherit; font-size:14px; font-weight:700; color:#08110b;">See {{club}}\'s season</a>\n'
            '</td></tr>\n'
            '</table>\n\n'
            '<p style="margin:0 0 20px 0;">If it looks like your club, you can claim it from that page. '
            'It is a free trial, no card, and takes about three minutes to set up.</p>\n\n'
            '<p style="margin:0 0 20px 0; font-size:12px; color:#8a8a92;">Picture not showing? '
            'Open your page here: {{teaser_url}}</p>\n\n'
            '<p style="margin:0;">Regards,<br>The BetterCricket team</p>\n'
        ),
    },
]


async def seed_outreach_templates(conn) -> int:
    """Put the outreach-only starter templates into the BetterCricket outreach
    org's library (the DB flag, or the configured slug as the fallback, the same
    two ways ``marketing_org`` finds it). Same rule as ``seed_starter_templates``:
    a same-named template that has content is never touched."""
    slug = (settings.marketing_outreach_org_slug or "").strip()
    total = 0
    for t in OUTREACH_STARTER_TEMPLATES:
        result = await conn.execute(
            text("""
                INSERT INTO comms_templates (id, organisation_id, name, html)
                SELECT gen_random_uuid(), o.id, :name, :html
                FROM organisations o
                WHERE o.is_marketing_outreach IS TRUE OR (:slug <> '' AND o.slug = :slug)
                ON CONFLICT (organisation_id, name) DO UPDATE
                    SET html = EXCLUDED.html, updated_at = NOW()
                    WHERE btrim(regexp_replace(comms_templates.html, '<[^>]*>', '', 'g')) = ''
            """),
            {"name": t["name"], "html": t["html"], "slug": slug},
        )
        total += result.rowcount or 0
    return total


async def seed_starter_templates(conn) -> int:
    """Insert the built-in starter templates into every club's BetterComms
    template library — called from main.py's lifespan on every startup, so
    existing clubs backfill and new clubs pick them up automatically with no
    separate creation hook. Keyed per (org, name): a club that already has a
    same-named template with real content is left untouched. The one
    exception is a same-named row with no real text content left in it —
    empty, or just an empty HTML skeleton with all tags and no text (stripped
    via regexp_replace before the blank check) — that self-heals back to the
    starter content instead of staying broken forever, since a now-fixed
    client-side bug could flush an uninitialised, empty Design iframe over a
    template's real content on save. Returns the count inserted or repaired."""
    total = 0
    for t in STARTER_TEMPLATES:
        result = await conn.execute(
            text("""
                INSERT INTO comms_templates (id, organisation_id, name, html)
                SELECT gen_random_uuid(), o.id, :name, :html
                FROM organisations o
                ON CONFLICT (organisation_id, name) DO UPDATE
                    SET html = EXCLUDED.html, updated_at = NOW()
                    WHERE btrim(regexp_replace(comms_templates.html, '<[^>]*>', '', 'g')) = ''
            """),
            {"name": t["name"], "html": t["html"]},
        )
        total += result.rowcount or 0
    return total


def _template_out(t: CommsTemplate, *, full: bool = False) -> dict:
    d = {"id": str(t.id), "name": t.name, "subject": t.subject,
         "updated_at": t.updated_at.isoformat() if t.updated_at else None}
    if t.sales_template_key:
        # Deferred import — sales_email.py itself does a late import of this
        # module's own _merge/_is_full_doc/_html_to_text, so a module-level
        # import here would risk a circular load order.
        from app.services.sales_email import TEMPLATE_LABELS
        d["sales_template_key"] = t.sales_template_key
        d["sales_template_label"] = TEMPLATE_LABELS.get(t.sales_template_key, t.sales_template_key)
    if full:
        d["html"] = t.html or ""
    return d


@router.get("/templates")
async def list_templates(
    _: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    rows = (await db.execute(
        select(CommsTemplate).where(CommsTemplate.organisation_id == club.id)
        .order_by(CommsTemplate.name)
    )).scalars().all()
    return [_template_out(t) for t in rows]


class TemplateIn(BaseModel):
    name: str
    html: str = ""
    subject: Optional[str] = None


@router.post("/templates")
async def create_template(
    data: TemplateIn,
    _: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    name = (data.name or "").strip()
    if not name:
        raise HTTPException(status_code=422, detail="A template name is required")
    t = CommsTemplate(organisation_id=club.id, name=name, html=data.html or "",
                       subject=(data.subject or "").strip() or None)
    db.add(t)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=409, detail="A template with that name already exists")
    await db.refresh(t)
    return _template_out(t, full=True)


def _copy_name(base: str, existing: set[str]) -> str:
    """Pick a unique "<base> - copy" name, bumping "(N)" until it's free."""
    candidate = f"{base} - copy"
    if candidate not in existing:
        return candidate
    n = 1
    while f"{candidate} ({n})" in existing:
        n += 1
    return f"{candidate} ({n})"


@router.post("/templates/{template_id}/duplicate")
async def duplicate_template(
    template_id: str,
    _: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    src = await _template_or_404(db, club, template_id)
    existing = set((await db.execute(
        select(CommsTemplate.name).where(CommsTemplate.organisation_id == club.id)
    )).scalars().all())
    t = CommsTemplate(
        organisation_id=club.id,
        name=_copy_name(src.name, existing),
        html=src.html or "",
        subject=src.subject,
    )
    db.add(t)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=409, detail="A template with that name already exists")
    await db.refresh(t)
    return _template_out(t, full=True)


async def _template_or_404(db: AsyncSession, club: Organisation, tid: str) -> CommsTemplate:
    try:
        u = uuid.UUID(tid)
    except ValueError:
        raise HTTPException(status_code=422, detail="Invalid template id")
    t = await db.get(CommsTemplate, u)
    if not t or t.organisation_id != club.id:
        raise HTTPException(status_code=404, detail="Template not found")
    return t


@router.get("/templates/{template_id}")
async def get_template(
    template_id: str,
    _: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    return _template_out(await _template_or_404(db, club, template_id), full=True)


@router.put("/templates/{template_id}")
async def update_template(
    template_id: str,
    data: TemplateIn,
    _: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    t = await _template_or_404(db, club, template_id)
    name = (data.name or "").strip()
    if name:
        t.name = name
    t.html = data.html or ""
    t.subject = (data.subject or "").strip() or None
    t.updated_at = datetime.now(timezone.utc)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=409, detail="A template with that name already exists")
    return _template_out(t, full=True)


@router.delete("/templates/{template_id}")
async def delete_template(
    template_id: str,
    _: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    t = await _template_or_404(db, club, template_id)
    await db.delete(t)
    await db.commit()
    return {"status": "ok"}


class TemplatePreview(BaseModel):
    html: str = ""
    utm: Optional[dict] = None


@router.post("/templates/preview")
async def preview_template(
    data: TemplatePreview,
    _: User = _require,
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Render a template the way a real send would (sample recipient, mandatory
    footer injected), so the editor can show a true preview."""
    _, _, _, footer = _sender(club)
    unsub = _unsub_url(_unsub_token(club.id, uuid.uuid4()))
    sample = await _sample_dir_vars(db, club)
    _, html, _ = _render_parts(
        club, subject="", body_html=data.html or "", utm=data.utm or {},
        email="sample@example.com", name="Sam Example", unsub_url=unsub, footer=footer,
        extra_vars=sample)
    return {"html": html}
