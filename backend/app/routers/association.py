"""BetterAssociation: saved association links, their grades and their weekends.

Routes, all under the association workspace the caller is acting in:

  GET  /admin/association/sources                    saved links, oldest first
  POST /admin/association/sources                    save one ({url, name?}); the same association again returns the saved row
  PATCH /admin/association/sources/{id}              rename, or keep the ticked grades ({name?, grade_picks?}); an absent key is left alone
  POST /admin/association/sources/{id}/archive       take it off the list (kept, never deleted)
  GET  /admin/association/sources/{id}/grades        the association's grades for a season (?season=, current by default)
  GET  /admin/association/weeks?grades=a,b,c         the weeks those grades play (services/association_sources.weeks)
  GET  /admin/association/clubs                      every club with a side in the saved associations this season
  GET  /admin/association/clubs/{club}/players       a club's players: career totals and who plays this season
  GET  /admin/association/player?p=club:pid,...&year=2025-26
                                                     one player from one or more profiles (a temporary merge,
                                                     held in the request only), career and one cricket year
  GET  /admin/association/player/elsewhere?p=...&read=
                                                     the player at the association's other clubs: the same
                                                     play.cricket profile and similar names

The player reads are services/association_players.py: Cricket Australia's public
record only. They never read or write a BetterCricket club's own players.

Only an association socials workspace has these (performance.require_association);
a club gets 404. Every read and write is scoped by ``organisation_id = club.id``.
The reads are GETs because they only read: a View holder of the socials
capability may read them.
"""
from __future__ import annotations

import json
import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.capabilities import MANAGE_SOCIAL, require_cap
from app.auth.modules import require_module
from app.models.db import get_db
from app.routers.auth import get_current_club, get_current_user
from app.routers.performance import require_association

router = APIRouter(
    prefix="/admin/association",
    tags=["association"],
    dependencies=[
        Depends(require_cap(MANAGE_SOCIAL)), Depends(require_module("socials")), Depends(require_association),
    ],
)

MAX_SOURCES = 20


def _picks(raw) -> list[str]:
    v = raw if isinstance(raw, list) else json.loads(raw or "[]")
    return [str(x) for x in v if isinstance(x, str)]


def _row(r) -> dict:
    return {
        "id": str(r.id),
        "ca_org_id": r.ca_org_id,
        "name": r.name or "",
        "url": r.url or "",
        "grade_picks": _picks(r.grade_picks),
        "created_at": r.created_at.isoformat() if r.created_at else None,
    }


async def _load(db: AsyncSession, club_id, source_id: str):
    try:
        uuid.UUID(source_id)
    except ValueError:
        raise HTTPException(404, "Association not found")
    r = (await db.execute(text(
        "SELECT * FROM association_sources WHERE id = CAST(:id AS uuid) "
        "AND organisation_id = CAST(:org AS uuid) AND archived_at IS NULL"
    ), {"id": source_id, "org": str(club_id)})).first()
    if r is None:
        raise HTTPException(404, "Association not found")
    return r


@router.get("/sources")
async def list_sources(db: AsyncSession = Depends(get_db), club=Depends(get_current_club)):
    rows = (await db.execute(text(
        "SELECT * FROM association_sources WHERE organisation_id = CAST(:org AS uuid) "
        "AND archived_at IS NULL ORDER BY created_at"
    ), {"org": str(club.id)})).all()
    return {"sources": [_row(r) for r in rows]}


class SourceIn(BaseModel):
    url: str
    name: str | None = None


@router.post("/sources")
async def add_source(body: SourceIn, db: AsyncSession = Depends(get_db), club=Depends(get_current_club),
                     user=Depends(get_current_user)):
    """Save an association's page. It must answer with at least one season, so a
    mistyped id is refused rather than saved as an association with no grades."""
    from app.services import association_sources as asrc
    ref = asrc.parse_source_url(body.url)
    if not ref:
        raise HTTPException(422, asrc.INVALID_MESSAGE)
    held = (await db.execute(text(
        "SELECT * FROM association_sources WHERE organisation_id = CAST(:org AS uuid) "
        "AND ca_org_id = :ca AND archived_at IS NULL"
    ), {"org": str(club.id), "ca": ref["ca_org_id"]})).first()
    if held is not None:
        return {**_row(held), "existing": True}
    count = (await db.execute(text(
        "SELECT COUNT(*) FROM association_sources WHERE organisation_id = CAST(:org AS uuid) AND archived_at IS NULL"
    ), {"org": str(club.id)})).scalar() or 0
    if count >= MAX_SOURCES:
        raise HTTPException(422, f"A workspace keeps at most {MAX_SOURCES} associations. Archive one first.")
    ss = await asrc.seasons(ref["ca_org_id"])
    if not ss:
        raise HTTPException(422, "Cricket Australia has no seasons for that page. Check it is the association's own page.")
    name = (body.name or "").strip() or asrc.name_from_slug(ref["slug"]) or "Association"
    sid = uuid.uuid4()
    await db.execute(text(
        "INSERT INTO association_sources (id, organisation_id, ca_org_id, name, url, created_by) "
        "VALUES (:id, CAST(:org AS uuid), :ca, :name, :url, :by)"
    ), {"id": sid, "org": str(club.id), "ca": ref["ca_org_id"], "name": name[:200],
        "url": body.url.strip()[:1000], "by": getattr(user, "id", None)})
    await db.commit()
    return _row(await _load(db, club.id, str(sid)))


class SourcePatch(BaseModel):
    name: str | None = None
    grade_picks: list[str] | None = None


@router.patch("/sources/{source_id}")
async def update_source(source_id: str, body: SourcePatch, db: AsyncSession = Depends(get_db),
                        club=Depends(get_current_club)):
    await _load(db, club.id, source_id)
    sent = body.model_fields_set
    sets, params = [], {"id": source_id, "org": str(club.id)}
    if "name" in sent and body.name is not None:
        if not body.name.strip():
            raise HTTPException(422, "Give the association a name.")
        sets.append("name = :name")
        params["name"] = body.name.strip()[:200]
    if "grade_picks" in sent:
        sets.append("grade_picks = CAST(:picks AS jsonb)")
        params["picks"] = json.dumps([str(g).lower() for g in (body.grade_picks or [])][:200])
    if sets:
        await db.execute(text(
            f"UPDATE association_sources SET {', '.join(sets)}, updated_at = NOW() "
            "WHERE id = CAST(:id AS uuid) AND organisation_id = CAST(:org AS uuid)"
        ), params)
        await db.commit()
    return _row(await _load(db, club.id, source_id))


@router.post("/sources/{source_id}/archive")
async def archive_source(source_id: str, db: AsyncSession = Depends(get_db), club=Depends(get_current_club)):
    await _load(db, club.id, source_id)
    await db.execute(text(
        "UPDATE association_sources SET archived_at = NOW(), updated_at = NOW() "
        "WHERE id = CAST(:id AS uuid) AND organisation_id = CAST(:org AS uuid)"
    ), {"id": source_id, "org": str(club.id)})
    await db.commit()
    return {"ok": True}


@router.get("/sources/{source_id}/grades")
async def source_grades(source_id: str, season: str = "", db: AsyncSession = Depends(get_db),
                        club=Depends(get_current_club)):
    from app.services import association_sources as asrc
    r = await _load(db, club.id, source_id)
    data = await asrc.grades(r.ca_org_id, season or None)
    return {**data, "source_id": str(r.id)}


@router.get("/weeks")
async def grade_weeks(grades: str = "", today: str = ""):
    """The weeks a set of grades plays. ``today`` is for a check only; the
    server's own date is used otherwise."""
    from app.services import association_sources as asrc
    ids = [g for g in (grades or "").split(",") if g.strip()]
    if not ids:
        return {"weeks": [], "this_week": None, "next_week": None, "last_week": None, "failed": []}
    if len(ids) > asrc.MAX_GRADES:
        raise HTTPException(422, f"Pick at most {asrc.MAX_GRADES} grades at a time.")
    return await asrc.weeks(ids, today=today[:10] or None)


@router.get("/clubs")
async def association_clubs(db: AsyncSession = Depends(get_db), club=Depends(get_current_club)):
    from app.services import association_players as ap
    return await ap.association_clubs(db, club)


@router.get("/clubs/{club_id}/players")
async def club_players(club_id: str, db: AsyncSession = Depends(get_db), club=Depends(get_current_club)):
    from app.services import association_players as ap
    data = await ap.club_players(db, club, club_id)
    if data.get("error") == "not_in_association":
        raise HTTPException(404, "That club has no side in this workspace's associations this season.")
    return data


@router.get("/player")
async def association_player(p: str = "", year: str = "", db: AsyncSession = Depends(get_db),
                             club=Depends(get_current_club)):
    """``p`` is one or more ``club_id:participant_id``, comma separated. Several
    are read as one player and nothing is saved: the clubs' own records stay as
    they are."""
    from app.services import association_players as ap
    profiles = ap.parse_profiles(p)
    data = await ap.player(db, club, profiles, (year or "").strip()[:7] or None)
    err = data.get("error")
    if err == "no_profiles":
        raise HTTPException(422, "Pick a player first.")
    if err == "too_many":
        raise HTTPException(422, f"Merge at most {ap.MAX_PROFILES} profiles at a time.")
    if err == "not_in_association":
        raise HTTPException(404, "That club has no side in this workspace's associations this season.")
    if err == "not_found":
        raise HTTPException(404, "That player is not shown publicly by their club.")
    return data


@router.get("/player/elsewhere")
async def association_player_elsewhere(p: str = "", read: bool = False, db: AsyncSession = Depends(get_db),
                                       club=Depends(get_current_club)):
    """The player's records at the association's other clubs: the same
    play.cricket profile, and profiles with a name like theirs. ``read=true``
    starts a paced background read of clubs whose records are not held yet. A
    GET because it reads; the background read only fills the shared public
    career cache, as opening a club does."""
    from app.services import association_players as ap
    data = await ap.elsewhere(db, club, ap.parse_profiles(p), read=read)
    err = data.get("error")
    if err == "no_profiles":
        raise HTTPException(422, "Pick a player first.")
    if err == "too_many":
        raise HTTPException(422, f"Merge at most {ap.MAX_PROFILES} profiles at a time.")
    if err == "not_in_association":
        raise HTTPException(404, "That club has no side in this workspace's associations this season.")
    return data
