"""The captain's after-the-game availability sheet.

A side sits down after the game (a beer, the fines, whatever) and the captain marks who is in for
next week on the spot, which saves chasing people on paper. This is only the rules for who may do
it and what they see. The write goes through the same ``player_availability`` row every other
answer uses (``routers/public_captain_availability``), stamped ``source = 'captain'``.

Who is "the captain" is derived on read, never stored (a stored flag would be wrong the moment a
lineup or scorecard is corrected). A player is captain of a squad when, inside the last
``JUST_PLAYED_DAYS`` days, they were:

  * the captain on the confirmed side (``fixture_lineups.is_captain``) of one of the squad's
    fixtures, or
  * the captain of that game (``v_game_roles``: the scorecard's, or one the club typed, which wins;
    the game id is the fixture id for a synced fixture), or
  * the captain of a hand-entered game (``manual_game_roles``) in one of the squad's grades.

A game only counts once it is under way or over, so a captain named on Saturday's side cannot
mark anyone before the game has started. The squad of a fixture is found the way the Squads board
does it (``squad_sides.resolve``): the fixture names a squad, else its grade does. A game belongs
to no club, so the captain is always looked up as THIS club's player on a game the club's own
fixture row names; nothing here reads who owns a season.

The next dates are that squad's own upcoming fixtures strictly after the day just played, at most
``MAX_DATES`` of them, so a captain can only ever answer for the squad's real next games.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta
from typing import Optional

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

JUST_PLAYED_DAYS = 2
MAX_DATES = 2


def _d(value) -> Optional[date]:
    if value is None:
        return None
    return value.date() if isinstance(value, datetime) else value


async def _just_played(db: AsyncSession, club, player, today: date, now_local: Optional[datetime], sides) -> dict:
    """{squad_id: last_day_played} for every squad this player captained in the window."""
    found: dict[str, date] = {}

    def note(squad_id, day):
        if squad_id and day and (squad_id not in found or day > found[squad_id]):
            found[squad_id] = day

    since = today - timedelta(days=JUST_PLAYED_DAYS)
    fixtures = (await db.execute(
        text(
            "SELECT f.id, f.team_id, f.grade_id, f.side_key, f.status, f.start_time, f.played_on, "
            "COALESCE(f.end_on, f.played_on) AS last_day "
            "FROM fixtures f "
            "WHERE f.organisation_id = :org AND COALESCE(f.status, '') NOT IN ('CANCELLED', 'BYE') "
            "AND COALESCE(f.end_on, f.played_on) BETWEEN :since AND :today "
            "AND (EXISTS (SELECT 1 FROM fixture_lineups fl WHERE fl.fixture_id = f.id AND fl.player_id = :p AND fl.is_captain) "
            "  OR EXISTS (SELECT 1 FROM v_game_roles ga WHERE ga.game_id = f.id AND ga.player_id = :p AND ga.is_captain))"
        ),
        {"org": club.id, "p": player.id, "since": since, "today": today},
    )).mappings().all()
    from app.services.squad_next_game import fixture_has_started
    for f in fixtures:
        last = _d(f["last_day"])
        # The game must be over, or at least under way: the final day has gone, or today's game has
        # started (its status, or its start time against the viewer's clock).
        if last >= today and not fixture_has_started(f["status"], last, f["start_time"], now_local):
            continue
        note(sides.squad_id(f["team_id"], f["grade_id"], f["side_key"]), last)

    manual = (await db.execute(
        text(
            "SELECT mg.grade_id, mg.played_at FROM manual_games mg "
            "JOIN manual_game_roles r ON r.manual_game_id = mg.id "
            "WHERE mg.organisation_id = :org AND r.player_id = :p AND r.is_captain "
            "AND mg.played_at BETWEEN :since AND :today"
        ),
        {"org": club.id, "p": player.id, "since": since, "today": today},
    )).fetchall()
    for grade_id, played_at in manual:
        sq = sides.squad_for_grade(grade_id)
        note(sq.id if sq else None, _d(played_at))
    return found


async def captain_squad(db: AsyncSession, club, player, today: date, now_local: Optional[datetime] = None) -> Optional[dict]:
    """The squad this player has just captained (the most recent, then the higher squad), as
    ``{"id", "name", "played_on"}``; None when they captained none. Called on EVERY read and write,
    so a write never trusts what an earlier read said."""
    from app.services import squad_sides
    sides = await squad_sides.load(db, club.id)
    found = await _just_played(db, club, player, today, now_local, sides)
    best = None
    for sid, day in found.items():
        sq = sides.squads.get(sid)
        if sq is None or not sq.is_active:
            continue
        key = (day, -(sq.sequence or 9999))
        if best is None or key > best[0]:
            best = (key, sq, day)
    if best is None:
        return None
    _, sq, day = best
    return {"id": sq.id, "name": sq.short_name or sq.name, "played_on": day, "grade_ids": sides.grade_ids(sq.id)}


async def next_dates(db: AsyncSession, club, squad: dict, now_local: Optional[datetime]) -> list[dict]:
    """The squad's next game dates after the day just played, at most MAX_DATES:
    ``[{"date": date, "iso", "opponent", "label"}]`` in date order."""
    from app.routers.availability import upcoming_fixtures_by_date
    from app.services.squad_next_game import fixture_belongs_to_squad
    by_date = await upcoming_fixtures_by_date(db, club.id, with_scope=True, with_detail=False, now_local=now_local)
    out: list[dict] = []
    for iso in sorted(by_date):
        d = date.fromisoformat(iso)
        if d <= squad["played_on"]:
            continue
        mine = [e for e in by_date[iso]
                if (e.get("home_away") or "").upper() != "BYE"
                and fixture_belongs_to_squad(e, squad["id"], squad["grade_ids"])]
        if not mine:
            continue
        e = mine[0]
        out.append({"date": d, "iso": iso, "opponent": e.get("opponent_name") or e.get("label")})
        if len(out) >= MAX_DATES:
            break
    return out


async def squad_players(db: AsyncSession, club, squad_id: str) -> list:
    """The squad's current players: ORM rows, this club's only, inactive left out."""
    from app.models.db import Player
    ids = (await db.execute(
        text(
            "SELECT p.id FROM team_members tm JOIN players p ON p.id = tm.player_id "
            "WHERE tm.team_id = :t AND p.organisation_id = :org AND COALESCE(p.status, 'active') <> 'inactive'"
        ),
        {"t": uuid.UUID(squad_id), "org": club.id},
    )).scalars().all()
    if not ids:
        return []
    from sqlalchemy import select
    rows = (await db.execute(select(Player).where(Player.id.in_(ids), Player.organisation_id == club.id))).scalars().all()
    return sorted(rows, key=lambda p: (p.display_name or "").lower())
