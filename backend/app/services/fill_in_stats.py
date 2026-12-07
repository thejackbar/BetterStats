"""Add a fill-in player's figures from one synced game to the club's stats.

A fill-in is someone on the club's team sheet for a match whom the club holds no player
record for (a borrowed player, a junior stepping up, a mate who made up the numbers). The
match page shows their line from the live card, but sync stores rows only for players the
club holds, so their runs, wickets and catches are in nobody's stats.

The Fill-in Players screen finds one game from a pasted match link, lists everyone on the
club's side of that card with what they did, and for each fill-in either:

  * makes them a player of the club (the same identity `claim-fill-in` and sync use:
    the raw Cricket Australia id, so a later sync or Full Rebuild recognises them), or
  * links them to a player the club already holds, by making the record and merging it
    into that player (the ordinary merge, so the merge log redirects the id from then
    on and Undo on the Merge Players screen puts it back),

then adds that one person's appearance, batting, bowling and fielding rows to the stored
game through `participant_relink.attach`. Rows only: nothing is deleted, no other player's
row is touched, and a row already there is left as it is.

A player the club already holds whose rows the game lacks (claimed on the match page
before this screen existed, or registered after the game was stored) shows as
"stats missing" and gets the same Add.

Only a SYNCED game qualifies. A typed, uploaded or imported card has its own editor and
its players are the club's by construction.
"""
from __future__ import annotations

import logging
import uuid
from typing import Optional

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import Player
from app.services import participant_names
from app.services.club_grades import club_game_sql
from app.services.participant_relink import _known, _org_maps, attach

logger = logging.getLogger(__name__)


class FillInError(Exception):
    """A refusal the screen shows as written. `status` is the HTTP code the route uses."""

    def __init__(self, message: str, status: int = 400, code: Optional[str] = None):
        super().__init__(message)
        self.message, self.status, self.code = message, status, code


def _looks_redacted(name: Optional[str]) -> bool:
    cleaned = (name or "").strip()
    return not cleaned or set(cleaned) == {"*"}


def _sheet_name(p: dict) -> str:
    return (p.get("displayName") or p.get("name") or p.get("playerShortName") or "").strip()


def club_teams(scorecard: dict, org_id) -> list[dict]:
    """Every team on the card the club owns (two in an 8th XI v 10th XI game)."""
    o = str(org_id).lower()
    return [t for t in (scorecard.get("teams") or [])
            if ((t.get("owningOrganisation") or {}).get("id") or "").lower() == o]


async def game_row(db: AsyncSession, org_id, game_id: str) -> Optional[dict]:
    """The club's game as the screen heads it, or None when it is not one of the club's games."""
    r = (await db.execute(text(f"""
        SELECT g.id::text AS game_id, g.played_at, g.home_team, g.away_team, g.source,
               COALESCE(gr.display_name_override, gr.name) AS grade, s.name AS season
        FROM v_effective_games g
        LEFT JOIN grades gr ON gr.id = g.grade_id
        LEFT JOIN seasons s ON s.id = gr.season_id
        WHERE g.id = CAST(:gid AS UUID) AND {club_game_sql('g', 'org')}
    """), {"org": str(org_id), "gid": str(game_id)})).mappings().first()
    if r is None:
        return None
    return {"game_id": r["game_id"], "played_at": r["played_at"].isoformat() if r["played_at"] else None,
            "home_team": r["home_team"], "away_team": r["away_team"], "grade": r["grade"],
            "season": r["season"], "source": r["source"]}


def _figures(scorecard: dict, guid: str) -> dict:
    """What one participant did on the card: batting and bowling per innings, fielding summed."""
    bat, bowl = [], []
    field = {"catches": 0, "run_outs": 0, "stumpings": 0}
    for inn in scorecard.get("innings") or []:
        n = inn.get("inningsOrder") or inn.get("inningsNumber") or 1
        for row in inn.get("batting") or []:
            if (row.get("participantId") or "") != guid:
                continue
            how = (row.get("dismissalType") or "").strip()
            if (row.get("dismissalTypeId") or 0) == 0 or how.lower() in ("absent", "did not bat", "dnb"):
                bat.append({"innings": n, "did_not_bat": True})
            else:
                bat.append({"innings": n, "did_not_bat": False, "runs": row.get("runsScored") or 0,
                            "balls": row.get("ballsFaced"), "how_out": how or None,
                            "text": (row.get("dismissalText") or "").strip() or None})
        for row in inn.get("bowling") or []:
            if (row.get("participantId") or "") != guid:
                continue
            bowl.append({"innings": n, "overs": row.get("oversBowled"), "maidens": row.get("maidensBowled"),
                         "runs": row.get("runsConceded"), "wickets": row.get("wicketsTaken")})
        for row in inn.get("fielding") or []:
            if (row.get("participantId") or "") != guid:
                continue
            total = row.get("totalCatches")
            if total is None:
                total = (row.get("catches") or 0) + (row.get("wicketKeeperCatches") or 0)
            field["catches"] += total or 0
            field["run_outs"] += row.get("runOuts") or 0
            field["stumpings"] += row.get("stumpings") or 0
    return {"batting": [b for b in bat if not b["did_not_bat"]] or bat, "bowling": bowl, "fielding": field}


async def sheet(db: AsyncSession, org_id, game_id: str, scorecard: dict) -> list[dict]:
    """Everyone on the club's side of the card, each with a `status`:

    ``fill_in``: no player record (Add makes one or links one); ``missing``: a player the club
    holds whose rows the stored game lacks (Add attaches them); ``stored``: already counted;
    ``hidden``: a privacy-redacted participant, nobody to claim.

    Who is "held" is decided the way sync and the relink decide it: the raw id, a merge redirect,
    then a full name exactly one of the club's players holds."""
    by_guid, merged, unique = await _org_maps(db, org_id)
    gid = str(game_id)
    have = {str(r[0]) for r in (await db.execute(text(
        "SELECT player_id FROM game_appearances WHERE game_id = CAST(:g AS UUID)"), {"g": gid})).all()}
    out = []
    for team in club_teams(scorecard, org_id):
        roster = team.get("players") or []
        known = {}
        for p in roster:
            guid = p.get("participantId") or ""
            kp = _known(guid, by_guid, merged) if guid else None
            if kp is not None:
                known[guid] = kp
        by_name = participant_names.resolve_roster_by_name(roster, known, unique)
        pids = {**known, **by_name}
        names = {}
        if pids:
            names = {str(r[0]): r[1] for r in (await db.execute(text(
                "SELECT id, COALESCE(display_name_override, name) FROM players WHERE id = ANY(CAST(:i AS uuid[]))"),
                {"i": [str(v) for v in pids.values()]})).all()}
        for p in roster:
            guid = p.get("participantId") or ""
            name = _sheet_name(p)
            row = {"participant_id": guid, "name": name, "team": team.get("displayName") or team.get("name"),
                   "player_id": None, "player_name": None, **_figures(scorecard, guid)}
            if _looks_redacted(name) or not guid or participant_names.is_placeholder_id(guid):
                row.update(status="hidden", name="********")
            elif guid in pids:
                pid = str(pids[guid])
                row.update(player_id=pid, player_name=names.get(pid),
                           status="stored" if pid in have else "missing")
            else:
                row["status"] = "fill_in"
            out.append(row)
    return out


async def _club_has_side_stored(db: AsyncSession, org_id, game_id: str) -> bool:
    """Has sync stored the club's side of this game? Sync writes a game's rows in one go and skips
    the game once any of the club's players has an appearance; rows added before that would collide
    with its inserts (see `participant_relink.plan`)."""
    return bool((await db.execute(text("""
        SELECT 1 FROM game_appearances a JOIN players p ON p.id = a.player_id
        WHERE a.game_id = CAST(:g AS UUID) AND p.organisation_id = CAST(:o AS UUID) LIMIT 1
    """), {"g": str(game_id), "o": str(org_id)})).first())


async def claim_participant(db: AsyncSession, org_id, guid: str, name: str) -> Player:
    """The club's player record for a Cricket Australia participant: the one it holds under that id,
    else a new one with sync's identity (id = the raw id, or uuid5(org, id) only when another club
    already holds the raw id; grassroots_id = the raw id). Flushes, does not commit."""
    from app.services import player_privacy
    try:
        guid_uuid = uuid.UUID(guid)
    except (ValueError, TypeError):
        raise FillInError("That participant id is not a valid id.")
    org_uuid = org_id if isinstance(org_id, uuid.UUID) else uuid.UUID(str(org_id))
    player = (await db.execute(select(Player).where(
        Player.organisation_id == org_uuid, Player.grassroots_id == guid))).scalar_one_or_none()
    if player is not None:
        return player
    clash = await db.get(Player, guid_uuid)
    new_id = uuid.uuid5(org_uuid, guid) if clash is not None else guid_uuid
    player = Player(id=new_id, name=name, organisation_id=org_uuid, grassroots_id=guid)
    await player_privacy.protect_new_player(db, player, guid)
    db.add(player)
    await db.flush()
    return player


async def add_stats(db: AsyncSession, org_id, game_id: str, scorecard: dict, guid: str, *,
                    name: Optional[str] = None, existing_player_id: Optional[str] = None,
                    confirm_same_day_clash: bool = False, user=None) -> dict:
    """Store one participant's rows on the club's stored game. See the module docstring.

    Returns ``{"player_id", "player_name", "added": {...counts}, "merged": bool}``. Raises
    `FillInError` for anything the screen should say instead."""
    from app.services import merge_safety
    from app.services.audit_log import log_activity

    org = str(org_id)
    game = await game_row(db, org, game_id)
    if game is None:
        raise FillInError("That match isn't one of your club's games.", 404)
    if (game["source"] or "api") != "api":
        raise FillInError("This game was typed in, uploaded or imported, so its players are already yours. "
                          "Change it in its own editor.", 409)
    entry = next((r for r in await sheet(db, org, game_id, scorecard) if r["participant_id"] == guid), None)
    if entry is None:
        raise FillInError("That person isn't on your side of this scorecard.", 404)
    if entry["status"] == "hidden":
        raise FillInError("This player's name is hidden on the scorecard for privacy, so there is no one to add.", 409)
    if entry["status"] == "stored":
        raise FillInError(f"{entry['player_name'] or entry['name']} is already counted in this game.", 409)
    if not await _club_has_side_stored(db, org, game_id):
        raise FillInError("None of your players' figures are stored for this game yet. The next sync adds "
                          "the whole side, fill-ins you have added included.", 409)

    keep = None
    if existing_player_id:
        if entry["status"] != "fill_in":
            raise FillInError(f"This line is already {entry['player_name']}'s, so it can't be linked to someone else.", 409)
        try:
            keep_uuid = uuid.UUID(str(existing_player_id))
        except ValueError:
            raise FillInError("Pick a player from the list.")
        keep = await db.get(Player, keep_uuid)
        if keep is None or str(keep.organisation_id) != org:
            raise FillInError("That player isn't one of your club's.", 404)
        if (await db.execute(text("SELECT 1 FROM game_appearances WHERE game_id = CAST(:g AS UUID) AND player_id = :p"),
                             {"g": str(game_id), "p": keep.id})).first():
            raise FillInError(f"{keep.display_name} is already on this game's card under their own record, so this "
                              "line is somebody else.", 409)
        if not confirm_same_day_clash and game["played_at"]:
            other = (await db.execute(text("""
                SELECT g.played_at FROM game_appearances a JOIN games g ON g.id = a.game_id
                WHERE a.player_id = :p AND g.id <> CAST(:g AS UUID)
                  AND g.played_at = (SELECT played_at FROM v_effective_games WHERE id = CAST(:g AS UUID) LIMIT 1)
                LIMIT 1
            """), {"p": keep.id, "g": str(game_id)})).first()
            if other:
                raise FillInError(merge_safety.clash_message([other[0]]), 409, code="same_day_clash")

    if entry["status"] == "missing":
        pid = uuid.UUID(entry["player_id"])
    else:
        nm = (name or "").strip() or entry["name"]
        if not nm:
            raise FillInError("Type the player's name.")
        player = await claim_participant(db, org, guid, nm)
        pid = player.id

    # `attach` writes the appearance from the first club team on the card; in a game between two of
    # the club's own sides, put this person's team first so their appearance carries its name.
    teams = scorecard.get("teams") or []
    mine = [t for t in teams if any((p.get("participantId") or "") == guid for p in (t.get("players") or []))]
    card = {**scorecard, "teams": mine + [t for t in teams if t not in mine]}
    added = await attach(db, org, uuid.UUID(str(game_id)), card, {guid: pid})
    if not any(added.values()) and entry["status"] == "missing":
        await db.rollback()
        raise FillInError("The scorecard has nothing to add for this player in this game.", 409)
    await log_activity(
        db, org_id=org, user_id=getattr(user, "id", None), action="fill_in_stats_added",
        target_type="game", target_id=str(game_id),
        details={"participant_id": guid, "sheet_name": entry["name"], "player_id": str(pid),
                 "linked_to": str(keep.id) if keep is not None else None, "added": added,
                 "match": f"{game['home_team']} v {game['away_team']}", "played_at": game["played_at"]})
    await db.commit()

    merged = False
    out_pid = pid
    if keep is not None and keep.id != pid:
        # The ordinary merge: carries the rows just added, writes the merge log (so sync's merge
        # redirect sends this id to the kept player from now on) and seeds the sheet name as an alias.
        from fastapi import HTTPException
        from app.routers.admin import _merge_players_core
        keep_id, keep_name = keep.id, keep.display_name
        try:
            await _merge_players_core(db, keep_id, pid, uuid.UUID(org), user)
        except HTTPException as e:
            # The figures are stored under the new record; the club can merge it by hand.
            logger.warning("fill-in stats: merge into %s failed: %s", keep_id, e.detail)
            raise FillInError(f"The figures were added under a new record for {entry['name']}, but it couldn't be "
                              f"merged into {keep_name}: {e.detail}. Merge the two on the Merge Players screen.", 409)
        merged, out_pid = True, keep_id

    pname = (await db.execute(text("SELECT COALESCE(display_name_override, name) FROM players WHERE id = :p"),
                              {"p": out_pid})).scalar()
    try:
        from app.services import public_cache
        public_cache.schedule(org, "fill_in_stats")
    except Exception:  # a cache refresh never fails the save itself
        logger.exception("fill-in stats: cache refresh not scheduled")
    return {"player_id": str(out_pid), "player_name": pname, "added": added, "merged": merged}
