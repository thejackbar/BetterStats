"""Which of a club's player rows stands for a Cricket Australia participant, and what id a new one gets.

A participant id is shared by every club a person plays for, so it cannot be the primary key everywhere. The
first club to see it uses it as the row's id; any other club uses ``uuid5(club, participant id)``. The real one is
kept in ``players.grassroots_id``, which is how sync finds a player again.

A row can lose that column. Undoing a merge used to write the row's OWN id there, which is only the same thing
at the first club. The next sync did not recognise the player, worked out the same ``uuid5`` for a new row, and the
insert broke the primary key and ended the whole run, every time (Melville, December 2026: stuck on season 4 of 32
for one player). ``resolve`` therefore looks for the row under the ids it could have been created with before it
says the club has none.
"""
from __future__ import annotations

import logging
import uuid
from typing import Optional

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import Player

logger = logging.getLogger(__name__)


def org_player_id(org_id: uuid.UUID, guid: str) -> uuid.UUID:
    """The club's own id for a participant whose raw id is already another club's row."""
    return uuid.uuid5(org_id, guid)


async def resolve(db: AsyncSession, org_id: uuid.UUID, guid: str) -> tuple[Optional[Player], Optional[uuid.UUID]]:
    """``(the club's row, None)``, or ``(None, the id to create one with)``. ``(None, None)`` for a bad id.

    For a caller that has already looked by ``(club, grassroots_id)`` and found nothing. A row found here gets
    its participant id back, unless it holds a different real one (the same person under a newer registration),
    which is left alone. Does not flush or commit.
    """
    try:
        raw = uuid.UUID(guid)
    except (ValueError, TypeError):
        return None, None
    own = org_player_id(org_id, guid)
    at_raw, at_own = await db.get(Player, raw), await db.get(Player, own)
    for row in (at_raw, at_own):
        if row is None or row.organisation_id != org_id:
            continue
        if not row.grassroots_id or row.grassroots_id.lower() == str(row.id):
            logger.warning(f"Player {row.id} had lost its Cricket Australia id; set back to {guid}")
            row.grassroots_id = guid
            # Undo could not check this id against the people who asked to be removed: it did not have it.
            from app.services import player_privacy
            if not player_privacy.is_privacy_hidden(row):
                await player_privacy.protect_new_player(db, row, guid)
        return row, None
    if at_raw is None:
        return None, raw
    # Our own id can be on another club's row when a club merge moved it there. It is found by grassroots_id
    # from then on, so any free id will do.
    return None, (own if at_own is None else uuid.uuid4())


async def restored_grassroots_id(db: AsyncSession, org_id, removed_id, recorded: Optional[str]) -> Optional[str]:
    """The Cricket Australia id to put on a player an undone merge brings back.

    ``recorded`` is what the merge wrote down: the id, or '' for a record that had none. NULL is a merge from
    before that was kept: the record's own id is right unless it is a ``uuid5``, which we made and Cricket
    Australia has never heard of. Then it is left empty and ``resolve`` fills it in when the id next turns up.
    None too when another of the club's rows has taken the id since, as only one may hold it.
    """
    if recorded is None:
        rid = uuid.UUID(str(removed_id))
        guid = None if rid.version == 5 else str(rid)
    else:
        guid = recorded or None
    if guid and (await db.execute(text(
        "SELECT 1 FROM players WHERE organisation_id = CAST(:o AS UUID) AND grassroots_id = :g "
        "AND id <> CAST(:r AS UUID) LIMIT 1"), {"o": str(org_id), "g": guid, "r": str(removed_id)})).first():
        return None
    return guid
