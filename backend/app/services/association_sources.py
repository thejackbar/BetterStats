"""BetterAssociation: saved association links, their grades, and the weekends a
set of grades plays.

A workspace saves an association's play.cricket.com.au club page once (see
association_sources_ddl). From it:

  grades(ca_org_id)        the association's seasons and, for one season (the
                           current one by default), its grades;
  weeks(grade_ids)         every Monday-to-Sunday week the grades play, with each
                           grade's match count, finished and upcoming counts and
                           round name, plus the week to default to for upcoming
                           posts (``next_week``) and for results (``last_week``).

A weekend then reaches every existing reader as ``week_link(grade, monday)``
(social_competition), so fixtures, results, lineups, team of the week and the
Performance Tracker all read the same matches. Nothing here writes a club's data.

Outbound reads are bounded: at most ``MAX_GRADES`` grades a call, ``_PARALLEL``
at a time, and the grade match lists come from the grassroots client's
in-process cache.
"""
from __future__ import annotations

import asyncio
import re
from datetime import date, datetime, timedelta, timezone

from app.services import grassroots_scores_client as gr
from app.services import playhq_client as ph
from app.services.social_competition import _match_day_time, _week_round_name, week_monday

_UUID = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
_CLUB_RE = re.compile(rf"/(?:club|association|organisation)s?/(?:([^/?#]+)/)?({_UUID})", re.I)
_UUID_RE = re.compile(_UUID)

MAX_GRADES = 40
_PARALLEL = 4

_LIVE = "2"
_DONE = "3"
_AHEAD = {"0", "1", "2"}

INVALID_MESSAGE = (
    "Paste the association's page on play.cricket.com.au, for example "
    "play.cricket.com.au/club/perth-scorchers-women-s-league/93af5915-…"
)


def parse_source_url(raw: str) -> dict | None:
    """``{ca_org_id, slug}`` from a pasted association page, or None.

    A match or grade link is refused here: its id names a match or a grade, not
    the association, and would look like a source with no grades."""
    text = (raw or "").strip()
    if not text:
        return None
    if re.search(r"/(match|grade)/", text, re.I):
        return None
    m = _CLUB_RE.search(text)
    if m:
        return {"ca_org_id": m.group(2).lower(), "slug": (m.group(1) or "").strip()}
    u = _UUID_RE.fullmatch(text)
    if u:
        return {"ca_org_id": u.group(0).lower(), "slug": ""}
    return None


def name_from_slug(slug: str) -> str:
    """'perth-scorchers-women-s-league' -> "Perth Scorchers Women's League".

    Cricket Australia serves no organisation name to our key, so this is a first
    guess the person can rename."""
    s = re.sub(r"-s-", "'s-", (slug or "").strip("-").lower())
    s = re.sub(r"-s$", "'s", s)
    small = {"of", "and", "the"}
    words = [w for w in s.split("-") if w]
    out = []
    for i, w in enumerate(words):
        out.append(w if (i and w in small) else (w[:1].upper() + w[1:]))
    return " ".join(out)


async def seasons(ca_org_id: str) -> list[dict]:
    """The association's seasons, newest first: ``{id, name, current}``."""
    raw = await ph.get_seasons(ca_org_id)
    out = []
    for s in raw or []:
        if not isinstance(s, dict) or not s.get("id"):
            continue
        out.append({
            "id": str(s["id"]).lower(),
            "name": s.get("name") or "",
            "current": bool(s.get("isCurrentSeason")),
            "start": (s.get("startDate") or "")[:10],
        })
    out.sort(key=lambda s: s["start"], reverse=True)
    return out


async def grades(ca_org_id: str, season_id: str | None = None) -> dict:
    """``{seasons, season_id, grades: [{id, name}]}`` for one season, the
    current one when none is named (else the newest)."""
    ss = await seasons(ca_org_id)
    if not ss:
        return {"seasons": [], "season_id": None, "grades": []}
    pick = None
    if season_id:
        pick = next((s for s in ss if s["id"] == season_id.lower()), None)
    if pick is None:
        pick = next((s for s in ss if s["current"]), None) or ss[0]
    raw = await ph.get_grades(ca_org_id, pick["id"])
    out = []
    seen: set[str] = set()
    for g in raw or []:
        gid = str((g or {}).get("id") or "").lower()
        if gid and gid not in seen:
            seen.add(gid)
            out.append({"id": gid, "name": (g.get("name") or "").strip()})
    return {"seasons": ss, "season_id": pick["id"], "grades": out}


def _sat(monday: str) -> str:
    return (date.fromisoformat(monday) + timedelta(days=5)).isoformat()


def week_label(monday: str) -> str:
    """'Sat 13 Dec': the Saturday a week is known by at a cricket club."""
    d = date.fromisoformat(monday) + timedelta(days=5)
    return f"{d.strftime('%a')} {d.day} {d.strftime('%b')}"


def build_weeks(per_grade: dict[str, list[dict]], today: str | None = None) -> dict:
    """Pure: the weeks a set of grades plays (see ``weeks``)."""
    today = today or datetime.now(timezone.utc).date().isoformat()
    this_week = week_monday(today) or today
    weeks: dict[str, dict] = {}

    def slot(monday: str, gid: str) -> dict:
        w = weeks.setdefault(monday, {"week": monday, "sat": _sat(monday), "label": week_label(monday), "grades": {}})
        return w["grades"].setdefault(gid, {"fixtures": 0, "results": 0, "done": 0, "live": 0, "ahead": 0, "_f": [], "_r": []})

    for gid, matches in per_grade.items():
        for m in matches or []:
            first = week_monday(_match_day_time(m)[0])
            last = week_monday(_match_day_time(m, last=True)[0])
            status = str(m.get("statusId"))
            if first:
                g = slot(first, gid)
                g["fixtures"] += 1
                g["_f"].append(m)
                if status in _AHEAD:
                    g["ahead"] += 1
            if last:
                g = slot(last, gid)
                g["results"] += 1
                g["_r"].append(m)
                if status == _DONE:
                    g["done"] += 1
                elif status == _LIVE:
                    g["live"] += 1

    out = []
    for monday in sorted(weeks):
        w = weeks[monday]
        tot = {"fixtures": 0, "results": 0, "done": 0, "live": 0, "ahead": 0}
        for g in w["grades"].values():
            g["round"] = _week_round_name(g["_f"] or g["_r"])
            g["result_round"] = _week_round_name(g["_r"] or g["_f"])
            del g["_f"], g["_r"]
            for k in tot:
                tot[k] += g[k]
        out.append({**w, **tot})

    # Known by its Saturday: on a Friday the results default is last weekend and
    # the fixtures default this one; from Saturday the results move on.
    ahead = [w["week"] for w in out if w["ahead"] and w["sat"] >= today]
    played = [w["week"] for w in out if (w["done"] or w["live"]) and w["sat"] <= today]
    return {
        "weeks": out,
        "this_week": this_week,
        "next_week": ahead[0] if ahead else (out[-1]["week"] if out else None),
        "last_week": played[-1] if played else (out[0]["week"] if out else None),
    }


async def weeks(grade_ids: list[str], today: str | None = None) -> dict:
    """Every week the grades play (``build_weeks``), reading each grade's match
    list at most ``_PARALLEL`` at a time. A grade that cannot be read is named in
    ``failed`` and left out, never guessed."""
    ids = []
    for g in grade_ids:
        gid = (g or "").strip().lower()
        if _UUID_RE.fullmatch(gid) and gid not in ids:
            ids.append(gid)
    ids = ids[:MAX_GRADES]
    sem = asyncio.Semaphore(_PARALLEL)

    async def one(gid: str):
        async with sem:
            try:
                return gid, await gr.get_grade_matches(gid)
            except Exception:  # noqa: BLE001 - one grade must not blank the rest
                return gid, None

    got = await asyncio.gather(*(one(g) for g in ids))
    per_grade = {gid: ms for gid, ms in got if ms}
    failed = [gid for gid, ms in got if not ms]
    return {**build_weeks(per_grade, today), "failed": failed}


__all__ = [
    "MAX_GRADES", "INVALID_MESSAGE", "parse_source_url", "name_from_slug", "seasons", "grades",
    "build_weeks", "weeks", "week_label",
]
