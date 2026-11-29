"""The captain's after-the-game availability sheet, on the player's own page.

``GET  /public/availability/{token}/me/captain``               what the captain sees, or ``{"captain": null}``
``POST /public/availability/{token}/me/captain/availability``  mark one teammate for one of the squad's next dates

Same trust model as the rest of the link (``routers/public_availability``): the token names the
club, the PIN cookie names the person. This one lets a person write ANOTHER player's answer, so it
is held higher than a tap on your own:

* the club's PIN must be on (the PIN is the last 4 of a mobile that teammates know; with it off
  anyone holding the link could open any page, so the sheet is never offered);
* captaincy is re-derived on EVERY call (``services/captain_availability``), never trusted from
  an earlier read;
* the target must be in the captain's squad and the date one of the squad's next games;
* every write is audited by the captain's name and stamped ``source = 'captain'``.

Nothing but a name, an id and the answer is ever sent about a teammate.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import PlayerAvailability, get_db
from app.routers.availability import MAYBE_OFF, VALID_STATUSES, allow_maybe, audit_availability, local_now
from app.routers.public_availability import (
    WRITE_LIMIT, WRITE_WINDOW, _club_for_token, _local_today, _player_for_session,
)
from app.services import captain_availability as cap, rate_limit

router = APIRouter(prefix="/public/availability", tags=["public-captain-availability"])

NEED_PIN = "Marking the team needs the PIN switched on for this link. Ask your club."
NOT_CAPTAIN = "Only the captain of the side that has just played can mark the team."


class CaptainSet(BaseModel):
    date: date
    player_id: str
    status: str
    note: Optional[str] = None
    tz: Optional[str] = None


def _label(d: date) -> str:
    return d.strftime("%a %-d %b")


async def _gate(db: AsyncSession, token: str, request: Request, tz: Optional[str]):
    club = await _club_for_token(db, token)
    player = await _player_for_session(db, request, club)
    return club, player, local_now(tz), _local_today(tz)


async def captain_or_403(db: AsyncSession, club, player, today: date, now_local) -> dict:
    """The squad this person has just captained, or 403. Re-derived on EVERY write: what an earlier
    read said is not a permission."""
    squad = await cap.captain_squad(db, club, player, today, now_local)
    if squad is None:
        raise HTTPException(status_code=403, detail=NOT_CAPTAIN)
    return squad


@router.get("/{token}/me/captain")
async def get_captain_sheet(token: str, request: Request, tz: Optional[str] = None, db: AsyncSession = Depends(get_db)):
    club, player, now_local, today = await _gate(db, token, request, tz)
    # Fail closed: with the PIN off nobody gets a write power over other people's answers.
    if not club.availability_require_pin:
        return {"captain": None}
    squad = await cap.captain_squad(db, club, player, today, now_local)
    if squad is None:
        return {"captain": None}
    dates = await cap.next_dates(db, club, squad, now_local)
    members = await cap.squad_players(db, club, squad["id"])
    answers: dict[tuple, dict] = {}
    if dates and members:
        rows = (await db.execute(
            select(PlayerAvailability).where(
                PlayerAvailability.player_id.in_([m.id for m in members]),
                PlayerAvailability.avail_date.in_([d["date"] for d in dates]),
            )
        )).scalars().all()
        for a in rows:
            answers[(a.player_id, a.avail_date)] = {"status": a.status, "source": a.source or "admin"}
    return {"captain": {
        "squad": {"id": squad["id"], "name": squad["name"]},
        "played_on": squad["played_on"].isoformat(),
        "dates": [{"date": d["iso"], "label": _label(d["date"]), "opponent": d["opponent"]} for d in dates],
        "allow_maybe": allow_maybe(club),
        "players": [
            {"player_id": str(m.id), "name": m.display_name,
             "answers": {d["iso"]: answers[(m.id, d["date"])] for d in dates if (m.id, d["date"]) in answers}}
            for m in members
        ],
    }}


@router.post("/{token}/me/captain/availability")
async def set_teammate(token: str, body: CaptainSet, request: Request, db: AsyncSession = Depends(get_db)):
    club, player, now_local, today = await _gate(db, token, request, body.tz)
    if not club.availability_require_pin:
        raise HTTPException(status_code=403, detail=NEED_PIN)
    rate_limit.enforce(f"captain-avail:{player.id}", WRITE_LIMIT, WRITE_WINDOW)

    status = (body.status or "").upper()
    if status not in VALID_STATUSES:
        raise HTTPException(status_code=400, detail=f"Invalid status: {body.status}")
    if status == "MAYBE" and not allow_maybe(club):
        raise HTTPException(status_code=400, detail=MAYBE_OFF)
    try:
        target_id = uuid.UUID(str(body.player_id))
    except ValueError:
        raise HTTPException(status_code=400, detail="Unknown player")

    squad = await captain_or_403(db, club, player, today, now_local)
    members = {m.id: m for m in await cap.squad_players(db, club, squad["id"])}
    if target_id not in members:
        raise HTTPException(status_code=404, detail="That player is not in this squad.")
    dates = {d["date"] for d in await cap.next_dates(db, club, squad, now_local)}
    if body.date not in dates:
        raise HTTPException(status_code=400, detail="That date is not one of the squad's next games.")

    note = (body.note or "").strip() or None
    row = (await db.execute(
        select(PlayerAvailability).where(
            PlayerAvailability.player_id == target_id, PlayerAvailability.avail_date == body.date)
    )).scalar_one_or_none()
    await audit_availability(db, club.id, target_id, body.date, row.status if row else None, status, note,
                             captain=player.display_name)
    if row:
        row.status = status
        row.note = note
        row.source = "captain"
        row.recorded_by = None
        row.recorded_at = datetime.now(timezone.utc)
    else:
        db.add(PlayerAvailability(
            organisation_id=club.id, player_id=target_id, avail_date=body.date, status=status, note=note,
            source="captain", recorded_by=None,
        ))
    await db.commit()
    return {"status": "ok", "answer": {"status": status, "source": "captain"}}
