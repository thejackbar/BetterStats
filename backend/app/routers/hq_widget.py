"""Read-only feed for the Meta Ads HQ phone widget.

The HQ page (`SuperMetaAds.jsx`) is signed-in only, through the session cookie, and a
phone widget cannot sign in. A scheduled task reads this feed every hour and hands the
widget a copy, so this route answers to one long-lived token held in the task's
environment (`X-Widget-Token` against `settings.hq_widget_token`), never to a login.

Rules this route keeps:

* Fails closed. With no token configured, or one shorter than 32 characters, the route
  answers 404 to everyone, so a server that never set it shows nothing.
* Read only, GET only, and nothing else in the app accepts this token.
* Every figure comes from the same service, or the same route body, the HQ page reads,
  so the phone and the page cannot disagree. The club list is folded exactly as
  `frontend/src/pages/admin/metaAdsClubs.js` `mergeClubs` folds it; change both together.
* No contact email, no person's name: only club names, stages and where they came from.
  The phone can show it on a locked screen.
"""
from __future__ import annotations

import asyncio
import hmac
import logging
import time
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.config.settings import settings
from app.models.db import async_session_maker
from app.services import meta_ads

router = APIRouter(prefix="/hq-widget", tags=["hq-widget"])

# Bump when the payload's shape changes (CLAUDE.md rule 17).
FEED_VERSION = 1
MIN_TOKEN_LENGTH = 32

# The HQ page's period buttons (SuperMetaAds.jsx PERIODS) and its two scopes. A view's key is
# the two joined ("d7All", "h24Camp"): letters and digits only, as the widget's data file needs.
PERIODS = (("h24", 1), ("d7", 7), ("d14", 14), ("d30", 30), ("whole", 730))
SCOPES = (("Camp", "campaign"), ("All", "all"))
LATEST_COMPLETED = 3

# Ten views is about forty reads, which takes longer than the 60 seconds nginx gives an API
# call. So the feed is built in the background on its own session and the last good copy is
# kept. A request waits up to WAIT_SECONDS for a fresh build; past that it gets the last
# good copy, whose "at" says how old it is. A copy younger than FRESH_SECONDS is served as is.
FRESH_SECONDS = 10 * 60
WAIT_SECONDS = 45
_cache: dict = {"built": 0.0, "body": None}
_build_task: asyncio.Task | None = None
log = logging.getLogger(__name__)

# metaAdsClubs.js STAGES and ORIGINS, in the same order.
_STAGE_RANK = {"searched": 1, "viewed": 2, "selected": 3, "terms": 4, "completed": 5}
_ORIGIN_ORDER = ["email", "meta", "google", "ai", "social", "referral", "campaign_other", "direct", "unknown"]
_ORIGIN_LABEL = {
    "email": "Email", "meta": "Meta ad", "google": "Google", "ai": "AI assistant",
    "social": "Shared link", "referral": "Other site", "campaign_other": "Other campaign",
    "direct": "Direct", "unknown": "Unknown",
}


def token_matches(given: str | None, configured: str | None) -> bool:
    if not configured or len(configured) < MIN_TOKEN_LENGTH or not given:
        return False
    return hmac.compare_digest(given.encode(), configured.encode())


async def require_widget_token(x_widget_token: str | None = Header(default=None)) -> None:
    if not token_matches(x_widget_token, settings.hq_widget_token):
        raise HTTPException(status_code=404, detail="Not Found")


def _stage_of_step(furthest_step: str | None) -> str:
    if furthest_step == "Registration completed":
        return "completed"
    if furthest_step == "Reached Terms & privacy":
        return "terms"
    return "selected"


def _origin_rank(origin: dict | None) -> int:
    channel = (origin or {}).get("channel")
    return _ORIGIN_ORDER.index(channel) if channel in _ORIGIN_ORDER else len(_ORIGIN_ORDER)


def merge_clubs(selected: dict | None, searched: dict | None, season_page: dict | None) -> list[dict]:
    """The HQ club list, one row per club with its furthest stage (metaAdsClubs.mergeClubs)."""
    out: dict[str, dict] = {}

    def take(c: dict, stage: str, hidden: bool) -> None:
        key = (c.get("key") or c.get("name") or "").strip().lower()
        if not key:
            return
        m = out.get(key)
        if m is None:
            m = {"key": key, "name": (c.get("name") or "").strip(), "stage": stage,
                 "origin": None, "last_at": None, "hidden": False}
            out[key] = m
        if _STAGE_RANK[stage] > _STAGE_RANK[m["stage"]]:
            m["stage"] = stage
        last = c.get("last_at")
        if last and (not m["last_at"] or last > m["last_at"]):
            m["last_at"] = last
        origin = c.get("origin")
        if origin and (m["origin"] is None or _origin_rank(origin) < _origin_rank(m["origin"])):
            m["origin"] = origin
        m["hidden"] = m["hidden"] or hidden

    for c in (selected or {}).get("clubs") or []:
        take(c, _stage_of_step(c.get("furthest_step")), False)
    for c in (selected or {}).get("hidden_clubs") or []:
        take(c, _stage_of_step(c.get("furthest_step")), True)
    for c in (searched or {}).get("clubs") or []:
        take(c, "selected" if c.get("selected") else "searched", False)
    for c in (searched or {}).get("hidden_clubs") or []:
        take(c, "selected" if c.get("selected") else "searched", True)
    for c in (season_page or {}).get("clubs") or []:
        take(c, "viewed", False)
    for c in (season_page or {}).get("hidden_clubs") or []:
        take(c, "viewed", True)
    return sorted(out.values(), key=lambda r: r["last_at"] or "", reverse=True)


def view_from(rows: list[dict], visitors: int) -> dict:
    """One period and scope: the counts the HQ chips show, and the newest completed clubs.
    Clubs flagged as tests are left out, as the page leaves them out by default."""
    visible = [r for r in rows if not r["hidden"]]
    counts = {stage: 0 for stage in _STAGE_RANK}
    for r in visible:
        counts[r["stage"]] += 1
    completed = [r for r in visible if r["stage"] == "completed"][:LATEST_COMPLETED]
    return {
        "visitors": visitors,
        "clubs": len(visible),
        "completed": counts["completed"],
        "terms": counts["terms"],
        "selected": counts["selected"],
        "latest": [{
            "name": r["name"],
            "origin": _ORIGIN_LABEL.get((r["origin"] or {}).get("channel") or "unknown", "Unknown"),
            "at": r["last_at"],
        } for r in completed],
    }


def headline_from(summary: dict, signup_rows: list[dict] | None) -> dict | None:
    """The HQ headline strip (metaAdsKpi.computeKpis): spend, trial signups, cost per trial,
    paid clubs. Cost per trial is withheld, with the reason, by the same two rules."""
    campaign = summary.get("campaign")
    if not campaign:
        return None
    streams = summary.get("streams") or []
    trial = next((s for s in streams if s.get("stream") == "trial"), None)
    rows = signup_rows if isinstance(signup_rows, list) else None

    pre_cutoff = 0
    since = summary.get("counting_since")
    if since and rows:
        cutoff = datetime.fromisoformat(since)
        for r in rows:
            at = r.get("signed_up_at")
            if at and datetime.fromisoformat(at) < cutoff:
                pre_cutoff += 1
    spend_mismatch = float(summary.get("unattributed_spend") or 0) < -0.5
    withheld = pre_cutoff > 0 or spend_mismatch
    cost = trial.get("cost_per_result") if trial else None
    trials = int(trial.get("results") or 0) if trial else None
    out = {
        "spend": round(float(campaign.get("spend") or 0), 2),
        "trials": trials,
        "costPerTrial": cost if (not withheld and cost is not None) else None,
        "costWithheld": withheld,
        "converted": sum(1 for r in rows if r.get("converted_to_paid")) if rows is not None else None,
        "snapshotAt": summary.get("last_updated"),
    }
    # A figure we cannot give is left out, never sent as null: the widget's data file holds
    # numbers and texts only, and the widget reads a missing figure as a dash.
    return {k: v for k, v in out.items() if v is not None}


async def build_feed(db: AsyncSession) -> dict:
    """Everything the phone widget draws, for every period and both scopes."""
    from app.routers.meta_ads import ad_signups

    summary = await meta_ads.get_latest_summary(db)
    signups = await ad_signups(db=db, _=None)
    views: dict[str, dict] = {}
    for scope_key, scope in SCOPES:
        for label, days in PERIODS:
            selected = await meta_ads.get_selected_clubs(db, days, scope)
            searched = await meta_ads.get_searched_clubs(db, days, scope)
            season = await meta_ads.get_season_page_clubs(db, days, scope)
            onsite = await meta_ads.get_onsite_traffic(db, min(days, 365), scope)
            visitors = int(((onsite or {}).get("meta") or {}).get("visitors") or 0)
            views[label + scope_key] = view_from(merge_clubs(selected, searched, season), visitors)
    return {
        "version": FEED_VERSION,
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "headline": headline_from(summary, (signups or {}).get("rows")),
        "views": views,
    }


async def _rebuild() -> None:
    """Background build on its own session. Never raises: a failed build keeps the last copy."""
    try:
        async with async_session_maker() as db:
            body = await build_feed(db)
        _cache["body"] = body
        _cache["built"] = time.monotonic()
    except Exception:  # noqa: BLE001
        log.exception("hq_widget: feed build failed; keeping the last good copy")


def _start_build() -> asyncio.Task:
    global _build_task
    if _build_task is None or _build_task.done():
        _build_task = asyncio.create_task(_rebuild())
    return _build_task


@router.get("/meta-ads")
async def meta_ads_feed(_: None = Depends(require_widget_token)):
    """The last good copy of the feed, rebuilt when it is more than ten minutes old."""
    fresh = _cache["body"] is not None and time.monotonic() - _cache["built"] < FRESH_SECONDS
    if not fresh:
        task = _start_build()
        try:
            await asyncio.wait_for(asyncio.shield(task), WAIT_SECONDS)
        except asyncio.TimeoutError:
            pass  # still building: the copy we have, if any, goes out now
    if _cache["body"] is None:
        # Our own 503 (nginx passes it through): the first build is still running.
        raise HTTPException(status_code=503, detail="The feed is still being built. Try again in a few minutes.")
    return _cache["body"]
