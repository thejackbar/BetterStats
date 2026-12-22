"""Manual entry routes — admin-entered historical stats.

All writes are append-only to the audit log (`manual_edit_logs`) and
fully reversible via the undo endpoint. Sync never touches these tables.

Three entry types:
  - manual_games (+ children) — full or partial scorecards
  - manual_season_adjustments — per-player-per-season totals
  - manual_career_adjustments — per-player career deltas

Each entry path enforces:
  - the player/season/grade belongs to the caller's org
  - the caller holds MANAGE_MANUAL_ENTRIES capability
"""
from __future__ import annotations

import csv
import io
import json
import logging
import re
import uuid
from types import SimpleNamespace
from datetime import datetime, timedelta, timezone, date as date_cls
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import select, func, delete as sa_delete, text as _t, update as sa_update
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.capabilities import (
    MANAGE_MANUAL_ENTRIES, require_cap,
)  # route gates added by the access audit
from app.auth.capabilities import MANAGE_MANUAL_ENTRIES, require_cap
from app.models.db import (
    Grade,
    ManualBattingInnings,
    ManualBowlerWicket,
    ManualBowlingSpell,
    ManualCareerAdjustment,
    ManualEditLog,
    ManualFallOfWicket,
    ManualFieldingStat,
    ManualGame,
    ManualGameRole,
    ManualInnings,
    ManualPartnership,
    ManualSeasonAdjustment,
    Organisation,
    Player,
    Season,
    User,
    get_db,
)
from app.routers.auth import get_current_club, get_current_user
from app.services import dismissal, game_import_staging, import_cleanup, manual_game_check, manual_premiership, manual_result, premierships, public_cache, scorebook_innings
from app.services import import_ingest as ingest
from app.services.grade_labels import suggest_categories, suggest_category
from app.services.season_resolve import (
    ensure_grade as _ensure_grade,
    ensure_season_for_year as _ensure_season_for_year,
    resolve_for_date as _resolve_season_for_date,
    season_start_year as _season_start_year,
    season_year_for_date as _season_year_for_date,
)
from app.services.sync import _compute_milestones

log = logging.getLogger(__name__)

# Every write here changes what the club's public pages show (a typed game or adjustment, an import), so the
# pages' kept answers are rebuilt after it (services/public_cache.py). Previews and checks are skipped there.
router = APIRouter(prefix="/club-admin/manual-entries", tags=["manual-entries"],
                   dependencies=[Depends(public_cache.rebuild_after("manual_entry"))])


# ─── Pydantic schemas ────────────────────────────────────────────────────────


class _AggregateFields(BaseModel):
    """Shared fields across season + career adjustments."""

    games_played: int = 0
    batting_innings: int = 0
    batting_runs: int = 0
    batting_not_outs: int = 0
    batting_balls: int = 0
    batting_fours: int = 0
    batting_sixes: int = 0
    batting_fifties: int = 0
    batting_hundreds: int = 0
    batting_ducks: int = 0
    batting_high_score: Optional[int] = None
    batting_high_score_not_out: bool = False
    bowling_innings: int = 0
    bowling_overs: float = 0
    bowling_balls: int = 0
    bowling_maidens: int = 0
    bowling_runs: int = 0
    bowling_wickets: int = 0
    bowling_five_wicket_innings: int = 0
    bowling_best_wickets: Optional[int] = None
    bowling_best_figures: Optional[str] = None
    fielding_catches: int = 0
    fielding_catches_wk: int = 0
    fielding_run_outs: int = 0
    fielding_stumpings: int = 0
    notes: Optional[str] = None

    @field_validator("bowling_best_figures", mode="before")
    @classmethod
    def _validate_bowling_figures(cls, v):
        # Reuses the same parser as the CSV import path so single-entry,
        # spreadsheet and bulk-CSV writes all agree on what's allowed.
        try:
            return _parse_bowling_figures(v)
        except ValueError as e:
            raise ValueError(str(e))

    @model_validator(mode="after")
    def _best_wickets_follow_figures(self):
        # ONE ENTRY: figures "4-13" carry the wickets, so the two can never disagree and a profile
        # never has to fall back to printing a bare "4 wickets". Figures win over a stale wickets box.
        # Wickets given alone are still accepted (older rows, API callers): they read as "N wickets".
        w = _wickets_of_figures(self.bowling_best_figures)
        if w is not None:
            self.bowling_best_wickets = w
        return self


class SeasonAdjustmentIn(_AggregateFields):
    player_id: str
    season_id: str
    grade_id: Optional[str] = None
    bowling_wides: int = 0
    bowling_no_balls: int = 0


class CareerAdjustmentIn(_AggregateFields):
    player_id: str


class ManualBattingIn(BaseModel):
    player_id: str
    innings_number: int = 1
    batting_position: Optional[int] = None
    runs: int = 0
    balls: Optional[int] = None
    # Default 0 keeps every existing writer unchanged; an EXPLICIT null means
    # "the card doesn't track this" and stores NULL (migration 184), so a
    # summary form with no 4s/6s column never reads as "hit zero boundaries".
    fours: Optional[int] = 0
    sixes: Optional[int] = 0
    strike_rate: Optional[float] = None
    dismissal_type: Optional[str] = None
    # NULL means the card does not say, which reads as a plain catch (migration
    # 291). Only a source that genuinely records the keeper's catch sets it.
    caught_behind: Optional[bool] = None
    not_out: bool = False
    did_not_bat: bool = False

    @model_validator(mode="after")
    def _not_out_follows_the_dismissal(self):
        """A card whose dismissal reads "retired not out" or "retired hurt"
        describes an innings that never ended in a wicket, so the flag has to
        agree with the text however the row was typed in.

        Raised only in that direction. A blank or unreadable dismissal with the
        flag already set is a legitimate card ("not out" written with nothing
        beside it), so nothing here ever clears a flag somebody set. Applied on
        the model rather than in one route so the manual game form, the photo
        upload and any other caller land on the same answer.
        """
        if not self.not_out and dismissal.is_not_out(dismissal_type=self.dismissal_type):
            self.not_out = True
        return self


class ManualBowlingIn(BaseModel):
    player_id: str
    innings_number: int = 1
    overs: Optional[float] = None
    maidens: Optional[int] = 0
    runs: int = 0
    wickets: int = 0
    wides: Optional[int] = 0
    no_balls: Optional[int] = 0
    economy: Optional[float] = None


class ManualFieldingIn(BaseModel):
    player_id: str
    catches: int = 0
    catches_wk: int = 0
    run_outs: int = 0
    stumpings: int = 0


class ManualInningsIn(BaseModel):
    """One innings of a hand-entered game: which side batted, its extras, and
    the opposition innings' own total. Everything is optional — a game that
    sends no innings rows renders exactly as it did before. Every extras/total
    field defaults to None ("not recorded"), never 0, so a blank field is not
    read as a recorded zero."""
    innings_number: int = 1
    # 'us' | 'opposition' | None. Anything else is normalised to None.
    batting_side: Optional[str] = None
    byes: Optional[int] = None
    leg_byes: Optional[int] = None
    wides: Optional[int] = None
    no_balls: Optional[int] = None
    penalty: Optional[int] = None
    extras_total: Optional[int] = None
    total_runs: Optional[int] = None
    total_wickets: Optional[int] = None
    overs: Optional[float] = None

    @model_validator(mode="after")
    def _clean_side(self):
        if self.batting_side not in ("us", "opposition"):
            self.batting_side = None
        return self


class ManualGameIn(BaseModel):
    # Optional since the season a game belongs to is derivable from its own
    # date: omit it and the server files the game under that season, creating
    # it when the club has none (a 1974 card at a club whose list starts in
    # 1996 had nowhere to go, so it went in under whatever the dropdown
    # offered). An explicit id still wins — an admin filing a game somewhere
    # deliberate is not something to override.
    season_id: Optional[str] = None
    grade_id: Optional[str] = None
    # Used only when no grade_id is given: names the grade to file this game
    # under, created inside the resolved season if it has no grade by that
    # name yet. A season minted for a 1974 card starts with no grades at all.
    grade_name: Optional[str] = None
    played_at: Optional[str] = None  # YYYY-MM-DD
    home_team: Optional[str] = None
    away_team: Optional[str] = None
    opposition: Optional[str] = None
    venue: Optional[str] = None
    result: Optional[str] = None
    winning_team: Optional[str] = None
    is_final: bool = False
    # This match was the grand final. None (or left out) means "not said": a create stores False
    # and an edit leaves the stored value alone, so a form that predates the field cannot clear a
    # flag somebody set. An explicit true or false is a decision. A grand final is always a final.
    is_grand_final: Optional[bool] = None
    match_format: Optional[str] = None
    notes: Optional[str] = None
    # Opposition club's Grassroots org GUID (from the CA club search) — links the manual
    # game to head-to-head / BetterIQ opponent matching the same way a synced game does.
    opp_org_id: Optional[str] = None
    # Full both-team scorecard from the AI scorecard upload (renders the opposition half
    # of the match view; the opposition aren't stored as player rows).
    extracted_payload: Optional[dict] = None
    # Who captained and who kept wicket (player ids). Only a key that is SENT is a decision: sent as a
    # list it replaces that role's players with exactly those, sent as null or [] it clears the role,
    # and left out it leaves the stored roles alone (an absent key is not a clear).
    captain_player_ids: Optional[list[str]] = None
    wicket_keeper_player_ids: Optional[list[str]] = None
    batting_innings: list[ManualBattingIn] = Field(default_factory=list)
    bowling_spells: list[ManualBowlingIn] = Field(default_factory=list)
    fielding_stats: list[ManualFieldingIn] = Field(default_factory=list)
    # Per-innings meta (migration 310): the innings side toggle, per-innings
    # extras, and opposition innings totals. Empty for a game that records none,
    # in which case the scorecard renders exactly as it did before.
    innings: list[ManualInningsIn] = Field(default_factory=list)


class ManualGameDetailsIn(BaseModel):
    """The match's own fields, edited without touching its scorecard.

    Every field is optional and only a field the caller SENDS is applied (``model_fields_set``):
    a field left out is left alone, and an explicit null or empty text clears a text field. The
    two flags and the season cannot be cleared by null, which reads as "not sent". The innings,
    batting, bowling, fielding, fall of wickets and the stored scorecard are never read or changed
    here, so setting a grand final on an imported scorebook match cannot lose any of it.
    """
    played_at: Optional[str] = None  # YYYY-MM-DD
    home_team: Optional[str] = None
    away_team: Optional[str] = None
    opposition: Optional[str] = None
    venue: Optional[str] = None
    result: Optional[str] = None
    winning_team: Optional[str] = None
    is_final: Optional[bool] = None
    is_grand_final: Optional[bool] = None
    match_format: Optional[str] = None
    notes: Optional[str] = None
    season_id: Optional[str] = None
    grade_id: Optional[str] = None
    # Who captained and who kept wicket, by player id. Sent as a list it replaces that role's players;
    # sent as null or [] it clears the role; left out it is left alone.
    captain_player_ids: Optional[list[str]] = None
    wicket_keeper_player_ids: Optional[list[str]] = None


# ─── Helpers ─────────────────────────────────────────────────────────────────


async def _premiership_follow_up(club_id: uuid.UUID, *, was: bool, now: bool) -> None:
    """Bring the club's automatic premierships in line after a game's grand-final state may have changed.

    Runs only when the game was, or now is, marked a grand final: setting the flag earns the
    honours, clearing it (or deleting the game) takes the automatic ones back, and a game never
    marked costs nothing. On its own session after the caller's commit, and never raises, so a
    premiership problem cannot fail a scorecard save.
    """
    if was or now:
        await premierships.maybe_reconcile(club_id)
    # Any change to a hand-entered game can make or unmake 10 wickets in a match (services/match_honours.py).
    from app.services import match_honours
    await match_honours.maybe_reconcile(club_id)


async def _game_roles(db: AsyncSession, gid: uuid.UUID) -> dict:
    """Who captained and who kept wicket in a manual game, as player ids (stored order)."""
    rows = (await db.execute(
        select(ManualGameRole).where(ManualGameRole.manual_game_id == gid).order_by(ManualGameRole.id)
    )).scalars().all()
    return {
        "captain_player_ids": [str(r.player_id) for r in rows if r.is_captain],
        "wicket_keeper_player_ids": [str(r.player_id) for r in rows if r.is_wicket_keeper],
    }


def _role_ids(v) -> list[str]:
    return list(dict.fromkeys(str(x) for x in (v or []) if x))


async def _set_roles(db: AsyncSession, gid: uuid.UUID, org_id: uuid.UUID, *,
                     captains: Optional[list] = None, keepers: Optional[list] = None) -> bool:
    """Set the captain and/or wicket keeper of a manual game. ``None`` leaves that role as it is.

    A list replaces the role's players with exactly those (an empty list clears it). Every player
    must be one of the club's own. Returns whether anything stored changed. Does not commit.
    """
    cur = await _game_roles(db, gid)
    cap = cur["captain_player_ids"] if captains is None else _role_ids(captains)
    kee = cur["wicket_keeper_player_ids"] if keepers is None else _role_ids(keepers)
    for pid in dict.fromkeys(cap + kee):
        await _assert_player_in_org(db, _to_uuid(pid, "player"), org_id)
    if cap == cur["captain_player_ids"] and kee == cur["wicket_keeper_player_ids"]:
        return False
    await db.execute(sa_delete(ManualGameRole).where(ManualGameRole.manual_game_id == gid))
    for pid in dict.fromkeys(cap + kee):
        db.add(ManualGameRole(manual_game_id=gid, player_id=uuid.UUID(pid),
                              is_captain=pid in cap, is_wicket_keeper=pid in kee))
    await db.flush()
    return True


def _roles_sent(data) -> tuple[Optional[list], Optional[list]]:
    """(captains, keepers) from a request, each ``None`` unless the caller sent that key."""
    sent = data.model_fields_set
    return ((data.captain_player_ids or []) if "captain_player_ids" in sent else None,
            (data.wicket_keeper_player_ids or []) if "wicket_keeper_player_ids" in sent else None)


async def _grand_final_status(db: AsyncSession, club: Organisation, game: ManualGame) -> Optional[dict]:
    """What marking this game as the grand final does for the club's premierships, in words.

    None for a game that is not marked. Otherwise ``state`` is ``won`` (the players on the card get
    the premiership), ``lost`` (our side did not win it, so nothing is written), ``undecided`` (the
    winner and result line do not say, ``reason`` names why) or ``no_grade`` (the honour is filed
    under a grade and the game has none). It reads the same rules the honours are written by, so
    what a person is told cannot differ from what happens.
    """
    if not game.is_grand_final:
        return None
    outcome, reason = manual_premiership.manual_outcome(game, club)
    if outcome == manual_premiership.LOST:
        return {"state": "lost", "players": 0, "reason": ""}
    if outcome is None:
        return {"state": "undecided", "players": 0, "reason": reason}
    if game.grade_id is None:
        return {"state": "no_grade", "players": 0,
                "reason": "the game has no grade, so the premiership has no team to name"}
    squad = await manual_premiership.squad(db, [game.id], club.id)
    return {"state": "won", "players": len(squad.get(str(game.id), [])), "reason": ""}


def _to_uuid(s: str, label: str) -> uuid.UUID:
    try:
        return uuid.UUID(s)
    except Exception:
        raise HTTPException(status_code=422, detail=f"Invalid {label} id")


async def _assert_player_in_org(db: AsyncSession, player_id: uuid.UUID, org_id: uuid.UUID) -> Player:
    player = await db.get(Player, player_id)
    if not player or player.organisation_id != org_id:
        raise HTTPException(status_code=404, detail="Player not in your club")
    return player


async def _assert_season_in_org(db: AsyncSession, season_id: uuid.UUID, org_id: uuid.UUID) -> Season:
    season = await db.get(Season, season_id)
    if not season or season.organisation_id != org_id:
        raise HTTPException(status_code=404, detail="Season not in your club")
    return season


async def _assert_grade_in_season(db: AsyncSession, grade_id: uuid.UUID, season_id: uuid.UUID) -> Grade:
    grade = await db.get(Grade, grade_id)
    if not grade or grade.season_id != season_id:
        raise HTTPException(status_code=404, detail="Grade not in the chosen season")
    return grade


async def _season_in_use(db: AsyncSession, season_id: uuid.UUID) -> bool:
    # player_season_stats and imported_stats matter here precisely because the
    # deletable seasons are the manually-created ones: a BetterImport upload
    # writes aggregate stat rows against exactly such a season, and both FKs
    # cascade — without these two checks a season full of imported history
    # deleted straight through, taking the stats with it.
    res = await db.execute(_t("""
        SELECT
            EXISTS(SELECT 1 FROM grades WHERE season_id = :sid) AS has_grades,
            EXISTS(SELECT 1 FROM games g JOIN grades gr ON gr.id = g.grade_id WHERE gr.season_id = :sid) AS has_games,
            EXISTS(SELECT 1 FROM manual_games WHERE season_id = :sid) AS has_manual_games,
            EXISTS(SELECT 1 FROM manual_season_adjustments WHERE season_id = :sid) AS has_adjustments,
            EXISTS(SELECT 1 FROM player_season_stats WHERE season_id = :sid) AS has_season_stats,
            EXISTS(SELECT 1 FROM imported_stats WHERE season_id = :sid) AS has_imported_stats
    """), {"sid": str(season_id)})
    row = res.mappings().first()
    return bool(row and any(row.values()))


async def _grade_in_use(db: AsyncSession, grade_id: uuid.UUID) -> bool:
    res = await db.execute(_t("""
        SELECT
            EXISTS(SELECT 1 FROM games WHERE grade_id = :gid) AS has_games,
            EXISTS(SELECT 1 FROM manual_games WHERE grade_id = :gid) AS has_manual_games,
            EXISTS(SELECT 1 FROM manual_season_adjustments WHERE grade_id = :gid) AS has_adjustments
    """), {"gid": str(grade_id)})
    row = res.mappings().first()
    return bool(row and any(row.values()))


async def _recompute_milestones(db: AsyncSession, org_id: uuid.UUID, player_ids) -> None:
    """Manual/historical entries change a player's career totals just like a
    CA sync does, so re-run the same milestone-crossing check (500 runs, 50
    wickets, etc.) the sync job runs — otherwise a club with no CA sync (or a
    player whose history is entirely manual/imported) never mints these badges.
    Safe to call with a superset of affected players. Reconciles: the entry
    has just been written, so every source the career is counted from is in
    place, and a correction that takes a player back under a threshold takes
    the stored milestone with it (a milestone row is derived output, never
    something a person typed).
    """
    ids = sorted({pid for pid in player_ids if pid}, key=str)
    if ids:
        await _compute_milestones(db, ids, org_id, reconcile=True)
    await _refresh_import_deltas(db, org_id)


async def _refresh_import_deltas(db: AsyncSession, org_id: uuid.UUID) -> None:
    """Rebuild a club's season-totals import after its games changed.

    The import's remainder is what is left once the club's own games are taken
    off (`import_reconcile.settle_typed`, season by season), so typing, editing or deleting a game
    moves it. Without this the totals were only right after the next sync. Never
    raises (a failed refresh must not undo a saved game) and does nothing for a
    club with no import.
    """
    try:
        has = (await db.execute(_t(
            "SELECT EXISTS (SELECT 1 FROM imported_stats WHERE organisation_id = :o)"),
            {"o": org_id})).scalar()
        if has:
            from app.services.import_reconcile import reconcile_imported_totals
            await reconcile_imported_totals(str(org_id))
    except Exception:
        log.exception("manual entries: import refresh failed org=%s", org_id)


def _extract_player_ids(rows) -> list:
    """Pull `.player_id` (ORM rows) or `["player_id"]` (plain dicts) from a list,
    parsing strings to UUID and skipping anything unparseable."""
    out = []
    for r in rows or []:
        raw = r.player_id if hasattr(r, "player_id") else r.get("player_id")
        if raw is None:
            continue
        if isinstance(raw, uuid.UUID):
            out.append(raw)
        else:
            try:
                out.append(uuid.UUID(str(raw)))
            except Exception:
                continue
    return out


def _row_to_dict(row) -> dict:
    """Convert an SQLAlchemy row's __dict__ to a JSON-serializable dict.

    Strips SQLAlchemy internals; converts UUID/Date/Decimal to strings/floats.
    """
    out = {}
    for k, v in row.__dict__.items():
        if k.startswith("_"):
            continue
        if isinstance(v, uuid.UUID):
            out[k] = str(v)
        elif hasattr(v, "isoformat"):
            out[k] = v.isoformat()
        elif hasattr(v, "__float__") and not isinstance(v, (int, float, bool)):
            out[k] = float(v)
        else:
            out[k] = v
    return out


async def _log_edit(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    user_id: Optional[uuid.UUID],
    action: str,
    target_table: str,
    target_id: str,
    summary: str,
    before: Optional[dict],
    after: Optional[dict],
) -> ManualEditLog:
    entry = ManualEditLog(
        organisation_id=org_id,
        user_id=user_id,
        action=action,
        target_table=target_table,
        target_id=target_id,
        summary=summary,
        before_json=before,
        after_json=after,
    )
    db.add(entry)
    await db.flush()
    return entry


def _player_display_name(player: Player) -> str:
    return player.display_name_override or player.name


# ─── Lookup helpers ──────────────────────────────────────────────────────────


@router.get("/known-values", dependencies=[Depends(require_cap(MANAGE_MANUAL_ENTRIES))])
async def list_known_opposition_and_venues(
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Distinct opposition club names + venues seen in this org's history,
    drawn from BOTH synced and manual games. Powers the typeahead on the
    manual-game form so admins pick a known value rather than typing
    'Bayswater' / 'Bayswater CC' / 'Bayswater Cricket Club' inconsistently."""
    # Opposition values: pull from games.opp_club_name (synced) + games.away_team
    # / home_team (where we can derive the OPPOSING side from the org), and
    # manual_games.opposition. Synced opposition is the most reliable source.
    opp_rows = await db.execute(_t("""
        WITH org_seasons AS (
            SELECT id FROM seasons WHERE organisation_id = :org_id
        ),
        org_games AS (
            SELECT g.opp_club_name, g.home_team, g.away_team, g.home_club, g.away_club
            FROM games g
            JOIN grades gr ON gr.id = g.grade_id
            WHERE gr.season_id IN (SELECT id FROM org_seasons)
        ),
        opps AS (
            SELECT DISTINCT opp_club_name AS name FROM org_games WHERE opp_club_name IS NOT NULL AND opp_club_name <> ''
            UNION
            SELECT DISTINCT home_club AS name FROM org_games WHERE home_club IS NOT NULL AND home_club <> ''
            UNION
            SELECT DISTINCT away_club AS name FROM org_games WHERE away_club IS NOT NULL AND away_club <> ''
            UNION
            SELECT DISTINCT opposition AS name FROM manual_games WHERE organisation_id = :org_id AND opposition IS NOT NULL AND opposition <> ''
        )
        SELECT name FROM opps WHERE name IS NOT NULL ORDER BY name
    """), {"org_id": str(club.id)})
    oppositions = [r[0] for r in opp_rows.all()]

    venue_rows = await db.execute(_t("""
        WITH org_seasons AS (
            SELECT id FROM seasons WHERE organisation_id = :org_id
        ),
        venues AS (
            SELECT DISTINCT g.venue
            FROM games g JOIN grades gr ON gr.id = g.grade_id
            WHERE gr.season_id IN (SELECT id FROM org_seasons) AND g.venue IS NOT NULL AND g.venue <> ''
            UNION
            SELECT DISTINCT venue FROM manual_games WHERE organisation_id = :org_id AND venue IS NOT NULL AND venue <> ''
        )
        SELECT venue FROM venues ORDER BY venue
    """), {"org_id": str(club.id)})
    venues = [r[0] for r in venue_rows.all()]

    return {"oppositions": oppositions, "venues": venues}


@router.get("/grades", dependencies=[Depends(require_cap(MANAGE_MANUAL_ENTRIES))])
async def list_grades_with_season(
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Per-org grade list keyed by id, with season_id, so the admin UI can
    populate a grade dropdown filtered by the chosen season."""
    rows = await db.execute(
        select(Grade, Season)
        .join(Season, Season.id == Grade.season_id)
        .where(Season.organisation_id == club.id)
        .order_by(Season.name, Grade.name)
    )
    return [
        {
            "id": str(g.id),
            "name": g.display_name_override or g.name,
            "season_id": str(s.id),
            "season_name": s.name,
        }
        for g, s in rows.all()
    ]


@router.get("/seasons/for-date", dependencies=[Depends(require_cap(MANAGE_MANUAL_ENTRIES))])
async def season_for_date(
    played_at: str,
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Which season a match on this date belongs to, and whether we hold it.

    Read-only on purpose: the upload screen asks this the moment a card is
    read, long before anybody has decided to import it, and minting seasons
    for cards that are never imported would be worse than the bug.
    `season: null` with an `expected_name` is the answer that matters — it
    is a year the club has no row for, which is exactly the state that used
    to leave a 1974 game filed under 1999/00.
    """
    played = _parse_date(played_at)
    if played is None:
        raise HTTPException(status_code=422, detail="A valid date is required")
    return await _resolve_season_for_date(db, club.id, played, create=False)


class SeasonCreateIn(BaseModel):
    name: str
    year: Optional[int] = None


@router.post("/seasons")
async def create_manual_season(
    data: SeasonCreateIn,
    current_user: User = Depends(require_cap(MANAGE_MANUAL_ENTRIES)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Create a season with no CA/Grassroots equivalent — the only path for
    an era sync never covered (e.g. a 1960s season). Leaves grassroots_id
    NULL, which is itself the "not from a sync" marker: every synced season
    always carries the raw CA GUID there (migration 062-era backfill), so a
    manually-created row is naturally distinguishable without a new column.
    """
    name = (data.name or "").strip()
    if not name:
        raise HTTPException(status_code=422, detail="Season name is required")
    existing = await db.execute(
        select(Season).where(
            Season.organisation_id == club.id,
            func.lower(Season.name) == name.lower(),
        )
    )
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail=f"A season named '{name}' already exists — pick it from the list instead.")

    season = Season(
        id=uuid.uuid4(),
        organisation_id=club.id,
        grassroots_id=None,
        name=name,
        year=data.year,
    )
    db.add(season)
    await db.flush()
    await _log_edit(
        db, org_id=club.id, user_id=current_user.id, action="create",
        target_table="seasons", target_id=str(season.id),
        summary=f"Added season '{name}'", before=None, after=_row_to_dict(season),
    )
    await db.commit()
    return {"id": str(season.id), "name": season.name, "year": season.year}


class SeasonPatchIn(BaseModel):
    name: Optional[str] = None
    year: Optional[int] = None


@router.patch("/seasons/{season_id}")
async def update_season(
    season_id: str,
    data: SeasonPatchIn,
    current_user: User = Depends(require_cap(MANAGE_MANUAL_ENTRIES)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Edit a season's name and/or year. Deliberately NOT restricted to
    manually-created seasons — the sync never overwrites an existing season's
    name (it only backfills a NULL year), so a tidied display name on a synced
    season sticks across future syncs. Mirrors the AFL silo's rename_season
    (routers/afl/seasons_admin.py)."""
    sid = _to_uuid(season_id, "season")
    season = await db.get(Season, sid)
    if not season or season.organisation_id != club.id:
        raise HTTPException(status_code=404, detail="Season not found")

    before = {"name": season.name, "year": season.year}
    if data.name is not None:
        name = data.name.strip()
        if not name:
            raise HTTPException(status_code=422, detail="Season name is required")
        existing = await db.execute(
            select(Season).where(
                Season.organisation_id == club.id,
                Season.id != season.id,
                func.lower(Season.name) == name.lower(),
            )
        )
        if existing.scalar_one_or_none():
            raise HTTPException(status_code=409, detail=f"A season named '{name}' already exists.")
        season.name = name
    if data.year is not None:
        season.year = data.year

    await _log_edit(
        db, org_id=club.id, user_id=current_user.id, action="update",
        target_table="seasons", target_id=season_id,
        summary=f"Edited season '{before['name']}'",
        before=before, after={"name": season.name, "year": season.year},
    )
    await db.commit()
    return {"id": str(season.id), "name": season.name, "year": season.year}


@router.delete("/seasons/{season_id}")
async def delete_manual_season(
    season_id: str,
    current_user: User = Depends(require_cap(MANAGE_MANUAL_ENTRIES)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Remove a manually-created season. Guarded to only ever touch a season
    with no CA origin and nothing recorded against it yet, so this can never
    reach a synced season or discard real data — a season with any games,
    adjustments or grades has to have those removed (or reassigned) first."""
    sid = _to_uuid(season_id, "season")
    season = await db.get(Season, sid)
    if not season or season.organisation_id != club.id:
        raise HTTPException(status_code=404, detail="Season not found")
    if season.grassroots_id is not None:
        raise HTTPException(status_code=400, detail="This season came from the CA sync — it can't be deleted here.")
    if await _season_in_use(db, sid):
        raise HTTPException(status_code=400, detail="This season has data recorded against it — remove that first.")
    await db.delete(season)
    await _log_edit(
        db, org_id=club.id, user_id=current_user.id, action="delete",
        target_table="seasons", target_id=season_id,
        summary=f"Deleted season '{season.name}'", before=_row_to_dict(season), after=None,
    )
    await db.commit()
    return {"deleted": True}


class GradeCreateIn(BaseModel):
    season_id: str
    name: str


@router.post("/grades")
async def create_manual_grade(
    data: GradeCreateIn,
    current_user: User = Depends(require_cap(MANAGE_MANUAL_ENTRIES)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    season_id = _to_uuid(data.season_id, "season")
    await _assert_season_in_org(db, season_id, club.id)
    name = (data.name or "").strip()
    if not name:
        raise HTTPException(status_code=422, detail="Grade name is required")
    existing = await db.execute(
        select(Grade).where(
            Grade.season_id == season_id,
            func.lower(Grade.name) == name.lower(),
        )
    )
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail=f"A grade named '{name}' already exists in this season — pick it from the list instead.")

    grade = Grade(
        id=uuid.uuid4(),
        season_id=season_id,
        grassroots_id=None,
        name=name,
        category=suggest_category(name),
        categories=list(suggest_categories(name)),
    )
    db.add(grade)
    await db.flush()
    await _log_edit(
        db, org_id=club.id, user_id=current_user.id, action="create",
        target_table="grades", target_id=str(grade.id),
        summary=f"Added grade '{name}'", before=None, after=_row_to_dict(grade),
    )
    await db.commit()
    return {"id": str(grade.id), "name": grade.name, "season_id": str(grade.season_id)}


@router.delete("/grades/{grade_id}")
async def delete_manual_grade(
    grade_id: str,
    current_user: User = Depends(require_cap(MANAGE_MANUAL_ENTRIES)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    gid = _to_uuid(grade_id, "grade")
    grade = await db.get(Grade, gid)
    if not grade:
        raise HTTPException(status_code=404, detail="Grade not found")
    season = await db.get(Season, grade.season_id)
    if not season or season.organisation_id != club.id:
        raise HTTPException(status_code=404, detail="Grade not found")
    if grade.grassroots_id is not None:
        raise HTTPException(status_code=400, detail="This grade came from the CA sync — it can't be deleted here.")
    if await _grade_in_use(db, gid):
        raise HTTPException(status_code=400, detail="This grade has data recorded against it — remove that first.")
    await db.delete(grade)
    await _log_edit(
        db, org_id=club.id, user_id=current_user.id, action="delete",
        target_table="grades", target_id=grade_id,
        summary=f"Deleted grade '{grade.name}'", before=_row_to_dict(grade), after=None,
    )
    await db.commit()
    return {"deleted": True}


# ─── Season adjustments ──────────────────────────────────────────────────────


@router.get("/season-adjustments", dependencies=[Depends(require_cap(MANAGE_MANUAL_ENTRIES))])
async def list_season_adjustments(
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    rows = await db.execute(
        select(ManualSeasonAdjustment, Player, Season)
        .join(Player, Player.id == ManualSeasonAdjustment.player_id)
        .join(Season, Season.id == ManualSeasonAdjustment.season_id)
        .where(ManualSeasonAdjustment.organisation_id == club.id)
        .order_by(ManualSeasonAdjustment.created_at.desc())
    )
    out = []
    for adj, player, season in rows.all():
        out.append({
            **_row_to_dict(adj),
            "player_name": _player_display_name(player),
            "season_name": season.name,
        })
    return out


@router.post("/season-adjustments")
async def create_season_adjustment(
    data: SeasonAdjustmentIn,
    current_user: User = Depends(require_cap(MANAGE_MANUAL_ENTRIES)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    player_id = _to_uuid(data.player_id, "player")
    season_id = _to_uuid(data.season_id, "season")
    grade_id = _to_uuid(data.grade_id, "grade") if data.grade_id else None
    player = await _assert_player_in_org(db, player_id, club.id)
    season = await _assert_season_in_org(db, season_id, club.id)
    if grade_id:
        await _assert_grade_in_season(db, grade_id, season_id)

    existing = await db.execute(
        select(ManualSeasonAdjustment).where(
            ManualSeasonAdjustment.player_id == player_id,
            ManualSeasonAdjustment.season_id == season_id,
            ManualSeasonAdjustment.grade_id.is_(grade_id) if grade_id is None else ManualSeasonAdjustment.grade_id == grade_id,
        )
    )
    if existing.scalar_one_or_none():
        raise HTTPException(
            status_code=409,
            detail="An adjustment already exists for this player/season/grade — edit it instead.",
        )

    payload = data.model_dump()
    payload.pop("player_id", None)
    payload.pop("season_id", None)
    payload.pop("grade_id", None)

    adj = ManualSeasonAdjustment(
        organisation_id=club.id,
        player_id=player_id,
        season_id=season_id,
        grade_id=grade_id,
        created_by_user_id=current_user.id,
        **payload,
    )
    db.add(adj)
    await db.flush()
    summary = f"Added season adjustment for {_player_display_name(player)} ({season.name})"
    await _log_edit(
        db,
        org_id=club.id,
        user_id=current_user.id,
        action="create",
        target_table="manual_season_adjustments",
        target_id=str(adj.id),
        summary=summary,
        before=None,
        after=_row_to_dict(adj),
    )
    await db.commit()
    await _recompute_milestones(db, club.id, [player_id])
    return _row_to_dict(adj)


@router.patch("/season-adjustments/{adj_id}")
async def update_season_adjustment(
    adj_id: int,
    data: SeasonAdjustmentIn,
    current_user: User = Depends(require_cap(MANAGE_MANUAL_ENTRIES)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    adj = await db.get(ManualSeasonAdjustment, adj_id)
    if not adj or adj.organisation_id != club.id:
        raise HTTPException(status_code=404, detail="Adjustment not found")
    before = _row_to_dict(adj)

    payload = data.model_dump()
    payload.pop("player_id", None)
    payload.pop("season_id", None)
    payload.pop("grade_id", None)

    # The screen's Edit lets the season and grade be changed, and this route used to drop both
    # silently, so a correction saved on the wrong grade could not be moved by editing it (Payneham,
    # Dec 2026). A key that was not sent leaves the field alone; an explicit empty grade clears it
    # back to "whole season".
    sent = data.model_fields_set
    new_season_id, new_grade_id = adj.season_id, adj.grade_id
    if "season_id" in sent and data.season_id:
        new_season_id = _to_uuid(data.season_id, "season")
        if new_season_id != adj.season_id:
            await _assert_season_in_org(db, new_season_id, club.id)
    if "grade_id" in sent:
        new_grade_id = _to_uuid(data.grade_id, "grade") if data.grade_id else None
    if (new_season_id, new_grade_id) != (adj.season_id, adj.grade_id):
        if new_grade_id:
            await _assert_grade_in_season(db, new_grade_id, new_season_id)
        clash = await db.execute(
            select(ManualSeasonAdjustment.id).where(
                ManualSeasonAdjustment.player_id == adj.player_id,
                ManualSeasonAdjustment.season_id == new_season_id,
                ManualSeasonAdjustment.grade_id.is_(None) if new_grade_id is None
                else ManualSeasonAdjustment.grade_id == new_grade_id,
                ManualSeasonAdjustment.id != adj.id,
            )
        )
        if clash.first():
            raise HTTPException(
                status_code=409,
                detail="An adjustment already exists for this player/season/grade — edit that one instead.",
            )
        adj.season_id, adj.grade_id = new_season_id, new_grade_id

    for k, v in payload.items():
        setattr(adj, k, v)
    adj.updated_at = datetime.now(timezone.utc)
    await db.flush()

    player = await db.get(Player, adj.player_id)
    season = await db.get(Season, adj.season_id)
    summary = f"Updated season adjustment for {_player_display_name(player)} ({season.name})"
    await _log_edit(
        db,
        org_id=club.id,
        user_id=current_user.id,
        action="update",
        target_table="manual_season_adjustments",
        target_id=str(adj.id),
        summary=summary,
        before=before,
        after=_row_to_dict(adj),
    )
    await db.commit()
    await _recompute_milestones(db, club.id, [adj.player_id])
    return _row_to_dict(adj)


@router.delete("/season-adjustments/{adj_id}")
async def delete_season_adjustment(
    adj_id: int,
    current_user: User = Depends(require_cap(MANAGE_MANUAL_ENTRIES)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    adj = await db.get(ManualSeasonAdjustment, adj_id)
    if not adj or adj.organisation_id != club.id:
        raise HTTPException(status_code=404, detail="Adjustment not found")
    before = _row_to_dict(adj)
    affected_player_id = adj.player_id
    player = await db.get(Player, adj.player_id)
    season = await db.get(Season, adj.season_id)
    summary = f"Deleted season adjustment for {_player_display_name(player)} ({season.name})"
    await db.delete(adj)
    await db.flush()
    await _log_edit(
        db,
        org_id=club.id,
        user_id=current_user.id,
        action="delete",
        target_table="manual_season_adjustments",
        target_id=str(adj_id),
        summary=summary,
        before=before,
        after=None,
    )
    await db.commit()
    await _recompute_milestones(db, club.id, [affected_player_id])
    return {"deleted": True}


# ─── Career adjustments ──────────────────────────────────────────────────────


@router.get("/career-adjustments", dependencies=[Depends(require_cap(MANAGE_MANUAL_ENTRIES))])
async def list_career_adjustments(
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    rows = await db.execute(
        select(ManualCareerAdjustment, Player)
        .join(Player, Player.id == ManualCareerAdjustment.player_id)
        .where(ManualCareerAdjustment.organisation_id == club.id)
        .order_by(ManualCareerAdjustment.created_at.desc())
    )
    out = []
    for adj, player in rows.all():
        out.append({**_row_to_dict(adj), "player_name": _player_display_name(player)})
    return out


@router.post("/career-adjustments")
async def create_career_adjustment(
    data: CareerAdjustmentIn,
    current_user: User = Depends(require_cap(MANAGE_MANUAL_ENTRIES)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    player_id = _to_uuid(data.player_id, "player")
    player = await _assert_player_in_org(db, player_id, club.id)
    existing = await db.execute(
        select(ManualCareerAdjustment).where(
            ManualCareerAdjustment.player_id == player_id,
            ManualCareerAdjustment.organisation_id == club.id,
        )
    )
    if existing.scalar_one_or_none():
        raise HTTPException(
            status_code=409,
            detail="A career adjustment already exists for this player — edit it instead.",
        )

    payload = data.model_dump()
    payload.pop("player_id", None)
    adj = ManualCareerAdjustment(
        organisation_id=club.id,
        player_id=player_id,
        created_by_user_id=current_user.id,
        **payload,
    )
    db.add(adj)
    await db.flush()
    summary = f"Added career adjustment for {_player_display_name(player)}"
    await _log_edit(
        db,
        org_id=club.id,
        user_id=current_user.id,
        action="create",
        target_table="manual_career_adjustments",
        target_id=str(adj.id),
        summary=summary,
        before=None,
        after=_row_to_dict(adj),
    )
    await db.commit()
    await _recompute_milestones(db, club.id, [player_id])
    return _row_to_dict(adj)


@router.patch("/career-adjustments/{adj_id}")
async def update_career_adjustment(
    adj_id: int,
    data: CareerAdjustmentIn,
    current_user: User = Depends(require_cap(MANAGE_MANUAL_ENTRIES)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    adj = await db.get(ManualCareerAdjustment, adj_id)
    if not adj or adj.organisation_id != club.id:
        raise HTTPException(status_code=404, detail="Adjustment not found")
    before = _row_to_dict(adj)
    payload = data.model_dump()
    payload.pop("player_id", None)
    for k, v in payload.items():
        setattr(adj, k, v)
    adj.updated_at = datetime.now(timezone.utc)
    await db.flush()
    player = await db.get(Player, adj.player_id)
    summary = f"Updated career adjustment for {_player_display_name(player)}"
    await _log_edit(
        db,
        org_id=club.id,
        user_id=current_user.id,
        action="update",
        target_table="manual_career_adjustments",
        target_id=str(adj.id),
        summary=summary,
        before=before,
        after=_row_to_dict(adj),
    )
    await db.commit()
    await _recompute_milestones(db, club.id, [adj.player_id])
    return _row_to_dict(adj)


@router.delete("/career-adjustments/{adj_id}")
async def delete_career_adjustment(
    adj_id: int,
    current_user: User = Depends(require_cap(MANAGE_MANUAL_ENTRIES)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    adj = await db.get(ManualCareerAdjustment, adj_id)
    if not adj or adj.organisation_id != club.id:
        raise HTTPException(status_code=404, detail="Adjustment not found")
    before = _row_to_dict(adj)
    affected_player_id = adj.player_id
    player = await db.get(Player, adj.player_id)
    summary = f"Deleted career adjustment for {_player_display_name(player)}"
    await db.delete(adj)
    await db.flush()
    await _log_edit(
        db,
        org_id=club.id,
        user_id=current_user.id,
        action="delete",
        target_table="manual_career_adjustments",
        target_id=str(adj_id),
        summary=summary,
        before=before,
        after=None,
    )
    await db.commit()
    await _recompute_milestones(db, club.id, [affected_player_id])
    return {"deleted": True}


# ─── Manual games ────────────────────────────────────────────────────────────


@router.get("/games", dependencies=[Depends(require_cap(MANAGE_MANUAL_ENTRIES))])
async def list_manual_games(
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    rows = await db.execute(
        select(ManualGame, Season, User.display_name, User.email)
        .join(Season, Season.id == ManualGame.season_id)
        .outerjoin(User, User.id == ManualGame.created_by_user_id)
        .where(ManualGame.organisation_id == club.id)
        .order_by(ManualGame.played_at.desc().nullslast(), ManualGame.created_at.desc())
    )
    out = []
    for game, season, user_name, user_email in rows.all():
        d = _row_to_dict(game)
        d["season_name"] = season.name
        # Keep the list response light — the full extracted_payload (the AI reader's
        # match+innings JSON, fetched in full via GET /games/{id} when the admin
        # re-opens it to edit) isn't needed just to render the list, only whether one
        # exists (source = scorecard photo upload vs typed straight into the form).
        d["is_photo_upload"] = d.pop("extracted_payload", None) is not None
        d["created_by_name"] = user_name or user_email or None
        # Player count = unique players across any of the three child tables
        count_rows = await db.execute(
            select(func.count(func.distinct(ManualBattingInnings.player_id)))
            .where(ManualBattingInnings.manual_game_id == game.id)
        )
        d["batting_count"] = count_rows.scalar() or 0
        out.append(d)
    return out


# MUST stay ABOVE `/games/{game_id}` — FastAPI matches in registration order,
# and `{game_id}` is a single path segment, so it happily captures the literal
# "template.csv" and 422s with "Invalid manual game id". That is exactly what a
# club downloaded instead of the template. Keep this route first. The example
# rows and columns live in GAME_CSV_COLUMNS / the CSV-import section below;
# module constants resolve at call time, so declaring the route here is fine.
@router.get("/games/template.csv", dependencies=[Depends(require_cap(MANAGE_MANUAL_ENTRIES))])
async def games_template(
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=GAME_CSV_COLUMNS, restval="")
    w.writeheader()
    # One worked match. Rows sharing a game_key roll up into one match, and
    # the match columns are read from the FIRST row of that key.
    #
    # Built from dicts keyed on the column name, never positional lists: the
    # positional example drifted a column when batting_caught_behind was added
    # and went on drifting as the innings columns arrived, so the template a
    # club downloaded had its bowling overs under caught-behind and none of the
    # innings or opposition columns filled in to copy from.
    #
    # It models what clubs get wrong: our bowling belongs to the innings the
    # OPPOSITION batted. Each player's row names our innings (innings_number)
    # and theirs (opp_innings_number); batting files under the first, bowling
    # under the second. The innings figures ride on any row of the innings —
    # here the first — and the first value seen for each one wins.
    ours = club.name or "Our Club"
    match = {
        "game_key": "G1", "played_at": "2010-11-13", "opposition": "Bayswater",
        "venue": "Hyde Park", "season_name": "Summer 2010/11", "grade_name": "1st Grade",
        "is_final": "false", "is_grand_final": "false", "match_format": "40-over", "home_team": ours,
        "away_team": "Bayswater", "winning_team": ours, "result": "Won by 70 runs",
    }
    rows = [
        {**match, "player_name": "Smith, John", "innings_number": 1, "opp_innings_number": 2,
         "batting_position": 1, "batting_runs": 45, "batting_balls": 60, "batting_fours": 5,
         "batting_sixes": 1, "batting_not_out": "false", "did_not_bat": "false",
         "dismissal_type": "c Brown b Jones", "batting_caught_behind": "false",
         "fow_wicket": 1, "fow_score": 60,
         "bowling_overs": "8.2", "bowling_maidens": 2, "bowling_runs": 25,
         "bowling_wickets": 3, "bowling_wides": 1, "bowling_no_balls": 0,
         # The order they bowled in, which is rarely the batting order: Brown
         # opened the bowling, Smith came on second.
         "bowling_order": 2,
         "fielding_catches": 1,
         "is_captain": "true",
         # Our innings: its full total including sundries, and the sundries.
         "innings_total": 67, "innings_wickets": 1, "innings_overs": 40,
         "innings_byes": 4, "innings_leg_byes": 2, "innings_wides": 3,
         "innings_no_balls": 1, "innings_penalty": 0,
         # Their innings, as a total: their batters are not listed. A book
         # that only has one sundries figure uses opp_extras / innings_extras.
         "opp_total": 137, "opp_wickets": 10, "opp_overs": "38.4", "opp_extras": 9},
        {**match, "player_name": "Brown, Tom", "innings_number": 1, "opp_innings_number": 2,
         "batting_position": 2, "batting_runs": 12, "batting_balls": 20, "batting_fours": 1,
         "batting_sixes": 0, "batting_not_out": "true", "did_not_bat": "false",
         "bowling_overs": 10, "bowling_maidens": 0, "bowling_runs": 40,
         "bowling_wickets": 2, "bowling_wides": 2, "bowling_no_balls": 1,
         "bowling_order": 1, "is_wicketkeeper": "true"},
    ]
    for r in rows:
        w.writerow(r)
    return StreamingResponse(
        io.BytesIO(buf.getvalue().encode("utf-8-sig")),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="manual_games_template.csv"'},
    )


@router.get("/games/{game_id}", dependencies=[Depends(require_cap(MANAGE_MANUAL_ENTRIES))])
async def get_manual_game(
    game_id: str,
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    gid = _to_uuid(game_id, "manual game")
    game = await db.get(ManualGame, gid)
    if not game or game.organisation_id != club.id:
        raise HTTPException(status_code=404, detail="Manual game not found")

    batting = (await db.execute(
        select(ManualBattingInnings, Player)
        .join(Player, Player.id == ManualBattingInnings.player_id)
        .where(ManualBattingInnings.manual_game_id == gid)
        .order_by(ManualBattingInnings.batting_position.asc().nullslast())
    )).all()
    bowling = (await db.execute(
        select(ManualBowlingSpell, Player)
        .join(Player, Player.id == ManualBowlingSpell.player_id)
        .where(ManualBowlingSpell.manual_game_id == gid)
        # Recorded order is bowling order; the edit form re-saves in the order
        # it is given, so reading it any other way reshuffles the attack.
        .order_by(ManualBowlingSpell.innings_number, ManualBowlingSpell.id)
    )).all()
    fielding = (await db.execute(
        select(ManualFieldingStat, Player)
        .join(Player, Player.id == ManualFieldingStat.player_id)
        .where(ManualFieldingStat.manual_game_id == gid)
    )).all()
    innings = (await db.execute(
        select(ManualInnings)
        .where(ManualInnings.manual_game_id == gid)
        .order_by(ManualInnings.innings_number)
    )).scalars().all()

    return {
        **_row_to_dict(game),
        "batting_innings": [{**_row_to_dict(r), "player_name": _player_display_name(p)} for r, p in batting],
        "bowling_spells": [{**_row_to_dict(r), "player_name": _player_display_name(p)} for r, p in bowling],
        "fielding_stats": [{**_row_to_dict(r), "player_name": _player_display_name(p)} for r, p in fielding],
        "innings": [_row_to_dict(r) for r in innings],
        "roles": await _game_roles(db, gid),
    }


async def _replace_game_children(
    db: AsyncSession,
    game_id: uuid.UUID,
    data: ManualGameIn,
    org_id: uuid.UUID,
):
    # Validate all players belong to org first
    all_player_ids = set()
    for x in data.batting_innings:
        all_player_ids.add(_to_uuid(x.player_id, "player"))
    for x in data.bowling_spells:
        all_player_ids.add(_to_uuid(x.player_id, "player"))
    for x in data.fielding_stats:
        all_player_ids.add(_to_uuid(x.player_id, "player"))
    for pid in all_player_ids:
        await _assert_player_in_org(db, pid, org_id)

    # Wipe + reinsert all child tables. Safe under same transaction.
    await db.execute(sa_delete(ManualBattingInnings).where(ManualBattingInnings.manual_game_id == game_id))
    await db.execute(sa_delete(ManualBowlingSpell).where(ManualBowlingSpell.manual_game_id == game_id))
    await db.execute(sa_delete(ManualFieldingStat).where(ManualFieldingStat.manual_game_id == game_id))
    await db.execute(sa_delete(ManualInnings).where(ManualInnings.manual_game_id == game_id))

    for x in data.batting_innings:
        db.add(ManualBattingInnings(
            manual_game_id=game_id,
            player_id=_to_uuid(x.player_id, "player"),
            innings_number=x.innings_number,
            batting_position=x.batting_position,
            runs=x.runs,
            balls=x.balls,
            fours=x.fours,
            sixes=x.sixes,
            strike_rate=x.strike_rate,
            dismissal_type=x.dismissal_type,
            caught_behind=x.caught_behind,
            not_out=x.not_out,
            did_not_bat=x.did_not_bat,
        ))
    for x in data.bowling_spells:
        db.add(ManualBowlingSpell(
            manual_game_id=game_id,
            player_id=_to_uuid(x.player_id, "player"),
            innings_number=x.innings_number,
            overs=x.overs,
            maidens=x.maidens,
            runs=x.runs,
            wickets=x.wickets,
            wides=x.wides,
            no_balls=x.no_balls,
            economy=x.economy,
        ))
    for x in data.fielding_stats:
        db.add(ManualFieldingStat(
            manual_game_id=game_id,
            player_id=_to_uuid(x.player_id, "player"),
            catches=x.catches,
            catches_wk=x.catches_wk,
            run_outs=x.run_outs,
            stumpings=x.stumpings,
        ))
    # De-dupe on innings_number (the unique key) so a form that somehow sends
    # two rows for one innings can't hit the constraint — last one wins.
    seen_innings: dict[int, ManualInningsIn] = {}
    for x in data.innings:
        seen_innings[x.innings_number] = x
    for x in seen_innings.values():
        # Our own innings is totalled from its batters. The form has no box for
        # our total (only the opposition's, whose batters cannot be itemised),
        # so one arriving on our innings is a leftover from an innings that was
        # the opposition's a moment earlier, and stored it would override the
        # batters and give both sides the same score.
        ours = x.batting_side == "us"
        db.add(ManualInnings(
            manual_game_id=game_id,
            innings_number=x.innings_number,
            batting_side=x.batting_side,
            byes=x.byes,
            leg_byes=x.leg_byes,
            wides=x.wides,
            no_balls=x.no_balls,
            penalty=x.penalty,
            extras_total=x.extras_total,
            total_runs=None if ours else x.total_runs,
            total_wickets=None if ours else x.total_wickets,
            overs=None if ours else x.overs,
        ))


def _parse_date(s: Optional[str]):
    if not s:
        return None
    from datetime import date
    try:
        return date.fromisoformat(s)
    except Exception:
        raise HTTPException(status_code=422, detail=f"Invalid played_at date: {s}")


def _norm_nm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def _as_uuid(v):
    if v is None:
        return None
    if isinstance(v, uuid.UUID):
        return v
    try:
        return uuid.UUID(str(v))
    except (ValueError, TypeError):
        return None


def _parse_dismissal(text: Optional[str], how_out: Optional[str]) -> tuple[Optional[str], Optional[str], Optional[str]]:
    """Read a dismissal string into (method, fielder_name, bowler_name).

    Handles the usual scorecard shorthand: 'c Smith b Jones', 'c & b Jones',
    'st Brown b Jones', 'lbw b Jones', 'b Jones', 'run out (Smith)', 'not out'.
    Falls back to the model's structured how_out when the text doesn't parse."""
    s = re.sub(r"\s+", " ", (text or "").strip())
    sl = s.lower()
    if not sl or "not out" in sl or sl in ("dnb", "did not bat", "absent"):
        return (None, None, None)
    m = re.match(r"^c(?:aught)?\s*(?:&|and|\+)\s*b(?:owled)?\.?\s+(.+)$", s, re.I)
    if m:
        return ("caught", m.group(1).strip(), m.group(1).strip())
    m = re.match(r"^st(?:umped)?\.?\s+(.+?)\s+b(?:owled)?\.?\s+(.+)$", s, re.I)
    if m:
        return ("stumped", m.group(1).strip(), m.group(2).strip())
    m = re.match(r"^c(?:aught)?\.?\s+(.+?)\s+b(?:owled)?\.?\s+(.+)$", s, re.I)
    if m:
        return ("caught", m.group(1).strip(), m.group(2).strip())
    m = re.match(r"^lbw(?:\s+b(?:owled)?\.?\s+(.+))?$", s, re.I)
    if m:
        return ("lbw", None, (m.group(1) or "").strip() or None)
    m = re.match(r"^(?:run\s*out|ro)\b\s*\(?\s*([^)]*)\)?$", s, re.I)
    if m:
        return ("run out", (m.group(1) or "").strip() or None, None)
    m = re.match(r"^b(?:owled)?\.?\s+(.+)$", s, re.I)
    if m:
        return ("bowled", None, m.group(1).strip())
    ho = (how_out or "").strip().lower()
    if not ho or "not out" in ho or ho in ("dnb", "did not bat", "absent"):
        return (None, None, None)
    return (ho, None, None)


async def _replace_game_bowler_wickets(db: AsyncSession, game_id: uuid.UUID, org_id: uuid.UUID, payload: Optional[dict]):
    """Per-wicket bowler/fielder credit for our bowlers, from the opposition innings.

    For each opposition batter our side dismissed (the bowling rows in their innings are
    ours), read the dismissal → method/bowler/fielder, resolve the bowler to the player
    the reviewer matched on the bowling line (falling back to a roster match) and the
    catcher/stumper to a roster player, and write a manual_bowler_wickets row. Run outs
    and not-outs aren't bowler wickets. Derived, so wiped and rebuilt on every save."""
    await db.execute(sa_delete(ManualBowlerWicket).where(ManualBowlerWicket.manual_game_id == game_id))
    if not payload:
        return
    players = (await db.execute(select(Player).where(Player.organisation_id == org_id))).scalars().all()
    index = _build_match_index(players)
    org_pids = {p.id for p in players}

    def _resolve(name):
        if not name:
            return None
        m = _suggest_player(name, index)
        return m.id if m else None

    def _explicit(pid):
        """A reviewer-picked player id, only if it's one of our players."""
        u = _as_uuid(pid)
        return u if u in org_pids else None

    for inn in (payload.get("innings") or []):
        if inn.get("is_our_team"):
            continue  # only the opposition's innings → our bowlers' wickets
        inn_no = inn.get("innings_number") or 1
        bowl_by_name = {
            _norm_nm(b.get("name")): b.get("player_id")
            for b in (inn.get("bowling") or []) if b.get("player_id") and b.get("name")
        }
        for bt in (inn.get("batting") or []):
            if bt.get("did_not_bat"):
                continue
            method, fielder_nm, bowler_nm = _parse_dismissal(bt.get("dismissal_text"), bt.get("how_out"))
            bowler_nm = bowler_nm or bt.get("bowler")
            fielder_nm = fielder_nm or bt.get("fielder")
            if not method or method in ("not out", "run out"):
                continue  # not a bowler's wicket (run outs credit the fielder, handled in fielding)
            # A reviewer's explicit pick wins; otherwise match the bowling line, then the roster.
            bid = _explicit(bt.get("bowler_id"))
            if not bid:
                bid = _as_uuid(bowl_by_name.get(_norm_nm(bowler_nm))) if bowler_nm else None
                bid = bid or _resolve(bowler_nm)
            if not bid:
                continue  # bowler_id is NOT NULL — skip if we can't name the bowler
            fid = _explicit(bt.get("fielder_id"))
            if not fid and fielder_nm and method in ("caught", "stumped"):
                fid = _resolve(fielder_nm)
            db.add(ManualBowlerWicket(
                manual_game_id=game_id, innings_number=inn_no,
                bowler_id=_as_uuid(bid), fielder_id=_as_uuid(fid),
                batter_name=bt.get("name"), batter_position=bt.get("position"),
                batter_runs=bt.get("runs"), batter_balls=bt.get("balls"),
                dismissal_type=method, caught_behind=None,
            ))


def _which_out(out_name: Optional[str], b0: dict, b1: dict) -> int:
    """Of the two batters at the crease, which one (0 or 1) the fall-of-wicket row
    says is out. Falls back to the batter who's been in longer (slot 0)."""
    if not out_name:
        return 0
    on = _norm_nm(out_name)
    n0, n1 = _norm_nm(b0.get("name")), _norm_nm(b1.get("name"))
    if on and on == n0:
        return 0
    if on and on == n1:
        return 1
    digits = "".join(ch for ch in out_name if ch.isdigit())
    if digits:
        d = int(digits)
        if b0.get("position") == d:
            return 0
        if b1.get("position") == d:
            return 1
    if on and n1 and on in n1:
        return 1
    if on and n0 and on in n0:
        return 0
    return 0


async def _replace_game_fow_partnerships(db: AsyncSession, game_id: uuid.UUID, payload: Optional[dict]):
    """Store fall-of-wickets and per-wicket partnerships for an uploaded card.

    Reads the both-team extracted payload. Partnership runs come straight off the card's
    STAND column (falling back to the score difference), the batter pair is worked out by
    walking the batting order against the fall-of-wickets, and our batters resolve to a
    player_id while the opposition stay name-only. Derived, so it is wiped and rebuilt
    whenever the game is saved."""
    await db.execute(sa_delete(ManualFallOfWicket).where(ManualFallOfWicket.manual_game_id == game_id))
    await db.execute(sa_delete(ManualPartnership).where(ManualPartnership.manual_game_id == game_id))
    if not payload:
        return

    def _pid(v):
        try:
            return uuid.UUID(v) if v else None
        except (ValueError, TypeError):
            return None

    for inn in (payload.get("innings") or []):
        inn_no = inn.get("innings_number") or 1
        is_our = bool(inn.get("is_our_team"))
        bats = [b for b in (inn.get("batting") or [])
                if (b.get("name") or "").strip() and not b.get("did_not_bat")]
        fow = sorted(
            [f for f in (inn.get("fall_of_wickets") or []) if f.get("wicket") is not None],
            key=lambda f: f.get("wicket") or 0,
        )
        name_to_pid = {_norm_nm(b.get("name")): b.get("player_id") for b in bats if b.get("player_id")}

        for f in fow:
            out_name = f.get("batter_out")
            db.add(ManualFallOfWicket(
                manual_game_id=game_id, innings_number=inn_no, wicket_number=f.get("wicket"),
                score_at_fall=f.get("score"), overs_at_fall=None,
                player_id=_pid(name_to_pid.get(_norm_nm(out_name))) if out_name else None,
                batter_name=(out_name or None),
            ))

        if len(bats) >= 2 and fow:
            at = [0, 1]
            nxt = 2
            prev = 0
            for f in fow:
                i0, i1 = at[0], at[1]
                if i0 is None or i1 is None or i0 >= len(bats) or i1 >= len(bats):
                    break
                b0, b1 = bats[i0], bats[i1]
                score, stand = f.get("score"), f.get("stand")
                runs = stand if stand is not None else (
                    (score - prev) if (score is not None and prev is not None) else None
                )
                db.add(ManualPartnership(
                    manual_game_id=game_id, innings_number=inn_no, wicket_number=f.get("wicket"),
                    batter1_id=_pid(b0.get("player_id")), batter2_id=_pid(b1.get("player_id")),
                    runs=runs, balls=None,
                    batter1_runs=b0.get("runs"), batter2_runs=b1.get("runs"),
                    is_club_innings=is_our,
                ))
                out_idx = _which_out(f.get("batter_out"), b0, b1)
                at[out_idx] = nxt if nxt < len(bats) else None
                nxt += 1 if nxt < len(bats) else 0
                prev = score if score is not None else prev


# ─── AI scorecard upload (Upload Historical Scorecard) ───────────────────────


def _name_tokens(s: str) -> list[str]:
    return [t for t in re.split(r"[^a-z0-9]+", (s or "").lower()) if t]


def _build_match_index(players: list[Player]) -> list[dict]:
    idx: list[dict] = []
    for p in players:
        name = (p.display_name_override or p.name or "").strip()
        toks = _name_tokens(name)
        if not toks:
            continue
        idx.append({"player": p, "tokens": toks, "last": toks[-1], "first_initial": toks[0][0]})
    return idx


def _suggest_player(name: str, index: list[dict]) -> Optional[Player]:
    """Best-effort match of a scorecard name (often 'Surname Initial') to a roster
    player. Returns one confident match or None — the reviewer confirms it."""
    toks = _name_tokens(name)
    if not toks:
        return None
    multis = [t for t in toks if len(t) >= 3]
    surname = max(multis, key=len) if multis else max(toks, key=len)
    initials = {t[0] for t in toks if t != surname}
    cands = [r for r in index if surname == r["last"] or surname in r["tokens"]]
    if not cands and len(surname) >= 4:
        cands = [r for r in index if any(surname in t or t in surname for t in r["tokens"])]
    if len(cands) == 1:
        return cands[0]["player"]
    if len(cands) > 1 and initials:
        narrowed = [r for r in cands if r["first_initial"] in initials]
        if len(narrowed) == 1:
            return narrowed[0]["player"]
    return None


@router.post("/scorecard/extract")
async def extract_scorecard_upload(
    files: list[UploadFile] = File(...),
    current_user: User = Depends(require_cap(MANAGE_MANUAL_ENTRIES)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Read photographed scorecard(s) with Claude vision and return a structured,
    both-team scorecard for review. Writes nothing — the admin verifies the
    extraction, matches our players, picks the season/grade/opponent, then posts to
    POST /games like any other manual game."""
    from app.services import scorecard_ocr
    from app.services.import_ingest import match_players

    images: list[tuple[bytes, str]] = []
    for f in files[: scorecard_ocr.MAX_IMAGES]:
        raw = await f.read()
        if raw:
            images.append((raw, scorecard_ocr.guess_media_type(f.content_type, f.filename)))
    if not images:
        raise HTTPException(status_code=422, detail="No readable images or PDFs were uploaded.")

    result = await scorecard_ocr.extract_scorecard(images, club.name)
    if not result.get("available"):
        raise HTTPException(status_code=503, detail=result.get("message") or "Scorecard reading is unavailable.")

    players = (await db.execute(select(Player).where(Player.organisation_id == club.id))).scalars().all()

    # Suggest roster matches only for names that should be OURS: our batters (our
    # innings), our bowlers (the opposition's batting innings), the fielders named
    # in opposition dismissals, and our fielders from an own-catches column (attached
    # to the innings where we fielded). Opposition batters/bowlers stay free text.
    our_names: set[str] = set()
    for inn in (result.get("innings") or []):
        if inn.get("is_our_team"):
            for b in inn.get("batting") or []:
                if b.get("name"):
                    our_names.add(b["name"])
        else:
            for b in inn.get("bowling") or []:
                if b.get("name"):
                    our_names.add(b["name"])
            for b in inn.get("batting") or []:
                if b.get("fielder"):
                    our_names.add(b["fielder"])
            for f in inn.get("fielding") or []:
                if f.get("name"):
                    our_names.add(f["name"])

    # Match card names with the SAME engine the historical import (BetterImport)
    # and Merge Players use — import_ingest.match_players: exact normalised name,
    # first+last with middle-initial tolerance, "Surname Initial" form, then
    # blocked SequenceMatcher fuzzy with scored candidates. Auto-fill only what
    # the old scorecard matcher auto-filled: a truly exact hit, or a unique
    # high-confidence candidate (the "G Evans" surname+initial form) — everything
    # else surfaces as close-match candidates for the reviewer to confirm.
    name_matches = match_players(sorted(our_names), [(p.id, _player_display_name(p)) for p in players])
    suggestions: dict[str, str] = {}
    for nm, info in name_matches.items():
        pid = info.get("player_id") or ""
        if not pid and info.get("status") == "fuzzy":
            cands = info.get("candidates") or []
            if len(cands) == 1 and (cands[0].get("confidence") or 0) >= 0.9:
                pid = cands[0]["player_id"]
        suggestions[nm] = pid
    result["suggestions"] = suggestions
    result["match_info"] = name_matches
    result["roster"] = [
        {"id": str(p.id), "name": _player_display_name(p)}
        for p in sorted(players, key=lambda p: (p.display_name_override or p.name or "").lower())
    ]
    return result


@router.get("/scorecard/check-duplicate")
async def check_scorecard_duplicate(
    played_at: str,
    opponent: str = "",
    exclude_id: str = "",
    current_user: User = Depends(require_cap(MANAGE_MANUAL_ENTRIES)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Find an existing game (synced OR manual) in this club on the given date, so the
    upload can warn before double-counting a match that's already in the data. Uploaded
    games roll into season/career totals (v_effective_player_season_stats) and show in
    every per-game surface, so the same match in both places double-counts.

    exclude_id is passed when re-editing an already-saved game (jumping back in from
    the uploaded-scorecards log) so the game doesn't flag itself as a duplicate of
    itself."""
    try:
        d = date_cls.fromisoformat((played_at or "").strip())
    except Exception:
        return {"matches": []}
    params: dict = {"org": str(club.id), "d": d}
    exclude_clause = ""
    if exclude_id:
        exclude_clause = "AND g.id != CAST(:exclude_id AS UUID)"
        params["exclude_id"] = exclude_id
    rows = (await db.execute(_t(f"""
        SELECT g.id::text AS id, g.played_at, g.home_team, g.away_team,
               g.opp_club_name, g.source, gr.name AS grade
        FROM v_effective_games g
        LEFT JOIN grades gr ON gr.id = g.grade_id
        WHERE (g.organisation_id = :org OR g.home_org_id = :org OR g.away_org_id = :org)
          AND g.played_at = :d {exclude_clause}
        ORDER BY g.source
    """), params)).mappings().all()
    opp_toks = [w for w in re.split(r"[^a-z0-9]+", (opponent or "").lower()) if len(w) > 2]

    def _likely(r) -> bool:
        if not opp_toks:
            return False
        hay = " ".join([r["opp_club_name"] or "", r["home_team"] or "", r["away_team"] or ""]).lower()
        return any(w in hay for w in opp_toks)

    matches = [{
        "id": r["id"],
        "played_at": r["played_at"].isoformat() if r["played_at"] else None,
        "opponent": r["opp_club_name"] or r["away_team"] or r["home_team"],
        "grade": r["grade"],
        "source": r["source"],  # 'api' (synced) | 'manual'
        "likely": _likely(r),
    } for r in rows]
    return {"matches": matches}


async def _resolve_game_season(
    db: AsyncSession,
    club: Organisation,
    data: ManualGameIn,
    user_id: uuid.UUID,
) -> tuple[uuid.UUID, Optional[uuid.UUID]]:
    """The season and grade a manual game goes under.

    An explicitly chosen season always wins — an admin filing a game
    somewhere deliberate is not something to second-guess. With none given,
    the game's own date decides, and the season is created when the club
    does not have that year yet. That is the whole fix for a 1974 card at a
    club whose season list starts in 1996: it used to be filed under
    whatever the dropdown happened to offer.
    """
    played = _parse_date(data.played_at)

    if data.season_id:
        season_id = _to_uuid(data.season_id, "season")
        season = await _assert_season_in_org(db, season_id, club.id)
    else:
        year = _season_year_for_date(played)
        if year is None:
            raise HTTPException(
                status_code=422,
                detail="A game needs either a season or a date to work one out from.",
            )
        season, created = await _ensure_season_for_year(db, club.id, year)
        if created:
            await _log_edit(
                db, org_id=club.id, user_id=user_id, action="create",
                target_table="seasons", target_id=str(season.id),
                summary=f"Added season '{season.name}' for an uploaded game",
                before=None, after=_row_to_dict(season),
            )

    if data.grade_id:
        grade_id = _to_uuid(data.grade_id, "grade")
        await _assert_grade_in_season(db, grade_id, season.id)
        return season.id, grade_id

    # A season minted for an old card has no grades at all, so a named grade
    # is created inside it rather than leaving the game ungraded — which is
    # what left an uploaded game out of every grade filter.
    if data.grade_name:
        grade, created = await _ensure_grade(db, season, data.grade_name)
        if grade is not None:
            if created:
                await _log_edit(
                    db, org_id=club.id, user_id=user_id, action="create",
                    target_table="grades", target_id=str(grade.id),
                    summary=f"Added grade '{grade.name}' to {season.name} for an uploaded game",
                    before=None, after=_row_to_dict(grade),
                )
            return season.id, grade.id

    return season.id, None


@router.post("/games/check")
async def check_manual_game(
    data: ManualGameIn,
    current_user: User = Depends(require_cap(MANAGE_MANUAL_ENTRIES)),
):
    """What in a game being typed in does not add up.

    Warnings only. Saving is never refused for any of them: a club entering a
    game from a scorebook often lacks a figure, and a partial record is better
    than none. Reads the form's payload alone and writes nothing.
    """
    return {"warnings": manual_game_check.check_game(data.model_dump())}


@router.post("/games")
async def create_manual_game(
    data: ManualGameIn,
    current_user: User = Depends(require_cap(MANAGE_MANUAL_ENTRIES)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    season_id, grade_id = await _resolve_game_season(db, club, data, current_user.id)

    game = ManualGame(
        organisation_id=club.id,
        season_id=season_id,
        grade_id=grade_id,
        played_at=_parse_date(data.played_at),
        home_team=data.home_team,
        away_team=data.away_team,
        opposition=data.opposition,
        venue=data.venue,
        result=data.result,
        winning_team=data.winning_team,
        # A grand final is always a final.
        is_final=bool(data.is_final or data.is_grand_final),
        is_grand_final=bool(data.is_grand_final),
        match_format=data.match_format,
        notes=data.notes,
        opp_org_id=data.opp_org_id,
        extracted_payload=data.extracted_payload,
        created_by_user_id=current_user.id,
    )
    db.add(game)
    await db.flush()
    await _replace_game_children(db, game.id, data, club.id)
    await _replace_game_fow_partnerships(db, game.id, data.extracted_payload)
    await _replace_game_bowler_wickets(db, game.id, club.id, data.extracted_payload)
    _cap, _kee = _roles_sent(data)
    if _cap is not None or _kee is not None:
        await _set_roles(db, game.id, club.id, captains=_cap, keepers=_kee)
    await db.flush()
    # A winner that contradicts both the result line and the scores is
    # corrected to what those two agree on (services/manual_result).
    settled = await manual_result.settle_manual_game(db, game, club)
    if settled:
        await db.flush()
    summary = (
        f"Added manual game ({data.played_at or 'date unknown'})"
        + (f" vs {data.opposition}" if data.opposition else "")
    )
    after = _row_to_dict(game)
    after["children"] = data.model_dump()
    await _log_edit(
        db,
        org_id=club.id,
        user_id=current_user.id,
        action="create",
        target_table="manual_games",
        target_id=str(game.id),
        summary=summary,
        before=None,
        after=after,
    )
    await db.commit()
    await _recompute_milestones(db, club.id, _extract_player_ids(
        data.batting_innings + data.bowling_spells + data.fielding_stats
    ))
    out = _row_to_dict(game)
    await _premiership_follow_up(club.id, was=False, now=bool(out.get("is_grand_final")))
    out["grand_final"] = await _grand_final_status(db, club, game)
    if settled:
        out["winner_corrected"] = manual_result.describe(settled)
    return out


@router.patch("/games/{game_id}")
async def update_manual_game(
    game_id: str,
    data: ManualGameIn,
    current_user: User = Depends(require_cap(MANAGE_MANUAL_ENTRIES)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    gid = _to_uuid(game_id, "manual game")
    game = await db.get(ManualGame, gid)
    if not game or game.organisation_id != club.id:
        raise HTTPException(status_code=404, detail="Manual game not found")
    before = _row_to_dict(game)
    # snapshot children for undo
    old_batting = (await db.execute(
        select(ManualBattingInnings).where(ManualBattingInnings.manual_game_id == gid)
    )).scalars().all()
    old_bowling = (await db.execute(
        select(ManualBowlingSpell).where(ManualBowlingSpell.manual_game_id == gid)
        .order_by(ManualBowlingSpell.id)
    )).scalars().all()
    old_fielding = (await db.execute(
        select(ManualFieldingStat).where(ManualFieldingStat.manual_game_id == gid)
    )).scalars().all()
    before["children"] = {
        "batting_innings": [_row_to_dict(r) for r in old_batting],
        "bowling_spells": [_row_to_dict(r) for r in old_bowling],
        "fielding_stats": [_row_to_dict(r) for r in old_fielding],
        # Delete and the overwrite import already keep these; an edit did not,
        # so undoing one left the game with the edited innings figures.
        **(await _extra_children_snapshot(db, gid)),
    }
    # Extracted now (plain UUIDs, not ORM-bound) — _replace_game_children below
    # deletes these rows, and the objects are expired after the final commit.
    old_player_ids = _extract_player_ids(list(old_batting) + list(old_bowling) + list(old_fielding))

    season_id, grade_id = await _resolve_game_season(db, club, data, current_user.id)

    game.season_id = season_id
    game.grade_id = grade_id
    game.played_at = _parse_date(data.played_at)
    game.home_team = data.home_team
    game.away_team = data.away_team
    game.opposition = data.opposition
    game.venue = data.venue
    game.result = data.result
    game.winning_team = data.winning_team
    game.is_final = data.is_final
    # Only a flag the form actually sent is a decision (an absent key is not a clear).
    was_grand_final = bool(before.get("is_grand_final"))
    if "is_grand_final" in data.model_fields_set and data.is_grand_final is not None:
        game.is_grand_final = data.is_grand_final
    if game.is_grand_final:
        game.is_final = True     # a grand final is always a final
    game.match_format = data.match_format
    game.notes = data.notes
    # Only overwrite the scorecard-upload fields when the caller actually sends them,
    # so editing a photo-uploaded game through the ordinary Manual Games form (which
    # doesn't carry these) can't wipe the opponent link or the stored both-team card.
    if data.opp_org_id is not None:
        game.opp_org_id = data.opp_org_id
    if data.extracted_payload is not None:
        game.extracted_payload = data.extracted_payload
    game.updated_at = datetime.now(timezone.utc)
    await db.flush()

    await _replace_game_children(db, gid, data, club.id)
    if data.extracted_payload is not None:
        await _replace_game_fow_partnerships(db, gid, data.extracted_payload)
        await _replace_game_bowler_wickets(db, gid, club.id, data.extracted_payload)
    _cap, _kee = _roles_sent(data)
    if _cap is not None or _kee is not None:
        await _set_roles(db, gid, club.id, captains=_cap, keepers=_kee)
    await db.flush()
    settled = await manual_result.settle_manual_game(db, game, club)
    if settled:
        await db.flush()
    after = _row_to_dict(game)
    after["children"] = data.model_dump()
    summary = (
        f"Updated manual game ({data.played_at or 'date unknown'})"
        + (f" vs {data.opposition}" if data.opposition else "")
    )
    await _log_edit(
        db,
        org_id=club.id,
        user_id=current_user.id,
        action="update",
        target_table="manual_games",
        target_id=str(gid),
        summary=summary,
        before=before,
        after=after,
    )
    await db.commit()
    await _recompute_milestones(
        db, club.id,
        old_player_ids + _extract_player_ids(data.batting_innings + data.bowling_spells + data.fielding_stats)
    )
    await _premiership_follow_up(club.id, was=was_grand_final, now=bool(after.get("is_grand_final")))
    after = {**after, "grand_final": await _grand_final_status(db, club, game)}
    if settled:
        return {**after, "winner_corrected": manual_result.describe(settled)}
    return after


# The header fields the match-details edit can change, in the order they are logged.
_DETAIL_TEXT_FIELDS = ("home_team", "away_team", "opposition", "venue", "result", "winning_team",
                       "match_format", "notes")
_DETAIL_FIELDS = ("played_at", *_DETAIL_TEXT_FIELDS, "is_final", "is_grand_final", "season_id", "grade_id")


@router.patch("/games/{game_id}/details")
async def update_manual_game_details(
    game_id: str,
    data: ManualGameDetailsIn,
    current_user: User = Depends(require_cap(MANAGE_MANUAL_ENTRIES)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Edit a hand-entered or imported match's own fields, leaving its scorecard exactly as it is.

    The full edit (PATCH /games/{id}) replaces the batting, bowling, fielding and innings rows from
    the form, which is right for correcting a card and wrong for "set this as the grand final" on
    a scorebook import whose fall of wickets and opposition innings the form does not carry. This
    changes only the fields the caller sends. It is logged as its own kind of change
    (``update_details``) holding only what changed, and undone by putting only that back.
    """
    gid = _to_uuid(game_id, "manual game")
    game = await db.get(ManualGame, gid)
    if not game or game.organisation_id != club.id:
        raise HTTPException(status_code=404, detail="Manual game not found")
    sent = data.model_fields_set

    old = {k: getattr(game, k) for k in _DETAIL_FIELDS}

    if "played_at" in sent:
        game.played_at = _parse_date(data.played_at) if data.played_at else None
    for k in _DETAIL_TEXT_FIELDS:
        if k in sent:
            v = getattr(data, k)
            setattr(game, k, (v.strip() or None) if isinstance(v, str) else None)
    for k in ("is_final", "is_grand_final"):
        if k in sent and getattr(data, k) is not None:
            setattr(game, k, bool(getattr(data, k)))
    if game.is_grand_final:
        game.is_final = True     # a grand final is always a final

    if "season_id" in sent and data.season_id:
        new_season = _to_uuid(data.season_id, "season")
        await _assert_season_in_org(db, new_season, club.id)
        if new_season != game.season_id:
            if "grade_id" not in sent and game.grade_id is not None:
                raise HTTPException(status_code=422,
                                    detail="Choose a grade in the new season, or clear the grade, when you move a game to another season.")
            game.season_id = new_season
    if "grade_id" in sent:
        if data.grade_id:
            new_grade = _to_uuid(data.grade_id, "grade")
            await _assert_grade_in_season(db, new_grade, game.season_id)
            game.grade_id = new_grade
        else:
            game.grade_id = None

    settled = None
    if "winning_team" in sent or "result" in sent:
        # The same one winner rule every other manual-game write applies (services/manual_result).
        settled = await manual_result.settle_manual_game(db, game, club)

    def _plain(v):
        return str(v) if isinstance(v, uuid.UUID) else (v.isoformat() if hasattr(v, "isoformat") else v)

    # Captain and wicket keeper: only a role that was sent. Logged as the lists they were and became.
    roles_before = await _game_roles(db, gid)
    _cap, _kee = _roles_sent(data)
    role_changed = False
    if _cap is not None or _kee is not None:
        role_changed = await _set_roles(db, gid, club.id, captains=_cap, keepers=_kee)
    roles_after = await _game_roles(db, gid) if role_changed else roles_before
    role_keys = [k for k in ("captain_player_ids", "wicket_keeper_player_ids")
                 if roles_after[k] != roles_before[k]]

    changed = [k for k in _DETAIL_FIELDS if getattr(game, k) != old[k]]
    if not changed and not role_keys:
        return {**_row_to_dict(game), "changed": [], "roles": roles_after,
                "grand_final": await _grand_final_status(db, club, game)}
    game.updated_at = datetime.now(timezone.utc)
    await db.flush()
    await _log_edit(
        db,
        org_id=club.id,
        user_id=current_user.id,
        action="update_details",
        target_table="manual_games",
        target_id=str(gid),
        summary=(f"Updated match details ({game.played_at or 'date unknown'}"
                 + (f" vs {game.opposition}" if game.opposition else "")
                 + f"): {', '.join(changed + [k.replace('_player_ids', '') for k in role_keys])}"),
        before={**{k: _plain(old[k]) for k in changed}, **{k: roles_before[k] for k in role_keys}},
        after={**{k: _plain(getattr(game, k)) for k in changed}, **{k: roles_after[k] for k in role_keys}},
    )
    await db.commit()
    await db.refresh(game)
    out = {**_row_to_dict(game), "changed": changed + [k.replace("_player_ids", "") for k in role_keys],
           "roles": roles_after}
    if settled:
        out["winner_corrected"] = manual_result.describe(settled)
    # The honours follow the flag, and a change to who won or which grade it was also moves them.
    await _premiership_follow_up(club.id, was=bool(old["is_grand_final"]), now=bool(game.is_grand_final))
    out["grand_final"] = await _grand_final_status(db, club, game)
    return out


@router.delete("/games/{game_id}")
async def delete_manual_game(
    game_id: str,
    current_user: User = Depends(require_cap(MANAGE_MANUAL_ENTRIES)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    gid = _to_uuid(game_id, "manual game")
    game = await db.get(ManualGame, gid)
    if not game or game.organisation_id != club.id:
        raise HTTPException(status_code=404, detail="Manual game not found")
    before = _row_to_dict(game)
    old_batting = (await db.execute(
        select(ManualBattingInnings).where(ManualBattingInnings.manual_game_id == gid)
    )).scalars().all()
    old_bowling = (await db.execute(
        select(ManualBowlingSpell).where(ManualBowlingSpell.manual_game_id == gid)
        .order_by(ManualBowlingSpell.id)
    )).scalars().all()
    old_fielding = (await db.execute(
        select(ManualFieldingStat).where(ManualFieldingStat.manual_game_id == gid)
    )).scalars().all()
    before["children"] = {
        "batting_innings": [_row_to_dict(r) for r in old_batting],
        "bowling_spells": [_row_to_dict(r) for r in old_bowling],
        "fielding_stats": [_row_to_dict(r) for r in old_fielding],
        **(await _extra_children_snapshot(db, gid)),
    }
    affected_player_ids = _extract_player_ids(list(old_batting) + list(old_bowling) + list(old_fielding))
    summary = f"Deleted manual game ({game.played_at or 'date unknown'})"
    await db.delete(game)  # cascade wipes children
    await db.flush()
    await _log_edit(
        db,
        org_id=club.id,
        user_id=current_user.id,
        action="delete",
        target_table="manual_games",
        target_id=game_id,
        summary=summary,
        before=before,
        after=None,
    )
    await db.commit()
    await _recompute_milestones(db, club.id, affected_player_ids)
    await _premiership_follow_up(club.id, was=bool(before.get("is_grand_final")), now=False)
    return {"deleted": True}


# ─── Audit log + undo ────────────────────────────────────────────────────────


@router.get("/audit", dependencies=[Depends(require_cap(MANAGE_MANUAL_ENTRIES))])
async def list_audit(
    limit: int = 200,
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    limit = max(1, min(limit, 1000))
    rows = await db.execute(
        select(ManualEditLog, User.display_name, User.email)
        .outerjoin(User, User.id == ManualEditLog.user_id)
        .where(ManualEditLog.organisation_id == club.id)
        .order_by(ManualEditLog.created_at.desc())
        .limit(limit)
    )
    out = []
    for log, name, email in rows.all():
        out.append({
            **_row_to_dict(log),
            "user_name": name or email or "system",
        })
    return out


async def _restore_aggregate(
    db: AsyncSession,
    model_cls,
    target_id: str,
    snapshot: dict,
    org_id: uuid.UUID,
):
    """Insert a previously-deleted aggregate adjustment row back from its snapshot."""
    if snapshot.get("organisation_id") != str(org_id):
        raise HTTPException(status_code=403, detail="Audit row belongs to a different org")
    fields = {k: v for k, v in snapshot.items() if k not in {"id", "created_at", "updated_at"}}
    if "player_id" in fields and isinstance(fields["player_id"], str):
        fields["player_id"] = uuid.UUID(fields["player_id"])
    if "season_id" in fields and isinstance(fields.get("season_id"), str):
        fields["season_id"] = uuid.UUID(fields["season_id"])
    if "grade_id" in fields and isinstance(fields.get("grade_id"), str):
        fields["grade_id"] = uuid.UUID(fields["grade_id"])
    if "organisation_id" in fields and isinstance(fields.get("organisation_id"), str):
        fields["organisation_id"] = uuid.UUID(fields["organisation_id"])
    if "created_by_user_id" in fields and isinstance(fields.get("created_by_user_id"), str):
        fields["created_by_user_id"] = uuid.UUID(fields["created_by_user_id"])
    db.add(model_cls(**fields))


def _restore_extra_children(db: AsyncSession, game_uuid: uuid.UUID, children: dict) -> None:
    """Put a snapshot's innings, fall of wickets and partnerships back.

    Absent from a snapshot taken before these were kept, which restores as
    before: a match with no innings rows. Shared by the delete/overwrite
    restore and the edit undo, so the two cannot disagree about what a
    game's children are.
    """
    for key, model, uuid_cols in _EXTRA_GAME_CHILDREN:
        for r in children.get(key, []):
            rfields = {k: v for k, v in r.items() if k != "id"}
            rfields["manual_game_id"] = game_uuid
            for col in uuid_cols:
                if isinstance(rfields.get(col), str):
                    rfields[col] = uuid.UUID(rfields[col])
            db.add(model(**rfields))


async def _restore_manual_game(db: AsyncSession, snapshot: dict, org_id: uuid.UUID):
    if snapshot.get("organisation_id") != str(org_id):
        raise HTTPException(status_code=403, detail="Audit row belongs to a different org")
    children = snapshot.pop("children", {}) or {}
    fields = {k: v for k, v in snapshot.items() if k not in {"created_at", "updated_at"}}
    for fk in ("id", "organisation_id", "season_id", "grade_id",
               "created_by_user_id", "superseded_by_game_id"):
        if fields.get(fk) and isinstance(fields[fk], str):
            fields[fk] = uuid.UUID(fields[fk])
    if isinstance(fields.get("played_at"), str):
        from datetime import date
        try:
            fields["played_at"] = date.fromisoformat(fields["played_at"])
        except Exception:
            fields["played_at"] = None
    db.add(ManualGame(**fields))
    await db.flush()
    game_uuid = fields["id"]
    for r in children.get("batting_innings", []):
        rfields = {k: v for k, v in r.items() if k != "id"}
        rfields["manual_game_id"] = game_uuid
        if isinstance(rfields.get("player_id"), str):
            rfields["player_id"] = uuid.UUID(rfields["player_id"])
        db.add(ManualBattingInnings(**rfields))
    for r in children.get("bowling_spells", []):
        rfields = {k: v for k, v in r.items() if k != "id"}
        rfields["manual_game_id"] = game_uuid
        if isinstance(rfields.get("player_id"), str):
            rfields["player_id"] = uuid.UUID(rfields["player_id"])
        db.add(ManualBowlingSpell(**rfields))
    for r in children.get("fielding_stats", []):
        rfields = {k: v for k, v in r.items() if k != "id"}
        rfields["manual_game_id"] = game_uuid
        if isinstance(rfields.get("player_id"), str):
            rfields["player_id"] = uuid.UUID(rfields["player_id"])
        db.add(ManualFieldingStat(**rfields))
    _restore_extra_children(db, game_uuid, children)


@router.post("/audit/{log_id}/undo")
async def undo_edit(
    log_id: int,
    current_user: User = Depends(require_cap(MANAGE_MANUAL_ENTRIES)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    log = await db.get(ManualEditLog, log_id)
    if not log or log.organisation_id != club.id:
        raise HTTPException(status_code=404, detail="Audit entry not found")
    if log.undone_at is not None:
        raise HTTPException(status_code=409, detail="This change has already been undone")

    table = log.target_table
    action = log.action
    target_id = log.target_id
    # Every branch below records which players' career totals it touched, so
    # the milestone recompute after commit covers exactly what changed —
    # same reasoning as the create/update/delete/import endpoints above: an
    # undo changes career totals just like the original edit did.
    undo_player_ids: set = set()
    removed_refs: dict = {}

    async def _game_children_player_ids(gid) -> set:
        b = (await db.execute(select(ManualBattingInnings.player_id).where(ManualBattingInnings.manual_game_id == gid))).scalars().all()
        o = (await db.execute(select(ManualBowlingSpell.player_id).where(ManualBowlingSpell.manual_game_id == gid))).scalars().all()
        f = (await db.execute(select(ManualFieldingStat.player_id).where(ManualFieldingStat.manual_game_id == gid))).scalars().all()
        return {pid for pid in (list(b) + list(o) + list(f)) if pid}

    if table == "import_batches" and action == "set_cut_off":
        # The last season a career sheet covers, set after upload (services/import_cut_off.py,
        # scripts/import_sheet_cut_off). Undo puts the earlier cut-off back; the deltas and the
        # milestones are rebuilt below, after the commit.
        from app.services import import_cut_off as _cut
        try:
            batch = await _cut.undo_cut_off(db, club.id, log, current_user.id)
        except _cut.Refused as e:
            raise HTTPException(status_code=409, detail=str(e))
        undo_player_ids |= set(await _cut.batch_player_ids(db, batch.id))
        await db.commit()
        from app.services.import_reconcile import reconcile_imported_totals
        await reconcile_imported_totals(str(club.id))
        await _recompute_milestones(db, club.id, undo_player_ids)
        return {"undone": True}
    if action in ("reclassify_junior_grades", "move_merged_club_games"):
        # Stored rows put right by scripts/repair_club_figures (services/club_figure_repairs.py).
        # Either moves figures for the whole club, so every player is recomputed.
        from app.services import club_figure_repairs as _cfr
        try:
            await _cfr.undo(db, club.id, log, current_user.id)
        except _cfr.Refused as e:
            raise HTTPException(status_code=409, detail=str(e))
        club_id = club.id  # read before the commit expires it
        everyone = (await db.execute(select(Player.id).where(Player.organisation_id == club_id))).scalars().all()
        await db.commit()
        from app.services.import_reconcile import reconcile_imported_totals
        await reconcile_imported_totals(str(club_id))
        await _compute_milestones(db, everyone, club_id, reconcile=True, catch_up=True)
        return {"undone": True}
    if table == "game_stat_exclusions" and action in ("create", "delete"):
        # A whole match the club left out of its players' stats (services/stat_exclusions.py).
        # Undoing the exclusion counts the match again; undoing "counted again" leaves it out again.
        from app.services import stat_exclusions as _sx
        if action == "create":
            snap = await _sx.restore(db, club.id, current_user.id, int(target_id))
            if snap is None:
                raise HTTPException(status_code=409, detail="That match is already counted in your stats.")
        else:
            snap = dict(log.before_json or {})
            if not snap.get("game_id"):
                raise HTTPException(status_code=400, detail="No snapshot available for this entry")
            try:
                await _sx.exclude(db, club.id, current_user.id, uuid.UUID(str(snap["game_id"])),
                                  snap.get("source") or "api", snap.get("note"))
            except _sx.Refused as e:
                raise HTTPException(status_code=e.status, detail=str(e))
        undo_player_ids |= set(await _sx.players_in(db, club.id, snap["game_id"], snap.get("source") or "api"))
    elif table == "game_exclusions" and action in ("create", "delete"):
        # A player marked as named for a synced game but not having played it
        # (services/game_exclusions.py). Undoing the mark counts the game again;
        # undoing its removal marks it again, unless the player has since got a
        # line on the card or been marked by someone else.
        from app.services import game_exclusions as _gx
        if action == "create":
            snap = await _gx.unmark(db, club.id, int(target_id))
            if snap is None:
                raise HTTPException(status_code=409, detail="That mark has already been taken off.")
        else:
            snap = dict(log.before_json or {})
            if not snap.get("game_id"):
                raise HTTPException(status_code=400, detail="No snapshot available for this entry")
            try:
                restored = await _gx.restore(db, club.id, snap)
            except _gx.MarkRefused as e:
                raise HTTPException(status_code=409, detail=str(e))
            if restored is None:
                raise HTTPException(
                    status_code=409,
                    detail="The player now has a line on the card for that game, or is already marked, so there is nothing to put back.")
        undo_player_ids.add(uuid.UUID(str(snap["player_id"])))
    elif action == "create":
        # Undo create → delete the row
        if table == "manual_season_adjustments":
            row = await db.get(ManualSeasonAdjustment, int(target_id))
            if row and row.organisation_id == club.id:
                undo_player_ids.add(row.player_id)
                await db.delete(row)
        elif table == "manual_career_adjustments":
            row = await db.get(ManualCareerAdjustment, int(target_id))
            if row and row.organisation_id == club.id:
                undo_player_ids.add(row.player_id)
                await db.delete(row)
        elif table == "manual_games":
            gid = _to_uuid(target_id, "manual game")
            row = await db.get(ManualGame, gid)
            if row and row.organisation_id == club.id:
                undo_player_ids |= await _game_children_player_ids(gid)
                await db.delete(row)
        elif table == "seasons":
            sid = _to_uuid(target_id, "season")
            row = await db.get(Season, sid)
            if row and row.organisation_id == club.id:
                if await _season_in_use(db, sid):
                    raise HTTPException(status_code=400, detail="This season now has data recorded against it — remove that first.")
                await db.delete(row)
        elif table == "grades":
            gid2 = _to_uuid(target_id, "grade")
            row = await db.get(Grade, gid2)
            if row:
                season = await db.get(Season, row.season_id)
                if season and season.organisation_id == club.id:
                    if await _grade_in_use(db, gid2):
                        raise HTTPException(status_code=400, detail="This grade now has data recorded against it — remove that first.")
                    await db.delete(row)
        else:
            raise HTTPException(status_code=400, detail=f"Cannot undo create on {table}")
    elif action == "import":
        # Undo bulk import → delete every row the import created.
        # Updates inside the same import aren't restored: we don't snapshot
        # the prior values per row, so the safer thing is to leave updates
        # in place and just remove the newly-created rows.
        after = log.after_json or {}
        if table == "manual_season_adjustments":
            ids = after.get("created_ids") or []
            for rid in ids:
                row = await db.get(ManualSeasonAdjustment, int(rid))
                if row and row.organisation_id == club.id:
                    undo_player_ids.add(row.player_id)
                    await db.delete(row)
        elif table == "manual_games":
            ids = after.get("created_game_ids") or []
            for rid in ids:
                gid = _to_uuid(rid, "manual game")
                row = await db.get(ManualGame, gid)
                if row and row.organisation_id == club.id:
                    undo_player_ids |= await _game_children_player_ids(gid)
                    await db.delete(row)
            await db.flush()
            # An overwrite import replaced an existing manual match with the
            # sheet's version; deleting the replacement above leaves the club
            # short that game, so its before-snapshot is restored here. Done
            # after the replacements are gone (they carry a different id, so
            # there is no clash) and before the refs are cleaned up, so the
            # restored game holds anything it needs.
            for snap in (after.get("overwritten_games") or []):
                undo_player_ids |= set(_extract_player_ids(
                    (snap.get("children") or {}).get("batting_innings", [])
                    + (snap.get("children") or {}).get("bowling_spells", [])
                    + (snap.get("children") or {}).get("fielding_stats", [])))
                await _restore_manual_game(db, dict(snap), club.id)
            await db.flush()
            # Deleting the superseded stand-ins above already unpaired their
            # synced games (the FK is ON DELETE SET NULL / gone with the row),
            # so those matches come straight back. The one thing left is the
            # season re-source flag this import set — revert exactly the seasons
            # it flipped, so a season already import-sourced by an earlier import
            # is left alone.
            auth_seasons = [uuid.UUID(s) for s in (after.get("authoritative_seasons_set") or [])]
            if auth_seasons:
                await db.execute(sa_update(Season)
                                 .where(Season.id.in_(auth_seasons),
                                        Season.organisation_id == club.id)
                                 .values(import_authoritative=False))
            # The wizard also creates the reference data the sheet needed, so
            # undoing has to take that back or the club is left with seasons
            # and people it never asked for. Order matters: the games are gone
            # first, then a grade or season is only removed once nothing points
            # at it, and a player only when nothing real has attached since -
            # which is import_cleanup's own rule, not a second copy of it.
            removed_refs = await _undo_created_refs(db, club.id, after)
        else:
            raise HTTPException(status_code=400, detail=f"Cannot undo import on {table}")
    elif action == "delete":
        # Undo delete → re-insert from before snapshot
        if not log.before_json:
            raise HTTPException(status_code=400, detail="No snapshot available for this entry")
        snap = dict(log.before_json)
        if table == "manual_season_adjustments":
            if snap.get("player_id"):
                undo_player_ids.add(uuid.UUID(str(snap["player_id"])))
            await _restore_aggregate(db, ManualSeasonAdjustment, target_id, snap, club.id)
        elif table == "manual_career_adjustments":
            if snap.get("player_id"):
                undo_player_ids.add(uuid.UUID(str(snap["player_id"])))
            await _restore_aggregate(db, ManualCareerAdjustment, target_id, snap, club.id)
        elif table == "manual_games":
            undo_player_ids |= set(_extract_player_ids(
                (snap.get("children") or {}).get("batting_innings", [])
                + (snap.get("children") or {}).get("bowling_spells", [])
                + (snap.get("children") or {}).get("fielding_stats", [])
            ))
            await _restore_manual_game(db, snap, club.id)
        elif table == "seasons":
            if snap.get("organisation_id") != str(club.id):
                raise HTTPException(status_code=403, detail="Audit row belongs to a different org")
            existing = await db.execute(
                select(Season).where(
                    Season.organisation_id == club.id,
                    func.lower(Season.name) == (snap.get("name") or "").strip().lower(),
                )
            )
            if existing.scalar_one_or_none():
                raise HTTPException(status_code=409, detail="A season with this name already exists — nothing to restore.")
            db.add(Season(
                id=uuid.UUID(snap["id"]), organisation_id=club.id,
                grassroots_id=None, name=snap.get("name"), year=snap.get("year"),
            ))
        elif table == "grades":
            season_id = _to_uuid(snap.get("season_id"), "season") if snap.get("season_id") else None
            season = await db.get(Season, season_id) if season_id else None
            if not season or season.organisation_id != club.id:
                raise HTTPException(status_code=404, detail="The grade's season no longer exists")
            existing = await db.execute(
                select(Grade).where(
                    Grade.season_id == season_id,
                    func.lower(Grade.name) == (snap.get("name") or "").strip().lower(),
                )
            )
            if existing.scalar_one_or_none():
                raise HTTPException(status_code=409, detail="A grade with this name already exists in this season — nothing to restore.")
            db.add(Grade(
                id=uuid.UUID(snap["id"]), season_id=season_id, grassroots_id=None,
                name=snap.get("name"), category=snap.get("category") or suggest_category(snap.get("name") or ""),
                categories=snap.get("categories") or list(suggest_categories(snap.get("name") or "")),
                match_formats=snap.get("match_formats"),
            ))
        else:
            raise HTTPException(status_code=400, detail=f"Cannot undo delete on {table}")
    elif action == "update_details":
        # A match-details edit holds only the fields it changed, so undoing it puts only those back.
        # The scorecard is never read or touched: it was not part of the edit.
        if table != "manual_games" or not log.before_json:
            raise HTTPException(status_code=400, detail="No snapshot available for this entry")
        row = await db.get(ManualGame, _to_uuid(target_id, "manual game"))
        if not row or row.organisation_id != club.id:
            raise HTTPException(status_code=404, detail="Target row no longer exists")
        from datetime import date as _date
        for k, v in log.before_json.items():
            if k not in _DETAIL_FIELDS:
                continue
            if k == "played_at":
                v = _date.fromisoformat(v) if isinstance(v, str) and v else None
            elif k in {"season_id", "grade_id"}:
                v = uuid.UUID(v) if isinstance(v, str) and v else None
            setattr(row, k, v)
        row.updated_at = datetime.now(timezone.utc)
        bj = log.before_json
        if "captain_player_ids" in bj or "wicket_keeper_player_ids" in bj:
            await _set_roles(db, row.id, club.id,
                             captains=bj.get("captain_player_ids") if "captain_player_ids" in bj else None,
                             keepers=bj.get("wicket_keeper_player_ids") if "wicket_keeper_player_ids" in bj else None)
    elif action == "update":
        # Undo update → restore before snapshot
        if not log.before_json:
            raise HTTPException(status_code=400, detail="No snapshot available for this entry")
        snap = dict(log.before_json)
        if table == "manual_season_adjustments":
            row = await db.get(ManualSeasonAdjustment, int(target_id))
            if not row or row.organisation_id != club.id:
                raise HTTPException(status_code=404, detail="Target row no longer exists")
            undo_player_ids.add(row.player_id)
            for k, v in snap.items():
                if k in {"id", "created_at", "updated_at", "organisation_id", "player_id", "season_id", "grade_id"}:
                    continue
                setattr(row, k, v)
            row.updated_at = datetime.now(timezone.utc)
        elif table == "manual_career_adjustments":
            row = await db.get(ManualCareerAdjustment, int(target_id))
            if not row or row.organisation_id != club.id:
                raise HTTPException(status_code=404, detail="Target row no longer exists")
            undo_player_ids.add(row.player_id)
            for k, v in snap.items():
                if k in {"id", "created_at", "updated_at", "organisation_id", "player_id"}:
                    continue
                setattr(row, k, v)
            row.updated_at = datetime.now(timezone.utc)
        elif table == "manual_games":
            row = await db.get(ManualGame, _to_uuid(target_id, "manual game"))
            if not row or row.organisation_id != club.id:
                raise HTTPException(status_code=404, detail="Target row no longer exists")
            children = snap.pop("children", {}) or {}
            undo_player_ids |= await _game_children_player_ids(row.id)
            undo_player_ids |= set(_extract_player_ids(
                children.get("batting_innings", []) + children.get("bowling_spells", []) + children.get("fielding_stats", [])
            ))
            from datetime import date
            for k, v in snap.items():
                if k in {"id", "created_at", "updated_at", "organisation_id"}:
                    continue
                if k == "played_at" and isinstance(v, str):
                    try:
                        v = date.fromisoformat(v)
                    except Exception:
                        v = None
                if k in {"season_id", "grade_id"} and isinstance(v, str):
                    v = uuid.UUID(v)
                setattr(row, k, v)
            row.updated_at = datetime.now(timezone.utc)
            # Replace children with snapshot
            await db.execute(sa_delete(ManualBattingInnings).where(ManualBattingInnings.manual_game_id == row.id))
            await db.execute(sa_delete(ManualBowlingSpell).where(ManualBowlingSpell.manual_game_id == row.id))
            await db.execute(sa_delete(ManualFieldingStat).where(ManualFieldingStat.manual_game_id == row.id))
            # The innings figures, fall of wickets and partnerships too, but
            # ONLY a table the snapshot actually holds. An edit logged before
            # these were snapshotted carries none of the keys, and replacing
            # "nothing recorded" with nothing would delete a scorebook import's
            # fall of wickets that the edit never touched.
            for key, model, _cols in _EXTRA_GAME_CHILDREN:
                if key in children:
                    await db.execute(sa_delete(model).where(model.manual_game_id == row.id))
            _restore_extra_children(db, row.id, children)
            for r in children.get("batting_innings", []):
                rfields = {k: v for k, v in r.items() if k != "id"}
                rfields["manual_game_id"] = row.id
                if isinstance(rfields.get("player_id"), str):
                    rfields["player_id"] = uuid.UUID(rfields["player_id"])
                db.add(ManualBattingInnings(**rfields))
            for r in children.get("bowling_spells", []):
                rfields = {k: v for k, v in r.items() if k != "id"}
                rfields["manual_game_id"] = row.id
                if isinstance(rfields.get("player_id"), str):
                    rfields["player_id"] = uuid.UUID(rfields["player_id"])
                db.add(ManualBowlingSpell(**rfields))
            for r in children.get("fielding_stats", []):
                rfields = {k: v for k, v in r.items() if k != "id"}
                rfields["manual_game_id"] = row.id
                if isinstance(rfields.get("player_id"), str):
                    rfields["player_id"] = uuid.UUID(rfields["player_id"])
                db.add(ManualFieldingStat(**rfields))
        else:
            raise HTTPException(status_code=400, detail=f"Cannot undo update on {table}")
    else:
        raise HTTPException(status_code=400, detail=f"Unknown action: {action}")

    log.undone_at = datetime.now(timezone.utc)
    log.undone_by_user_id = current_user.id
    await db.commit()
    await _recompute_milestones(db, club.id, undo_player_ids)
    if table == "manual_games":
        # Any undo of a game can move a grand final (a flag set, a game back, a game gone), and a
        # club with no finals costs this one cheap check.
        await premierships.maybe_reconcile(club.id)
        from app.services import match_honours
        await match_honours.maybe_reconcile(club.id)
    return {"undone": True, **({"removed": removed_refs} if removed_refs else {})}


# ─── CSV bulk import: per-season aggregates ──────────────────────────────────


SEASON_CSV_COLUMNS = [
    "player_name", "season_name", "grade_name",
    "games_played",
    "batting_innings", "batting_runs", "batting_not_outs", "batting_balls",
    "batting_fours", "batting_sixes", "batting_fifties", "batting_hundreds",
    "batting_ducks", "batting_high_score", "batting_high_score_not_out",
    "bowling_innings", "bowling_overs", "bowling_balls", "bowling_maidens",
    "bowling_runs", "bowling_wickets", "bowling_wides", "bowling_no_balls",
    "bowling_five_wicket_innings", "bowling_best_wickets", "bowling_best_figures",
    "fielding_catches", "fielding_catches_wk", "fielding_run_outs", "fielding_stumpings",
    "notes",
]

INT_COLS_SEASON = {
    "games_played", "batting_innings", "batting_runs", "batting_not_outs", "batting_balls",
    "batting_fours", "batting_sixes", "batting_fifties", "batting_hundreds", "batting_ducks",
    "batting_high_score", "bowling_innings", "bowling_balls", "bowling_maidens",
    "bowling_runs", "bowling_wickets", "bowling_wides", "bowling_no_balls",
    "bowling_five_wicket_innings", "bowling_best_wickets",
    "fielding_catches", "fielding_catches_wk", "fielding_run_outs", "fielding_stumpings",
}
FLOAT_COLS_SEASON = {"bowling_overs"}
BOOL_COLS_SEASON = {"batting_high_score_not_out"}
NULLABLE_INT_COLS_SEASON = {"batting_high_score", "bowling_best_wickets"}


def _parse_int(v, *, nullable=False) -> Optional[int]:
    if v is None or v == "":
        return None if nullable else 0
    return int(float(str(v).strip()))


def _parse_float(v) -> float:
    if v is None or v == "":
        return 0.0
    return float(str(v).strip())


def _parse_bool(v) -> bool:
    if isinstance(v, bool):
        return v
    if v is None or v == "":
        return False
    return str(v).strip().lower() in {"1", "true", "yes", "y", "t"}


def _parse_flag(v) -> Optional[bool]:
    """A yes/no cell where blank means "the sheet did not say": None, never False.

    ``_parse_bool`` reads a blank as False, which is right for a column the sheet always fills.
    A column added later (the grand final) is often left blank on rows that predate it, and a
    re-import that overwrites a game must not read that as a decision to clear the flag.
    """
    if isinstance(v, bool):
        return v
    if v is None or str(v).strip() == "":
        return None
    return _parse_bool(v)


_BOWLING_FIGURES_RE = re.compile(r"^\s*(\d+)\s*[-/]\s*(\d+)\s*$")
_EXCEL_DATE_RE = re.compile(r"^\s*(\d+)[-/](Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\b", re.IGNORECASE)


def _wickets_of_figures(figures) -> Optional[int]:
    """The wickets in canonical figures ("4-13" gives 4), or None when there are none."""
    m = re.match(r"^(\d+)-\d+$", figures or "")
    return int(m.group(1)) if m else None


def _parse_bowling_figures(v) -> Optional[str]:
    """Normalize 'best bowling figures' input.

    Accepts '4-25' or '4/25'; returns canonical '{wkts}-{runs}'. Empty/None
    returns None. Anything else (including Excel's silent '1-Jul' coercion
    of '1-7') raises ValueError with a clear message so the import surfaces
    the bad row rather than poisoning the leaderboard SQL downstream.
    """
    if v is None:
        return None
    s = str(v).strip()
    if not s:
        return None
    m = _EXCEL_DATE_RE.match(s)
    if m:
        raise ValueError(
            f"'{s}' looks like Excel converted bowling figures into a date. "
            f"Re-enter as text (prefix with a single quote in Excel, e.g. '4-25) "
            f"or use the slash form like 4/25."
        )
    m = _BOWLING_FIGURES_RE.match(s)
    if not m:
        raise ValueError(
            f"Bowling figures must be in the form 'wkts-runs' (e.g. '4-25'), got '{s}'"
        )
    return f"{int(m.group(1))}-{int(m.group(2))}"


@router.get("/season-adjustments/template.csv", dependencies=[Depends(require_cap(MANAGE_MANUAL_ENTRIES))])
async def season_adjustments_template(
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(SEASON_CSV_COLUMNS)
    # One example row so the format is obvious
    w.writerow([
        "Smith, John", "Summer 2010/11", "1st Grade",
        10, 9, 250, 1, 180, 30, 5, 2, 0, 1, 75, "false",
        8, "40.0", 240, 4, 150, 12, 2, 0, 0, 4, "4-25",
        5, 0, 2, 0, "Source: club yearbook 2011",
    ])
    return StreamingResponse(
        io.BytesIO(buf.getvalue().encode("utf-8-sig")),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="season_adjustments_template.csv"'},
    )


def _build_player_lookup(players: list[Player]) -> dict[str, Player]:
    """Lower-cased name → Player, with simple ', ' variant matching."""
    out: dict[str, Player] = {}
    for p in players:
        name = (p.display_name_override or p.name or "").strip()
        if not name:
            continue
        out[name.lower()] = p
        # "Smith, John" ↔ "John Smith" — both find the same player
        if "," in name:
            last, first = [x.strip() for x in name.split(",", 1)]
            out[f"{first} {last}".lower()] = p
        else:
            parts = name.split()
            if len(parts) >= 2:
                out[f"{parts[-1]}, {' '.join(parts[:-1])}".lower()] = p
    return out


def _build_season_lookup(seasons: list[Season]) -> dict[str, Season]:
    return {(s.name or "").strip().lower(): s for s in seasons}


def _build_grade_lookup(grades: list[Grade]) -> dict[tuple[uuid.UUID, str], Grade]:
    """(season_id, grade-name-lowercased) → Grade, including display overrides."""
    out: dict[tuple[uuid.UUID, str], Grade] = {}
    for g in grades:
        if g.name:
            out[(g.season_id, g.name.strip().lower())] = g
        if g.display_name_override:
            out[(g.season_id, g.display_name_override.strip().lower())] = g
    return out


@router.post("/season-adjustments/import")
async def import_season_adjustments(
    file: UploadFile = File(...),
    current_user: User = Depends(require_cap(MANAGE_MANUAL_ENTRIES)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    content = (await file.read()).decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(content))
    if not reader.fieldnames:
        raise HTTPException(status_code=422, detail="CSV is empty or missing a header row")

    # Pre-fetch lookups so we don't re-query per row
    players = (await db.execute(select(Player).where(Player.organisation_id == club.id))).scalars().all()
    seasons = (await db.execute(select(Season).where(Season.organisation_id == club.id))).scalars().all()
    grades = (await db.execute(
        select(Grade).join(Season, Season.id == Grade.season_id).where(Season.organisation_id == club.id)
    )).scalars().all()
    player_lookup = _build_player_lookup(players)
    season_lookup = _build_season_lookup(seasons)
    grade_lookup = _build_grade_lookup(grades)

    errors: list[dict] = []
    created_ids: list[int] = []
    updated_ids: list[int] = []
    affected_player_ids: set = set()

    for row_num, raw in enumerate(reader, start=2):  # row 1 = header
        try:
            pname = (raw.get("player_name") or "").strip()
            sname = (raw.get("season_name") or "").strip()
            gname = (raw.get("grade_name") or "").strip()
            if not pname or not sname:
                raise ValueError("player_name and season_name are required")

            player = player_lookup.get(pname.lower())
            if not player:
                raise ValueError(f"Player not found: '{pname}'")
            season = season_lookup.get(sname.lower())
            if not season:
                raise ValueError(f"Season not found: '{sname}'")
            grade = None
            if gname:
                grade = grade_lookup.get((season.id, gname.lower()))
                if not grade:
                    raise ValueError(f"Grade '{gname}' not found in season '{sname}'")

            fields: dict = {}
            for col in SEASON_CSV_COLUMNS:
                if col in ("player_name", "season_name", "grade_name"):
                    continue
                val = raw.get(col)
                if col in INT_COLS_SEASON:
                    fields[col] = _parse_int(val, nullable=(col in NULLABLE_INT_COLS_SEASON))
                elif col in FLOAT_COLS_SEASON:
                    fields[col] = _parse_float(val)
                elif col in BOOL_COLS_SEASON:
                    fields[col] = _parse_bool(val)
                elif col == "bowling_best_figures":
                    fields[col] = _parse_bowling_figures(val)
                else:  # text fields: notes
                    fields[col] = (val or "").strip() or None

            # Figures carry the wickets (see _AggregateFields), so a sheet that gives only "4-13"
            # does not leave the profile printing "N wickets".
            _w = _wickets_of_figures(fields.get("bowling_best_figures"))
            if _w is not None:
                fields["bowling_best_wickets"] = _w

            # Upsert on the UNIQUE (player_id, season_id, grade_id) constraint
            existing_q = await db.execute(
                select(ManualSeasonAdjustment).where(
                    ManualSeasonAdjustment.player_id == player.id,
                    ManualSeasonAdjustment.season_id == season.id,
                    ManualSeasonAdjustment.grade_id.is_(None) if grade is None else ManualSeasonAdjustment.grade_id == grade.id,
                )
            )
            existing = existing_q.scalar_one_or_none()
            if existing:
                for k, v in fields.items():
                    setattr(existing, k, v)
                existing.updated_at = datetime.now(timezone.utc)
                updated_ids.append(existing.id)
            else:
                row = ManualSeasonAdjustment(
                    organisation_id=club.id,
                    player_id=player.id,
                    season_id=season.id,
                    grade_id=grade.id if grade else None,
                    created_by_user_id=current_user.id,
                    **fields,
                )
                db.add(row)
                await db.flush()
                created_ids.append(row.id)
            affected_player_ids.add(player.id)
        except Exception as e:
            errors.append({"row": row_num, "error": str(e), "data": raw})

    summary = {
        "created": len(created_ids),
        "updated": len(updated_ids),
        "errors": len(errors),
        "errors_detail": errors[:50],  # first 50 errors only — protect against thousands
    }
    if created_ids or updated_ids:
        await _log_edit(
            db,
            org_id=club.id,
            user_id=current_user.id,
            action="import",
            target_table="manual_season_adjustments",
            target_id=f"bulk:{len(created_ids)}created+{len(updated_ids)}updated",
            summary=f"CSV import — season adjustments: {len(created_ids)} created, {len(updated_ids)} updated, {len(errors)} errors",
            before=None,
            after={"created_ids": created_ids, "updated_ids": updated_ids, "errors": errors[:20]},
        )
        await db.commit()
        await _recompute_milestones(db, club.id, affected_player_ids)
    return summary


# ─── CSV bulk import: per-game scorecards ────────────────────────────────────


GAME_CSV_COLUMNS = [
    "game_key", "played_at", "opposition", "venue", "season_name", "grade_name",
    "is_final", "is_grand_final", "match_format", "home_team", "away_team", "winning_team", "result",
    "player_name", "innings_number", "batting_position",
    "batting_runs", "batting_balls", "batting_fours", "batting_sixes",
    "batting_not_out", "did_not_bat", "dismissal_type", "batting_caught_behind",
    "bowling_overs", "bowling_maidens", "bowling_runs", "bowling_wickets",
    "bowling_wides", "bowling_no_balls", "bowling_order",
    "fielding_catches", "fielding_catches_wk", "fielding_run_outs", "fielding_stumpings",
    # Who captained and who kept wicket: yes on that player's row. Optional, and a sheet without
    # them imports exactly as before. Blank means "the sheet did not say".
    "is_captain", "is_wicketkeeper",
    # Everything below is optional, and a sheet without it imports exactly as
    # before. They carry what a club's own scorebook holds beyond its players'
    # figures: the opposition's innings, each innings' own total and extras,
    # and the fall of wickets the partnerships are worked out from.
    #
    # opp_innings_number names the OPPOSITION's innings in the same leg as
    # this row's innings_number. Our bowling on the row is filed under it,
    # since that is the innings our bowlers bowled in; without it the bowling
    # shares our batting innings and the match page draws our own bowlers as
    # the attack against our own batters.
    "opp_innings_number", "batting_order_known",
    "innings_total", "innings_wickets", "innings_overs",
    "innings_byes", "innings_leg_byes", "innings_wides", "innings_no_balls", "innings_penalty",
    # A single sundries figure, for a book that never broke them down — the
    # "Or total" box on the hand-entry form. Itemised figures win when both
    # are given, the rule games.py's _merge_manual_innings already applies.
    "innings_extras",
    "opp_total", "opp_wickets", "opp_overs",
    "opp_byes", "opp_leg_byes", "opp_wides", "opp_no_balls", "opp_penalty",
    "opp_extras",
    # On a batter's row: the wicket they fell at and the score when they did.
    "fow_wicket", "fow_score",
]

# The per-innings figures a sheet can carry, as (column suffix, ManualInnings
# field). Read with an `innings_` prefix for our innings and `opp_` for theirs.
_INNINGS_META_FIELDS = (
    ("total", "total_runs"), ("wickets", "total_wickets"), ("overs", "overs"),
    ("byes", "byes"), ("leg_byes", "leg_byes"), ("wides", "wides"),
    ("no_balls", "no_balls"), ("penalty", "penalty"), ("extras", "extras_total"),
)


def _row_innings_meta(raw: dict, prefix: str) -> dict:
    """The innings figures one row carries under `prefix`, blanks left out."""
    out = {}
    for suffix, field in _INNINGS_META_FIELDS:
        v = (raw.get(prefix + suffix) or "").strip()
        if not v:
            continue
        out[field] = _parse_float(v) if field == "overs" else _parse_int(v)
    return out


def _note_innings(meta: dict, number: int, side: str, figures: dict) -> None:
    """Record that innings `number` was batted by `side`, filling in whichever
    of its figures this row carries. The first value seen for a figure wins,
    so a sheet repeating the innings total on every row of it is fine.

    Refuses one innings number claimed by both sides: that is a sheet whose
    opp_innings_number collides with one of our own innings, and filing both
    under one number would put their total on our card.
    """
    entry = meta.setdefault(number, {"batting_side": side})
    if entry["batting_side"] != side:
        raise ValueError(
            f"innings {number} is given as both our innings and the opposition's")
    for field, value in figures.items():
        entry.setdefault(field, value)


# NOTE: the GET /games/template.csv route that serves this template is declared
# ABOVE GET /games/{game_id} on purpose (see the comment there). It reads
# GAME_CSV_COLUMNS above at call time. Do not re-add it here, or the two
# registrations will fight and the shadowed one wins.


def _has_any_value(*vals) -> bool:
    return any(v not in (None, "", "0", 0) for v in vals)


# ─── the shared per-game writer ──────────────────────────────────────────────
#
# One writer, two callers: the wizard's commit step and the strict single-shot
# endpoint below it. Two copies is how the two start disagreeing about what a
# scorecard row means.


# The child tables of a manual game beyond its batting, bowling and fielding,
# as (snapshot key, model, uuid columns). A snapshot that left them out would
# restore a match with no innings totals, fall of wickets or partnerships.
_EXTRA_GAME_CHILDREN = (
    ("innings", ManualInnings, ()),
    ("fall_of_wickets", ManualFallOfWicket, ("player_id",)),
    ("partnerships", ManualPartnership, ("batter1_id", "batter2_id")),
    # Captain and wicket keeper (migration 377): an undo, a delete and an overwrite import restore them.
    ("roles", ManualGameRole, ("player_id",)),
)


async def _extra_children_snapshot(db: AsyncSession, gid: uuid.UUID) -> dict:
    out = {}
    for key, model, _ in _EXTRA_GAME_CHILDREN:
        rows = (await db.execute(select(model).where(model.manual_game_id == gid))).scalars().all()
        out[key] = [_row_to_dict(r) for r in rows]
    return out


async def _snapshot_manual_game(db: AsyncSession, gid: uuid.UUID, org_id: uuid.UUID):
    """The row + children of a manual game, in the shape undo restores from.

    Byte-for-byte what delete_manual_game's `before` snapshot holds, so the
    same `_restore_manual_game` puts an overwritten game back.
    """
    game = await db.get(ManualGame, gid)
    if not game or game.organisation_id != org_id:
        return None
    snap = _row_to_dict(game)
    bat = (await db.execute(select(ManualBattingInnings).where(
        ManualBattingInnings.manual_game_id == gid))).scalars().all()
    bowl = (await db.execute(select(ManualBowlingSpell).where(
        ManualBowlingSpell.manual_game_id == gid))).scalars().all()
    fld = (await db.execute(select(ManualFieldingStat).where(
        ManualFieldingStat.manual_game_id == gid))).scalars().all()
    snap["children"] = {
        "batting_innings": [_row_to_dict(r) for r in bat],
        "bowling_spells": [_row_to_dict(r) for r in bowl],
        "fielding_stats": [_row_to_dict(r) for r in fld],
        **(await _extra_children_snapshot(db, gid)),
    }
    return snap


def _add_scorebook_innings(db: AsyncSession, game_id: uuid.UUID, innings_meta: dict,
                           batters_by_innings: dict, fow_by_innings: dict) -> None:
    """Write an imported match's innings figures, fall of wickets and stands.

    Nothing is written for a sheet that carried none of the optional columns,
    so an import of an older sheet is byte-for-byte what it was.

    Partnerships come from `scorebook_innings.derive_partnerships`, which
    returns None for an innings whose figures do not reconcile. Such an innings
    keeps its fall of wickets, which is true on its own, and gets no stands
    rather than stands credited to the wrong pair.
    """
    for number, entry in sorted(innings_meta.items()):
        figures = {k: v for k, v in entry.items() if k != "batting_side"}
        db.add(ManualInnings(manual_game_id=game_id, innings_number=number,
                             batting_side=entry["batting_side"], **figures))

    for number, falls in fow_by_innings.items():
        for f in sorted(falls, key=lambda f: f["wicket"]):
            db.add(ManualFallOfWicket(
                manual_game_id=game_id, innings_number=number,
                wicket_number=f["wicket"], score_at_fall=f["score"],
                player_id=f["player_id"], batter_name=f["name"],
            ))
        meta = innings_meta.get(number) or {}
        stands = scorebook_innings.derive_partnerships(
            batters_by_innings.get(number, []), falls,
            innings_total=meta.get("total_runs"),
            innings_wickets=meta.get("total_wickets"),
        )
        for st in stands or []:
            db.add(ManualPartnership(
                manual_game_id=game_id, innings_number=number,
                wicket_number=st["wicket"], runs=st["runs"], balls=None,
                batter1_id=st["batter1"]["player_id"], batter2_id=st["batter2"]["player_id"],
                batter1_name=st["batter1"]["name"], batter2_name=st["batter2"]["name"],
                batter1_runs=None, batter2_runs=None, is_club_innings=True,
            ))


async def _write_games(
    db: AsyncSession,
    *,
    club: Organisation,
    user_id: uuid.UUID,
    by_game: dict,
    season_for: callable,
    grade_for: callable,
    player_for: callable,
    existing_by_game: Optional[dict] = None,
    overwrite: bool = False,
) -> dict:
    """Write every grouped game, returning what was created / overwritten / ignored.

    The three resolvers are what separate the two callers: the strict endpoint
    hands back None for anything the club does not already hold, so the row is
    refused; the wizard hands back the season, grade and player it has just
    created on the admin's say-so.

    `existing_by_game` maps a game_key to the match already in BetterCricket it
    duplicates ({id, source}); a key that is absent is genuinely new. When it is
    a duplicate:
      * 'skip' mode (overwrite=False) discards it — nothing is written;
      * 'overwrite' mode replaces an existing MANUAL match (snapshot for undo,
        delete, then write the sheet's version) but still discards a SYNCED one,
        because a CSV import writes manual_games and cannot delete a Cricket
        Australia game (a different table the sync owns) — and writing it beside
        the synced one double-counts.
    A caller that passes neither argument gets the old behaviour: every game is
    written, nothing is deduplicated (the strict single-shot endpoint).

    Each game is written inside its OWN SAVEPOINT. A game rolls back whole when
    one of its rows fails — a scorecard missing a batter is worse than one that
    never arrived — and the savepoint is what lets the games either side of it
    survive. Deleting the children by hand instead cannot: a constraint the
    flush trips leaves the whole session needing a rollback, which would take
    every game already written down with it. The overwrite delete lives INSIDE
    that savepoint too, so a failed rewrite rolls the delete back and the
    existing game is never lost to a replacement that did not land.
    """
    existing_by_game = existing_by_game or {}
    created_game_ids: list[str] = []
    overwritten_snapshots: list[dict] = []
    errors: list[dict] = []
    affected_player_ids: set = set()
    superseded_ids: list[str] = []
    authoritative_season_ids: set = set()
    ignored = 0
    ignored_synced = 0
    winners_corrected: list[dict] = []
    grand_finals = 0
    captains_named = keepers_named = 0

    for game_key, group in by_game.items():
        dup = existing_by_game.get(game_key)
        if dup and not overwrite:
            # skip mode discards every duplicate, manual or synced, so the same
            # match is never counted from two sources.
            ignored += 1
            if dup["source"] != "manual":
                ignored_synced += 1
            continue

        # A synced game the club has already paired to a card of its OWN, where Card review chose
        # Cricket Australia's scorecard so the synced game is the one showing (Payneham Dec 2026:
        # two Under 16 games a person had switched to the CA card). The pair is one-to-one
        # (uq_manual_games_superseded_by_game), so a second card cannot be paired to it: the insert
        # failed on the index and the whole import read "every game had a row that failed". The
        # sheet is the club's newer decision about that match, so it REPLACES that card, exactly as
        # an overwrite replaces any other manual match (snapshot for undo, nothing the card held is
        # lost without a record), and inherits the pair, now preferring the import. A card of
        # ANOTHER club on a shared fixture is never ours to replace.
        replaced_paired_card = False
        if dup and overwrite and dup["source"] != "manual":
            held = (await db.execute(_t(
                "SELECT id::text AS id, organisation_id::text AS org FROM manual_games "
                "WHERE superseded_by_game_id = :g"), {"g": dup["id"]})).mappings().first()
            if held and held["org"] == str(club.id):
                dup = {**dup, "id": held["id"], "source": "manual", "paired_to": dup["id"],
                       "pair_prefers_import": True, "pairing_locked": True}
                replaced_paired_card = True
            elif held:
                errors.append({"row": group[0][0], "data": group[0][1],
                               "error": f"Game '{game_key}': this match is already paired to another "
                                        "club's scorecard, so this import cannot take its place."})
                continue

        # In overwrite mode: a MANUAL duplicate is replaced in place (snapshot +
        # delete + rewrite); a SYNCED (Cricket Australia) duplicate is SUPERSEDED
        # — the imported match becomes the record for it, the synced game steps
        # aside on read, and the pairing is LOCKED so a future sync never flips
        # it back. Neither the synced game nor its data is deleted.
        overwrite_manual = bool(dup) and dup["source"] == "manual"
        supersede_synced = bool(dup) and dup["source"] != "manual"

        first_row_num, first = group[0]
        settled = None
        game_player_ids: set = set()
        # Who the sheet says captained and kept wicket in this match (a flag on any of a player's rows).
        game_captains: set = set()
        game_keepers: set = set()
        game_id = None
        snapshot = None
        try:
            async with db.begin_nested():
                if overwrite_manual:  # snapshot, then delete the existing manual match
                    snapshot = await _snapshot_manual_game(
                        db, uuid.UUID(dup["id"]), club.id)
                    await db.execute(sa_delete(ManualGame).where(
                        ManualGame.id == uuid.UUID(dup["id"]),
                        ManualGame.organisation_id == club.id))
                sname = (first.get("season_name") or "").strip()
                if not sname:
                    raise ValueError("season_name is required (on the first row for this game_key)")
                season = season_for(sname)
                if not season:
                    raise ValueError(f"Season not found: '{sname}'")
                gname = (first.get("grade_name") or "").strip()
                grade = None
                if gname:
                    grade = grade_for(season, gname)
                    if grade is _NO_GRADE:
                        grade = None     # the admin confirmed this label is no grade
                    elif not grade:
                        raise ValueError(f"Grade '{gname}' not found in season '{sname}'")
                played_at = None
                if first.get("played_at"):
                    try:
                        played_at = date_cls.fromisoformat(first["played_at"].strip())
                    except Exception:
                        raise ValueError(f"Invalid played_at date: {first['played_at']!r}")

                # The grand-final column: a blank cell is "the sheet did not say", so a match this
                # import replaces keeps the flag it had; only an explicit yes or no is a decision.
                grand_final = _parse_flag(first.get("is_grand_final"))
                if grand_final is None:
                    grand_final = bool((snapshot or {}).get("is_grand_final"))
                game = ManualGame(
                    organisation_id=club.id,
                    season_id=season.id,
                    grade_id=grade.id if grade else None,
                    played_at=played_at,
                    home_team=(first.get("home_team") or "").strip() or None,
                    away_team=(first.get("away_team") or "").strip() or None,
                    opposition=(first.get("opposition") or "").strip() or None,
                    venue=(first.get("venue") or "").strip() or None,
                    result=(first.get("result") or "").strip() or None,
                    winning_team=(first.get("winning_team") or "").strip() or None,
                    is_final=_parse_bool(first.get("is_final")) or grand_final,
                    is_grand_final=grand_final,
                    match_format=(first.get("match_format") or "").strip() or None,
                    notes=None,
                    created_by_user_id=user_id,
                )
                if supersede_synced:
                    # The imported match IS the synced game, and is the record
                    # for it. pair_prefers_import makes the effective views show
                    # this one and hide the synced copy; pairing_locked keeps the
                    # automatic matcher's hands off it for good.
                    game.superseded_by_game_id = uuid.UUID(dup["id"])
                    game.pair_prefers_import = True
                    game.pairing_locked = True
                elif overwrite_manual and dup.get("paired_to"):
                    # The manual match being replaced was itself the stand-in
                    # for a synced game (an earlier overwrite import, or a
                    # CricketStatz pairing). The replacement inherits the pair
                    # exactly as it was — dropping it would bring the synced
                    # copy back beside the sheet's version and count the match
                    # twice, which a re-import of the same file must never do.
                    game.superseded_by_game_id = uuid.UUID(dup["paired_to"])
                    game.pair_prefers_import = bool(dup.get("pair_prefers_import"))
                    game.pairing_locked = bool(dup.get("pairing_locked"))
                db.add(game)
                await db.flush()
                game_id = str(game.id)

                # Fielding is ONE row per player per MATCH, not per innings —
                # which is what `uq_manual_fielding_game_player` says — so a
                # player who took a catch in each innings of a two-day match is
                # accumulated here and written once. Batting and bowling really
                # are per innings and are written as they come.
                fielding: dict = {}
                # innings_number -> {batting_side, figures}; empty for a sheet
                # that carries none of the optional innings columns, in which
                # case no manual_innings row is written and the game reads as
                # it always has.
                innings_meta: dict = {}
                # innings_number -> our batters and the wickets they fell at,
                # for the fall of wickets and the partnerships.
                batters_by_innings: dict = {}
                fow_by_innings: dict = {}
                pending_spells: list = []

                order_known = (first.get("batting_order_known") or "").strip()
                if order_known:
                    game.innings_order_known = _parse_bool(order_known)

                for row_num, raw in group:
                    # Innings figures are read BEFORE the player check: a match
                    # nobody was named for still has an opposition total.
                    innings_number = _parse_int(raw.get("innings_number")) or 1
                    opp_innings = _parse_int(raw.get("opp_innings_number"), nullable=True)
                    ours = _row_innings_meta(raw, "innings_")
                    theirs = _row_innings_meta(raw, "opp_")
                    if opp_innings is not None or ours or theirs:
                        _note_innings(innings_meta, innings_number, "us", ours)
                        if opp_innings is not None:
                            _note_innings(innings_meta, opp_innings, "opposition", theirs)
                        elif theirs:
                            raise ValueError(
                                f"row {row_num}: opposition figures need opp_innings_number")

                    pname = (raw.get("player_name") or "").strip()
                    if not pname:
                        continue  # blank player rows are silently ignored
                    player = player_for(pname)
                    if player is _SKIP_PLAYER:
                        continue  # the admin said to leave this name out
                    if not player:
                        raise ValueError(f"row {row_num}: player not found: '{pname}'")
                    bruns = raw.get("batting_runs")
                    bballs = raw.get("batting_balls")
                    if _has_any_value(bruns, bballs, raw.get("dismissal_type"),
                                      raw.get("did_not_bat"), raw.get("batting_not_out")):
                        db.add(ManualBattingInnings(
                            manual_game_id=game.id,
                            player_id=player.id,
                            innings_number=innings_number,
                            batting_position=_parse_int(raw.get("batting_position"), nullable=True),
                            runs=_parse_int(bruns),
                            balls=_parse_int(bballs, nullable=True),
                            fours=_parse_int(raw.get("batting_fours")),
                            sixes=_parse_int(raw.get("batting_sixes")),
                            dismissal_type=(raw.get("dismissal_type") or "").strip() or None,
                            # Blank stays NULL — "the sheet does not say" is a
                            # different answer from "not the keeper", and only
                            # NULL reads as a plain catch downstream.
                            caught_behind=(_parse_bool(raw["batting_caught_behind"])
                                           if (raw.get("batting_caught_behind") or "").strip()
                                           else None),
                            # Same rule as ManualBattingIn: a spreadsheet naming a
                            # retired-not-out or retired-hurt dismissal is naming a
                            # not out, whether or not the sheet has that column.
                            not_out=(_parse_bool(raw.get("batting_not_out"))
                                     or dismissal.is_not_out(dismissal_type=raw.get("dismissal_type"))),
                            did_not_bat=_parse_bool(raw.get("did_not_bat")),
                        ))
                        if not _parse_bool(raw.get("did_not_bat")):
                            batters_by_innings.setdefault(innings_number, []).append({
                                "position": _parse_int(raw.get("batting_position"), nullable=True),
                                "player_id": player.id, "name": pname,
                            })

                    fow_wicket = _parse_int(raw.get("fow_wicket"), nullable=True)
                    if fow_wicket is not None:
                        fow_by_innings.setdefault(innings_number, []).append({
                            "wicket": fow_wicket,
                            "score": _parse_int(raw.get("fow_score"), nullable=True),
                            "position": _parse_int(raw.get("batting_position"), nullable=True),
                            "player_id": player.id, "name": pname,
                        })

                    bovers = raw.get("bowling_overs")
                    bwkts = raw.get("bowling_wickets")
                    bownruns = raw.get("bowling_runs")
                    if _has_any_value(bovers, bwkts, bownruns):
                        # Held back and written once the whole match is read,
                        # in bowling_order: the match page lists an innings'
                        # bowlers in the order their spells were written, and
                        # a sheet's rows follow the batting order.
                        pending_spells.append((
                            _parse_int(raw.get("bowling_order"), nullable=True),
                            len(pending_spells),
                            ManualBowlingSpell(
                                manual_game_id=game.id,
                                player_id=player.id,
                                # Our bowlers bowled in the OPPOSITION's innings.
                                # A sheet that does not say which one keeps the old
                                # behaviour of sharing our batting innings.
                                innings_number=opp_innings if opp_innings is not None else innings_number,
                                overs=_parse_float(bovers) if bovers not in (None, "") else None,
                                maidens=_parse_int(raw.get("bowling_maidens")),
                                runs=_parse_int(bownruns),
                                wickets=_parse_int(bwkts),
                                wides=_parse_int(raw.get("bowling_wides")),
                                no_balls=_parse_int(raw.get("bowling_no_balls")),
                            ),
                        ))

                    fcatch = raw.get("fielding_catches")
                    fro = raw.get("fielding_run_outs")
                    fstump = raw.get("fielding_stumpings")
                    fwk = raw.get("fielding_catches_wk")
                    if _has_any_value(fcatch, fro, fstump, fwk):
                        agg = fielding.setdefault(player.id, {
                            "catches": 0, "catches_wk": 0, "run_outs": 0, "stumpings": 0})
                        agg["catches"] += _parse_int(fcatch) or 0
                        agg["catches_wk"] += _parse_int(fwk) or 0
                        agg["run_outs"] += _parse_int(fro) or 0
                        agg["stumpings"] += _parse_int(fstump) or 0
                    game_player_ids.add(player.id)
                    if _parse_bool(raw.get("is_captain")):
                        game_captains.add(player.id)
                    if _parse_bool(raw.get("is_wicketkeeper")):
                        game_keepers.add(player.id)

                # A sheet naming no bowling_order keeps its own row order;
                # where some rows name one, they come first, in that order.
                pending_spells.sort(key=lambda t: (t[0] is None, t[0] or 0, t[1]))
                for _order, _idx, spell in pending_spells:
                    db.add(spell)
                for pid, agg in fielding.items():
                    db.add(ManualFieldingStat(manual_game_id=game.id, player_id=pid, **agg))
                _add_scorebook_innings(db, game.id, innings_meta,
                                       batters_by_innings, fow_by_innings)
                # Captain and wicket keeper. A match this import replaces keeps the roles it had when
                # the sheet names none (a blank is "not said", never "no captain"), for the players
                # still on the card.
                if not game_captains and not game_keepers and snapshot is not None:
                    on_card = {str(pid) for pid in game_player_ids}
                    for r in ((snapshot.get("children") or {}).get("roles") or []):
                        if str(r.get("player_id")) in on_card:
                            if r.get("is_captain"):
                                game_captains.add(uuid.UUID(str(r["player_id"])))
                            if r.get("is_wicket_keeper"):
                                game_keepers.add(uuid.UUID(str(r["player_id"])))
                for pid in dict.fromkeys(list(game_captains) + list(game_keepers)):
                    db.add(ManualGameRole(manual_game_id=game.id, player_id=pid,
                                          is_captain=pid in game_captains,
                                          is_wicket_keeper=pid in game_keepers))
                await db.flush()
                # A sheet whose winner contradicts both its own result line and
                # its own scores is corrected to what those two agree on, and
                # the import says so (services/manual_result).
                settled = await manual_result.settle_manual_game(db, game, club)
                if settled:
                    await db.flush()
        except Exception as e:
            errors.append({"row": first_row_num, "error": f"Game '{game_key}': {e}", "data": first})
            continue

        created_game_ids.append(game_id)
        affected_player_ids |= game_player_ids
        if grand_final or (snapshot or {}).get("is_grand_final"):
            grand_finals += 1
        captains_named += 1 if game_captains else 0
        keepers_named += 1 if game_keepers else 0
        if settled:
            winners_corrected.append(settled)
        if snapshot is not None:
            # The savepoint held, so the old game really is gone — record its
            # snapshot for undo, and count the players it took down so their
            # career totals are recomputed alongside the new game's.
            overwritten_snapshots.append(snapshot)
            ch = snapshot.get("children") or {}
            affected_player_ids |= set(_extract_player_ids(
                ch.get("batting_innings", []) + ch.get("bowling_spells", [])
                + ch.get("fielding_stats", [])))
        if supersede_synced:
            # The synced game this stood in for; its season is one the club is
            # re-sourcing, so the caller marks it import-authoritative and the
            # season totals count the import instead of CA's own summary.
            superseded_ids.append(game_id)
            authoritative_season_ids.add(season.id)
        elif replaced_paired_card:
            # The chosen card's `review_choice` is what kept this season counted match by match; the
            # replacement has none, so the season is marked import-authoritative instead. Not added
            # to `superseded_ids`: the game is already counted once, as an overwrite.
            authoritative_season_ids.add(season.id)

    return {
        "created": created_game_ids,
        "overwritten": overwritten_snapshots,
        "superseded": superseded_ids,
        "authoritative_season_ids": authoritative_season_ids,
        "ignored": ignored,
        "ignored_synced": ignored_synced,
        "errors": errors,
        "player_ids": affected_player_ids,
        "winners_corrected": winners_corrected,
        # Games written that are, or replaced, a marked grand final: the callers bring the club's
        # automatic premierships in line once they have committed.
        "grand_finals": grand_finals,
        # Matches written with a captain and with a wicket keeper named.
        "captains_named": captains_named,
        "keepers_named": keepers_named,
    }


# Sentinels the resolvers hand back for an answer the admin actually gave, as
# opposed to one we could not find. "Leave this person out" and "that label is
# not a grade" are decisions, and neither must take the whole match down the
# way a genuinely unresolvable name does.
_SKIP_PLAYER = object()
_NO_GRADE = object()


def _group_by_game(rows: list[dict]) -> tuple[dict, list[dict]]:
    by_game: dict[str, list[tuple[int, dict]]] = {}
    errors: list[dict] = []
    for row_num, raw in enumerate(rows, start=2):  # row 1 = header
        gk = (raw.get("game_key") or "").strip()
        if not gk:
            errors.append({"row": row_num, "error": "Missing game_key", "data": raw})
            continue
        by_game.setdefault(gk, []).append((row_num, raw))
    return by_game, errors


@router.post("/games/import")
async def import_manual_games(
    file: UploadFile = File(...),
    current_user: User = Depends(require_cap(MANAGE_MANUAL_ENTRIES)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Strict single-shot import: every season, grade and player must exist.

    Kept for a caller that has already lined its reference data up and wants
    one request. The wizard below is the one with a review step, and is what
    the screen uses.
    """
    content = (await file.read()).decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(content))
    if not reader.fieldnames:
        raise HTTPException(status_code=422, detail="CSV is empty or missing a header row")

    players = (await db.execute(select(Player).where(Player.organisation_id == club.id))).scalars().all()
    seasons = (await db.execute(select(Season).where(Season.organisation_id == club.id))).scalars().all()
    grades = (await db.execute(
        select(Grade).join(Season, Season.id == Grade.season_id).where(Season.organisation_id == club.id)
    )).scalars().all()
    player_lookup = _build_player_lookup(players)
    season_lookup = _build_season_lookup(seasons)
    grade_lookup = _build_grade_lookup(grades)

    by_game, errors = _group_by_game(list(reader))
    written = await _write_games(
        db, club=club, user_id=current_user.id, by_game=by_game,
        season_for=lambda nm: season_lookup.get(nm.lower()),
        grade_for=lambda season, nm: grade_lookup.get((season.id, nm.lower())),
        player_for=lambda nm: player_lookup.get(nm.lower()),
    )
    created_game_ids = written["created"]
    affected_player_ids = written["player_ids"]
    errors += written["errors"]

    summary = {
        "games_created": len(created_game_ids),
        "errors": len(errors),
        "errors_detail": errors[:50],
    }
    if created_game_ids:
        await _log_edit(
            db,
            org_id=club.id,
            user_id=current_user.id,
            action="import",
            target_table="manual_games",
            target_id=f"bulk:{len(created_game_ids)}games",
            summary=f"CSV import — manual games: {len(created_game_ids)} games created, {len(errors)} row errors",
            before=None,
            after={"created_game_ids": created_game_ids, "errors": errors[:20]},
        )
        await db.commit()
        await _recompute_milestones(db, club.id, affected_player_ids)
        if written.get("grand_finals"):
            await premierships.maybe_reconcile(club.id)
    return summary


# ─── the same import, with a review step ─────────────────────────────────────
#
# The strict endpoint above refuses a row naming a season, grade or player the
# club does not hold, which for a club importing a whole history means every
# row. This is the same import with the historical-stats wizard's own shape:
# preview -> resolve -> commit -> undo, the admin confirming what gets created
# before anything is written.
#
# Players are the reason this is a review step rather than a switch. Seasons
# and grades match on an exact name or they do not, so creating one is safe.
# A person is not: this codebase already carries the scars of a name matcher
# putting a father and son on one record, so an unmatched name is proposed,
# never auto-created.


class GameResolveRequest(BaseModel):
    filename: Optional[str] = None
    # EITHER the rows themselves, OR a token naming the sheet /preview staged.
    #
    # `rows` is what this endpoint has always taken and still works untouched —
    # a small sheet, or any caller posting rows directly, is byte-for-byte
    # unaffected. The token is an alternative, never a requirement.
    #
    # It exists because the rows were the binding limit on a big import, and
    # not through the upload: the browser held the parsed sheet and posted
    # every row back on BOTH later steps, and `resolve` fires again on every
    # override change. Measured on a 33 MB, 182,154-row sheet, those rows as a
    # JSON body are 145.6 MB — all 33 column names repeat on every row — so a
    # club's whole history went up the wire once per player matched. The
    # server-side work was never the problem (`_resolve_games` over that sheet
    # is 1.9s); the upload was.
    token: Optional[str] = None
    rows: list[dict] = Field(default_factory=list)
    # raw sheet label -> an id/name, or one of the '__…__' choices below
    player_overrides: dict = Field(default_factory=dict)   # player id | '__new__' | '__skip__'
    season_overrides: dict = Field(default_factory=dict)   # season id | '__new__'
    grade_overrides: dict = Field(default_factory=dict)    # grade name | '__new__' | '__none__'
    # What to do with a sheet match that already exists in BetterCricket — the
    # choice the CricketStatz importer makes for a synced season, made here per
    # match. 'skip' (the default, the safe direction) discards the duplicate and
    # imports only what is genuinely new; 'overwrite' replaces the existing
    # manual match with the sheet's version, keeping a snapshot so undo restores
    # it. A match that is the club's synced Cricket Australia game is left alone
    # either way — see `_write_games`.
    duplicate_mode: str = "skip"                            # 'skip' | 'overwrite'


# A whole club history is a big sheet: the archive that prompted this is 97
# seasons and 184,661 rows at about 24 MB. nginx has its own cap and BOTH have
# to move or raising this one is invisible — see the `location
# /api/club-admin/manual-entries/games/import/preview` block in nginx.conf,
# which carries the matching limit.
_MAX_GAME_UPLOAD_BYTES = 64 * 1024 * 1024

# The old upload cap, kept as the line under which the preview still answers
# with the rows themselves — see the note where it is read.
_PREVIEW_INLINE_ROWS_MAX_BYTES = 8 * 1024 * 1024


async def _rows_for(
    db: AsyncSession,
    req: GameResolveRequest,
    *,
    org_id: uuid.UUID,
    user_id: uuid.UUID,
) -> list[dict]:
    """The sheet this request names — its own rows, or the staged ones.

    A token that has lapsed, belongs to another club, or never existed all read
    the same way, so a stale wizard gets a sentence telling it to upload again
    rather than a silently empty import.
    """
    if not req.token:
        return req.rows or []
    staged = await game_import_staging.load(
        db, token=req.token, org_id=org_id, user_id=user_id)
    if staged is None:
        raise HTTPException(
            410,
            "That upload has expired. Sheets are held for an hour while you work "
            "through the review, so upload the file again to pick up where you "
            "left off.",
        )
    return staged["rows"]


def _apply_player_overrides(matches: dict, overrides: dict) -> None:
    """Same vocabulary as the historical-stats wizard's own override step."""
    for name, choice in (overrides or {}).items():
        if name not in matches:
            matches[name] = {"candidates": []}
        if choice == "__skip__":
            matches[name].update(player_id=None, status="skip")
        elif choice == "__new__":
            matches[name].update(player_id=None, status="new")
        elif choice:
            matches[name].update(player_id=str(choice), status="manual", confidence=1.0)


def _canon_header(h: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (h or "").strip().lower()).strip("_")


_GAME_HEADER_BY_CANON = {_canon_header(c): c for c in GAME_CSV_COLUMNS}
# A club writing "Grand Final" as the heading means the grand-final column.
_GAME_HEADER_BY_CANON["grand_final"] = "is_grand_final"
# And the headings a scorebook sheet is likely to carry for the two roles.
_GAME_HEADER_BY_CANON.update({
    "captain": "is_captain",
    "wicketkeeper": "is_wicketkeeper", "wicket_keeper": "is_wicketkeeper", "keeper": "is_wicketkeeper",
    "is_wicket_keeper": "is_wicketkeeper", "is_keeper": "is_wicketkeeper", "wk": "is_wicketkeeper",
})
_GAME_REQUIRED = ("game_key", "season_name", "player_name")


def _read_game_csv(content: str) -> tuple[list[dict], list[str], list[str]]:
    """CSV text -> (rows keyed by our own column names, unknown headers, missing).

    Header matching folds case, spaces and punctuation, so a sheet whose
    header reads "Batting Runs" or "batting-runs" lands on `batting_runs`
    rather than being reported as a column nobody asked for.
    """
    reader = csv.DictReader(io.StringIO(content))
    if not reader.fieldnames:
        raise HTTPException(status_code=422, detail="CSV is empty or missing a header row")
    mapping, unknown = {}, []
    for h in reader.fieldnames:
        canon = _GAME_HEADER_BY_CANON.get(_canon_header(h))
        if canon:
            mapping[h] = canon
        else:
            unknown.append(h)
    missing = [c for c in _GAME_REQUIRED if c not in mapping.values()]
    rows = [{mapping[h]: (v or "") for h, v in raw.items() if h in mapping} for raw in reader]
    return rows, unknown, missing


# Columns the importer reads as a whole number or an overs figure. A cell in one
# of these that is not a number (a stray backtick from a mistyped 1, "n/a", a
# note typed into the wrong column) used to reach `_parse_int` unguarded in the
# review step and come back as a bare "Internal Server Error".
_GAME_FLOAT_COLUMNS = frozenset({"bowling_overs", "innings_overs", "opp_overs"})
_GAME_INT_COLUMNS = frozenset(
    {"innings_number", "batting_position", "batting_runs", "batting_balls",
     "batting_fours", "batting_sixes", "bowling_maidens", "bowling_runs",
     "bowling_wickets", "bowling_wides", "bowling_no_balls", "bowling_order",
     "fielding_catches", "fielding_catches_wk", "fielding_run_outs",
     "fielding_stumpings", "opp_innings_number", "fow_wicket", "fow_score"}
    | {p + s for p in ("innings_", "opp_")
       for s in ("total", "wickets", "byes", "leg_byes", "wides", "no_balls",
                 "penalty", "extras")}
) - _GAME_FLOAT_COLUMNS


def _bad_number_cells(rows: list[dict]) -> list[dict]:
    """Every numeric cell on the sheet that is not a number, in sheet order.

    `row` counts data rows from 2 (the header is row 1), the same numbering
    `_group_by_game` uses. The game and player are named as well, because a
    blank line in the file shifts the count and the club finds the cell by
    who it belongs to.
    """
    out: list[dict] = []
    for idx, raw in enumerate(rows):
        for col in _GAME_INT_COLUMNS | _GAME_FLOAT_COLUMNS:
            v = raw.get(col)
            if v is None or str(v).strip() == "":
                continue
            try:
                _parse_float(v) if col in _GAME_FLOAT_COLUMNS else _parse_int(v)
            except (ValueError, OverflowError):
                out.append({"index": idx, "row": idx + 2,
                            "game_key": (raw.get("game_key") or "").strip(),
                            "player": (raw.get("player_name") or "").strip(),
                            "column": col, "value": str(v).strip()})
    out.sort(key=lambda b: (b["index"], b["column"]))
    return out


def _bad_cells_message(bad: list[dict]) -> str:
    shown = "; ".join(
        f"row {b['row']}"
        + (f" ({b['player']}, game {b['game_key']})" if b["player"] else
           f" (game {b['game_key']})" if b["game_key"] else "")
        + f", {b['column']}: '{b['value']}'"
        for b in bad[:6])
    more = f" and {len(bad) - 6} more" if len(bad) > 6 else ""
    return (f"{len(bad)} cell(s) in number columns are not numbers: {shown}{more}. "
            "Correct them in the spreadsheet and choose the file again.")


def _season_label_year(label: str) -> Optional[int]:
    return _season_start_year(label)


# ─── duplicate detection: is this sheet match already in BetterCricket? ───────
#
# A CSV import writes manual_games, and both a synced Cricket Australia game and
# an already-imported/hand-entered manual game roll into the same season and
# career totals through v_effective_*, so the same real match in the sheet AND
# in the data double-counts. The import can either discard such a match (the
# default) or overwrite the existing MANUAL one; a synced game is never the CSV
# import's to touch (a different table the sync owns) — see `_write_games`.
#
# Identity is (date, opposition) first, the same signal check_scorecard_duplicate
# uses: played_at is the strong half, the opposition tokens disambiguate a club
# that played several matches on one day. A sheet game with no date, or none we
# can read, or no opposition, cannot be matched confidently and is always
# imported as new — guessing would either discard a real match or overwrite the
# wrong one.
#
# THAT RULE ALONE LEFT 32 OF ONE CLUB'S MATCHES COUNTED TWICE, measured on the
# live database after an overwrite import (ops/diagnostics/csv_import_unpaired.sql):
# 19 were fixtures the OTHER club synced first, so they sat in that club's
# season and the index — read off `v_effective_games.organisation_id` — never
# saw them; 11 were opponents the two sources spell with no word in common
# ("Rockingham Hornets Cricket Club" against "Hillman"); 2 were two-day matches
# each source dates by a different day. So a sheet match the date-and-opponent
# rule leaves unmatched gets a SECOND look through `match_pairing`, the
# scorecard matcher the CricketStatz import already runs: three batters with
# the same scores is not a coincidence whatever the opponent is called, and a
# week's difference in the date is ordinary for a two-day game. A synced game
# is a candidate there whether the club's own season holds it or the other
# side of the fixture does.

def _opp_tokens(*vals) -> set:
    text = " ".join((v or "").lower() for v in vals)
    return {w for w in re.split(r"[^a-z0-9]+", text) if len(w) > 2}


async def _existing_game_index(db: AsyncSession, org_id: uuid.UUID) -> dict:
    """played_at -> [ {id, source, tokens, ...} ] for every game that is the club's.

    Ours is the season's org OR either side of the fixture, the rule
    `club_grades.club_game_sql` keeps everywhere else: a match between two
    synced clubs is one `games` row owned by whoever synced it first, and a
    club re-importing its own history has to be able to recognise the half of
    its fixtures that live under the other club's season.

    A manual game carries its pairing columns too, so an overwrite that
    replaces a locked stand-in can carry the pair onto the replacement rather
    than dropping it and bringing the synced copy back into the count.
    """
    rows = (await db.execute(_t("""
        SELECT g.id::text AS id, g.played_at, g.source,
               g.opp_club_name, g.home_team, g.away_team,
               pm.superseded_by_game_id::text AS paired_to,
               pm.pair_prefers_import, pm.pairing_locked,
               COALESCE(gg.display_name_override, gg.name, '') AS grade_name
        FROM v_effective_games g
        LEFT JOIN grades gg ON gg.id = g.grade_id
        LEFT JOIN manual_games pm ON g.source = 'manual' AND pm.id = g.id
        WHERE (g.organisation_id = :org
               OR g.home_org_id = :org OR g.away_org_id = :org)
          AND g.played_at IS NOT NULL
    """), {"org": str(org_id)})).mappings().all()
    index: dict = {}
    for r in rows:
        index.setdefault(r["played_at"], []).append({
            "id": r["id"], "source": r["source"],
            "tokens": _opp_tokens(r["opp_club_name"], r["home_team"], r["away_team"]),
            "grade": r["grade_name"] or "",
            "paired_to": r["paired_to"],
            "pair_prefers_import": bool(r["pair_prefers_import"]),
            "pairing_locked": bool(r["pairing_locked"]),
        })
    return index


def _match_existing(index: dict, played_at: str, opp_vals: tuple, consumed: set, grade: str = ""):
    """The existing game this sheet game is the same match as, or None.

    Each existing game is matched at most once (a `consumed` set), so two sheet
    games landing on the same date and opposition as one existing record do not
    both claim it — the second reads as new.

    GRADE DECIDES BETWEEN GAMES ON ONE DAY. A club plays several grades against one opposition on one
    Saturday, and a date and one shared opposition word cannot say which grade's game a sheet row is:
    this rule used to take the first game that fitted, which put the B grade card on the A grade game
    and left the real B grade game counted beside it (Shoalwater Bay: 36 cards; Payneham: about 280).
    A game of a clearly different grade (`match_pairing.grade_clash`) is never taken; of the rest the
    same grade is taken before one whose grade cannot be read.
    """
    if not played_at:
        return None
    try:
        d = date_cls.fromisoformat(played_at.strip())
    except Exception:
        return None
    toks = _opp_tokens(*opp_vals)
    if not toks:
        return None
    from app.services import match_pairing as _mp
    sheet_key = _mp.grade_key(grade)
    best = None
    for ex in index.get(d, []):
        if ex["id"] in consumed or not (toks & ex["tokens"]):
            continue
        if _mp.grade_clash(grade, ex.get("grade")):
            continue
        # 0: the same readable grade, 1: a grade one side does not name
        rank = 0 if (sheet_key and sheet_key == _mp.grade_key(ex.get("grade"))) else 1
        if best is None or rank < best[0]:
            best = (rank, ex)
    if best is None:
        return None
    ex = best[1]
    consumed.add(ex["id"])
    return {"id": ex["id"], "source": ex["source"], "matched_on": "date",
            "paired_to": ex.get("paired_to"),
            "pair_prefers_import": ex.get("pair_prefers_import", False),
            "pairing_locked": ex.get("pairing_locked", False)}


def _sheet_signature(group: list, pmatch: dict) -> frozenset:
    """(player_id, runs) for every batted innings on a sheet match whose
    player already resolves to a record — the same shape `match_pairing` reads
    off a scorecard. A player still to be created has no id to compare and is
    left out, which only ever makes the match harder to pair, never wrong."""
    sig: set = set()
    for _row_num, raw in group:
        pname = (raw.get("player_name") or "").strip()
        m = pmatch.get(pname) or {}
        pid = m.get("player_id")
        if not pid or _parse_bool(raw.get("did_not_bat")):
            continue
        runs = _parse_int(raw.get("batting_runs"), nullable=True)
        if runs is None:
            continue
        sig.add((str(pid), runs))
    return frozenset(sig)


def _sheet_grade_name(first: dict, gmatch: Optional[dict]) -> str:
    """The grade a sheet row names, as the club's own grade where the review resolved it."""
    label = (first.get("grade_name") or "").strip()
    resolved = ((gmatch or {}).get(label) or {}).get("grade_name")
    return (resolved or label or "").strip()


async def _match_unmatched_by_scores(
    db: AsyncSession, club: Organisation, by_game: dict, pmatch: dict,
    existing_by_game: dict, consumed: set, gmatch: Optional[dict] = None,
) -> int:
    """The second look: pair the sheet matches the date-and-opponent rule
    left unmatched against the club's synced games on their scorecards.

    Runs `match_pairing.assign` over the still-unmatched sheet matches and the
    synced games nothing has claimed — the CricketStatz matcher's own rules,
    not a second copy of them — so a two-day match dated a week apart, an
    opponent the two sources spell differently, and a fixture the other club
    synced first all resolve the way they already do for that import. Only
    SYNCED games are candidates here: a manual duplicate is a re-import of the
    same sheet, and the exact date-and-opponent rule is the right one for it.

    Returns how many were matched this way, and writes them into
    `existing_by_game` marked `matched_on: 'scores'`.
    """
    from app.services import match_pairing as mp

    pending: list = []
    for game_key, group in by_game.items():
        if game_key in existing_by_game:
            continue
        first = group[0][1]
        played_at = None
        raw_date = (first.get("played_at") or "").strip()
        if raw_date:
            try:
                played_at = date_cls.fromisoformat(raw_date)
            except Exception:
                played_at = None
        sig = _sheet_signature(group, pmatch)
        if played_at is None and not sig:
            continue  # nothing to compare on either axis
        pending.append((game_key, group, played_at, sig))
    if not pending:
        return 0

    club_tokens = mp.team_tokens(club.name or "")
    sheet_rows: list = []
    for game_key, group, played_at, sig in pending:
        first = group[0][1]
        ours, opp = mp.split_sides(first.get("home_team") or "",
                                   first.get("away_team") or "",
                                   first.get("opposition") or "", club_tokens)
        sheet_rows.append(mp.MatchRow(game_key, played_at, opp, sig, ours,
                                      _sheet_grade_name(first, gmatch)))

    dates = [r.played_at for r in sheet_rows if r.played_at is not None]
    from_day = to_day = None
    if dates:
        span = timedelta(days=mp.WINDOW_DAYS)
        from_day, to_day = min(dates) - span, max(dates) + span
    synced = [m for m in await mp.load_synced(
                  db, club.id, club_tokens=club_tokens,
                  from_day=from_day, to_day=to_day, exclude_twinned=True)
              if m.id not in consumed]
    if not synced:
        return 0

    matched = 0
    for game_key, (syn_id, _prefer) in mp.assign(sheet_rows, synced).items():
        existing_by_game[game_key] = {"id": syn_id, "source": "api",
                                      "matched_on": "scores"}
        consumed.add(syn_id)
        matched += 1
    return matched


def _grand_final_notes(by_game: dict, club: Organisation) -> tuple[int, list[dict]]:
    """``(marked, undecided)`` for the sheet's matches marked as a grand final.

    ``undecided`` are the marked matches whose own winner and result line do not say our side won
    or lost, so no premiership can be written for them: the same reading the premiership code
    makes (``services/manual_premiership``), so the review and the honours cannot disagree. A
    marked match we LOST is fine and not listed. Nothing here refuses an import.
    """
    marked = 0
    undecided: list[dict] = []
    for key, group in by_game.items():
        first = group[0][1]
        if not _parse_flag(first.get("is_grand_final")):
            continue
        marked += 1
        outcome, reason = manual_premiership.manual_outcome(SimpleNamespace(
            home_team=first.get("home_team"), away_team=first.get("away_team"),
            opposition=first.get("opposition"), winning_team=first.get("winning_team"),
            result=first.get("result")), club)
        if outcome is None:
            undecided.append({"game_key": key, "reason": reason,
                              "played_at": (first.get("played_at") or "").strip() or None})
    return marked, undecided


def _grand_final_warning(undecided: list[dict]) -> str:
    names = ", ".join(f"{u['game_key']}" + (f" ({u['played_at']})" if u.get("played_at") else "")
                      for u in undecided[:6]) + ("…" if len(undecided) > 6 else "")
    return (f"{len(undecided)} match(es) marked as a grand final do not say who won ({names}). "
            "No premiership is written for them until the winning team or the result line names "
            "your side. They import either way.")


async def _resolve_games(
    db: AsyncSession,
    club: Organisation,
    req: GameResolveRequest,
    rows: Optional[list[dict]] = None,
) -> dict:
    """Match the sheet's seasons, grades and players against what the club holds.

    Shared by /resolve and /commit so the review screen and the write can never
    disagree about what is about to be created. Returns the review payload plus
    the private `_plan` the commit reads.

    `rows` is passed in by both callers, already resolved from either the
    request's own rows or the staged sheet its token names — so this function
    has one idea of the sheet however it arrived. It falls back to `req.rows`
    for a caller that has not resolved them itself.
    """
    rows = (req.rows or []) if rows is None else rows
    # A cell that is not a number is reported, not parsed: every figure the
    # review totals up reads through `_parse_int`, so a copy of the sheet with
    # those cells blanked is what the rest of this function sees. The staged
    # rows are untouched, and the commit refuses while any remain (the club
    # fixes the file and chooses it again).
    bad_cells = _bad_number_cells(rows)
    if bad_cells:
        rows = list(rows)
        for b in bad_cells:
            rows[b["index"]] = {**rows[b["index"]], b["column"]: ""}
    by_game, group_errors = _group_by_game(rows)

    season_labels, grade_labels, names = [], [], []
    grade_pairs: dict = {}          # grade label -> the season labels it is used in
    for group in by_game.values():
        first = group[0][1]
        sl = (first.get("season_name") or "").strip()
        gl = (first.get("grade_name") or "").strip()
        if sl and sl not in season_labels:
            season_labels.append(sl)
        if gl:
            if gl not in grade_labels:
                grade_labels.append(gl)
            if sl:
                grade_pairs.setdefault(gl, set()).add(sl)
        for _n, raw in group:
            nm = (raw.get("player_name") or "").strip()
            if nm and nm not in names:
                names.append(nm)

    seasons = (await db.execute(
        select(Season).where(Season.organisation_id == club.id)
    )).scalars().all()
    grades = (await db.execute(
        select(Grade).join(Season, Season.id == Grade.season_id)
        .where(Season.organisation_id == club.id)
    )).scalars().all()
    players = (await db.execute(
        select(Player).where(Player.organisation_id == club.id)
    )).scalars().all()

    smatch = ingest.match_seasons(
        season_labels, [(s.id, s.name, s.year) for s in seasons])
    grade_names = sorted({(g.display_name_override or g.name or "").strip()
                          for g in grades if (g.display_name_override or g.name)})
    gmatch = ingest.match_grades(grade_labels, grade_names)
    roster = [(p.id, (p.display_name_override or p.name or "")) for p in players]
    pmatch = ingest.match_players(names, roster)
    # "Salter, Steve" in an archive is "Salter, Steven" on the synced roster:
    # proposed and pre-selected, never written silently (import_ingest's note
    # on short forms says why each guard is there).
    suggestions = ingest.short_form_suggestions(names, roster, pmatch)
    if suggestions:
        from app.services import import_reconcile as recon
        years_by_name: dict = {}
        for group in by_game.values():
            year = _season_label_year((group[0][1].get("season_name") or "").strip())
            if not year:
                continue
            for _n, raw in group:
                nm = (raw.get("player_name") or "").strip()
                if nm in suggestions:
                    years_by_name.setdefault(nm, set()).add(year)
        ingest.apply_short_form_suggestions(
            pmatch, suggestions, req.player_overrides,
            {n: (min(v), max(v)) for n, v in years_by_name.items()},
            await recon.career_years(db, club.id, [s["player_id"] for s in suggestions.values()]))

    # A season or grade the club does not hold is proposed for creation rather
    # than left unresolved: there is no identity question to get wrong, and the
    # whole point of the review step is to say so before writing it.
    for lb, m in smatch.items():
        if not m.get("season_id"):
            m.update(season_id=None, is_prior=False, status="new", will_create=True)
    for lb, m in gmatch.items():
        if not m.get("grade_name"):
            m.update(grade_name=lb, status="new", will_create=True)
    for lb, choice in (req.season_overrides or {}).items():
        m = smatch.setdefault(lb, {"candidates": []})
        if choice == "__new__":
            m.update(season_id=None, status="new", will_create=True)
        elif choice:
            m.update(season_id=str(choice), status="manual", will_create=False)
    for lb, choice in (req.grade_overrides or {}).items():
        m = gmatch.setdefault(lb, {"candidates": []})
        if choice == "__none__":
            m.update(grade_name=None, status="ungraded", will_create=False)
        elif choice == "__new__":
            m.update(grade_name=lb, status="new", will_create=True)
        elif choice:
            m.update(grade_name=str(choice), status="manual", will_create=False)
    _apply_player_overrides(pmatch, req.player_overrides)

    # What the sheet itself holds for each name, so two people sharing a
    # surname can be told apart on the review screen without opening the file.
    sheet: dict = {}
    for group in by_game.values():
        year = _season_label_year((group[0][1].get("season_name") or "").strip())
        for _n, raw in group:
            nm = (raw.get("player_name") or "").strip()
            if not nm:
                continue
            s = sheet.setdefault(nm, {"games": 0, "runs": 0, "wickets": 0, "years": set()})
            s["games"] += 1
            s["runs"] += _parse_int(raw.get("batting_runs")) or 0
            s["wickets"] += _parse_int(raw.get("bowling_wickets")) or 0
            if year:
                s["years"].add(year)

    def _sheet_for(nm):
        s = sheet.get(nm)
        if not s:
            return None
        yrs = sorted(s["years"])
        return {"games": s["games"], "runs": s["runs"], "wickets": s["wickets"],
                "first_year": (yrs[0] if yrs else None),
                "last_year": (yrs[-1] if yrs else None)}

    unresolved = [n for n, m in pmatch.items()
                  if not m.get("player_id") and m.get("status") not in ("new", "skip")]
    new_players = [n for n, m in pmatch.items() if m.get("status") == "new"]
    new_seasons = [lb for lb, m in smatch.items() if m.get("will_create")]
    new_grade_names = sorted({m.get("grade_name") for lb, m in gmatch.items()
                              if m.get("will_create") and m.get("grade_name")})

    # A grade is per season, so the count of grade rows to create is one per
    # (season, grade) pair the sheet actually uses - not one per label.
    def _resolved_grade_name(label):
        return (gmatch.get(label) or {}).get("grade_name")

    grade_rows_to_create = 0
    existing_grade_keys = {(g.season_id, (g.name or "").strip().lower()) for g in grades}
    existing_grade_keys |= {(g.season_id, (g.display_name_override or "").strip().lower())
                            for g in grades if g.display_name_override}
    season_id_by_label = {lb: (m.get("season_id") and uuid.UUID(m["season_id"]))
                          for lb, m in smatch.items()}
    for gl, used_in in grade_pairs.items():
        name = _resolved_grade_name(gl)
        if not name:
            continue
        for sl in used_in:
            sid = season_id_by_label.get(sl)
            if sid is None or (sid, name.strip().lower()) not in existing_grade_keys:
                grade_rows_to_create += 1

    # Which of the sheet's matches already exist in BetterCricket, so the
    # review can say how many will be discarded or overwritten before anything
    # is written, and the commit reads the same map rather than deciding twice.
    existing_index = await _existing_game_index(db, club.id)
    consumed: set = set()
    existing_by_game: dict = {}
    dup_manual = dup_synced = 0
    for game_key, group in by_game.items():
        first = group[0][1]
        dup = _match_existing(
            existing_index, (first.get("played_at") or "").strip(),
            (first.get("opposition"), first.get("home_team"), first.get("away_team")),
            consumed, _sheet_grade_name(first, gmatch))
        if not dup:
            continue
        existing_by_game[game_key] = dup
        if dup["source"] == "manual":
            dup_manual += 1
        else:
            dup_synced += 1
    dup_scores = await _match_unmatched_by_scores(
        db, club, by_game, pmatch, existing_by_game, consumed, gmatch)
    dup_synced += dup_scores

    warnings = []
    if bad_cells:
        warnings.append(_bad_cells_message(bad_cells))
    if unresolved:
        warnings.append(
            f"{len(unresolved)} player name(s) still need an answer: "
            + ", ".join(unresolved[:8]) + ("…" if len(unresolved) > 8 else "")
            + " — match each to a player, create them, or leave them out. A name "
              "left unanswered stops its whole match importing, because a "
              "scorecard missing a batter is worse than one that never arrived."
        )
    ambiguous = [n for n, m in pmatch.items() if m.get("status") == "ambiguous"]
    if ambiguous:
        warnings.append(f"{len(ambiguous)} name(s) match two players — merge those first: "
                        + ", ".join(ambiguous[:5]))
    if group_errors:
        warnings.append(f"{len(group_errors)} row(s) have no game_key and will be skipped.")
    gf_marked, gf_undecided = _grand_final_notes(by_game, club)
    if gf_undecided:
        warnings.append(_grand_final_warning(gf_undecided))

    return {
        "games": len(by_game),
        "grand_finals": gf_marked,
        "grand_finals_undecided": gf_undecided,
        "rows": len(rows),
        "seasons": [{"raw_label": lb, **m} for lb, m in smatch.items()],
        "grades": [{"raw_label": lb, "used_in_seasons": sorted(grade_pairs.get(lb, ())), **m}
                   for lb, m in gmatch.items()],
        "players": [{"raw_name": n, "sheet": _sheet_for(n), **m} for n, m in pmatch.items()],
        "grade_options": grade_names,
        "warnings": warnings,
        "row_errors": group_errors[:50],
        "bad_cells": [{k: v for k, v in b.items() if k != "index"} for b in bad_cells[:50]],
        "bad_cell_count": len(bad_cells),
        "will_create": {
            "seasons": len(new_seasons),
            "grades": grade_rows_to_create,
            "players": len(new_players),
        },
        "totals": {
            "players_matched": sum(1 for m in pmatch.values() if m.get("player_id")),
            "players_new": len(new_players),
            "players_skipped": sum(1 for m in pmatch.values() if m.get("status") == "skip"),
            "players_unresolved": len(unresolved),
        },
        # A match already in BetterCricket: `manual` ones can be overwritten,
        # `synced` ones are only ever discarded (the CSV import cannot replace a
        # Cricket Australia game). `total` drives the review copy either way.
        "duplicates": {
            "total": dup_manual + dup_synced,
            "manual": dup_manual,
            "synced": dup_synced,
            # The subset of `synced` the date-and-opponent rule missed and the
            # scorecard matcher found — a two-day match dated a week apart, an
            # opponent spelt differently, a fixture the other club synced first.
            "matched_on_scores": dup_scores,
        },
        "_plan": {"by_game": by_game, "smatch": smatch, "gmatch": gmatch,
                  "pmatch": pmatch, "grade_pairs": {k: sorted(v) for k, v in grade_pairs.items()},
                  "unresolved": unresolved, "existing_by_game": existing_by_game,
                  "bad_cells": bad_cells},
    }


@router.post("/games/import/preview")
async def preview_manual_games(
    file: UploadFile = File(...),
    current_user: User = Depends(require_cap(MANAGE_MANUAL_ENTRIES)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Parse an uploaded scorecard CSV and stage it under a token.

    The sheet is parsed ONCE, here, and held server-side for an hour, so the
    two steps that follow name it by token instead of carrying it. `rows` is
    still returned for a caller that would rather post them back itself — the
    wizard no longer reads it, but the endpoint has always answered with it.
    """
    data = await file.read()
    if not data:
        raise HTTPException(422, "Empty file.")
    if len(data) > _MAX_GAME_UPLOAD_BYTES:
        mb = _MAX_GAME_UPLOAD_BYTES // (1024 * 1024)
        raise HTTPException(413, f"File too large (max {mb} MB).")
    rows, unknown, missing = _read_game_csv(data.decode("utf-8-sig", errors="replace"))
    if missing:
        raise HTTPException(422, "The sheet is missing required column(s): "
                                 + ", ".join(missing)
                                 + ". Download the template to see every column.")
    if not rows:
        raise HTTPException(422, "The sheet has a header row and nothing under it.")

    # Swept here rather than on a nightly job: this is the one moment somebody
    # is already paying for a large write, and the only moment new rows arrive.
    await game_import_staging.sweep_expired(db)
    token = await game_import_staging.store(
        db, org_id=club.id, user_id=current_user.id,
        rows=rows, filename=file.filename, unknown_columns=unknown)
    await db.commit()

    return {
        "token": token,
        "filename": file.filename,
        "columns": GAME_CSV_COLUMNS,
        "unknown_columns": unknown,
        "row_count": len(rows),
        "sample_rows": rows[:10],
        # The key STAYS on the wire whatever the size, so a browser served an
        # older bundle mid-deploy reads what it expects rather than crashing —
        # the `plan_report.unassigned` rule.
        #
        # It is only FILLED for a sheet small enough to have been imported
        # before this change, which is what makes capping it safe: those rows
        # are ~4x the CSV as JSON (all 33 column names repeat on every row), so
        # returning them for a 24 MB archive is a 100 MB download nobody reads.
        # No caller can regress, because a sheet over the old cap was refused
        # outright and so never received them.
        "rows": rows if len(data) <= _PREVIEW_INLINE_ROWS_MAX_BYTES else [],
    }


@router.post("/games/import/resolve")
async def resolve_manual_games(
    req: GameResolveRequest,
    current_user: User = Depends(require_cap(MANAGE_MANUAL_ENTRIES)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """What this sheet will create, and which names still need an answer.

    Idempotent and read-only — call it again each time the admin changes a
    match, which is exactly what the review screen does.
    """
    rows = await _rows_for(db, req, org_id=club.id, user_id=current_user.id)
    out = await _resolve_games(db, club, req, rows)
    out.pop("_plan", None)
    return out


@router.post("/games/import/commit")
async def commit_manual_games(
    req: GameResolveRequest,
    current_user: User = Depends(require_cap(MANAGE_MANUAL_ENTRIES)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Create the confirmed seasons, grades and players, then write the games.

    Reference data is created ONCE, up front, before the per-game loop. A game
    rolls back whole when one of its rows fails, so a season created inside
    that loop would go down with it and leave the next game pointing at
    nothing.
    """
    rows = await _rows_for(db, req, org_id=club.id, user_id=current_user.id)
    resolved = await _resolve_games(db, club, req, rows)
    plan = resolved["_plan"]
    if plan["bad_cells"]:
        raise HTTPException(422, _bad_cells_message(plan["bad_cells"]))
    if plan["unresolved"]:
        raise HTTPException(422, resolved["warnings"][0])
    if not plan["by_game"]:
        raise HTTPException(422, "Nothing to import — no rows carry a game_key.")

    created_season_ids: list[str] = []
    created_grade_ids: list[str] = []
    created_player_ids: list[str] = []

    # 1. Seasons. A created season takes the sheet's own label as its name, so
    #    the admin gets the season they were shown rather than one renamed
    #    under them; `year` comes off that label where it names one.
    season_by_label: dict = {}
    for lb, m in plan["smatch"].items():
        if m.get("season_id"):
            season_by_label[lb] = await db.get(Season, uuid.UUID(m["season_id"]))
            if not season_by_label[lb] or season_by_label[lb].organisation_id != club.id:
                raise HTTPException(422, f"Season '{lb}' does not belong to this club.")
            continue
        season = Season(
            id=uuid.uuid4(), organisation_id=club.id,
            grassroots_id=None,          # the documented "not from a sync" marker
            name=lb, year=_season_label_year(lb),
        )
        db.add(season)
        created_season_ids.append(str(season.id))
        season_by_label[lb] = season
    await db.flush()

    # 2. Grades, one per (season, grade name) the sheet actually uses.
    grade_by_key: dict = {}
    for gl, season_labels in plan["grade_pairs"].items():
        name = (plan["gmatch"].get(gl) or {}).get("grade_name")
        if not name:
            for sl in season_labels:     # the admin confirmed "no grade"
                season = season_by_label.get(sl)
                if season is not None:
                    grade_by_key[(season.id, gl)] = _NO_GRADE
            continue
        for sl in season_labels:
            season = season_by_label.get(sl)
            if not season:
                continue
            grade, made = await _ensure_grade(db, season, name)
            if grade is None:
                continue
            if made:
                created_grade_ids.append(str(grade.id))
            grade_by_key[(season.id, gl)] = grade

    # 3. Players the admin ticked. import_batch_id is deliberately left NULL —
    #    that column points at an ImportBatch, which this path has none of; the
    #    undo finds them from the ids recorded on the audit entry instead.
    player_by_name: dict = {}
    for nm, m in plan["pmatch"].items():
        if m.get("status") == "skip":
            player_by_name[nm] = _SKIP_PLAYER
            continue
        if m.get("player_id"):
            p = await db.get(Player, uuid.UUID(m["player_id"]))
            if not p or p.organisation_id != club.id:
                raise HTTPException(422, f"Player '{nm}' does not belong to this club.")
            player_by_name[nm] = p
            continue
        p = Player(id=uuid.uuid4(), name=nm, organisation_id=club.id)
        db.add(p)
        created_player_ids.append(str(p.id))
        player_by_name[nm] = p
    await db.flush()

    overwrite = req.duplicate_mode == "overwrite"
    written = await _write_games(
        db, club=club, user_id=current_user.id, by_game=plan["by_game"],
        season_for=lambda sl: season_by_label.get(sl),
        grade_for=lambda season, gl: grade_by_key.get((season.id, gl)),
        player_for=lambda nm: player_by_name.get(nm),
        existing_by_game=plan["existing_by_game"],
        overwrite=overwrite,
    )
    # Every written game — new, a replacement, or the stand-in for a superseded
    # synced match — is in `created`, so undo can remove them all. `overwritten`
    # is the subset that replaced an existing manual match; `superseded` the
    # subset that took over an incorrect Cricket Australia match.
    created_game_ids = written["created"]
    overwritten = written["overwritten"]
    superseded = written["superseded"]
    affected_player_ids = written["player_ids"]
    ignored = written["ignored"]
    ignored_synced = written["ignored_synced"]
    errors = written["errors"] + resolved["row_errors"]
    games_new = len(created_game_ids) - len(overwritten) - len(superseded)

    if not created_game_ids and not ignored:
        await db.rollback()
        first = (errors[0].get("error") or "").strip() if errors else ""
        raise HTTPException(422, "Nothing imported — every game had a row that failed. "
                                 + (f"First error: {first[:300]} " if first else "")
                                 + "Fix the errors and upload again.")
    if not created_game_ids:
        # Everything the sheet held already exists and was discarded. Nothing
        # was written, so there is nothing to log or undo — but this is a
        # success, not the every-row-failed error above.
        if req.token:
            await game_import_staging.discard(db, token=req.token, org_id=club.id)
        await db.commit()
        return {
            "games_created": 0, "games_overwritten": 0, "games_superseded": 0,
            "games_ignored": ignored, "games_ignored_synced": ignored_synced,
            "seasons_created": 0, "grades_created": 0, "players_created": 0,
            "seasons_import_sourced": 0, "warnings": [],
            "errors": len(errors), "errors_detail": errors[:50],
        }

    # A superseded synced match means the club is re-sourcing that season from
    # its own import, so mark the season import-authoritative — the season and
    # career TOTALS then count the import rather than PlayHQ's summary. Record
    # only the seasons this import newly flips, so undo reverts exactly those.
    auth_ids = written["authoritative_season_ids"]
    seasons_import_sourced: list[str] = []
    if auth_ids:
        newly = (await db.execute(
            select(Season.id).where(
                Season.id.in_(auth_ids),
                Season.organisation_id == club.id,
                Season.import_authoritative.is_(False)))).scalars().all()
        seasons_import_sourced = [str(s) for s in newly]
        if newly:
            await db.execute(sa_update(Season)
                             .where(Season.id.in_(newly))
                             .values(import_authoritative=True))

    # Say how much of a re-sourced season the file did NOT cover. Those synced
    # matches still count — from Cricket Australia's own scorecards, since the
    # season's totals are now built per match rather than from CA's summary —
    # so this is information, not a warning that figures have gone missing.
    # The one thing that genuinely drops out is a synced match CA holds no
    # scorecard of ours for; that is named separately so it does not read as
    # a fault in the import.
    warnings: list[str] = []
    if auth_ids:
        uncovered, no_card = (await db.execute(_t("""
            SELECT COUNT(*),
                   COUNT(*) FILTER (WHERE NOT EXISTS (
                       SELECT 1 FROM batting_innings bi
                        JOIN players p ON p.id = bi.player_id
                                      AND p.organisation_id = :org
                       WHERE bi.game_id = g.id))
              FROM games g
              JOIN grades gr ON gr.id = g.grade_id
             WHERE gr.season_id = ANY(CAST(:seasons AS UUID[]))
               AND NOT EXISTS (SELECT 1 FROM manual_games lk
                                WHERE lk.superseded_by_game_id = g.id
                                  AND lk.pair_prefers_import)
        """), {"seasons": [str(s) for s in auth_ids],
                "org": str(club.id)})).one()
        uncovered = uncovered or 0
        no_card = no_card or 0
        if uncovered:
            msg = (f"{uncovered} Cricket Australia match(es) in the re-sourced "
                   "season(s) were not in your file. They still count, from "
                   "Cricket Australia's own scorecards.")
            if no_card:
                msg += (f" {no_card} of them carry no scorecard of your club's "
                        "players, so they add nothing to the totals until one "
                        "is synced or imported.")
            warnings.append(msg)

    for change in written.get("winners_corrected") or []:
        warnings.append(manual_result.describe(change))
    if resolved.get("grand_finals_undecided"):
        warnings.append(_grand_final_warning(resolved["grand_finals_undecided"]))

    parts = [f"{games_new} games"]
    if overwritten:
        parts.append(f"{len(overwritten)} overwritten")
    if superseded:
        parts.append(f"{len(superseded)} replacing Cricket Australia matches")
    if ignored:
        parts.append(f"{ignored} already-present ignored")
    await _log_edit(
        db,
        org_id=club.id,
        user_id=current_user.id,
        action="import",
        target_table="manual_games",
        target_id=f"bulk:{len(created_game_ids)}games",
        summary=("CSV import — manual games: " + ", ".join(parts)
                 + f", {len(created_season_ids)} season(s), {len(created_grade_ids)} grade(s) and "
                 f"{len(created_player_ids)} player(s) created, {len(errors)} row errors"),
        before=None,
        after={"created_game_ids": created_game_ids,
               "created_season_ids": created_season_ids,
               "created_grade_ids": created_grade_ids,
               "created_player_ids": created_player_ids,
               # The before-snapshots of the manual matches this import replaced,
               # so undoing the import puts them back rather than leaving a club
               # short the games it overwrote — the "never lose hand-typed work"
               # rule, applied to a deliberate overwrite.
               "overwritten_games": overwritten,
               # The synced matches this import took over, and the seasons it
               # flipped to import-sourced — so undo reverts exactly what it did.
               "superseded_game_ids": superseded,
               "authoritative_seasons_set": seasons_import_sourced,
               "filename": req.filename,
               "errors": errors[:20]},
    )
    # The token is spent the moment its sheet lands. Dropped in the SAME
    # transaction as the games, so a rolled-back import keeps its staged rows
    # and can be tried again — and a landed one can never be imported twice.
    if req.token:
        await game_import_staging.discard(db, token=req.token, org_id=club.id)
    await db.commit()
    await _recompute_milestones(db, club.id, affected_player_ids)
    if written.get("grand_finals"):
        # A marked grand final earns its honours now, not at the next sync.
        await premierships.maybe_reconcile(club.id)
    return {
        "grand_finals": written.get("grand_finals", 0),
        "captains_named": written.get("captains_named", 0),
        "keepers_named": written.get("keepers_named", 0),
        "games_created": games_new,
        "games_overwritten": len(overwritten),
        "games_superseded": len(superseded),
        "games_ignored": ignored,
        "games_ignored_synced": ignored_synced,
        "seasons_created": len(created_season_ids),
        "grades_created": len(created_grade_ids),
        "players_created": len(created_player_ids),
        "seasons_import_sourced": len(seasons_import_sourced),
        "warnings": warnings,
        "errors": len(errors),
        "errors_detail": errors[:50],
    }


async def _undo_created_refs(db: AsyncSession, org_id: uuid.UUID, after: dict) -> dict:
    """Remove the seasons, grades and players an import created, if nothing needs them.

    Called only after the import's own games are already deleted, so the
    in-use guards see the state the club is actually left in. Anything still
    referenced is kept and counted rather than forced — an undo must never take
    down data that arrived some other way, which is the whole reason
    `import_cleanup` exists rather than a blanket delete here.
    """
    removed = {"players": 0, "players_kept": 0, "grades": 0, "grades_kept": 0,
               "seasons": 0, "seasons_kept": 0}

    pids = [_to_uuid(x, "player") for x in (after.get("created_player_ids") or [])]
    if pids:
        deletable, kept = await import_cleanup.deletable_players(db, org_id, pids)
        if deletable:
            removed["players"] = await import_cleanup.delete_players(db, org_id, deletable)
        removed["players_kept"] = len(kept)
        await db.flush()

    for gid in (_to_uuid(x, "grade") for x in (after.get("created_grade_ids") or [])):
        grade = await db.get(Grade, gid)
        if not grade:
            continue
        season = await db.get(Season, grade.season_id)
        if not season or season.organisation_id != org_id:
            continue
        if await _grade_in_use(db, gid):
            removed["grades_kept"] += 1
            continue
        await db.delete(grade)
        removed["grades"] += 1
    await db.flush()

    for sid in (_to_uuid(x, "season") for x in (after.get("created_season_ids") or [])):
        season = await db.get(Season, sid)
        if not season or season.organisation_id != org_id:
            continue
        if await _season_in_use(db, sid):
            removed["seasons_kept"] += 1
            continue
        await db.delete(season)
        removed["seasons"] += 1
    await db.flush()

    return removed
