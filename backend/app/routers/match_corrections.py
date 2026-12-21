"""A club corrects its own match from the match page: the innings extras, how its batters were out, and hat-tricks.

Extras (`services/extras_overrides.py`): a synced match only, cap `MANAGE_MANUAL_ENTRIES`, the same
gate as typing the fall of wickets. Hat-tricks (`services/match_honours.py`): any of the club's
matches, synced or hand-entered, for a person who manages awards or manual entries.
"""
from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.capabilities import MANAGE_AWARDS, MANAGE_MANUAL_ENTRIES, require_any_cap, require_cap
from app.models.db import Organisation, User, get_db
from app.routers.auth import get_current_club
from app.services import dismissal_overrides as do
from app.services import extras_overrides as xo
from app.services import fow_overrides as fo
from app.services import grassroots_scores_client as gr
from app.services import match_honours as mh
from app.services import public_cache

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/games", tags=["match-corrections"])


# ─── Extras ──────────────────────────────────────────────────────────────────

class ExtrasIn(BaseModel):
    extras_total: Optional[int] = None
    byes: Optional[int] = None
    leg_byes: Optional[int] = None
    wides: Optional[int] = None
    no_balls: Optional[int] = None
    penalties: Optional[int] = None


async def _synced_card(db: AsyncSession, club: Organisation, game_id: str):
    m = await mh.club_match(db, club.id, game_id)
    if m is None:
        raise HTTPException(status_code=404, detail="That match is not one of this club's.")
    if m["source"] != "api":
        raise HTTPException(
            status_code=409,
            detail="This card was uploaded or imported by the club. Edit its extras from Manual entries.")
    card = await gr.get_match_scorecard(str(m["id"]), force=True)
    if not card:
        raise HTTPException(
            status_code=502,
            detail="Cricket Australia's scorecard for this match is not available right now. Try again shortly.")
    return m["id"], card


def _team_names(card: dict) -> dict:
    return {str(t.get("id") or "").lower(): (t.get("displayName") or t.get("name"))
            for t in card.get("teams") or []}


@router.get("/{game_id}/extras")
async def extras_editor(
    game_id: str,
    current_user: User = Depends(require_cap(MANAGE_MANUAL_ENTRIES)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    gid, card = await _synced_card(db, club, game_id)
    typed = await xo.load(db, club.id, gid)
    return {"game_id": str(gid), "innings": xo.editor(card, typed, _team_names(card))}


@router.put("/{game_id}/extras/{innings_number}", dependencies=[Depends(public_cache.rebuild_after("extras"))])
async def save_extras(
    game_id: str,
    innings_number: int,
    data: ExtrasIn,
    current_user: User = Depends(require_cap(MANAGE_MANUAL_ENTRIES)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    gid, card = await _synced_card(db, club, game_id)
    inn = next((i for i in card.get("innings") or [] if xo.innings_number(i) == innings_number), None)
    if inn is None:
        raise HTTPException(status_code=404, detail=f"The card has no innings {innings_number}.")
    row, errors = xo.clean(data.model_dump())
    if errors:
        raise HTTPException(status_code=422, detail=" ".join(errors))
    before = (await xo.load(db, club.id, gid)).get(innings_number)
    figures = await xo.save(db, club.id, current_user.id, gid, innings_number, row, inn)
    summary = (f"Innings {innings_number}: extras set to {row['extras_total']} "
               f"(Cricket Australia had {inn.get('totalExtras') if inn.get('totalExtras') is not None else 'none'}), "
               f"total {figures['total_runs']}.")
    await fo.audit(db, club.id, current_user, gid, "extras_edit", summary,
                   {"innings": innings_number, "before": before and {k: before.get(k) for k in ("extras_total",) + xo.PARTS},
                    "after": row, "card_extras": inn.get("totalExtras"), **figures})
    await db.commit()
    typed = await xo.load(db, club.id, gid)
    return {"summary": summary, "innings": xo.editor(card, typed, _team_names(card))}


@router.delete("/{game_id}/extras/{innings_number}", dependencies=[Depends(public_cache.rebuild_after("extras"))])
async def reset_extras(
    game_id: str,
    innings_number: int,
    current_user: User = Depends(require_cap(MANAGE_MANUAL_ENTRIES)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    gid, card = await _synced_card(db, club, game_id)
    before = (await xo.load(db, club.id, gid)).get(innings_number)
    if before is None:
        raise HTTPException(status_code=409, detail="No extras were typed for that innings.")
    await xo.remove(db, club.id, gid, innings_number)
    summary = f"Innings {innings_number}: typed extras removed, Cricket Australia's figure is back."
    await fo.audit(db, club.id, current_user, gid, "extras_reset", summary,
                   {"innings": innings_number, "before": {k: before.get(k) for k in ("extras_total",) + xo.PARTS}})
    await db.commit()
    typed = await xo.load(db, club.id, gid)
    return {"summary": summary, "innings": xo.editor(card, typed, _team_names(card))}


# ─── How a batter was out ────────────────────────────────────────────────────
# `services/dismissal_overrides.py`: the club's own batters on a synced match, the method of a
# dismissal only (never out to not out). Same gate and loader as the fall-of-wickets editor.

class DismissalIn(BaseModel):
    method: str
    fielder_name: Optional[str] = None
    bowler_name: Optional[str] = None
    caught_behind: Optional[bool] = None


async def _dismissal_state(db: AsyncSession, club: Organisation, gid, card, resolve) -> dict:
    typed = await do.load(db, club.id, gid)
    return {"game_id": str(gid), "methods": do.methods(),
            "innings": do.editor(card, club.id, resolve, typed, _team_names(card))}


@router.get("/{game_id}/dismissals")
async def dismissals_editor(
    game_id: str,
    current_user: User = Depends(require_cap(MANAGE_MANUAL_ENTRIES)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    from app.routers.game_fow import _load
    gid, card, resolve = await _load(db, club, game_id)
    return await _dismissal_state(db, club, gid, card, resolve)


def _out_batter(card, club, resolve, innings_number: int, position: int):
    inn, row = do.find_batter(card, club.id, resolve, innings_number, position)
    if inn is None:
        raise HTTPException(status_code=404, detail="The club did not bat in that innings, so there is nothing to edit.")
    if row is None:
        raise HTTPException(status_code=404, detail=f"Nobody batted at number {position} in that innings.")
    if not do._is_out_row(row):
        raise HTTPException(
            status_code=409,
            detail="The card has that batter as not out or did not bat. Only how a batter was out can be changed here.")
    return inn, row


@router.put("/{game_id}/dismissals/{innings_number}/{position}",
            dependencies=[Depends(public_cache.rebuild_after("dismissals"))])
async def save_dismissal(
    game_id: str,
    innings_number: int,
    position: int,
    data: DismissalIn,
    current_user: User = Depends(require_cap(MANAGE_MANUAL_ENTRIES)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    from app.routers.game_fow import _load
    gid, card, resolve = await _load(db, club, game_id)
    inn, row = _out_batter(card, club, resolve, innings_number, position)
    clean, errors = do.clean(data.model_dump())
    if errors:
        raise HTTPException(status_code=422, detail=" ".join(errors))
    before = (await do.load(db, club.id, gid)).get((innings_number, position))
    await do.save(db, club.id, current_user.id, gid, innings_number, position, clean, row,
                  resolve(row.get("participantId")))
    changed = await do.apply(db, club.id, gid)
    batter = do._name(row.get("playerShortName")) or f"Number {position}"
    summary = do.summary(batter, innings_number, clean, do.card_text(row))
    await fo.audit(db, club.id, current_user, gid, "dismissal_edit", summary,
                   {"innings": innings_number, "batting_position": position, "batter": batter,
                    "card": do.card_text(row), "after": clean, "stored_rows_changed": changed,
                    "before": before and {k: before.get(k) for k in
                                          ("method", "fielder_name", "bowler_name", "caught_behind")}})
    await db.commit()
    return {"summary": summary, **(await _dismissal_state(db, club, gid, card, resolve))}


@router.delete("/{game_id}/dismissals/{innings_number}/{position}",
               dependencies=[Depends(public_cache.rebuild_after("dismissals"))])
async def reset_dismissal(
    game_id: str,
    innings_number: int,
    position: int,
    current_user: User = Depends(require_cap(MANAGE_MANUAL_ENTRIES)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    from app.routers.game_fow import _load
    gid, card, resolve = await _load(db, club, game_id)
    before = (await do.load(db, club.id, gid)).get((innings_number, position))
    if before is None:
        raise HTTPException(status_code=409, detail="Nothing was typed for that batter.")
    inn, row = do.find_batter(card, club.id, resolve, innings_number, position)
    await do.remove(db, club.id, gid, innings_number, position)
    if row is not None:
        await do.restore(db, club.id, gid, innings_number, position, row, inn)
    batter = before.get("batter_name") or f"Number {position}"
    was = do.card_text(row) if row is not None else None
    summary = (f"Innings {innings_number}: typed how-out for {batter} removed, "
               f"Cricket Australia's {'line is' if was else 'blank line is'} back.")
    await fo.audit(db, club.id, current_user, gid, "dismissal_reset", summary,
                   {"innings": innings_number, "batting_position": position, "batter": batter,
                    "before": {k: before.get(k) for k in ("method", "fielder_name", "bowler_name", "caught_behind")}})
    await db.commit()
    return {"summary": summary, **(await _dismissal_state(db, club, gid, card, resolve))}


# ─── Hat-tricks ──────────────────────────────────────────────────────────────

class HatTrickIn(BaseModel):
    hat_trick: bool


@router.get("/{game_id}/hat-tricks")
async def hat_tricks(
    game_id: str,
    current_user: User = Depends(require_any_cap(MANAGE_AWARDS, MANAGE_MANUAL_ENTRIES)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    state = await mh.hat_trick_state(db, club.id, game_id)
    if state is None:
        raise HTTPException(status_code=404, detail="That match is not one of this club's.")
    return state


@router.put("/{game_id}/hat-tricks/{player_id}", dependencies=[Depends(public_cache.rebuild_after("hat_trick"))])
async def set_hat_trick(
    game_id: str,
    player_id: str,
    data: HatTrickIn,
    current_user: User = Depends(require_any_cap(MANAGE_AWARDS, MANAGE_MANUAL_ENTRIES)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    try:
        res = await mh.set_hat_trick(db, club.id, game_id, player_id, data.hat_trick)
    except mh.HonourError as e:
        await db.rollback()
        raise HTTPException(status_code=422, detail=str(e))
    state = await mh.hat_trick_state(db, club.id, game_id)
    return {**res, **(state or {})}
