"""A brand-new club's starter brand: its crest and colours, from Cricket Australia, at setup.

A club that has just registered sees BetterCricket green until somebody uploads a logo and
picks colours, and most never get round to it in the first week. So when a club is created
(``routers/organisations._onboard_club_core``, which every onboarding path goes through) we
look its crest up once in the same Cricket Australia club search the directory crawl and the
teaser pages use, and give the club a first look:

* The crest, with its plain background taken off and a white die-cut edge round it, the same
  clean-up the Association Socials crest library does (``association_crests``). A crest that is
  already see-through just gets the edge. A crest whose artwork runs to the picture's edge (a
  photo, a square badge) is kept as it is: there is no background to take off and an outline
  round a square only adds a border.
* Its two colours, read from the cut-out (not the background), the way the teaser pages read
  them. The primary is moved toward white or black only as far as it needs to read on the club
  site's dark and light pages; the secondary is stored as read, because ``buildThemeCss`` guards
  a secondary per page.
* The crest beside the club name on the club dashboard (``public_header_logo``).

Nothing here replaces what a person set. The crest is written only where the club has none, the
colours only where ``theme_config`` has none and the New Club form left the legacy colours at
their defaults, and the header switch only alongside a crest we wrote. What was written is
recorded in ``organisations.starter_brand`` so the setup wizard can say where the crest came
from and keep the Branding step open until the club has looked at it.

The pure part (``make_brand``) is bytes in, dict out, so it is tested without a network.
``apply_starter_brand`` runs as a background task on its own session after the caller's commit
and never raises: a club with no crest on Cricket Australia simply keeps the default look.
"""
from __future__ import annotations

import asyncio
import json
import logging
import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import text

from app.services import association_crests as crests
from app.services import club_teaser_theme as teaser_theme

logger = logging.getLogger(__name__)

STARTER_VERSION = 1
# The legacy colour columns' defaults (models/db.py). The New Club form writes these columns;
# anything else there is a colour somebody picked, and the starter colours stay out of the way.
DEFAULT_PRIMARY = "#16c784"
DEFAULT_ACCENT = "#243352"
DARK_PAGE = teaser_theme.PAGE_BG["dark"]
LIGHT_PAGE = teaser_theme.PAGE_BG["light"]
TARGET_CONTRAST = 3.0     # what the primary aims for on the page it reads worse on
FLOOR_CONTRAST = 2.0      # and what it must keep on the other page while it moves


def _rgb(hex_: str) -> tuple[int, int, int]:
    h = hex_.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def readable_both(hex_: str) -> str:
    """The colour, nudged just far enough to read on the club site's dark and light pages.

    A club site follows the visitor's light or dark setting, so its accent has to work on both.
    The colour is moved toward white (when it reads worse on the dark page) or black (on the
    light page) in small steps until it reaches 3:1 there, stopping before it drops under 2:1 on
    the other page. A colour that already reads on both is returned unchanged."""
    c = tuple(float(v) for v in _rgb(hex_))
    on_dark = teaser_theme._contrast(c, DARK_PAGE)
    on_light = teaser_theme._contrast(c, LIGHT_PAGE)
    if min(on_dark, on_light) >= TARGET_CONTRAST:
        return hex_.lower()
    if on_dark < on_light:
        page, other, towards = DARK_PAGE, LIGHT_PAGE, (255, 255, 255)
    else:
        page, other, towards = LIGHT_PAGE, DARK_PAGE, (0, 0, 0)
    for _ in range(40):
        if teaser_theme._contrast(c, page) >= TARGET_CONTRAST:
            break
        nxt = teaser_theme._mix(c, towards, 0.05)
        if teaser_theme._contrast(nxt, other) < FLOOR_CONTRAST:
            break
        c = nxt
    return teaser_theme._hex(c)


def _see_through_border(png: bytes) -> bool:
    """Is at least half the picture's outer ring see-through? (An already cut-out crest.)"""
    im = crests._open(png)
    w, h = im.size
    a = im.getchannel("A").load()
    ring = [(x, 0) for x in range(w)] + [(x, h - 1) for x in range(w)] + \
           [(0, y) for y in range(1, h - 1)] + [(w - 1, y) for y in range(1, h - 1)]
    return bool(ring) and sum(1 for p in ring if a[p] < 64) >= 0.5 * len(ring)


def make_brand(data: bytes) -> Optional[dict]:
    """The starter crest and colours for a logo's bytes, or None when they are not an image.

    Returns ``{"png", "cut", "accent", "accent2"}``: ``png`` is the crest to keep, ``cut`` says
    what was done to it (``edge``: background off and a white edge; ``edge_only``: already
    see-through, edge added; ``as_is``: artwork to the edge, kept), and the colours are
    ``#rrggbb`` or None (a black and white crest has none)."""
    original = crests.original_png(data)
    if original is None:
        return None
    styles = crests.cut_styles(original)
    if styles:
        png, plain, cut = styles["edge"], styles["plain"], "edge"
    elif _see_through_border(original):
        png, plain, cut = crests.with_white_edge(original), original, "edge_only"
    else:
        png, plain, cut = original, original, "as_is"
    accent, accent2 = crests.crest_colours(plain)
    return {
        "png": png,
        "cut": cut,
        "accent": readable_both(accent) if accent else None,
        "accent2": accent2,
    }


def still_starter(club) -> dict:
    """What of the starter brand the club still shows, worked out on read.

    ``{"applied": bool, "logo": bool, "colours": bool, "source": str|None, "cut": str|None}``.
    ``logo`` is True while ``logo_url`` is the address we wrote (an upload or an edit gives it a
    new one), ``colours`` while ``theme_config`` still holds the colours we wrote."""
    sb = getattr(club, "starter_brand", None)
    if not isinstance(sb, dict):
        return {"applied": False, "logo": False, "colours": False, "source": None, "cut": None}
    theme = club.theme_config if isinstance(club.theme_config, dict) else {}
    logo = bool(sb.get("logo_url")) and club.logo_url == sb.get("logo_url")
    colours = bool(sb.get("accent")) and (theme.get("accent") or "").lower() == sb["accent"].lower() \
        and (theme.get("accent2") or None) == (sb.get("accent2") or None)
    return {"applied": True, "logo": logo, "colours": colours,
            "source": sb.get("source"), "cut": sb.get("cut")}


async def find_crest_url(session, org_id, ca_org_id: str, name: str, *, search=None) -> Optional[str]:
    """Where the club's crest lives on Cricket Australia. The Club Directory row linked to the
    club already holds it when the crawl or a teaser pull saw it (no call); otherwise one name
    search, confirmed on the club's own id (a name alone is never trusted)."""
    try:
        row = (await session.execute(text(
            "SELECT logo_url FROM marketing_clubs WHERE existing_org_id = CAST(:o AS uuid) "
            "AND logo_url ~* '^https?://' ORDER BY updated_at DESC NULLS LAST LIMIT 1"),
            {"o": str(org_id)})).first()
        if row and row[0]:
            return row[0].strip()
    except Exception:  # noqa: BLE001 - the directory is a shortcut, not a requirement
        logger.info("Directory crest lookup failed for %s", org_id)
        await session.rollback()
    return await teaser_theme.find_logo(name, ca_org_id, search=search)


async def apply_brand(session, org_id, made: dict, source: str) -> dict:
    """Write the starter brand onto the club where nothing is set yet, record what was written,
    and commit. Each write is a guarded UPDATE, so an upload or a colour saved while the crest was
    being fetched is never overwritten. Returns ``{"logo": bool, "colours": bool}``."""
    oid = str(org_id)
    logo_url = f"/api/images/organisations/{oid}/logo?v=s{uuid.uuid4().hex[:8]}"
    wrote_logo = (await session.execute(text(
        "UPDATE organisations SET logo_data = :d, logo_mime = 'image/png', logo_url = :u, "
        "public_header_logo = true "
        "WHERE id = CAST(:o AS uuid) AND logo_data IS NULL "
        "AND (logo_url IS NULL OR btrim(logo_url) = '') RETURNING id"),
        {"d": made["png"], "u": logo_url, "o": oid})).first() is not None

    wrote_colours = False
    if made.get("accent"):
        theme = {"accent": made["accent"], **({"accent2": made["accent2"]} if made.get("accent2") else {})}
        wrote_colours = (await session.execute(text(
            "UPDATE organisations SET "
            "theme_config = COALESCE(theme_config, '{}'::jsonb) || CAST(:t AS jsonb), accent_color = :a "
            "WHERE id = CAST(:o AS uuid) "
            "AND NOT (COALESCE(theme_config, '{}'::jsonb) ?| array['accent', 'accent2']) "
            "AND COALESCE(lower(primary_color), :dp) = :dp "
            "AND COALESCE(lower(accent_color), :da) = :da RETURNING id"),
            {"t": json.dumps(theme), "a": made["accent"], "o": oid,
             "dp": DEFAULT_PRIMARY, "da": DEFAULT_ACCENT})).first() is not None

    if wrote_logo or wrote_colours:
        record = {
            "v": STARTER_VERSION,
            "source": source,
            "cut": made["cut"],
            "logo_url": logo_url if wrote_logo else None,
            "accent": made["accent"] if wrote_colours else None,
            "accent2": made.get("accent2") if wrote_colours else None,
            "applied_at": datetime.now(timezone.utc).isoformat(),
        }
        await session.execute(text(
            "UPDATE organisations SET starter_brand = CAST(:r AS jsonb) WHERE id = CAST(:o AS uuid)"),
            {"r": json.dumps(record), "o": oid})
    await session.commit()
    return {"logo": wrote_logo, "colours": wrote_colours}


async def apply_starter_brand(org_id, ca_org_id: str, name: str, *,
                              session_maker=None, search=None, fetch=None) -> Optional[dict]:
    """Background task: find the club's crest, clean it, read its colours and give the club its
    starter brand. Own session, never raises. One search (only when the directory has no crest
    address) and one GET of the crest."""
    try:
        if session_maker is None:
            from app.models.db import async_session_maker as session_maker
        async with session_maker() as session:
            have = (await session.execute(text(
                "SELECT logo_data IS NOT NULL OR COALESCE(btrim(logo_url), '') <> '', "
                "COALESCE(theme_config, '{}'::jsonb) ?| array['accent', 'accent2'] "
                "FROM organisations WHERE id = CAST(:o AS uuid)"), {"o": str(org_id)})).first()
            if have is None or (have[0] and have[1]):
                return None                 # gone, or already branded: nothing to fetch
            url = await find_crest_url(session, org_id, ca_org_id, name, search=search)
            if not url:
                logger.info("Starter brand: no crest on Cricket Australia for %s", name)
                return None
            data = await (fetch or teaser_theme.fetch_logo)(url)
            if not data:
                return None
            made = await asyncio.to_thread(make_brand, data)
            if made is None:
                return None
            done = await apply_brand(session, org_id, made, url)
            logger.info("Starter brand for %s: %s (%s)", name, done, made["cut"])
            return done
    except Exception:  # noqa: BLE001 - a missing starter brand must never fail onboarding
        logger.exception("Starter brand failed for %s", org_id)
        return None
