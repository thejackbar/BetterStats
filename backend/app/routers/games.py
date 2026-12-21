import re
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import false, or_, select, text
from typing import Optional
import logging
import uuid

logger = logging.getLogger(__name__)

from app.models.db import Game, Grade, Season, Organisation, BattingInnings, BowlingSpell, FieldingStat, Player, ManualGame, ManualBattingInnings, ManualBowlingSpell, ManualFieldingStat, ManualInnings, User, get_db
from app.routers.auth import get_optional_user, public_junior_hiding, user_can_view_org_private
from app.services import dismissal, grade_scope, merge_redirects, participant_names, stat_exclusions
from app.services.aggregations import get_game_fall_of_wickets, get_game_partnerships
from app.services.club_match import fixture_side
from app.services.sync import _caught_by_keeper, _innings_keeper_names
from app.services import rate_coverage as rc

router = APIRouter(prefix="/games", tags=["games"])


async def _fetch_manual_games_as_list(
    db: AsyncSession,
    org_id: uuid.UUID,
    season_id: Optional[str],
    grade_id: Optional[str],
    finals_only: Optional[bool],
    scope=None,
) -> list[dict]:
    """Return manual_games for this org shaped like the API game-list entries.

    THE COMPETITION HALF OF A SCOPE IS APPLIED HERE AND THE OTHER TWO ARE NOT,
    and the asymmetry is the point. A grade-less manual game (Grade is optional
    on Upload Scorecard) is deliberately kept by a category or format filter —
    a row we cannot classify is not a row we know to be junior. A COMPETITION
    filter is an INCLUSION, so the same row is not in the competition being
    asked for and has to drop, or a club filtering to the Border Cup would find
    an uploaded scorecard from another competition in the list.
    """
    q = (
        select(ManualGame, Grade, Season)
        .join(Season, Season.id == ManualGame.season_id)
        .outerjoin(Grade, Grade.id == ManualGame.grade_id)
        .where(ManualGame.organisation_id == org_id)
    )
    if scope is not None and getattr(scope, "competition_active", False):
        if scope.competitions:
            q = q.where(Grade.competition_id.in_(
                [uuid.UUID(str(c)) for c in scope.competitions]))
        else:
            # Competitions were asked for and none of them are this club's.
            # Nothing matches — never everything.
            q = q.where(false())
    if scope is not None and getattr(scope, "grade_active", False):
        # A picked grade is an INCLUSION too, so a grade-less hand-typed game
        # drops out for the same reason it does under a competition.
        q = q.where(ManualGame.grade_id.in_(
            [uuid.UUID(str(g)) for g in scope.grade_pick_ids]) if scope.grade_pick_ids
            else false())
    if scope is not None and getattr(scope, "hidden_grade_ids", None):
        # Junior grades a club hides from its public Stats apply to a hand-typed
        # game too. A grade-less one is kept: it is not known to be junior.
        q = q.where(or_(ManualGame.grade_id.is_(None),
                        ManualGame.grade_id.not_in(list(scope.hidden_grade_ids))))
    if season_id:
        q = q.where(ManualGame.season_id == uuid.UUID(season_id))
    if grade_id:
        q = q.where(ManualGame.grade_id == uuid.UUID(grade_id))
    if finals_only:
        q = q.where(ManualGame.is_final.is_(True))
    rows = await db.execute(q)
    rows = rows.all()
    # A scorebook import names its opposition and leaves home/away blank
    # (the book never recorded which was which), so a blank pair is named
    # from the club and its opposition rather than listed as nothing at all.
    # Same rule get_org_results and get_scorecard apply.
    org_name = None
    if any(not g.home_team and not g.away_team and g.opposition for g, _, _ in rows):
        org_name = await db.scalar(select(Organisation.name).where(Organisation.id == org_id))
    out = []
    for game, grade, season in rows:
        home, away, known = game.home_team, game.away_team, True
        if not home and not away and game.opposition:
            home, away, known = (org_name or "Our team"), game.opposition, False
        out.append({
            "id": str(game.id),
            "played_at": game.played_at.isoformat() if game.played_at else None,
            "home_team": home,
            "away_team": away,
            "home_away_known": known,
            "result": game.result,
            "winning_team": game.winning_team,
            "grade": ({"id": str(grade.id), "name": grade.display_name, "raw_name": grade.name}
                      if grade else {"id": None, "name": "(manual)", "raw_name": "(manual)"}),
            "season": {"id": str(season.id), "name": season.name, "year": season.year},
            "is_manual": True,
        })
    return out


@router.get("")
async def list_games(
    org_id: str,
    season_id: Optional[str] = Query(None),
    grade_id: Optional[str] = Query(None),
    limit: int = Query(20, le=100),
    finals_only: Optional[bool] = Query(None),
    categories: Optional[str] = Query(
        None,
        description=(
            "Comma-separated grade categories to count — senior, junior, womens, "
            "masters, mixed, or 'all'. Omitted uses the club's own default. "
            "Ignored when an explicit grade is picked."
        ),
    ),
    formats: Optional[str] = Query(
        None,
        description=(
            "Comma-separated match formats to count — two_day, one_day, t20, or "
            "'all'. Matched per FIXTURE against each game's own match_format, "
            "not per grade, so a grade that plays both is split correctly. "
            "Omitted applies no format filter."
        ),
    ),
    competitions: Optional[str] = Query(
        None,
        description=(
            "Comma-separated club competition ids to count. A competition is "
            "the club's own named group of grades (services/competitions.py), "
            "seeded one per association — so this is what tells one "
            "association's cricket from another's, and one competition of an "
            "association from the next. Omitted applies no competition filter."
        ),
    ),
    db: AsyncSession = Depends(get_db),
    viewer: User | None = Depends(get_optional_user),
):
    # Grade-type / match-type / competition scope. An explicitly picked grade
    # beats the category half, the same rule the leaderboards follow. Resolved
    # BEFORE the manual games are fetched because they need the competition
    # half of it — see _fetch_manual_games_as_list for why that one axis
    # reaches a grade-less manual game when the other two deliberately don't.
    hiding = await public_junior_hiding(db, viewer, org_id, with_players=False)
    scope = await grade_scope.resolve_scope(
        db, org_id, categories, formats=formats, competitions=competitions,
        hidden_grade_ids=hiding.grade_ids)
    if grade_id:
        # A picked grade beats the CATEGORY half only — a grade plays more than
        # one format, so Match Type still has to bite inside it.
        scope = scope.formats_only()

    manual_games = await _fetch_manual_games_as_list(
        db, uuid.UUID(org_id), season_id, grade_id, finals_only, scope,
    )

    # Recent games come from our own synced data (DB-first). Manual games are
    # NOT part of this query — they're already fetched above by
    # _fetch_manual_games_as_list (correctly org-scoped off
    # ManualGame.organisation_id) and merged in below. This query used to also
    # match `g.source = 'manual'` with no organisation check at all, which (a)
    # leaked every OTHER club's manual games in here too, and (b) duplicated
    # this club's own manual games (once from this query via
    # v_effective_games, once from _fetch_manual_games_as_list) — fixed by
    # restricting this query to `g.source = 'api'` (see migration 169).
    # An API-synced game is ours if we're recorded as home_org_id/away_org_id
    # on the row (the reliable per-club signal for a shared games.id row
    # between two both-synced clubs, set at sync time — see migration 167),
    # or the game's own grade belongs to our org, or one of our own players
    # has a recorded appearance in it — the same rule get_org_results uses,
    # since a shared grade can hold other clubs' games under a grade_id that
    # belongs to whichever club synced it first. grades/seasons are LEFT
    # JOINed (not INNER) so a shared game under a foreign grade_id still
    # returns a row; a season_id/grade_id filter then matches via
    # grassroots_id (the raw CA guid shared across every club's per-club
    # grade/season rows for the same real grade/season) so it still finds a
    # shared game physically attached to the OTHER club's grade row. Matching
    # the org's name against the free-text home_team/away_team CA supplies
    # used to silently drop every game for a club whose CA-recorded team text
    # doesn't literally contain the org's first name-token.
    clauses = [
        """(
            g.source = 'api'
            AND (
                g.home_org_id = CAST(:org_id AS UUID)
                OR g.away_org_id = CAST(:org_id AS UUID)
                OR s.organisation_id = CAST(:org_id AS UUID)
                OR EXISTS (
                    SELECT 1 FROM game_appearances ga
                    JOIN players p ON p.id = ga.player_id
                    WHERE ga.game_id = g.id AND p.organisation_id = CAST(:org_id AS UUID)
                )
            )
        )""",
    ]
    params: dict = {"org_id": org_id, "limit": limit}
    if season_id:
        clauses.append("""(
            s.id = CAST(:season_id AS UUID)
            OR (s.grassroots_id IS NOT NULL AND s.grassroots_id = (
                SELECT grassroots_id FROM seasons WHERE id = CAST(:season_id AS UUID)
            ))
        )""")
        params["season_id"] = season_id
    if grade_id:
        clauses.append("""(
            gr.id = CAST(:grade_id AS UUID)
            OR (gr.grassroots_id IS NOT NULL AND gr.grassroots_id = (
                SELECT grassroots_id FROM grades WHERE id = CAST(:grade_id AS UUID)
            ))
        )""")
        params["grade_id"] = grade_id
    if finals_only:
        clauses.append("g.is_final = TRUE")
    if scope.active:
        clauses.append(scope.clause("g.grade_id").removeprefix(" AND ").strip())
        scope.bind(params)

    # g.result is ALSO relative to whichever club's sync wrote it first
    # (classify_match_result computes it against that syncing org's own
    # team) — the same single-column-can't-hold-two-perspectives issue
    # opp_org_id had. g.winning_team is the actual winning team's name
    # (neutral, not org-relative), so it's re-derived here against OUR
    # home/away side instead of trusted as stored — falling back to the raw
    # g.result when winning_team is NULL (a symmetric draw/tie/no-result, or
    # a row where home_org_id/away_org_id can't place either side).
    result = await db.execute(
        text(f"""
            SELECT g.id, g.played_at, g.home_team, g.away_team,
                   CASE
                       WHEN g.winning_team IS NULL THEN g.result
                       WHEN g.home_org_id = CAST(:org_id AS UUID) AND g.winning_team = g.home_team THEN 'WIN'
                       WHEN g.home_org_id = CAST(:org_id AS UUID) AND g.winning_team = g.away_team THEN 'LOSS'
                       WHEN g.away_org_id = CAST(:org_id AS UUID) AND g.winning_team = g.away_team THEN 'WIN'
                       WHEN g.away_org_id = CAST(:org_id AS UUID) AND g.winning_team = g.home_team THEN 'LOSS'
                       ELSE g.result
                   END AS result,
                   g.winning_team,
                   gr.id AS grade_id, COALESCE(gr.display_name_override, gr.name) AS grade_name,
                   gr.name AS grade_raw,
                   s.id AS season_id, s.name AS season_name, s.year AS season_year
            FROM v_effective_games g
            LEFT JOIN grades gr ON gr.id = g.grade_id
            LEFT JOIN seasons s ON s.id = gr.season_id
            WHERE {' AND '.join(clauses)}
            ORDER BY g.played_at DESC NULLS LAST
            LIMIT :limit
        """),
        params,
    )
    api_games = [
        {
            "id": str(r.id),
            "played_at": r.played_at.isoformat() if r.played_at else None,
            "home_team": r.home_team,
            "away_team": r.away_team,
            "result": r.result,
            "winning_team": r.winning_team,
            "grade": {"id": str(r.grade_id) if r.grade_id else None, "name": r.grade_name, "raw_name": r.grade_raw},
            "season": {"id": str(r.season_id) if r.season_id else None, "name": r.season_name, "year": r.season_year},
        }
        for r in result
    ]
    combined = api_games + manual_games
    combined.sort(key=lambda x: x.get("played_at") or "", reverse=True)
    return combined[:limit]


@router.get("/{game_id}/scorecard/gr-debug")
async def debug_gr_scorecard(game_id: str):
    """Return raw GR scorecard JSON for field-name inspection. Dev use only."""
    from app.services.grassroots_scores_client import get_match_scorecard
    data = await get_match_scorecard(game_id)
    if data is None:
        return {"status": "204_or_error", "game_id": game_id}
    innings = data.get("innings") or []
    sample = {}
    for inn in innings:
        batting = inn.get("batting") or []
        if batting and "first_batting_row_keys" not in sample:
            sample["first_batting_row_keys"] = list(batting[0].keys())
            sample["first_batting_row"] = batting[0]
        bowling = inn.get("bowling") or []
        if bowling and "first_bowling_row_keys" not in sample:
            sample["first_bowling_row_keys"] = list(bowling[0].keys())
            sample["first_bowling_row"] = bowling[0]
    # Expose all innings-level keys (minus batting/bowling/fielding arrays)
    sample["innings_objects"] = [
        {k: v for k, v in inn.items() if k not in ("batting", "bowling", "fielding", "fallOfWickets")}
        for inn in innings
    ]
    teams = data.get("teams") or []
    sample["teams_keys"] = [list(t.keys()) for t in teams]
    sample["teams_count"] = len(teams)
    sample["innings_count"] = len(innings)
    sample["top_level_keys"] = list(data.keys())
    match_summary = data.get("matchSummary") or {}
    sample["match_summary_keys"] = list(match_summary.keys())
    sample["match_summary_teams"] = match_summary.get("teams") or []
    # Full team rosters: players + nonPlayingMembers per team
    sample["team_rosters"] = []
    for t in teams:
        t_name = t.get("displayName") or t.get("name") or ""
        members = []
        for p in (t.get("players") or []):
            members.append({
                "type": "player",
                "participantId": p.get("participantId") or p.get("id"),
                "playerShortName": p.get("playerShortName") or p.get("displayName") or p.get("name"),
            })
        for p in (t.get("nonPlayingMembers") or []):
            members.append({
                "type": "nonPlaying",
                "participantId": p.get("participantId") or p.get("id"),
                "playerShortName": p.get("playerShortName") or p.get("displayName") or p.get("name"),
            })
        sample["team_rosters"].append({"team": t_name, "members": members})
    return sample


def _to_float(v):
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def _extras_breakdown(inn: dict) -> dict:
    """Innings-level extras breakdown from a Grassroots innings object.

    GR carries the full split at innings level (verified live against the
    /scores/* payload): `wideBalls`, `noBalls`, `byesRuns`, `legByesRuns` and
    `penalties`, which sum to `totalExtras`. An older note in sync.py claimed
    only the combined total was available and the breakdown lived on the
    ball-by-ball `/balls` endpoint — that was wrong; the split is on this
    payload, so no extra fetch is needed. Each component is nullable and the
    frontend shows only the non-zero ones, in the same Wd/NB/LB/B/PR order
    play.cricket uses.
    """
    return {
        "wides": inn.get("wideBalls"),
        "no_balls": inn.get("noBalls"),
        "byes": inn.get("byesRuns"),
        "leg_byes": inn.get("legByesRuns"),
        "penalties": inn.get("penalties"),
    }


async def _live_merge_redirects(db: AsyncSession, org_id) -> dict[str, uuid.UUID]:
    """``{removed player id (lower-case str): kept player id}`` for the club's merges
    that have not been undone, chains followed to the final keeper and redirects to a
    player who is gone left out (the same rule sync applies). Best effort: a failure
    only means a merged player is not linked, so it runs in a savepoint and never
    raises."""
    try:
        async with db.begin_nested():
            res = await db.execute(
                text("SELECT removed_player_id::text, keep_player_id::text FROM merge_logs "
                     "WHERE org_id = :org AND undone_at IS NULL "
                     "AND removed_player_id IS NOT NULL AND keep_player_id IS NOT NULL"),
                {"org": str(org_id)},
            )
            raw = {r[0].lower(): r[1].lower() for r in res.fetchall()}
            resolved: dict[str, str] = {}
            for removed, target in raw.items():
                seen = {removed}
                while target in raw and target not in seen:
                    seen.add(target)
                    target = raw[target]
                if target != removed:
                    resolved[removed] = target
            live, _gone = await merge_redirects.drop_dangling(db, resolved)
        return {k: uuid.UUID(v) for k, v in live.items()}
    except Exception:
        logger.exception("merge_logs lookup failed for scorecard link resolution")
        return {}


def _looks_redacted(name: Optional[str]) -> bool:
    """True for a name that carries no real information — blank, or CA's
    literal asterisk-redaction placeholder for a privacy-protected participant."""
    cleaned = (name or "").strip()
    return not cleaned or set(cleaned) == {"*"}


def _score_name_key(n: str) -> tuple[str, str]:
    """(surname, first_initial): handles "Baker, Daniel" (DB format) vs
    "D Baker" (GR playerShortName). The fallback for when GR's participant GUID
    for a match matches nothing stored: CA is known to issue a different GUID
    for the same real person across a MyCricket/PlayHQ migration boundary."""
    n = (n or "").strip()
    if "," in n:
        parts = n.split(",", 1)
        surname = parts[0].strip().lower()
        first = parts[1].strip()
        return (surname, first[0].lower() if first else "")
    words = n.split()
    if not words:
        return ("", "")
    return (words[-1].lower(), words[0][0].lower() if words[0] else "")


async def _club_link_resolver(db: AsyncSession, club: Optional[Organisation],
                              pid_to_name: dict[str, str], exclude_ids=frozenset()):
    """Build ``(resolve, id_to_display)`` for one club's players.

    ``resolve(pid_str, name)`` says which of ``club``'s players (if any) a
    Grassroots participant is: purely for a hyperlink, never for deciding a
    row's stats or which team it is on. Tries the literal id, then the stored
    raw GUID, then a followed merge, then an explicit admin-recorded name alias
    (a rename, see services/player_aliases.py), then the team sheet's full name
    held by one player, then a loose surname-and-initial match for the ordinary
    GUID-mismatch case.

    ``pid_to_name`` is read at call time, so the caller may fill it after this
    returns. Ids in ``exclude_ids`` are never returned (a player the club hides
    from this viewer).

    Used for the viewing club's own side and, when the other side is also a
    BetterCricket club, for theirs.
    """
    player_rows = []
    alias_map: dict[str, str] = {}
    merged_redirect: dict[str, uuid.UUID] = {}
    normalise_name_key = short_name_alias = None
    if club:
        # `Player.display_name` is a Python @property (display_name_override
        # or name), not a mapped column: select the two real columns behind it.
        player_res = await db.execute(
            select(Player.id, Player.grassroots_id, Player.display_name_override, Player.name)
            .where(Player.organisation_id == club.id)
        )
        player_rows = [r for r in player_res.all() if r[0] not in exclude_ids]
        from app.services.player_aliases import normalise_name_key, org_alias_map, short_name_alias
        alias_map = await org_alias_map(db, club.id)
        # A merged-away player's id (the raw CA GUID, or uuid5(org, guid)) is
        # still what a team sheet carries. Sync follows merge_logs for it; the
        # card has to as well, or a merged player reads as a FILL-IN.
        merged_redirect = await _live_merge_redirects(db, club.id)
    known_ids: set = {r[0] for r in player_rows}
    guid_to_pid: dict[str, uuid.UUID] = {r[1]: r[0] for r in player_rows if r[1]}
    id_to_display: dict[uuid.UUID, str] = {r[0]: (r[2] or r[3]) for r in player_rows}
    id_by_str: dict[str, uuid.UUID] = {str(r[0]): r[0] for r in player_rows}
    # (surname, first initial) is ambiguous at any club with two "A Taylor"s:
    # keep every holder of the key and only link when exactly one has it,
    # rather than silently picking whichever row came first.
    nk_holders: dict[tuple, set] = {}
    for _pid, _guid, _override, _name in player_rows:
        _dname = _override or _name
        if _dname and not _looks_redacted(_dname):
            nk_holders.setdefault(_score_name_key(_dname), set()).add(_pid)
    nk_to_pid: dict[tuple, uuid.UUID] = {k: next(iter(v)) for k, v in nk_holders.items() if len(v) == 1}
    # The team sheet carries the full name even where the batting row only has
    # an initial, and a full name held by one player beats an initial.
    full_to_pid = participant_names.unique_by_full_name(
        [(r[0], r[2] or r[3]) for r in player_rows])

    def resolve(pid_str: str, name: str) -> Optional[uuid.UUID]:
        try:
            pid = uuid.UUID(pid_str)
        except (TypeError, ValueError):
            pid = None
        if pid is not None and pid in known_ids:
            return pid
        if pid_str in guid_to_pid:
            return guid_to_pid[pid_str]
        if merged_redirect and pid_str:
            kept = merged_redirect.get(pid_str.lower())
            if kept is None and club is not None:
                kept = merged_redirect.get(str(uuid.uuid5(uuid.UUID(str(club.id)), pid_str)))
            if kept is not None and kept in known_ids:
                return kept
        if name and alias_map:
            alias_pid = alias_map.get(normalise_name_key(name))
            if alias_pid:
                return id_by_str.get(alias_pid)
            alias_pid = short_name_alias(alias_map, name)
            if alias_pid:
                return id_by_str.get(alias_pid)
        roster_name = pid_to_name.get(pid_str)
        if roster_name and participant_names.looks_full(roster_name):
            full_pid = full_to_pid.get(participant_names.full_name_key(roster_name))
            if full_pid is not None:
                return full_pid
        if name and not _looks_redacted(name):
            cand = nk_to_pid.get(_score_name_key(name))
            # The team sheet gave a full name that matched nobody. A player who
            # shares only the surname and initial (Angus for Ashton Taylor) is a
            # different person, so the loose match needs a compatible given name.
            if cand is not None and roster_name and participant_names.looks_full(roster_name) \
                    and not participant_names.first_names_compatible(roster_name, id_to_display.get(cand)):
                return None
            return cand
        return None

    return resolve, id_to_display


async def _other_bettercricket_club(db: AsyncSession, owner_id, viewing_club: Optional[Organisation]):
    """The BetterCricket club behind the other side of a fixture, when it has a
    live public site: our ``organisations.id`` IS the CA organisation GUID, so a
    team's ``owningOrganisation.id`` names it exactly. None for a club we do not
    hold, the viewing club itself (an in-house game), or one whose public pages
    are off (inactive, archived, BetterStats not live, or behind a PIN), since a
    link there would only land on a closed page."""
    if not owner_id:
        return None
    try:
        oid = uuid.UUID(str(owner_id))
    except (TypeError, ValueError):
        return None
    if viewing_club is not None and oid == viewing_club.id:
        return None
    from sqlalchemy.orm import selectinload
    from app.auth.modules import org_core_live
    club = (await db.execute(
        select(Organisation).where(Organisation.id == oid)
        .options(selectinload(Organisation.module_subscriptions))
    )).scalar_one_or_none()
    if club is None or not club.slug or not club.is_active or club.archived_at is not None \
            or club.password_protected or not org_core_live(club):
        return None
    return club


def _classify_unlinked_name(raw_name: Optional[str], batting_position=None) -> tuple[str, bool, bool]:
    """Classify a player row with no resolvable `players` id.

    Two situations look identical at the code level (no linkable player) but
    read very differently to a club: a genuine fill-in (a borrowed player —
    GR gives their real name, just not one of ours) keeps that name and gets
    a FILL-IN badge; a CA-redacted participant (junior privacy protection —
    GR's `playerShortName` comes back as a literal string of asterisks, no
    real name recoverable anywhere in the feed) shows as "********" as-is —
    the convention clubs already recognise — with no badge, since "Fill-In"
    would misrepresent an unknown identity as a known-but-unregistered one.

    Returns (display_name, is_fill_in, is_redacted).
    """
    cleaned = (raw_name or "").strip()
    if not cleaned or set(cleaned) == {"*"}:
        return "********", False, True
    if cleaned.lower() == "unknown":
        return (f"Fill-In (#{batting_position})" if batting_position else "Fill-In"), True, False
    return cleaned, True, False


async def _gr_scorecard_response(game_id: str) -> Optional[dict]:
    """Full both-teams scorecard for a live / not-yet-synced match, built directly
    from Grassroots. Returns None when GR has nothing for this id (truly unknown).

    Same response shape as the DB path (get_scorecard) so the frontend renders it
    identically — DB-first, Grassroots only when we don't hold the match.
    """
    from app.services.grassroots_scores_client import get_match_scorecard
    gr = await get_match_scorecard(game_id)
    if not gr:
        return None

    teams = gr.get("teams") or []
    team_name: dict[str, str] = {}
    home_team = away_team = None
    for t in teams:
        tid = (t.get("id") or "").lower()
        nm = t.get("displayName") or t.get("name")
        if tid:
            team_name[tid] = nm
        if t.get("isHome"):
            home_team = nm
        else:
            away_team = nm

    played_at = None
    for sched in (gr.get("matchSchedule") or []):
        iso = sched.get("startDateTime") or ""
        if iso:
            played_at = iso[:10]
            break
    grade = gr.get("grade") or {}
    _DNB = {"absent", "did not bat", "dnb"}

    batting: list[dict] = []
    bowling: list[dict] = []
    fow: list[dict] = []
    innings_totals: dict[int, dict] = {}
    for inn in (gr.get("innings") or []):
        inn_num = inn.get("inningsOrder") or inn.get("inningsNumber") or 1
        keeper_names = _innings_keeper_names(inn.get("fielding") or [])
        bt_id = str(inn.get("battingTeamId") or "").lower()
        innings_totals[inn_num] = {
            "runs": inn.get("runsScored"),
            "wickets": inn.get("numberOfWicketsFallen"),
            "extras": inn.get("totalExtras"),
            "extras_breakdown": _extras_breakdown(inn),
            "overs": inn.get("oversBowled"),
            "batting_team": team_name.get(bt_id),
        }
        for row in (inn.get("batting") or []):
            dt_id = row.get("dismissalTypeId") or 0
            dt_long = row.get("dismissalType") or ""
            is_dnb = dt_long.lower() in _DNB
            if dt_id == 0 and not is_dnb:
                continue
            batting.append({
                "innings_number": inn_num,
                "player_id": None,
                "player_name": row.get("playerShortName") or "Unknown",
                "runs": None if is_dnb else (row.get("runsScored") or 0),
                "balls": None if is_dnb else (row.get("ballsFaced") or 0),
                "fours": None if is_dnb else (row.get("foursScored") or 0),
                "sixes": None if is_dnb else (row.get("sixesScored") or 0),
                "strike_rate": _to_float(row.get("strikeRate")),
                "dismissal_type": None if is_dnb else (row.get("dismissalText") or dt_long.lower() or None),
                "caught_behind": dt_long == "Caught" and _caught_by_keeper(row.get("dismissalText") or "", keeper_names),
                "not_out": dismissal.is_not_out(dt_id, dt_long),
                "did_not_bat": is_dnb,
                "batting_position": row.get("batOrder"),
            })
        for row in (inn.get("bowling") or []):
            bowling.append({
                "innings_number": inn_num,
                "player_id": None,
                "player_name": row.get("playerShortName") or "Unknown",
                "overs": row.get("oversBowled"),
                "maidens": row.get("maidensBowled"),
                "runs": row.get("runsConceded"),
                "wickets": row.get("wicketsTaken"),
                "wides": row.get("wideBalls"),
                "no_balls": row.get("noBalls"),
                "economy": _to_float(row.get("economy")),
            })
        for row in (inn.get("fallOfWickets") or []):
            wkt = row.get("order")
            if wkt is None:
                continue
            fow.append({
                "innings_number": inn_num,
                "wicket_number": wkt,
                "score_at_fall": row.get("runs"),
                "overs_at_fall": None,
                "player_name": row.get("playerShortName"),
                "player_id": None,
            })

    return {
        "id": game_id,
        "home_team": home_team,
        "away_team": away_team,
        "played_at": played_at,
        "result": None,
        "winning_team": None,
        # A live/unsynced Grassroots game isn't in our DB, so there's no org to
        # resolve — the page just keeps the default theme.
        "organisation_id": None,
        "result_text": (gr.get("matchSummary") or {}).get("resultText"),
        "grade": {"id": grade.get("id"), "name": grade.get("name"), "raw_name": grade.get("name")} if grade.get("id") else None,
        "season": None,
        "innings_totals": innings_totals,
        "batting": batting,
        "bowling": bowling,
        "opp_batting": [],
        "opp_bowling": [],
        "fielding": [],
        "fall_of_wickets": fow,
        "partnerships": [],
        "live": True,
    }


def _manual_opp_from_payload(payload: dict, innings_totals: dict) -> tuple[list[dict], list[dict]]:
    """Opposition batting/bowling rows for a manually-uploaded scorecard.

    A manual game built by the AI scorecard upload stores the full both-team card in
    `extracted_payload`. Our own players come from the manual_* tables (already in
    batting_flat / bowling_flat); this reads only the OPPOSITION half (player_id stays
    None) so the match view shows both sides, and fills in each innings' team name and
    the opposition totals on innings_totals.
    """
    opp_batting: list[dict] = []
    opp_bowling: list[dict] = []
    for inn in (payload.get("innings") or []):
        try:
            n = int(inn.get("innings_number") or 1)
        except (TypeError, ValueError):
            n = 1
        meta = innings_totals.setdefault(n, {"runs": 0, "wickets": 0, "extras": 0})
        if inn.get("batting_team"):
            meta["batting_team"] = inn["batting_team"]
        extras = inn.get("extras") or {}
        # Effective extras: the recorded total, else the sum of the itemised
        # parts — the same rule scorecard_ocr's reconcile and the hand-entry
        # path (`_merge_manual_innings`) use, so the value subtracted below
        # matches what the frontend renders in the extras row.
        ex_total = extras.get("total")
        if ex_total is None:
            _parts = [extras.get(k) for k in ("byes", "leg_byes", "wides", "no_balls", "penalty")]
            ex_total = sum(p or 0 for p in _parts) if any(p is not None for p in _parts) else None
        if ex_total is not None:
            meta["extras"] = ex_total
        # Extras breakdown + innings overs from the uploaded card. scorecard_ocr
        # stores byes/leg_byes/wides/no_balls/penalty per innings (note the
        # singular `penalty` key here — normalise it to the `penalties` the GR
        # path emits) plus the innings overs.
        _mb = {
            "wides": extras.get("wides"),
            "no_balls": extras.get("no_balls"),
            "byes": extras.get("byes"),
            "leg_byes": extras.get("leg_byes"),
            "penalties": extras.get("penalty"),
        }
        if any(v is not None for v in _mb.values()):
            meta["extras_breakdown"] = _mb
        if inn.get("overs") is not None:
            meta["overs"] = inn.get("overs")
        if not inn.get("is_our_team"):
            # Opposition batted → their batters are the opp card; the bowling rows in
            # this innings are OURS (already in bowling_flat).
            if inn.get("total_runs") is not None:
                # total_runs is the FULL innings total (bat runs + extras).
                # Store bat-only so the frontend's `runs + extras` reconstructs
                # it exactly rather than double-counting the extras (the v8.60.1
                # contract; mirrors `_merge_manual_innings`).
                extras_now = meta.get("extras") or 0
                meta["runs"] = max(0, inn["total_runs"] - extras_now)
            if inn.get("total_wickets") is not None:
                meta["wickets"] = inn["total_wickets"]
            for b in (inn.get("batting") or []):
                opp_batting.append({
                    "innings_number": n,
                    "player_id": None,
                    "player_name": b.get("name"),
                    "runs": b.get("runs"),
                    "balls": b.get("balls"),
                    "fours": b.get("fours"),
                    "sixes": b.get("sixes"),
                    "dismissal_type": b.get("dismissal_text") or b.get("how_out"),
                    "caught_behind": None,
                    "not_out": bool(b.get("not_out")),
                    "did_not_bat": bool(b.get("did_not_bat")),
                    "batting_position": b.get("position"),
                })
        else:
            # We batted → the bowling rows are the OPPOSITION's bowlers.
            for b in (inn.get("bowling") or []):
                opp_bowling.append({
                    "innings_number": n,
                    "player_id": None,
                    "player_name": b.get("name"),
                    "overs": b.get("overs"),
                    "maidens": b.get("maidens"),
                    "runs": b.get("runs"),
                    "wickets": b.get("wickets"),
                    "wides": b.get("wides"),
                    "no_balls": b.get("no_balls"),
                    "economy": None,
                })
    return opp_batting, opp_bowling


def _merge_manual_innings(rows, innings_totals: dict, our_name: Optional[str], opp_name: Optional[str]) -> None:
    """Fold a hand-entered game's `manual_innings` rows into innings_totals.

    Covers the three hand-entry additions (migration 310): the innings side
    label, per-innings extras, and the opposition innings' own total. Disjoint
    from `_manual_opp_from_payload` by construction — a photo upload has no
    manual_innings rows and a hand-entered game has no extracted_payload — so
    the two never both fire on one game.

    The frontend renders an innings as `innings_totals.runs + extras`, so a
    recorded FULL total is stored bat-only (total − extras) to keep the extras
    from being counted twice; `wickets` is read directly when `runs` is set.
    """
    for mi in rows:
        n = mi.innings_number or 1
        meta = innings_totals.setdefault(n, {"runs": 0, "wickets": 0, "extras": 0, "team": None})

        if mi.batting_side == "us" and our_name:
            meta["batting_team"] = our_name
        elif mi.batting_side == "opposition" and opp_name:
            meta["batting_team"] = opp_name

        # Extras: itemised parts win; else a single recorded total; else keep
        # whatever the base loop derived from our bowlers' wides + no-balls.
        itemised = [mi.byes, mi.leg_byes, mi.wides, mi.no_balls, mi.penalty]
        if any(v is not None for v in itemised):
            meta["extras"] = sum(v or 0 for v in itemised)
            meta["extras_breakdown"] = {
                "wides": mi.wides,
                "no_balls": mi.no_balls,
                "byes": mi.byes,
                "leg_byes": mi.leg_byes,
                "penalties": mi.penalty,
            }
        elif mi.extras_total is not None:
            meta["extras"] = mi.extras_total

        # A recorded innings total (the opposition side, whose batters can't be
        # itemised here) is the FULL total. Store bat-only so runs + extras
        # reconstructs it exactly.
        if mi.total_runs is not None:
            extras_now = meta.get("extras") or 0
            meta["runs"] = max(0, mi.total_runs - extras_now)
        if mi.total_wickets is not None:
            meta["wickets"] = mi.total_wickets
        if mi.overs is not None:
            meta["overs"] = float(mi.overs)


def _team_key(name: Optional[str]) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", (name or "").lower()).split())


def _manual_side_names(game, org) -> tuple[str, str]:
    """The names a hand-entered game's two sides are shown under: ours, theirs.

    A club often plays under a team name that is not the club's own
    ("Portland Over 60s" at Hamilton Veterans Cricket Club), and the match
    records that name as its home or away side. Our innings is labelled with
    the side the MATCH calls ours, never the club's name: the page places each
    innings under a home/away team by matching these names, so a label the
    match does not use cannot be placed and the header filed our score under
    the opposition's heading.

    Ours is whichever of home/away is not the opposition. Where the opposition
    field matches neither (a different spelling), the side sharing a word with
    the club's own name is ours; failing that, the club's name is used as
    before.
    """
    home = (game.home_team or "").strip()
    away = (game.away_team or "").strip()
    opp = (getattr(game, "opposition", None) or "").strip()
    club = ((org.name if org else None) or "").strip()

    ours = theirs = None
    if opp and home and away:
        if _team_key(opp) == _team_key(away):
            ours, theirs = home, away
        elif _team_key(opp) == _team_key(home):
            ours, theirs = away, home
    if ours is None and home and away and club:
        club_words = set(_team_key(club).split()) - _GENERIC_SIDE_WORDS
        h = len(club_words & set(_team_key(home).split()))
        a = len(club_words & set(_team_key(away).split()))
        if h != a:
            ours, theirs = (home, away) if h > a else (away, home)
    if ours is None and opp and (home or away) and not (home and away):
        single = home or away
        if _team_key(single) != _team_key(opp):
            ours, theirs = single, opp
    return (ours or club or home or "Our team"), (theirs or opp or away or "Opposition")


# Words every club in a competition shares, so sharing one says nothing about
# which side is ours. The mirror of MatchScorecard.jsx's GENERIC_TEAM_WORDS.
_GENERIC_SIDE_WORDS = {
    "the", "and", "of", "cc", "cricket", "club", "team", "association", "senior",
    "seniors", "junior", "juniors", "men", "mens", "women", "womens", "grade",
    "division", "over", "under", "veterans", "vets", "masters", "xi",
}


async def _viewing_club(db: AsyncSession, game, hint: str) -> Optional[Organisation]:
    """The club named by ``hint`` (organisation id or slug) when it played in
    this synced game, else None.

    Played in it means the game names the club as its home or away organisation,
    or, for a row written before those columns were filled, the club's name is on
    a side AND one of the club's own players has an appearance in it. A club that
    merely shares a word with a team ("North" for "North Beach") never qualifies.
    """
    club = None
    try:
        club = await db.get(Organisation, uuid.UUID(hint))
    except (ValueError, TypeError):
        club = (await db.execute(
            select(Organisation).where(Organisation.slug == hint.lower())
        )).scalar_one_or_none()
    if club is None:
        return None
    if club.id in (game.home_org_id, game.away_org_id):
        return club
    side = fixture_side(club, game.home_team, game.away_team, game.home_org_id, game.away_org_id)
    if side is None:
        return None
    played = await db.scalar(text(
        "SELECT 1 FROM game_appearances ga JOIN players p ON p.id = ga.player_id "
        "WHERE ga.game_id = :gid AND p.organisation_id = :org LIMIT 1"
    ), {"gid": game.id, "org": club.id})
    return club if played else None


def _result_for_club(game, club: Organisation) -> Optional[str]:
    """WIN / LOSS / DRAW as ``club`` saw it. ``games.result`` is the verdict of
    whichever club synced the fixture first, so the other club reads it
    backwards. The winning team's name is neutral and is judged against this
    club's own side; the stored result is flipped only when that is not enough."""
    side = fixture_side(club, game.home_team, game.away_team, game.home_org_id, game.away_org_id)
    won = (game.winning_team or "").strip()
    if won and side:
        ours = game.home_team if side == "home" else game.away_team
        theirs = game.away_team if side == "home" else game.home_team
        if won == (ours or "").strip():
            return "WIN"
        if won == (theirs or "").strip():
            return "LOSS"
    if game.result in ("WIN", "LOSS") and club.id not in (game.home_org_id, game.away_org_id) \
            and (game.home_org_id or game.away_org_id):
        return "LOSS" if game.result == "WIN" else "WIN"
    return game.result


@router.get("/{game_id}/scorecard")
async def get_scorecard(
    game_id: str,
    db: AsyncSession = Depends(get_db),
    viewer: User | None = Depends(get_optional_user),
    org_param: Optional[str] = Query(
        None, alias="org",
        description=(
            "The club the visitor is browsing from (organisation id or slug). A "
            "fixture between two synced clubs is one row filed under whichever "
            "club synced it first, so without this the page is always read from "
            "that club's side. Honoured only for a club that played in the game."
        ),
    ),
):
    # A route body called directly (the verification suites do) is handed the
    # Query default object, not a value.
    org_hint = org_param.strip() if isinstance(org_param, str) and org_param.strip() else None
    game = await db.get(Game, uuid.UUID(game_id))
    is_manual = False
    if not game:
        manual = await db.get(ManualGame, uuid.UUID(game_id))
        if not manual:
            # Not in our DB → live or never-synced. Build the card from Grassroots
            # (DB-first, GR-fallback). 404 only if GR doesn't know it either.
            gr_card = await _gr_scorecard_response(game_id)
            if gr_card is None:
                raise HTTPException(status_code=404, detail="Game not found")
            return gr_card
        game = manual
        is_manual = True

    grade = await db.get(Grade, game.grade_id) if game.grade_id else None
    season = await db.get(Season, grade.season_id) if grade else None
    org = await db.get(Organisation, season.organisation_id) if season else None
    if org is None and is_manual and game.organisation_id:
        # A manual game can legitimately have no grade (Grade is optional on
        # Upload Scorecard) but always carries its own organisation_id — don't
        # derive the org through grade_id for one (see the v_effective_games
        # note in CLAUDE.md). Resolving it here also themes the page and honours
        # the club's fill-in setting for grade-less uploads.
        org = await db.get(Organisation, game.organisation_id)
    # A fill-in's runs/wickets always show on the batting/bowling card (no
    # toggle). Whether their name also shows in the lower-stakes partnerships
    # and fielding cards is the club's own call (migration 147) — default on.
    include_fillins_stats = bool(org.include_fill_ins_in_stats) if org else True

    # A club that hides its juniors also hides their scorecards from the public:
    # a junior match reads as absent, the way a hidden player's profile does.
    if org is not None and game.grade_id:
        hiding = await public_junior_hiding(db, viewer, org.id, with_players=False)
        if hiding.active and game.grade_id in hiding.grade_ids:
            raise HTTPException(status_code=404, detail="Game not found")

    # Read the card from the side of the club the visitor came from. The owning
    # club (above) is only whoever synced a shared fixture first; the junior
    # hiding check ran against it on purpose, so the other club cannot be used
    # to look at a match the owner hides.
    viewing_org = None
    if org_hint and not is_manual:
        viewing_org = await _viewing_club(db, game, org_hint)
        if viewing_org is not None and (org is None or viewing_org.id != org.id):
            org = viewing_org
            include_fillins_stats = bool(org.include_fill_ins_in_stats)
        else:
            viewing_org = None

    # Manual and synced child models share the same field names, so we just
    # pick which model to query against based on the game's provenance.
    BI = ManualBattingInnings if is_manual else BattingInnings
    BS = ManualBowlingSpell if is_manual else BowlingSpell
    FS = ManualFieldingStat if is_manual else FieldingStat
    game_fk = BI.manual_game_id if is_manual else BI.game_id

    batting_res = await db.execute(
        select(BI, Player)
        .outerjoin(Player, Player.id == BI.player_id)
        .where(game_fk == game.id)
        .order_by(BI.innings_number, BI.batting_position)
    )
    batting_rows = batting_res.all()

    bowling_res = await db.execute(
        select(BS, Player)
        .outerjoin(Player, Player.id == BS.player_id)
        .where((BS.manual_game_id if is_manual else BS.game_id) == game.id)
        # Within an innings, the order the spells were recorded in: the
        # hand-entry form and a CSV import both write bowlers in the order they
        # bowled (the CSV by its bowling_order column), so the id is that order.
        .order_by(BS.innings_number, BS.id)
    )
    bowling_rows = bowling_res.all()

    fielding_res = await db.execute(
        select(FS, Player)
        .outerjoin(Player, Player.id == FS.player_id)
        .where((FS.manual_game_id if is_manual else FS.game_id) == game.id)
    )
    fielding_rows = fielding_res.all()

    # Per-innings meta for a hand-entered manual game (migration 310): the
    # innings side label, its extras, and the opposition innings' own total.
    manual_innings_rows = []
    if is_manual:
        manual_innings_rows = (await db.execute(
            select(ManualInnings)
            .where(ManualInnings.manual_game_id == game.id)
            .order_by(ManualInnings.innings_number)
        )).scalars().all()

    # Build innings summary map (totals per innings)
    innings_meta: dict[int, dict] = {}
    for bi, p in batting_rows:
        n = bi.innings_number or 1
        if n not in innings_meta:
            innings_meta[n] = {"batting_team": None, "bowling_team": None}

    batting_flat = [
        {
            "innings_number": bi.innings_number or 1,
            "player_id": str(bi.player_id) if bi.player_id else None,
            "player_name": p.display_name if p else None,
            "runs": bi.runs,
            "balls": bi.balls,
            "fours": bi.fours,
            "sixes": bi.sixes,
            # Derived from this row's own runs and balls: nothing writes
            # batting_innings.strike_rate for a synced innings, so reading the
            # column left the column blank whenever the live Grassroots rebuild
            # below could not run. A stored figure (a hand-entered manual
            # innings) is the fallback. See services/rate_coverage.py.
            "strike_rate": rc.innings_strike_rate(bi.runs, bi.balls, bi.strike_rate),
            "dismissal_type": bi.dismissal_type,
            # Carried on BOTH tables now (migration 291). It used to be
            # synced-only, and reading it off a manual row raised
            # AttributeError and took the whole endpoint down with a 500 — an
            # uploaded card could be listed on the Games page and never
            # opened. It is a real column on both sides, so the branch is
            # gone. NULL still means the card does not say, which every reader
            # treats as a plain catch; the AI scorecard reader sets none, and
            # a source that genuinely records the keeper's catch does.
            "caught_behind": bi.caught_behind,
            "not_out": bi.not_out,
            "batting_position": bi.batting_position,
            "did_not_bat": bool(bi.did_not_bat),
        }
        for bi, p in batting_rows
    ]

    bowling_flat = [
        {
            "innings_number": bs.innings_number or 1,
            "player_id": str(bs.player_id) if bs.player_id else None,
            "player_name": p.display_name if p else None,
            "overs": float(bs.overs) if bs.overs is not None else None,
            "maidens": bs.maidens,
            "runs": bs.runs,
            "wickets": bs.wickets,
            "wides": bs.wides,
            "no_balls": bs.no_balls,
            "economy": float(bs.economy) if bs.economy is not None else None,
        }
        for bs, p in bowling_rows
    ]

    fielding_flat = []
    for fs, p in fielding_rows:
        if ((fs.catches or 0) + (fs.catches_wk or 0)
                + (fs.run_outs or 0) + (fs.stumpings or 0)) <= 0:
            continue
        if fs.player_id:
            fielding_flat.append({
                "player_id": str(fs.player_id),
                "player_name": p.display_name if p else None,
                "catches": fs.catches,
                "catches_wk": fs.catches_wk,
                "run_outs": fs.run_outs,
                "stumpings": fs.stumpings,
            })
        elif include_fillins_stats and fs.player_name:
            _disp_name, _is_fi, _is_red = _classify_unlinked_name(fs.player_name, None)
            fielding_flat.append({
                "player_id": None,
                "player_name": _disp_name,
                "catches": fs.catches,
                "catches_wk": fs.catches_wk,
                "run_outs": fs.run_outs,
                "stumpings": fs.stumpings,
                "is_fill_in": _is_fi,
                "is_redacted": _is_red,
            })
        # else: toggle off, or no name captured at sync time — the row is
        # silently omitted, matching pre-migration-146 behaviour.

    # Derive innings totals from batting data for the summary strip
    innings_totals: dict[int, dict] = {}
    for row in batting_flat:
        if row["did_not_bat"]:
            continue
        n = row["innings_number"]
        if n not in innings_totals:
            innings_totals[n] = {"runs": 0, "wickets": 0, "extras": 0, "team": None}
        innings_totals[n]["runs"] += row["runs"] or 0
        if not row["not_out"] and row["dismissal_type"]:
            innings_totals[n]["wickets"] += 1

    # Add extras (wides + no-balls) from bowling per innings
    for row in bowling_flat:
        n = row["innings_number"]
        if n not in innings_totals:
            innings_totals[n] = {"runs": 0, "wickets": 0, "extras": 0, "team": None}
        innings_totals[n].setdefault("extras", 0)
        innings_totals[n]["extras"] += (row["wides"] or 0) + (row["no_balls"] or 0)

    # Fall of wickets + partnerships read through the v_effective_* views, so an
    # uploaded manual card (manual_fall_of_wickets / manual_partnerships) shows them
    # too. Manual opposition batting/bowling still comes from extracted_payload below.
    fow = await get_game_fall_of_wickets(db, game.id, str(org.id) if org else None)
    partnerships = await get_game_partnerships(db, game.id, str(org.id) if org else None)
    # batterN_name already falls back to the raw fill-in/redacted GR name (see
    # get_game_partnerships) whenever batterN_id is NULL — strip it back out
    # if the club has the toggle off, else classify it the same way a
    # batting/bowling fill-in row is (real name + badge vs literal "********").
    for pt in partnerships:
        for _id_key, _name_key_, _fi_key, _red_key in (
            ("batter1_id", "batter1_name", "batter1_is_fill_in", "batter1_is_redacted"),
            ("batter2_id", "batter2_name", "batter2_is_fill_in", "batter2_is_redacted"),
        ):
            if pt.get(_id_key):
                continue
            if not include_fillins_stats or not pt.get(_name_key_):
                pt[_name_key_] = None
                continue
            _disp_name, _is_fi, _is_red = _classify_unlinked_name(pt[_name_key_], None)
            pt[_name_key_] = _disp_name
            pt[_fi_key] = _is_fi
            pt[_red_key] = _is_red

    # Live-fetch the match scorecard from Grassroots. When it's available (true
    # for effectively every non-manual game — GR's /scores/* endpoint reaches
    # back to the 1970s), it is the single source of truth for BOTH teams:
    # every displayed stat and innings total below comes straight from it, not
    # from summing whatever we happen to have already stored. Our own
    # `players` table is consulted only to attach a `player_id` link to a name
    # for hyperlinking through to a profile — never to decide what a row's
    # numbers are or which team it belongs to. (Previously a player already
    # registered with our club — including one who turned out as a guest for
    # the OTHER side that day — got merged onto our own card purely because
    # their GUID existed somewhere in our `players` table, corrupting that
    # innings' total; team membership must come from the match's own roster,
    # not from "is this id ours anywhere, ever".)
    #
    # The DB-sourced batting_flat/bowling_flat/innings_totals built above stay
    # untouched until every row below has been built successfully — only then
    # do they get swapped in. So a GR outage, or any exception in this block,
    # leaves the page showing our last-synced copy instead of erroring out.
    opp_batting: list[dict] = []
    opp_bowling: list[dict] = []

    try:
        if is_manual:
            raise RuntimeError("skip-gr-fetch-for-manual-game")
        from app.services.grassroots_scores_client import get_match_scorecard
        gr_data = await get_match_scorecard(str(game.id))
        if gr_data:
            _DNB = {"absent", "did not bat", "dnb"}

            # Match on (surname, first_initial) — handles "Baker, Daniel" (DB
            # format) vs "D Baker" (GR playerShortName). Also the fallback for
            # when GR's participant GUID for this match doesn't match anything
            # we have stored at all — CA is known to issue a different GUID
            # for the same real person across a MyCricket/PlayHQ migration
            # boundary, so id-only matching alone misses them.
            _name_key = _score_name_key

            # `org` can legitimately be unresolvable (see `include_fillins_stats`
            # above) — that only means no `players` row can ever be linked for
            # a hyperlink; it must never block rebuilding the card itself from
            # Grassroots, which needs no org lookup at all to be correct.
            # `Player.display_name` is a Python @property (display_name_override
            # or name), not a mapped column — it can't go inside select(...)
            # (doing so throws at request time, not at import/compile time,
            # which is how this got past a syntax check). Select the two real
            # columns behind it and compute the same fallback in Python.
            pid_to_name: dict[str, str] = {}
            _resolve_linked_id, id_to_display = await _club_link_resolver(db, org, pid_to_name)

            # Org name first word — the PRIMARY signal for which GR team is
            # ours: it's authoritative for "which real-world club is this",
            # unaffected by any stray data quality issue in stored rows.
            org_word = (org.name or "").lower().split()[0] if org and org.name else ""

            # Names we ALREADY have a stored batting/bowling row for on this
            # exact game (batting_rows/bowling_rows were queried further up,
            # independent of org/season resolution) — the FALLBACK signal,
            # used only when org_word can't be computed at all (org
            # unresolvable — happens, see the `org` guards above) or doesn't
            # match either team's GR name. It's a courser signal than
            # org_word and can be actively wrong: a player who once turned
            # out for this club but is on the OPPOSITION roster for this
            # specific match still has old per-game rows stored under us
            # (reported case: two of Pentagon-NBCCC's 11 players had prior
            # Applecross rows, which was enough for `any()`/`max()` to flip
            # the whole match onto their side — wrong team, wrong crest,
            # every one of their actual opposition teammates rendered as a
            # bogus "FILL-IN"). org_word doesn't have that failure mode, so
            # it must win whenever it's available and unambiguous.
            _existing_game_names: set = set()
            for _bi, _p in batting_rows:
                if _p and _p.display_name and not _looks_redacted(_p.display_name):
                    _existing_game_names.add(_name_key(_p.display_name))
            for _bs, _p in bowling_rows:
                if _p and _p.display_name and not _looks_redacted(_p.display_name):
                    _existing_game_names.add(_name_key(_p.display_name))

            # GR confirmed fields (via /scorecard/gr-debug):
            #   teams[]: players[], nonPlayingMembers[], id, displayName, name, owningOrganisation
            #   batting rows: participantId, playerShortName, batOrder, batInstance,
            #                 ballsFaced, foursScored, sixesScored, runsScored, battingMinutes,
            #                 strikeRate, dismissalTypeId, dismissalType, dismissalText,
            #                 isOnStrike, isOnNonStrike, highlight
            _teams_raw = gr_data.get("teams") or []

            # Pass 1: team id -> (display name, logo, members, DB-overlap count).
            # Logo field name isn't contractually documented on this endpoint —
            # same defensive fallback chain already used for the BetterSocials
            # match-import (`admin.py::build_team`) and confirmed on the
            # ladders endpoint (`ladders.py`) as `logoUrl`.
            gr_team_name_by_id: dict[str, str] = {}
            gr_team_logo_by_id: dict[str, str] = {}
            _team_members: dict[str, list] = {}
            _team_overlap: dict[str, int] = {}
            for _team in _teams_raw:
                _tid = (_team.get("id") or "").lower()
                if not _tid:
                    continue
                _members = (_team.get("players") or []) + (_team.get("nonPlayingMembers") or [])
                gr_team_name_by_id[_tid] = _team.get("displayName") or _team.get("name") or ""
                # The team object itself (a grade-level side, e.g. a sponsor
                # name) carries no logo — it's the parent club's, nested under
                # owningOrganisation.logoUrl (confirmed against a live payload).
                # The bare fallback keys are kept in case a differently-shaped
                # response ever puts it directly on the team.
                _owner = _team.get("owningOrganisation") or {}
                gr_team_logo_by_id[_tid] = (_owner.get("logoUrl") or _owner.get("logo") or
                                             _team.get("logoUrl") or _team.get("logo") or
                                             _team.get("imageUrl") or _team.get("image") or None)
                _team_members[_tid] = _members
                _team_overlap[_tid] = sum(
                    1 for _pl in _members
                    if _name_key(_pl.get("playerShortName") or _pl.get("displayName") or
                                 _pl.get("name") or "") in _existing_game_names
                )

            # Our own club's own uploaded logo (same precedence
            # social_rounds.py::_club_dict uses: an external URL if set, else
            # our own served endpoint if we hold the actual image bytes)
            # takes priority over GR's when this side is ours — a controlled,
            # always-available source beats an unconfirmed upstream field.
            _our_logo = None
            if org:
                _our_logo = org.logo_url or (f"/images/organisations/{org.id}/logo" if org.logo_data else None)

            # Pass 2: decide which team id is ours, org name first.
            # The team's owning organisation id is the exact answer (our
            # organisations.id is the CA org GUID); the first word of the club
            # name is not ("north" is in "North Beach" as well as "North
            # Perth"), so it only decides when no team names an owner.
            _our_tid = None
            if org:
                _our_tid = next(
                    (str(_t.get("id") or "").lower() for _t in _teams_raw
                     if str(((_t.get("owningOrganisation") or {}).get("id")) or "").lower() == str(org.id).lower()
                     and _t.get("id")),
                    None,
                )
            _owners_named = any(((_t.get("owningOrganisation") or {}).get("id")) for _t in _teams_raw)
            if _our_tid is None and org_word and not _owners_named:
                _our_tid = next(
                    (tid for tid, nm in gr_team_name_by_id.items() if org_word in nm.lower()),
                    None,
                )
            if _our_tid is None and any(_team_overlap.values()):
                _our_tid = max(_team_overlap, key=_team_overlap.get)

            # Pass 3: populate the roster sets now that "ours" is settled.
            # (pid_to_name is the dict both link resolvers read at call time.)
            opp_roster_pids: set[str] = set()
            our_team_roster_pids: set[str] = set()
            opp_pid_team: dict[str, str] = {}
            for _tid, _members in _team_members.items():
                _is_our_team = _tid == _our_tid
                for _pl in _members:
                    _pid = _pl.get("participantId") or _pl.get("id")
                    _name = (_pl.get("playerShortName") or _pl.get("displayName") or
                             _pl.get("name") or "")
                    if _pid and _name:
                        pid_to_name[_pid] = _name
                    if _is_our_team and _pid:
                        our_team_roster_pids.add(_pid)
                    elif not _is_our_team and _pid:
                        opp_roster_pids.add(_pid)
                        opp_pid_team[_pid] = _tid

            # The other side can be a BetterCricket club too. Its players then
            # have profiles of their own, so link them the same way ours are
            # linked, against THAT club's players only. Display only: no row
            # changes team or numbers, and a club hiding a player from this
            # viewer keeps them unlinked.
            opp_resolvers: dict[str, tuple] = {}
            opp_club_by_tid: dict[str, Organisation] = {}
            if _our_tid is not None:
                for _t in _teams_raw:
                    _tid = str(_t.get("id") or "").lower()
                    if not _tid or _tid == _our_tid:
                        continue
                    _other = await _other_bettercricket_club(
                        db, (_t.get("owningOrganisation") or {}).get("id"), org)
                    if _other is None:
                        continue
                    _hidden = set()
                    _hiding = await public_junior_hiding(db, viewer, _other.id)
                    if _hiding.enabled:
                        _hidden |= {uuid.UUID(x) for x in _hiding.player_ids}
                    if not await user_can_view_org_private(db, viewer, str(_other.id)):
                        _hidden |= set((await db.execute(
                            select(Player.id).where(Player.organisation_id == _other.id,
                                                    Player.is_public.is_(False))
                        )).scalars().all())
                    opp_resolvers[_tid] = await _club_link_resolver(db, _other, pid_to_name, _hidden)
                    opp_club_by_tid[_tid] = _other

            def _opp_link(pid_str: str, name: str) -> dict:
                """player_id / player_name for an opposition row: linked when the
                other side is a BetterCricket club and the participant is one of
                its players, else the plain unlinked row it always was."""
                _r = opp_resolvers.get(opp_pid_team.get(pid_str))
                if _r is not None:
                    _lid = _r[0](pid_str, name)
                    if _lid:
                        return {"player_id": str(_lid), "player_name": _r[1].get(_lid) or name}
                return {"player_id": None, "player_name": name}

            summary_teams = (gr_data.get("matchSummary") or {}).get("teams") or []
            home_name = next((t.get("displayName", "") for t in summary_teams if t.get("isHome") is True), "") or game.home_team or ""
            away_name = next((t.get("displayName", "") for t in summary_teams if t.get("isHome") is False), "") or game.away_team or ""
            _home_tid_gr = next((str(_t.get("id") or "").lower() for _t in _teams_raw if _t.get("isHome") is True), None)
            if _our_tid is not None and _home_tid_gr is not None:
                we_are_home = _our_tid == _home_tid_gr
            else:
                we_are_home = bool(org_word and game.home_team and org_word in game.home_team.lower())
            our_display_name = home_name if we_are_home else away_name
            opp_display_name = away_name if we_are_home else home_name

            new_batting: list[dict] = []
            new_bowling: list[dict] = []
            new_opp_batting: list[dict] = []
            new_opp_bowling: list[dict] = []
            new_innings_totals: dict[int, dict] = {}
            # Authoritative innings totals from GR innings objects (wickets/extras
            # only — `runs` is deliberately not read from here, see below).
            gr_inn_totals: dict[int, dict] = {}
            # How many batting rows actually contributed runs to each innings.
            # An innings CA never scored individually has none, which is the
            # one case the bat-only sum below cannot answer — see the
            # finalise loop.
            inn_bat_rows: dict[int, int] = {}
            all_seen_batting_pids: set[str] = set()
            our_inn_nums: list[int] = []
            opp_inn_nums: list[int] = []

            for inn in (gr_data.get("innings") or []):
                inn_num = inn.get("inningsOrder") or inn.get("inningsNumber") or 1
                keeper_names = _innings_keeper_names(inn.get("fielding") or [])
                bt_id = str(inn.get("battingTeamId") or "").lower()
                gr_inn_totals[inn_num] = {
                    "wickets": inn.get("numberOfWicketsFallen"),
                    "extras": inn.get("totalExtras"),
                    "runs_scored": inn.get("runsScored"),
                }
                inn_bat_rows.setdefault(inn_num, 0)
                _bt_is_ours = _our_tid is not None and bt_id == _our_tid
                (our_inn_nums if _bt_is_ours else opp_inn_nums).append(inn_num)
                new_innings_totals[inn_num] = {
                    "runs": 0,
                    "wickets": 0,
                    "extras": inn.get("totalExtras") or 0,
                    "extras_breakdown": _extras_breakdown(inn),
                    "overs": inn.get("oversBowled"),
                    "batting_team": gr_team_name_by_id.get(bt_id) or (our_display_name if _bt_is_ours else opp_display_name),
                    "logo_url": (_our_logo if _bt_is_ours else None) or gr_team_logo_by_id.get(bt_id),
                    # The club page this side links to: ours, or the other side's
                    # when it is a BetterCricket club with a live public site.
                    "club_slug": (org.slug if (_bt_is_ours and org) else
                                  (opp_club_by_tid[bt_id].slug if bt_id in opp_club_by_tid else None)),
                }

                for row in (inn.get("batting") or []):
                    pid_str = row.get("participantId")
                    if not pid_str:
                        continue
                    all_seen_batting_pids.add(pid_str)

                    dt_id = row.get("dismissalTypeId") or 0
                    dt_long = row.get("dismissalType") or ""
                    is_dnb = dt_long.lower() in _DNB
                    if dt_id == 0 and not is_dnb:
                        continue

                    # playerShortName is on each batting row (confirmed by gr-debug).
                    name = row.get("playerShortName") or pid_to_name.get(pid_str) or "Unknown"
                    # dismissalText is pre-formatted: "c S Aplin b W Dagg", "b W Dagg", etc.
                    dismissal_str = None if is_dnb else (row.get("dismissalText") or dt_long.lower() or None)
                    caught_behind = dt_long == "Caught" and _caught_by_keeper(row.get("dismissalText") or "", keeper_names)
                    base = {
                        "innings_number": inn_num,
                        "runs": None if is_dnb else (row.get("runsScored") or 0),
                        "balls": None if is_dnb else (row.get("ballsFaced") or 0),
                        "fours": None if is_dnb else (row.get("foursScored") or 0),
                        "sixes": None if is_dnb else (row.get("sixesScored") or 0),
                        "strike_rate": _to_float(row.get("strikeRate")),
                        "dismissal_type": dismissal_str,
                        "caught_behind": caught_behind,
                        "not_out": dismissal.is_not_out(dt_id, dt_long),
                        "batting_position": row.get("batOrder"),
                        "did_not_bat": is_dnb,
                    }

                    if pid_str in our_team_roster_pids:
                        linked_id = _resolve_linked_id(pid_str, name)
                        if linked_id:
                            new_batting.append({**base, "player_id": str(linked_id),
                                                 "player_name": id_to_display.get(linked_id) or name})
                        else:
                            # On our team's GR roster but not a registered player — a
                            # fill-in (borrowed player) or a CA-redacted junior.
                            _disp_name, _is_fi, _is_red = _classify_unlinked_name(name, row.get("batOrder"))
                            new_batting.append({**base, "player_id": None, "player_name": _disp_name,
                                                 "is_fill_in": _is_fi, "is_redacted": _is_red,
                                                 "grassroots_participant_id": pid_str if _is_fi else None})
                    else:
                        new_opp_batting.append({**base, **_opp_link(pid_str, name)})

                    if not is_dnb:
                        totals = new_innings_totals[inn_num]
                        totals["runs"] += base["runs"] or 0
                        inn_bat_rows[inn_num] = inn_bat_rows.get(inn_num, 0) + 1
                        if not base["not_out"] and base["dismissal_type"]:
                            totals["wickets"] += 1

                for row in (inn.get("bowling") or []):
                    pid_str = row.get("participantId")
                    if not pid_str:
                        continue
                    name = row.get("playerShortName") or pid_to_name.get(pid_str) or "Unknown"
                    base = {
                        "innings_number": inn_num,
                        "overs": row.get("oversBowled"),
                        "maidens": row.get("maidensBowled"),
                        "runs": row.get("runsConceded"),
                        "wickets": row.get("wicketsTaken"),
                        "wides": row.get("wideBalls"),
                        "no_balls": row.get("noBalls"),
                        "economy": _to_float(row.get("economy")),
                    }
                    if pid_str in our_team_roster_pids:
                        linked_id = _resolve_linked_id(pid_str, name)
                        if linked_id:
                            new_bowling.append({**base, "player_id": str(linked_id),
                                                 "player_name": id_to_display.get(linked_id) or name})
                        else:
                            _disp_name, _is_fi, _is_red = _classify_unlinked_name(name, None)
                            new_bowling.append({**base, "player_id": None, "player_name": _disp_name,
                                                 "is_fill_in": _is_fi, "is_redacted": _is_red,
                                                 "grassroots_participant_id": pid_str if _is_fi else None})
                    else:
                        new_opp_bowling.append({**base, **_opp_link(pid_str, name)})

            # Roster members GR lists per team (incl. non-playing squad members)
            # who never appear in any innings' batting array at all — a DNB row
            # so they're not silently dropped, attached to the first innings
            # their own team batted in.
            #
            # A side that never batted at all (a drawn two-day game washed out
            # before the reply, a forfeit) has no innings of its own. Its DNB
            # rows used to default to innings 1 — the OTHER side's innings — so
            # the match page listed the fielding side's whole team under the
            # batting side's card. Such a side now gets an innings entry of its
            # own after the real ones, marked `did_not_bat`, carrying the
            # side's name and crest and no figures (runs, wickets, extras and
            # overs all None: nothing was scored, so nothing is claimed).
            # Only when the card names the batting team of EVERY innings: an
            # innings with no battingTeamId says nothing about who batted, so
            # "this side never batted" would be a guess and the old placement
            # (ours in 1, theirs in 2) stands.
            _dnb_next_inn = max(set(our_inn_nums) | set(opp_inn_nums), default=0)
            _gr_innings = gr_data.get("innings") or []
            _batting_sides_known = bool(_gr_innings) and all(i.get("battingTeamId") for i in _gr_innings)

            def _side_dnb_inn(side_nums: list[int], is_ours_side: bool, team_id) -> int:
                nonlocal _dnb_next_inn
                if side_nums:
                    return min(side_nums)
                if not _batting_sides_known:
                    _ours_fallback = min(our_inn_nums, default=1)
                    return _ours_fallback if is_ours_side else (2 if _ours_fallback == 1 else 1)
                _dnb_next_inn += 1
                _tid_dnb = team_id or ""
                new_innings_totals[_dnb_next_inn] = {
                    "runs": None, "wickets": None, "extras": None,
                    "extras_breakdown": None, "overs": None,
                    "batting_team": gr_team_name_by_id.get(_tid_dnb)
                                    or (our_display_name if is_ours_side else opp_display_name),
                    "logo_url": (_our_logo if is_ours_side else None) or gr_team_logo_by_id.get(_tid_dnb),
                    "club_slug": (org.slug if (is_ours_side and org) else
                                  (opp_club_by_tid[_tid_dnb].slug if _tid_dnb in opp_club_by_tid else None)),
                    "did_not_bat": True,
                }
                return _dnb_next_inn

            _our_dnb_pids = [p for p in our_team_roster_pids - all_seen_batting_pids if pid_to_name.get(p)]
            _opp_dnb_pids = [p for p in opp_roster_pids - all_seen_batting_pids if pid_to_name.get(p)]
            _opp_tids = {opp_pid_team.get(p) for p in _opp_dnb_pids} - {None}
            our_dnb_inn = _side_dnb_inn(our_inn_nums, True, _our_tid) if _our_dnb_pids else None
            opp_dnb_inn = (_side_dnb_inn(opp_inn_nums, False, next(iter(_opp_tids)) if len(_opp_tids) == 1 else None)
                           if _opp_dnb_pids else None)
            for ros_pid_str in _our_dnb_pids:
                name = pid_to_name.get(ros_pid_str)
                dnb_base = {
                    "innings_number": our_dnb_inn, "runs": None, "balls": None, "fours": None,
                    "sixes": None, "strike_rate": None, "dismissal_type": None,
                    "caught_behind": False, "not_out": False, "batting_position": None,
                    "did_not_bat": True,
                }
                linked_id = _resolve_linked_id(ros_pid_str, name)
                if linked_id:
                    new_batting.append({**dnb_base, "player_id": str(linked_id),
                                         "player_name": id_to_display.get(linked_id) or name})
                else:
                    _disp_name, _is_fi, _is_red = _classify_unlinked_name(name, None)
                    new_batting.append({**dnb_base, "player_id": None, "player_name": _disp_name,
                                         "is_fill_in": _is_fi, "is_redacted": _is_red,
                                         "grassroots_participant_id": ros_pid_str if _is_fi else None})
            for dnb_pid_str in _opp_dnb_pids:
                name = pid_to_name.get(dnb_pid_str)
                new_opp_batting.append({
                    "innings_number": opp_dnb_inn, **_opp_link(dnb_pid_str, name),
                    "runs": None, "balls": None, "fours": None, "sixes": None,
                    "dismissal_type": None, "caught_behind": False, "not_out": False,
                    "batting_position": None, "did_not_bat": True,
                })

            # GR's own wicket/extras counts are more reliable than what we can
            # derive from dismissal-string parsing — byes/leg-byes/penalties in
            # particular aren't attributable to any one bowling row. Applies
            # uniformly to both sides now (previously only the opposition
            # innings got this treatment). `runs` stays the bat-only sum
            # computed above — extras are tracked separately and added again
            # by the frontend, so substituting GR's own `runsScored` (the full
            # team total) here would double-count them.
            for inn_num, gr_tot in gr_inn_totals.items():
                totals = new_innings_totals.setdefault(
                    inn_num, {"runs": 0, "wickets": 0, "extras": 0, "extras_breakdown": None,
                              "overs": None, "batting_team": None, "logo_url": None})
                if gr_tot.get("wickets") is not None:
                    totals["wickets"] = gr_tot["wickets"]
                if gr_tot.get("extras") is not None:
                    totals["extras"] = gr_tot["extras"]

                # AN INNINGS CA NEVER SCORED INDIVIDUALLY. Some innings reach
                # us as a total and nothing else — no batting rows at all,
                # just `runsScored`. The bat-only sum above is then 0, and
                # since the frontend adds extras on top the innings rendered
                # as its extras alone: a real 102 all out showing as 8.
                #
                # `runs` still means the batters' runs, so the contract is
                # unchanged and the frontend needs no edit — the figure is
                # simply recovered as total minus extras, which is what
                # `runsScored` is made of by definition. Guarded on there
                # being NO contributing rows, so an innings we do hold cards
                # for is never second-guessed by an upstream total.
                if not inn_bat_rows.get(inn_num) and gr_tot.get("runs_scored") is not None:
                    _extras = totals.get("extras") or 0
                    totals["runs"] = max(0, int(gr_tot["runs_scored"]) - int(_extras))

            # Everything above built cleanly — swap it in as the page's data.
            # (Left untouched on any exception, including a GR outage above,
            # so the page falls back to our last-synced copy instead of erroring.)
            batting_flat = new_batting
            bowling_flat = new_bowling
            opp_batting = new_opp_batting
            opp_bowling = new_opp_bowling
            innings_totals = new_innings_totals

    except Exception as e:
        import traceback
        logger.error(f"get_scorecard: GR live-fetch failed for {game_id}: {e}\n{traceback.format_exc()}")

    # Manual games skip the GR feed; if the card was uploaded with the AI scorecard
    # tool it carries the opposition half in its stored payload, so render both sides.
    if is_manual and getattr(game, "extracted_payload", None):
        opp_batting, opp_bowling = _manual_opp_from_payload(game.extracted_payload, innings_totals)

    # A club card a person chose to show WITH Cricket Australia's detail (card review,
    # services/card_review_hybrid): the opposition's cards and the bowler/fielder text on our
    # dismissals, copied once from the synced card and kept on `review_detail`. Never read for a
    # photo upload (that carries its own `extracted_payload`) and written by nothing else.
    # The club's own `manual_innings` totals are merged AFTER this, so they win.
    if is_manual and getattr(game, "review_detail", None) and not getattr(game, "extracted_payload", None):
        _rd = game.review_detail
        opp_batting = [dict(r) for r in _rd.get("opp_batting") or []]
        opp_bowling = [dict(r) for r in _rd.get("opp_bowling") or []]
        for _n, _t in (_rd.get("innings_totals") or {}).items():
            _meta = innings_totals.setdefault(int(_n), {"runs": 0, "wickets": 0, "extras": 0})
            _meta.update({k: v for k, v in _t.items() if v is not None})
        _text_by = {(d.get("innings_number"), str(d.get("player_id"))): d.get("text")
                    for d in _rd.get("our_dismissals") or []}
        for _row in batting_flat:
            _txt = _text_by.get((_row.get("innings_number"), str(_row.get("player_id"))))
            if _txt:
                _row["dismissal_type"] = _txt

    # A hand-entered game records its innings side / extras / opposition totals
    # in manual_innings instead (a photo upload has none, so these never clash).
    if is_manual and manual_innings_rows:
        _our_name, _opp_name = _manual_side_names(game, org)
        _merge_manual_innings(manual_innings_rows, innings_totals, _our_name, _opp_name)

    # A `players` row can exist with an unusable name — a stale placeholder row
    # for a CA-redacted participant (see `_classify_unlinked_name`), created by
    # an earlier sync bug rather than by a real registration. Whatever created
    # the row, showing a linked "********" profile is never right, so
    # normalise any such row to the same unlinked, unbadged redacted shape
    # used elsewhere on this card (never `is_fill_in` — a stale garbage row is
    # not a "fill-in" in the borrowed-player sense, it's an unknown identity).
    for _row in batting_flat:
        if _row.get("player_id") and _looks_redacted(_row.get("player_name")):
            _row["player_id"] = None
            _row["player_name"] = "********"
            _row["is_redacted"] = True
    for _row in bowling_flat:
        if _row.get("player_id") and _looks_redacted(_row.get("player_name")):
            _row["player_id"] = None
            _row["player_name"] = "********"
            _row["is_redacted"] = True

    # A hidden (********) player the club linked to one of its players (Fill-in Players): the name
    # shows only where an admin turned it on and this viewer may see that player, and never for a
    # person who asked to be hidden. Rows the link stored read ******** otherwise.
    if not is_manual and org is not None:
        from app.services import fill_in_stats
        await fill_in_stats.apply_to_scorecard(db, org.id, game.id, viewer, batting=batting_flat,
                                               bowling=bowling_flat, fielding=fielding_flat,
                                               partnerships=partnerships)

    # Extras the club typed for an innings Cricket Australia's card has wrong (services/extras_overrides.py).
    # They are the club's own: another club reading the same fixture sees the card as it is.
    hat_trick_ids: list[str] = []
    if org is not None and not is_manual:
        try:
            async with db.begin_nested():
                from app.services import extras_overrides
                extras_overrides.overlay(innings_totals, await extras_overrides.load(db, org.id, game.id))
        except Exception as e:
            logger.warning(f"get_scorecard: club extras not applied for {game_id}: {e}")
        # How the club's own batters were out, where the club typed it (services/dismissal_overrides.py).
        try:
            async with db.begin_nested():
                from app.services import dismissal_overrides
                dismissal_overrides.overlay_scorecard(batting_flat, await dismissal_overrides.load(db, org.id, game.id))
        except Exception as e:
            logger.warning(f"get_scorecard: club dismissals not applied for {game_id}: {e}")
    # Hat-tricks recorded against this match (services/match_honours.py). A hat-trick is the bowler's own
    # honour, recorded by the bowler's club, so it is read for every linked bowler on the card, from
    # either side: a shared fixture read from the other club's side (whoever synced it first) still tags
    # this club's bowler.
    try:
        async with db.begin_nested():
            from app.services import match_honours
            hat_trick_ids = sorted(await match_honours.hat_tricks_on_card(
                db, game.id, [r.get("player_id") for r in (*bowling_flat, *opp_bowling)]))
    except Exception as e:
        logger.warning(f"get_scorecard: hat-tricks not read for {game_id}: {e}")

    # A match imported from a club's own scorebook often names its opposition
    # and never says who was home. Rather than a header of two blank sides, name
    # them from the club and the opposition, and say the home/away is unknown so
    # the page does not label them HOME and AWAY.
    home_team, away_team = game.home_team, game.away_team
    home_away_known = True
    if is_manual and not home_team and not away_team and getattr(game, "opposition", None):
        home_team = (org.name if org else None) or "Our team"
        away_team = game.opposition
        home_away_known = False

    return {
        "id": str(game.id),
        "home_team": home_team,
        "away_team": away_team,
        "home_away_known": home_away_known,
        # An uploaded or imported card (not a synced one). The match page offers a typed fall of
        # wickets only for a synced match; a manual card is edited from Manual entries.
        "is_manual": bool(is_manual),
        # False only for an imported match whose source recorded both innings
        # and not the order they were batted in. The page then names each card
        # by its team rather than "Innings 1" and draws no winning margin, since
        # a margin in wickets depends on who batted last.
        "innings_order_known": getattr(game, "innings_order_known", None) is not False,
        "played_at": game.played_at.isoformat() if game.played_at else None,
        "result": _result_for_club(game, viewing_org) if viewing_org is not None else game.result,
        "winning_team": game.winning_team,
        # Lets the scorecard page fetch the owning club and wear its theme
        # (colours + fonts) without needing an ?org= query param on the link.
        "organisation_id": str(org.id) if org else None,
        # The club this card is read from has left the match out of its players' stats (a friendly,
        # a pre-season cup; services/stat_exclusions.py). The page says so under the header. The
        # other club on a shared fixture keeps it, so this is per club, never per match.
        "stats_excluded": await stat_exclusions.is_excluded(db, org.id, game.id) if org else False,
        "grade": {"id": str(grade.id), "name": grade.display_name, "raw_name": grade.name} if grade else None,
        "season": {"id": str(season.id), "name": season.name} if season else None,
        "innings_totals": innings_totals,
        "batting": batting_flat,
        "bowling": bowling_flat,
        "opp_batting": opp_batting,
        "opp_bowling": opp_bowling,
        "fielding": fielding_flat,
        "fall_of_wickets": fow,
        "partnerships": partnerships,
        # Players the club recorded a hat-trick for in this match (the bowling rows show a tag).
        "hat_trick_player_ids": hat_trick_ids,
    }
