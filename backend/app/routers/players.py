import json
import logging
from contextvars import ContextVar

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, text, func
from sqlalchemy.exc import IntegrityError
from pydantic import BaseModel
from typing import Optional
from datetime import date
import uuid

from app.models.db import (
    Player, User, PlayerSyncRequest, Team, Organisation,
    BattingInnings, BowlingSpell, FieldingStat, Game, Grade, Season,
    Fixture, FixtureLineup, PlayerAvailability, get_db,
)
from app.routers.auth import (
    get_current_user, get_optional_user, user_can_view_org_private, get_current_club,
    public_junior_hiding,
)
from app.auth.capabilities import require_cap, MANAGE_PLAYERS
from app.services.squad_membership import (
    clear_all_squad_memberships,
    member_team_ids,
    move_squad_membership,
    set_squad_memberships,
)
from app.services.name_format import name_sort_key
from app.services import rate_coverage as rc
from app.services.aggregations import (
    get_career_batting, get_career_bowling, get_career_fielding,
    get_career_batting_from_innings, get_career_bowling_from_spells, get_career_fielding_from_stats,
    get_player_batting_innings, get_player_bowling_spells,
    get_dismissal_breakdown, get_batting_by_position, get_batting_by_grade,
    get_bowling_by_grade, get_player_team_breakdown, raise_games_to_grid_total,
    raise_season_rows_to_grid,
    get_bowling_dismissal_breakdown, get_bowling_by_batter_position,
    get_season_by_season, get_player_milestones, get_player_partnerships,
    get_player_activity, get_upcoming_milestones_for_org,
    get_player_rankings, get_player_by_venue, get_player_by_opposition,
    _club_game_clause,
)
from app.services.milestone_rules import (
    crossed_thresholds, is_displayable, next_threshold, reach_window,
)
from app.services.grade_milestone_schemes import load_book
from app.services import iq_teammates
from app.services import player_form
from app.services.session_safety import rollback_keeping
from app.services import milestone_totals
from app.services import grade_scope, junior_hiding, player_privacy
from app.services import fielding_pairings, player_visibility, player_page_cache
from app.services.player_aliases import normalise_name_key, seed_alias_on_rename
from app.services.player_age import age_on, dob_error, visible_age
from app.services.player_kit import clean_shirt_number
from app.services.player_formats import player_format_splits

# What this request's viewer may not see of the club's junior programme
# (services/junior_hiding). Set once by `_gate_junior_hidden_player`, which runs
# ahead of every route that names a player, and read by the scope resolvers
# below. A ContextVar rather than a parameter on twenty endpoints: a route that
# forgot to pass it would quietly show a club's juniors, and this way none can
# forget.
_PUBLIC_HIDING: ContextVar = ContextVar("public_junior_hiding", default=junior_hiding.OFF)


def _hidden_grades() -> tuple:
    return _PUBLIC_HIDING.get().grade_ids


async def _hidden_only_scope(db: AsyncSession, player: Player):
    """A scope that leaves out ONLY the hidden junior grades, or None.

    For the endpoints that take no category/format/competition scope today: a
    club that hides nothing must get byte-identical answers, so they only ever
    receive a scope when there is something hidden to leave out.
    """
    ids = _hidden_grades()
    if not ids or not player.organisation_id:
        return None
    return await grade_scope.resolve_scope(
        db, player.organisation_id, list(grade_scope.GRADE_CATEGORIES),
        hidden_grade_ids=ids,
    )


# The routes under /players/{id} a club admin still needs for someone who asked
# to be removed: edit the record, its aliases and the sync request.
# Every one is capability-gated itself. Everything else under /players/{id} is a
# public-profile data route and 404s for a person who asked to be removed.
_PRIVACY_MANAGEMENT_ROUTES = frozenset({
    ("GET", "/{player_id}/profile"),
    ("PATCH", "/{player_id}/profile"),
    ("GET", "/{player_id}/aliases"),
    ("POST", "/{player_id}/aliases"),
    ("DELETE", "/{player_id}/aliases/{alias_id}"),
    ("POST", "/{player_id}/request-sync"),
    ("POST", "/{player_id}/privacy-release"),
})


def _route_template(request: Request) -> str:
    """The matched route's path template, without the router prefix."""
    route = request.scope.get("route")
    path = getattr(route, "path", "") or ""
    return path[len("/players"):] if path.startswith("/players") else path


async def _gate_junior_hidden_player(
    request: Request,
    db: AsyncSession = Depends(get_db),
    viewer: User | None = Depends(get_optional_user),
):
    """A hidden player reads as absent to the public, on every route naming them.

    Two reasons: the club (or the person) switched `players.is_public` off, or
    the club hides its juniors and this is a junior-only player. Applies to
    every `/players/{player_id}/...` route, so the profile and each tab behind
    it agree. Also records which junior grades to leave out of a
    senior player's figures. A club admin or Better staff is never gated.
    """
    # Always start from "nothing hidden". A server gives each request its own
    # context, but a test client (or any code that reuses one) does not, and a
    # value left by an earlier public request must never reach a club admin's.
    _PUBLIC_HIDING.set(junior_hiding.OFF)
    raw = request.path_params.get("player_id")
    if not raw:
        return
    try:
        pid = uuid.UUID(str(raw))
    except (ValueError, TypeError):
        return
    row = (await db.execute(
        select(Player.organisation_id, Player.is_public, Player.privacy_hidden_at)
        .where(Player.id == pid)
    )).first()
    if not row or not row[0]:
        return
    org_id = row[0]
    # Read by the kept-page cache, which runs after this gate: which club the player is in, and (set below once
    # known) which junior grades this viewer's club hides, which is part of what a kept page was built for.
    request.state.player_org = org_id
    request.state.player_hidden = ""
    # A person who asked to be removed (migration 316) has NO public profile for
    # anyone: not the public, not a signed-in club admin, not Better staff. The
    # admin escape below exists so a club can see its own hidden players, but
    # this person's public page is meant to be gone, and a signed-in admin who
    # can still open it cannot tell that it is. Only the management routes an
    # admin screen needs stay reachable (each is capability-gated on its own).
    if row[2] is not None and (request.method, _route_template(request)) not in _PRIVACY_MANAGEMENT_ROUTES:
        raise HTTPException(status_code=404, detail="Player not found")
    # A player the club (or the person) has hidden reads as absent on EVERY
    # route under /players/{id}, not just the profile: the page only shows
    # what these endpoints answer, so a hidden player's stats must not be one
    # direct request away. 404 rather than 403, which would confirm the
    # person exists. A club admin or Better staff is never gated.
    if row[1] is False and not await user_can_view_org_private(db, viewer, str(org_id)):
        raise HTTPException(status_code=404, detail="Player not found")
    hiding = await public_junior_hiding(db, viewer, org_id)
    if not hiding.active:
        return
    if str(pid).lower() in hiding.player_ids:
        raise HTTPException(status_code=404, detail="Player not found")
    _PUBLIC_HIDING.set(hiding)
    request.state.player_hidden = repr(sorted(str(g) for g in hiding.grade_ids))


async def _kept_player_page(
    request: Request,
    viewer: User | None = Depends(get_optional_user),
):
    """Answers an anonymous read of a top player's page from the kept copy (services/player_page_cache.py).
    Declared AFTER the gate, so a hidden or removed player has already read as absent by the time this runs."""
    await player_page_cache.serve(request, viewer)


router = APIRouter(
    prefix="/players", tags=["players"],
    dependencies=[Depends(_gate_junior_hidden_player), Depends(_kept_player_page)],
    route_class=player_page_cache.KeptPlayerRoute,
)


async def _resolve_player_scope(
    db: AsyncSession, player: Player, categories: Optional[str],
    formats: Optional[str] = None, competitions: Optional[str] = None,
    grades: Optional[list[str]] = None,
):
    """Same grade-type and match-type scope the career/grade breakdowns use, for
    the rest of the Analysis-tab sub-endpoints (dismissals, by-position,
    by-venue, by-opposition, partnerships, ...). Every one of them reads the same
    per-game rows the scoped career totals do, so a player with the Juniors
    filter on, or Match Type set to T20 or one competition, must not have an
    out-of-scope game reappear in one of these without the other."""
    org = await db.get(Organisation, player.organisation_id) if player.organisation_id else None
    scope, _ = await grade_scope.resolve_scope_for_player(
        db, player.organisation_id, str(player.id), categories, formats=formats,
        competitions=competitions, grades=grades,
        auto_widen=bool(org.stats_auto_show_played_grades) if org else True,
        hidden_grade_ids=_hidden_grades(), senior_tally=True,
    )
    return scope


def _str_keys(d: dict | None) -> dict | None:
    if not d:
        return d
    return {k: str(v) if isinstance(v, uuid.UUID) else v for k, v in d.items()}


async def _public_player_attrs(db: AsyncSession, player: Player) -> dict:
    """Descriptive player attributes the club has opted to show publicly.

    Overseas is handled separately (always shown). Everything here is gated by a
    per-club setting so the value is omitted entirely from the public payload
    when the toggle is off — the public profile simply renders whatever fields
    are present.
    """
    if not player.organisation_id:
        return {}
    org = await db.get(Organisation, player.organisation_id)
    if not org:
        return {}
    attrs: dict = {}
    if org.public_show_role and player.player_role:
        attrs["player_role"] = player.player_role
    if org.public_show_batting and player.batting_hand:
        attrs["batting_hand"] = player.batting_hand
    if org.public_show_bowling and (player.bowling_action or player.bowling_type):
        attrs["bowling_action"] = player.bowling_action
        attrs["bowling_type"] = player.bowling_type
    if org.public_show_opening and player.is_opening_batsman:
        attrs["is_opening_batsman"] = True
    if org.public_show_gender and player.gender:
        attrs["gender"] = player.gender
    return attrs


@router.get("")
async def list_players(
    org_id: str,
    include_hidden: bool = Query(
        False,
        description=(
            "Include players the club has hidden from its public site. Only "
            "honoured for a signed-in club admin (or Better staff); a visitor "
            "asking for them still gets the public roster."
        ),
    ),
    db: AsyncSession = Depends(get_db),
    viewer: User | None = Depends(get_optional_user),
):
    # Hidden players (players.is_public false) drop off the public roster and
    # the navbar search that reads it. An admin surface that genuinely needs
    # the whole club — Merge Players, Awards, the Yearbook editor — asks for
    # them, and only gets them if this viewer may see the club's private data.
    public_only = not (
        include_hidden and await user_can_view_org_private(db, viewer, org_id)
    )
    conditions = [Player.organisation_id == uuid.UUID(org_id)]
    if public_only:
        conditions.append(Player.is_public.is_not(False))
        # A club that hides its juniors also drops the players whose only
        # cricket is in them. Empty (and free) for every other club.
        hiding = await public_junior_hiding(db, viewer, org_id)
        if hiding.active and hiding.player_ids:
            conditions.append(Player.id.not_in([uuid.UUID(p) for p in hiding.player_ids]))
    result = await db.execute(select(Player).where(*conditions))
    # Sort by surname for everyone — a display_name_override is free text (often
    # "First Last", no comma) which an alphabetical DB sort would order by first
    # name, unlike the "Last, First" synced names. name_sort_key extracts the
    # surname from either shape so the list stays consistently surname-ordered.
    players = sorted(result.scalars().all(), key=lambda p: name_sort_key(p.display_name))
    return [
        {
            "id": str(p.id),
            "name": p.name,
            "display_name": p.display_name,
            "claimed": p.claimed,
            "photo_url": p.photo_url,
            "hero_photo_url": p.hero_photo_url,
            "action_photo_url": p.action_photo_url,
            "hero_source": p.hero_source,
            "player_role": p.player_role,
        }
        for p in players
    ]


@router.get("/{player_id}")
async def get_player(
    player_id: str,
    db: AsyncSession = Depends(get_db),
    viewer: User | None = Depends(get_optional_user),
):
    player = await db.get(Player, uuid.UUID(player_id))
    if not player:
        raise HTTPException(status_code=404, detail="Player not found")
    # A hidden player reads as absent rather than forbidden: a 403 would
    # confirm the person exists, which is the thing they asked us not to say.
    # This is the one gate the public profile page needs — every stats
    # endpoint under it is keyed on the same id the page could not resolve.
    if player.is_public is False and not await user_can_view_org_private(
        db, viewer, str(player.organisation_id)
    ):
        raise HTTPException(status_code=404, detail="Player not found")
    return {
        "id": str(player.id),
        "name": player.name,
        "display_name": player.display_name,
        "organisation_id": str(player.organisation_id),
        "claimed": player.claimed,
        "playhq_id": player.playhq_id,
        "is_overseas": player.is_overseas,
        "overseas_country": player.overseas_country,
        **(await _public_player_attrs(db, player)),
    }


@router.get("/{player_id}/stats")
async def get_player_stats(
    player_id: str,
    season_id: Optional[str] = Query(None),
    grade_id: Optional[str] = Query(None),
    last_n_games: Optional[int] = Query(None),
    start_date: Optional[str] = Query(None),
    end_date: Optional[str] = Query(None),
    categories: Optional[str] = Query(
        None,
        description=(
            "Comma-separated grade categories to count — senior, junior, womens, "
            "masters, mixed, or 'all'. Omitted uses the club's own default, which "
            "leaves junior out."
        ),
    ),
    formats: Optional[str] = Query(
        None,
        description=(
            "Comma-separated match formats to count — two_day, one_day, t20, or "
            "'all'. Matched per FIXTURE against each game's own match_format, so "
            "a grade that plays more than one is split correctly. Omitted applies "
            "no format filter."
        ),
    ),
    competitions: Optional[str] = Query(
        None,
        description=(
            "Comma-separated club competition ids to count. Narrows a career to "
            "one competition — the ask a player in several of them in one season "
            "cannot otherwise answer. Omitted applies no competition filter."
        ),
    ),
    grades: Optional[list[str]] = Query(
        None,
        description=(
            "Grade names to count, as the public Grade picker lists them "
            "(Manage Grades' rename, else the merge's canonical name). Repeat the "
            "parameter for several. A picked grade beats the default grade-type "
            "exclusion. Omitted applies no grade filter."
        ),
    ),
    db: AsyncSession = Depends(get_db),
):
    player = await db.get(Player, uuid.UUID(player_id))
    if not player:
        raise HTTPException(status_code=404, detail="Player not found")

    org = await db.get(Organisation, player.organisation_id) if player.organisation_id else None
    scope, auto_shown = await grade_scope.resolve_scope_for_player(
        db, player.organisation_id, player_id, categories, formats=formats,
        competitions=competitions, grades=grades,
        auto_widen=bool(org.stats_auto_show_played_grades) if org else True,
        hidden_grade_ids=_hidden_grades(), senior_tally=True,
    )
    use_game_filter = last_n_games or start_date or end_date
    if use_game_filter:
        try:
            batting = await get_career_batting_from_innings(db, player_id, last_n_games, start_date, end_date, scope=scope)
            bowling = await get_career_bowling_from_spells(db, player_id, last_n_games, start_date, end_date, scope=scope)
            fielding = await get_career_fielding_from_stats(db, player_id, last_n_games, start_date, end_date, scope=scope)
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Stats query failed: {exc}")
    else:
        batting = await get_career_batting(db, player_id, season_id, scope=scope)
        bowling = await get_career_bowling(db, player_id, season_id, scope=scope)
        fielding = await get_career_fielding(db, player_id, season_id, scope=scope)
        # The header must not read below the Analysis grid's own total (95 beside
        # 96 for a player CA undercounted by a game). Raise-only; see
        # raise_games_to_grid_total. A failure here leaves the figures as they were.
        if player.organisation_id:
            try:
                await raise_games_to_grid_total(
                    db, player_id, str(player.organisation_id), season_id, scope,
                    batting, bowling, fielding)
            except Exception:
                await rollback_keeping(db, player, org)
                logging.getLogger(__name__).exception(
                    "grid match total failed for player %s", player_id)
    batting_innings = await get_player_batting_innings(db, player_id, season_id, grade_id, scope=scope)
    bowling_spells = await get_player_bowling_spells(db, player_id, season_id, grade_id, scope=scope)

    # How much of this career a breakdown can reach at all. Told UP FRONT, on
    # the unfiltered view as well as a filtered one, so nobody discovers for
    # themselves that the per-competition figures do not sum to the career
    # total and reads it as a mistake. None when the two sources agree, which
    # is the common case and draws nothing. Skipped for a last-N-games or
    # date window, where the headline is a slice of a career rather than the
    # career and the comparison would mean nothing.
    # See services/match_coverage.py.
    coverage = None
    if player.organisation_id and not use_game_filter:
        try:
            from app.services import match_coverage
            coverage = await match_coverage.career_coverage(
                db, player_id, player.organisation_id, season_id)
        except Exception:
            # A note about the figures must never take the figures down.
            await db.rollback()
            logging.getLogger(__name__).exception(
                "match coverage failed for player %s", player_id)

    left_out = []
    if scope.tally_active and not use_game_filter and not season_id:
        try:
            left_out = await milestone_totals.senior_left_out(
                db, player.organisation_id, player_id, scope)
        except Exception:
            await rollback_keeping(db, player, org)
            logging.getLogger(__name__).exception(
                "left-out games failed for player %s", player_id)

    return {
        "player": {"id": str(player.id), "name": player.name, "display_name": player.display_name, "claimed": player.claimed, "organisation_id": str(player.organisation_id), "playhq_id": player.playhq_id, "photo_url": player.photo_url, "hero_photo_url": player.hero_photo_url, "action_photo_url": player.action_photo_url, "hero_source": player.hero_source, "is_overseas": player.is_overseas, "overseas_country": player.overseas_country, **(await _public_player_attrs(db, player))},
        "career_batting": _str_keys(batting),
        "career_bowling": _str_keys(bowling),
        "career_fielding": _str_keys(fielding),
        "batting_innings": [_str_keys(i) for i in batting_innings],
        "bowling_spells": [_str_keys(s) for s in bowling_spells],
        # Present only when the career total and what a filter can count from
        # differ, so a payload that has nothing to explain keeps its exact
        # shape — the presence-aware rule `_with_rate_coverage` already uses.
        **({"match_coverage": coverage} if coverage else {}),
        # Lets the profile say which categories these figures cover, and offer
        # only the toggles this club's grades actually justify.
        "grade_scope": {
            **scope.as_meta(),
            "available": await grade_scope.org_available_categories(db, player.organisation_id),
            # The competitions this club can be filtered by, so the profile can
            # draw the row without a second request. Empty for a club that plays
            # one competition, and the row then doesn't render — a control that
            # can only answer "everything" is worse than none.
            "available_competitions": await grade_scope.org_available_competitions(
                db, player.organisation_id
            ),
            # Whether the club surfaces competitions publicly (migration 305).
            # Gates the profile's own Competitions breakdown tab, the same
            # switch that draws the filter row on the other stats pages, so the
            # two never disagree about whether this club shows competitions.
            "show_competition_filters": await grade_scope.org_show_competition_filters(
                db, player.organisation_id
            ),
            # True when the club default would have left this player with nothing
            # at all, so the categories they actually played were added back. The
            # profile says so rather than quietly showing a wider set than the
            # rest of the site.
            "auto_shown": auto_shown,
        },
        # The games the club does not count as senior, on their own lines, so
        # nothing goes missing. Present only where some were left out.
        **({"left_out": left_out} if left_out else {}),
    }


@router.get("/{player_id}/competitions")
async def get_player_competitions(
    player_id: str,
    season_id: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
):
    """This player's batting, bowling, fielding and appearances per competition.

    The competition FILTER narrows every other panel to one competition; this
    enumerates them, so a player who turned out in the Border Cup and the Over
    60s competition in one season can be read side by side rather than by
    switching a filter back and forth.

    Deliberately takes no `categories`/`formats` scope. Slicing a career three
    ways at once buys nothing here, and the same call `get_player_formats`
    already makes for the same reason.
    """
    player = await db.get(Player, uuid.UUID(player_id))
    if not player:
        raise HTTPException(status_code=404, detail="Player not found")
    from app.services import competition_stats
    return competition_stats.without_competitions(
        await competition_stats.player_competition_breakdown(
            db, player_id, player.organisation_id, season_id
        ),
        _PUBLIC_HIDING.get().competition_ids,
    )


@router.get("/{player_id}/formats")
async def get_player_formats(
    player_id: str,
    season_id: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
):
    """This player's batting, bowling and fielding split by match format.

    Read per FIXTURE, off each game's own `match_format` — a grade is not a
    format (Applecross 1st Grade plays both one-day and two-day cricket in one
    season), so grouping by grade would file most games under the wrong heading.

    Deliberately takes no `categories` scope. This is a breakdown of everything
    the player has played, and a category filter on top of a format split would
    slice the same career two ways at once for no gain. `season_id` is offered
    because "what is he like in T20 this season" is a real selection question.
    """
    player = await db.get(Player, uuid.UUID(player_id))
    if not player:
        raise HTTPException(status_code=404, detail="Player not found")
    data = await player_format_splits(db, player_id, season_id, hidden_grade_ids=_hidden_grades())
    return {
        "player": {"id": str(player.id), "name": player.display_name},
        **data,
    }


@router.get("/{player_id}/dismissals")
async def get_player_dismissals(
    player_id: str, categories: Optional[str] = Query(None),
    formats: Optional[str] = Query(None),
    competitions: Optional[str] = Query(None),
    grades: Optional[list[str]] = Query(None), db: AsyncSession = Depends(get_db)
):
    player = await db.get(Player, uuid.UUID(player_id))
    if not player:
        raise HTTPException(status_code=404, detail="Player not found")
    scope = await _resolve_player_scope(db, player, categories, formats, competitions, grades)
    return await get_dismissal_breakdown(db, player_id, scope=scope)


@router.get("/{player_id}/by-position")
async def get_player_by_position(
    player_id: str, categories: Optional[str] = Query(None),
    formats: Optional[str] = Query(None),
    competitions: Optional[str] = Query(None),
    grades: Optional[list[str]] = Query(None), db: AsyncSession = Depends(get_db)
):
    player = await db.get(Player, uuid.UUID(player_id))
    if not player:
        raise HTTPException(status_code=404, detail="Player not found")
    scope = await _resolve_player_scope(db, player, categories, formats, competitions, grades)
    return await get_batting_by_position(db, player_id, scope=scope)


@router.get("/{player_id}/by-grade")
async def get_player_by_grade(
    player_id: str,
    categories: Optional[str] = Query(None),
    formats: Optional[str] = Query(None),
    competitions: Optional[str] = Query(None),
    grades: Optional[list[str]] = Query(None),
    db: AsyncSession = Depends(get_db),
    viewer: User | None = Depends(get_optional_user),
):
    player = await db.get(Player, uuid.UUID(player_id))
    if not player:
        raise HTTPException(status_code=404, detail="Player not found")
    org_id = str(player.organisation_id)
    public_only = not await user_can_view_org_private(db, viewer, org_id)
    scope = await _resolve_player_scope(db, player, categories, formats, competitions, grades)
    return await get_batting_by_grade(db, player_id, org_id, public_only=public_only, scope=scope)


@router.get("/{player_id}/bowling-by-grade")
async def get_player_bowling_by_grade(
    player_id: str,
    categories: Optional[str] = Query(None),
    formats: Optional[str] = Query(None),
    competitions: Optional[str] = Query(None),
    grades: Optional[list[str]] = Query(None),
    db: AsyncSession = Depends(get_db),
    viewer: User | None = Depends(get_optional_user),
):
    player = await db.get(Player, uuid.UUID(player_id))
    if not player:
        raise HTTPException(status_code=404, detail="Player not found")
    org_id = str(player.organisation_id)
    public_only = not await user_can_view_org_private(db, viewer, org_id)
    scope = await _resolve_player_scope(db, player, categories, formats, competitions, grades)
    return await get_bowling_by_grade(db, player_id, org_id, public_only=public_only, scope=scope)


@router.get("/{player_id}/bowling-dismissals")
async def get_player_bowling_dismissals(
    player_id: str, categories: Optional[str] = Query(None),
    formats: Optional[str] = Query(None),
    competitions: Optional[str] = Query(None),
    grades: Optional[list[str]] = Query(None), db: AsyncSession = Depends(get_db)
):
    player = await db.get(Player, uuid.UUID(player_id))
    if not player:
        raise HTTPException(status_code=404, detail="Player not found")
    scope = await _resolve_player_scope(db, player, categories, formats, competitions, grades)
    return await get_bowling_dismissal_breakdown(db, player_id, scope=scope)


@router.get("/{player_id}/bowling-by-batter-position")
async def get_player_bowling_by_batter_position(
    player_id: str, categories: Optional[str] = Query(None),
    formats: Optional[str] = Query(None),
    competitions: Optional[str] = Query(None),
    grades: Optional[list[str]] = Query(None), db: AsyncSession = Depends(get_db)
):
    player = await db.get(Player, uuid.UUID(player_id))
    if not player:
        raise HTTPException(status_code=404, detail="Player not found")
    scope = await _resolve_player_scope(db, player, categories, formats, competitions, grades)
    return await get_bowling_by_batter_position(db, player_id, scope=scope)


@router.get("/{player_id}/by-venue")
async def get_player_by_venue_endpoint(
    player_id: str, categories: Optional[str] = Query(None),
    formats: Optional[str] = Query(None),
    competitions: Optional[str] = Query(None),
    grades: Optional[list[str]] = Query(None), db: AsyncSession = Depends(get_db)
):
    player = await db.get(Player, uuid.UUID(player_id))
    if not player:
        raise HTTPException(status_code=404, detail="Player not found")
    scope = await _resolve_player_scope(db, player, categories, formats, competitions, grades)
    return await get_player_by_venue(db, player_id, scope=scope)


@router.get("/{player_id}/by-opposition")
async def get_player_by_opposition_endpoint(
    player_id: str, categories: Optional[str] = Query(None),
    formats: Optional[str] = Query(None),
    competitions: Optional[str] = Query(None),
    grades: Optional[list[str]] = Query(None), db: AsyncSession = Depends(get_db)
):
    player = await db.get(Player, uuid.UUID(player_id))
    if not player:
        raise HTTPException(status_code=404, detail="Player not found")
    scope = await _resolve_player_scope(db, player, categories, formats, competitions, grades)
    return await get_player_by_opposition(db, player_id, scope=scope)


@router.get("/{player_id}/teammates")
async def get_player_teammates(
    player_id: str,
    categories: Optional[str] = Query(None),
    formats: Optional[str] = Query(None),
    competitions: Optional[str] = Query(None),
    grades: Optional[list[str]] = Query(None),
    db: AsyncSession = Depends(get_db),
):
    """Every player this player has shared a side with, most games together first,
    with the team's record over those shared games. Public; takes the page's
    grade-type / match-type / competition scope like every other Analysis panel."""
    player = await db.get(Player, uuid.UUID(player_id))
    if not player:
        raise HTTPException(status_code=404, detail="Player not found")
    scope = await _resolve_player_scope(db, player, categories, formats, competitions, grades)
    result = await iq_teammates.teammates(db, str(player.organisation_id), player_id, scope=scope)
    return result or {"player": {"player_id": player_id, "name": player.name}, "teammates": []}


@router.get("/{player_id}/teammates/{teammate_id}")
async def get_player_teammate_split(
    player_id: str,
    teammate_id: str,
    categories: Optional[str] = Query(None),
    formats: Optional[str] = Query(None),
    competitions: Optional[str] = Query(None),
    grades: Optional[list[str]] = Query(None),
    db: AsyncSession = Depends(get_db),
):
    """This player's batting, bowling and the team's record split by whether the
    teammate was also in the side (the with-vs-without comparison). Public."""
    player = await db.get(Player, uuid.UUID(player_id))
    if not player:
        raise HTTPException(status_code=404, detail="Player not found")
    scope = await _resolve_player_scope(db, player, categories, formats, competitions, grades)
    result = await iq_teammates.with_split(
        db, str(player.organisation_id), player_id, teammate_id, scope=scope)
    if result is None:
        raise HTTPException(status_code=404, detail="Player or teammate not found")
    return result


@router.get("/{player_id}/team-breakdown")
async def get_player_team_breakdown_endpoint(
    player_id: str,
    season_id: Optional[str] = Query(None),
    categories: Optional[str] = Query(None),
    formats: Optional[str] = Query(None),
    competitions: Optional[str] = Query(None),
    grades: Optional[list[str]] = Query(None),
    db: AsyncSession = Depends(get_db),
):
    player = await db.get(Player, uuid.UUID(player_id))
    if not player:
        raise HTTPException(status_code=404, detail="Player not found")
    # The filter bar sits above every tab, so this grid answers to it like the
    # rest of the Analysis panels. Without it a club filtering to Men's on the
    # Batting tab found the women's grades back on Team, one click away.
    scope = await _resolve_player_scope(db, player, categories, formats, competitions, grades)
    return await get_player_team_breakdown(
        db, player_id, str(player.organisation_id), season_id, scope=scope
    )


@router.get("/{player_id}/rankings")
async def get_player_rankings_endpoint(
    player_id: str,
    season_id: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
):
    player = await db.get(Player, uuid.UUID(player_id))
    if not player:
        raise HTTPException(status_code=404, detail="Player not found")
    return await get_player_rankings(db, player_id, str(player.organisation_id), season_id)


@router.get("/{player_id}/seasons")
async def get_player_seasons(
    player_id: str,
    categories: Optional[str] = Query(None),
    formats: Optional[str] = Query(None),
    competitions: Optional[str] = Query(None),
    grades: Optional[list[str]] = Query(None),
    db: AsyncSession = Depends(get_db),
):
    player = await db.get(Player, uuid.UUID(player_id))
    if not player:
        raise HTTPException(status_code=404, detail="Player not found")
    org = await db.get(Organisation, player.organisation_id) if player.organisation_id else None
    scope, _ = await grade_scope.resolve_scope_for_player(
        db, player.organisation_id, player_id, categories, formats=formats,
        competitions=competitions, grades=grades,
        auto_widen=bool(org.stats_auto_show_played_grades) if org else True,
        hidden_grade_ids=_hidden_grades(), senior_tally=True,
    )
    rows = await get_season_by_season(db, player_id, include_prior=True, scope=scope)
    # The header is raised to the Analysis grid's total, so each season row is raised to the
    # grid's row for that season, or the table adds up to less than the header (Roy Marsh: 297
    # in the header, 295 down the table). Raise-only. A failure leaves the rows as they were.
    if player.organisation_id:
        try:
            rows = await raise_season_rows_to_grid(
                db, player_id, str(player.organisation_id), scope, rows)
        except Exception:
            await rollback_keeping(db, player, org)
            logging.getLogger(__name__).exception(
                "grid season raise failed for player %s", player_id)
    return rows


@router.get("/{player_id}/milestones")
async def get_player_milestones_endpoint(player_id: str, db: AsyncSession = Depends(get_db)):
    player = await db.get(Player, uuid.UUID(player_id))
    if not player:
        raise HTTPException(status_code=404, detail="Player not found")
    rows = await get_player_milestones(db, player_id)
    # Filter out pre-existing rows that don't match the club's threshold scheme
    # (10/25 matches, 100/250 runs, etc.) — they stay in the DB, just hidden.
    book = await load_book(db, player.organisation_id)
    milestones = [
        _str_keys(r) for r in rows
        if is_displayable(r["milestone_type"], r["milestone_value"], book.club)
    ]

    # Append computed per-grade match milestones (not stored in DB).
    breakdown = await get_player_team_breakdown(
        db, player_id, str(player.organisation_id), scope=await _hidden_only_scope(db, player))
    grade_rows = sorted(breakdown.get("rows", []), key=lambda r: r.get("grade_name") or "")
    for row in grade_rows:
        matches_in_grade = int(row.get("matches") or 0)
        grade_name = row.get("grade_name")
        if not grade_name:
            continue
        for threshold in crossed_thresholds("grade_matches", matches_in_grade,
                                            book.for_grade(grade_name)):
            milestones.append({
                "id": None,
                "milestone_type": "grade_matches",
                "milestone_value": threshold,
                "achieved_at": None,
                "detail": grade_name,
                "game_id": None,
            })

    return milestones


@router.get("/{player_id}/partnerships")
async def get_player_partnerships_endpoint(
    player_id: str, categories: Optional[str] = Query(None),
    formats: Optional[str] = Query(None),
    competitions: Optional[str] = Query(None),
    grades: Optional[list[str]] = Query(None), db: AsyncSession = Depends(get_db)
):
    player = await db.get(Player, uuid.UUID(player_id))
    if not player:
        raise HTTPException(status_code=404, detail="Player not found")
    scope = await _resolve_player_scope(db, player, categories, formats, competitions, grades)
    rows = await get_player_partnerships(db, player_id, scope=scope)
    return [_str_keys(r) for r in rows]


@router.get("/{player_id}/activity")
async def get_player_activity_endpoint(player_id: str, db: AsyncSession = Depends(get_db)):
    player = await db.get(Player, uuid.UUID(player_id))
    if not player:
        raise HTTPException(status_code=404, detail="Player not found")
    scope = await _hidden_only_scope(db, player)
    return await get_player_activity(db, player_id, scope=scope)


@router.get("/{player_id}/upcoming-milestones")
async def get_player_upcoming_milestones(player_id: str, db: AsyncSession = Depends(get_db)):
    player = await db.get(Player, uuid.UUID(player_id))
    if not player:
        raise HTTPException(status_code=404, detail="Player not found")

    # The figures the profile itself opens on, from the one definition the
    # club's Milestones page and the notifications read. This used to sum the
    # base player_season_stats table, which left out every imported and
    # hand-entered match — a milestone card reading 197 wickets on a profile
    # whose header says 478. See services/milestone_totals.py.
    from app.services import milestone_scan
    book = await load_book(db, player.organisation_id)
    upcoming = []
    if player.organisation_id:
        got = await milestone_totals.profile_totals(db, player.organisation_id, [str(player.id)],
                                                    hidden_grade_ids=_hidden_grades())
        t = got.get(str(player.id)) or {}
        row = {
            "player_id": str(player.id), "player_name": player.display_name,
            "gender": player.gender, "split": t.get("split"), "counts": t.get("counts"),
        }
        for stat, _cat, col in milestone_scan.STAT_DEFS:
            row[col] = int((t.get("totals") or {}).get(stat) or 0)
        for m in milestone_scan.upcoming_from_totals([row], book.club):
            upcoming.append({k: m[k] for k in (
                "type", "current", "target", "needed", "junior_split", "counts", "variant",
            ) if k in m})

    # Per-grade match milestones — uses the same merge-aware breakdown the
    # Team tab does so canonical/merged grade names line up.
    breakdown = await get_player_team_breakdown(
        db, player_id, str(player.organisation_id), scope=await _hidden_only_scope(db, player))
    # A grade he has gone quiet in, or one his club has no side in this season,
    # has nothing to count down to (services/milestone_activity).
    from app.services import milestone_activity
    activity = await milestone_activity.load_grade_activity(db, player.organisation_id)
    season_rows = breakdown.get("season_rows") or []
    for row in breakdown.get("rows", []):
        matches_in_grade = int(row.get("matches") or 0)
        grade_name = row.get("grade_name")
        if not grade_name or matches_in_grade <= 0:
            continue
        if player.organisation_id and not milestone_activity.profile_grade_ok(
                activity, season_rows, grade_name):
            continue
        grade_scheme = book.for_grade(grade_name)
        target = next_threshold("grade_matches", matches_in_grade, grade_scheme)
        if target is None:
            continue
        needed = target - matches_in_grade
        if needed > reach_window("grade_matches", target, grade_scheme):
            continue
        upcoming.append({
            "type": "matches",
            "current": matches_in_grade,
            "target": target,
            "needed": needed,
            "label": f"MATCHES — {grade_name}",
            "grade_name": grade_name,
        })

    upcoming.sort(key=lambda m: m.get("needed", 9999))
    return upcoming


@router.get("/{player_id}/fielding-dismissals")
async def get_player_fielding_dismissals(
    player_id: str,
    season_id: Optional[str] = Query(None),
    categories: Optional[str] = Query(None),
    formats: Optional[str] = Query(None),
    competitions: Optional[str] = Query(None),
    grades: Optional[list[str]] = Query(None),
    db: AsyncSession = Depends(get_db),
    viewer: User | None = Depends(get_optional_user),
):
    """Every catch and stumping this player took, with the bowler it came off.

    Oldest first, so a keeper's first stumping is the first row and the most
    recent is the last. `by_bowler` sums the same rows per bowler. Read through
    the page's own grade, match-type and season lens, so it agrees with the
    fielding headline above it. Run outs are not here: no bowler is credited.
    See services/fielding_pairings.py for what the list cannot hold.
    """
    try:
        pid = uuid.UUID(player_id)
    except (ValueError, TypeError):
        raise HTTPException(status_code=404, detail="Player not found")
    player = await db.get(Player, pid)
    if not player:
        raise HTTPException(status_code=404, detail="Player not found")
    scope = await _resolve_player_scope(db, player, categories, formats, competitions, grades)
    # A bowler the club has hidden is never named to a public viewer. The row
    # stays (the fielder did take it); only the bowler goes. A club admin sees all.
    hidden: set = set()
    if player.organisation_id and not await user_can_view_org_private(db, viewer, str(player.organisation_id)):
        hidden = await player_visibility.hidden_player_ids(db, player.organisation_id)
    return await fielding_pairings.fielder_dismissals(
        db, str(pid), scope=scope, season_id=season_id, hidden_ids=hidden)


@router.get("/{player_id}/captain-stats")
async def get_player_captain_stats(
    player_id: str,
    categories: Optional[str] = Query(None),
    formats: Optional[str] = Query(None),
    competitions: Optional[str] = Query(None),
    grades: Optional[list[str]] = Query(None),
    db: AsyncSession = Depends(get_db),
):
    pid = uuid.UUID(player_id)
    # Captaincy is a club's own record: a shared CA participant GUID means a
    # player's rows can sit on another club's game, and captaining a side for
    # one club is not a captaincy record for the other. Same predicate as
    # aggregations._club_game_clause.
    params: dict = {"pid": pid}
    club = await _club_game_clause(db, player_id, params)
    # The filter bar is page-level, so "matches captained in men's grades" is
    # a real question this tab has to answer. Every query below joins
    # v_effective_games as `g` and interpolates `club`, so the scope rides on
    # that one string rather than being pasted into six places.
    player = await db.get(Player, pid)
    if player:
        scope = await _resolve_player_scope(db, player, categories, formats, competitions, grades)
        if scope.active:
            scope.bind(params)
            club = club + scope.clause("g.grade_id")

    summary_res = await db.execute(text("""
        SELECT
            COUNT(DISTINCT ga.game_id) AS games_captained,
            SUM(CASE WHEN g.result = 'WIN' THEN 1 ELSE 0 END) AS wins,
            SUM(CASE WHEN g.result = 'LOSS' THEN 1 ELSE 0 END) AS losses,
            SUM(CASE WHEN g.result IS NULL OR g.result NOT IN ('WIN', 'LOSS') THEN 1 ELSE 0 END) AS draws
        FROM v_game_roles ga
        JOIN v_effective_games g ON g.id = ga.game_id
        WHERE ga.player_id = :pid AND ga.is_captain = TRUE""" + club + """
    """), params)
    summary = dict(summary_res.mappings().first() or {})

    bat_cap_res = await db.execute(text("""
        SELECT
            COUNT(*) AS innings,
            COALESCE(SUM(bi.runs), 0) AS runs,
            MAX(bi.runs) AS high_score,
            ROUND(SUM(bi.runs)::numeric / NULLIF(COUNT(*) - SUM(bi.not_out::int), 0), 2) AS average,
            SUM(CASE WHEN bi.runs >= 50 AND bi.runs < 100 THEN 1 ELSE 0 END) AS fifties,
            SUM(CASE WHEN bi.runs >= 100 THEN 1 ELSE 0 END) AS hundreds
        FROM v_effective_batting_innings bi
        JOIN v_effective_games g ON g.id = bi.game_id
        JOIN v_game_roles ga ON ga.game_id = bi.game_id AND ga.player_id = bi.player_id AND ga.is_captain = TRUE
        WHERE bi.player_id = :pid""" + club + """
          AND NOT COALESCE(bi.did_not_bat, FALSE)
          AND LOWER(COALESCE(bi.dismissal_type, '')) NOT IN ('absent', 'did not bat', 'dnb')
    """), params)
    bat_cap = dict(bat_cap_res.mappings().first() or {})

    bat_not_res = await db.execute(text("""
        SELECT
            COUNT(*) AS innings,
            COALESCE(SUM(bi.runs), 0) AS runs,
            MAX(bi.runs) AS high_score,
            ROUND(SUM(bi.runs)::numeric / NULLIF(COUNT(*) - SUM(bi.not_out::int), 0), 2) AS average,
            SUM(CASE WHEN bi.runs >= 50 AND bi.runs < 100 THEN 1 ELSE 0 END) AS fifties,
            SUM(CASE WHEN bi.runs >= 100 THEN 1 ELSE 0 END) AS hundreds
        FROM v_effective_batting_innings bi
        JOIN v_effective_games g ON g.id = bi.game_id
        LEFT JOIN v_game_roles ga ON ga.game_id = bi.game_id AND ga.player_id = bi.player_id AND ga.is_captain = TRUE
        WHERE bi.player_id = :pid""" + club + """
          AND NOT COALESCE(bi.did_not_bat, FALSE)
          AND LOWER(COALESCE(bi.dismissal_type, '')) NOT IN ('absent', 'did not bat', 'dnb')
          AND ga.game_id IS NULL
    """), params)
    bat_not = dict(bat_not_res.mappings().first() or {})

    bowl_cap_res = await db.execute(text("""
        SELECT
            COUNT(DISTINCT bs.game_id) AS games,
            COALESCE(SUM(bs.wickets), 0) AS wickets,
            ROUND(SUM(bs.runs)::numeric / NULLIF(SUM(bs.wickets), 0), 2) AS average,
            -- Overs are cricket notation (10.2 is 10 overs and 2 balls), so they
            -- are converted to balls before dividing, and only the spells that
            -- carry an overs figure answer the rate. Summing the notation and
            -- dividing by it is two bugs in one line: 10.2 + 10.2 is 20 overs 4
            -- balls, not 20.4, and a spell that reached us without an overs
            -- figure would put its runs over somebody else's overs.
            -- See services/rate_coverage.py.
            """ + rc.economy_sql("bs") + """ AS economy,
            """ + rc.bowling_covered_count_sql("bs") + """ AS econ_counted,
            COUNT(*) AS econ_of
        FROM v_effective_bowling_spells bs
        JOIN v_effective_games g ON g.id = bs.game_id
        JOIN v_game_roles ga ON ga.game_id = bs.game_id AND ga.player_id = bs.player_id AND ga.is_captain = TRUE
        WHERE bs.player_id = :pid""" + club + """
    """), params)
    bowl_cap = rc.with_coverage(dict(bowl_cap_res.mappings().first() or {}))

    bowl_not_res = await db.execute(text("""
        SELECT
            COUNT(DISTINCT bs.game_id) AS games,
            COALESCE(SUM(bs.wickets), 0) AS wickets,
            ROUND(SUM(bs.runs)::numeric / NULLIF(SUM(bs.wickets), 0), 2) AS average,
            -- Overs are cricket notation (10.2 is 10 overs and 2 balls), so they
            -- are converted to balls before dividing, and only the spells that
            -- carry an overs figure answer the rate. Summing the notation and
            -- dividing by it is two bugs in one line: 10.2 + 10.2 is 20 overs 4
            -- balls, not 20.4, and a spell that reached us without an overs
            -- figure would put its runs over somebody else's overs.
            -- See services/rate_coverage.py.
            """ + rc.economy_sql("bs") + """ AS economy,
            """ + rc.bowling_covered_count_sql("bs") + """ AS econ_counted,
            COUNT(*) AS econ_of
        FROM v_effective_bowling_spells bs
        JOIN v_effective_games g ON g.id = bs.game_id
        LEFT JOIN v_game_roles ga ON ga.game_id = bs.game_id AND ga.player_id = bs.player_id AND ga.is_captain = TRUE
        WHERE bs.player_id = :pid""" + club + """
          AND ga.game_id IS NULL
    """), params)
    bowl_not = rc.with_coverage(dict(bowl_not_res.mappings().first() or {}))

    by_season_res = await db.execute(text("""
        WITH captain_games AS (
            SELECT ga.game_id, g.result, s.name AS season_name, s.year AS season_year
            FROM v_game_roles ga
            JOIN v_effective_games g ON g.id = ga.game_id
            JOIN grades gr ON gr.id = g.grade_id
            JOIN seasons s ON s.id = gr.season_id
            WHERE ga.player_id = :pid AND ga.is_captain = TRUE""" + club + """
        ),
        bat_per_game AS (
            SELECT bi.game_id, SUM(bi.runs) AS runs, COUNT(*) AS innings,
                   SUM(bi.not_out::int) AS not_outs
            FROM v_effective_batting_innings bi
            -- Already narrowed to captain_games, which carries the club
            -- predicate, so no games join and no clause is needed here.
            WHERE bi.player_id = :pid
              AND bi.game_id IN (SELECT game_id FROM captain_games)
              AND NOT COALESCE(bi.did_not_bat, FALSE)
              AND LOWER(COALESCE(bi.dismissal_type, '')) NOT IN ('absent', 'did not bat', 'dnb')
            GROUP BY bi.game_id
        ),
        bowl_per_game AS (
            SELECT bs.game_id, SUM(bs.wickets) AS wickets, SUM(bs.runs) AS bowl_runs
            FROM v_effective_bowling_spells bs
            WHERE bs.player_id = :pid
              AND bs.game_id IN (SELECT game_id FROM captain_games)
            GROUP BY bs.game_id
        )
        SELECT
            cg.season_name,
            cg.season_year,
            COUNT(cg.game_id) AS games_captained,
            SUM(CASE WHEN cg.result = 'WIN' THEN 1 ELSE 0 END) AS wins,
            SUM(CASE WHEN cg.result = 'LOSS' THEN 1 ELSE 0 END) AS losses,
            SUM(CASE WHEN cg.result IS NULL OR cg.result NOT IN ('WIN', 'LOSS') THEN 1 ELSE 0 END) AS draws,
            COALESCE(SUM(bat.runs), 0) AS batting_runs,
            COALESCE(SUM(bat.innings), 0) AS batting_innings,
            ROUND(SUM(bat.runs)::numeric / NULLIF(SUM(bat.innings) - SUM(bat.not_outs), 0), 2) AS batting_avg,
            COALESCE(SUM(bowl.wickets), 0) AS bowling_wickets,
            ROUND(SUM(bowl.bowl_runs)::numeric / NULLIF(SUM(bowl.wickets), 0), 2) AS bowling_avg
        FROM captain_games cg
        LEFT JOIN bat_per_game bat ON bat.game_id = cg.game_id
        LEFT JOIN bowl_per_game bowl ON bowl.game_id = cg.game_id
        GROUP BY cg.season_name, cg.season_year
        ORDER BY cg.season_year DESC NULLS LAST
    """), params)
    by_season = [dict(r) for r in by_season_res.mappings()]
    for row in by_season:
        row["season_year"] = row.get("season_year")

    return {
        "summary": summary,
        "batting_as_captain": bat_cap,
        "batting_not_captain": bat_not,
        "bowling_as_captain": bowl_cap,
        "bowling_not_captain": bowl_not,
        "by_season": by_season,
    }


class SyncRequestCreate(BaseModel):
    note: Optional[str] = None


@router.post("/{player_id}/request-sync")
async def request_player_sync(
    player_id: str,
    body: SyncRequestCreate = SyncRequestCreate(),
    db: AsyncSession = Depends(get_db),
):
    player = await db.get(Player, uuid.UUID(player_id))
    if not player:
        raise HTTPException(status_code=404, detail="Player not found")

    # Prevent duplicate pending requests
    existing = await db.execute(
        text("""
            SELECT id FROM player_sync_requests
            WHERE player_id = :pid AND status = 'pending'
            LIMIT 1
        """),
        {"pid": player_id},
    )
    if existing.fetchone():
        return {"status": "already_pending"}

    req = PlayerSyncRequest(
        player_id=player.id,
        org_id=player.organisation_id,
        requester_note=body.note,
        status="pending",
    )
    db.add(req)
    await db.commit()
    return {"status": "requested"}


class PlayerProfileUpdate(BaseModel):
    # All editable management fields. Callers (the legacy modal and the new
    # BetterSelect Players screen) send a subset — only provided fields update.
    display_name_override: Optional[str] = None
    playhq_id: Optional[str] = None
    player_role: Optional[str] = None
    skill_positions: Optional[list[str]] = None  # e.g. ["BAT", "WKT"]
    batting_hand: Optional[str] = None
    bowling_action: Optional[str] = None
    bowling_type: Optional[str] = None
    is_opening_batsman: Optional[bool] = None
    gender: Optional[str] = None
    is_player: Optional[bool] = None
    status: Optional[str] = None                  # active | inactive
    email: Optional[str] = None
    phone: Optional[str] = None
    squad_team_id: Optional[str] = None
    # A player can be in several squads at once (1st XI + 2nd XI + Colts + T20).
    # The Squads board and the profile multi-select send the whole set here;
    # the single squad_team_id above stays for legacy single-field callers and
    # means "move the primary squad to this one". An explicit [] clears all.
    squad_team_ids: Optional[list[str]] = None
    is_overseas: Optional[bool] = None
    overseas_country: Optional[str] = None
    # Public visibility + the two BetterSelect flags (migration 265). All
    # three are plain columns, so the generic setattr loop below applies
    # them; they are listed here because a field absent from this model
    # never reaches the service, however carefully the column was added.
    is_public: Optional[bool] = None
    is_financial_override: Optional[bool] = None
    trained_override: Optional[bool] = None
    # Date of birth (migration 269). Pydantic parses "YYYY-MM-DD" into a real
    # date, so an unparseable value is a 422 rather than a string handed to a
    # DATE column; an explicit null clears it (the PATCH reads exclude_unset,
    # so a present null IS the intent).
    date_of_birth: Optional[date] = None
    # The number on their shirt (migration 289). A playing attribute, so it is
    # Core and edited here; the two KIT SIZES beside it in the BetterAdmin
    # Directory are a different question and live on the person spine. "" or
    # null clears it — the PATCH reads exclude_unset, so a present blank IS the
    # intent.
    shirt_number: Optional[str] = None
    # Which of the hero photo and the action shot fills the hero position on a card, a share
    # card and a post (migration 375). "hero" or "action" pins one; null (or "auto") is
    # automatic. Read through exclude_unset like the rest, so an absent key leaves it alone.
    hero_source: Optional[str] = None
    # Where they live and who to call (migration 356). Plain text, "" or null clears.
    address_line1: Optional[str] = None
    suburb: Optional[str] = None
    state: Optional[str] = None
    postcode: Optional[str] = None
    emergency_contact_name: Optional[str] = None
    emergency_contact_phone: Optional[str] = None


HERO_SOURCES = ("hero", "action")


def _clean_hero_source(value) -> Optional[str]:
    """`hero` or `action`, or None for automatic. Anything else is a 422, never stored."""
    v = (value or "").strip().lower() if isinstance(value, str) else value
    if v in (None, "", "auto"):
        return None
    if v not in HERO_SOURCES:
        raise HTTPException(status_code=422, detail="hero_source must be 'hero', 'action' or empty for automatic")
    return v


def _profile_fields(player: Player) -> dict:
    """The editable management fields, shared by GET and PATCH responses."""
    return {
        # The date of birth itself only ever leaves the server here, on the
        # MANAGE_PLAYERS-gated profile — this is the screen it is entered on.
        # `age` rides along unconditionally for the same reason: the club's
        # BetterSelect display rule governs the selection screens, not the
        # record an admin is looking at while editing it.
        "date_of_birth": player.date_of_birth.isoformat() if player.date_of_birth else None,
        "age": age_on(player.date_of_birth),
        "id": str(player.id),
        "name": player.name,
        "display_name": player.display_name,
        "display_name_override": player.display_name_override,
        "player_role": player.player_role,
        "skill_positions": player.skill_positions or [],
        "batting_hand": player.batting_hand,
        "bowling_action": player.bowling_action,
        "bowling_type": player.bowling_type,
        "is_opening_batsman": player.is_opening_batsman,
        "gender": player.gender,
        "is_player": player.is_player,
        "status": player.status,
        "email": player.email,
        "phone": player.phone,
        "address_line1": player.address_line1,
        "suburb": player.suburb,
        "state": player.state,
        "postcode": player.postcode,
        "emergency_contact_name": player.emergency_contact_name,
        "emergency_contact_phone": player.emergency_contact_phone,
        "photo_url": player.photo_url,
        "hero_photo_url": player.hero_photo_url,
        "action_photo_url": player.action_photo_url,
        "hero_source": player.hero_source,
        "playhq_id": player.playhq_id,
        "squad_team_id": str(player.squad_team_id) if player.squad_team_id else None,
        "is_overseas": player.is_overseas,
        "overseas_country": player.overseas_country,
        "is_public": player.is_public is not False,
        # Set when the person asked to be removed; the club cannot switch it back.
        "privacy_hidden_at": player.privacy_hidden_at.isoformat() if player.privacy_hidden_at else None,
        # True when the hold is only a NAME match, which the club can release.
        "privacy_name_match": player_privacy.is_name_match_hold(player),
        "is_financial_override": player.is_financial_override,
        "trained_override": player.trained_override,
        "shirt_number": player.shirt_number,
    }


async def _owned_team_ids(db: AsyncSession, org_id, raw_ids) -> list:
    """Coerce string team ids to UUIDs, keeping only teams this club owns."""
    want = []
    for r in raw_ids or []:
        try:
            want.append(uuid.UUID(str(r)))
        except (ValueError, TypeError):
            continue
    if not want:
        return []
    rows = (await db.execute(
        select(Team.id).where(Team.organisation_id == org_id, Team.id.in_(want))
    )).scalars().all()
    return list(rows)


async def _squad_obj(db: AsyncSession, player: Player) -> Optional[dict]:
    """The player's assigned selection-pool team as {id, name}, or None."""
    if not player.squad_team_id:
        return None
    try:
        team = await db.get(Team, player.squad_team_id)
        if team:
            return {"id": str(team.id), "name": team.name}
    except Exception:
        pass
    return None


def _fmt_date_label(d) -> str:
    try:
        return d.strftime("%a %-d %b")
    except Exception:
        return d.isoformat() if d else ""


async def _snapshot(db: AsyncSession, player: Player) -> dict:
    """Selection-relevant signal for the profile panel.

    Every piece is wrapped in try/except and defaults to []/0/None so a schema
    mismatch on any stats table never 500s the whole profile.
    """
    snap = {
        "availability_next": [],
        "recent_batting": [],
        "recent_bowling": [],
        "season_catches": 0,
        "last_picked": None,
    }

    # availability_next — next ~4 upcoming fixture dates with this player's
    # recorded status (same source the matrix uses: Fixture.played_on, joined to
    # PlayerAvailability on avail_date). Defaults to NO_RESPONSE.
    try:
        from datetime import date as _date
        fx_res = await db.execute(
            select(Fixture.played_on)
            .where(
                Fixture.organisation_id == player.organisation_id,
                Fixture.played_on.isnot(None),
                Fixture.played_on >= _date.today(),
            )
            .order_by(Fixture.played_on.asc())
        )
        dates = []
        for (d,) in fx_res.all():
            if d and d not in dates:
                dates.append(d)
            if len(dates) >= 4:
                break
        if dates:
            av_res = await db.execute(
                select(PlayerAvailability.avail_date, PlayerAvailability.status).where(
                    PlayerAvailability.player_id == player.id,
                    PlayerAvailability.avail_date.in_(dates),
                )
            )
            by_date = {d: s for (d, s) in av_res.all()}
            snap["availability_next"] = [
                {
                    "date": d.isoformat(),
                    "label": _fmt_date_label(d),
                    "status": by_date.get(d, "NO_RESPONSE"),
                }
                for d in dates
            ]
    except Exception:
        snap["availability_next"] = []

    # Recent form: last 5 batting innings, last 5 bowling spells, and the club's
    # current season of fielding. Read from the effective views and the club's
    # own games, like the public profile (services/player_form.py). `recent_batting`
    # stays a plain list of runs for older clients; `recent_batting_detail` carries
    # the not-out flag and the date.
    form = await player_form.recent_form(db, str(player.id), player)
    snap["recent_batting_detail"] = form["batting"]
    snap["recent_batting"] = [b["runs"] for b in form["batting"]]
    snap["recent_bowling"] = [
        {"wickets": b["wickets"], "runs": b["runs"], "overs": b["overs"]}
        for b in form["bowling"]
    ]
    fielding = form["fielding"] or {}
    snap["season_fielding"] = fielding or None
    snap["season_name"] = fielding.get("season_name")
    snap["season_catches"] = int(fielding.get("catches") or 0)
    snap["season_catches_wk"] = int(fielding.get("catches_wk") or 0)
    snap["season_run_outs"] = int(fielding.get("run_outs") or 0)
    snap["season_stumpings"] = int(fielding.get("stumpings") or 0)

    # last_picked — most recent fixture this player was named in.
    try:
        lp_res = await db.execute(
            select(Fixture.round, Fixture.opponent_name, Fixture.played_on)
            .join(FixtureLineup, FixtureLineup.fixture_id == Fixture.id)
            .where(FixtureLineup.player_id == player.id)
            .order_by(Fixture.played_on.desc().nullslast())
            .limit(1)
        )
        row = lp_res.first()
        if row:
            rnd, opp, played = row
            snap["last_picked"] = {
                "round": rnd,
                "opponent": opp,
                "date": played.isoformat() if played else None,
            }
    except Exception:
        snap["last_picked"] = None

    return snap


async def _full_profile(db: AsyncSession, player: Player) -> dict:
    data = _profile_fields(player)
    data["squad"] = await _squad_obj(db, player)
    # Every squad the player is in (team_members), primary folded in for a
    # legacy row that predates mirroring. The profile's squad multi-select
    # reads this; `squad`/`squad_team_id` above stay as the derived primary.
    _ids = [str(t) for t in await member_team_ids(db, player.organisation_id, player.id)]
    if player.squad_team_id and str(player.squad_team_id) not in _ids:
        _ids.append(str(player.squad_team_id))
    data["squad_team_ids"] = _ids
    data["snapshot"] = await _snapshot(db, player)
    # The age the SELECTION screens would show for this player under the
    # club's own rule — None when ages are off, or when this player is
    # outside the age the club restricted the display to. Sent alongside the
    # true `age` so a screen that has just saved a date of birth can correct
    # its own roster row without re-reading the whole list, and correct it to
    # what the rest of the club would actually see rather than to the number
    # the person editing happens to be looking at.
    org = await db.get(Organisation, player.organisation_id) if player.organisation_id else None
    data["age_visible"] = visible_age(player.date_of_birth, org)
    return data


@router.get("/{player_id}/profile")
async def get_player_profile(
    player_id: str,
    db: AsyncSession = Depends(get_db),
    club: Organisation = Depends(get_current_club),
    _user: User = Depends(require_cap(MANAGE_PLAYERS)),
):
    """All editable management fields + assigned squad + selection snapshot."""
    player = await db.get(Player, uuid.UUID(player_id))
    # A club admin sees their OWN club's players only. Without this check any
    # admin of any club could read another club's contact details by id.
    if not player or player.organisation_id != club.id:
        raise HTTPException(status_code=404, detail="Player not found")
    return await _full_profile(db, player)


@router.patch("/{player_id}/profile")
async def update_player_profile(
    player_id: str,
    body: PlayerProfileUpdate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_cap(MANAGE_PLAYERS)),
    club: Organisation = Depends(get_current_club),
):
    """Update admin-managed player attributes; returns the same shape as GET."""
    player = await db.get(Player, uuid.UUID(player_id))
    # Same club only, as on the read: otherwise any admin could overwrite another
    # club's player's email, phone or date of birth.
    if not player or player.organisation_id != club.id:
        raise HTTPException(status_code=404, detail="Player not found")
    data = body.model_dump(exclude_unset=True)
    # A player who asked to be removed is not the club's to put back (migration
    # 316). Only an explicit attempt to switch them on is refused; every other
    # edit to their record goes through.
    if player_privacy.is_privacy_hidden(player) and data.get("is_public") is True:
        raise HTTPException(
            status_code=409,
            detail=player_privacy.NAME_MATCH_HOLD_MESSAGE if player_privacy.is_name_match_hold(player)
            else player_privacy.HOLD_MESSAGE)
    if "status" in data and data["status"] not in (None, "active", "inactive"):
        raise HTTPException(status_code=400, detail="status must be 'active' or 'inactive'")
    if "date_of_birth" in data:
        err = dob_error(data["date_of_birth"])
        if err:
            raise HTTPException(status_code=422, detail=err)
    # One rule for what a shirt number is, shared with the Directory and the
    # bulk importer — see services/player_kit.py.
    if "shirt_number" in data:
        data["shirt_number"] = clean_shirt_number(data["shirt_number"])
    if "hero_source" in data:
        data["hero_source"] = _clean_hero_source(data["hero_source"])
    # Capture the effective display name before display_name_override changes,
    # so a rename via this route also gets remembered as an alias — same as
    # the club's rename path (club_admin PATCH /players/{id}).
    old_display_name = player.display_name if "display_name_override" in data else None
    # Squad membership (team_members is authoritative; squad_team_id is the
    # derived primary). Two ways in: squad_team_ids = the whole set (the profile
    # multi-select; [] clears), or the legacy single squad_team_id = "move the
    # primary to this one, keep the rest". Popped before the setattr loop since
    # neither is a plain column; applied after it so status is in place.
    has_multi = "squad_team_ids" in data
    multi_val = data.pop("squad_team_ids", None)
    has_single = "squad_team_id" in data
    single_val = data.pop("squad_team_id", None)
    for key, value in data.items():
        setattr(player, key, value)
    # Marking someone inactive takes them out of EVERY squad in the SAME write.
    # An inactive player is not in this season's selection pool, so leaving them
    # filed in a squad is what makes the Squads board disagree with the roster —
    # and the board would go on offering them for an XI. Gated on this request
    # actually setting the status, so editing an already-inactive player's phone
    # number doesn't quietly move them. Inactive wins over any squad field in the
    # same request. Reactivating does NOT put them back: which squad they belong
    # in now is the club's call, not ours.
    if data.get("status") == "inactive":
        await clear_all_squad_memberships(db, player.organisation_id, player.id)
    elif has_multi:
        ids = await _owned_team_ids(db, player.organisation_id, multi_val or [])
        await set_squad_memberships(db, player.organisation_id, player.id, ids, user.id)
    elif has_single:
        new_id = uuid.UUID(single_val) if single_val else None
        if new_id is not None:
            target = await db.get(Team, new_id)
            if not target or target.organisation_id != player.organisation_id:
                new_id = None  # ignore a foreign / unknown team
        await move_squad_membership(
            db, player.organisation_id, player.id, player.squad_team_id, new_id, user.id)
    if old_display_name and old_display_name != player.display_name:
        await seed_alias_on_rename(db, player.organisation_id, player.id, old_display_name)
    await db.commit()
    if "hero_source" in data:
        # The collectable cards keep a snapshot of the club's players, the pick included, for a few
        # minutes. A new pick has to show on the card now.
        from app.services import player_cards
        player_cards.forget(player.organisation_id)
    await db.refresh(player)
    return await _full_profile(db, player)


class BulkStatusIn(BaseModel):
    player_ids: list[str]
    status: str


# A club's whole history is a few thousand players at most; one request takes them all.
BULK_STATUS_MAX = 5000


@router.post("/bulk-status")
async def bulk_player_status(
    body: BulkStatusIn,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_cap(MANAGE_PLAYERS)),
    club: Organisation = Depends(get_current_club),
):
    """Mark many of the club's players active or inactive in one go (Admin, Players: select, then Mark
    inactive). Same rule as one at a time (`update_player_profile`): going inactive takes a player out of
    every squad in the same write, and going active puts nobody back in a squad. Ids that are not this
    club's are ignored and counted. One audit row for the batch. Commits."""
    if body.status not in ("active", "inactive"):
        raise HTTPException(status_code=400, detail="status must be 'active' or 'inactive'")
    if len(body.player_ids) > BULK_STATUS_MAX:
        raise HTTPException(status_code=422, detail=f"Pick at most {BULK_STATUS_MAX} players at a time.")
    ids: list[uuid.UUID] = []
    for raw in body.player_ids:
        try:
            ids.append(uuid.UUID(str(raw)))
        except (ValueError, TypeError):
            continue
    players = (await db.execute(
        select(Player).where(Player.id.in_(ids), Player.organisation_id == club.id))).scalars().all() if ids else []
    changed_ids: list[str] = []
    for p in players:
        if (p.status or "active") == body.status:
            continue
        p.status = body.status
        changed_ids.append(str(p.id))
        if body.status == "inactive":
            await clear_all_squad_memberships(db, club.id, p.id)
    changed = len(changed_ids)
    if changed:
        name = getattr(user, "display_name", None) or getattr(user, "username", None)
        summary = f"{changed} player{'s' if changed != 1 else ''} marked {body.status}"
        await db.execute(text("""
            INSERT INTO audit_events (organisation_id, user_id, user_name, via, area, action, summary, detail)
            VALUES (CAST(:o AS UUID), CAST(:u AS UUID), :un, 'admin', 'players', 'bulk_status', :s, CAST(:d AS JSONB))"""),
            {"o": str(club.id), "u": str(user.id), "un": name, "s": summary,
             # Exactly who changed, so the batch can be read back and put right.
             "d": json.dumps({"status": body.status, "player_ids": changed_ids})})
    await db.commit()
    return {"updated": changed, "unchanged": len(players) - changed, "not_found": len(body.player_ids) - len(players)}


@router.post("/{player_id}/privacy-release")
async def release_privacy_name_hold(
    player_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_cap(MANAGE_PLAYERS)),
    club: Organisation = Depends(get_current_club),
):
    """Confirm that a player held only because their NAME matches a person who
    asked to be removed is somebody else. Same club only. A person's own
    request is never released here (409): BetterSports lifts those."""
    player = await db.get(Player, uuid.UUID(player_id))
    if not player or player.organisation_id != club.id:
        raise HTTPException(status_code=404, detail="Player not found")
    if not player_privacy.is_name_match_hold(player):
        raise HTTPException(
            status_code=409,
            detail="Only a player held because of a name match can be released here.")
    await player_privacy.release_name_match(
        db, player, by=getattr(user, "username", None) or str(user.id), user_id=user.id)
    await db.commit()
    await db.refresh(player)
    return await _full_profile(db, player)


class PlayerAliasCreate(BaseModel):
    alias_name: str


@router.get("/{player_id}/aliases")
async def list_player_aliases(
    player_id: str,
    db: AsyncSession = Depends(get_db),
    club: Organisation = Depends(get_current_club),
    _user: User = Depends(require_cap(MANAGE_PLAYERS)),
):
    """Former/alternate names recorded for this player (see
    services/player_aliases.py) — auto-seeded whenever the player is renamed,
    or added by hand here for a rename that predates that feature."""
    player = await db.get(Player, uuid.UUID(player_id))
    if not player or player.organisation_id != club.id:
        raise HTTPException(status_code=404, detail="Player not found")
    res = await db.execute(
        text(
            "SELECT id, alias_name, source, created_at FROM player_name_aliases "
            "WHERE player_id = :pid ORDER BY created_at DESC"
        ),
        {"pid": player_id},
    )
    return [
        {"id": str(r[0]), "alias_name": r[1], "source": r[2], "created_at": r[3].isoformat() if r[3] else None}
        for r in res.fetchall()
    ]


@router.post("/{player_id}/aliases")
async def add_player_alias(
    player_id: str,
    body: PlayerAliasCreate,
    db: AsyncSession = Depends(get_db),
    club: Organisation = Depends(get_current_club),
    _user: User = Depends(require_cap(MANAGE_PLAYERS)),
):
    """Manually record a former/alternate name for this player — the fix for
    a rename that happened before this table existed, or any other name a
    live feed (Play.Cricket, a Grassroots scorecard) uses for them that
    doesn't textually match their current name."""
    player = await db.get(Player, uuid.UUID(player_id))
    if not player or player.organisation_id != club.id:
        raise HTTPException(status_code=404, detail="Player not found")
    alias_name = (body.alias_name or "").strip()
    key = normalise_name_key(alias_name)
    if not key:
        raise HTTPException(status_code=400, detail="Alias name cannot be empty")

    existing = await db.execute(
        text("SELECT player_id FROM player_name_aliases WHERE organisation_id = :org AND alias_key = :key"),
        {"org": club.id, "key": key},
    )
    row = existing.fetchone()
    if row and str(row[0]) != player_id:
        raise HTTPException(status_code=409, detail="That name is already an alias for a different player")
    if row:
        return {"status": "ok"}

    await db.execute(
        text(
            "INSERT INTO player_name_aliases (id, organisation_id, player_id, alias_name, alias_key, source) "
            "VALUES (:id, :org, :pid, :name, :key, 'manual')"
        ),
        {"id": str(uuid.uuid4()), "org": club.id, "pid": player_id, "name": alias_name, "key": key},
    )
    await db.commit()
    return {"status": "ok"}


@router.delete("/{player_id}/aliases/{alias_id}")
async def delete_player_alias(
    player_id: str,
    alias_id: str,
    db: AsyncSession = Depends(get_db),
    club: Organisation = Depends(get_current_club),
    _user: User = Depends(require_cap(MANAGE_PLAYERS)),
):
    player = await db.get(Player, uuid.UUID(player_id))
    if not player or player.organisation_id != club.id:
        raise HTTPException(status_code=404, detail="Player not found")
    await db.execute(
        text("DELETE FROM player_name_aliases WHERE id = :id AND player_id = :pid"),
        {"id": alias_id, "pid": player_id},
    )
    await db.commit()
    return {"status": "ok"}


@router.post("/{player_id}/claim")
async def claim_player_profile(
    player_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    player = await db.get(Player, uuid.UUID(player_id))
    if not player:
        raise HTTPException(status_code=404, detail="Player not found")
    if player.claimed:
        raise HTTPException(status_code=409, detail="Profile already claimed")

    player.claimed = True
    player.user_id = current_user.id
    await db.commit()
    return {"status": "claimed", "player_id": player_id}


class ClaimFillInRequest(BaseModel):
    grassroots_participant_id: str
    name: str
    existing_player_id: Optional[str] = None
    reference_note: Optional[str] = None
    # The match the claim was made from. Given, that game's figures for this person are stored too
    # (services/fill_in_stats), so the claim does not wait for a sync that never re-reads the game.
    game_id: Optional[str] = None


async def _claim_game_stats(db: AsyncSession, club, game_id: Optional[str], guid: str, user,
                            kind: str = "new") -> Optional[dict]:
    """Store the claimed person's figures from the match the claim was made from. Returns the
    stored counts, or a note saying why nothing was stored; never fails the claim itself."""
    if not game_id:
        return None
    from app.services import fill_in_stats
    from app.services.grassroots_scores_client import get_match_scorecard
    try:
        gid = str(uuid.UUID(game_id))
        sc = await get_match_scorecard(gid)
        if not sc:
            return {"stored": False, "note": "Cricket Australia didn't send the scorecard, so this game's figures "
                    "weren't stored. Add them on the Fill-in Players screen."}
        res = await fill_in_stats.add_stats(db, club.id, gid, sc, guid, user=user, record_kind=kind)
        return {"stored": True, "added": res["added"]}
    except fill_in_stats.FillInError as e:
        await db.rollback()
        return {"stored": False, "note": e.message}
    except Exception:  # noqa: BLE001 - the player is claimed; the figures can be added later
        await db.rollback()
        logging.getLogger(__name__).exception("claim-fill-in: storing game %s figures failed", game_id)
        return {"stored": False, "note": "This game's figures couldn't be stored. Add them on the Fill-in Players screen."}


@router.post("/claim-fill-in")
async def claim_fill_in(
    body: ClaimFillInRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_cap(MANAGE_PLAYERS)),
    club: Organisation = Depends(get_current_club),
):
    """Promote a scorecard fill-in (a borrowed player, never a redacted one —
    there's no identity to claim there) into a real `players` row for this
    club, so future syncs and this game's own stats attach to a real player
    instead of a name-only row.

    Uses the same identity scheme sync.py's `_resolve_org_player` mints from a
    CA participant GUID (id = the raw GUID, or uuid5(org, guid) only on a
    genuine cross-club collision; grassroots_id = the raw GUID) — a later sync
    recognises the row by (org, grassroots_id) and attaches to it rather than
    minting a duplicate. Re-claiming the same participant is idempotent (finds
    the existing row by grassroots_id and updates it instead of duplicating).

    `existing_player_id`, if given, means the fill-in turned out to already be
    one of our registered players under a different scorecard identity (a
    GR-uuid mismatch) rather than a genuinely new person — delegates to the
    existing merge-players flow rather than reimplementing it.

    `reference_note` (e.g. a pasted PlayHQ profile URL) is stored verbatim for
    the club's own record-keeping. It is NOT parsed or verified — PlayHQ's
    player-profile pages are a client-rendered app behind bot protection with
    no documented public lookup API, so there is no reliable way to resolve a
    pasted URL back to a real participant id server-side.
    """
    guid = (body.grassroots_participant_id or "").strip()
    name = (body.name or "").strip()
    if not guid or not name:
        raise HTTPException(status_code=400, detail="grassroots_participant_id and name are required")
    try:
        uuid.UUID(guid)
    except ValueError:
        raise HTTPException(status_code=400, detail="grassroots_participant_id is not a valid id")

    existing_res = await db.execute(
        select(Player).where(
            Player.organisation_id == club.id,
            Player.grassroots_id == guid,
        )
    )
    player = existing_res.scalar_one_or_none()

    new_id = None
    if player is None:
        # The rule sync.py's _resolve_org_player uses, so this row and a future
        # sync agree on the same id: a per-club uuid5 only when the raw GUID is
        # already a player elsewhere, and a row the club already has under
        # either id is taken back rather than inserted again.
        from app.services import player_identity
        player, new_id = await player_identity.resolve(db, club.id, guid)
    if player is None:
        player = Player(id=new_id, name=name, organisation_id=club.id, grassroots_id=guid)
        await player_privacy.protect_new_player(db, player, guid)
        db.add(player)
        try:
            await db.flush()
        except IntegrityError:
            # Two admins claiming the same fill-in at once — re-fetch rather
            # than 500.
            await db.rollback()
            existing_res = await db.execute(
                select(Player).where(
                    Player.organisation_id == club.id,
                    Player.grassroots_id == guid,
                )
            )
            player = existing_res.scalar_one_or_none()
            if player is None:
                raise HTTPException(status_code=409, detail="Could not claim this fill-in — try again")
            player.name = name
    else:
        player.name = name

    if body.reference_note is not None:
        player.claim_note = body.reference_note.strip() or None
    await db.commit()
    await db.refresh(player)

    if body.existing_player_id:
        keep_id = uuid.UUID(body.existing_player_id)
        if keep_id != player.id:
            from app.routers.admin import merge_players, MergeRequest
            await merge_players(
                MergeRequest(
                    keep_player_id=str(keep_id),
                    remove_player_id=str(player.id),
                    org_id=str(club.id),
                ),
                db=db,
                current_user=current_user,
            )
            return {"status": "merged", "player_id": str(keep_id),
                    "game_stats": await _claim_game_stats(db, club, body.game_id, guid, current_user, "linked")}

    player_id = str(player.id)
    return {"status": "created", "player_id": player_id,
            "game_stats": await _claim_game_stats(db, club, body.game_id, guid, current_user)}
