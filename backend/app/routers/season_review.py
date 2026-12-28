"""Mid Season Review (BetterSocials, clubs): the season so far, for the review page and
its carousel posts.

  GET  /admin/season-review?start=&end=&g=     figures, read live (services/season_review)
  GET  /admin/season-review/notes?key=         the club's saved headline, notes and picks
  PUT  /admin/season-review/notes?key=         merge; an absent key is left alone, null clears

A club feature: an association workspace has no games of its own and gets 404 (it has
the Round Tracker). Every read is scoped to the caller's club.
"""
from __future__ import annotations

import logging
from datetime import date
from typing import Any, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.capabilities import MANAGE_SOCIAL, require_cap
from app.auth.modules import require_module
from app.models.db import get_db
from app.routers.auth import get_current_club, get_current_user

log = logging.getLogger(__name__)


async def require_club(club=Depends(get_current_club)):
    from app.services.social_competition import is_association
    if is_association(club):
        raise HTTPException(404, "The Mid Season Review is for clubs. A workspace has the Round Tracker.")
    return club


router = APIRouter(
    prefix="/admin/season-review",
    tags=["season-review"],
    dependencies=[Depends(require_cap(MANAGE_SOCIAL)), Depends(require_module("socials")), Depends(require_club)],
)


def _day(v: Optional[str], what: str) -> Optional[date]:
    if not v:
        return None
    try:
        return date.fromisoformat(v[:10])
    except ValueError:
        raise HTTPException(422, f"{what} is not a date (YYYY-MM-DD).")


@router.get("")
async def get_season_review(
    start: Optional[str] = None, end: Optional[str] = None, g: list[str] = Query(default=[]),
    db: AsyncSession = Depends(get_db), club=Depends(get_current_club),
):
    from app.services.season_review import cricket_season_start, season_review
    s = _day(start, "start") or cricket_season_start(date.today())
    e = _day(end, "end")
    if e and e < s:
        raise HTTPException(422, "The end date is before the start date.")
    try:
        return await season_review(db, club, s, e, [x for x in g if x])
    except Exception as exc:
        log.exception("season review failed for %s", getattr(club, "id", "?"))
        raise HTTPException(500, f"Season review error: {exc}") from exc


@router.get("/notes")
async def get_notes(key: str, db: AsyncSession = Depends(get_db), club=Depends(get_current_club)):
    from app.services.season_review import load_notes
    return await load_notes(db, club.id, key[:40])


@router.put("/notes")
async def put_notes(key: str, patch: dict[str, Any] = Body(...), db: AsyncSession = Depends(get_db),
                    club=Depends(get_current_club), user=Depends(get_current_user)):
    from app.services.season_review import save_notes
    try:
        return await save_notes(db, club.id, key[:40], patch, getattr(user, "id", None))
    except ValueError as exc:
        raise HTTPException(413, str(exc)) from exc
