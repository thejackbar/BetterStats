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

import json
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
    ``hidden``: a privacy-redacted participant (``********``), listed once per batting slot in the
    club's first innings (`slot` "innings:bat_order") so a club that knows who it was can link them;
    ``linked``: a hidden slot already linked to a player (`link_id`).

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
        hidden_on_sheet = 0
        for p in roster:
            guid = p.get("participantId") or ""
            name = _sheet_name(p)
            if is_hidden(p):
                hidden_on_sheet += 1
                continue
            row = {"participant_id": guid, "name": name, "team": team.get("displayName") or team.get("name"),
                   "player_id": None, "player_name": None, **_figures(scorecard, guid)}
            if guid in pids:
                pid = str(pids[guid])
                row.update(player_id=pid, player_name=names.get(pid),
                           status="stored" if pid in have else "missing")
            else:
                row["status"] = "fill_in"
            out.append(row)
        out.extend(await _hidden_rows(db, org_id, gid, scorecard, team, hidden_on_sheet))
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
    from app.services.sync import new_org_player_identity
    new_id, adopted = await new_org_player_identity(db, org_uuid, guid)
    if adopted is not None:
        await db.flush()
        return adopted
    if new_id is None:
        raise FillInError("There is no free player id for this participant. Ask BetterCricket support.")
    player = Player(id=new_id, name=name, organisation_id=org_uuid, grassroots_id=guid)
    await player_privacy.protect_new_player(db, player, guid)
    db.add(player)
    await db.flush()
    return player


async def add_stats(db: AsyncSession, org_id, game_id: str, scorecard: dict, guid: str, *,
                    name: Optional[str] = None, existing_player_id: Optional[str] = None,
                    confirm_same_day_clash: bool = False, user=None, record_kind: Optional[str] = None) -> dict:
    """Store one participant's rows on the club's stored game. See the module docstring.
    `record_kind` names the add in the record when the caller knows better (Claim made the player
    a moment ago, so the add reads as a new player, or a link, not as missing rows).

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
    if not guid or participant_names.is_placeholder_id(guid):
        raise FillInError("This player's name is hidden on the scorecard for privacy. Use Link to a player "
                          "beside them instead.", 409)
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
    await db.flush()
    rec_id = (await db.execute(text("""
        INSERT INTO fill_in_additions (organisation_id, game_id, participant_id, sheet_name, player_id, player_name,
                                       kind, added, created_by)
        VALUES (CAST(:o AS UUID), CAST(:g AS UUID), :pt, :sn, :p,
                (SELECT COALESCE(display_name_override, name) FROM players WHERE id = :p),
                :k, CAST(:a AS JSONB), :u) RETURNING id
    """), {"o": org, "g": str(game_id), "pt": guid, "sn": entry["name"], "p": pid,
           "k": record_kind or ("linked" if keep is not None else ("attached" if entry["status"] == "missing" else "new")),
           "a": json.dumps(added), "u": getattr(user, "id", None)})).scalar()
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
    if merged:
        # The merge carried player_id to the kept player; the name follows it.
        await db.execute(text("UPDATE fill_in_additions SET player_name = :n WHERE id = :i"), {"n": pname, "i": rec_id})
        await db.commit()
    try:
        from app.services import public_cache
        public_cache.schedule(org, "fill_in_stats")
    except Exception:  # a cache refresh never fails the save itself
        logger.exception("fill-in stats: cache refresh not scheduled")
    return {"player_id": str(out_pid), "player_name": pname, "added": added, "merged": merged}


# ── Hidden (********) fill-ins ────────────────────────────────────────────────
# Cricket Australia hides some participants for privacy: the card names them ``********`` and gives
# every one of them the same placeholder id, so they cannot be claimed or merged by id (that would
# hand one player every hidden participant's rows on every card). The one thing that tells one
# hidden player from another on a card is where they batted, so a link is anchored to a batting slot
# in the club's first innings: "the hidden player who batted at 1 is Emily Ballantyne".
#
# What the link stores for them: that batting row, their appearance, and, only when they are the
# ONLY hidden player on the club's side, the club's other innings' hidden batting rows plus the
# hidden bowling and fielding rows (with two or more hidden players, nothing tells whose they are).
# The rows sit on the player like any other; the match page shows ``********``, as the card does,
# unless an admin turns the player's name on for that link (`show_name`, below).
# Kept in `fill_in_hidden_links` (no FK to games) and re-applied by sync when a Full Rebuild stores
# the game again. Remove deletes exactly the rows the link wrote.

_MARK = "fill-in-hidden-link"   # stands in for the placeholder id on the rows a link takes


def is_hidden(p: dict) -> bool:
    guid = p.get("participantId") or ""
    return (not guid or participant_names.is_placeholder_id(guid)
            or _looks_redacted(p.get("displayName") or p.get("name") or p.get("playerShortName")))


def _row_hidden(row: dict) -> bool:
    guid = row.get("participantId") or ""
    if not guid or participant_names.is_placeholder_id(guid):
        return True
    nm = row.get("playerShortName") or row.get("displayName") or row.get("name")
    return nm is not None and _looks_redacted(nm)


def _inn_num(inn: dict) -> int:
    return inn.get("inningsOrder") or inn.get("inningsNumber") or 1


def _club_batting(inn: dict, team: dict) -> bool:
    """Is this innings the club team batting? The batting team's id when the card carries one,
    else most of its named batters are on the team sheet (the vote sync uses)."""
    for key in ("battingTeamId", "teamId"):
        if inn.get(key):
            return str(inn[key]).lower() == str(team.get("id") or "").lower()
    for key in ("battingTeam", "team"):
        o = inn.get(key)
        if isinstance(o, dict) and o.get("id"):
            return str(o["id"]).lower() == str(team.get("id") or "").lower()
    roster = {(p.get("participantId") or "").lower() for p in team.get("players") or [] if not is_hidden(p)}
    named = [(b.get("participantId") or "").lower() for b in inn.get("batting") or [] if not _row_hidden(b)]
    return bool(named) and sum(1 for g in named if g in roster) * 2 > len(named)


_NO_ACC = {"keys": frozenset(), "players": 0}


def _bat_key(n: int, order) -> str:
    return f"batting:{n}:{order}"


def _hidden_lines(scorecard: dict, team: dict):
    """Every hidden line on the club's side, with the key it is known by: ``batting:<innings>:<bat
    order>`` in the innings the club batted, ``bowling|fielding:<innings>:<n>`` (n counts that
    innings' hidden lines of that kind, from 1) in the innings the other side batted."""
    for inn in scorecard.get("innings") or []:
        n = _inn_num(inn)
        if _club_batting(inn, team):
            for b in inn.get("batting") or []:
                if _row_hidden(b):
                    yield _bat_key(n, b.get("batOrder")), "batting", n, b
        else:
            for kind in ("bowling", "fielding"):
                k = 0
                for r in inn.get(kind) or []:
                    if not _row_hidden(r):
                        continue
                    k += 1
                    yield f"{kind}:{n}:{k}", kind, n, r


def _sheet_hidden(team: dict) -> int:
    return sum(1 for p in team.get("players") or [] if is_hidden(p))


def _hidden_count(team: dict, acc: Optional[dict] = None) -> int:
    """Hidden players on the team sheet still unknown: the sheet's hidden entries less those whose
    lines are already counted on one of the club's players (`_accounted`)."""
    return max(0, _sheet_hidden(team) - (acc or _NO_ACC)["players"])


def _bat_slots(scorecard: dict, team: dict, acc: Optional[dict] = None) -> list[tuple[int, int]]:
    """(innings, bat order) of every hidden batter in the club's first innings whose line is not
    already counted on one of the club's players."""
    keys = (acc or _NO_ACC)["keys"]
    club_inns = [i for i in scorecard.get("innings") or [] if _club_batting(i, team)]
    if not club_inns:
        return []
    n = _inn_num(club_inns[0])
    return [(n, b.get("batOrder")) for b in club_inns[0].get("batting") or []
            if _row_hidden(b) and b.get("batOrder") is not None and _bat_key(n, b.get("batOrder")) not in keys]


def _no_bat_count(scorecard: dict, team: dict, acc: Optional[dict] = None) -> int:
    """Hidden players on the team sheet with no hidden batting spot: they did not bat (or the card
    lists no spot), so a link for them is keyed `0:k` (innings 0, k-th such player)."""
    return max(0, _hidden_count(team, acc) - len(_bat_slots(scorecard, team, acc)))


def _only_hidden(scorecard: dict, team: dict, acc: Optional[dict] = None) -> bool:
    """Is there at most one unknown hidden player on the side (so every hidden line left is theirs)?"""
    return max(_hidden_count(team, acc), len(_bat_slots(scorecard, team, acc))) <= 1


async def _accounted(db: AsyncSession, org_id, game_id, scorecard: dict, team: dict) -> dict:
    """The club side's hidden lines that are already counted on one of the club's players.

    Cricket Australia can carry a player the club holds under the hidden id while the stored game
    already has their rows (stored before CA hid them, or matched by name). Such a line is not an
    unknown player: left in, the side reads as two hidden players and a link for the real one takes
    only their batting spot. A hidden line is counted when exactly one stored row of the game
    matches it: same innings and figures, the batting spot too for a batter, on a player of the club
    who is not named on the team sheet and holds no hidden link on the game (a link's own rows never
    explain a line). Fielding follows only a player already matched by batting or bowling.
    Returns ``{"keys": {line keys}, "players": n}``; never raises (nothing counted on a failure)."""
    try:
        async with db.begin_nested():
            return await _accounted_rows(db, org_id, game_id, scorecard, team)
    except Exception as exc:  # noqa: BLE001
        logger.warning("fill-in hidden lines: could not check stored rows for %s: %s", game_id, exc)
        return _NO_ACC


async def _accounted_rows(db, org_id, game_id, scorecard, team) -> dict:
    lines = list(_hidden_lines(scorecard, team))
    if not lines:
        return _NO_ACC
    args = {"o": str(org_id), "g": str(game_id)}
    linked = {str(r[0]) for r in (await db.execute(text(
        "SELECT player_id FROM fill_in_hidden_links WHERE organisation_id = CAST(:o AS UUID) "
        "AND game_id = CAST(:g AS UUID) AND removed_at IS NULL"), args)).all()}
    by_guid, merged, unique = await _org_maps(db, org_id)
    roster = team.get("players") or []
    named = {}
    for p in roster:
        guid = p.get("participantId") or ""
        kp = _known(guid, by_guid, merged) if guid else None
        if kp is not None:
            named[guid] = kp
    named_pids = {str(v) for v in {**named, **participant_names.resolve_roster_by_name(roster, named, unique)}.values()}
    skip = linked | named_pids

    q = {
        "batting": "SELECT b.player_id::text AS pid, b.innings_number AS n, b.batting_position AS pos, b.runs, b.balls, "
                   "b.did_not_bat FROM batting_innings b JOIN players p ON p.id = b.player_id "
                   "WHERE b.game_id = CAST(:g AS UUID) AND p.organisation_id = CAST(:o AS UUID)",
        "bowling": "SELECT b.player_id::text AS pid, b.innings_number AS n, b.overs, b.maidens, b.runs, b.wickets "
                   "FROM bowling_spells b JOIN players p ON p.id = b.player_id "
                   "WHERE b.game_id = CAST(:g AS UUID) AND p.organisation_id = CAST(:o AS UUID)",
        "fielding": "SELECT f.player_id::text AS pid, f.catches, f.catches_wk, f.run_outs, f.stumpings "
                    "FROM fielding_stats f JOIN players p ON p.id = f.player_id "
                    "WHERE f.game_id = CAST(:g AS UUID) AND p.organisation_id = CAST(:o AS UUID)",
    }
    rows = {k: [dict(r) for r in (await db.execute(text(sql), args)).mappings().all() if r["pid"] not in skip]
            for k, sql in q.items()}

    def num(v):
        try:
            return round(float(v or 0), 2)
        except (TypeError, ValueError):
            return None

    def bat_dnb(r):
        how = (r.get("dismissalType") or "").strip().lower()
        return (r.get("dismissalTypeId") or 0) == 0 or how in ("absent", "did not bat", "dnb")

    def fits(kind, n, line, row):
        if kind == "batting":
            if row["n"] != n or row["pos"] is None or row["pos"] != line.get("batOrder"):
                return False
            if bat_dnb(line):
                return bool(row["did_not_bat"])
            return (not row["did_not_bat"] and num(row["runs"]) == num(line.get("runsScored"))
                    and num(row["balls"]) == num(line.get("ballsFaced")))
        if kind == "bowling":
            return (row["n"] == n and num(row["overs"]) == num(line.get("oversBowled"))
                    and num(row["maidens"]) == num(line.get("maidensBowled"))
                    and num(row["runs"]) == num(line.get("runsConceded"))
                    and num(row["wickets"]) == num(line.get("wicketsTaken")))
        ct = line.get("totalCatches")
        if ct is None:
            ct = (line.get("catches") or 0) + (line.get("wicketKeeperCatches") or 0)
        return (num(max(row["catches"] or 0, row["catches_wk"] or 0)) == num(ct)
                and num(row["run_outs"]) == num(line.get("runOuts"))
                and num(row["stumpings"]) == num(line.get("stumpings")))

    keys, players, used = set(), set(), set()
    for want in ("batting", "bowling", "fielding"):
        for key, kind, n, line in lines:
            if kind != want:
                continue
            hits = [i for i, r in enumerate(rows[kind]) if (kind, i) not in used and fits(kind, n, line, r)
                    and (kind != "fielding" or r["pid"] in players)]
            if len(hits) != 1:
                continue
            used.add((kind, hits[0]))
            keys.add(key)
            players.add(rows[kind][hits[0]]["pid"])
    return {"keys": frozenset(keys), "players": len(players)}


def _extra_choices(scorecard: dict, team: dict, acc: Optional[dict] = None) -> list[dict]:
    """The hidden bowling and fielding lines in the innings the club did NOT bat in (the club's own
    hidden players bowled and fielded there), each keyed ``bowling:<innings>:<n>`` or
    ``fielding:<innings>:<n>`` (n counts that innings' hidden lines of that kind, from 1). With two or
    more hidden players the card cannot say whose they were, so the club picks them for a link. A line
    already counted on one of the club's players (`acc`) is nobody's to pick."""
    keys = (acc or _NO_ACC)["keys"]
    out = []
    for inn in scorecard.get("innings") or []:
        if _club_batting(inn, team):
            continue
        n = _inn_num(inn)
        for kind in ("bowling", "fielding"):
            k = 0
            for r in inn.get(kind) or []:
                if not _row_hidden(r):
                    continue
                k += 1
                if f"{kind}:{n}:{k}" not in keys:
                    out.append({"key": f"{kind}:{n}:{k}", "kind": kind, "innings": n, "row": r})
    return out


def _extra_label(c: dict) -> str:
    r = c["row"]
    if c["kind"] == "bowling":
        return (f"Bowling {r.get('oversBowled') or 0}-{r.get('maidensBowled') or 0}-"
                f"{r.get('runsConceded') or 0}-{r.get('wicketsTaken') or 0}")
    ct = (r.get("totalCatches") if r.get("totalCatches") is not None
          else (r.get("catches") or 0) + (r.get("wicketKeeperCatches") or 0)) or 0
    bits = [f"{ct} {'catch' if ct == 1 else 'catches'}"]
    if r.get("runOuts"):
        bits.append(f"{r['runOuts']} run out{'s' if r['runOuts'] != 1 else ''}")
    if r.get("stumpings"):
        bits.append(f"{r['stumpings']} stumping{'s' if r['stumpings'] != 1 else ''}")
    return "Fielding " + ", ".join(bits)


def _plan(scorecard: dict, team: dict, inn_no: int, bat_order: int, extras=(), acc: Optional[dict] = None) -> Optional[dict]:
    """The rows a link takes: ``{"take": {innings: {"batting", "bowling", "fielding"}}, "only_hidden"}``.

    A link is keyed by where the hidden player sits on the card: ``(innings, bat order)`` for a batter
    in the club's first innings, or ``(0, k)`` for the k-th hidden player who did not bat (that link
    always counts the game played). When they are the side's ONLY hidden player, every hidden line of
    the club's side is theirs: later innings' batting, and the bowling and fielding in the innings the
    other side batted. Otherwise only the batting spot, plus any bowling and fielding lines the club
    picked for them (`extras`, keys from `_extra_choices`). None when the card has no such player.

    `acc` (from `_accounted`) names hidden lines already counted on one of the club's players: they
    are nobody's to take, and the player behind them is not counted as a hidden player, so the one
    unknown hidden player left takes the rest of the side's hidden lines without the club ticking
    them. `sheet_only` says whether the team sheet alone had one hidden player."""
    keys = (acc or _NO_ACC)["keys"]
    innings = scorecard.get("innings") or []
    club_inns = [i for i in innings if _club_batting(i, team)]
    only = _only_hidden(scorecard, team, acc)
    take: dict[int, dict] = {}
    anchor = None
    if inn_no == 0:
        if not (1 <= int(bat_order) <= _no_bat_count(scorecard, team, acc)):
            return None
    else:
        if not club_inns or _inn_num(club_inns[0]) != inn_no or _bat_key(inn_no, bat_order) in keys:
            return None
        anchor = next((b for b in club_inns[0].get("batting") or []
                       if b.get("batOrder") == bat_order and _row_hidden(b)), None)
        if anchor is None:
            return None
        take[inn_no] = {"batting": [anchor], "bowling": [], "fielding": []}

    def bucket(n):
        return take.setdefault(n, {"batting": [], "bowling": [], "fielding": []})

    if only:
        # Every hidden line of the side not already counted on someone: in the innings the club
        # batted, its hidden batting; in the innings the other side batted, its hidden bowling and
        # fielding (the club's hidden player bowled and fielded there).
        for key, kind, n, row in _hidden_lines(scorecard, team):
            if key not in keys and row is not anchor:
                bucket(n)[kind].append(row)
    else:
        choices = {c["key"]: c for c in _extra_choices(scorecard, team, acc)}
        for key in extras or ():
            c = choices.get(key)
            if c is not None:
                bucket(c["innings"])[c["kind"]].append(c["row"])
    return {"take": take, "only_hidden": only, "sheet_only": _sheet_hidden(team) <= 1}


def _plan_card(scorecard: dict, team: dict, plan: dict) -> dict:
    """A copy of the card where the rows the link takes carry `_MARK` and every other hidden row
    keeps the placeholder, so `participant_relink.attach` stores exactly the link's rows."""
    take = plan["take"]
    innings = []
    for inn in scorecard.get("innings") or []:
        t = take.get(_inn_num(inn)) or {"batting": [], "bowling": [], "fielding": []}
        def took(r, key):
            return any(r is x for x in t[key])
        innings.append({**inn,
                        "batting": [{**r, "participantId": _MARK} if took(r, "batting") else r for r in inn.get("batting") or []],
                        "bowling": [{**r, "participantId": _MARK} if took(r, "bowling") else r for r in inn.get("bowling") or []],
                        "fielding": [{**r, "participantId": _MARK, "playerShortName": None} if took(r, "fielding") else r
                                     for r in inn.get("fielding") or []]})
    teams = [{**team, "players": [*(team.get("players") or []), {"participantId": _MARK, "roles": []}]}]
    teams += [t for t in scorecard.get("teams") or [] if t is not team and t.get("id") != team.get("id")]
    return {**scorecard, "teams": teams, "innings": innings}


async def _player_rows(db: AsyncSession, game_id, pid) -> dict:
    q = lambda t: text(f"SELECT id FROM {t} WHERE game_id = CAST(:g AS UUID) AND player_id = :p ORDER BY id")  # noqa: E731
    args = {"g": str(game_id), "p": pid}
    return {"batting": [r[0] for r in (await db.execute(q("batting_innings"), args)).all()],
            "bowling": [r[0] for r in (await db.execute(q("bowling_spells"), args)).all()],
            "fielding": [r[0] for r in (await db.execute(q("fielding_stats"), args)).all()],
            "appearance": bool((await db.execute(text(
                "SELECT 1 FROM game_appearances WHERE game_id = CAST(:g AS UUID) AND player_id = :p"), args)).first())}


async def _apply_link(db: AsyncSession, org_id, game_id, scorecard: dict, link: dict) -> Optional[dict]:
    """Store a link's rows on its player. Returns the ids written (`row_ids`), or None when the card
    no longer has that hidden player, or the player already has rows on the game (nothing
    is written: those rows came from somewhere else, such as a sync once the card named them)."""
    pid = link["player_id"] if isinstance(link["player_id"], uuid.UUID) else uuid.UUID(str(link["player_id"]))
    before = await _player_rows(db, game_id, pid)
    if before["appearance"] or before["batting"] or before["bowling"] or before["fielding"]:
        return None
    for team in club_teams(scorecard, org_id):
        acc = await _accounted(db, org_id, game_id, scorecard, team)
        plan = _plan(scorecard, team, link["innings_number"], link["bat_order"], _extras_of(link), acc)
        if plan is None:
            continue
        await attach(db, str(org_id), uuid.UUID(str(game_id)), _plan_card(scorecard, team, plan), {_MARK: pid})
        # `only_hidden` rides along so the match page knows the link took the side's hidden lines;
        # `sheet_only` says whether the sheet itself had one hidden player (then every hidden line on
        # the page is theirs, partnerships included).
        return {**await _player_rows(db, game_id, pid), "only_hidden": plan["only_hidden"],
                "sheet_only": plan["sheet_only"]}
    return None


def _extras_of(link) -> list[str]:
    v = link.get("extra_rows") if hasattr(link, "get") else None
    if isinstance(v, str):
        v = json.loads(v or "[]")
    return [str(x) for x in (v or [])]


async def _hidden_rows(db: AsyncSession, org_id, game_id: str, scorecard: dict, team: dict, on_sheet: int) -> list[dict]:
    """The screen's rows for the hidden players of one club team: one per hidden batting spot in the
    club's first innings, then one per hidden player who did not bat; `linked` where a link holds it.
    With two or more hidden players each row carries `extra_choices`, the hidden bowling and fielding
    lines the club can say were theirs (`taken` when another link holds one)."""
    if not on_sheet and not _bat_slots(scorecard, team):
        return []
    acc = await _accounted(db, org_id, game_id, scorecard, team)
    links = {(r["innings_number"], r["bat_order"]): r for r in (await db.execute(text("""
        SELECT l.id, l.innings_number, l.bat_order, l.player_id::text AS player_id, l.extra_rows,
               COALESCE(p.display_name_override, p.name) AS player_name
        FROM fill_in_hidden_links l JOIN players p ON p.id = l.player_id
        WHERE l.organisation_id = CAST(:o AS UUID) AND l.game_id = CAST(:g AS UUID) AND l.removed_at IS NULL
    """), {"o": str(org_id), "g": game_id})).mappings().all()}
    slots = _bat_slots(scorecard, team, acc) + [(0, k) for k in range(1, _no_bat_count(scorecard, team, acc) + 1)]
    only = _only_hidden(scorecard, team, acc)
    choices = [] if only else _extra_choices(scorecard, team, acc)
    held = {key: ln["player_name"] for ln in links.values() for key in _extras_of(ln)}
    out = []
    for n, order in slots:
        link = links.get((n, order))
        mine = _extras_of(link) if link else []
        plan = _plan(scorecard, team, n, order, mine, acc) or {"take": {}, "only_hidden": only}
        bat = [r for t in plan["take"].values() for r in t["batting"]]
        bowl = [r for t in plan["take"].values() for r in t["bowling"]]
        fld = [r for t in plan["take"].values() for r in t["fielding"]]
        figs = _figures({"innings": [{"inningsOrder": 1, "batting": [{**r, "participantId": _MARK} for r in bat],
                                      "bowling": [{**r, "participantId": _MARK} for r in bowl],
                                      "fielding": [{**r, "participantId": _MARK} for r in fld]}]}, _MARK)
        out.append({"participant_id": f"hidden:{n}:{order}", "slot": f"{n}:{order}",
                    "bat_order": order if n else None, "did_not_bat": n == 0,
                    "name": "********", "team": team.get("displayName") or team.get("name"),
                    "only_hidden": plan["only_hidden"], "status": "linked" if link else "hidden",
                    "link_id": link["id"] if link else None,
                    "player_id": link["player_id"] if link else None,
                    "player_name": link["player_name"] if link else None,
                    "extras": mine,
                    "extra_choices": [{"key": c["key"], "kind": c["kind"], "innings": c["innings"],
                                       "label": _extra_label(c),
                                       "taken": c["key"] in held and c["key"] not in mine,
                                       "taken_by": held.get(c["key"]) if c["key"] not in mine else None}
                                      for c in choices],
                    **figs})
    return out


def _parse_slot(slot: str) -> tuple[int, int]:
    try:
        a, b = str(slot).split(":")
        return int(a), int(b)
    except (ValueError, AttributeError):
        raise FillInError("Pick the hidden player from the list.")


async def link_hidden(db: AsyncSession, org_id, game_id: str, scorecard: dict, slot: str, player_id: str, *,
                      confirm_same_day_clash: bool = False, user=None, extras=None) -> dict:
    """Link the hidden player at `slot` ("innings:bat_order") to one of the club's players and store
    their rows. Raises `FillInError` for anything the screen should say instead."""
    from app.services import merge_safety
    from app.services.audit_log import log_activity

    org = str(org_id)
    inn_no, order = _parse_slot(slot)
    game = await game_row(db, org, game_id)
    if game is None:
        raise FillInError("That match isn't one of your club's games.", 404)
    if (game["source"] or "api") != "api":
        raise FillInError("This game was typed in, uploaded or imported. Change it in its own editor.", 409)
    if not await _club_has_side_stored(db, org, game_id):
        raise FillInError("None of your players' figures are stored for this game yet. Try again after the next sync.", 409)
    row = next((r for r in await sheet(db, org, game_id, scorecard) if r.get("slot") == f"{inn_no}:{order}"), None)
    if row is None:
        raise FillInError("That hidden player isn't on your side of this scorecard any more.", 404)
    if row["status"] == "linked":
        raise FillInError(f"That hidden player is already linked to {row['player_name']}.", 409)
    # Bowling and fielding lines the club says were theirs: only when the side had two or more hidden
    # players (with one, every hidden line is theirs already), each on the card and not held by
    # another link.
    extras = list(dict.fromkeys(str(x) for x in (extras or [])))
    if row["only_hidden"]:
        extras = []
    for key in extras:
        c = next((c for c in row.get("extra_choices") or [] if c["key"] == key), None)
        if c is None:
            raise FillInError("One of the bowling or fielding lines you picked isn't on the scorecard. Look the game up again.", 404)
        if c["taken"]:
            raise FillInError(f"{c['label']} is already linked to {c['taken_by']}.", 409)
    try:
        pid = uuid.UUID(str(player_id))
    except ValueError:
        raise FillInError("Pick a player from the list.")
    player = await db.get(Player, pid)
    if player is None or str(player.organisation_id) != org:
        raise FillInError("That player isn't one of your club's.", 404)
    have = await _player_rows(db, game_id, pid)
    if have["appearance"] or have["batting"] or have["bowling"] or have["fielding"]:
        raise FillInError(f"{player.display_name} is already on this game's card, so the hidden player is somebody else.", 409)
    if not confirm_same_day_clash:
        other = (await db.execute(text("""
            SELECT g.played_at FROM game_appearances a JOIN games g ON g.id = a.game_id
            WHERE a.player_id = :p AND g.id <> CAST(:g AS UUID)
              AND g.played_at = (SELECT played_at FROM v_effective_games WHERE id = CAST(:g AS UUID) LIMIT 1)
            LIMIT 1"""), {"p": pid, "g": str(game_id)})).first()
        if other:
            raise FillInError(f"{player.display_name} already has a different game on {other[0]}. One person is "
                              "rarely in two games on one day. Link them only if you are sure.", 409, code="same_day_clash")

    link_id = (await db.execute(text("""
        INSERT INTO fill_in_hidden_links (organisation_id, game_id, innings_number, bat_order, player_id, created_by,
                                          extra_rows)
        VALUES (CAST(:o AS UUID), CAST(:g AS UUID), :n, :b, :p, :u, CAST(:x AS JSONB)) RETURNING id
    """), {"o": org, "g": str(game_id), "n": inn_no, "b": order, "p": pid, "u": getattr(user, "id", None),
           "x": json.dumps(extras)})).scalar()
    ids = await _apply_link(db, org, game_id, scorecard,
                            {"player_id": pid, "innings_number": inn_no, "bat_order": order, "extra_rows": extras})
    if ids is None:
        await db.rollback()
        raise FillInError("The scorecard has nothing to store for that hidden player.", 409)
    await db.execute(text("UPDATE fill_in_hidden_links SET row_ids = CAST(:r AS JSONB) WHERE id = :i"),
                     {"r": json.dumps(ids), "i": link_id})
    await log_activity(
        db, org_id=org, user_id=getattr(user, "id", None), action="fill_in_hidden_linked",
        target_type="game", target_id=str(game_id),
        details={"link_id": link_id, "slot": f"{inn_no}:{order}", "player_id": str(pid), "player": player.display_name,
                 "rows": ids, "match": f"{game['home_team']} v {game['away_team']}", "played_at": game["played_at"],
                 "only_hidden": row["only_hidden"], "extras": extras})
    await db.commit()
    _refresh(org)
    return {"link_id": link_id, "player_id": str(pid), "player_name": player.display_name, "rows": ids,
            "only_hidden": row["only_hidden"]}


async def remove_link(db: AsyncSession, org_id, link_id: int, *, user=None) -> dict:
    """Take a hidden link off: delete exactly the rows it wrote (still on its game), its appearance
    only when the player has no other row left on that game, and mark the link removed (kept)."""
    from app.services.audit_log import log_activity
    org = str(org_id)
    link = (await db.execute(text("""
        SELECT id, game_id, player_id, row_ids, innings_number, bat_order FROM fill_in_hidden_links
        WHERE id = :i AND organisation_id = CAST(:o AS UUID) AND removed_at IS NULL
    """), {"i": link_id, "o": org})).mappings().first()
    if link is None:
        raise FillInError("That link isn't there any more.", 404)
    ids = link["row_ids"] if isinstance(link["row_ids"], dict) else json.loads(link["row_ids"] or "{}")
    gid, pid = link["game_id"], link["player_id"]
    n = {"batting": 0, "bowling": 0, "fielding": 0, "appearance": 0}
    for key, table in (("batting", "batting_innings"), ("bowling", "bowling_spells"), ("fielding", "fielding_stats")):
        if ids.get(key):
            res = await db.execute(text(f"DELETE FROM {table} WHERE id = ANY(CAST(:ids AS int[])) AND game_id = :g"),
                                   {"ids": [int(x) for x in ids[key]], "g": gid})
            n[key] = res.rowcount or 0
    if ids.get("appearance"):
        left = await _player_rows(db, gid, pid)
        if not (left["batting"] or left["bowling"] or left["fielding"]):
            res = await db.execute(text("DELETE FROM game_appearances WHERE game_id = :g AND player_id = :p"),
                                   {"g": gid, "p": pid})
            n["appearance"] = res.rowcount or 0
    await db.execute(text("UPDATE fill_in_hidden_links SET removed_at = NOW(), removed_by = :u WHERE id = :i"),
                     {"u": getattr(user, "id", None), "i": link_id})
    await log_activity(db, org_id=org, user_id=getattr(user, "id", None), action="fill_in_hidden_unlinked",
                       target_type="game", target_id=str(gid),
                       details={"link_id": link_id, "player_id": str(pid), "removed": n,
                                "slot": f"{link['innings_number']}:{link['bat_order']}"})
    await db.commit()
    _refresh(org)
    return {"removed": n}


async def list_links(db: AsyncSession, org_id) -> list[dict]:
    """The club's live hidden links, newest game first, for the screen's list (Remove lives there)."""
    rows = (await db.execute(text("""
        SELECT l.id, l.game_id::text AS game_id, l.innings_number, l.bat_order, l.player_id::text AS player_id,
               COALESCE(p.display_name_override, p.name) AS player_name, l.created_at,
               g.played_at, g.home_team, g.away_team, COALESCE(gr.display_name_override, gr.name) AS grade
        FROM fill_in_hidden_links l
        JOIN players p ON p.id = l.player_id
        LEFT JOIN v_effective_games g ON g.id = l.game_id
        LEFT JOIN grades gr ON gr.id = g.grade_id
        WHERE l.organisation_id = CAST(:o AS UUID) AND l.removed_at IS NULL
        ORDER BY g.played_at DESC NULLS LAST, l.id DESC
    """), {"o": str(org_id)})).mappings().all()
    return [{**dict(r), "played_at": r["played_at"].isoformat() if r["played_at"] else None,
             "created_at": r["created_at"].isoformat() if r["created_at"] else None} for r in rows]


async def reapply_in_sync(session: AsyncSession, org_id, game_id, scorecard: dict) -> int:
    """Put a club's hidden links back on a game sync has just stored again (a Full Rebuild deletes
    and re-stores every synced game). A slot the card no longer hides is left to sync, which now
    knows who batted there. Runs in a savepoint: a problem here never takes the game's rows with it."""
    n = 0
    try:
        async with session.begin_nested():
            links = (await session.execute(text("""
                SELECT id, player_id, innings_number, bat_order, extra_rows FROM fill_in_hidden_links
                WHERE organisation_id = CAST(:o AS UUID) AND game_id = CAST(:g AS UUID) AND removed_at IS NULL
            """), {"o": str(org_id), "g": str(game_id)})).mappings().all()
            if not links:
                return 0
            await session.flush()
            for link in links:
                ids = await _apply_link(session, org_id, game_id, scorecard, dict(link))
                if ids is not None:
                    await session.execute(text("UPDATE fill_in_hidden_links SET row_ids = CAST(:r AS JSONB) WHERE id = :i"),
                                          {"r": json.dumps(ids), "i": link["id"]})
                    n += 1
    except Exception as exc:  # noqa: BLE001
        logger.warning("fill-in hidden links: could not re-apply to %s: %s", game_id, exc)
        return 0
    return n


def _refresh(org: str) -> None:
    try:
        from app.services import public_cache
        public_cache.schedule(org, "fill_in_stats")
    except Exception:  # a cache refresh never fails the save itself
        logger.exception("fill-in stats: cache refresh not scheduled")



async def records(db: AsyncSession, org_id) -> list[dict]:
    """Every game where the club added a fill-in's figures, newest first: adds (a new player, a held
    player's missing rows, or a fill-in added to an existing player) and hidden links, live or removed."""
    o = {"o": str(org_id)}
    adds = (await db.execute(text("""
        SELECT 'add' AS source, f.id, f.game_id::text AS game_id, f.kind, f.sheet_name, f.participant_id,
               f.player_id::text AS player_id,
               COALESCE(p.display_name_override, p.name, f.player_name) AS player_name,
               f.added, f.created_at, NULL::timestamptz AS removed_at, NULL::int AS bat_order, NULL::int AS innings_number,
               NULL::boolean AS show_name, FALSE AS privacy_hidden,
               COALESCE(u.display_name, u.username) AS by_name,
               g.played_at, g.home_team, g.away_team, COALESCE(gr.display_name_override, gr.name) AS grade
        FROM fill_in_additions f
        LEFT JOIN players p ON p.id = f.player_id
        LEFT JOIN users u ON u.id = f.created_by
        LEFT JOIN v_effective_games g ON g.id = f.game_id
        LEFT JOIN grades gr ON gr.id = g.grade_id
        WHERE f.organisation_id = CAST(:o AS UUID)
    """), o)).mappings().all()
    links = (await db.execute(text("""
        SELECT 'hidden' AS source, l.id, l.game_id::text AS game_id, 'hidden' AS kind, '********' AS sheet_name,
               NULL::text AS participant_id, l.player_id::text AS player_id,
               COALESCE(p.display_name_override, p.name) AS player_name, l.row_ids AS added,
               l.created_at, l.removed_at, l.bat_order, l.innings_number,
               l.show_name, COALESCE(p.privacy_hidden_at IS NOT NULL, FALSE) AS privacy_hidden,
               COALESCE(u.display_name, u.username) AS by_name,
               g.played_at, g.home_team, g.away_team, COALESCE(gr.display_name_override, gr.name) AS grade
        FROM fill_in_hidden_links l
        LEFT JOIN players p ON p.id = l.player_id
        LEFT JOIN users u ON u.id = l.created_by
        LEFT JOIN v_effective_games g ON g.id = l.game_id
        LEFT JOIN grades gr ON gr.id = g.grade_id
        WHERE l.organisation_id = CAST(:o AS UUID)
    """), o)).mappings().all()

    def iso(v):
        return v.isoformat() if v is not None else None

    out = []
    for r in [*adds, *links]:
        added = r["added"] if isinstance(r["added"], dict) else json.loads(r["added"] or "{}")
        if r["source"] == "hidden":
            # row_ids holds lists of ids; say how many of each it holds.
            added = {k: (len(v) if isinstance(v, list) else int(bool(v))) for k, v in added.items()
                     if k in ("batting", "bowling", "fielding", "appearance")}
        out.append({"source": r["source"], "id": r["id"], "game_id": r["game_id"], "kind": r["kind"],
                    "sheet_name": r["sheet_name"], "player_id": r["player_id"], "player_name": r["player_name"],
                    "bat_order": r["bat_order"], "added": added, "by": r["by_name"],
                    # 0 for a hidden player who did not bat (bat_order then counts them, not a spot).
                    "innings_number": r["innings_number"],
                    # A hidden link only: is the player's name shown on the match page (migration 414),
                    # and can it be (never for a person who asked to be hidden).
                    "show_name": None if r["show_name"] is None else bool(r["show_name"]),
                    "privacy_hidden": bool(r["privacy_hidden"]),
                    "created_at": iso(r["created_at"]), "removed_at": iso(r["removed_at"]),
                    "played_at": iso(r["played_at"]), "home_team": r["home_team"], "away_team": r["away_team"],
                    "grade": r["grade"]})
    out.sort(key=lambda x: (x["played_at"] or "", x["created_at"] or ""), reverse=True)
    return out


# ── Showing a linked hidden player's name on the match page (migration 414) ──────────────────────
# A link stores the hidden person's rows on the club's player; the match page still reads
# ``********``, as Cricket Australia's card does. An admin can choose to show the player's own name
# there instead (`show_name`, off by default). That is the club's call about a player it knows,
# and it is a different thing from a person who asked to be hidden (`players.privacy_hidden_at`):
# their name never shows, whatever `show_name` says, and the screen says why.
#
# What the page swaps, for a live link with the name shown:
#   * the hidden batting row at the link's spot (innings, bat order) on the club's side;
#   * when the link holds bowling, fielding or a second innings' batting (it was the side's ONLY
#     hidden player, see `_plan`), every other hidden batting, bowling and fielding row of the
#     club's side and the hidden names in the club's partnerships;
# and, with the name NOT shown, any row the link wrote that still reads the player's name (the
# stored fielding rows, and every row when Cricket Australia's card could not be read) is put back
# to ``********``, so a link alone never shows a name. A viewer who may not see the player (a junior
# a club hides, a private player) keeps ``********`` too.


async def game_links(db: AsyncSession, org_id, game_id) -> list[dict]:
    """The club's live links on one game, for the match page's admin panel."""
    rows = (await db.execute(text("""
        SELECT l.id, l.innings_number, l.bat_order, l.player_id::text AS player_id, l.show_name,
               COALESCE(p.display_name_override, p.name) AS player_name,
               p.privacy_hidden_at IS NOT NULL AS privacy_hidden
        FROM fill_in_hidden_links l JOIN players p ON p.id = l.player_id
        WHERE l.organisation_id = CAST(:o AS UUID) AND l.game_id = CAST(:g AS UUID) AND l.removed_at IS NULL
        ORDER BY l.innings_number, l.bat_order
    """), {"o": str(org_id), "g": str(game_id)})).mappings().all()
    return [{**dict(r), "show_name": bool(r["show_name"]), "privacy_hidden": bool(r["privacy_hidden"]),
             # A person who asked to be hidden is never named, so their name is not sent either.
             "player_name": None if r["privacy_hidden"] else r["player_name"]} for r in rows]


async def set_show_name(db: AsyncSession, org_id, link_id: int, show: bool, *, user=None) -> dict:
    """Turn the match page's name on or off for one live link. Refuses to turn it on for a person
    who asked to be hidden."""
    from app.services.audit_log import log_activity
    org = str(org_id)
    link = (await db.execute(text("""
        SELECT l.id, l.game_id, l.player_id, l.show_name, p.privacy_hidden_at IS NOT NULL AS privacy_hidden
        FROM fill_in_hidden_links l JOIN players p ON p.id = l.player_id
        WHERE l.id = :i AND l.organisation_id = CAST(:o AS UUID) AND l.removed_at IS NULL
    """), {"i": link_id, "o": org})).mappings().first()
    if link is None:
        raise FillInError("That link isn't there any more.", 404)
    if show and link["privacy_hidden"]:
        raise FillInError("This player asked for their name to be hidden, so it can't be shown on a scorecard.",
                          409, code="privacy_hidden")
    if bool(link["show_name"]) != bool(show):
        await db.execute(text("""UPDATE fill_in_hidden_links SET show_name = :s, show_name_by = :u, show_name_at = NOW()
                                 WHERE id = :i"""), {"s": bool(show), "u": getattr(user, "id", None), "i": link_id})
        await log_activity(db, org_id=org, user_id=getattr(user, "id", None),
                           action="fill_in_hidden_name_shown" if show else "fill_in_hidden_name_hidden",
                           target_type="game", target_id=str(link["game_id"]),
                           details={"link_id": link_id, "player_id": str(link["player_id"])})
        await db.commit()
        _refresh(org)
    return {"link_id": link_id, "show_name": bool(show)}


def _redact(row: dict, n: str = "") -> None:
    row[f"batter{n}_id" if n else "player_id"] = None
    row[f"batter{n}_name" if n else "player_name"] = "********"
    row[f"batter{n}_is_redacted" if n else "is_redacted"] = True
    row[f"batter{n}_is_fill_in" if n else "is_fill_in"] = False


def _name(row: dict, pid: str, name: str, n: str = "") -> None:
    row[f"batter{n}_id" if n else "player_id"] = pid
    row[f"batter{n}_name" if n else "player_name"] = name
    row[f"batter{n}_is_redacted" if n else "is_redacted"] = False
    row[f"batter{n}_is_fill_in" if n else "is_fill_in"] = False
    if not n:
        row.pop("grassroots_participant_id", None)


def _unnamed_hidden(row: dict) -> bool:
    return not row.get("player_id") and bool(row.get("is_redacted"))


_FIELD_FIGS = ("catches", "catches_wk", "run_outs", "stumpings")


async def _may_see(db: AsyncSession, org_id, viewer, link, cache: dict) -> bool:
    """May this viewer read the linked player's name? Never for a person who asked to be hidden;
    not for a junior the club hides from this viewer, or a private player they may not see."""
    if link["privacy_hidden"]:
        return False
    pid = str(link["player_id"])
    if "hiding" not in cache:
        from app.routers.auth import public_junior_hiding
        cache["hiding"] = await public_junior_hiding(db, viewer, org_id)
    hiding = cache["hiding"]
    if hiding.enabled and pid in {str(x) for x in hiding.player_ids}:
        return False
    if link["is_public"] is False:
        if "private" not in cache:
            from app.routers.auth import user_can_view_org_private
            cache["private"] = await user_can_view_org_private(db, viewer, str(org_id))
        return bool(cache["private"])
    return True


async def apply_to_scorecard(db: AsyncSession, org_id, game_id, viewer, *, batting: list, bowling: list,
                             fielding: list, partnerships: list) -> None:
    """Rewrite the club side's rows of a match page for the club's links on that game (in place).
    `batting`, `bowling` and `fielding` are the club's side only, as `get_scorecard` builds them.
    Never raises: a problem here leaves the page as it was. The reads run in a savepoint, so a
    failed one never aborts the request's transaction (and no rollback expires the page's objects)."""
    try:
        async with db.begin_nested():
            await _apply_to_scorecard(db, org_id, game_id, viewer, batting, bowling, fielding, partnerships)
    except Exception as exc:  # noqa: BLE001
        logger.warning("fill-in hidden links: could not apply names to %s: %s", game_id, exc)


async def _apply_to_scorecard(db, org_id, game_id, viewer, batting, bowling, fielding, partnerships) -> None:
    links = (await db.execute(text("""
        SELECT l.innings_number, l.bat_order, l.player_id, l.show_name, l.row_ids,
               COALESCE(p.display_name_override, p.name) AS player_name, p.is_public,
               p.privacy_hidden_at IS NOT NULL AS privacy_hidden
        FROM fill_in_hidden_links l JOIN players p ON p.id = l.player_id
        WHERE l.organisation_id = CAST(:o AS UUID) AND l.game_id = CAST(:g AS UUID) AND l.removed_at IS NULL
    """), {"o": str(org_id), "g": str(game_id)})).mappings().all()
    cache: dict = {}
    # The innings the club batted in: those with a named batter of ours. Every hidden participant can
    # share one placeholder id, so the page can file the OTHER side's hidden batter or bowler with
    # ours; an innings holding only hidden batters is not taken as the club's.
    club_inns = {r.get("innings_number") for r in batting
                 if r.get("player_id") or (r.get("player_name") and not r.get("is_redacted"))}
    for link in links:
        pid, name = str(link["player_id"]), link["player_name"]
        shown = bool(link["show_name"]) and await _may_see(db, org_id, viewer, link, cache)
        ids = link["row_ids"] if isinstance(link["row_ids"], dict) else json.loads(link["row_ids"] or "{}")
        # Was the link the side's ONLY hidden player (`_plan`)? Then every hidden line of the club's
        # side is theirs, partnerships included.
        took_more = ids.get("only_hidden")
        if took_more is None:  # a link stored before `only_hidden` was kept beside its row ids
            took_more = len(ids.get("batting") or []) > 1 or bool(ids.get("bowling")) or bool(ids.get("fielding"))

        # Rows on the player that the link wrote (none of them came from anywhere else: once
        # Cricket Australia names the person and sync stores their own rows, those are theirs).
        held = await _player_rows(db, game_id, link["player_id"])
        owned = not any(set(held[k]) - {int(x) for x in ids.get(k) or []} for k in ("batting", "bowling", "fielding"))
        if not owned:
            continue
        # A catch the link stored on the player and the copy sync kept under ``********`` are one
        # catch: the hidden copy goes when the figures agree, so the page never counts it twice.
        for r in [r for r in fielding if str(r.get("player_id") or "") == pid]:
            twin = next((x for x in fielding if _unnamed_hidden(x)
                         and all((x.get(k) or 0) == (r.get(k) or 0) for k in _FIELD_FIGS)), None)
            if twin is not None:
                fielding.remove(twin)
        # Those rows (the stored fielding, or every row when the live card could not be read)
        # read ``********`` unless the name is shown.
        if not shown:
            for rows in (batting, bowling, fielding):
                for r in rows:
                    if str(r.get("player_id") or "") == pid:
                        _redact(r)
            continue
        # Name the hidden lines that are the rows the link stored: same innings and same figures, one
        # line per stored row, the batting spot first. Batting only in innings the club batted,
        # bowling only in innings it did not, so a hidden player of the other side is never named.
        stored = await _stored_figures(db, ids)
        for sb in stored["batting"]:
            pool = [r for r in batting if _unnamed_hidden(r) and r.get("innings_number") == sb["innings_number"]
                    and r.get("innings_number") in club_inns and _same(r, sb, ("runs", "balls"))]
            pool.sort(key=lambda r: r.get("batting_position") != (sb["batting_position"] or link["bat_order"]))
            if pool:
                _name(pool[0], pid, name)
        for sw in stored["bowling"]:
            hit = next((r for r in bowling if _unnamed_hidden(r) and r.get("innings_number") == sw["innings_number"]
                        and r.get("innings_number") not in club_inns
                        and _same(r, sw, ("overs", "runs", "wickets", "maidens"))), None)
            if hit is not None:
                _name(hit, pid, name)
        # Fielding: the link's own stored row is on the list already (named), its ******** twin gone.
        # A hidden player who did not bat shows as a ******** "did not bat" line when the card lists
        # no hidden batter at all; when they were the side's only hidden player, that line is theirs.
        if link["innings_number"] == 0 and took_more:
            dnb = next((r for r in batting if _unnamed_hidden(r) and r.get("did_not_bat")
                        and r.get("innings_number") in club_inns), None)
            if dnb is not None:
                _name(dnb, pid, name)
        # Partnerships carry no figures to match on, so a ******** batter in a stand is named only
        # when the team sheet itself had one hidden player (a hidden line already counted on another
        # player can sit in a stand too).
        if ids.get("sheet_only", took_more):
            for pt in partnerships:
                if pt.get("innings_number") not in club_inns:
                    continue
                for n in ("1", "2"):
                    if not pt.get(f"batter{n}_id") and pt.get(f"batter{n}_is_redacted"):
                        _name(pt, pid, name, n)


def _same(page_row: dict, stored: dict, keys) -> bool:
    def norm(v):
        try:
            return None if v is None else round(float(v), 2)
        except (TypeError, ValueError):
            return v
    return all(norm(page_row.get(k)) == norm(stored.get(k)) or (not page_row.get(k) and not stored.get(k)) for k in keys)


async def _stored_figures(db: AsyncSession, ids: dict) -> dict:
    """The figures of the rows a link wrote (by id), to find their lines on the match page."""
    def id_list(k):
        return [int(x) for x in ids.get(k) or []]
    out = {"batting": [], "bowling": [], "fielding": []}
    if id_list("batting"):
        out["batting"] = [dict(r) for r in (await db.execute(text(
            "SELECT innings_number, batting_position, runs, balls FROM batting_innings WHERE id = ANY(CAST(:i AS int[]))"),
            {"i": id_list("batting")})).mappings().all()]
    if id_list("bowling"):
        out["bowling"] = [dict(r) for r in (await db.execute(text(
            "SELECT innings_number, overs, runs, wickets, maidens FROM bowling_spells WHERE id = ANY(CAST(:i AS int[]))"),
            {"i": id_list("bowling")})).mappings().all()]
    if id_list("fielding"):
        out["fielding"] = [dict(r) for r in (await db.execute(text(
            "SELECT catches, catches_wk, run_outs, stumpings FROM fielding_stats WHERE id = ANY(CAST(:i AS int[]))"),
            {"i": id_list("fielding")})).mappings().all()]
    return out
