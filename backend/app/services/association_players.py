"""BetterAssociation player spotlight: pick a club in the association, pick one
of its players, read their career and season figures, and make posts from them.

Everything here is Cricket Australia's public record, read live or from the
shared career cache. Nothing here reads or writes a BetterCricket club's own
players, merges or stats, and nothing is written for a player at all.

  association_clubs(db, org)      every club with a side in the workspace's
                                  saved associations this season (their ticked
                                  grades), with the grades it plays in and its
                                  crest from the workspace's crest library.
  club_players(db, org, club_id)  everyone the club has on play.cricket.com.au:
                                  career totals from ``ca_club_careers`` (read in
                                  the background, ``performance_season``), and
                                  who is playing in the association this season
                                  (the grade season lists). Profiles that look
                                  like one person are named in ``similar``.
  player(db, org, profiles, year) one or more profiles read as ONE player: the
                                  TEMPORARY MERGE. The career is each profile's
                                  club record added together; a season is every
                                  season the profiles' clubs hold in that cricket
                                  year (July to June), read per club with a
                                  ``seasonId``. The merge lives in the request:
                                  the club's data is untouched and nothing is
                                  remembered.

A profile is ``club_id:participant_id``. Every club named must be one of the
workspace's association clubs, so these routes never read an arbitrary club.

Outbound reads are bounded: ``MAX_GRADES`` grades, ``MAX_PROFILES`` profiles,
``MAX_SEASON_READS`` club seasons a call, ``_PARALLEL`` at a time, every list
paged by ``performance_season._stats_pages`` with its page cap. Season lists
and club season figures are kept in process for ``SEASON_TTL``.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from datetime import datetime, timezone

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.services import association_sources as asrc
from app.services import ca_player_stats as cps
from app.services import grassroots_scores_client as gr
from app.services import performance_season as pss
from app.services import playhq_client as ph
from app.services.social_competition import _club_of, _crests, _sides, short_club

log = logging.getLogger(__name__)

MAX_GRADES = 40
MAX_PROFILES = 6
MAX_SEASON_READS = 12
SEASON_PAGES = 20
SEASON_TTL = 30 * 60
_CACHE_MAX = 300
_PARALLEL = 4

_club_seasons_cache: dict[str, tuple[float, list[dict]]] = {}
_club_season_stats_cache: dict[tuple[str, str], tuple[float, dict[str, dict]]] = {}


def _bounded_put(cache: dict, key, value) -> None:
    if len(cache) >= _CACHE_MAX:
        for k in sorted(cache, key=lambda k: cache[k][0])[: _CACHE_MAX // 4]:
            cache.pop(k, None)
    cache[key] = (time.time(), value)


async def _gather_bounded(fns: list, limit: int = _PARALLEL) -> list:
    sem = asyncio.Semaphore(limit)

    async def run(fn):
        async with sem:
            try:
                return await fn()
            except Exception as exc:  # noqa: BLE001 - one read must not sink the rest
                return exc
    return await asyncio.gather(*[run(f) for f in fns])


# ── Clubs in the association ──────────────────────────────────────────────────

_source_grades_cache: dict[str, tuple[float, dict]] = {}


async def _source_grades(ca_org_id: str) -> dict:
    """An association's current grades, kept in process for ``SEASON_TTL``."""
    hit = _source_grades_cache.get(ca_org_id)
    if hit and time.time() - hit[0] < SEASON_TTL:
        return hit[1]
    data = await asrc.grades(ca_org_id)
    if data.get("grades"):
        _bounded_put(_source_grades_cache, ca_org_id, data)
    return data


async def _workspace_grades(db: AsyncSession, org) -> tuple[list[dict], list[str]]:
    """The ticked grades of every saved association, this season:
    ``[{id, name, source}]``, and the associations that could not be read."""
    rows = (await db.execute(text(
        "SELECT id, ca_org_id, name, grade_picks FROM association_sources "
        "WHERE organisation_id = CAST(:org AS uuid) AND archived_at IS NULL ORDER BY created_at"
    ), {"org": str(org.id)})).mappings().all()
    out, failed, seen = [], [], set()
    for r in rows:
        picks = r["grade_picks"]
        picks = json.loads(picks) if isinstance(picks, str) else (picks or [])
        picks = {str(p).lower() for p in picks if isinstance(p, str)}
        try:
            data = await _source_grades(r["ca_org_id"])
        except Exception as exc:  # noqa: BLE001
            log.warning("association %s grades failed: %s", r["ca_org_id"], exc)
            failed.append(r["name"] or "Association")
            continue
        for g in data.get("grades") or []:
            if (not picks or g["id"] in picks) and g["id"] not in seen:
                seen.add(g["id"])
                out.append({"id": g["id"], "name": g["name"], "source": r["name"] or ""})
    return out[:MAX_GRADES], failed


async def association_clubs(db: AsyncSession, org) -> dict:
    """``{clubs: [{id, name, short, logo, colour, grades: [{id, name, team}]}],
    grades, failed, no_sources}``, clubs by name."""
    grades, failed = await _workspace_grades(db, org)
    if not grades:
        n = (await db.execute(text(
            "SELECT COUNT(*) FROM association_sources WHERE organisation_id = CAST(:org AS uuid) AND archived_at IS NULL"
        ), {"org": str(org.id)})).scalar() or 0
        return {"clubs": [], "grades": [], "failed": failed, "no_sources": n == 0}
    lists = await _gather_bounded([lambda g=g: gr.get_grade_matches(g["id"]) for g in grades])
    clubs: dict[str, dict] = {}
    for g, matches in zip(grades, lists):
        if isinstance(matches, Exception):
            failed.append(g["name"])
            continue
        for m in matches:
            for t in list(_sides(m)) + list(m.get("teams") or []):
                c = _club_of(t)
                if not c["id"]:
                    continue
                held = clubs.setdefault(c["id"], {"id": c["id"], "name": c["name"], "short": short_club(c["name"]),
                                                  "_raw_logo": c["logo"], "grades": {}})
                if not held["_raw_logo"] and c["logo"]:
                    held["_raw_logo"] = c["logo"]
                held["grades"].setdefault(g["id"], {"id": g["id"], "name": g["name"], "source": g["source"],
                                                    "team": t.get("displayName") or t.get("name") or ""})
    ordered = sorted(clubs.values(), key=lambda c: c["short"].lower())
    crests = await _crests(db, org, [(c["id"], c["_raw_logo"], c["name"]) for c in ordered])
    out = []
    for c, cr in zip(ordered, crests):
        out.append({"id": c["id"], "name": c["name"], "short": c["short"], "logo": cr.get("logo"),
                    "colour": cr.get("colour"), "grades": list(c["grades"].values())})
    return {"clubs": out, "grades": grades, "failed": failed, "no_sources": False}


async def _club_index(db: AsyncSession, org) -> dict[str, dict]:
    return {c["id"]: c for c in (await association_clubs(db, org))["clubs"]}


# ── A club's players ──────────────────────────────────────────────────────────

def _career_status(row: dict | None) -> dict:
    if not row:
        return {"status": "pending", "fetched_at": None}
    ready = row.get("fetched_at") is not None and pss.career_shape(row.get("data")) >= pss.CAREER_SHAPE
    status = "ready" if ready else ("failed" if row.get("status") in ("error", "stopped") else "pending")
    return {"status": status, "fetched_at": row["fetched_at"].isoformat() if row.get("fetched_at") else None,
            "reading": row.get("status") == "fetching", "error": row.get("error") if status == "failed" else None}


def _career_data(row: dict | None) -> dict:
    data = (row or {}).get("data") or {}
    if isinstance(data, str):
        data = json.loads(data)
    return {k: v for k, v in data.items() if k != pss.SHAPE_KEY}


_WORD = re.compile(r"[^a-z ]+")


def _name_key(name: str) -> tuple[str, str]:
    """(surname, first names) in plain lower case letters."""
    words = _WORD.sub("", (name or "").lower().replace("-", " ")).split()
    if not words:
        return "", ""
    return words[-1], " ".join(words[:-1])


def _same_person_hint(fa: str, fb: str) -> bool:
    """First names that could be one person's: equal, or the same first letter
    with one an initial, one the start of the other, or the first three letters
    alike (Tom and Thomas do not meet this; the person can still merge them)."""
    if fa == fb:
        return True
    a, b = (fa.split(" ")[0] if fa else ""), (fb.split(" ")[0] if fb else "")
    if not a or not b or a[0] != b[0]:
        return False
    return len(a) == 1 or len(b) == 1 or a.startswith(b) or b.startswith(a) or a[:3] == b[:3]


def similar_groups(players: list[dict]) -> list[dict]:
    """Profiles that may be one person: the same name, or the same surname with
    one first name the start of the other (Sam / Samuel, J / James). A hint for
    the person to check, never a merge."""
    by_surname: dict[str, list[dict]] = {}
    for p in players:
        sur, first = _name_key(p["name"])
        if sur:
            by_surname.setdefault(sur, []).append((first, p))
    groups = []
    for sur, rows in by_surname.items():
        if len(rows) < 2:
            continue
        used: set[str] = set()
        for i, (fa, pa) in enumerate(rows):
            if pa["pid"] in used:
                continue
            group = [pa]
            for fb, pb in rows[i + 1:]:
                if pb["pid"] in used:
                    continue
                if _same_person_hint(fa, fb):
                    group.append(pb)
            if len(group) > 1:
                used.update(p["pid"] for p in group)
                exact = len({_name_key(p["name"]) for p in group}) == 1
                groups.append({"pids": [p["pid"] for p in group], "names": [p["name"] for p in group],
                               "reason": "same name" if exact else "similar name"})
    return groups


async def _season_in_grades(grade_ids: list[str]) -> list[dict | Exception]:
    return await _gather_bounded([lambda gid=gid: pss.grade_season(gid) for gid in grade_ids])


async def club_players(db: AsyncSession, org, club_id: str) -> dict:
    club_id = (club_id or "").lower()
    index = await _club_index(db, org)
    club = index.get(club_id)
    if club is None:
        return {"error": "not_in_association"}
    held = await pss.ensure_careers(db, {club_id: club["name"]}, None, min_shape=pss.CAREER_SHAPE)
    row = held.get(club_id)
    career = _career_data(row)
    status = _career_status(row)

    players: dict[str, dict] = {}
    for pid, e in career.items():
        if not isinstance(e, list) or len(e) < 5:
            continue
        players[pid] = {"pid": pid, "name": e[4], "career": {"matches": e[0], "runs": e[1], "wickets": e[2],
                                                             "catches": e[3]}, "season": []}
    grades = club["grades"]
    seasons = await _season_in_grades([g["id"] for g in grades])
    for g, season in zip(grades, seasons):
        if isinstance(season, Exception) or not season:
            continue
        for pid, p in season.items():
            if (p.get("club_id") or "") != club_id:
                continue
            row_ = players.setdefault(pid, {"pid": pid, "name": p["name"], "career": None, "season": []})
            row_["season"].append({"grade": g["name"], "matches": p["matches"], "runs": p["runs"],
                                   "wickets": p["wickets"], "catches": p["catches"]})
    rows = sorted(players.values(), key=lambda p: (not p["season"], -((p["career"] or {}).get("matches") or 0),
                                                   p["name"].lower()))
    return {"club": club, "career": status, "players": rows, "similar": similar_groups(rows)}


# ── One player (one or several profiles) ──────────────────────────────────────

def parse_profiles(raw: str) -> list[tuple[str, str]]:
    out, seen = [], set()
    for part in (raw or "").split(","):
        if ":" not in part:
            continue
        club, pid = (x.strip().lower() for x in part.split(":", 1))
        if club and pid and (club, pid) not in seen:
            seen.add((club, pid))
            out.append((club, pid))
    return out


def cricket_year(start: str) -> str | None:
    """'2025-09-20' -> '2025-26'; a season starting before July belongs to the
    summer that began the July before."""
    if not start or len(start) < 7 or not start[:4].isdigit():
        return None
    y, m = int(start[:4]), int(start[5:7] or 0)
    first = y if m >= 7 else y - 1
    return f"{first}-{str(first + 1)[-2:]}"


async def club_seasons(club_id: str) -> list[dict]:
    hit = _club_seasons_cache.get(club_id)
    if hit and time.time() - hit[0] < SEASON_TTL:
        return hit[1]
    raw = await ph.get_seasons(club_id)
    out = []
    for s in raw or []:
        if not isinstance(s, dict) or not s.get("id"):
            continue
        start = (s.get("startDate") or "")[:10]
        out.append({"id": str(s["id"]).lower(), "name": s.get("name") or "", "start": start,
                    "year": cricket_year(start)})
    out.sort(key=lambda s: s["start"], reverse=True)
    if out:
        _bounded_put(_club_seasons_cache, club_id, out)
    return out


async def club_season_stats(club_id: str, season_id: str) -> dict[str, dict]:
    """participant id -> that club season's record (every grade)."""
    key = (club_id, season_id)
    hit = _club_season_stats_cache.get(key)
    if hit and time.time() - hit[0] < SEASON_TTL:
        return hit[1]
    base = f"{ph.BASE_URL}/participants/organisations/{club_id}"

    async def lst(client, kind):
        url = f"{base}/{kind}-statistics"
        out: dict[str, dict] = {}
        offset = 1
        for _ in range(SEASON_PAGES):
            r = await client.get(url, params=ph._base_params({"seasonId": season_id, "limit": 100, "offset": offset}),
                                 timeout=30)
            if r.status_code == 204 or not r.content:
                break
            r.raise_for_status()
            data = r.json()
            items = data if isinstance(data, list) else (data.get("participants") or data.get("data") or [])
            before = len(out)
            for it in items:
                pid = str(it.get("id") or "").lower()
                if pid:
                    out.setdefault(pid, it)
            if len(items) < 100 or len(out) == before:
                break
            offset += 100
        return list(out.values())

    async with httpx.AsyncClient() as client:
        bat, bowl, fld = await asyncio.gather(lst(client, "batting"), lst(client, "bowling"), lst(client, "fielding"))
    recs = cps.from_rows(bat, bowl, fld, person=pss._person)
    _bounded_put(_club_season_stats_cache, key, recs)
    return recs


async def player(db: AsyncSession, org, profiles: list[tuple[str, str]], year: str | None = None) -> dict:
    if not profiles:
        return {"error": "no_profiles"}
    if len(profiles) > MAX_PROFILES:
        return {"error": "too_many"}
    index = await _club_index(db, org)
    outside = [c for c, _ in profiles if c not in index]
    if outside:
        return {"error": "not_in_association"}
    clubs = {c: index[c]["name"] for c, _ in profiles}
    held = await pss.ensure_careers(db, clubs, None, min_shape=pss.CAREER_SHAPE)

    # Career: each profile's club record.
    prof_out, career_recs, pending = [], [], []
    for club_id, pid in profiles:
        row = held.get(club_id)
        st = _career_status(row)
        entry = _career_data(row).get(pid) if st["status"] == "ready" else None
        rec = cps.unpack(entry[5]) if isinstance(entry, list) and len(entry) > 5 else None
        if st["status"] != "ready":
            pending.append(index[club_id]["short"])
        if rec is not None:
            career_recs.append(rec)
        c = index[club_id]
        prof_out.append({"key": f"{club_id}:{pid}", "club_id": club_id, "pid": pid,
                         "name": (entry[4] if isinstance(entry, list) and len(entry) > 4 else None),
                         "club": c["short"], "club_name": c["name"], "logo": c.get("logo"), "colour": c.get("colour"),
                         "career_status": st["status"],
                         "career": cps.with_rates(rec) if rec else None})

    # The cricket years any of the profiles' clubs hold, newest first.
    club_ids = list(dict.fromkeys(c for c, _ in profiles))
    season_lists = await _gather_bounded([lambda c=c: club_seasons(c) for c in club_ids])
    by_club = {c: (s if isinstance(s, list) else []) for c, s in zip(club_ids, season_lists)}
    years = sorted({s["year"] for ss in by_club.values() for s in ss if s.get("year")}, reverse=True)

    season = None
    if year:
        if year not in years:
            season = {"year": year, "rows": [], "total": None, "error": "no_seasons"}
        else:
            reads = [(c, s) for c in club_ids for s in by_club[c] if s.get("year") == year][:MAX_SEASON_READS]
            got = await _gather_bounded([lambda c=c, s=s: club_season_stats(c, s["id"]) for c, s in reads])
            rows, recs, failed = [], [], []
            for (c, s), stats in zip(reads, got):
                if isinstance(stats, Exception):
                    failed.append(s["name"])
                    continue
                mine = [stats[pid] for cid, pid in profiles if cid == c and pid in stats]
                if not mine:
                    continue
                rec = cps.merge(mine)
                recs.append(rec)
                rows.append({"season_id": s["id"], "season": s["name"], "club": index[c]["short"],
                             "club_id": c, **cps.with_rates(rec)})
            season = {"year": year, "rows": rows, "total": cps.with_rates(cps.merge(recs)) if recs else None,
                      "failed": failed}

    names = [p["name"] for p in prof_out if p["name"]]
    lead = prof_out[0]
    return {
        "profiles": prof_out,
        "merged": len(profiles) > 1,
        "name": names[0] if names else None,
        "club": lead["club"], "club_name": lead["club_name"], "logo": lead["logo"], "colour": lead["colour"],
        "career": {
            "status": "ready" if not pending else "pending",
            "pending": pending,
            "total": cps.with_rates(cps.merge(career_recs)) if career_recs else None,
            "lens": "Each club's own record on play.cricket.com.au, all grades and seasons it holds.",
        },
        "years": years,
        "season": season,
        "as_at": datetime.now(timezone.utc).isoformat(),
    }
