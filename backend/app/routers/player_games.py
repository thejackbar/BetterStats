"""One player's games for reconciling against the club's own records. Read only.

    GET /club-admin/player-games/{player}              the games, newest first, with a line per season
    GET /club-admin/player-games/{player}/export.csv   the same as a spreadsheet

Both take `season` (a season name from the first response) to narrow to one season. Gated by
MANAGE_MANUAL_ENTRIES, like the Excluded Matches screen that marks a game as not played. GET only, so a
person holding the capability at View can read it. See `services/player_games.py` for what counts.
"""
from __future__ import annotations

import re
import uuid
from datetime import date as date_cls
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.capabilities import MANAGE_MANUAL_ENTRIES, require_cap
from app.models.db import Organisation, Player, get_db
from app.routers.auth import get_current_club
from app.services import player_games as pgs

router = APIRouter(prefix="/club-admin/player-games", tags=["player-games"])


async def _player(db: AsyncSession, club: Organisation, player_id: str) -> Player:
    try:
        pid = uuid.UUID(str(player_id))
    except (ValueError, TypeError):
        raise HTTPException(status_code=422, detail="That is not a player id.")
    player = await db.get(Player, pid)
    if player is None or player.organisation_id != club.id:
        raise HTTPException(status_code=404, detail="That player is not one of this club's.")
    return player


def _name(p: Player) -> str:
    return p.display_name_override or p.name


@router.get("/{player_id}", dependencies=[Depends(require_cap(MANAGE_MANUAL_ENTRIES))])
async def player_games(player_id: str, season: Optional[str] = Query(None),
                       club: Organisation = Depends(get_current_club), db: AsyncSession = Depends(get_db)):
    player = await _player(db, club, player_id)
    out = await pgs.player_games(db, club.id, player.id, season or None)
    return {"player": {"id": str(player.id), "name": _name(player)}, **out}


@router.get("/{player_id}/export.csv", dependencies=[Depends(require_cap(MANAGE_MANUAL_ENTRIES))])
async def player_games_csv(player_id: str, season: Optional[str] = Query(None),
                           club: Organisation = Depends(get_current_club), db: AsyncSession = Depends(get_db)):
    player = await _player(db, club, player_id)
    out = await pgs.player_games(db, club.id, player.id, season or None)
    slug = re.sub(r"[^a-z0-9]+", "-", _name(player).lower()).strip("-") or "player"
    label = re.sub(r"[^a-z0-9]+", "-", (season or "all-seasons").lower()).strip("-")
    name = f"games-{slug}-{label}-{date_cls.today().isoformat()}.csv"
    return StreamingResponse(
        iter(["﻿" + pgs.to_csv(out["games"])]), media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}"'})
