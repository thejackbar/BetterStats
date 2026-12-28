"""A picture of a club's REAL public home page (betterat.cricket/<slug>), and the two email
merge variables that point at it.

This is not the teaser picture (``club_teaser_images``). That one is drawn from a Cricket
Australia snapshot for a club that has NOT registered, and its link opens a "claim this club"
page. Once a club has signed up, the welcome email wants the actual page: "here it is, it's
live". So this module screenshots the live home page with the same headless Chromium
(``club_teaser_images.ChromiumRenderer`` supplies the browser) and serves the file.

* ``{{club_page_url}}`` the club's public home page, for the link around the picture.
* ``{{club_page_image_url}}`` the picture, blank until one has been drawn from a page that is
  genuinely showing the club's data.

Rules this module keeps:

* **A page that is not showing data is never drawn.** A new club's first sync takes minutes to
  hours. The renderer waits for the home page's own ``data-club-home`` ready signal and refuses
  a page with ``data-has-data="0"``, a locked (Draft) page, a paused club or a missing one. An
  empty-looking picture in a welcome email is worse than none.
* **Campaigns hold, they do not guess.** A step whose template uses ``{{club_page_image_url}}``
  is held (``comms_sequences``) until the picture exists, up to ``WAIT_HOURS`` after it was
  due, and then goes out with the picture's optional section left out
  (``<!--if:club_page_image_url-->...<!--/if-->``, see ``comms._merge``).
* **The render is not a visit.** The renderer aborts the page's usage beacons, so drawing a
  club's page never counts as the club's own visitor or lifts its engagement score.
* A slug is the only thing that reaches a path, and it is validated, so nothing here can be
  walked out of the directory. A file is written to a temporary name and renamed into place.
* One failing club never stops a batch, and a batch is bounded by ``limit``.

Files: ``settings.teaser_image_dir/club-pages/<slug>.png`` on the media volume, outside the
regular backup like the teaser pictures: any file can be redrawn from the live page.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable, Optional

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config.settings import settings
from app.services import club_teaser_images
from app.services.club_teaser_link import LIVE_CUSTOMER_SQL

logger = logging.getLogger(__name__)

FOLDER = "club-pages"
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,79}$")

# The browser window. The picture is the page above the fold at the width where it shows its
# full desktop layout; an email shows it at 560 to 600px, so 1280 wide stays sharp on a phone.
VIEWPORT = {"width": 1280, "height": 860}
RENDER_TIMEOUT_MS = 40_000
# The count-up numbers on the home page animate in. Let them land before the shot.
SETTLE_MS = 1800

# A step waits this long for its picture, from the moment it was first due, then sends without.
WAIT_HOURS = 24
# A picture older than this is drawn again while the club is still a live customer, so the
# numbers in it do not drift far from the page it links to.
REFRESH_DAYS = 14
# Only clubs this recently registered are considered for a first or refreshed picture.
RECENT_DAYS = 60
BATCH = 5

# The page's own usage beacons. Aborted, so the render is not counted as a visit.
BEACON_GLOB = "**/api/usage/**"

TEMPLATE_TOKEN = "club_page_image_url"
VAR_KEYS = ("club_page_url", "club_page_image_url")
BLANK_VARS = {"club_page_url": "", "club_page_image_url": ""}


class NotReady(RuntimeError):
    """The page is not in a state worth drawing yet. Expected, quiet, retried next pass."""


# ── Paths and addresses ────────────────────────────────────────────────────

def valid_slug(slug) -> bool:
    return bool(SLUG_RE.match(slug or ""))


def image_path(slug: str) -> Path:
    if not valid_slug(slug):
        raise ValueError("not a club slug")
    return club_teaser_images.image_root() / FOLDER / f"{slug}.png"


def public_page_url(slug: str) -> str:
    return f"{settings.public_base_url.rstrip('/')}/{slug}"


def public_image_url(slug: str, version: Optional[int]) -> str:
    v = f"?v={version}" if version else ""
    return f"{settings.public_base_url.rstrip('/')}/api/public/club-page/{slug}/image.png{v}"


def picture_version(slug: str) -> Optional[int]:
    """The file's modification time in whole seconds, used as the cache-buster; None when the
    file is absent or empty."""
    try:
        st = image_path(slug).stat()
    except (OSError, ValueError):
        return None
    return int(st.st_mtime) if st.st_size > 0 else None


# ── Merge variables ────────────────────────────────────────────────────────

async def vars_by_club_ids(session: AsyncSession, club_ids: Iterable) -> dict:
    """``{marketing_club.id: {club_page_url, club_page_image_url}}``, one query for the lot.
    Every id gets an entry, so a template never goes out with a raw token in it.

    Both are blank for a club with no BetterCricket account, a Draft (PIN) page or an inactive
    club: nothing public to point at. ``club_page_image_url`` also needs a drawn file on disk."""
    ids = [str(i) for i in club_ids if i]
    out = {i: dict(BLANK_VARS) for i in club_ids if i}
    if not ids:
        return out
    rows = (await session.execute(text("""
        SELECT mc.id, o.slug
        FROM marketing_clubs mc
        JOIN organisations o ON o.id = mc.existing_org_id
        WHERE mc.id = ANY(CAST(:ids AS uuid[]))
          AND o.archived_at IS NULL AND o.is_active
          AND NOT COALESCE(o.password_protected, false)
    """), {"ids": ids})).mappings().all()
    for r in rows:
        slug = r["slug"]
        if not valid_slug(slug):
            continue
        v = picture_version(slug)
        out[r["id"]] = {
            "club_page_url": public_page_url(slug),
            "club_page_image_url": public_image_url(slug, v) if v else "",
        }
    return out


async def vars_for_marketing_club(session: AsyncSession, club) -> dict:
    if club is None or getattr(club, "id", None) is None:
        return dict(BLANK_VARS)
    return (await vars_by_club_ids(session, [club.id])).get(club.id, dict(BLANK_VARS))


# ── A bare {{club_page_image_url}} becomes the picture ─────────────────────

# The token is an address. In a template it belongs inside ``<img src="...">``, but the visual
# editor makes it easy to type it on a line of its own, and the email then shows a bare URL.
# Wherever the token stands as text (not inside a tag), a send replaces it with the picture,
# linked to the club's home page, inside an optional block so it vanishes when there is no
# picture. A token already inside a tag (``src="{{club_page_image_url}}"``) is left alone, so a
# hand-built section such as email 01's is not touched and the rewrite is safe to repeat.
_BARE_PICTURE_RE = re.compile(
    r"(?<![=\"'(/])\{\{\s*" + TEMPLATE_TOKEN + r"\s*\}\}(?![^<>]*>)")

PICTURE_BLOCK = (
    '<!--if:club_page_image_url--><div style="margin:16px 0;">'
    '<a href="{{club_page_url}}" style="text-decoration:none;">'
    '<img src="{{club_page_image_url}}" width="528" '
    'alt="{{club}} on BetterCricket. Tap to open the home page." '
    'style="display:block;width:100%;max-width:528px;height:auto;border:1px solid #4b5563;border-radius:10px;">'
    '</a></div><!--/if-->')


def embed_bare_picture(html: Optional[str]) -> str:
    """Body HTML with each bare ``{{club_page_image_url}}`` replaced by the linked picture.
    For the body only: a subject must stay plain text."""
    return _BARE_PICTURE_RE.sub(lambda m: PICTURE_BLOCK, html or "")


# The same for the page address. A bare ``{{club_page_url}}`` in the copy is a web address
# typed as text; a send turns it into a live link to the club's home page (the address is also
# the link text). Not touched: a token inside a tag (``href="{{club_page_url}}"``) or inside an
# existing link's text (a nested link is invalid), so hand-built links keep working.
_BARE_PAGE_URL_RE = re.compile(
    r"(?<![=\"'(/])\{\{\s*club_page_url\s*\}\}(?![^<>]*>)")
_ANCHOR_OPEN_RE = re.compile(r"<a[\s>]", re.I)

PAGE_LINK = ('<!--if:club_page_url--><a href="{{club_page_url}}" '
             'style="color:#16C784;text-decoration:underline;">{{club_page_url}}</a><!--/if-->')


def _inside_link(html: str, pos: int) -> bool:
    """Whether ``pos`` falls between an ``<a ...>`` and its ``</a>``."""
    before = html[:pos]
    opens = [m.start() for m in _ANCHOR_OPEN_RE.finditer(before)]
    return bool(opens) and opens[-1] > before.lower().rfind("</a>")


def link_bare_page_url(html: Optional[str]) -> str:
    """Body HTML with each bare ``{{club_page_url}}`` replaced by a live link to the page."""
    src = html or ""
    return _BARE_PAGE_URL_RE.sub(
        lambda m: m.group(0) if _inside_link(src, m.start()) else PAGE_LINK, src)


def embed_club_page(html: Optional[str]) -> str:
    """What a body goes through at send: the page address becomes a link and the picture
    address becomes the linked picture. Body only: a subject must stay plain text."""
    return embed_bare_picture(link_bare_page_url(html))


# ── Holding a step for its picture ─────────────────────────────────────────

def template_needs_picture(html: Optional[str]) -> bool:
    """Whether a template embeds the picture, with any spacing inside the braces."""
    return bool(re.search(r"\{\{\s*" + TEMPLATE_TOKEN + r"\s*\}\}", html or ""))


def should_hold(vars_for_club: Optional[dict], first_due_at: Optional[datetime],
                now: datetime) -> bool:
    """True while a step whose template needs the picture should wait for it.

    Holds only when there is something to wait FOR: the club has a public page
    (``club_page_url`` set) but no picture yet. A club with no account, or a locked page, will
    never have a picture, so waiting would only delay the email. After ``WAIT_HOURS`` from when
    it was first due the step goes out without the picture."""
    v = vars_for_club or {}
    if not v.get("club_page_url") or v.get("club_page_image_url"):
        return False
    if first_due_at is None:
        return False
    if first_due_at.tzinfo is None:
        first_due_at = first_due_at.replace(tzinfo=timezone.utc)
    return now < first_due_at + timedelta(hours=WAIT_HOURS)


HOLD_REASON = ("Held: waiting for the club's home page to fill with its games and for its picture "
               f"to be drawn. It goes out without the picture after {WAIT_HOURS} hours.")


# ── Which clubs to draw ────────────────────────────────────────────────────

async def candidates(session: AsyncSession, limit: int, *, club_slug: Optional[str] = None) -> list:
    """Live customers (paying, or on a running trial, as ``club_teaser_link`` defines it) whose
    page has a player in it and whose picture is missing or older than ``REFRESH_DAYS``. Newest
    first, because a brand-new club is the one waiting on its welcome email. "Registered" is the
    later of the club's creation and its newest completed self-serve registration. A cheap SQL cut,
    then the disk decides, so the page is only opened for a club that may need it."""
    params: dict = {"recent": datetime.now(timezone.utc) - timedelta(days=RECENT_DAYS)}
    extra = ""
    if club_slug:
        extra = " AND o.slug = :slug"
        params["slug"] = club_slug
    rows = (await session.execute(text("""
        SELECT o.id AS org_id, o.slug, o.name, mc.id AS club_id
        FROM marketing_clubs mc
        JOIN organisations o ON o.id = mc.existing_org_id
        -- A club whose trial lapsed registers again onto its old row, so created_at keeps the first
        -- date. Its newest completed registration counts as "recently registered" too, or the
        -- returning club's welcome email waits the full WAIT_HOURS and goes out with no picture.
        LEFT JOIN LATERAL (
            SELECT MAX(k.created_at) AS at FROM self_serve_idempotency_keys k
            WHERE k.org_id = o.id AND k.status = 'completed'
        ) reg ON true
        WHERE """ + LIVE_CUSTOMER_SQL + """
          AND o.archived_at IS NULL AND o.is_active
          AND NOT COALESCE(o.password_protected, false)
          AND COALESCE(o.is_marketing_outreach, false) = false
          AND o.slug IS NOT NULL
          AND GREATEST(o.created_at, reg.at) >= :recent
          AND EXISTS (SELECT 1 FROM players p WHERE p.organisation_id = o.id)
          """ + extra + """
        ORDER BY GREATEST(o.created_at, reg.at) DESC
        LIMIT 500
    """), params)).mappings().all()
    stale_before = time.time() - REFRESH_DAYS * 86400
    due = []
    for r in rows:
        if not valid_slug(r["slug"]):
            continue
        try:
            st = image_path(r["slug"]).stat()
            fresh = st.st_size > 0 and st.st_mtime >= stale_before
        except OSError:
            fresh = False
        if club_slug or not fresh:
            due.append(dict(r))
        if len(due) >= limit:
            break
    return due


# ── Drawing ────────────────────────────────────────────────────────────────

class HomeRenderer(club_teaser_images.ChromiumRenderer):
    """The teaser renderer's browser, taking a screenshot of the real home page rather than a
    ``data-card`` element."""

    async def shoot_home(self, url: str) -> bytes:
        async with self._pages:
            ctx = await self._browser.new_context(viewport=VIEWPORT, device_scale_factor=1)
            try:
                page = await ctx.new_page()
                await page.route(BEACON_GLOB, lambda route: route.abort())
                await page.goto(url, wait_until="domcontentloaded", timeout=RENDER_TIMEOUT_MS)
                try:
                    await page.wait_for_selector('[data-club-home][data-ready="1"]',
                                                 timeout=RENDER_TIMEOUT_MS)
                except Exception:  # noqa: BLE001 - say what the page showed instead
                    raise NotReady(await self._why(page)) from None
                el = await page.query_selector("[data-club-home]")
                if await el.get_attribute("data-has-data") != "1":
                    raise NotReady("the home page has no games or players to show yet")
                await page.evaluate("document.fonts && document.fonts.ready")
                await page.wait_for_timeout(SETTLE_MS)
                return await page.screenshot(type="png", full_page=False)
            finally:
                await ctx.close()

    @staticmethod
    async def _why(page) -> str:
        try:
            body = (await page.inner_text("body"))[:400].lower()
        except Exception:  # noqa: BLE001
            body = ""
        if "pin" in body and ("enter" in body or "unlock" in body or "draft" in body):
            return "the page is behind its Draft PIN"
        if "not available" in body or "not found" in body or "isn't on bettercricket" in body:
            return "the page says the club is not available"
        return "the home page did not finish loading"


def _write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


async def draw_club(renderer, slug: str, *, base: Optional[str] = None) -> int:
    """Draw one club's home page and write the file. Returns the bytes written; raises
    ``NotReady`` when the page is not worth drawing yet, anything else on a real failure."""
    root = (base or club_teaser_images.render_base_url()).rstrip("/")
    data = await renderer.shoot_home(f"{root}/{slug}")
    if not data or data[:8] != b"\x89PNG\r\n\x1a\n":
        raise RuntimeError("the renderer did not return a PNG")
    _write_atomic(image_path(slug), data)
    return len(data)


_RUN_LOCK = asyncio.Lock()


async def draw_pending(session_maker, *, limit: int = BATCH, club_slug: Optional[str] = None,
                       apply: bool = True, renderer_factory=None,
                       base: Optional[str] = None) -> dict:
    """Draw the pictures that are due. Never raises for one club's failure. A club that is
    simply not ready (no games yet, a locked page) is counted in ``waiting`` and tried again on
    the next pass; a real failure is listed in ``failed``. Chromium is only started when there
    is a club to draw."""
    if _RUN_LOCK.locked():
        return {"status": "busy"}
    async with _RUN_LOCK:
        summary: dict = {"status": "ok", "due": 0, "drawn": 0, "waiting": [], "failed": []}
        try:
            async with session_maker() as s:
                clubs = await candidates(s, max(0, min(int(limit), 50)), club_slug=club_slug)
            summary["due"] = len(clubs)
            if not apply or not clubs:
                summary["clubs"] = [{"slug": c["slug"], "name": c["name"]} for c in clubs]
                return summary
            factory = renderer_factory or HomeRenderer
            async with factory() as renderer:
                for c in clubs:
                    try:
                        await draw_club(renderer, c["slug"], base=base)
                        summary["drawn"] += 1
                    except NotReady as e:
                        summary["waiting"].append({"slug": c["slug"], "why": str(e)})
                    except Exception as e:  # noqa: BLE001 - one club must not stop the batch
                        logger.warning("Club page picture failed for %s: %s", c["slug"], e)
                        summary["failed"].append({"slug": c["slug"], "error": str(e)[:200]})
            return summary
        except Exception as e:  # noqa: BLE001 - no Chromium, no database: reported, never raised
            logger.exception("Club page picture batch failed")
            summary.update(status="error", error=str(e)[:300])
            return summary


# ── Choosing clubs by hand (the script and the All Clubs button) ───────────
#
# ``draw_pending`` above is the automatic job: live customers only, newest first, a picture
# only when one is missing or old. A Super Admin asking for a picture is different: it is
# always redrawn (that is what "re-build" means), for any club whose page is public, and a club
# that cannot be drawn is named with the reason rather than silently dropped.

MAX_MANUAL = 1000
PAUSE_SECONDS = 1.0     # between clubs, so a long list is a trickle on our own site and not a burst
KEEP_RESULTS = 60


def why_not_public(row) -> Optional[str]:
    """The reason a club's home page cannot be drawn, or None when it can. Mirrors what the
    public image route and ``vars_by_club_ids`` require, so a picture drawn here is one the
    email can actually use."""
    if row.get("archived_at") is not None:
        return "archived, so its public page is offline"
    if not row.get("is_active"):
        return "inactive, so its public page is offline"
    if row.get("password_protected"):
        return "its page is behind a Draft PIN"
    if row.get("is_marketing_outreach"):
        return "the BetterCricket outreach club, which has no public page"
    if not valid_slug(row.get("slug")):
        return "it has no usable web address"
    return None


async def resolve_clubs(session: AsyncSession, *, org_ids: Optional[Iterable] = None,
                        slugs: Optional[Iterable[str]] = None, everyone: bool = False) -> tuple:
    """``(targets, skipped)`` for a chosen set of clubs. ``targets`` are ``{org_id, slug, name}``
    in name order; ``skipped`` are ``{ref, name, why}`` for every club that was asked for and
    cannot be drawn, including ids and slugs that match nothing. Association workspaces are not
    clubs and never match. ``everyone`` takes every public club."""
    cols = ("o.id, o.slug, o.name, o.archived_at, o.is_active, "
            "o.password_protected, o.is_marketing_outreach")
    base = f"SELECT {cols} FROM organisations o WHERE o.workspace_kind IS NULL"
    asked: list = []
    if everyone:
        rows = (await session.execute(text(base))).mappings().all()
    else:
        ids = [str(i) for i in (org_ids or [])]
        sl = [str(s).strip().lower() for s in (slugs or []) if str(s).strip()]
        asked = ids + sl
        rows = []
        if ids:
            rows += (await session.execute(text(
                base + " AND o.id = ANY(CAST(:ids AS uuid[]))"), {"ids": ids})).mappings().all()
        if sl:
            rows += (await session.execute(text(
                base + " AND o.slug = ANY(CAST(:sl AS text[]))"), {"sl": sl})).mappings().all()
    targets, skipped, seen = [], [], set()
    for r in rows:
        r = dict(r)
        if str(r["id"]) in seen:
            continue
        seen.add(str(r["id"]))
        why = why_not_public(r)
        if why:
            if not everyone:   # "all" is every public club: the others are simply not in it
                skipped.append({"ref": str(r["id"]), "name": r["name"], "why": why})
        else:
            targets.append({"org_id": str(r["id"]), "slug": r["slug"], "name": r["name"]})
    found = seen | {str(r["slug"]) for r in rows}
    for ref in dict.fromkeys(asked):
        if ref not in found:
            skipped.append({"ref": ref, "name": None, "why": "no such club"})
    targets.sort(key=lambda t: (t["name"] or "").lower())
    return targets, skipped


async def draw_clubs(renderer, targets: list, *, base: Optional[str] = None,
                     pause: float = PAUSE_SECONDS, should_stop=None, on_result=None) -> list:
    """Draw each target in turn and return one result per club: ``drawn``, ``waiting`` (the page
    has no data yet or is locked) or ``failed``. One club failing never stops the rest.
    ``should_stop()`` is checked between clubs; ``on_result(result)`` is awaited after each."""
    results: list = []
    for i, t in enumerate(targets):
        if should_stop is not None and should_stop():
            break
        try:
            r = {"status": "drawn", "bytes": await draw_club(renderer, t["slug"], base=base)}
        except NotReady as e:
            r = {"status": "waiting", "detail": str(e)}
        except Exception as e:  # noqa: BLE001 - one club must not stop the batch
            logger.warning("Club page picture failed for %s: %s", t["slug"], e)
            r = {"status": "failed", "detail": str(e)[:200]}
        r.update(org_id=t["org_id"], slug=t["slug"], name=t["name"])
        results.append(r)
        if on_result is not None:
            try:
                await on_result(r)
            except Exception:  # noqa: BLE001
                logger.exception("Club page pictures: a result callback failed")
        if pause and i < len(targets) - 1:
            await asyncio.sleep(pause)
    return results


# One list at a time, in the server's own process, like the public-page rebuild: a long list is
# a background job the screen polls, and a restart of the server ends it (the clubs already
# drawn keep their pictures).
_bulk: dict = {"running": False, "cancel": False, "total": 0, "done": 0, "drawn": 0, "waiting": 0,
               "failed": 0, "current": None, "started_at": None, "finished_at": None,
               "error": None, "results": []}
_bulk_tasks: set = set()


def bulk_status() -> dict:
    return {k: (list(v) if isinstance(v, list) else v) for k, v in _bulk.items()}


def cancel_bulk() -> bool:
    """Stop after the club being drawn now. True when a list was running."""
    if _bulk["running"]:
        _bulk["cancel"] = True
        return True
    return False


async def start_bulk(session_maker, org_ids: Iterable, *, renderer_factory=None,
                     base: Optional[str] = None, pause: float = PAUSE_SECONDS) -> dict:
    """Start drawing the chosen clubs in the background. Returns ``{started, queued, skipped,
    reason}`` and never raises. ``started`` is False, with ``reason``, when a list is already
    running, nothing was chosen, nothing chosen can be drawn, or there is no event loop."""
    out: dict = {"started": False, "queued": 0, "skipped": [], "reason": None}
    try:
        ids = list(dict.fromkeys(str(i) for i in org_ids))
        if not ids:
            out["reason"] = "Choose at least one club."
            return out
        if len(ids) > MAX_MANUAL:
            out["reason"] = f"At most {MAX_MANUAL} clubs at a time. Narrow the list."
            return out
        if _bulk["running"]:
            out["reason"] = "A list is already being drawn. Wait for it to finish or cancel it first."
            return out
        async with session_maker() as s:
            targets, skipped = await resolve_clubs(s, org_ids=ids)
        out["skipped"] = skipped
        if not targets:
            out["reason"] = "None of those clubs have a public page that can be drawn."
            return out
        if _bulk["running"]:   # another request got in while the clubs were being looked up
            out["reason"] = "A list is already being drawn. Wait for it to finish or cancel it first."
            return out
        _bulk.update(running=True, cancel=False, total=len(targets), done=0, drawn=0, waiting=0,
                     failed=0, current=None, started_at=time.time(), finished_at=None,
                     error=None, results=[])
        task = asyncio.get_running_loop().create_task(
            _bulk_run(targets, renderer_factory, base, pause))
        _bulk_tasks.add(task)
        task.add_done_callback(_bulk_tasks.discard)
        out.update(started=True, queued=len(targets))
        return out
    except Exception as e:  # noqa: BLE001
        logger.exception("Club page pictures: could not start a list")
        _bulk["running"] = False
        out["reason"] = str(e)[:200]
        return out


async def _bulk_run(targets: list, renderer_factory, base, pause) -> None:
    async def record(r: dict) -> None:
        _bulk["done"] += 1
        _bulk[{"drawn": "drawn", "waiting": "waiting"}.get(r["status"], "failed")] += 1
        _bulk["results"] = (_bulk["results"] + [
            {k: r.get(k) for k in ("org_id", "slug", "name", "status", "detail")}])[-KEEP_RESULTS:]
        nxt = targets[_bulk["done"]] if _bulk["done"] < len(targets) else None
        _bulk["current"] = nxt["name"] if nxt else None

    try:
        _bulk["current"] = targets[0]["name"]
        async with (renderer_factory or HomeRenderer)() as renderer:
            await draw_clubs(renderer, targets, base=base, pause=pause,
                             should_stop=lambda: _bulk["cancel"], on_result=record)
    except Exception as e:  # noqa: BLE001 - no Chromium: shown on the screen, never raised
        logger.exception("Club page pictures: the list stopped")
        _bulk["error"] = str(e)[:300]
    finally:
        _bulk.update(running=False, current=None, finished_at=time.time())
