"""Admin API routes — all require authentication."""
import json as _json
import secrets as _secrets
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form, BackgroundTasks
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, null as _sql_null
from pydantic import BaseModel
from typing import Optional
import uuid
import io
import csv
import re
from pathlib import Path

from app.services.natural_order import natural_key
from app.auth.capabilities import (
    MANAGE_AWARDS, MANAGE_MERGES, MANAGE_PLAYERS, RUN_SYNC, require_any_cap, require_cap, require_full_admin,
)  # route gates added by the access audit
from app.models.db import (
    User, Organisation, ClubMembership, Player, Season, Grade, ManualPartnershipRecord,
    PlayerSyncRequest, Sponsor, ClubOnboardingRequest, ClubUnpauseRequest, OrgModuleSubscription,
    ModuleActionRequest, CommsLimitRequest, MarketingClub, SyncRun, OnboardingWizardState, Team, SelfServeIdempotencyKey, get_db
)
from sqlalchemy import text as _text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload, aliased as _orm_aliased
import asyncio
import logging as _logging
from app.routers.auth import get_current_user, get_current_club, require_super_admin, _hash_password
from app.services import access as access_service
from app.auth.capabilities import (
    require_cap, effective_capabilities, ALL_CAPABILITIES,
    MANAGE_SETTINGS, MANAGE_MERGES, MANAGE_USERS, MANAGE_SPONSORS, RUN_HARD_REFRESH, RUN_SYNC,
    MANAGE_MILESTONES, MANAGE_AWARDS,
)
from app.auth.modules import (
    ALL_MODULES, MANAGED_MODULES, ALL_STATUSES, ALL_BILLING_CYCLES, org_entitled_modules,
    STATUS_TRIAL, STATUS_ACTIVE, org_default_trial_days, MODULE_CORE,
    BILLABLE_MODULES, BILLABLE_MODULE_NAMES, billing_key_for, STATUS_PRIORITY,
)
from app.services import junior_hiding
from app.services import club_page_images
from app.services import public_cache
from app.services.side_size import valid_side_size
from app.services.milestone_rules import (
    DEFAULT_STEPS as MILESTONE_DEFAULT_STEPS, PRESET_STEPS as MILESTONE_PRESETS,
    STATS as MILESTONE_STATS, STEP_LIMITS as MILESTONE_LIMITS, step_problem,
)
from app.services import sponsor_tiers
from app.services import section_names
from app.services import senior_tally
from app.services import club_trial_window
from app.services import honour_layout
from app.services import honours as honours_service
from app.services import post_sponsors
from app.services import card_sponsors
from app.services import player_privacy
from app.services import module_subscriptions as mod_subs
from app.services import comms_limits
from app.services import club_requests
from app.services import club_lock
from app.services import stats_display
from app.services import stripe_client
from stripe import error as stripe_error
from datetime import date as _date, datetime as _datetime, timezone as _timezone, timedelta as _timedelta
from app.services import playhq_client
from app.services.game_status import NOT_PLAYED_SQL_LIST
from app.services.name_format import name_sort_key
from app.services import fonts as font_service
from app.services import theme_config as theme_config_service
from app.services import starter_brand as starter_brand_service
from app.services import grade_scope
from app.services import player_age

# Keep strong references to background tasks so they aren't GC'd before completing
_background_tasks: set = set()
# Per-player deep sync locks
_player_sync_running: set = set()


async def _org_billable_module_keys(session, org_id) -> list:
    """The billing_pricing-shaped module keys this org CURRENTLY holds (any
    ACTIVE_STATUSES row; Core excluded, matching org_entitled_modules' own
    exclusion) — for a CRM platform deal's module_keys/value, and for
    deciding whether a cancel has left the org holding nothing at all. Always
    opens its own query (no relationship pre-load assumed) since every
    caller is a background task with a fresh session."""
    from app.models.db import Organisation
    from app.auth.modules import org_entitled_modules, billing_key_for, BILLABLE_MODULES
    org = (await session.execute(
        select(Organisation).options(selectinload(Organisation.module_subscriptions))
        .where(Organisation.id == org_id)
    )).scalar_one_or_none()
    if org is None:
        return []
    held = org_entitled_modules(org) & set(BILLABLE_MODULES)
    return sorted({billing_key_for(m) for m in held})


def _sync_club_to_crm(org_id, crm_trigger: Optional[str] = None,
                      won_module_keys: Optional[list] = None) -> None:
    """Fire-and-forget: bring one club's sales pipeline into line after a
    subscription change, and rescore it. Never raises into the request.

    ``crm_trigger`` is what moves the deal. It's one of ``crm_rules.TRIGGERS``'
    subscription/trial keys ('trial_requested' | 'trial_started' |
    'subscription_won' | 'subscription_cancelled') — the STAGE each one
    resolves to (and whether it's even enabled at all) is a super-admin
    configured automation rule (services/crm_rules.py), not hardcoded here.
    'subscription_cancelled' re-checks this org's CURRENTLY held billable
    modules (after the caller's own commit) and only fires if none are left —
    a partial cancel (one module of several) shouldn't demote a deal that's
    still live for everything else the club holds.

    ``won_module_keys`` is what the club has just PAID for, and is only
    meaningful alongside 'subscription_won'. Given it, the deal is recorded at
    exactly those modules' price rather than at the running forecast — so a
    club that was forecast at the full bundle and bought Stats alone is won at
    Stats, and an existing club adding one module is won at that module rather
    than at everything it now holds. That figure is what a rep's commission is
    calculated from, so it has to be what was actually bought."""
    async def _run():
        try:
            from app.models.db import async_session_maker
            from app.services import crm as crm_service, crm_rules
            from app.services.club_directory import link_org_to_marketing_club
            async with async_session_maker() as session:
                if crm_trigger == "subscription_cancelled":
                    held = await _org_billable_module_keys(session, org_id)
                    if held:
                        return   # a partial cancel leaves the deal alone
                org = await session.get(Organisation, org_id,
                                        options=[selectinload(Organisation.module_subscriptions)])
                if org is None:
                    return
                # A super-admin-onboarded club's directory row is often left
                # unlinked (only self-serve links it at signup). Link it now, so
                # the deal's card can see this org's subscription/trial state —
                # without this the trial event below finds no deal to advance and
                # the card shows neither an expired-trial badge nor an hourglass.
                mc = await link_org_to_marketing_club(session, org)
                if mc is None:
                    return
                match = None
                if crm_trigger:
                    pipeline = await crm_service.ensure_platform_pipeline(session)
                    match = await crm_rules.resolve(session, pipeline, crm_trigger)
                if match is not None:
                    exact = bool(won_module_keys) and crm_trigger == "subscription_won"
                    modules = (sorted(set(won_module_keys)) if exact
                              else await _org_billable_module_keys(session, org_id))
                    await crm_service.sync_platform_deal_for_club(
                        session, mc, stage_key=match["stage_key"], source="auto_trial",
                        module_keys=modules, advance_only=not match["force"],
                        exact_value=exact)
                # Rescore the club and check the score-based
                # Target/Contacted -> Engaged rule right now: a subscription
                # change is exactly the kind of discrete event that shouldn't
                # wait for the nightly sweep. Runs whether or not a trigger
                # moved the deal, and is a harmless no-op once the deal above
                # is already past Engaged (a trial_started rule's own move to
                # Trial, say).
                await crm_service.sync_engagement_promotion(session, mc, org)
                await session.commit()
        except Exception:
            _logging.getLogger(__name__).exception("crm sync failed")
    task = asyncio.create_task(_run())
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)


def _queue_admin_contact_sync(club_id) -> None:
    """Put this club's admins on BetterCricket's internal club-admin list.

    Fire-and-forget on its own session, so it can never fail the request that
    created the admin. CALL IT AFTER THE COMMIT — the task reads its own session
    and would not see an uncommitted membership. Imported lazily to keep the
    router's import graph as it is."""
    from app.services.admin_contact_list import queue_sync
    queue_sync(club_id)


router = APIRouter(prefix="/club-admin", tags=["club-admin"])


# ---------------------------------------------------------------------------
# Players
# ---------------------------------------------------------------------------

@router.get("/players")
async def list_players(
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(Player).where(Player.organisation_id == club.id)
    )
    # Surname-first order for everyone, including free-text display overrides
    # (which a plain alphabetical sort would order by first name). See
    # name_sort_key — mirrors the public squad list in routers/players.py.
    players = sorted(result.scalars().all(), key=lambda p: name_sort_key(p.display_name))

    # Last appearance per player (most recent game date) — lets the selection
    # surfaces filter out players who haven't played in N years. One grouped
    # query rather than N per-player lookups.
    last_played: dict[str, str] = {}
    lp_res = await db.execute(_text(
        "SELECT ga.player_id, MAX(g.played_at) AS last_played "
        "FROM game_appearances ga JOIN games g ON ga.game_id = g.id "
        "JOIN players p ON ga.player_id = p.id "
        "WHERE p.organisation_id = :org GROUP BY ga.player_id"
    ), {"org": club.id})
    for pid, lp in lp_res.fetchall():
        last_played[str(pid)] = lp.isoformat() if lp else None

    # Dormant / current, by the one definition every BetterSelect screen uses
    # (services/dormancy.py, the club's own window, "no longer dormant" marks
    # honoured). The Players list's Active filter reads these.
    from app.routers.availability import DEFAULT_DORMANCY_MONTHS, months_ago
    from app.services import dormancy
    dormancy_cutoff = months_ago(
        _date.today(), club.dormancy_months if club.dormancy_months else DEFAULT_DORMANCY_MONTHS)

    def _is_dormant(p: Player) -> bool:
        lp = last_played.get(str(p.id))
        return dormancy.is_dormant(_date.fromisoformat(lp) if lp else None, p.dormancy_cleared_on, dormancy_cutoff)

    # Every squad each player is in (team_members is authoritative for the
    # multi-squad Squads board). The single squad_team_id below is the derived
    # primary; the board reads squad_team_ids so a player shows in every squad
    # they belong to. One grouped query.
    squad_ids: dict[str, list] = {}
    sm_res = await db.execute(_text(
        "SELECT player_id, team_id FROM team_members WHERE organisation_id = :org"
    ), {"org": club.id})
    for pid, tid in sm_res.fetchall():
        squad_ids.setdefault(str(pid), []).append(str(tid))

    def _squad_team_ids(p: Player) -> list[str]:
        ids = list(squad_ids.get(str(p.id), []))
        # Fold in the primary for any legacy row that predates team_members
        # mirroring, so the board never shows an assigned player as unassigned.
        if p.squad_team_id and str(p.squad_team_id) not in ids:
            ids.append(str(p.squad_team_id))
        return ids

    return [
        {
            "id": str(p.id),
            "name": p.name,
            "display_name": p.display_name,
            "display_name_override": p.display_name_override,
            "playhq_id": p.playhq_id,
            "photo_url": p.photo_url,
            # The post designer builds its lineup from THIS list, so the hero
            # photo, the action shot and the club's pick between them have to
            # ride along here or the hero slot never sees them.
            "hero_photo_url": p.hero_photo_url,
            "action_photo_url": p.action_photo_url,
            "hero_source": p.hero_source,
            # Squad Cards prints each player's shirt number.
            "shirt_number": p.shirt_number,
            "gender": p.gender,
            "is_player": p.is_player,
            "player_role": p.player_role,
            "is_overseas": p.is_overseas,
            "overseas_country": p.overseas_country,
            "batting_hand": p.batting_hand,
            "bowling_action": p.bowling_action,
            "bowling_type": p.bowling_type,
            "is_opening_batsman": p.is_opening_batsman,
            "skill_positions": p.skill_positions or [],
            "status": p.status,
            "is_public": p.is_public is not False,
            "is_financial_override": p.is_financial_override,
            "trained_override": p.trained_override,
            "squad_team_id": str(p.squad_team_id) if p.squad_team_id else None,
            "squad_team_ids": _squad_team_ids(p),
            "last_played": last_played.get(str(p.id)),
            "dormancy_cleared_on": p.dormancy_cleared_on.isoformat() if p.dormancy_cleared_on else None,
            "is_dormant": _is_dormant(p) and p.status != "inactive",
            "is_current": p.status != "inactive" and not _is_dormant(p),
            # Age, not date of birth, and only when the club's own
            # BetterSelect setting says so (migration 269) — a club showing
            # ages for its juniors alone should not be sending its adults'
            # ages to a browser that has merely been told not to draw them.
            # The BetterSelect roster renders it; Admin → Players doesn't.
            "age": player_age.visible_age(p.date_of_birth, club),
        }
        for p in players
    ]


class PlayerPatch(BaseModel):
    display_name_override: Optional[str] = None
    playhq_id: Optional[str] = None
    gender: Optional[str] = None
    is_player: Optional[bool] = None
    player_role: Optional[str] = None
    is_overseas: Optional[bool] = None
    overseas_country: Optional[str] = None
    batting_hand: Optional[str] = None
    bowling_action: Optional[str] = None
    bowling_type: Optional[str] = None
    is_opening_batsman: Optional[bool] = None


@router.patch("/players/{player_id}", dependencies=[Depends(require_cap(MANAGE_PLAYERS))])
async def patch_player(
    player_id: str,
    data: PlayerPatch,
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    player = await db.get(Player, uuid.UUID(player_id))
    if not player or player.organisation_id != club.id:
        raise HTTPException(status_code=404, detail="Player not found")

    if data.display_name_override is not None:
        player.display_name_override = data.display_name_override.strip() or None
    if data.playhq_id is not None:
        new_phq = data.playhq_id.strip() or None
        if new_phq and new_phq != player.playhq_id:
            # Check no other player in this org already holds this PHQ ID
            conflict = await db.execute(
                select(Player).where(
                    Player.organisation_id == club.id,
                    Player.playhq_id == new_phq,
                    Player.id != player.id,
                )
            )
            if conflict.scalar_one_or_none():
                raise HTTPException(status_code=409, detail="Another player already has this PlayHQ ID")
        player.playhq_id = new_phq
    if data.gender is not None:
        player.gender = data.gender.strip() or None
    if data.is_player is not None:
        player.is_player = data.is_player
    if data.player_role is not None:
        player.player_role = data.player_role.strip() or None
        _forget_cards(player)   # the cards filter by role, and read it from the snapshot
    if data.is_overseas is not None:
        player.is_overseas = data.is_overseas
    if data.overseas_country is not None:
        player.overseas_country = data.overseas_country.strip() or None
    if data.batting_hand is not None:
        player.batting_hand = data.batting_hand.strip() or None
    if data.bowling_action is not None:
        player.bowling_action = data.bowling_action.strip() or None
    if data.bowling_type is not None:
        player.bowling_type = data.bowling_type.strip() or None
    if data.is_opening_batsman is not None:
        player.is_opening_batsman = data.is_opening_batsman
    await db.commit()
    return {
        "id": str(player.id),
        "display_name": player.display_name,
        "display_name_override": player.display_name_override,
        "playhq_id": player.playhq_id,
        "gender": player.gender,
        "is_player": player.is_player,
        "player_role": player.player_role,
        "is_overseas": player.is_overseas,
        "overseas_country": player.overseas_country,
        "batting_hand": player.batting_hand,
        "bowling_action": player.bowling_action,
        "bowling_type": player.bowling_type,
        "is_opening_batsman": player.is_opening_batsman,
    }


class PlayerCreate(BaseModel):
    # Either first + last, or a single free-text `name` as it was written on
    # whatever the admin is looking at — a scorecard photo names people
    # "G Evans" or "Evans, G", and asking someone mid-import to split that by
    # hand is exactly the step that makes them give up and leave the row
    # unmatched.
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    name: Optional[str] = None
    playhq_id: Optional[str] = None
    display_name_override: Optional[str] = None
    # The profile role ("All Rounder"), so a player typed into a lineup post
    # carries their role and icon with them. Optional: every other creator
    # (scorecard reader, imports) leaves it empty as before.
    player_role: Optional[str] = None


# The profile roles (frontend lib/playerAttributes.ROLE_OPTS) and the skill
# codes the selection filters key on, derived from the role as the profile
# editor derives them (ROLE_TO_SKILLS).
_PLAYER_ROLE_SKILLS = {
    "Batter": ["BAT"], "Bowler": ["BWL"], "All Rounder": ["ALL"],
    "Wicketkeeper": ["WKT"], "Wicketkeeper-Batter": ["WKT", "BAT"],
}


def _split_written_name(written: str) -> tuple[str, str]:
    """``(first, last)`` from a name as a human wrote it.

    Handles the two shapes a card or a roster actually uses — "Evans, G"
    (the stored convention) and "G Evans" — and returns an empty first name
    for a mononym rather than guessing one, so "Wittingslow" stays
    "Wittingslow" instead of becoming ", Wittingslow".
    """
    written = " ".join((written or "").split())
    if "," in written:
        last, _, first = written.partition(",")
        return first.strip(), last.strip()
    parts = written.split()
    if len(parts) < 2:
        return "", written
    return " ".join(parts[:-1]), parts[-1]


@router.post("/players", dependencies=[Depends(require_cap(MANAGE_PLAYERS))])
async def create_player(
    data: PlayerCreate,
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    if data.name and not (data.first_name or data.last_name):
        first, last = _split_written_name(data.name)
    else:
        first = (data.first_name or "").strip()
        last = (data.last_name or "").strip()
    if not last:
        raise HTTPException(status_code=422, detail="A player name is required")

    # A mononym is stored as-is; everyone else keeps the "Last, First"
    # convention the sync writes, which is what keeps the roster in surname
    # order (see name_sort_key).
    name = f"{last}, {first}" if first else last
    phq_id = data.playhq_id.strip() if data.playhq_id else None
    override = data.display_name_override.strip() or None if data.display_name_override else None

    if phq_id:
        conflict = await db.execute(
            select(Player).where(
                Player.organisation_id == club.id,
                Player.playhq_id == phq_id,
            )
        )
        if conflict.scalar_one_or_none():
            raise HTTPException(status_code=409, detail="Another player already has this PlayHQ ID")

    role = (data.player_role or "").strip() or None
    if role and role not in _PLAYER_ROLE_SKILLS:
        raise HTTPException(status_code=422, detail="Unknown player role")

    player = Player(
        id=uuid.uuid4(),
        name=name,
        organisation_id=club.id,
        playhq_id=phq_id,
        display_name_override=override,
        player_role=role,
        skill_positions=list(_PLAYER_ROLE_SKILLS[role]) if role else [],
    )
    db.add(player)
    await db.commit()
    return {
        "id": str(player.id),
        "name": player.name,
        "display_name": player.display_name,
        "display_name_override": player.display_name_override,
        "playhq_id": player.playhq_id,
        "player_role": player.player_role,
        "skill_positions": player.skill_positions or [],
        "photo_url": player.photo_url,
        "hero_photo_url": player.hero_photo_url,
        "action_photo_url": player.action_photo_url,
        "hero_source": player.hero_source,
        "is_player": player.is_player,
    }


class PlayerSimilarQuery(BaseModel):
    name: str


@router.post("/players/similar", dependencies=[Depends(require_cap(MANAGE_PLAYERS))])
async def similar_players(
    data: PlayerSimilarQuery,
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Players this club already holds who might be the person just typed, best
    first. Read-only: the caller offers them and the admin decides, so a hand-typed
    player is not minted twice. Registered before ``/players/{player_id}`` routes
    only matters for GET; this is a POST on a fixed path."""
    from app.services.similar_players import find_similar
    return {"candidates": await find_similar(db, club.id, data.name)}


# ---------------------------------------------------------------------------
# Seasons
# ---------------------------------------------------------------------------

@router.get("/seasons")
async def list_seasons(
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    from app.routers.organisations import _season_sort_key
    from app.services.season_aliases import load_active_alias_map, load_reverse_alias_map
    result = await db.execute(
        select(Season).where(Season.organisation_id == club.id)
    )
    seasons = sorted(result.scalars().all(), key=_season_sort_key)
    alias_map = await load_active_alias_map(db, club.id)
    reverse_map = await load_reverse_alias_map(db, club.id)
    name_by_id = {str(s.id): s.name for s in seasons}
    return [
        {
            "id": str(s.id),
            "name": s.name,
            "year": s.year,
            # grassroots_id is the "came from the sync" marker (a manually
            # created season never has one) — the Seasons page uses this to
            # only offer Delete on rows the delete endpoint could ever accept.
            "synced": s.grassroots_id is not None,
            "synced_at": s.synced_at,
            "display_order": s.display_order,
            "alias_of": reverse_map.get(str(s.id)),
            "aliases": [
                {"id": aid, "name": name_by_id.get(aid, "")}
                for aid in alias_map.get(str(s.id), [])
            ],
        }
        for s in seasons
    ]


class SeasonReorderItem(BaseModel):
    id: str
    display_order: int


@router.put("/seasons/reorder", dependencies=[Depends(require_cap(MANAGE_MERGES))])
async def reorder_seasons(
    items: list[SeasonReorderItem],
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    for item in items:
        season = await db.get(Season, uuid.UUID(item.id))
        if season and season.organisation_id == club.id:
            season.display_order = item.display_order
    await db.commit()
    return {"ok": True}


# ---------------------------------------------------------------------------
# Season merges (aliases) — admin can merge Summer 25/26 + Winter 25/26 into
# one canonical season for display + aggregation. Soft model: no row rewrites.
# ---------------------------------------------------------------------------


@router.get("/season-merges")
async def list_season_merges(
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """All season-alias rows (active + undone) for this club, newest first."""
    rows = await db.execute(
        _text(
            """
            SELECT
                sa.id,
                sa.merged_at,
                sa.undone_at,
                sa.canonical_season_id,
                sa.alias_season_id,
                cs.name AS canonical_name,
                als.name AS alias_name
            FROM season_aliases sa
            JOIN seasons cs  ON cs.id  = sa.canonical_season_id
            JOIN seasons als ON als.id = sa.alias_season_id
            WHERE sa.org_id = :org
            ORDER BY sa.merged_at DESC
            LIMIT 200
            """
        ),
        {"org": str(club.id)},
    )
    return [
        {
            "id": r["id"],
            "merged_at": r["merged_at"].isoformat() if r["merged_at"] else None,
            "undone": r["undone_at"] is not None,
            "canonical_id": str(r["canonical_season_id"]),
            "canonical_name": r["canonical_name"],
            "alias_id": str(r["alias_season_id"]),
            "alias_name": r["alias_name"],
        }
        for r in rows.mappings().all()
    ]


class SeasonMergeRequest(BaseModel):
    canonical_season_id: str
    alias_season_id: str


@router.post("/season-merges", dependencies=[Depends(public_cache.rebuild_after("merge"))])
async def create_season_merge(
    req: SeasonMergeRequest,
    current_user: User = Depends(require_cap(MANAGE_MERGES)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Mark `alias_season_id` as merged into `canonical_season_id`.

    Both seasons must belong to this club. If the canonical is itself
    already an alias of a deeper canonical, the merge is chained up so
    aliases always point at the deepest canonical (no cycles, no two-hop
    resolution at query time).
    """
    if req.canonical_season_id == req.alias_season_id:
        raise HTTPException(status_code=400, detail="Canonical and alias are the same season")

    try:
        canonical_uuid = uuid.UUID(req.canonical_season_id)
        alias_uuid = uuid.UUID(req.alias_season_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid season id")

    # Both seasons must belong to this club.
    for sid in (canonical_uuid, alias_uuid):
        season = await db.get(Season, sid)
        if not season or season.organisation_id != club.id:
            raise HTTPException(status_code=404, detail=f"Season {sid} not found in this club")

    # If the canonical is itself currently an alias, redirect through.
    chain = await db.execute(
        _text(
            "SELECT canonical_season_id FROM season_aliases "
            "WHERE org_id = :org AND alias_season_id = :a AND undone_at IS NULL"
        ),
        {"org": str(club.id), "a": str(canonical_uuid)},
    )
    chain_row = chain.first()
    resolved_canonical = str(chain_row[0]) if chain_row else str(canonical_uuid)

    if resolved_canonical == str(alias_uuid):
        raise HTTPException(status_code=400, detail="That merge would create a cycle")

    # If alias is itself currently a canonical for other merges, redirect
    # those rows to the new deeper canonical so we never need multi-hop.
    await db.execute(
        _text(
            "UPDATE season_aliases SET canonical_season_id = :new "
            "WHERE org_id = :org AND canonical_season_id = :old AND undone_at IS NULL"
        ),
        {"new": resolved_canonical, "org": str(club.id), "old": str(alias_uuid)},
    )

    # If this exact alias is already mapped (active), retire that row first.
    await db.execute(
        _text(
            "UPDATE season_aliases SET undone_at = NOW() "
            "WHERE org_id = :org AND alias_season_id = :a AND undone_at IS NULL"
        ),
        {"org": str(club.id), "a": str(alias_uuid)},
    )

    await db.execute(
        _text(
            "INSERT INTO season_aliases (org_id, canonical_season_id, alias_season_id) "
            "VALUES (:org, :c, :a)"
        ),
        {"org": str(club.id), "c": resolved_canonical, "a": str(alias_uuid)},
    )

    from app.services.audit_log import log_activity
    await log_activity(
        db, org_id=club.id, user_id=current_user.id,
        action="merge_seasons", target_type="season", target_id=resolved_canonical,
        details={
            "canonical_season_id": resolved_canonical,
            "alias_season_id": str(alias_uuid),
        },
    )

    await db.commit()
    return {"status": "merged", "canonical_id": resolved_canonical, "alias_id": str(alias_uuid)}


@router.post("/season-merges/{merge_id}/undo", dependencies=[Depends(public_cache.rebuild_after("merge"))])
async def undo_season_merge(
    merge_id: int,
    current_user: User = Depends(require_cap(MANAGE_MERGES)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        _text(
            "UPDATE season_aliases SET undone_at = NOW() "
            "WHERE id = :id AND org_id = :org AND undone_at IS NULL "
            "RETURNING id"
        ),
        {"id": merge_id, "org": str(club.id)},
    )
    if result.first() is None:
        raise HTTPException(status_code=404, detail="Merge not found or already undone")

    from app.services.audit_log import log_activity
    await log_activity(
        db, org_id=club.id, user_id=current_user.id,
        action="undo_merge_seasons", target_type="season_alias",
        target_id=str(merge_id),
    )
    await db.commit()
    return {"status": "undone"}


# ---------------------------------------------------------------------------
# Activity log — append-only record of sensitive admin actions
# ---------------------------------------------------------------------------


@router.get("/activity-log")
async def list_activity_log(
    limit: int = 100,
    current_user: User = Depends(require_cap(MANAGE_USERS)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Recent admin actions for this club, newest first."""
    limit = max(1, min(limit, 500))
    rows = await db.execute(
        _text(
            """
            SELECT
                al.id,
                al.created_at,
                al.action,
                al.target_type,
                al.target_id,
                al.details,
                al.user_id,
                u.email AS user_email
            FROM audit_logs al
            LEFT JOIN users u ON u.id = al.user_id
            WHERE al.org_id = :org
            ORDER BY al.created_at DESC
            LIMIT :lim
            """
        ),
        {"org": str(club.id), "lim": limit},
    )
    return [
        {
            "id": r["id"],
            "created_at": r["created_at"].isoformat() if r["created_at"] else None,
            "action": r["action"],
            "target_type": r["target_type"],
            "target_id": r["target_id"],
            "user_email": r["user_email"],
            "details": r["details"] or {},
        }
        for r in rows.mappings().all()
    ]


# ---------------------------------------------------------------------------
# Grades — display name overrides
# ---------------------------------------------------------------------------

@router.get("/grades")
async def list_grades(
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """List distinct grade names for this org with any display_name_override set."""
    from sqlalchemy import text
    rows = await db.execute(
        text("""
            SELECT
                gr.name AS original_name,
                COALESCE(MAX(gr.display_name_override), gr.name) AS display_name,
                MAX(gr.display_name_override) AS display_name_override,
                COUNT(DISTINCT g.id) AS games
            FROM grades gr
            JOIN seasons s ON s.id = gr.season_id
            LEFT JOIN games g ON g.grade_id = gr.id
            WHERE s.organisation_id = :org_id
            GROUP BY gr.name
            ORDER BY gr.name
        """),
        {"org_id": str(club.id)},
    )
    return [dict(r) for r in rows.mappings().all()]


class GradeRenamePatch(BaseModel):
    original_name: str
    display_name_override: Optional[str] = None


@router.patch("/grades/rename", dependencies=[Depends(require_cap(MANAGE_MERGES)), Depends(public_cache.rebuild_after("merge"))])
async def rename_grade(
    data: GradeRenamePatch,
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Set or clear a display_name_override on all grade rows with the given name in this org."""
    from sqlalchemy import text
    override = data.display_name_override.strip() if data.display_name_override else None
    override = override or None
    result = await db.execute(
        text("""
            UPDATE grades gr
            SET display_name_override = :override
            FROM seasons s
            WHERE gr.season_id = s.id
              AND s.organisation_id = :org_id
              AND gr.name = :original_name
        """),
        {"override": override, "org_id": str(club.id), "original_name": data.original_name},
    )
    await db.commit()
    return {"updated": result.rowcount, "original_name": data.original_name, "display_name_override": override}


# ---------------------------------------------------------------------------
# Games (read-only list — PlayHQ is source of truth)
# ---------------------------------------------------------------------------

@router.get("/games")
async def list_games(
    season_id: Optional[str] = None,
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    from sqlalchemy import text
    from app.services.club_grades import club_game_sql
    from app.services.season_aliases import resolve_season_filter
    # Reads `v_effective_games` (synced `games` ∪ imported/hand-uploaded
    # `manual_games`), so a club whose season came in from CricketStatz or an
    # uploaded scorecard sees its matches here too — not only its CA-synced
    # ones. Scope and season come off the VIEW'S OWN season_id/organisation_id
    # columns (migration 169), never by joining through grade_id: a manual game
    # can legitimately have no grade, and reading `organisation_id` off the view
    # avoids the blanket `source = 'manual'` cross-club leak (see v8.76.1). A game
    # belongs to no club, so "ours" is the standard predicate (`club_game_sql`: the
    # view's owner OR we are the home/away side), never the owner column alone: a
    # fixture another synced club created first would otherwise be missing here. The
    # grade/season joins are therefore LEFT (a grade-less manual game keeps its
    # row) and only supply display names.
    #
    # `status` is CA's own word for the fixture (migration 266) and
    # `players_named` is how many of ours were in the side. Together they are
    # what lets this screen show a club exactly which fixtures were called off
    # and how many players' match counts that keeps clean — the club can see
    # the correction rather than wondering why our figure disagrees with
    # PlayHQ's. Both are synced-only: a manual game carries a NULL status, so
    # the CASE never fires and it never appears in the called-off panel.
    query = """
        SELECT g.id, g.played_at, g.home_team, g.away_team, g.result, g.winning_team,
               g.status, g.source,
               CASE WHEN g.status IN (""" + NOT_PLAYED_SQL_LIST + """) THEN (
                   SELECT COUNT(*) FROM game_appearances ga
                   JOIN players gp ON gp.id = ga.player_id AND gp.organisation_id = CAST(:org_id AS UUID)
                   WHERE ga.game_id = g.id
               ) ELSE NULL END AS players_named,
               COALESCE(gr.display_name_override, gr.name) AS grade_name, s.name AS season_name
        FROM v_effective_games g
        LEFT JOIN grades gr ON gr.id = g.grade_id
        LEFT JOIN seasons s ON s.id = g.season_id
        WHERE """ + club_game_sql("g", "org_id") + """
    """
    params: dict = {"org_id": str(club.id)}
    if season_id:
        # A game belongs to no club: a fixture another synced club created first sits under
        # THAT club's season row, so the same real-world season is matched across clubs.
        query += " AND g.season_id = ANY(CAST(:season_ids AS uuid[]))"
        params["season_ids"] = await resolve_season_filter(db, club.id, season_id, include_shared=True) or [season_id]
    query += " ORDER BY g.played_at DESC NULLS LAST LIMIT 200"

    rows = await db.execute(text(query), params)
    return [
        {
            "id": str(r.id),
            "played_at": r.played_at.isoformat() if r.played_at else None,
            "home_team": r.home_team,
            "away_team": r.away_team,
            "result": r.result,
            "winning_team": r.winning_team,
            "status": r.status,
            "source": r.source,
            "players_named": r.players_named,
            "grade": r.grade_name,
            "season": r.season_name,
        }
        for r in rows.mappings().all()
    ]


# ---------------------------------------------------------------------------
# Club settings
# ---------------------------------------------------------------------------

class SettingsPatch(BaseModel):
    name: Optional[str] = None
    contact_email: Optional[str] = None
    primary_color: Optional[str] = None
    accent_color: Optional[str] = None
    theme_mode: Optional[str] = None
    theme_config: Optional[dict] = None
    # Public-site typography — see _sanitize_font_config. Choosing between an
    # already-uploaded file and a curated preset, or clearing back to the app
    # default; the uploaded bytes themselves only ever come from POST /font/{role}.
    font_config: Optional[dict] = None
    player_name_format: Optional[str] = None
    dormancy_months: Optional[int] = None
    default_team_size: Optional[int] = None
    # Show a player's age on BetterSelect's selection board and roster
    # (migration 269), and for whom. select_show_age_under is a genuine
    # tri-state on the wire: absent leaves it alone, null means every
    # player, a number means only players under that age. Read through
    # model_fields_set below for that reason.
    select_show_age: Optional[bool] = None
    select_show_age_under: Optional[int] = None
    # Public player-profile attribute visibility (overseas is always shown).
    public_show_role: Optional[bool] = None
    public_show_batting: Optional[bool] = None
    public_show_bowling: Optional[bool] = None
    public_show_opening: Optional[bool] = None
    public_show_gender: Optional[bool] = None
    include_fill_ins_in_stats: Optional[bool] = None
    # Whether a game a player was marked as a substitute fielder in counts (services/game_exclusions.py).
    count_sub_fielder_games: Optional[bool] = None
    # Which grade categories count towards the club's stats by default
    # (migration 228) — a list of grade_labels.GRADE_CATEGORIES keys, or null to
    # clear back to the platform default of everything-except-junior. An empty
    # list would hide every stat the club has, so it clears rather than saves.
    stats_grade_categories: Optional[list[str]] = None
    # Match types that do not count towards the senior tally (services/senior_tally.py).
    # An empty list means they all count.
    senior_excluded_formats: Optional[list[str]] = None
    # When the default would leave a player with nothing (a junior who has never
    # played a senior game), show them the grades they did play (migration 229).
    stats_auto_show_played_grades: Optional[bool] = None
    # Fewest COVERED innings/spells before a rate is published on a board.
    # A genuine tri-state on the wire: null clears the club's preference back to
    # the platform default, 0 switches the qualification off. So this is read
    # through model_fields_set, not `is not None` — see patch_settings.
    stats_min_rate_innings: Optional[int] = None
    stats_min_rate_spells: Optional[int] = None
    # Club crest beside the club name in public page headers (migration 226).
    public_header_logo: Optional[bool] = None
    # Show the Competition filter row on public stats pages. Off by default; when
    # on, the "All" pill means the sum of every competition rather than Cricket
    # Australia's lifetime totals (see useGradeFilters on the frontend).
    show_competition_filters: Optional[bool] = None
    # Hide the club's junior programme from its PUBLIC Stats (migration 315):
    # junior-only players and every game in a competition tagged junior. Off by
    # default; club admins still see everything. See services/junior_hiding.py.
    hide_juniors: Optional[bool] = None
    # Count a club's winter and summer seasons of one year as ONE season
    # (migration 331). Off by default: Winter 2026 and Summer 2026/27 stay two.
    amalgamate_seasons: Optional[bool] = None
    # Who may open a committee document the club uploaded (migration 218).
    # True = the uploader, current Office Bearers and the Main Admin only.
    # False = any committee member who can reach the register.
    committee_docs_office_bearer_only: Optional[bool] = None
    # 1-12. The month the club's diary year starts (migration 221).
    diary_start_month: Optional[int] = None
    # BetterSocials post-generator style (palette/font/background choices +
    # saved custom palettes/designs) — persisted per club so the look
    # survives browsers and the Setup Wizard can auto-detect it. See
    # _sanitize_socials_style for the accepted shape.
    socials_style: Optional[dict] = None
    # Password-protected "Draft" page (self-serve — see club_lock.py). A club
    # admin may only turn this ON while the club's own subscription is trial
    # or active (checked below); turning it off is always allowed. Reason is
    # always 'draft' for this self-serve path — 'trial_ended' is Super-Admin-only
    # (see ClubUpdate/patch_club).
    password_protected: Optional[bool] = None
    access_pin: Optional[str] = None


# theme_config validation lives in services/theme_config.py — AFL's own
# settings endpoint validates the same blob, and one allowlist beats two that
# can drift.
_sanitize_theme_config = theme_config_service.sanitize_theme_config


# Top-level keys the socials_style blob may carry (the post generator's Style
# state — see AdminSocialPost.jsx). Values are stored as sent bar the
# allowlist and an overall size cap; the generator is the only consumer, so
# deep validation would just chase its shape around.
_SOCIALS_STYLE_KEYS = {
    "palette", "dark", "font", "bg", "bg_colors", "palettes", "designs",
    # The Match Day Card's own look: background photo, wash, corner, list and logo.
    "lineup_card",
    # The background's own settings, so a background set once is every post's:
    # the club's photo, the veil and texture over it, the crest watermark and
    # the background word, with their strengths.
    "bg_url", "bg_tint", "bg_texture", "bg_logo", "bg_logo_op", "bg_text", "bg_text_op",
    # Each texture's own strength over the background (dots, stripes, grain and
    # the background's diagonal lines).
    "bg_finish",
    # Saved Templates ride the same blob as palettes and designs. Left off this
    # allowlist they were stripped on the way in, so a saved template only ever
    # lived in the one browser that made it and never reached another admin.
    "templates",
    # The club's starred layouts (template ids), listed first in each post
    # type's layout list for every admin of the club.
    "favourite_layouts",
    # What the chips beside each roundup row show: the team's recent form
    # ('form'), its record against that row's opponent ('h2h'), or nothing.
    "round_chips",
    # The Brand panel's Colours overrides (primary, secondary, accent, ink) over
    # the open palette. Per club: kept only in the browser, one club's accent
    # rode over the next club's Club palette.
    "roles",
    # Each layout's own colours, strengths and words (layoutParts.js), keyed by
    # post type. Per club for the same reason as roles: kept only in the browser,
    # one club's picks drew on the next club's posts.
    "parts",
    # The photo look on a built-in layout's own photos (Effects with nothing
    # selected): colour pop, noir, duotone and the like. Per club, as parts.
    "photo_fx",
}
# Raised from 32KB when Saved Templates joined the blob: a Blank Canvas
# template carries its whole block layout, so a club with a few of those runs
# well past what palettes and designs alone ever needed.
_SOCIALS_STYLE_MAX_BYTES = 131_072
# Shed in this order when over the cap — newest-and-largest first.
_SOCIALS_STYLE_SHEDDABLE = ("templates", "designs", "palettes")


def _blob_size(blob: dict) -> int:
    try:
        return len(_json.dumps(blob))
    except (TypeError, ValueError):
        return _SOCIALS_STYLE_MAX_BYTES + 1


def _sanitize_socials_style(raw: dict) -> dict | None:
    clean = {k: v for k, v in raw.items() if k in _SOCIALS_STYLE_KEYS}
    if not clean:
        return None
    # Over the cap, drop the big collections one at a time rather than storing
    # NULL. Returning None here means "wipe the column", which would take the
    # club's saved palettes and designs down with it — a far worse answer than
    # losing the newest saved template.
    for key in _SOCIALS_STYLE_SHEDDABLE:
        if _blob_size(clean) <= _SOCIALS_STYLE_MAX_BYTES:
            break
        clean.pop(key, None)
    if _blob_size(clean) > _SOCIALS_STYLE_MAX_BYTES:
        return None
    return clean


def _sanitize_font_config(raw: dict, existing: Optional[dict]) -> dict:
    """Keep only recognised roles/sources. A 'preset' entry just needs a valid
    key from the curated list. An 'upload' entry keeps the family (+ cache-bust
    version) from whatever the /font/{role} upload endpoint actually stored —
    never trust a client-supplied family string here, since this generic PATCH
    only ever chooses BETWEEN an already-uploaded file and a preset (or clears
    back to the app default); it never sets the uploaded bytes themselves.

    ``weight`` IS client-supplied (it is a plain form choice), validated against
    FONT_WEIGHT_CHOICES. ``metrics`` never is - it is read off the uploaded file
    at upload time and only ever carried forward from what is already stored."""
    existing = existing or {}
    clean: dict = {}
    for role in font_service.FONT_ROLES:
        entry = raw.get(role)
        if not isinstance(entry, dict):
            continue
        weight = font_service.sanitize_weight(entry.get("weight"))
        source = entry.get("source")
        if source == "preset":
            preset = entry.get("preset")
            if preset in font_service.FONT_PRESET_KEYS_BY_ROLE[role]:
                clean[role] = {"source": "preset", "preset": preset}
        elif source == "upload":
            prior = existing.get(role) or {}
            if prior.get("source") == "upload" and prior.get("family"):
                clean[role] = {"source": "upload", "family": prior["family"], "v": prior.get("v")}
                if isinstance(prior.get("metrics"), dict):
                    clean[role]["metrics"] = prior["metrics"]
        elif weight is not None:
            # A weight on its own is a valid choice: keep the app's default
            # font but render it lighter or heavier.
            clean[role] = {"source": "default"}
        if weight is not None and role in clean:
            clean[role]["weight"] = weight
    return clean


@router.get("/settings")
async def get_settings(
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
    # Needed by the grade-category fields below, which read the club's grades.
    db: AsyncSession = Depends(get_db),
):
    return {
        "id": str(club.id),
        "slug": club.slug,
        "name": club.name,
        "short_name": club.short_name,
        # 'association' for a BetterSocials-only workspace (migration 392).
        "workspace_kind": getattr(club, "workspace_kind", None),
        "contact_email": club.contact_email,
        "primary_color": club.primary_color,
        "accent_color": club.accent_color,
        "theme_mode": club.theme_mode,
        "theme_config": club.theme_config or {},
        **font_service.public_font_fields(club),
        "logo_url": club.logo_url,
        # What of the crest and colours given at setup the club still shows
        # (services/starter_brand.still_starter), so Branding can say so.
        "starter_brand": starter_brand_service.still_starter(club),
        "hero_image_url": club.hero_image_url,
        "is_active": club.is_active,
        "playhq_id": club.playhq_id,
        "player_name_format": club.player_name_format or "last_first",
        "dormancy_months": club.dormancy_months if club.dormancy_months is not None else 24,
        "default_team_size": club.default_team_size if club.default_team_size is not None else 11,
        "select_show_age": bool(club.select_show_age),
        "select_show_age_under": player_age.clean_age_limit(club.select_show_age_under),
        "public_show_role": bool(club.public_show_role),
        "public_show_batting": bool(club.public_show_batting),
        "public_show_bowling": bool(club.public_show_bowling),
        "public_show_opening": bool(club.public_show_opening),
        "public_show_gender": bool(club.public_show_gender),
        "include_fill_ins_in_stats": bool(club.include_fill_ins_in_stats),
        "count_sub_fielder_games": bool(club.count_sub_fielder_games),
        # The stored preference (null when the club has never set one) alongside
        # what that actually resolves to, so the settings screen can show the
        # effective selection without re-deriving the fallback itself.
        "stats_grade_categories": club.stats_grade_categories,
        "effective_stats_grade_categories": list(
            await grade_scope.club_default_categories(db, club.id)
        ),
        "available_grade_categories": await grade_scope.org_available_categories(db, club.id),
        "senior_excluded_formats": list(club.senior_excluded_formats or []),
        "available_match_formats": await grade_scope.org_available_formats(db, club.id),
        "stats_auto_show_played_grades": bool(club.stats_auto_show_played_grades),
        "stats_min_rate_innings": club.stats_min_rate_innings,
        "stats_min_rate_spells": club.stats_min_rate_spells,
        "effective_rate_minimums": await stats_display.club_rate_minimums(db, club.id),
        "public_header_logo": bool(club.public_header_logo),
        "show_competition_filters": bool(club.show_competition_filters),
        "hide_juniors": bool(club.hide_juniors),
        "amalgamate_seasons": bool(club.amalgamate_seasons),
        "committee_docs_office_bearer_only": bool(club.committee_docs_office_bearer_only),
        "diary_start_month": club.diary_start_month or 7,
        "socials_style": club.socials_style,
        "subscription_status": club.subscription_status,
        "password_protected": bool(club.password_protected),
        "password_protect_reason": club.password_protect_reason,
        "has_pin": bool(club.access_pin_hash),
    }


@router.patch("/settings")
async def patch_settings(
    data: SettingsPatch,
    current_user: User = Depends(require_cap(MANAGE_SETTINGS)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    if data.name is not None:
        club.name = data.name.strip()
    if data.contact_email is not None:
        club.contact_email = data.contact_email.strip() or None
    if data.primary_color is not None:
        club.primary_color = data.primary_color.strip()
    if data.accent_color is not None:
        club.accent_color = data.accent_color.strip()
    if data.theme_mode is not None and data.theme_mode in ("light", "dark", "auto"):
        club.theme_mode = data.theme_mode
    if data.theme_config is not None:
        clean = _sanitize_theme_config(data.theme_config)
        club.theme_config = clean or None
        # Keep the legacy accent_color column in sync for consumers that
        # still read it directly (share cards, public club payloads).
        if clean.get("accent"):
            club.accent_color = clean["accent"]
    if data.font_config is not None:
        club.font_config = _sanitize_font_config(data.font_config, club.font_config) or None
    if data.player_name_format is not None and data.player_name_format in ("last_first", "first_last", "first_initial_last", "last_first_initial"):
        club.player_name_format = data.player_name_format
    if data.dormancy_months is not None:
        # Clamp to a sane range: 1 month .. 50 years.
        club.dormancy_months = max(1, min(600, int(data.dormancy_months)))
    if data.default_team_size is not None and valid_side_size(int(data.default_team_size)):
        club.default_team_size = int(data.default_team_size)
    if data.select_show_age is not None:
        club.select_show_age = bool(data.select_show_age)
    # Presence is the intent here, not a value: "every player" is a null, and
    # `is not None` would make it unsettable once a club had picked an age.
    # clean_age_limit also turns a junk or out-of-range number into that same
    # every-player null rather than saving a rule nobody could satisfy.
    if "select_show_age_under" in data.model_fields_set:
        club.select_show_age_under = player_age.clean_age_limit(data.select_show_age_under)
    # Public player-attribute visibility toggles.
    if data.public_show_role is not None:
        club.public_show_role = bool(data.public_show_role)
    if data.public_show_batting is not None:
        club.public_show_batting = bool(data.public_show_batting)
    if data.public_show_bowling is not None:
        club.public_show_bowling = bool(data.public_show_bowling)
    if data.public_show_opening is not None:
        club.public_show_opening = bool(data.public_show_opening)
    if data.public_show_gender is not None:
        club.public_show_gender = bool(data.public_show_gender)
    if data.include_fill_ins_in_stats is not None:
        club.include_fill_ins_in_stats = bool(data.include_fill_ins_in_stats)
    sub_players: list = []
    if data.count_sub_fielder_games is not None and bool(data.count_sub_fielder_games) != bool(club.count_sub_fielder_games):
        # The fielding view reads the setting live; the appearance flags are written again here so
        # every games-played count follows in the same commit.
        from app.services import game_exclusions as _gx
        club.count_sub_fielder_games = bool(data.count_sub_fielder_games)
        await db.flush()
        await _gx.apply_sub_fielder_setting(db, club.id)
        sub_players = await _gx.sub_fielder_players(db, club.id)
    if data.stats_grade_categories is not None:
        picked = grade_scope.normalise_categories(data.stats_grade_categories)
        # A selection that survives normalisation to nothing — an empty list, or
        # nothing but junk keys — is stored as NULL rather than saved. Honouring
        # it would leave the club looking at empty stats with no obvious way back.
        club.stats_grade_categories = list(picked) if picked else None
    tally_changed = False
    if data.senior_excluded_formats is not None:
        try:
            left_out = senior_tally.clean_formats(data.senior_excluded_formats)
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))
        tally_changed = (left_out or []) != list(club.senior_excluded_formats or [])
        club.senior_excluded_formats = left_out
    if data.stats_auto_show_played_grades is not None:
        club.stats_auto_show_played_grades = bool(data.stats_auto_show_played_grades)
    # Present-but-null means "back to the platform default", which `is not None`
    # could never express — the same tri-state select_show_age_under needs.
    for _field in ("stats_min_rate_innings", "stats_min_rate_spells"):
        if _field in data.model_fields_set:
            setattr(club, _field, stats_display.clean_minimum(getattr(data, _field)))
    if data.public_header_logo is not None:
        club.public_header_logo = bool(data.public_header_logo)
    if data.show_competition_filters is not None:
        club.show_competition_filters = bool(data.show_competition_filters)
    if data.hide_juniors is not None:
        club.hide_juniors = bool(data.hide_juniors)
        # The cached answer is per club and would otherwise serve the old
        # switch for up to its TTL.
        junior_hiding.forget(club.id)
    if data.amalgamate_seasons is not None:
        club.amalgamate_seasons = bool(data.amalgamate_seasons)
    if data.committee_docs_office_bearer_only is not None:
        club.committee_docs_office_bearer_only = bool(data.committee_docs_office_bearer_only)
    if data.diary_start_month is not None:
        if not 1 <= data.diary_start_month <= 12:
            raise HTTPException(status_code=422, detail="Diary start month must be 1-12")
        club.diary_start_month = data.diary_start_month
    if data.socials_style is not None:
        club.socials_style = _sanitize_socials_style(data.socials_style)

    if data.access_pin is not None:
        pin = data.access_pin.strip()
        if not re.fullmatch(r"\d{4}", pin):
            raise HTTPException(status_code=422, detail="PIN must be exactly 4 digits")
        club.access_pin_hash = club_lock.hash_pin(pin)

    if data.password_protected is not None:
        if data.password_protected:
            if club.subscription_status not in (STATUS_TRIAL, STATUS_ACTIVE):
                raise HTTPException(
                    status_code=403,
                    detail="Password protection is only available while your club is on a trial or an active subscription.",
                )
            if not club.access_pin_hash:
                raise HTTPException(status_code=422, detail="Set a 4-digit PIN first")
            if not club.password_protected:
                club.password_protected_at = _datetime.now(_timezone.utc)
                club.password_protected_by = current_user.id
            club.password_protected = True
            club.password_protect_reason = "draft"
        else:
            club.password_protected = False
            club.password_protect_reason = None

    # Record which fields the admin touched. Don't dump full new values into
    # the audit row — colour codes / names will already be visible in the
    # settings UI and audit-only fields can pile up quickly. A list of
    # changed-field names is enough to answer "who changed the club name
    # last Tuesday?".
    changed = [
        k for k, v in data.dict(exclude_unset=True).items() if v is not None
    ]
    from app.services.audit_log import log_activity
    await log_activity(
        db, org_id=club.id, user_id=current_user.id,
        action="patch_settings", target_type="org", target_id=str(club.id),
        details={"changed_fields": changed},
    )

    club_id = str(club.id)
    await db.commit()
    if tally_changed:
        public_cache.schedule(club_id, "senior_tally", reset=True)
    if sub_players:
        from app.routers.manual_entries import _recompute_milestones
        await _recompute_milestones(db, club.id, sub_players)
        public_cache.schedule(club.id, "exclusion")
    return {"status": "updated"}


# ---------------------------------------------------------------------------
# Club logo (white-labelling)
# ---------------------------------------------------------------------------

LOGO_ALLOWED_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
# 8 MB: the admin app crops every pick through ImageEditorModal before
# uploading, but its lossless-PNG export of a detailed photo at the 1600px
# default can clear 2 MB — the old cap 400'd exactly those.
LOGO_MAX_BYTES = 8 * 1024 * 1024

_IMAGE_MIME = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".gif": "image/gif",
}


def _remove_uploaded_logo(logo_url: Optional[str]) -> None:
    """Delete a previously uploaded logo file. No-op for external URLs."""
    if not logo_url or not logo_url.startswith("/uploads/logos/"):
        return
    p = Path("/app") / logo_url.lstrip("/")
    p.unlink(missing_ok=True)


@router.post("/logo")
async def upload_logo(
    file: UploadFile = File(...),
    current_user: User = Depends(require_cap(MANAGE_SETTINGS)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    ext = Path(file.filename or "").suffix.lower()
    if ext not in LOGO_ALLOWED_EXTS:
        raise HTTPException(400, "Image files only (jpg, png, webp, gif)")
    data = await file.read()
    if not data:
        raise HTTPException(400, "Empty file")
    if len(data) > LOGO_MAX_BYTES:
        raise HTTPException(400, "Logo must be 8 MB or smaller")

    _remove_uploaded_logo(club.logo_url)  # clean up any legacy on-disk file
    club.logo_data = data
    club.logo_mime = _IMAGE_MIME.get(ext, "image/png")
    club.logo_url = f"/api/images/organisations/{club.id}/logo?v={uuid.uuid4().hex[:8]}"
    await db.commit()
    return {"logo_url": club.logo_url}


@router.delete("/logo")
async def delete_logo(
    current_user: User = Depends(require_cap(MANAGE_SETTINGS)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    _remove_uploaded_logo(club.logo_url)
    club.logo_data = None
    club.logo_mime = None
    club.logo_url = None
    await db.commit()
    return {"status": "cleared"}


# ---------------------------------------------------------------------------
# Public-site typography (custom font upload)
# ---------------------------------------------------------------------------

_FONT_NAME_RE = re.compile(r"[^A-Za-z0-9 \-_.]+")


def _clean_font_family(raw: str, fallback: str) -> str:
    name = _FONT_NAME_RE.sub("", (raw or "").strip())
    name = re.sub(r"\s+", " ", name).strip()
    return (name or fallback)[:60]


@router.post("/font/{role}")
async def upload_font(
    role: str,
    file: UploadFile = File(...),
    family: Optional[str] = Form(None),
    current_user: User = Depends(require_cap(MANAGE_SETTINGS)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Upload a club's own font file for one typography role (display heading,
    body text, or mono numbers/stats) — e.g. a licensed Clash Display .woff2
    to match the club's own website. See app/services/fonts.py for the
    accepted formats."""
    if role not in font_service.FONT_ROLES:
        raise HTTPException(404, "Unknown font role")
    ext = Path(file.filename or "").suffix.lower()
    if ext not in font_service.FONT_ALLOWED_EXTS:
        raise HTTPException(400, "Font files only (woff2, woff, ttf, otf)")
    data = await file.read()
    if not data:
        raise HTTPException(400, "Empty file")
    if len(data) > font_service.FONT_MAX_BYTES:
        raise HTTPException(400, "Font file must be 6 MB or smaller")

    fallback_name = Path(file.filename or "Custom Font").stem
    clean_family = _clean_font_family(family, fallback_name)
    version = uuid.uuid4().hex[:8]

    setattr(club, f"font_{role}_data", data)
    setattr(club, f"font_{role}_mime", font_service.mime_for_ext(ext))

    cfg = dict(club.font_config or {})
    prior_weight = font_service.sanitize_weight((cfg.get(role) or {}).get("weight"))
    # What weights the file actually holds, so the frontend can stop the browser
    # faking a bold on a single-weight face (see services/fonts.describe_font).
    metrics = font_service.describe_font(data, ext)
    entry = {
        "source": "upload",
        "family": clean_family,
        "v": version,
        "metrics": metrics,
    }
    if prior_weight is not None:
        entry["weight"] = prior_weight
    cfg[role] = entry
    club.font_config = cfg
    await db.commit()
    return font_service.public_font_fields(club)


@router.delete("/font/{role}")
async def delete_font(
    role: str,
    current_user: User = Depends(require_cap(MANAGE_SETTINGS)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    if role not in font_service.FONT_ROLES:
        raise HTTPException(404, "Unknown font role")
    setattr(club, f"font_{role}_data", None)
    setattr(club, f"font_{role}_mime", None)
    cfg = dict(club.font_config or {})
    cfg.pop(role, None)
    club.font_config = cfg or None
    await db.commit()
    return {"status": "cleared", "font_config": club.font_config}


# ---------------------------------------------------------------------------
# Player photo upload
# ---------------------------------------------------------------------------

PHOTO_ALLOWED_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
PHOTO_MAX_BYTES = 8 * 1024 * 1024  # editor output (see LOGO_MAX_BYTES note)


def _remove_player_photo(photo_url: Optional[str]) -> None:
    if not photo_url or not photo_url.startswith("/uploads/players/"):
        return
    p = Path("/app") / photo_url.lstrip("/")
    p.unlink(missing_ok=True)


# The three photographs a player can have, and the columns each lands in. A
# headshot reads at 44px on a roster row; the hero photo fills the big slot on a
# card, a share card and a match-day post; the action shot (migration 375) is the
# player mid-shot, for the same big slot when the club picks it. Cropping one into
# another's slot is what asked for the split (migration 274) — one set of
# handlers, keyed on which.
_PLAYER_PHOTO_KINDS = {
    "photo": ("photo_data", "photo_mime", "photo_url", "photo"),
    "hero": ("hero_photo_data", "hero_photo_mime", "hero_photo_url", "hero-photo"),
    "action": ("action_photo_data", "action_photo_mime", "action_photo_url", "action-photo"),
}


def _forget_cards(player: Player) -> None:
    """The collectable cards keep a snapshot of the club's players for a few minutes, photos included. A new photo has to
    show on the card now, not after that runs out, so the snapshot is dropped."""
    from app.services import player_cards
    player_cards.forget(player.organisation_id)


async def _player_for_photo(db: AsyncSession, player_id: str, club: Organisation) -> Player:
    import uuid as _uuid
    try:
        pid = _uuid.UUID(player_id)
    except (ValueError, AttributeError, TypeError):
        raise HTTPException(404, "Player not found")
    player = await db.get(Player, pid)
    if not player or str(player.organisation_id) != str(club.id):
        raise HTTPException(404, "Player not found")
    return player


async def _store_player_photo(db, player: Player, file: UploadFile, kind: str) -> dict:
    import uuid as _uuid
    data_col, mime_col, url_col, route = _PLAYER_PHOTO_KINDS[kind]
    # A player who asked to be removed gets no photograph (migration 316).
    if player_privacy.is_privacy_hidden(player):
        raise HTTPException(409, player_privacy.HOLD_MESSAGE)
    ext = Path(file.filename or "").suffix.lower()
    if ext not in PHOTO_ALLOWED_EXTS:
        raise HTTPException(400, "Image files only (jpg, png, webp, gif)")
    data = await file.read()
    if not data:
        raise HTTPException(400, "Empty file")
    if len(data) > PHOTO_MAX_BYTES:
        raise HTTPException(400, "Photo must be 8 MB or smaller")

    # Only the headshot ever had an on-disk form to clean up; the other two
    # have been in-table since the day they existed.
    if kind == "photo":
        _remove_player_photo(player.photo_url)
    url = f"/api/images/players/{player.id}/{route}?v={_uuid.uuid4().hex[:8]}"
    setattr(player, data_col, data)
    setattr(player, mime_col, _IMAGE_MIME.get(ext, "image/png"))
    setattr(player, url_col, url)
    await db.commit()
    _forget_cards(player)
    return {url_col: url}


async def _clear_player_photo(db, player: Player, kind: str) -> dict:
    data_col, mime_col, url_col, _ = _PLAYER_PHOTO_KINDS[kind]
    if kind == "photo":
        _remove_player_photo(player.photo_url)
    setattr(player, data_col, None)
    setattr(player, mime_col, None)
    setattr(player, url_col, None)
    await db.commit()
    _forget_cards(player)
    return {"status": "cleared"}


@router.post("/players/{player_id}/photo", dependencies=[Depends(require_cap(MANAGE_PLAYERS))])
async def upload_player_photo(
    player_id: str,
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    player = await _player_for_photo(db, player_id, club)
    return await _store_player_photo(db, player, file, "photo")


@router.delete("/players/{player_id}/photo", dependencies=[Depends(require_cap(MANAGE_PLAYERS))])
async def delete_player_photo(
    player_id: str,
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    player = await _player_for_photo(db, player_id, club)
    return await _clear_player_photo(db, player, "photo")


@router.post("/players/{player_id}/hero-photo", dependencies=[Depends(require_cap(MANAGE_PLAYERS))])
async def upload_player_hero_photo(
    player_id: str,
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    player = await _player_for_photo(db, player_id, club)
    return await _store_player_photo(db, player, file, "hero")


@router.delete("/players/{player_id}/hero-photo", dependencies=[Depends(require_cap(MANAGE_PLAYERS))])
async def delete_player_hero_photo(
    player_id: str,
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    player = await _player_for_photo(db, player_id, club)
    return await _clear_player_photo(db, player, "hero")


@router.post("/players/{player_id}/action-photo", dependencies=[Depends(require_cap(MANAGE_PLAYERS))])
async def upload_player_action_photo(
    player_id: str,
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    player = await _player_for_photo(db, player_id, club)
    return await _store_player_photo(db, player, file, "action")


@router.delete("/players/{player_id}/action-photo", dependencies=[Depends(require_cap(MANAGE_PLAYERS))])
async def delete_player_action_photo(
    player_id: str,
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    player = await _player_for_photo(db, player_id, club)
    return await _clear_player_photo(db, player, "action")


# ---------------------------------------------------------------------------
# Manual partnership records
# ---------------------------------------------------------------------------

class ManualPartnershipCreate(BaseModel):
    batter1_id: Optional[str] = None
    batter1_name: str
    batter2_id: Optional[str] = None
    batter2_name: str
    grade_name: str
    season_year: int
    wicket_number: int
    runs: int
    is_not_out: bool = False
    notes: Optional[str] = None
    # The match the stand was made in: a play.cricket.com.au link or match ID, or a game id. Optional.
    match: Optional[str] = None


async def _partnership_match(db: AsyncSession, club: Organisation, ref: Optional[str]) -> Optional[uuid.UUID]:
    """The game id a typed partnership record links to, from what the admin pasted (None for blank).

    Only one of this club's matches (synced, either side, or one it typed in), so a record can never
    open another club's scorecard. Raises 422 with a reason a club can act on."""
    if not (ref or "").strip():
        return None
    from app.services.social_match_lookup import parse_reference
    from app.services.club_grades import club_game_sql
    parsed = parse_reference(ref)
    if not parsed or not parsed.get("match_id"):
        if parsed and parsed.get("playhq_code"):
            raise HTTPException(status_code=422, detail=(
                "That's a playhq.com link, which uses a different match ID. Find the same match on "
                "play.cricket.com.au and paste that link instead."))
        raise HTTPException(status_code=422, detail="Paste a match link from play.cricket.com.au, or its match ID.")
    found = (await db.execute(_text(f"""
        SELECT g.id FROM v_effective_games g
         WHERE g.id = CAST(:g AS UUID) AND {club_game_sql('g', 'org')}"""),
        {"g": parsed["match_id"], "org": str(club.id)})).scalar()
    if found is None:
        raise HTTPException(status_code=422, detail=(
            "That match is not one of this club's, or it has not synced yet. Check the link is for a game "
            "your club played."))
    return found


@router.get("/partnership-records")
async def list_partnership_records(
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(ManualPartnershipRecord)
        .where(ManualPartnershipRecord.org_id == club.id)
        .order_by(ManualPartnershipRecord.runs.desc())
    )
    records = result.scalars().all()
    return [
        {
            "id": r.id,
            "batter1_id": str(r.batter1_id) if r.batter1_id else None,
            "batter1_name": r.batter1_name,
            "batter2_id": str(r.batter2_id) if r.batter2_id else None,
            "batter2_name": r.batter2_name,
            "grade_name": r.grade_name,
            "season_year": r.season_year,
            "wicket_number": r.wicket_number,
            "runs": r.runs,
            "is_not_out": r.is_not_out,
            "notes": r.notes,
            "linked_game_id": str(r.linked_game_id) if r.linked_game_id else None,
        }
        for r in records
    ]


@router.post("/partnership-records", status_code=201, dependencies=[Depends(require_cap(MANAGE_AWARDS))])
async def create_partnership_record(
    data: ManualPartnershipCreate,
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    record = ManualPartnershipRecord(
        org_id=club.id,
        batter1_id=uuid.UUID(data.batter1_id) if data.batter1_id else None,
        batter1_name=data.batter1_name.strip(),
        batter2_id=uuid.UUID(data.batter2_id) if data.batter2_id else None,
        batter2_name=data.batter2_name.strip(),
        grade_name=data.grade_name.strip(),
        season_year=data.season_year,
        wicket_number=data.wicket_number,
        runs=data.runs,
        is_not_out=data.is_not_out,
        notes=data.notes,
        linked_game_id=await _partnership_match(db, club, data.match),
    )
    db.add(record)
    await db.commit()
    await db.refresh(record)
    return {"id": record.id, "status": "created"}


@router.delete("/partnership-records/{record_id}", status_code=204, dependencies=[Depends(require_cap(MANAGE_AWARDS))])
async def delete_partnership_record(
    record_id: int,
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(ManualPartnershipRecord).where(
            ManualPartnershipRecord.id == record_id,
            ManualPartnershipRecord.org_id == club.id,
        )
    )
    record = result.scalar_one_or_none()
    if not record:
        raise HTTPException(status_code=404, detail="Record not found")
    await db.delete(record)
    await db.commit()


class ManualPartnershipPatch(BaseModel):
    batter1_id: Optional[str] = None
    batter1_name: Optional[str] = None
    batter2_id: Optional[str] = None
    batter2_name: Optional[str] = None
    grade_name: Optional[str] = None
    season_year: Optional[int] = None
    wicket_number: Optional[int] = None
    runs: Optional[int] = None
    is_not_out: Optional[bool] = None
    notes: Optional[str] = None
    # Sent: link to that match (a link or ID); sent blank or null: take the link off; absent: leave it.
    match: Optional[str] = None


@router.patch("/partnership-records/{record_id}", dependencies=[Depends(require_cap(MANAGE_AWARDS))])
async def patch_partnership_record(
    record_id: int,
    data: ManualPartnershipPatch,
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(ManualPartnershipRecord).where(
            ManualPartnershipRecord.id == record_id,
            ManualPartnershipRecord.org_id == club.id,
        )
    )
    record = result.scalar_one_or_none()
    if not record:
        raise HTTPException(status_code=404, detail="Record not found")
    fields = data.model_fields_set
    if 'batter1_id' in fields:
        record.batter1_id = uuid.UUID(data.batter1_id) if data.batter1_id else None
    if 'batter1_name' in fields and data.batter1_name is not None:
        record.batter1_name = data.batter1_name.strip()
    if 'batter2_id' in fields:
        record.batter2_id = uuid.UUID(data.batter2_id) if data.batter2_id else None
    if 'batter2_name' in fields and data.batter2_name is not None:
        record.batter2_name = data.batter2_name.strip()
    if 'grade_name' in fields and data.grade_name is not None:
        record.grade_name = data.grade_name.strip()
    if 'season_year' in fields and data.season_year is not None:
        record.season_year = data.season_year
    if 'wicket_number' in fields and data.wicket_number is not None:
        record.wicket_number = data.wicket_number
    if 'runs' in fields and data.runs is not None:
        record.runs = data.runs
    if 'is_not_out' in fields:
        record.is_not_out = data.is_not_out
    if 'notes' in fields:
        record.notes = data.notes
    if 'match' in fields:
        record.linked_game_id = await _partnership_match(db, club, data.match)
    await db.commit()
    return {"status": "updated"}


# ---------------------------------------------------------------------------
# Partnership records — template & bulk import
# ---------------------------------------------------------------------------

_PARTNERSHIP_TEMPLATE_ROWS = [
    ("Matthew Edwards", "Pratik Bhave", "147", "3", "2024", "No", "1st XI"),
    ("Jack Barendse", "Chris Cooper", "98", "1", "2023", "Yes", "2nd XI"),
]

ORDINAL_MAP = {
    "1st": 1, "2nd": 2, "3rd": 3, "4th": 4, "5th": 5,
    "6th": 6, "7th": 7, "8th": 8, "9th": 9, "10th": 10,
}


def _normalise_name(name: str) -> str:
    """'Last, First' → 'first last'. Splits on a bare comma (not the literal ", "
    substring) and strips each side before rejoining, so a stray space before the
    comma ("Smith , John") doesn't leave a trailing space baked into the key that
    silently fails to match a correctly-typed "Smith, John"."""
    name = name.strip()
    if "," in name:
        parts = name.split(",", 1)
        name = f"{parts[1].strip()} {parts[0].strip()}".strip()
    return re.sub(r"\s+", " ", name).strip().lower()


def _parse_xlsx_partnerships(content: bytes) -> list[dict]:
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    ws = wb.active
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        return []
    headers = [str(h).strip().lower().replace(" ", "_") if h else "" for h in rows[0]]
    result = []
    for row in rows[1:]:
        if not any(row):
            continue
        d = {headers[i]: (str(v).strip() if v is not None else "") for i, v in enumerate(row) if i < len(headers)}
        result.append(d)
    return result


def _parse_csv_partnerships(content: bytes) -> list[dict]:
    try:
        text_content = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text_content = content.decode("latin-1")
    reader = csv.DictReader(io.StringIO(text_content))
    return [
        {k.strip().lower().replace(" ", "_"): (v.strip() if v else "")
         for k, v in row.items()}
        for row in reader
        if any(row.values())
    ]


@router.get("/partnership-records/template")
async def download_partnership_template(
    current_user: User = Depends(get_current_user),
):
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Batter 1", "Batter 2", "Runs", "Wicket", "Season", "Not Out", "Grade"])
    writer.writerows(_PARTNERSHIP_TEMPLATE_ROWS)
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=partnership_records_template.csv"},
    )


@router.post("/partnership-records/import", dependencies=[Depends(require_cap(MANAGE_AWARDS))])
async def import_partnership_records(
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    try:
        return await _do_import_partnership_records(file, club, db)
    except HTTPException:
        raise
    except Exception as exc:
        _logging.getLogger(__name__).error("Partnership import failed: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail=f"Import failed: {exc}")


async def _do_import_partnership_records(file, club, db):
    content = await file.read()
    filename = (file.filename or "").lower()

    if filename.endswith(".xlsx") or filename.endswith(".xls"):
        rows = _parse_xlsx_partnerships(content)
    else:
        rows = _parse_csv_partnerships(content)

    if not rows:
        raise HTTPException(status_code=400, detail="No data found in file")

    # Build name→id map for this org
    players_result = await db.execute(
        _text("SELECT id, name FROM players WHERE organisation_id = :org_id"),
        {"org_id": str(club.id)},
    )
    player_map: dict[str, str] = {
        _normalise_name(row["name"]): str(row["id"])
        for row in players_result.mappings().all()
    }

    created_records = []
    duplicate_records = []  # already existed (synced or manual) — not imported
    skipped = 0
    errors = []

    for i, row in enumerate(rows, 2):
        b1_name = (row.get("batter_1") or row.get("batter1") or "").strip()
        b2_name = (row.get("batter_2") or row.get("batter2") or "").strip()
        runs_raw = row.get("runs", "").strip()
        wicket_raw = row.get("wicket", "").strip()
        season_raw = row.get("season", "").strip()
        not_out_raw = (row.get("not_out") or row.get("not_out_(y/n)") or "").strip().lower()
        grade = row.get("grade", "").strip()

        if not b1_name or not b2_name or not runs_raw or not grade or not season_raw:
            skipped += 1
            continue

        try:
            runs = int(float(runs_raw))
            season_year = int(float(season_raw))
        except ValueError:
            errors.append(f"Row {i}: invalid runs or season value")
            skipped += 1
            continue

        # Accept ordinal strings ("1st", "3rd") or plain integers for wicket
        wicket_number = ORDINAL_MAP.get(wicket_raw.lower())
        if wicket_number is None:
            try:
                wicket_number = int(float(wicket_raw)) if wicket_raw else 0
            except ValueError:
                wicket_number = 0
        if wicket_number < 1 or wicket_number > 10:
            errors.append(f"Row {i}: wicket must be 1–10 (got '{wicket_raw}')")
            skipped += 1
            continue

        is_not_out = not_out_raw in ("yes", "y", "true", "1")

        b1_id = player_map.get(_normalise_name(b1_name))
        b2_id = player_map.get(_normalise_name(b2_name))

        # Skip rows that already exist — so re-running an import (or importing a
        # stand that sync already holds) can't pile up duplicates on the records
        # page. Two sources to check:
        existing_reason = None

        # 1) A synced scorecard partnership for the same stand. Match the season on
        #    the Season's START year (manual records store the start year, e.g. 2016
        #    for 2016/17, while the game can be played in either calendar year of a
        #    summer season — matching EXTRACT(YEAR FROM played_at) missed those).
        #    Only checkable when both batters resolved to ids.
        if b1_id and b2_id:
            syn_res = await db.execute(_text("""
                SELECT 1
                FROM v_effective_partnerships pt
                JOIN games   g  ON g.id  = pt.game_id
                JOIN grades  gr ON gr.id = g.grade_id
                JOIN seasons s  ON s.id  = gr.season_id
                WHERE s.organisation_id = :org_id
                  AND pt.is_club_innings IS NOT FALSE
                  AND pt.runs = :runs
                  AND pt.wicket_number = :wicket
                  AND (
                    (pt.batter1_id = CAST(:b1_id AS uuid) AND pt.batter2_id = CAST(:b2_id AS uuid)) OR
                    (pt.batter1_id = CAST(:b2_id AS uuid) AND pt.batter2_id = CAST(:b1_id AS uuid))
                  )
                  AND lower(btrim(:grade)) IN (
                    lower(btrim(gr.name)),
                    lower(btrim(COALESCE(gr.display_name_override, gr.name)))
                  )
                  AND :season_year = COALESCE(
                    s.year, NULLIF(substring(s.name from '([0-9]{4})'), '')::int
                  )
                LIMIT 1
            """), {
                "org_id": str(club.id), "runs": runs, "wicket": wicket_number,
                "season_year": season_year, "grade": grade,
                "b1_id": b1_id, "b2_id": b2_id,
            })
            if syn_res.first() is not None:
                existing_reason = "synced"

        # 2) A previously-imported manual record for the same stand (unordered name
        #    pair). Names are always present, so this catches re-uploading a file.
        if existing_reason is None:
            man_res = await db.execute(_text("""
                SELECT 1 FROM manual_partnership_records m
                WHERE m.org_id = :org_id
                  AND m.runs = :runs
                  AND m.wicket_number = :wicket
                  AND m.season_year = :season_year
                  AND lower(btrim(m.grade_name)) = lower(btrim(:grade))
                  AND (
                    (lower(btrim(m.batter1_name)) = lower(btrim(:b1_name)) AND lower(btrim(m.batter2_name)) = lower(btrim(:b2_name))) OR
                    (lower(btrim(m.batter1_name)) = lower(btrim(:b2_name)) AND lower(btrim(m.batter2_name)) = lower(btrim(:b1_name)))
                  )
                LIMIT 1
            """), {
                "org_id": str(club.id), "runs": runs, "wicket": wicket_number,
                "season_year": season_year, "grade": grade,
                "b1_name": b1_name, "b2_name": b2_name,
            })
            if man_res.first() is not None:
                existing_reason = "manual"

        if existing_reason:
            duplicate_records.append({
                "batter1_name": b1_name,
                "batter2_name": b2_name,
                "runs": runs,
                "wicket_number": wicket_number,
                "season_year": season_year,
                "grade_name": grade,
                "reason": existing_reason,
            })
            continue

        record = ManualPartnershipRecord(
            org_id=club.id,
            batter1_id=uuid.UUID(b1_id) if b1_id else None,
            batter1_name=b1_name,
            batter2_id=uuid.UUID(b2_id) if b2_id else None,
            batter2_name=b2_name,
            grade_name=grade,
            season_year=season_year,
            wicket_number=wicket_number,
            runs=runs,
            is_not_out=is_not_out,
        )
        db.add(record)
        await db.flush()

        created_records.append({
            "id": record.id,
            "batter1_name": b1_name,
            "batter1_id": b1_id,
            "batter1_unmatched": b1_id is None,
            "batter2_name": b2_name,
            "batter2_id": b2_id,
            "batter2_unmatched": b2_id is None,
            "runs": runs,
            "wicket_number": wicket_number,
            "season_year": season_year,
            "grade_name": grade,
            "is_not_out": is_not_out,
        })

    await db.commit()

    return {
        "created": len(created_records),
        "skipped": skipped,
        "skipped_duplicates": len(duplicate_records),
        "duplicates": duplicate_records,
        "errors": errors,
        "records": created_records,
    }


class PartnershipGradeRename(BaseModel):
    old_name: str
    new_name: str


@router.post("/partnership-records/rename-grade", dependencies=[Depends(require_cap(MANAGE_AWARDS))])
async def rename_partnership_grade(
    data: PartnershipGradeRename,
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        _text("""
            UPDATE manual_partnership_records
            SET grade_name = :new_name
            WHERE org_id = :org_id AND grade_name = :old_name
        """),
        {"new_name": data.new_name.strip(), "org_id": str(club.id), "old_name": data.old_name},
    )
    await db.commit()
    return {"updated": result.rowcount}


# ---------------------------------------------------------------------------
# Super admin — club management
# ---------------------------------------------------------------------------

class ClubCreate(BaseModel):
    org_id: str
    name: str
    slug: str
    short_name: Optional[str] = None
    contact_email: Optional[str] = None
    primary_color: str = "#16c784"
    accent_color: str = "#243352"
    # ─── Primary Club Admin (mandatory) ──────────────────────────────────────
    # A club with no admin account is a club nobody can log into, and it also
    # leaves the trial-engagement score and the setup wizard with nobody to
    # attribute anything to. No password field: the admin sets their own via
    # the emailed invite link, exactly as the "Invite admin" flow already
    # works (see create_club and routers/auth.py::accept_invite).
    admin_first_name: str = ""
    admin_last_name: str = ""
    admin_display_name: str = ""
    admin_username: str = ""
    admin_email: str = ""
    # Optional here, unlike self-serve registration — a super admin creating a
    # club on someone's behalf often doesn't have their mobile yet. Format-
    # checked when given.
    admin_mobile_number: str = ""


@router.get("/super/overview")
async def super_overview(
    _: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    """Platform-wide fleet snapshot for the Better staff dashboard.

    Fleet KPIs (clubs / active / users / players / games + tier, status and
    module-adoption breakdowns) plus a per-club rollup (data volume, members,
    last sync, last admin login) so staff can see, at a glance, which clubs are
    healthy and which are stale. Read-only.
    """
    from types import SimpleNamespace
    try:
        # Select ONLY the columns we need (raw), NOT select(Organisation): the
        # ORM load demands every model column, so any column the live DB hasn't
        # had added yet (migration drift) would 500 the whole endpoint. The
        # grouped per-table aggregates below replace the old per-club correlated
        # subqueries that tripped a statement timeout at fleet scale.
        org_rows = (await db.execute(_text(
            "SELECT id::text AS id, name, slug, subscription_status, is_active, "
            "module_overrides, created_at FROM organisations "
            # An association socials workspace is not a club (migration 392).
            "WHERE workspace_kind IS NULL ORDER BY name"
        ))).mappings().all()

        players_by = {r["org"]: r["n"] for r in (await db.execute(_text(
            "SELECT organisation_id::text AS org, COUNT(*) AS n FROM players GROUP BY organisation_id"
        ))).mappings().all()}
        # games have no organisation_id — they hang off a grade, which hangs off
        # a season, which is org-scoped.
        games_by = {r["org"]: r["n"] for r in (await db.execute(_text(
            "SELECT s.organisation_id::text AS org, COUNT(*) AS n "
            "FROM games g JOIN grades gr ON gr.id = g.grade_id "
            "JOIN seasons s ON s.id = gr.season_id GROUP BY s.organisation_id"
        ))).mappings().all()}
        sync_by = {r["org"]: r["t"] for r in (await db.execute(_text(
            "SELECT organisation_id::text AS org, MAX(synced_at) AS t FROM seasons GROUP BY organisation_id"
        ))).mappings().all()}
        member_rows = (await db.execute(_text(
            "SELECT cm.club_id::text AS org, COUNT(*) AS n, MAX(u.last_login_at) AS last_login "
            "FROM club_memberships cm JOIN users u ON u.id = cm.user_id GROUP BY cm.club_id"
        ))).mappings().all()
        members_by = {r["org"]: r["n"] for r in member_rows}
        login_by = {r["org"]: r["last_login"] for r in member_rows}

        clubs = []
        by_status: dict[str, int] = {}
        module_adoption: dict[str, int] = {}
        active_clubs = total_players = total_games = 0
        for r in org_rows:
            oid = r["id"]
            status_ = r["subscription_status"] or "active"
            by_status[status_] = by_status.get(status_, 0) + 1
            # Reuse the entitlement helper on a lightweight stand-in (raw values),
            # so we don't need a full ORM object.
            mods = sorted(org_entitled_modules(SimpleNamespace(
                subscription_status=status_, module_overrides=r["module_overrides"] or [],
            )))
            for m in mods:
                module_adoption[m] = module_adoption.get(m, 0) + 1
            p = players_by.get(oid, 0) or 0
            g = games_by.get(oid, 0) or 0
            total_players += p
            total_games += g
            if r["is_active"]:
                active_clubs += 1
            ls = sync_by.get(oid)
            ll = login_by.get(oid)
            clubs.append({
                "id": oid,
                "name": r["name"],
                "slug": r["slug"],
                "subscription_status": status_,
                "is_active": r["is_active"],
                "modules": mods,
                "players": p,
                "games": g,
                "members": members_by.get(oid, 0) or 0,
                "last_sync": ls.isoformat() if ls else None,
                "last_login": ll.isoformat() if ll else None,
                "created_at": r["created_at"].isoformat() if r["created_at"] else None,
            })

        total_users = (await db.execute(select(func.count()).select_from(User))).scalar() or 0
        super_admins = (await db.execute(
            select(func.count()).select_from(ClubMembership).where(ClubMembership.role == "super_admin")
        )).scalar() or 0

        return {
            "totals": {
                "clubs": len(clubs),
                "active_clubs": active_clubs,
                "users": total_users,
                "super_admins": super_admins,
                "players": total_players,
                "games": total_games,
                "by_status": by_status,
                "module_adoption": module_adoption,
            },
            "clubs": clubs,
        }
    except HTTPException:
        raise
    except Exception as e:  # surface the real cause to the (super-admin-only) UI
        _logging.getLogger(__name__).exception("super_overview failed")
        raise HTTPException(status_code=500, detail=f"Overview failed: {type(e).__name__}: {e}")


def _module_subs_payload(org) -> list[dict]:
    """Per-billable-module subscription rows for a club (super-admin view). The
    BetterAdmin members (fees/comms/merch) collapse into one row — they always move
    as a unit. Requires the module_subscriptions relationship to be loaded."""
    now = _datetime.now(_timezone.utc)
    groups: dict[str, list] = {}
    for s in (org.module_subscriptions or []):
        if s.module_key in MANAGED_MODULES:
            groups.setdefault(billing_key_for(s.module_key), []).append(s)
    out = []
    for bk, rows in groups.items():
        # Representative = the least-committed member — same STATUS_PRIORITY the
        # Account page's account_plan_status() uses, so this editor and a club's own
        # Account page always agree on what a mixed group displays as.
        rep = sorted(rows, key=lambda s: STATUS_PRIORITY.get(s.status, 9))[0]
        out.append({
            "module": bk,
            "name": BILLABLE_MODULE_NAMES.get(bk, bk),
            "status": rep.status,
            "is_trial_expired": mod_subs.sub_is_trial_expired(rep, now),
            "trial_started_at": rep.trial_started_at.isoformat() if rep.trial_started_at else None,
            "trial_ends_at": rep.trial_ends_at.isoformat() if rep.trial_ends_at else None,
            # The one trial day count (club_trial_window.days_left): calendar days in Perth while
            # the trial runs, negative once finished. All Clubs shows this, never its own sum.
            "trial_days_left": (club_trial_window.days_left(rep.trial_ends_at, now)
                                if rep.status == "trial" and rep.trial_ends_at else None),
            "renewal_date": rep.renewal_date.isoformat() if rep.renewal_date else None,
        })
    return sorted(out, key=lambda d: d["module"])


def _club_payload(
    org,
    association_name: str | None = None,
    primary_admin_name: str | None = None,
    state: str | None = None,
    seasons_count: int = 0,
    players_count: int = 0,
    grades_count: int = 0,
    onboarding_done: int = 0,
    onboarding_total: int = 0,
    last_active_at=None,
    last_full_sync_at=None,
    full_sync_running: bool = False,
    full_sync_paused: bool = False,
    full_sync_kind: str | None = None,
    engagement_score: int | None = None,
    engagement_tier: str | None = None,
    engagement_scored_at=None,
    engagement_actions: dict | None = None,
    public_pages_built_at=None,
    fixture_spread: dict | None = None,
    last_registered_at=None,
) -> dict:
    return {
        "id": str(org.id),
        "slug": org.slug,
        "name": org.name,
        "short_name": org.short_name,
        "is_active": org.is_active,
        "archived_at": org.archived_at.isoformat() if org.archived_at else None,
        # Password-protected "Draft" page (see club_lock.py) — independent of
        # is_active by design. has_pin only tells the UI whether a PIN already
        # exists, never the PIN itself.
        "password_protected": bool(org.password_protected),
        "password_protect_reason": org.password_protect_reason,
        "has_pin": bool(org.access_pin_hash),
        "password_protected_at": org.password_protected_at.isoformat() if org.password_protected_at else None,
        "contact_email": org.contact_email,
        # Organisation.state is only ever populated by the self-serve registration
        # flow (migration 158) — every club onboarded the older way (the "New Club"
        # search on this page) has it NULL. Fall back to the Club Directory's own
        # marketing_clubs row (crawled address, far more complete) when known.
        "state": state or org.state,
        # From the Club Directory's marketing_clubs row this org was onboarded
        # from, when known (see MarketingClub.existing_org_id) — Organisation
        # itself has no association column of its own.
        "association_name": association_name,
        "primary_admin_name": primary_admin_name,
        "module_overrides": list(org.module_overrides or []),
        "modules": sorted(org_entitled_modules(org)),
        "module_subscriptions": _module_subs_payload(org),
        "subscription_status": org.subscription_status,
        "renewal_date": org.renewal_date.isoformat() if org.renewal_date else None,
        "billing_cycle": org.billing_cycle,
        # Per-club override of platform_settings.billing_checkout_enabled
        # (migration 151) — NULL = follow the platform default.
        "billing_checkout_override": org.billing_checkout_override,
        # Pay by invoice (migration 308) — OFFERED to the club only when a
        # Super Admin switches it on here. Off by default, new clubs included.
        "invoice_billing_enabled": bool(org.invoice_billing_enabled),
        "billing_method": org.billing_method or "card",
        "default_trial_days": org_default_trial_days(org),
        "comms_tier": getattr(org, "comms_tier", None) or "sandbox",
        "comms_sandbox_cap": getattr(org, "comms_sandbox_cap", None),
        "comms_production_cap": getattr(org, "comms_production_cap", None),
        "comms_monthly_cap": getattr(org, "comms_monthly_cap", None),
        "created_at": org.created_at.isoformat() if org.created_at else None,
        # Newest self-serve registration, later than created_at when a lapsed club registered
        # again. None for a club that never registered itself.
        "last_registered_at": last_registered_at.isoformat() if last_registered_at else None,
        "seasons_count": seasons_count,
        "players_count": players_count,
        "grades_count": grades_count,
        # Setup Wizard progress — stored completion only (no live re-detection),
        # same cheap read the onboarding_wizard router's own GET /state uses.
        "onboarding_done": onboarding_done,
        "onboarding_total": onboarding_total,
        # Most recent admin-app activity recorded against this club (usage_events),
        # last 180 days only — a proxy for "actively used", not a per-module log.
        "last_active_at": last_active_at.isoformat() if last_active_at else None,
        # Most recent Sync Now / Full Rebuild run, and whether one is live right now.
        "last_full_sync_at": last_full_sync_at.isoformat() if last_full_sync_at else None,
        "full_sync_running": full_sync_running,
        # Paused via the All Clubs Pause Sync button (services/sync.py's
        # SyncControlSignal / pause_sync_run) — Continue Sync starts a fresh
        # incremental sync_organisation() call, safe even after a paused
        # Full Rebuild (its wipe already committed before the pause).
        "full_sync_paused": full_sync_paused,
        "full_sync_kind": full_sync_kind,
        # Cached engagement score from the club's linked marketing_clubs
        # row (see MarketingClub.engagement_score — written by every
        # engagement._engagement() call). NULL = never scored, which the All
        # Clubs page shows as "not yet scored" rather than 0.
        "engagement_score": engagement_score,
        "engagement_tier": engagement_tier,
        "engagement_scored_at": engagement_scored_at.isoformat() if engagement_scored_at else None,
        # Per-signal counts of the recorded actions that feed the engagement
        # score (web visits, email opens/clicks, direct onboarding enquiries,
        # trial activity) — cheap bulk approximations of _engagement()'s own
        # attribution, for the All Clubs action sub-filter.
        "engagement_actions": engagement_actions or {},
        # When the club's newest kept public-page answer (home boards, Leaderboard, Records, StatLab,
        # player pages) was built, epoch seconds as an ISO time. NULL = nothing kept yet. Drives the
        # All Clubs "not built yet / older than a week" filter for the bulk rebuild.
        "public_pages_built_at": public_pages_built_at,
        # The days this club has played on lately and whether it needs a mid-week sync
        # (services/fixture_spread). NULL = no game in the window, so nothing is claimed.
        "fixture_spread": fixture_spread,
    }


# Sync run kinds that count as "a full sync" for the All Clubs newly-registered
# / sync-activity filters — the weekly/on-demand Sync Now and Full Rebuild, not
# the low-value per-player deep sync.
_FULL_SYNC_KINDS = ("org_full", "org_hard_refresh")


@router.get("/super/clubs")
async def list_all_clubs(
    include_archived: bool = False,
    _: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    q = select(Organisation).options(selectinload(Organisation.module_subscriptions))
    # Association socials workspaces have their own list (/super/association-workspaces).
    q = q.where(Organisation.workspace_kind.is_(None))
    if not include_archived:
        q = q.where(Organisation.archived_at.is_(None))
    result = await db.execute(q.order_by(Organisation.name))
    orgs = result.scalars().all()
    org_ids = [o.id for o in orgs]

    assoc_by_org: dict = {}
    club_state_by_org: dict = {}
    admin_by_org: dict = {}
    seasons_by_org: dict = {}
    players_by_org: dict = {}
    grades_by_org: dict = {}
    wizard_state_by_org: dict = {}
    last_active_by_org: dict = {}
    last_sync_by_org: dict = {}
    registered_by_org: dict = {}       # org_id -> newest completed self-serve registration
    running_by_org: set = set()
    paused_by_org: dict = {}  # org_id -> kind, for the run currently paused
    active_kind_by_org: dict = {}  # org_id -> kind, for the run currently running or paused

    spread_by_org: dict = {}           # org_id (str) -> services/fixture_spread row
    built_at_by_org: dict = {}         # org_id -> ISO time of the newest kept public-page answer
    engagement_by_org: dict = {}       # org_id -> (score, tier, scored_at)
    mc_trial_signal_by_org: dict = {}  # org_id -> True when the marketing row carries trial interest
    web_count_by_org: dict = {}
    email_count_by_org: dict = {}
    enquiry_count_by_org: dict = {}

    if org_ids:
        assoc_rows = await db.execute(
            select(MarketingClub.existing_org_id, MarketingClub.association_name,
                   MarketingClub.state, MarketingClub.engagement_score,
                   MarketingClub.engagement_tier, MarketingClub.engagement_scored_at,
                   MarketingClub.requested_trial_modules, MarketingClub.trial_modules,
                   MarketingClub.demo_status)
            .where(MarketingClub.existing_org_id.in_(org_ids))
        )
        for org_id, assoc_name, mc_state, eng_score, eng_tier, eng_at, req_mods, tri_mods, demo in assoc_rows.all():
            if assoc_name:
                assoc_by_org[org_id] = assoc_name
            if mc_state:
                club_state_by_org[org_id] = mc_state
            # More than one marketing row can point at the same org; keep the
            # first row that actually holds a cached score.
            if eng_score is not None and org_id not in engagement_by_org:
                engagement_by_org[org_id] = (eng_score, eng_tier, eng_at)
            if (req_mods or tri_mods or (demo or "") == "in_trial"):
                mc_trial_signal_by_org[org_id] = True

        admin_rows = await db.execute(
            select(ClubMembership.club_id, User.display_name, User.username)
            .join(User, User.id == ClubMembership.user_id)
            .where(ClubMembership.club_id.in_(org_ids), ClubMembership.is_primary_admin.is_(True))
        )
        admin_by_org = {row[0]: (row[1] or row[2]) for row in admin_rows.all()}

        seasons_rows = await db.execute(
            select(Season.organisation_id, func.count(Season.id))
            .where(Season.organisation_id.in_(org_ids))
            .group_by(Season.organisation_id)
        )
        seasons_by_org = {row[0]: row[1] for row in seasons_rows.all()}

        players_rows = await db.execute(
            select(Player.organisation_id, func.count(Player.id))
            .where(Player.organisation_id.in_(org_ids))
            .group_by(Player.organisation_id)
        )
        players_by_org = {row[0]: row[1] for row in players_rows.all()}

        grades_rows = await db.execute(
            select(Season.organisation_id, func.count(Grade.id))
            .select_from(Grade)
            .join(Season, Season.id == Grade.season_id)
            .where(Season.organisation_id.in_(org_ids))
            .group_by(Season.organisation_id)
        )
        grades_by_org = {row[0]: row[1] for row in grades_rows.all()}

        try:
            from app.services import fixture_spread as _fixture_spread
            async with db.begin_nested():
                spread_by_org = await _fixture_spread.by_club(db, org_ids)
        except Exception:
            _logging.getLogger(__name__).exception("All Clubs: could not read the fixture spread")
        for _oid, _epoch in (await public_cache.built_at_by_club(db)).items():
            if _epoch:
                built_at_by_org[_oid] = _datetime.fromtimestamp(float(_epoch), _timezone.utc).isoformat()

        wizard_state_rows = await db.execute(
            select(OnboardingWizardState).where(OnboardingWizardState.organisation_id.in_(org_ids))
        )
        wizard_state_by_org = {s.organisation_id: s for s in wizard_state_rows.scalars().all()}

        sync_agg_rows = await db.execute(
            select(
                SyncRun.org_id,
                func.max(SyncRun.started_at).label("last_started"),
                func.bool_or(SyncRun.status == "running").label("running"),
            )
            .where(SyncRun.org_id.in_(org_ids), SyncRun.kind.in_(_FULL_SYNC_KINDS))
            .group_by(SyncRun.org_id)
        )
        for row in sync_agg_rows.all():
            last_sync_by_org[row.org_id] = row.last_started
            if row.running:
                running_by_org.add(row.org_id)

        # A club whose trial lapsed registers again onto its SAME row, so organisations.created_at
        # keeps the first date. The newest completed self-serve registration is the one the
        # "Newly registered" filter must read, the same rows the Trial Summary counts.
        reg_rows = await db.execute(
            select(SelfServeIdempotencyKey.org_id, func.max(SelfServeIdempotencyKey.created_at))
            .where(SelfServeIdempotencyKey.org_id.in_(org_ids),
                   SelfServeIdempotencyKey.status == "completed")
            .group_by(SelfServeIdempotencyKey.org_id)
        )
        registered_by_org = {oid: at for oid, at in reg_rows.all()}

        # Most recent RUNNING-or-PAUSED full-sync run per org, if any —
        # separate from the aggregate above (which only computes last_started
        # / bool_or across every status), so the page can show Pause/Cancel
        # for a live run, or Continue Sync for a paused one, and label either
        # with the right kind (Sync Now vs Full Rebuild). Small result set
        # (at most one live+one paused row per org, given the per-org run
        # locks), so resolving "most recent per org" in Python is simpler
        # than a window function.
        active_rows = await db.execute(
            select(SyncRun.org_id, SyncRun.kind, SyncRun.status, SyncRun.started_at)
            .where(
                SyncRun.org_id.in_(org_ids),
                SyncRun.kind.in_(_FULL_SYNC_KINDS),
                SyncRun.status.in_(("running", "paused")),
            )
            .order_by(SyncRun.started_at.desc())
        )
        for row in active_rows.all():
            active_kind_by_org.setdefault(row.org_id, row.kind)
            if row.status == "paused":
                paused_by_org.setdefault(row.org_id, row.kind)

        usage_rows = await db.execute(
            _text(
                "SELECT org_id, MAX(created_at) AS last_at, COUNT(*) AS cnt FROM usage_events "
                "WHERE org_id = ANY(:ids) AND created_at >= NOW() - INTERVAL '180 days' "
                "GROUP BY org_id"
            ),
            {"ids": org_ids},
        )
        for row in usage_rows.all():
            last_active_by_org[row.org_id] = row.last_at
            web_count_by_org[row.org_id] = row.cnt

        # The three engagement-action counts below are cheap bulk versions of
        # the per-club signals engagement._engagement() attributes when it
        # computes the (cached) score this page also returns — org-keyed web
        # activity above, email opens/clicks, and direct "onboard my club"
        # enquiries. They drive the All Clubs "actions recorded" sub-filter,
        # so has/hasn't matters more than exact parity with the score's own
        # (heavier, UTM-aware) attribution.
        email_rows = await db.execute(
            _text("""
                SELECT org_id, SUM(cnt) AS cnt FROM (
                    SELECT organisation_id AS org_id, COUNT(*) AS cnt
                    FROM email_events
                    WHERE organisation_id = ANY(:ids) AND event_type IN ('open', 'click')
                    GROUP BY organisation_id
                    UNION ALL
                    SELECT mc.existing_org_id AS org_id, COUNT(*) AS cnt
                    FROM email_events ee
                    JOIN marketing_club_contacts mcc
                      ON mcc.email IS NOT NULL AND mcc.email <> ''
                     AND ee.email IS NOT NULL AND lower(mcc.email) = lower(ee.email)
                    JOIN marketing_clubs mc ON mc.id = mcc.marketing_club_id
                    WHERE mc.existing_org_id = ANY(:ids) AND ee.event_type IN ('open', 'click')
                    GROUP BY mc.existing_org_id
                ) t GROUP BY org_id
            """),
            {"ids": org_ids},
        )
        email_count_by_org = {row.org_id: int(row.cnt or 0) for row in email_rows.all()}

        # Direct enquiries (club_onboarding_requests) attributed the same two
        # ways _onboarding_signal() leads with: the submitter's email matching a
        # known officer of the linked marketing club, or an exact club-name
        # match (against the marketing club's or the org's own name). The inner
        # UNION dedupes on (org, enquiry) so a name that matches both branches
        # counts once.
        enquiry_rows = await db.execute(
            _text("""
                SELECT org_id, COUNT(*) AS cnt FROM (
                    SELECT mc.existing_org_id AS org_id, cor.id AS enquiry_id
                    FROM club_onboarding_requests cor
                    JOIN marketing_clubs mc
                      ON mc.existing_org_id = ANY(:ids)
                     AND (lower(cor.club) = lower(mc.name)
                          OR (cor.email IS NOT NULL AND cor.email <> '' AND EXISTS (
                                SELECT 1 FROM marketing_club_contacts mcc
                                WHERE mcc.marketing_club_id = mc.id
                                  AND mcc.email IS NOT NULL AND mcc.email <> ''
                                  AND lower(mcc.email) = lower(cor.email))))
                    UNION
                    SELECT o.id AS org_id, cor.id AS enquiry_id
                    FROM club_onboarding_requests cor
                    JOIN organisations o
                      ON o.id = ANY(:ids) AND lower(cor.club) = lower(o.name)
                ) t GROUP BY org_id
            """),
            {"ids": org_ids},
        )
        enquiry_count_by_org = {row.org_id: int(row.cnt or 0) for row in enquiry_rows.all()}

    from app.routers.onboarding_wizard import _applicable_groups

    payloads = []
    for o in orgs:
        entitled = org_entitled_modules(o)
        keys = [s["key"] for g in _applicable_groups(entitled) for s in g["steps"]]
        wiz_state = wizard_state_by_org.get(o.id)
        completed = set((wiz_state.completed_steps or []) if wiz_state else [])
        done_n = sum(1 for k in keys if k in completed)
        eng = engagement_by_org.get(o.id)
        # Trial activity: real per-module trial subscriptions (current or past —
        # trial_started_at survives a conversion), else the marketing row's
        # trial-interest flags count as one recorded action.
        trial_subs = sum(
            1 for s in (o.module_subscriptions or [])
            if s.status == "trial" or s.trial_started_at is not None
        )
        trial_activity = trial_subs or (1 if mc_trial_signal_by_org.get(o.id) else 0)
        payloads.append(_club_payload(
            o,
            association_name=assoc_by_org.get(o.id),
            primary_admin_name=admin_by_org.get(o.id),
            state=club_state_by_org.get(o.id),
            seasons_count=seasons_by_org.get(o.id, 0),
            players_count=players_by_org.get(o.id, 0),
            grades_count=grades_by_org.get(o.id, 0),
            onboarding_done=done_n,
            onboarding_total=len(keys),
            last_active_at=last_active_by_org.get(o.id),
            last_full_sync_at=last_sync_by_org.get(o.id),
            full_sync_running=o.id in running_by_org,
            full_sync_paused=o.id in paused_by_org,
            full_sync_kind=active_kind_by_org.get(o.id),
            engagement_score=eng[0] if eng else None,
            engagement_tier=eng[1] if eng else None,
            engagement_scored_at=eng[2] if eng else None,
            public_pages_built_at=built_at_by_org.get(o.id),
            fixture_spread=spread_by_org.get(str(o.id)),
            last_registered_at=registered_by_org.get(o.id),
            engagement_actions={
                "web_visits": int(web_count_by_org.get(o.id, 0)),
                "email_engagement": email_count_by_org.get(o.id, 0),
                "direct_enquiry": enquiry_count_by_org.get(o.id, 0),
                "trial_activity": trial_activity,
            },
        ))
    return payloads


@router.get("/super/clubs/trials-ending-soon.csv")
async def export_trials_ending_soon_csv(
    days: int = 3,
    _: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    """CSV of every club with a module trial expiring within ``days`` (default
    3, matching trial_lifecycle.TRIAL_ENDING_SOON_DAYS and SuperClubs.jsx's own
    "Ending soon" tab, so all three surfaces read the same window). One row
    per club — a club running several module trials at once is collapsed to
    its soonest-expiring one, with every trialing module listed.

    Admin column: the club's own admin (any club_membership with a usable
    email, primary admin preferred — mirrors trial_lifecycle._primary_admin).
    Falls back to the top-ranked (lowest role_rank) contact on the Club
    Directory when the club has no admin account with an email at all.
    """
    now = _datetime.now(_timezone.utc)
    horizon = now + _timedelta(days=max(days, 0))

    trial_rows = (await db.execute(_text("""
        SELECT o.id, o.name, MIN(s.trial_ends_at) AS soonest_ends_at,
               array_agg(s.module_key ORDER BY s.module_key) AS module_keys
        FROM organisations o
        JOIN org_module_subscriptions s ON s.organisation_id = o.id
        WHERE o.archived_at IS NULL AND s.status = 'trial' AND s.trial_ends_at IS NOT NULL
          AND s.trial_ends_at BETWEEN :now AND :horizon
        GROUP BY o.id, o.name
        ORDER BY soonest_ends_at ASC, o.name ASC
    """), {"now": now, "horizon": horizon})).all()

    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Club Name", "Admin Name", "Admin Email", "Contact Source", "Trial Ends", "Modules Trialing"])

    if not trial_rows:
        return StreamingResponse(
            iter([buf.getvalue()]), media_type="text/csv",
            headers={"Content-Disposition": f"attachment; filename=trials-ending-soon-{now.date().isoformat()}.csv"},
        )

    org_ids = [r.id for r in trial_rows]

    admin_rows = (await db.execute(_text("""
        SELECT DISTINCT ON (cm.club_id) cm.club_id, u.display_name, u.first_name, u.last_name, u.username, u.email
        FROM club_memberships cm JOIN users u ON u.id = cm.user_id
        WHERE cm.club_id = ANY(:ids) AND u.email IS NOT NULL AND u.email != ''
        ORDER BY cm.club_id, cm.is_primary_admin DESC
    """), {"ids": org_ids})).all()
    admin_by_org = {
        row.club_id: (
            row.display_name or " ".join(p for p in [row.first_name, row.last_name] if p) or row.username,
            row.email,
        )
        for row in admin_rows
    }

    directory_rows = (await db.execute(_text("""
        SELECT DISTINCT ON (mc.existing_org_id) mc.existing_org_id, c.full_name, c.email
        FROM marketing_clubs mc JOIN marketing_club_contacts c ON c.marketing_club_id = mc.id
        WHERE mc.existing_org_id = ANY(:ids) AND c.email IS NOT NULL AND c.email != ''
        ORDER BY mc.existing_org_id, c.role_rank ASC
    """), {"ids": org_ids})).all()
    directory_by_org = {row.existing_org_id: (row.full_name, row.email) for row in directory_rows}

    for r in trial_rows:
        admin = admin_by_org.get(r.id)
        source = "Club Admin"
        if not admin:
            admin = directory_by_org.get(r.id)
            source = "Club Directory"
        if not admin:
            admin = (None, None)
            source = "None found"
        w.writerow([
            r.name, admin[0] or "", admin[1] or "", source,
            r.soonest_ends_at.date().isoformat() if r.soonest_ends_at else "",
            ", ".join(r.module_keys or []),
        ])

    return StreamingResponse(
        iter([buf.getvalue()]), media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename=trials-ending-soon-{now.date().isoformat()}.csv"},
    )


class SyncControlRequest(BaseModel):
    action: str  # "pause" | "cancel" | "continue"


@router.post("/super/clubs/{club_id}/sync-control")
async def super_club_sync_control(
    club_id: str,
    body: SyncControlRequest,
    current_user: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    """Pause Sync / Cancel Sync / Continue Sync for a club's current Full
    Sync — the All Clubs "Full sync activity" row actions. The target run is
    resolved server-side from the club's most recent running-or-paused
    org_full/org_hard_refresh row, so the client only ever needs to say which
    club + which action, not track a run id itself.

    Pause/Cancel a RUNNING sync are cooperative — they set sync_runs.control
    and wait for the run's own loop checkpoint (services/sync.py's
    _check_sync_control) to notice, typically within a season or a few dozen
    games. Cancelling an already-PAUSED sync is immediate (nothing is
    running to signal), and so is cancelling a row left 'running' by a sync
    that is no longer going (services/sync.py's stop_sync_run). Continue
    starts a brand new incremental sync — safe even for a paused Full Rebuild,
    since its wipe phase already committed before the pause took effect; see
    pause_sync_run's docstring."""
    from app.services.sync import (
        request_sync_control, start_sync_run, stop_sync_run,
    )

    action = (body.action or "").strip().lower()
    if action not in ("pause", "cancel", "continue"):
        raise HTTPException(status_code=422, detail="action must be 'pause', 'cancel' or 'continue'")

    club = await db.get(Organisation, uuid.UUID(club_id))
    if not club:
        raise HTTPException(status_code=404, detail="Club not found")

    run = (await db.execute(
        select(SyncRun)
        .where(
            SyncRun.org_id == club.id,
            SyncRun.kind.in_(_FULL_SYNC_KINDS),
            SyncRun.status.in_(("running", "paused")),
        )
        .order_by(SyncRun.started_at.desc())
        .limit(1)
    )).scalar_one_or_none()

    if action == "pause":
        if not run or run.status != "running":
            raise HTTPException(status_code=409, detail="No running sync to pause")
        await request_sync_control(run.id, "pause")
        return {"status": "pause_requested", "run_id": str(run.id)}

    if action == "cancel":
        # Every open row of the club, not just the newest: a run that died
        # without closing its row leaves one behind each time it is tried.
        open_ids = (await db.execute(
            select(SyncRun.id).where(
                SyncRun.org_id == club.id,
                SyncRun.kind.in_(_FULL_SYNC_KINDS),
                SyncRun.status.in_(("running", "paused")),
            ).order_by(SyncRun.started_at.desc())
        )).scalars().all()
        results = {rid: await stop_sync_run(rid) for rid in open_ids}
        for outcome in ("cancel_requested", "cancelled"):
            for rid, got in results.items():
                if got == outcome:
                    return {"status": outcome, "run_id": str(rid)}
        raise HTTPException(status_code=409, detail="No running or paused sync to cancel")

    # continue
    if not run or run.status != "paused":
        raise HTTPException(status_code=409, detail="No paused sync to continue")
    from app.routers.organisations import _org_sync_running, _sync_safe
    if club_id in _org_sync_running or club_id in _hard_refresh_running:
        return {"status": "already_running", "org_id": club_id}
    new_run_id = await start_sync_run(club.id, "org_full", triggered_by_user_id=current_user.id)
    _org_sync_running.add(club_id)
    task = asyncio.create_task(_sync_safe(club_id, new_run_id, "org_full"))
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
    return {"status": "sync_started", "org_id": club_id, "run_id": str(new_run_id)}


# ─── Global platform settings (super-admin General Settings) ──────────────────

@router.get("/super/general-settings")
async def get_general_settings(
    _: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    """Platform-wide settings managed from the All Clubs page. Returns the resolved
    values the UI edits."""
    from app.services import platform_settings as ps
    return {
        "default_trial_days": await ps.get_default_trial_days(db),
        "direct_enquiry_hot_days": await ps.get_direct_enquiry_hot_days(db),
        "club_teaser_nightly_limit": await ps.get_club_teaser_nightly_limit(db),
        **(await _teaser_crawl_settings(db)),
        "self_serve_registration_enabled": await ps.get_self_serve_registration_enabled(db),
        "onboarding_wizard_enabled": await ps.get_onboarding_wizard_enabled(db),
        "trial_nudges_enabled": await ps.get_trial_nudges_enabled(db),
        "billing_checkout_enabled": await ps.get_billing_checkout_enabled(db),
        "member_portal_enabled": await ps.get_member_portal_enabled(db),
        "merch_storefront_enabled": await ps.get_merch_storefront_enabled(db),
        "bundle_discount_schedule": await ps.get_bundle_discount_schedule(db),
        "demo_booking_links": await ps.get_demo_booking_links(db),
        "backup_schedule": await ps.get_backup_schedule(db),
        "webinar_recording_url": await ps.get_webinar_recording_url(db),
    }


async def _teaser_crawl_settings(db) -> dict:
    """The teaser crawl's rate and hours as the General Settings screen edits
    them. A rate of 0 is what the payload says while the crawl is off."""
    from app.services import platform_settings as ps
    start, end = await ps.get_club_teaser_window(db)
    return {"club_teaser_calls_per_second": await ps.get_club_teaser_rate(db),
            "club_teaser_window_start": start, "club_teaser_window_end": end,
            "club_teaser_auto_draw_enabled": await ps.get_club_teaser_auto_draw(db)}


class GeneralSettingsUpdate(BaseModel):
    default_trial_days: Optional[int] = None
    direct_enquiry_hot_days: Optional[int] = None
    club_teaser_nightly_limit: Optional[int] = None  # retired: nothing reads it
    # The teaser crawl (services/club_teaser.run_forever). Unset rate = off. A
    # null clears a field back to unset, which is why these go through
    # exclude_unset like the rest.
    club_teaser_calls_per_second: Optional[float] = None
    club_teaser_window_start: Optional[int] = None
    club_teaser_window_end: Optional[int] = None
    # Draw the teaser pictures by themselves as snapshots settle (off until set).
    club_teaser_auto_draw_enabled: Optional[bool] = None
    self_serve_registration_enabled: Optional[bool] = None
    onboarding_wizard_enabled: Optional[bool] = None
    trial_nudges_enabled: Optional[bool] = None
    billing_checkout_enabled: Optional[bool] = None
    # Member self-service portal + Stripe Connect fee payments + reminder
    # automation (migration 178) — off by default; per direct instruction,
    # invisible to every club admin and unusable by any real member until a
    # super admin switches it on (globally, or per-club first via
    # ClubUpdate.member_portal_override below).
    member_portal_enabled: Optional[bool] = None
    # Merch storefront (migration 179) — same off-by-default, super-admin-only
    # posture as member_portal_enabled above.
    merch_storefront_enabled: Optional[bool] = None
    # Where the /demo page sends people once the webinar has been and gone.
    # The link does not exist until after the event, so it is a setting rather
    # than a constant — see platform_settings._STR_KEYS. An empty string clears
    # it (back to "recording coming shortly"), which is why the field is a
    # plain Optional[str] read through exclude_unset rather than an is-not-None
    # check: "" and absent have to mean different things.
    webinar_recording_url: Optional[str] = None
    # module-count (str or int, JSON-friendly either way) -> whole-dollar
    # discount. See platform_settings.update_bundle_discount_schedule — this
    # REPLACES the whole table, it's not a merge.
    bundle_discount_schedule: Optional[dict] = None
    # Sales Workspace "Book a demo" email template — rep display name -> their
    # Calendly (or similar) booking URL. Same whole-table-replace semantics
    # as bundle_discount_schedule above.
    demo_booking_links: Optional[dict] = None
    # Daily automated backup — read by the host backup script on every timer
    # tick (see ops/backup/backup.sh), not enforced by anything in-process.
    backup_hour: Optional[int] = None
    backup_minute: Optional[int] = None
    backup_retention_days: Optional[int] = None


@router.patch("/super/general-settings")
async def patch_general_settings(
    body: GeneralSettingsUpdate,
    _: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    from app.services import platform_settings as ps
    patch = body.model_dump(exclude_unset=True)
    schedule = patch.pop("bundle_discount_schedule", None)
    demo_links = patch.pop("demo_booking_links", None)
    backup_hour = patch.pop("backup_hour", None)
    backup_minute = patch.pop("backup_minute", None)
    backup_retention_days = patch.pop("backup_retention_days", None)
    try:
        await ps.update_settings(db, patch)
        if schedule is not None:
            await ps.update_bundle_discount_schedule(db, schedule)
        if demo_links is not None:
            await ps.update_demo_booking_links(db, demo_links)
        if backup_hour is not None or backup_minute is not None or backup_retention_days is not None:
            await ps.update_backup_schedule(
                db, hour=backup_hour, minute=backup_minute, retention_days=backup_retention_days,
            )
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    return {
        "default_trial_days": await ps.get_default_trial_days(db),
        "direct_enquiry_hot_days": await ps.get_direct_enquiry_hot_days(db),
        "club_teaser_nightly_limit": await ps.get_club_teaser_nightly_limit(db),
        **(await _teaser_crawl_settings(db)),
        "self_serve_registration_enabled": await ps.get_self_serve_registration_enabled(db),
        "onboarding_wizard_enabled": await ps.get_onboarding_wizard_enabled(db),
        "trial_nudges_enabled": await ps.get_trial_nudges_enabled(db),
        "billing_checkout_enabled": await ps.get_billing_checkout_enabled(db),
        "member_portal_enabled": await ps.get_member_portal_enabled(db),
        "merch_storefront_enabled": await ps.get_merch_storefront_enabled(db),
        "bundle_discount_schedule": await ps.get_bundle_discount_schedule(db),
        "demo_booking_links": await ps.get_demo_booking_links(db),
        "backup_schedule": await ps.get_backup_schedule(db),
        "webinar_recording_url": await ps.get_webinar_recording_url(db),
    }


class AssociationWorkspaceCreate(BaseModel):
    name: str
    short_name: Optional[str] = None
    primary_color: str = "#16c784"
    accent_color: str = "#243352"


def _workspace_out(o: Organisation) -> dict:
    return {
        "id": str(o.id),
        "name": o.name,
        "short_name": o.short_name,
        "logo_url": o.logo_url or (f"/api/images/organisations/{o.id}/logo" if o.logo_data else None),
        "primary_color": o.primary_color,
        "accent_color": o.accent_color,
        "archived_at": o.archived_at.isoformat() if o.archived_at else None,
    }


@router.get("/super/association-workspaces")
async def list_association_workspaces(
    me: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    """Super Admin → Association Socials: every association workspace, the
    BetterSocials-only organisations that build posts for a whole grade from a
    pasted link (services/social_competition.py). They are kept off All Clubs."""
    rows = (await db.execute(
        select(Organisation)
        .where(Organisation.workspace_kind == "association")
        .order_by(Organisation.archived_at.is_not(None), Organisation.name)
    )).scalars().all()
    # BetterAssociation is open only to nominated super admins (services/association_access.py):
    # every workspace is listed, and can_open says whether this one may open it.
    from app.services import association_access
    mine = set(await association_access.workspace_ids_for(db, me.id))
    return {"workspaces": [{**_workspace_out(o), "can_open": str(o.id) in mine} for o in rows]}


@router.post("/super/association-workspaces", status_code=201)
async def create_association_workspace(
    data: AssociationWorkspaceCreate,
    me: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    """Create an association workspace: an organisation with no Cricket
    Australia club behind it, holding only the BetterSocials module.

    It is never ``is_active`` and has no slug, so the sync scheduler, the
    notification jobs, the public site, the sitemap and the trusted-clubs list
    all pass it by, and it never syncs. No marketing club link is made (the
    name-match fallback could tie it to the association's own directory row).
    A super admin opens it with the club switcher (POST /auth/switch-club)."""
    import re as _re

    name = (data.name or "").strip()
    if not name:
        raise HTTPException(422, "Give the workspace a name")
    for c in (data.primary_color, data.accent_color):
        if not _re.fullmatch(r"#[0-9a-fA-F]{6}", c or ""):
            raise HTTPException(422, "Colours must be hex, like #16c784")
    clash = await db.scalar(
        select(Organisation.id).where(
            Organisation.workspace_kind == "association",
            Organisation.archived_at.is_(None),
            func.lower(Organisation.name) == name.lower(),
        )
    )
    if clash:
        raise HTTPException(409, "An association workspace with that name already exists")
    org = Organisation(
        id=uuid.uuid4(),
        name=name,
        short_name=(data.short_name or "").strip() or None,
        slug=None,
        is_active=False,
        primary_color=data.primary_color,
        accent_color=data.accent_color,
        module_overrides=["socials"],
        subscription_status="active",
        onboarding_method="association_workspace",
        workspace_kind="association",
    )
    db.add(org)
    await db.flush()
    # The same permanent 'active' rows main.py's boot backfill writes for every
    # org (Core, and each module in module_overrides), written now so the
    # workspace's entitlement does not wait for the next restart.
    await db.execute(_text("""
        INSERT INTO org_module_subscriptions
            (id, organisation_id, module_key, status, started_at, created_at, updated_at)
        VALUES (gen_random_uuid(), :o, 'core', 'active', NOW(), NOW(), NOW()),
               (gen_random_uuid(), :o, 'socials', 'active', NOW(), NOW(), NOW())
        ON CONFLICT (organisation_id, module_key) DO NOTHING
    """), {"o": org.id})
    # Whoever makes a workspace is put on its BetterAssociation list, so they can open it.
    from app.services import association_access
    await association_access.grant(db, me.id, org.id, me.id)
    await db.commit()
    await db.refresh(org)
    return {**_workspace_out(org), "can_open": True}


class AssociationAccessSet(BaseModel):
    workspace_ids: list[str]


class AssociationUserCreate(BaseModel):
    username: str
    display_name: Optional[str] = None
    email: str
    mobile_number: Optional[str] = None
    workspace_ids: list[str]


async def _live_workspace_ids(db: AsyncSession) -> set:
    return set((await db.execute(
        select(Organisation.id).where(Organisation.workspace_kind == "association", Organisation.archived_at.is_(None))
    )).scalars().all())


async def _association_access_rows(db: AsyncSession) -> dict:
    """Everyone who can hold BetterAssociation access, with the workspaces they
    hold: every super admin, and every BetterAssociation user (a login whose
    membership is on an association workspace). Workspaces that can be chosen
    are the unarchived ones."""
    from app.services import association_access
    workspaces = (await db.execute(
        select(Organisation.id, Organisation.name, Organisation.short_name)
        .where(Organisation.workspace_kind == "association", Organisation.archived_at.is_(None))
        .order_by(Organisation.name)
    )).all()
    people = (await db.execute(_text("""
        SELECT u.id, u.username, u.display_name, u.email, u.last_login_at,
               (u.password_hash IS NULL AND u.invite_token IS NOT NULL) AS invite_pending,
               CASE WHEN cm.role = 'super_admin' THEN 'super_admin' ELSE 'association' END AS kind
        FROM users u
        JOIN club_memberships cm ON cm.user_id = u.id
        JOIN organisations o ON o.id = cm.club_id
        WHERE cm.role = 'super_admin' OR o.workspace_kind = 'association'
        ORDER BY (cm.role = 'super_admin'), lower(coalesce(u.display_name, u.username))
    """))).mappings().all()
    users = []
    for u in people:
        users.append({
            "id": str(u["id"]), "username": u["username"], "display_name": u["display_name"], "email": u["email"],
            "kind": u["kind"], "invite_pending": bool(u["invite_pending"]),
            "last_login_at": u["last_login_at"].isoformat() if u["last_login_at"] else None,
            "workspace_ids": await association_access.workspace_ids_for(db, u["id"]),
        })
    return {
        "workspaces": [{"id": str(w.id), "name": w.name, "short_name": w.short_name} for w in workspaces],
        "users": users,
    }


@router.get("/super/association-access")
async def list_association_access(
    _: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    """Super Admin → Users → BetterAssociation users: who may open which
    association workspace. Super admins and invited BetterAssociation users."""
    from app.services.email_service import email_is_live
    return {**await _association_access_rows(db), "email_live": email_is_live()}


@router.put("/super/association-access/{user_id}")
async def set_association_access(
    user_id: str,
    data: AssociationAccessSet,
    me: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    """Set the workspaces one person may open. Workspaces added are granted,
    workspaces left out are revoked (the row is kept, marked revoked_at and
    revoked_by). A BetterAssociation user left with none cannot work anywhere
    until given one again. A club's own users cannot be given access: they log
    in to their club."""
    from app.services import association_access
    try:
        uid = uuid.UUID(user_id)
        wanted = {uuid.UUID(w) for w in data.workspace_ids}
    except ValueError:
        raise HTTPException(422, "Invalid id")
    m = (await db.execute(
        select(ClubMembership.role, ClubMembership.club_id).where(ClubMembership.user_id == uid)
    )).first()
    if not m or not (m.role == "super_admin" or await association_access.is_workspace(db, m.club_id)):
        raise HTTPException(422, "Only super admins and BetterAssociation users can hold BetterAssociation access")
    if wanted - await _live_workspace_ids(db):
        raise HTTPException(422, "That is not an association workspace")
    current = {uuid.UUID(w) for w in await association_access.workspace_ids_for(db, uid)}
    for org_id in wanted - current:
        await association_access.grant(db, uid, org_id, me.id)
    for org_id in current - wanted:
        await association_access.revoke(db, uid, org_id, me.id)
    await db.commit()
    rows = await _association_access_rows(db)
    return next((u for u in rows["users"] if u["id"] == str(uid)), None)


@router.post("/super/association-users", status_code=201)
async def create_association_user(
    data: AssociationUserCreate,
    background_tasks: BackgroundTasks,
    me: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    """Invite a BetterAssociation user, the way a club invites a colleague
    (create_club_user): no password is set here; the account gets an invite
    token and the person sets their own password from /login?invite=<token>.

    Their one membership is a club_admin row on the first workspace chosen
    (their home), and they are granted every workspace chosen, so they log in
    straight to BetterAssociation and work only there. The invite link is
    returned to the super admin as well, with whether email is live, so an
    invite never silently goes nowhere."""
    from app.services import association_access
    from app.services.email_service import email_is_live
    username = (data.username or "").strip().lower()
    email = (data.email or "").strip().lower()
    if not username:
        raise HTTPException(422, "Username is required")
    if not email or not _INVITE_EMAIL_RE.match(email):
        raise HTTPException(422, "A valid email address is required to send the invite")
    try:
        ids = list(dict.fromkeys(uuid.UUID(w) for w in data.workspace_ids))
    except ValueError:
        raise HTTPException(422, "Invalid workspace id")
    if not ids:
        raise HTTPException(422, "Choose at least one workspace")
    if set(ids) - await _live_workspace_ids(db):
        raise HTTPException(422, "That is not an association workspace")
    if (await db.execute(_text("SELECT 1 FROM users WHERE username = :u"), {"u": username})).first():
        raise HTTPException(409, "Username already in use")

    new_user_id = uuid.uuid4()
    invite_token = _secrets.token_urlsafe(32)
    invite_expires = _datetime.now(_timezone.utc) + _timedelta(days=_INVITE_TOKEN_TTL_DAYS)
    await db.execute(
        _text(
            "INSERT INTO users (id, username, display_name, email, mobile_number, "
            "password_hash, invite_token, invite_token_expires_at, failed_login_count, ui_preferences) "
            "VALUES (:id, :u, :d, :e, :m, NULL, :tok, :exp, 0, CAST('{}' AS JSONB))"
        ),
        {"id": str(new_user_id), "u": username, "d": (data.display_name or "").strip() or None,
         "e": email, "m": _clean_mobile(data.mobile_number), "tok": invite_token, "exp": invite_expires},
    )
    home = ids[0]
    await db.execute(
        _text(
            "INSERT INTO club_memberships (id, club_id, user_id, role, capabilities) "
            "VALUES (:id, :club, :uid, 'club_admin', CAST('[]' AS JSONB))"
        ),
        {"id": str(uuid.uuid4()), "club": str(home), "uid": str(new_user_id)},
    )
    for org_id in ids:
        await association_access.grant(db, new_user_id, org_id, me.id)

    from app.services.audit_log import log_activity
    await log_activity(
        db, org_id=home, user_id=me.id,
        action="create_association_user", target_type="user", target_id=str(new_user_id),
        details={"username": username, "email": email, "workspaces": [str(i) for i in ids]},
    )
    await db.commit()

    home_name = await db.scalar(select(Organisation.name).where(Organisation.id == home))
    from app.config.settings import settings as _settings
    from app.services.user_invite import send_invite_email
    invite_link = f"{_settings.public_base_url}/login?invite={invite_token}"
    background_tasks.add_task(
        send_invite_email, email=email, display_name=data.display_name or username,
        club_name=f"{home_name} (BetterAssociation)", link=invite_link,
    )
    rows = await _association_access_rows(db)
    row = next((u for u in rows["users"] if u["id"] == str(new_user_id)), None)
    return {**(row or {}), "invite_link": invite_link, "email_live": email_is_live()}


@router.post("/super/clubs", status_code=201)
async def create_club(
    data: ClubCreate,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    """Super Admin → All Clubs → New Club. Does everything a self-serve trial
    registration does (routers/self_serve_trial.py::submit), with the one
    honest difference that a staff member is filling the form in rather than
    the club itself:

      * creates the club through the SAME ``_onboard_club_core`` the self-serve
        and authenticated-onboard flows use, so its first full historical sync
        (and its yearbook backfill) starts immediately rather than waiting for
        someone to press Sync Now;
      * requires a Primary Club Admin and creates that account — no password is
        set here, the admin sets their own from an emailed invite link, the same
        machinery the "Invite admin" flow uses (see create_club_user below and
        routers/auth.py::accept_invite). A super admin can't receive a code sent
        to someone else's inbox, so the self-serve flow's 4-digit email PIN has
        no equivalent here; the invite link proves the same thing (only whoever
        holds that inbox can activate the account) without a live round trip;
      * starts a trial of EVERY module on the club's own default trial length,
        matching what a self-serve registrant gets — Core included, so the whole
        plan reads as one trial rather than Core being live while the rest count
        down;
      * stamps ``onboarding_method='super_admin_trial'`` on the club, which is
        what the setup wizard's auto-open and the trial-engagement score read;
      * creates the local CRM deal marked
        'Super Admin Trial' immediately, so the engagement score is computed at
        creation rather than at the next nightly refresh.

    Sequenced to match the self-serve flow's own atomicity caveat: the User is
    created flush-only FIRST (so a username/email race surfaces before anything
    else exists), then ``_onboard_club_core`` — which commits internally, and
    therefore commits that user too — then the membership + trials.
    """
    from app.services import admin_identity
    from app.services import platform_settings as ps

    # The org id IS the sync key — it must be the real Cricket Australia club
    # GUID (picked from search), otherwise sync resolves to nothing.
    try:
        org_uuid = uuid.UUID((data.org_id or "").strip())
    except ValueError:
        raise HTTPException(status_code=422, detail="Pick a club from the search results")

    org_data = await playhq_client.get_organisation(str(org_uuid))
    if not org_data:
        raise HTTPException(status_code=404, detail="Club not found in the Cricket Australia data source")

    if await db.get(Organisation, org_uuid):
        raise HTTPException(status_code=409, detail="This club has already been added")

    slug = data.slug.lower().strip()
    existing = await db.execute(select(Organisation).where(Organisation.slug == slug))
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="Slug already in use")

    # Self-serve asks the registrant for their own preferred display name;
    # a super admin filling this in on their behalf shouldn't have to invent
    # one, so first + last is the default when it's left blank.
    admin_display_name = (
        data.admin_display_name.strip()
        or f"{data.admin_first_name.strip()} {data.admin_last_name.strip()}".strip()
    )
    admin_errors = await admin_identity.validate_admin_fields(
        db,
        first_name=data.admin_first_name, last_name=data.admin_last_name,
        display_name=admin_display_name, username=data.admin_username,
        email=data.admin_email, mobile_number=data.admin_mobile_number,
        require_mobile=False,
    )
    if admin_errors:
        raise HTTPException(status_code=422, detail={"errors": list(admin_errors.values())})

    # Read before anything is written, so the only work inside the try below
    # is writes — a settings-read hiccup shouldn't land in the half-created
    # state that error path is there to report.
    default_days = await ps.get_default_trial_days(db)

    admin_username = data.admin_username.strip().lower()
    admin_email = data.admin_email.strip().lower()
    invite_token = _secrets.token_urlsafe(32)
    admin = User(
        username=admin_username,
        email=admin_email,
        # No password: the invite link is how this account is activated.
        password_hash=None,
        display_name=admin_display_name,
        first_name=data.admin_first_name.strip(),
        last_name=data.admin_last_name.strip(),
        mobile_number=data.admin_mobile_number.strip() or None,
        invite_token=invite_token,
        invite_token_expires_at=_datetime.now(_timezone.utc) + _timedelta(days=_INVITE_TOKEN_TTL_DAYS),
    )
    db.add(admin)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=409, detail="That username was just taken — try again.")

    # Club creation + first full sync + Marketing Directory link, through the
    # shared helper rather than a hand-built Organisation row — that's what
    # was missing here, and it's why a super-admin-created club used to sit
    # empty until someone remembered to sync it. Commits internally (and so
    # commits the admin account created just above).
    from app.routers.organisations import _onboard_club_core
    org, run_id, name = await _onboard_club_core(
        db, background_tasks, str(org_uuid), data.name, auto_yearbooks=True,
    )
    # That internal commit leaves module_subscriptions unloaded on the now-
    # persistent org; touching the collection without this raises
    # MissingGreenlet on the async session (same idiom as patch_club).
    await db.refresh(org, attribute_names=["module_subscriptions"])

    try:
        # upsert_organisation never sets these — they're this form's own
        # fields, applied on top of what the CA record gave us.
        org.slug = slug
        if data.short_name:
            org.short_name = data.short_name
        if data.contact_email:
            org.contact_email = data.contact_email
        org.primary_color = data.primary_color
        org.accent_color = data.accent_color
        # A trial club's public page goes live immediately, same call the
        # self-serve flow makes — an inactive club would show its own admin a
        # dead public site for the whole trial. Toggle it off from the club's
        # edit panel if a club genuinely shouldn't be public yet.
        org.is_active = True
        org.onboarding_method = "super_admin_trial"

        db.add(ClubMembership(club_id=org.id, user_id=admin.id, role="club_admin"))
        await db.flush()
        from app.services.memberships import ensure_primary_admin
        await ensure_primary_admin(db, org.id)

        # Every module on trial, Core included — the same "every club gets
        # every module on trial, nothing to choose" deal the self-serve wizard
        # offers, on the club's own configured default trial length.
        trial_modules = [MODULE_CORE, *(k for k in BILLABLE_MODULES if k != MODULE_CORE)]
        for module_key in trial_modules:
            mod_subs.start_trial_billing(org, module_key, days=default_days)

        from app.services.audit_log import log_activity
        await log_activity(
            db, org_id=org.id, user_id=current_user.id,
            action="create_club", target_type="organisation", target_id=str(org.id),
            details={
                "name": name, "slug": slug, "onboarding_method": "super_admin_trial",
                "primary_admin": admin_username, "primary_admin_email": admin_email,
                "trial_modules": trial_modules, "trial_days": default_days,
            },
        )
        await db.commit()
    except Exception:
        _logging.getLogger(__name__).error(
            "super admin club creation: club %s / admin %s were created but "
            "membership/module-trial linking failed — finish it by hand "
            "(assign the primary admin and start the trials from the club's "
            "edit panel); do not re-run New Club for this club",
            org.id, admin.id, exc_info=True,
        )
        raise HTTPException(
            status_code=500,
            detail=(
                "The club and admin account were created, but finishing setup "
                f"failed. Reference {org.id}/{admin.id} — don't retry, this "
                "needs finishing by hand."
            ),
        )

    # The Primary Club Admin this club was just created with belongs on
    # BetterCricket's internal club-admin list.
    _queue_admin_contact_sync(org.id)

    # Provision the club's SES tenant in the background (best-effort, no-op when
    # tenant provisioning isn't configured). Never blocks club creation.
    from app.services import ses_tenants
    asyncio.create_task(ses_tenants.ensure_tenant_bg(org.id))

    # The admin's own way in. Best-effort delivery (send_invite_email logs and
    # swallows) — the account exists either way, and the link can be resent
    # from Club Users if it doesn't land.
    from app.config.settings import settings as _settings
    from app.services.user_invite import send_invite_email
    background_tasks.add_task(
        send_invite_email, email=admin_email,
        display_name=admin_display_name or admin_username,
        club_name=name, link=f"{_settings.public_base_url}/login?invite={invite_token}",
    )

    # Put the club on the pipeline immediately rather than at the next nightly
    # sweep: creating a club and putting it on a trial is exactly the signal the
    # pipeline is meant to reflect.
    from app.services import crm as crm_service
    background_tasks.add_task(
        crm_service.sync_super_admin_trial_registration,
        org_id=org.id, org_name=name, contact_name=admin_display_name,
        email=admin_email, phone=admin.mobile_number,
    )

    return {
        "id": str(org.id), "slug": org.slug, "name": name,
        "run_id": str(run_id),
        "primary_admin": {
            "id": str(admin.id), "username": admin_username,
            "email": admin_email, "invited": True,
        },
        "trial_modules": trial_modules,
        "trial_days": default_days,
    }


class ClubUpdate(BaseModel):
    name: Optional[str] = None
    slug: Optional[str] = None
    short_name: Optional[str] = None
    contact_email: Optional[str] = None
    primary_color: Optional[str] = None
    accent_color: Optional[str] = None
    is_active: Optional[bool] = None
    module_overrides: Optional[list[str]] = None
    subscription_status: Optional[str] = None
    renewal_date: Optional[_date] = None
    billing_cycle: Optional[str] = None
    # Per-club override of platform_settings.billing_checkout_enabled
    # (migration 151). None/omitted = leave as-is; explicit null in the
    # request body clears it back to "follow the platform default" (see
    # patch_club below — Pydantic's exclude_unset distinguishes "not sent"
    # from "sent as null").
    billing_checkout_override: Optional[bool] = None
    # Pay by invoice (migration 308): whether the club is offered it at all.
    # Only a Super Admin sets it; see patch_club for what switching it off does.
    invoice_billing_enabled: Optional[bool] = None
    # Per-club override of platform_settings.member_portal_enabled (migration
    # 178) — same None/omitted-vs-explicit-null semantics as
    # billing_checkout_override above.
    member_portal_override: Optional[bool] = None
    # Per-club override of platform_settings.merch_storefront_enabled
    # (migration 179) — same shape as member_portal_override above.
    merch_storefront_override: Optional[bool] = None
    # Club General Settings — the configurable default trial length (days).
    default_trial_days: Optional[int] = None
    # BetterComms sending tier + optional per-club daily-cap overrides per tier.
    comms_tier: Optional[str] = None
    comms_sandbox_cap: Optional[int] = None
    comms_production_cap: Optional[int] = None
    comms_monthly_cap: Optional[int] = None
    # Password-protected "Draft" page (see club_lock.py). Unlike the club-admin
    # self-serve toggle in SettingsPatch above, Super Admin may enable this for
    # any club at any time (no subscription-status gate) and is the only one
    # who can set reason='trial_ended' — the sales-conversion lock for a lapsed
    # trial. access_pin sets/replaces the PIN; omit to leave an existing PIN
    # untouched.
    password_protected: Optional[bool] = None
    password_protect_reason: Optional[str] = None
    access_pin: Optional[str] = None


PASSWORD_PROTECT_REASONS = ("draft", "trial_ended")


@router.patch("/super/clubs/{club_id}")
async def patch_club(
    club_id: str,
    data: ClubUpdate,
    current_user: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    org = await db.get(
        Organisation, uuid.UUID(club_id),
        options=[selectinload(Organisation.module_subscriptions)],
    )
    if not org:
        raise HTTPException(status_code=404, detail="Club not found")

    fields = data.model_dump(exclude_unset=True)

    if "slug" in fields:
        slug = (fields["slug"] or "").lower().strip()
        if not slug:
            raise HTTPException(status_code=422, detail="Slug cannot be empty")
        clash = await db.execute(
            select(Organisation).where(Organisation.slug == slug, Organisation.id != org.id)
        )
        if clash.scalar_one_or_none():
            raise HTTPException(status_code=409, detail="Slug already in use")
        fields["slug"] = slug

    if "name" in fields:
        name = (fields["name"] or "").strip()
        if not name:
            raise HTTPException(status_code=422, detail="Name cannot be empty")
        fields["name"] = name

    if "subscription_status" in fields:
        if fields["subscription_status"] not in ALL_STATUSES:
            raise HTTPException(status_code=422, detail=f"Status must be one of: {', '.join(ALL_STATUSES)}")

    # Switching invoicing OFF for a club that pays by invoice moves it back to
    # card, or the renewal job would go on invoicing a club that can no longer
    # see the option. The period already paid runs to its end and an invoice
    # still open stays payable; nothing is voided or removed.
    if "invoice_billing_enabled" in fields:
        if fields["invoice_billing_enabled"] is None:
            fields.pop("invoice_billing_enabled")
        elif not fields["invoice_billing_enabled"] and (org.billing_method or "card") == "invoice":
            org.billing_method = "card"
            org.billing_method_changed_at = _datetime.now(_timezone.utc)

    if fields.get("billing_cycle") is not None and fields["billing_cycle"] not in ALL_BILLING_CYCLES:
        raise HTTPException(status_code=422, detail=f"Billing cycle must be one of: {', '.join(ALL_BILLING_CYCLES)}")

    if "comms_tier" in fields and fields["comms_tier"] is not None:
        if fields["comms_tier"] not in comms_limits.TIERS:
            raise HTTPException(status_code=422,
                                detail=f"Comms tier must be one of: {', '.join(comms_limits.TIERS)}")
    for cap_field in ("comms_sandbox_cap", "comms_production_cap", "comms_monthly_cap"):
        if fields.get(cap_field) is not None and int(fields[cap_field]) < 0:
            raise HTTPException(status_code=422, detail=f"{cap_field} must be >= 0")

    # Club General Settings (default_trial_days) lives in the general_settings blob,
    # not a column — merge it in rather than setattr.
    if "default_trial_days" in fields:
        days = fields.pop("default_trial_days")
        if days is not None and (not isinstance(days, int) or days <= 0):
            raise HTTPException(status_code=422, detail="default_trial_days must be a positive integer")
        gs = dict(org.general_settings or {})
        if days is None:
            gs.pop("default_trial_days", None)
        else:
            gs["default_trial_days"] = days
        org.general_settings = gs

    # The module-toggle UI sends module_overrides; reconcile it through the
    # per-module table (add an active row for each newly-granted module, drop the
    # row for each removed one) so the rows stay the source of truth.
    if "module_overrides" in fields:
        overrides = fields.pop("module_overrides") or []
        unknown = [m for m in overrides if m not in ALL_MODULES]
        if unknown:
            raise HTTPException(status_code=422, detail=f"Unknown modules: {', '.join(unknown)}")
        mod_subs.reconcile_held_modules(org, sorted(set(overrides)))

    # PIN is hashed, never set via the generic setattr loop below.
    if "access_pin" in fields:
        pin = (fields.pop("access_pin") or "").strip()
        if not re.fullmatch(r"\d{4}", pin):
            raise HTTPException(status_code=422, detail="PIN must be exactly 4 digits")
        org.access_pin_hash = club_lock.hash_pin(pin)

    if "password_protect_reason" in fields:
        reason = fields["password_protect_reason"]
        if reason is not None and reason not in PASSWORD_PROTECT_REASONS:
            raise HTTPException(
                status_code=422,
                detail=f"password_protect_reason must be one of: {', '.join(PASSWORD_PROTECT_REASONS)}",
            )

    if fields.get("password_protected") is True:
        if not org.access_pin_hash:
            raise HTTPException(status_code=422, detail="Set a 4-digit PIN first")
        if not org.password_protected:
            org.password_protected_at = _datetime.now(_timezone.utc)
            org.password_protected_by = current_user.id
        # Default to 'draft' when Super Admin turns it on without picking a reason.
        if "password_protect_reason" not in fields:
            fields["password_protect_reason"] = org.password_protect_reason or "draft"
    elif fields.get("password_protected") is False:
        fields.setdefault("password_protect_reason", None)

    for key, value in fields.items():
        setattr(org, key, value)

    await db.commit()
    await db.refresh(org, attribute_names=["module_subscriptions"])
    return _club_payload(org)


# ─── BetterComms sending-tier requests (super admin) ──────────────────────────

async def _comms_request_out(db: AsyncSession, r: CommsLimitRequest, org: Organisation) -> dict:
    """A tier request enriched with the club's live deliverability + current tier,
    so the super admin can judge the ask on the same screen."""
    metrics = await comms_limits.deliverability_metrics(db, org.id)
    return {
        "id": str(r.id),
        "organisation_id": str(org.id),
        "club_name": org.name,
        "club_slug": org.slug,
        "current_tier": getattr(org, "comms_tier", None) or "sandbox",
        "requested_tier": r.requested_tier,
        "requested_cap": r.requested_cap,
        "reason": r.reason,
        "status": r.status,
        "requested_at": r.requested_at.isoformat() if r.requested_at else None,
        "decided_at": r.decided_at.isoformat() if r.decided_at else None,
        "decision_note": r.decision_note,
        "metrics": metrics,
        "breaker_reason": comms_limits.breaker_reason(metrics),
    }


@router.get("/super/comms/requests")
async def list_comms_requests(
    status: str = "pending",
    _: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(CommsLimitRequest, Organisation).join(
        Organisation, Organisation.id == CommsLimitRequest.organisation_id)
    if status and status != "all":
        stmt = stmt.where(CommsLimitRequest.status == status)
    stmt = stmt.order_by(CommsLimitRequest.requested_at.desc()).limit(200)
    rows = (await db.execute(stmt)).all()
    return [await _comms_request_out(db, r, org) for r, org in rows]


class CommsRequestDecision(BaseModel):
    daily_limit: Optional[int] = None   # optional explicit cap on approve
    note: Optional[str] = None


@router.post("/super/comms/requests/{request_id}/approve")
async def approve_comms_request(
    request_id: str,
    data: CommsRequestDecision,
    user: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    """Approve a tier lift: move the club to production (with an optional explicit
    daily cap) and close the request."""
    req = await db.get(CommsLimitRequest, uuid.UUID(request_id))
    if not req:
        raise HTTPException(status_code=404, detail="Request not found")
    if req.status != "pending":
        raise HTTPException(status_code=409, detail=f"Request already {req.status}")
    org = await db.get(Organisation, req.organisation_id)
    if not org:
        raise HTTPException(status_code=404, detail="Club not found")
    org.comms_tier = comms_limits.TIER_PRODUCTION
    # An explicit approved cap becomes this club's production-tier override.
    cap = data.daily_limit if data.daily_limit is not None else req.requested_cap
    if cap is not None:
        org.comms_production_cap = max(0, int(cap))
    req.status = "approved"
    req.decided_by = user.id
    req.decided_at = _datetime.now(_timezone.utc)
    req.decision_note = (data.note or "").strip() or None
    await db.commit()
    return {"status": "approved", "comms_tier": org.comms_tier,
            "comms_production_cap": org.comms_production_cap}


@router.post("/super/comms/requests/{request_id}/deny")
async def deny_comms_request(
    request_id: str,
    data: CommsRequestDecision,
    user: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    req = await db.get(CommsLimitRequest, uuid.UUID(request_id))
    if not req:
        raise HTTPException(status_code=404, detail="Request not found")
    if req.status != "pending":
        raise HTTPException(status_code=409, detail=f"Request already {req.status}")
    req.status = "denied"
    req.decided_by = user.id
    req.decided_at = _datetime.now(_timezone.utc)
    req.decision_note = (data.note or "").strip() or None
    await db.commit()
    return {"status": "denied"}


@router.post("/super/clubs/{club_id}/comms/reinstate")
async def reinstate_comms(
    club_id: str,
    data: CommsRequestDecision,
    _: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    """Lift a suspension (breaker trip): move the club back to production sending.
    The metrics that tripped it stay in history; the super admin owns the call."""
    org = await db.get(Organisation, uuid.UUID(club_id))
    if not org:
        raise HTTPException(status_code=404, detail="Club not found")
    org.comms_tier = comms_limits.TIER_PRODUCTION
    await db.commit()
    return {"status": "ok", "comms_tier": org.comms_tier}


@router.get("/super/comms/rates")
async def get_comms_rates(
    _: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    """The live AWS per-second ceiling + our pacing rate, plus the per-club tier
    defaults (all super-admin managed)."""
    from app.services import platform_settings as ps
    rates = await ps.get_ses_rates(db)
    tier_defaults = await ps.get_comms_tier_defaults(db)
    return {**rates, "tier_defaults": tier_defaults}


class CommsRatesIn(BaseModel):
    aws_max_send_rate: Optional[int] = None   # AWS's granted per-second ceiling
    send_rate: Optional[int] = None           # our pacing rate (must stay < ceiling)
    aws_daily_quota: Optional[int] = None      # AWS's granted daily ceiling
    daily_send_limit: Optional[int] = None     # our practical daily max (≤ AWS daily)
    # Per-club tier defaults (used when a club has no own override).
    sandbox_daily_default: Optional[int] = None
    production_daily_default: Optional[int] = None
    monthly_default: Optional[int] = None


@router.patch("/super/comms/rates")
async def update_comms_rates(
    data: CommsRatesIn,
    _: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    """Set the AWS ceilings, our practical limits, and/or the per-club tier
    defaults. Our send rate must stay strictly below the AWS per-second ceiling,
    and our daily limit at or below the AWS daily ceiling — the update is rejected
    otherwise."""
    from app.services import platform_settings as ps
    try:
        rates = await ps.update_ses_rates(
            db, aws_max_send_rate=data.aws_max_send_rate, send_rate=data.send_rate,
            aws_daily_quota=data.aws_daily_quota, daily_send_limit=data.daily_send_limit)
        tier_defaults = await ps.update_comms_tier_defaults(
            db, sandbox_daily=data.sandbox_daily_default,
            production_daily=data.production_daily_default, monthly=data.monthly_default)
        return {**rates, "tier_defaults": tier_defaults}
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))


# ─── Per-module subscription management (super admin) ─────────────────────────

async def _load_club_with_subs(db: AsyncSession, club_id: str) -> Organisation:
    org = await db.get(
        Organisation, uuid.UUID(club_id),
        options=[selectinload(Organisation.module_subscriptions)],
    )
    if not org:
        raise HTTPException(status_code=404, detail="Club not found")
    return org


def _validate_module(module_key: str) -> None:
    """Validate a billable module key (BetterAdmin = admin, not its members)."""
    if module_key not in BILLABLE_MODULES:
        raise HTTPException(status_code=422, detail=f"Unknown module: {module_key}")


def _core_needed_message(org, module_key: str, *, own_club: bool) -> str | None:
    """Why an ADD-ON trial can't start right now, or None when it can.

    Every add-on is switched off while BetterStats (Core) isn't live
    (``org_entitled_modules``), so a trial started then would do nothing and would
    still use up the club's one trial of that module. Core itself is never blocked
    here. The message names the way out: a fresh Core trial when Core is still
    eligible for one, else a Core subscription. ``own_club`` picks the wording for
    the club's own admin versus a super admin acting on somebody else's club."""
    from app.auth.modules import (
        MODULE_CORE, BILLABLE_MODULE_NAMES, account_plan_status, org_core_live,
    )
    if module_key == MODULE_CORE or org_core_live(org):
        return None
    core = next((r for r in account_plan_status(org) if r["module"] == MODULE_CORE), None)
    name = BILLABLE_MODULE_NAMES.get(module_key, module_key)
    if core and core.get("trial_eligible"):
        fix = "start a BetterStats trial" if own_club else "start a new BetterStats trial (or reset it first)"
    else:
        fix = "subscribe to BetterStats" if own_club else "restore BetterStats (subscribe, or Reset it to make it eligible for a new trial)"
    return (f"{name} can't run until BetterStats is live, so its trial hasn't been started "
            f"(it would use up the trial with nothing to show for it). First {fix}.")


class TrialStart(BaseModel):
    # All optional: start defaults to now, end to start + days, days to the club's
    # Club General Settings default_trial_days.
    start: Optional[_datetime] = None
    end: Optional[_datetime] = None
    days: Optional[int] = None


@router.post("/super/clubs/{club_id}/modules/{module_key}/trial")
async def start_module_trial(
    club_id: str,
    module_key: str,
    body: TrialStart,
    _: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    """Start (or restart) a trial for one module. Prefills start = now and
    end = start + the club's default trial length unless overridden."""
    _validate_module(module_key)
    org = await _load_club_with_subs(db, club_id)
    blocked = _core_needed_message(org, module_key, own_club=False)
    if blocked:
        raise HTTPException(status_code=409, detail=blocked)
    if body.days is not None and body.days <= 0:
        raise HTTPException(status_code=422, detail="days must be a positive integer")
    if body.start and body.end and body.end <= body.start:
        raise HTTPException(status_code=422, detail="Trial end must be after the start")
    # Use the global default trial length unless the caller overrides days/end.
    from app.services import platform_settings as ps
    days = body.days or await ps.get_default_trial_days(db)
    mod_subs.start_trial_billing(org, module_key, start=body.start, end=body.end, days=days)
    await db.commit()
    await db.refresh(org, attribute_names=["module_subscriptions"])
    # A new trial is a strong engagement signal (see engagement._engagement's
    # per-module upsell calc) — move the deal and rescore the club now rather
    # than waiting for the nightly sweep, same as approve_module_request below.
    _sync_club_to_crm(org.id, crm_trigger="trial_started")
    return _club_payload(org)


class ModuleUpdate(BaseModel):
    status: Optional[str] = None
    renewal_date: Optional[_date] = None
    trial_ends_at: Optional[_datetime] = None


def _cascade_core_to_addons(org, *, now, remove: bool) -> list:
    """Cascade a Core (BetterStats) cancel/remove to every add-on the club
    holds — Core is the prerequisite for the whole platform (see
    org_entitled_modules), so a super admin cancelling or removing Core takes
    every add-on with it. ``remove`` deletes the add-on rows (Core was removed
    outright); otherwise each held add-on billable module is set to cancelled.
    Only touches modules the club actually holds a row for, so it never mints a
    spurious cancelled row. Deliberately NOT triggered on a PAUSE — a pause is a
    reversible hold, and the Core-is-required read gate already disables every
    add-on while Core is paused, with the rows preserved so they return on
    reactivation. Returns the billable add-on keys it affected."""
    from app.auth.modules import BILLABLE_MODULES, MODULE_CORE as _CORE, STATUS_CANCELLED, billing_key_for
    present = {billing_key_for(s.module_key) for s in (org.module_subscriptions or [])}
    affected = []
    for bk in BILLABLE_MODULES:
        if bk == _CORE or bk not in present:
            continue
        if remove:
            mod_subs.remove_billing(org, bk, now=now)
        else:
            mod_subs.set_status_billing(org, bk, STATUS_CANCELLED, now=now)
        affected.append(bk)
    return affected


@router.patch("/super/clubs/{club_id}/modules/{module_key}")
async def patch_module_subscription(
    club_id: str,
    module_key: str,
    body: ModuleUpdate,
    _: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    """Change one module's status (e.g. convert a trial to active, pause, cancel)
    and/or its renewal date, or extend a trial's end."""
    _validate_module(module_key)
    org = await _load_club_with_subs(db, club_id)
    fields = body.model_dump(exclude_unset=True)
    if "status" in fields and fields["status"] not in ALL_STATUSES:
        raise HTTPException(status_code=422, detail=f"Status must be one of: {', '.join(ALL_STATUSES)}")
    now = _datetime.now(_timezone.utc)
    # Setting an add-on Active by hand (the club paid by bank transfer): unless
    # the Super Admin sent a renewal date, it renews on the club's BetterStats
    # renewal date, so the whole club renews together, and the response says
    # what that part-year is worth so the right amount is collected. A date that
    # WAS sent (even null) is the Super Admin's own choice and is never replaced;
    # a module that is already paid keeps its date.
    from app.auth.modules import MODULE_CORE as _CORE_KEY, PAID_STATUSES as _PAID, STATUS_ACTIVE as _ACTIVE
    proration = None
    if (fields.get("status") == _ACTIVE and "renewal_date" not in fields and module_key != _CORE_KEY
            and not any(s.status in _PAID for s in (org.module_subscriptions or [])
                        if billing_key_for(s.module_key) == module_key)):
        proration = mod_subs.align_to_core_renewal(org, module_key)
        if proration["aligned"]:
            fields["renewal_date"] = _date.fromisoformat(proration["renewal_date"])
    # Apply to every member of the billable module (BetterAdmin moves as one).
    if "status" in fields:
        mod_subs.set_status_billing(
            org, module_key, fields["status"],
            renewal_date=fields["renewal_date"] if "renewal_date" in fields else ...,
            now=now,
        )
        # Cancelling Core cancels every add-on the club holds (Core is the
        # platform prerequisite). Not on pause — see _cascade_core_to_addons.
        from app.auth.modules import MODULE_CORE as _CORE, STATUS_CANCELLED
        if module_key == _CORE and fields["status"] == STATUS_CANCELLED:
            _cascade_core_to_addons(org, now=now, remove=False)
    elif "renewal_date" in fields:
        mod_subs.set_status_billing(
            org, module_key,
            next((s.status for s in (org.module_subscriptions or [])
                  if billing_key_for(s.module_key) == module_key), "active"),
            renewal_date=fields["renewal_date"], now=now,
        )
    if "trial_ends_at" in fields:
        mod_subs.set_trial_end_billing(org, module_key, fields["trial_ends_at"], now=now)
    await db.commit()
    await db.refresh(org, attribute_names=["module_subscriptions"])
    payload = _club_payload(org)
    if proration is not None:
        payload["proration"] = proration
    return payload


@router.delete("/super/clubs/{club_id}/modules/{module_key}")
async def remove_module_subscription(
    club_id: str,
    module_key: str,
    _: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    """Drop a module entirely (delete its subscription row(s)). Removing Core
    (BetterStats) removes every add-on the club holds too — Core is the
    platform prerequisite (see _cascade_core_to_addons / org_entitled_modules)."""
    _validate_module(module_key)
    org = await _load_club_with_subs(db, club_id)
    if not mod_subs.remove_billing(org, module_key):
        raise HTTPException(status_code=404, detail="Module not held by this club")
    from app.auth.modules import MODULE_CORE as _CORE, STATUS_CANCELLED
    if module_key == _CORE:
        now = _datetime.now(_timezone.utc)
        _cascade_core_to_addons(org, now=now, remove=True)
        # A club with NO Core row is read as a legacy club and fails open
        # (org_core_live), which switched its public site and every tool back
        # on the moment Core was reset. Leave a Core row with no trial history
        # instead: it reads as never trialled (so the club is eligible for a
        # fresh trial, from its own admin or through self-serve) while Core
        # stays not-live until that trial actually starts.
        mod_subs.upsert_subscription(org, _CORE, status=STATUS_CANCELLED, now=now)
    await db.commit()
    await db.refresh(org, attribute_names=["module_subscriptions"])
    return _club_payload(org)


# ─── Primary / owner admin reassignment ──────────────────────────────────────

@router.get("/super/clubs/{club_id}/admins")
async def list_club_admins(
    club_id: str,
    _: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    """The club's admins (for the primary-admin picker), primary flagged."""
    rows = (await db.execute(
        select(ClubMembership, User)
        .join(User, User.id == ClubMembership.user_id)
        .where(ClubMembership.club_id == uuid.UUID(club_id), ClubMembership.role == "club_admin")
        .order_by(ClubMembership.is_primary_admin.desc(), ClubMembership.created_at.asc())
    )).all()
    return [
        {
            "user_id": str(u.id),
            "username": u.username,
            "display_name": u.display_name,
            "is_primary_admin": bool(m.is_primary_admin),
        }
        for m, u in rows
    ]


class PrimaryAdminSet(BaseModel):
    user_id: str


@router.put("/super/clubs/{club_id}/primary-admin")
async def super_set_primary_admin(
    club_id: str,
    body: PrimaryAdminSet,
    _: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    """Super admin assigns a club's primary/owner admin."""
    from app.services.memberships import set_primary_admin
    try:
        await set_primary_admin(db, uuid.UUID(club_id), uuid.UUID(body.user_id))
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    await db.commit()
    _queue_admin_contact_sync(uuid.UUID(club_id))
    return {"ok": True}


@router.get("/primary-admin")
async def get_primary_admin_info(
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """The club's admins and whether the caller may reassign the primary admin.
    Drives the club-side 'transfer primary admin' control."""
    me = (await db.execute(
        select(ClubMembership).where(ClubMembership.user_id == current_user.id)
    )).scalar_one_or_none()
    is_super = bool(me and me.role == "super_admin")
    if not is_super and not (me and me.club_id == club.id and me.role == "club_admin"):
        raise HTTPException(status_code=403, detail="Club admins only")
    rows = (await db.execute(
        select(ClubMembership, User)
        .join(User, User.id == ClubMembership.user_id)
        .where(ClubMembership.club_id == club.id, ClubMembership.role == "club_admin")
        .order_by(ClubMembership.is_primary_admin.desc(), ClubMembership.created_at.asc())
    )).all()
    return {
        "can_transfer": bool(is_super or (me and me.is_primary_admin and me.club_id == club.id)),
        "admins": [
            {
                "user_id": str(u.id),
                "username": u.username,
                "display_name": u.display_name,
                "is_primary_admin": bool(m.is_primary_admin),
                "is_me": u.id == current_user.id,
            }
            for m, u in rows
        ],
    }


@router.post("/primary-admin/transfer")
async def transfer_primary_admin(
    body: PrimaryAdminSet,
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """The current primary admin hands the role to another club_admin in their club."""

    m = (await db.execute(
        select(ClubMembership).where(ClubMembership.user_id == current_user.id)
    )).scalar_one_or_none()
    is_super = bool(m and m.role == "super_admin")
    if not is_super and not (m and m.club_id == club.id and m.is_primary_admin):
        raise HTTPException(status_code=403, detail="Only the club's primary admin can transfer this")
    from app.services.memberships import set_primary_admin
    try:
        await set_primary_admin(db, club.id, uuid.UUID(body.user_id))
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    await db.commit()
    _queue_admin_contact_sync(club.id)
    return {"ok": True}


# ─── Account / plan status (Phase 19) ──────────────────────────────────────────

@router.get("/account/plan", dependencies=[Depends(require_full_admin())])
async def get_account_plan(
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """The club's own Account page: per-module status (Subscribed / In Trial /
    Trial Expired / Never Trialed) plus whether starting a trial or requesting
    a subscription is currently a valid action — the self-serve mirror of the
    Super Admin module editor, over the same org_module_subscriptions data.
    ``is_primary_admin`` lets the frontend explain why Subscribe is disabled
    for a non-primary admin (create_module_request enforces the same rule
    server-side regardless — this is purely so the button doesn't look broken).
    ``billing_checkout_enabled`` gates the in-progress invoicing / Stripe
    checkout build — see platform_settings.billing_checkout_enabled_for_org
    (the platform default, unless this specific club has its own override)
    and the comment on submitSubscribe in AdminAccount.jsx."""
    from app.auth.modules import account_plan_status
    from app.services import platform_settings as ps

    m = (await db.execute(
        select(ClubMembership).where(ClubMembership.user_id == current_user.id)
    )).scalar_one_or_none()
    is_primary_admin = bool(m and (m.role == "super_admin" or m.is_primary_admin))

    outstanding = (await db.execute(
        select(ModuleActionRequest).where(
            ModuleActionRequest.organisation_id == club.id,
            ModuleActionRequest.status == "outstanding",
        )
    )).scalars().all()
    pending_by_module: dict[str, list[str]] = {}
    for r in outstanding:
        pending_by_module.setdefault(r.module_key, []).append(r.kind)

    modules = account_plan_status(club)
    for row in modules:
        row["pending_requests"] = sorted(pending_by_module.get(row["module"], []))

    return {
        "modules": modules,
        "is_primary_admin": is_primary_admin,
        "billing_checkout_enabled": await ps.billing_checkout_enabled_for_org(db, club),
        # Drives the "redeem a discount code ahead of your renewal" box on
        # the Account page — see routers/discount_coupons.py's /redeem.
        "stripe_subscription_active": bool(club.stripe_subscription_id),
        # Drives the Payment Methods panel — a club with no Stripe Customer
        # yet (never checked out) has nothing to manage there. Just a
        # presence flag, never the raw id itself.
        "stripe_customer_id": bool(club.stripe_customer_id),
        # Pay by invoice (migration 308) — 'card' or 'invoice'. The Account
        # page reads the rest from /club-admin/billing/invoice-billing.
        "billing_method": club.billing_method or "card",
        # Whether a Super Admin has offered this club invoice billing (All
        # Clubs). Off by default — the Account page shows no invoicing option.
        "invoice_billing_enabled": bool(club.invoice_billing_enabled),
        # Any club admin (not only the primary) may elect invoice billing and
        # ask for an invoice; the invoice itself always goes to the primary.
        "is_club_admin": bool(m and m.role in ("club_admin", "super_admin")),
    }


# ─── Per-account UI preferences (migration 204) ──────────────────────────────
# A small namespaced JSON bag on the user row so a super admin's UI choices
# survive across sessions and devices (localStorage is per-browser only). Any
# logged-in admin may read/write their OWN prefs; a namespace is an opaque
# top-level key (e.g. 'crm_stage_filters'). The PATCH shallow-merges by
# namespace — send {namespace: value} to set it, {namespace: null} to clear it.
class UiPrefsPatch(BaseModel):
    prefs: dict = {}


@router.get("/account/ui-prefs")
async def get_ui_prefs(current_user: User = Depends(get_current_user)):
    return {"prefs": current_user.ui_preferences or {}}


@router.patch("/account/ui-prefs")
async def patch_ui_prefs(
    data: UiPrefsPatch,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    current = dict(current_user.ui_preferences or {})
    for key, value in (data.prefs or {}).items():
        if value is None:
            current.pop(key, None)
        else:
            current[key] = value
    # Reassign (not mutate) so SQLAlchemy detects the JSONB change.
    current_user.ui_preferences = current
    await db.commit()
    return {"prefs": current}


# ─── Own profile (v9.144.2) ──────────────────────────────────────────────────
# The public trial asks for first name and email only. Last name, display name
# and mobile are offered afterwards on the dashboard as a prompt the new admin
# can fill in or close (``ui_preferences.profile_nudge == "pending"``, set at
# self-serve registration), never as a gate. Any logged-in user may read and
# change their OWN details here; username (the login) is not editable.
PROFILE_NUDGE_KEY = "profile_nudge"


def _own_profile(user: User) -> dict:
    return {
        "username": user.username,
        "email": user.email,
        "first_name": user.first_name or "",
        "last_name": user.last_name or "",
        "display_name": user.display_name or "",
        "mobile_number": user.mobile_number or "",
        "nudge": (user.ui_preferences or {}).get(PROFILE_NUDGE_KEY) == "pending",
    }


class OwnProfilePatch(BaseModel):
    first_name: str | None = None
    last_name: str | None = None
    display_name: str | None = None
    mobile_number: str | None = None
    # Close the dashboard prompt without changing anything.
    dismiss_nudge: bool = False


@router.get("/account/profile")
async def get_own_profile(current_user: User = Depends(get_current_user)):
    return _own_profile(current_user)


@router.patch("/account/profile")
async def patch_own_profile(
    data: OwnProfilePatch,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    from app.services import admin_identity
    sent = data.model_fields_set
    errors: dict[str, str] = {}
    if "first_name" in sent and not (data.first_name or "").strip():
        errors["first_name"] = "First name can't be blank"
    if "display_name" in sent and not (data.display_name or "").strip():
        errors["display_name"] = "Display name can't be blank"
    mobile = (data.mobile_number or "").strip()
    if "mobile_number" in sent and mobile and not admin_identity.mobile_valid(mobile):
        errors["mobile_number"] = (
            "Enter a valid Australian mobile number, or an international number starting with +"
        )
    if errors:
        raise HTTPException(status_code=422, detail={"errors": errors})
    if "first_name" in sent:
        current_user.first_name = data.first_name.strip()
    if "last_name" in sent:
        current_user.last_name = (data.last_name or "").strip() or None
    if "display_name" in sent:
        current_user.display_name = data.display_name.strip()
    if "mobile_number" in sent:
        current_user.mobile_number = mobile or None
    # Saving or closing both retire the prompt; it never comes back by itself.
    prefs = dict(current_user.ui_preferences or {})
    if prefs.pop(PROFILE_NUDGE_KEY, None) is not None:
        current_user.ui_preferences = prefs
    await db.commit()
    await db.refresh(current_user)
    return _own_profile(current_user)


@router.post("/modules/{module_key}/start-trial")
async def start_own_module_trial(
    module_key: str,
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Self-service instant trial start from the club's own Dashboard/Account
    page — same effect as a super admin approving a trial request
    (start_module_trial below), but skips the queue entirely. Any club_admin
    may start a trial for their own club, same authorization
    create_module_request already grants a trial request (no primary-admin
    gate — that only applies to a paid subscribe)."""
    _validate_module(module_key)
    m = (await db.execute(
        select(ClubMembership).where(ClubMembership.user_id == current_user.id)
    )).scalar_one_or_none()
    is_super = bool(m and m.role == "super_admin")
    if not is_super and not (m and m.club_id == club.id and m.role == "club_admin"):
        raise HTTPException(status_code=403, detail="Only a club admin can start a trial")

    from app.auth.modules import account_plan_status
    row = next((r for r in account_plan_status(club) if r["module"] == module_key), None)
    if row is not None and row.get("trial_blocked_reason") == "core_not_live":
        raise HTTPException(status_code=409, detail=_core_needed_message(club, module_key, own_club=True))
    if row is None or not row["trial_eligible"]:
        raise HTTPException(status_code=409, detail="This module isn't eligible for a trial")

    from app.services import platform_settings as ps
    days = await ps.get_default_trial_days(db)
    mod_subs.start_trial_billing(club, module_key, days=days)
    await db.commit()
    await db.refresh(club, attribute_names=["module_subscriptions"])
    # Same signal-strength reasoning as start_module_trial / create_module_request's
    # trial branch — a trial actually starting always forces Hot(100)+Lead.
    _sync_club_to_crm(club.id, crm_trigger="trial_started")
    return {"ok": True}


async def _cancel_stripe_subscription_if_nothing_held(club) -> None:
    """Call after removing a club's last held module — mod_subs.remove_billing
    is DB-only (no Stripe call), so left alone club.stripe_subscription_id
    dangles: Stripe keeps billing a subscription the app no longer shows
    anything held on, AND the Account page's checkout stays routed into the
    "add modules to an already-live subscription" branch (no coupon support)
    instead of falling back to a normal new-signup checkout. Shared by the
    self-service cancel and the super-admin cancel-request approval — both are
    real "cancel a paid subscription" actions."""
    from app.auth.modules import account_plan_status
    if any(r["status"] == "subscribed" for r in account_plan_status(club)):
        return
    if not club.stripe_subscription_id:
        return
    try:
        await stripe_client.cancel_subscription(club.stripe_subscription_id)
    except (stripe_client.StripeNotConfigured, stripe_error.InvalidRequestError):
        club.stripe_subscription_id = None  # nothing configured, or Stripe already considers it gone
    except stripe_error.StripeError:
        _logging.getLogger(__name__).exception(
            "Could not cancel Stripe subscription %s for org %s — leaving it in place for manual follow-up",
            club.stripe_subscription_id, club.id,
        )
    else:
        club.stripe_subscription_id = None


class ModuleCancelIn(BaseModel):
    confirm: str = ""


@router.post("/modules/{module_key}/cancel")
async def cancel_own_module(
    module_key: str,
    body: ModuleCancelIn,
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Self-service instant cancellation from the club's own Account page.
    Unlike starting a trial, only the club's primary admin may cancel a paid
    subscription (mirrors the primary-admin gate on requesting one). Cancelling
    Core (BetterStats) cancels every currently-subscribed module for the club,
    not just Core, since Core is the base every other module depends on — the
    UI's own confirmation copy says as much. Requires the literal string
    "confirm" (case-insensitive), checked server-side too since this is an
    instant, not-reversible-from-the-club-side action."""
    _validate_module(module_key)
    if body.confirm.strip().lower() != "confirm":
        raise HTTPException(status_code=422, detail='Type "confirm" to cancel')

    m = (await db.execute(
        select(ClubMembership).where(ClubMembership.user_id == current_user.id)
    )).scalar_one_or_none()
    is_super = bool(m and m.role == "super_admin")
    if not is_super:
        if not (m and m.club_id == club.id and m.role == "club_admin" and m.is_primary_admin):
            raise HTTPException(status_code=403, detail="Only the club's primary admin can cancel a subscription")
        # A club on invoice billing had it arranged by BetterCricket, so a
        # change to what it holds goes through us too (see billing.py's
        # _require_super_for_invoicing).
        if (club.billing_method or "card") == "invoice":
            raise HTTPException(
                status_code=403,
                detail="Your club pays by invoice, which BetterCricket manages. Contact support@bettersports.com.au to cancel a module.",
            )

    from app.auth.modules import account_plan_status, MODULE_CORE
    row = next((r for r in account_plan_status(club) if r["module"] == module_key), None)
    if row is None or row["status"] != "subscribed":
        raise HTTPException(status_code=409, detail="This module isn't currently subscribed")

    now = _datetime.now(_timezone.utc)
    targets = [module_key]
    if module_key == MODULE_CORE:
        # Cancelling Core tears down the whole platform, so cancel every module
        # the club currently HOLDS — a paid subscription OR a live trial. A
        # trial add-on would otherwise linger as a row (disabled by the
        # Core-is-required gate but never actually cancelled); include it here
        # so nothing is left behind.
        targets = [r["module"] for r in account_plan_status(club) if r["status"] in ("subscribed", "trial")]
    for key in targets:
        mod_subs.remove_billing(club, key, now=now)
    await _cancel_stripe_subscription_if_nothing_held(club)

    from app.services.audit_log import log_activity
    await log_activity(
        db, org_id=club.id, user_id=current_user.id,
        action="self_service_cancel_module", target_type="organisation", target_id=str(club.id),
        details={"module_key": module_key, "cancelled": targets},
    )
    await db.commit()
    await db.refresh(club, attribute_names=["module_subscriptions"])
    # 'subscription_cancelled' only fires (per the configured automation rule)
    # if this cancel left NOTHING billable held — cancelling one of several
    # modules shouldn't demote a deal that's still live for everything else
    # the club holds.
    _sync_club_to_crm(club.id, crm_trigger="subscription_cancelled")
    return {"ok": True, "cancelled": targets}


# ─── Module action requests — the trial/subscription queue ────────────────────

_REQUEST_KINDS = ("trial", "subscribe", "cancel")


def _request_payload(r: ModuleActionRequest, *, org_name=None, requester=None, completer=None) -> dict:
    return {
        "id": str(r.id),
        "organisation_id": str(r.organisation_id),
        "club_name": org_name,
        "module_key": r.module_key,
        "module_name": BILLABLE_MODULE_NAMES.get(r.module_key, r.module_key),
        "kind": r.kind,
        "status": r.status,
        "source": r.source,
        "note": r.note,
        "requested_by": requester,
        "requested_at": r.requested_at.isoformat() if r.requested_at else None,
        "completed_by": completer,
        "completed_at": r.completed_at.isoformat() if r.completed_at else None,
    }


class ModuleRequestIn(BaseModel):
    module_key: str
    kind: str = "trial"
    note: Optional[str] = None


@router.post("/module-requests", status_code=201)
async def create_module_request(
    body: ModuleRequestIn,
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """A club admin requests a trial / subscription / cancellation for a module.
    Any club_admin may request a trial or a cancellation; only the club's primary
    admin may request a paid subscription (financial authority gate). The request is
    queued for a super admin — it does not change entitlement on its own."""
    if body.module_key not in BILLABLE_MODULES:
        raise HTTPException(status_code=422, detail=f"Unknown module: {body.module_key}")
    if body.kind not in _REQUEST_KINDS:
        raise HTTPException(status_code=422, detail=f"kind must be one of: {', '.join(_REQUEST_KINDS)}")

    m = (await db.execute(
        select(ClubMembership).where(ClubMembership.user_id == current_user.id)
    )).scalar_one_or_none()
    is_super = bool(m and m.role == "super_admin")
    if not is_super:
        if not (m and m.club_id == club.id and m.role == "club_admin"):
            raise HTTPException(status_code=403, detail="Only a club admin can request module changes")
        if body.kind == "subscribe" and not m.is_primary_admin:
            raise HTTPException(
                status_code=403,
                detail="Only the club's primary admin can request a paid subscription",
            )

    # One outstanding request per (club, module, kind) — return the existing one.
    existing = (await db.execute(
        select(ModuleActionRequest).where(
            ModuleActionRequest.organisation_id == club.id,
            ModuleActionRequest.module_key == body.module_key,
            ModuleActionRequest.kind == body.kind,
            ModuleActionRequest.status == "outstanding",
        )
    )).scalar_one_or_none()
    if existing is not None:
        return _request_payload(existing, org_name=club.name, requester=current_user.username)

    req = ModuleActionRequest(
        organisation_id=club.id,
        module_key=body.module_key,
        kind=body.kind,
        status="outstanding",
        source="app",
        note=(body.note or None),
        requested_by=current_user.id,
    )
    db.add(req)
    # Best-effort: surface the interest on the linked CRM club too. Never
    # blocks the request.
    if body.kind in ("trial", "subscribe"):
        try:
            from app.models.db import MarketingClub
            mc = (await db.execute(
                select(MarketingClub).where(MarketingClub.existing_org_id == club.id)
            )).scalar_one_or_none()
            if mc is not None:
                wanted = set(mc.requested_trial_modules or []) | {body.module_key}
                mc.requested_trial_modules = sorted(wanted)
        except Exception:
            pass
    # Uniform club→BetterCricket request telemetry (the same helper the
    # BetterComms tier request uses), so every ask is tracked.
    ev = await club_requests.add_request_event(
        db, org_id=club.id, request_type="module_request",
        summary=f"{club.name} requests {body.kind} of {body.module_key}",
        detail={"module_key": body.module_key, "kind": body.kind, "note": body.note},
        source="app", requested_by=current_user.id,
        ref_table="module_action_requests", ref_id=req.id)
    await db.commit()
    if body.kind == "trial":
        # A club asking for a trial itself is as strong a signal as being put on
        # one — force the same Hot(100)+Lead treatment (start_module_trial /
        # approve_module_request give it at the grant end; this is the ask end).
        _sync_club_to_crm(club.id, crm_trigger="trial_requested")
    await db.refresh(req)
    return _request_payload(req, org_name=club.name, requester=current_user.username)


@router.get("/module-requests")
async def list_my_module_requests(
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """This club's module requests (newest first) so the club can see their status."""
    rows = (await db.execute(
        select(ModuleActionRequest)
        .where(ModuleActionRequest.organisation_id == club.id)
        .order_by(ModuleActionRequest.requested_at.desc())
        .limit(100)
    )).scalars().all()
    return [_request_payload(r, org_name=club.name) for r in rows]


@router.get("/super/module-requests")
async def list_module_requests(
    status: Optional[str] = None,
    _: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    """The full super-admin queue, newest first, optionally filtered by status."""
    Requester = _orm_aliased(User)
    Completer = _orm_aliased(User)
    q = (
        select(ModuleActionRequest, Organisation.name, Requester.username, Completer.username)
        .join(Organisation, Organisation.id == ModuleActionRequest.organisation_id)
        .outerjoin(Requester, Requester.id == ModuleActionRequest.requested_by)
        .outerjoin(Completer, Completer.id == ModuleActionRequest.completed_by)
        .order_by(ModuleActionRequest.requested_at.desc())
        .limit(300)
    )
    if status:
        q = q.where(ModuleActionRequest.status == status)
    rows = (await db.execute(q)).all()
    return [
        _request_payload(r, org_name=org_name, requester=ru, completer=cu)
        for r, org_name, ru, cu in rows
    ]


@router.get("/super/module-requests/count")
async def count_module_requests(
    _: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    n = (await db.execute(
        select(func.count()).select_from(ModuleActionRequest)
        .where(ModuleActionRequest.status == "outstanding")
    )).scalar_one()
    return {"outstanding": int(n or 0)}


@router.get("/super/comms/requests/count")
async def count_comms_requests(
    _: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    """Pending tier-lift requests + clubs currently suspended by the breaker —
    the badge on the super-admin 'Comms limits' nav entry."""
    pending = (await db.execute(
        select(func.count()).select_from(CommsLimitRequest)
        .where(CommsLimitRequest.status == "pending")
    )).scalar_one()
    suspended = (await db.execute(
        select(func.count()).select_from(Organisation)
        .where(Organisation.comms_tier == "suspended")
    )).scalar_one()
    return {"pending": int(pending or 0), "suspended": int(suspended or 0),
            "total": int((pending or 0) + (suspended or 0))}


class RequestApproval(BaseModel):
    # Optional overrides; a trial defaults to start = now, end = now + the club's
    # default trial length.
    start: Optional[_datetime] = None
    end: Optional[_datetime] = None
    days: Optional[int] = None
    renewal_date: Optional[_date] = None


@router.post("/super/module-requests/{request_id}/approve")
async def approve_module_request(
    request_id: str,
    body: RequestApproval,
    current_user: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    """Action a request: a trial creates the trial (start defaults to now), a
    subscribe sets the module active, a cancel drops it. Marks the request completed."""
    req = await db.get(ModuleActionRequest, uuid.UUID(request_id))
    if req is None:
        raise HTTPException(status_code=404, detail="Request not found")
    if req.status != "outstanding":
        raise HTTPException(status_code=409, detail="Request already actioned")
    org = await db.get(
        Organisation, req.organisation_id,
        options=[selectinload(Organisation.module_subscriptions)],
    )
    if org is None:
        raise HTTPException(status_code=404, detail="Club not found")
    now = _datetime.now(_timezone.utc)
    result_sub = None
    if req.kind == "trial":
        if body.start and body.end and body.end <= body.start:
            raise HTTPException(status_code=422, detail="Trial end must be after the start")
        blocked = _core_needed_message(org, req.module_key, own_club=False)
        if blocked:
            raise HTTPException(status_code=409, detail=blocked)
        from app.services import platform_settings as ps
        days = body.days or await ps.get_default_trial_days(db)
        subs = mod_subs.start_trial_billing(
            org, req.module_key, start=body.start, end=body.end, days=days, now=now,
        )
        result_sub = subs[0] if subs else None
    elif req.kind == "subscribe":
        subs = mod_subs.set_status_billing(
            org, req.module_key, "active",
            renewal_date=body.renewal_date if body.renewal_date is not None else ...,
            now=now,
        )
        result_sub = subs[0] if subs else None
    elif req.kind == "cancel":
        mod_subs.remove_billing(org, req.module_key, now=now)
        await _cancel_stripe_subscription_if_nothing_held(org)
    await db.flush()
    req.status = "completed"
    req.completed_by = current_user.id
    req.completed_at = now
    if result_sub is not None:
        req.result_subscription_id = result_sub.id
    await db.commit()
    # Move the deal to match the new paid/trial split. A trial approval is
    # put-on-a-trial in every sense a direct grant is (start_module_trial
    # above); a subscribe approval is a genuine conversion (CRM deal -> Won);
    # a cancel only demotes the deal if the org is left holding nothing
    # billable at all.
    _sync_club_to_crm(
        org.id,
        crm_trigger=("subscription_won" if req.kind == "subscribe"
                    else "subscription_cancelled" if req.kind == "cancel"
                    else "trial_started" if req.kind == "trial" else None))
    await db.refresh(org, attribute_names=["module_subscriptions"])
    return {"ok": True, "club": _club_payload(org)}


@router.post("/super/module-requests/{request_id}/dismiss")
async def dismiss_module_request(
    request_id: str,
    current_user: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    req = await db.get(ModuleActionRequest, uuid.UUID(request_id))
    if req is None:
        raise HTTPException(status_code=404, detail="Request not found")
    if req.status != "outstanding":
        raise HTTPException(status_code=409, detail="Request already actioned")
    req.status = "dismissed"
    req.completed_by = current_user.id
    req.completed_at = _datetime.now(_timezone.utc)
    await db.commit()
    return {"ok": True}


@router.post("/super/clubs/{club_id}/archive")
async def archive_club(
    club_id: str,
    current_user: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    """Soft-delete: what the Super Admin "Delete" button actually calls now.
    Sets archived_at only — no row anywhere is touched or removed, so this is
    fully reversible via /restore. Deliberately doesn't touch is_active (an
    archived club's public site is expected to already read as offline via
    archived_at wherever that matters; restoring shouldn't silently flip a
    state the admin didn't touch themselves)."""
    org = await db.get(Organisation, uuid.UUID(club_id))
    if not org:
        raise HTTPException(status_code=404, detail="Club not found")
    if org.archived_at is not None:
        return {"status": "already_archived", "id": club_id}
    org.archived_at = _datetime.now(_timezone.utc)
    # Any super admin currently "acting as" this club stops the moment it's
    # archived, rather than leaving active_club_id dangling on an archived
    # row — get_current_club/_build_me now also guard against this, but
    # clearing it here means a later /restore doesn't silently resume acting
    # as it without the admin explicitly switching back.
    await db.execute(
        _text("UPDATE users SET active_club_id = NULL WHERE active_club_id = :cid"),
        {"cid": club_id},
    )
    from app.services.audit_log import log_activity
    await log_activity(
        db, org_id=org.id, user_id=current_user.id,
        action="archive_club", target_type="organisation", target_id=club_id,
        details={"name": org.name},
    )
    # The club leaves every BetterComms campaign it is in now, not at the next ten-minute pass, so the
    # Recipients tab never shows an email still scheduled for a club that has just been archived. In a
    # savepoint: a campaign problem must never stop a club being archived, and the pass stops it anyway.
    stopped = 0
    try:
        from app.services import comms_sequences
        await db.flush()
        async with db.begin_nested():
            stopped = await comms_sequences.stop_archived_enrolments(db, org_id=org.id)
    except Exception:  # noqa: BLE001
        _logging.getLogger(__name__).exception("archive_club: could not stop campaign runs for %s", club_id)
    await db.commit()
    return {"status": "archived", "id": club_id, "campaign_runs_stopped": stopped}


@router.post("/super/clubs/{club_id}/restore")
async def restore_club(
    club_id: str,
    current_user: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    org = await db.get(Organisation, uuid.UUID(club_id))
    if not org:
        raise HTTPException(status_code=404, detail="Club not found")
    if org.archived_at is None:
        return {"status": "not_archived", "id": club_id}
    org.archived_at = None
    from app.services.audit_log import log_activity
    await log_activity(
        db, org_id=org.id, user_id=current_user.id,
        action="restore_club", target_type="organisation", target_id=club_id,
        details={"name": org.name},
    )
    await db.commit()
    return {"status": "restored", "id": club_id}


@router.get("/super/clubs/{club_id}/merge-preview")
async def preview_club_merge(
    club_id: str,
    target_id: str,
    _: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    """Cheap counts for the confirm dialog before an actual merge — how much
    of `club_id` (source) would move vs collide-and-merge into `target_id`."""
    try:
        source_uuid, target_uuid = uuid.UUID(club_id), uuid.UUID(target_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid club id")
    source_org = await db.get(Organisation, source_uuid)
    target_org = await db.get(Organisation, target_uuid)
    if not source_org or not target_org:
        raise HTTPException(status_code=404, detail="Club not found")

    counts = {}
    for label, table in (("seasons", "seasons"), ("grades", "grades"), ("players", "players")):
        counts[f"{label}_total"] = (await db.execute(
            _text(
                f"SELECT COUNT(*) FROM {table} t "
                + ("WHERE t.organisation_id = :sid" if table != "grades"
                   else "JOIN seasons s ON s.id = t.season_id WHERE s.organisation_id = :sid")
            ),
            {"sid": str(source_uuid)},
        )).scalar_one()
    games_total = (await db.execute(
        _text(
            "SELECT COUNT(*) FROM games g JOIN grades gr ON gr.id = g.grade_id "
            "JOIN seasons s ON s.id = gr.season_id WHERE s.organisation_id = :sid"
        ),
        {"sid": str(source_uuid)},
    )).scalar_one()
    return {
        "source_org": {"id": str(source_org.id), "name": source_org.name},
        "target_org": {"id": str(target_org.id), "name": target_org.name},
        **counts,
        "games_total": games_total,
    }


@router.post("/super/clubs/{club_id}/merge-into/{target_id}")
async def merge_club(
    club_id: str,
    target_id: str,
    current_user: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    """Bulk-reassign a club merger's synced history: `club_id` (the SOURCE —
    e.g. a temp org synced just to pull in a since-merged predecessor club's
    PlayHQ/CA history) is folded into `target_id` (the real, ongoing club),
    then archived. See services/org_merge.py for the full mechanics and its
    documented reversibility limits — this is not a fully-undoable operation
    the way archive/restore is."""
    try:
        source_uuid, target_uuid = uuid.UUID(club_id), uuid.UUID(target_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid club id")

    from app.services.org_merge import merge_organisation
    try:
        result = await merge_organisation(db, source_uuid, target_uuid, current_user)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return result


@router.post("/super/clubs/{club_id}/repair-merge-stats")
async def repair_club_merge_stats(
    club_id: str,
    current_user: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    """Retroactively fix player_season_stats/player_season_grade_stats rows
    left pointing at a now-archived predecessor org's season/grade by an
    earlier run of merge-into (see services/org_merge.py, which now does this
    repoint automatically for any NEW merge — this endpoint is for a club
    merged before that fix shipped). Safe to run on any club; a no-op if
    there's nothing to repair."""
    try:
        org_uuid = uuid.UUID(club_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid club id")

    from app.services.org_merge import repair_organisation_merge_stats
    return await repair_organisation_merge_stats(db, org_uuid, current_user)


@router.delete("/super/clubs/{club_id}")
async def delete_club(
    club_id: str,
    _: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    """Permanent hard delete — kept as a lower-level capability (e.g. for
    purging a long-archived club later) but no longer what the "Delete"
    button in SuperClubs.jsx calls; that now archives (see archive_club
    above). Requires the club to already be archived, as a speed bump against
    ever hitting this by accident on a live club.

    Fixed FK cascade drift on legacy per-game/per-player stat tables
    (migration 142 — partnerships_game_id_fkey and siblings weren't actually
    ON DELETE CASCADE in the live schema despite the ORM model saying so,
    which made this 500 on any club with real synced data)."""
    org = await db.get(Organisation, uuid.UUID(club_id))
    if not org:
        raise HTTPException(status_code=404, detail="Club not found")
    if org.archived_at is None:
        raise HTTPException(
            status_code=409,
            detail="Archive the club first (this permanently destroys its data and is not reversible).",
        )

    # Stripe customer (external, best-effort — never block the DB purge): deleting
    # it also cancels any subscription. A missing/already-deleted customer is fine.
    if org.stripe_customer_id:
        try:
            await stripe_client.delete_customer(org.stripe_customer_id)
        except Exception:  # noqa: BLE001
            _logging.getLogger(__name__).exception("delete_club: could not delete Stripe customer for org %s", club_id)

    # Shared purge: deletes the org (FK ON DELETE CASCADE handles seasons/grades/
    # games/players/stats/memberships/subscriptions), cleans the org-keyed no-FK
    # tables, and deletes the club's own admin user login(s) — only those whose
    # sole membership was this club (never a super admin / multi-club user).
    # marketing_clubs.existing_org_id is ON DELETE SET NULL, so the Club
    # Directory row is kept. Same helper the CRM test-club purge uses.
    from app.services import crm as crm_service
    await crm_service.hard_delete_registered_club(db, club_id)
    await db.commit()
    return {"status": "deleted", "id": club_id}


# ---------------------------------------------------------------------------
# Super admin — user management
# ---------------------------------------------------------------------------

class UserCreate(BaseModel):
    username: str
    password: str
    display_name: Optional[str] = None
    # Both optional: a super admin creating an account on someone's behalf
    # often has neither yet, and login is by username regardless. An email is
    # what puts a club admin on BetterCricket's internal admin contact list
    # (services/admin_contact_list.py), so an account created without one waits
    # for a later edit to get there. Validated the same way patch_user does —
    # format only, never checked for uniqueness (users.email stopped being
    # DB-unique at migration 145).
    email: Optional[str] = None
    mobile_number: Optional[str] = None
    club_id: str
    role: str = "club_admin"


@router.get("/super/users")
async def list_users(
    _: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(User, ClubMembership, Organisation)
        .join(ClubMembership, ClubMembership.user_id == User.id, isouter=True)
        .join(Organisation, Organisation.id == ClubMembership.club_id, isouter=True)
        .order_by(User.username)
    )
    rows = result.all()
    return [
        {
            "id": str(r.User.id),
            "username": r.User.username,
            "display_name": r.User.display_name,
            "email": r.User.email,
            "mobile_number": r.User.mobile_number,
            "role": r.ClubMembership.role if r.ClubMembership else None,
            "club_name": r.Organisation.name if r.Organisation else None,
            "club_id": str(r.ClubMembership.club_id) if r.ClubMembership else None,
            "is_primary_admin": bool(r.ClubMembership.is_primary_admin) if r.ClubMembership else False,
            "last_login_at": r.User.last_login_at.isoformat() if r.User.last_login_at else None,
            "locked": r.User.locked_until is not None,
        }
        for r in rows
    ]


@router.get("/super/onboarding-requests")
async def list_onboarding_requests(
    _: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    """Every club onboarding enquiry from the marketing Contact form, newest first."""
    result = await db.execute(
        select(ClubOnboardingRequest).order_by(ClubOnboardingRequest.created_at.desc())
    )
    return [
        {
            "id": str(r.id),
            "name": r.name,
            "club": r.club,
            # The CA organisation guid behind the club name when the enquirer
            # picked their club from the search, and how the name was arrived
            # at ('search' | 'manual'). Both null on an enquiry that predates
            # the search field.
            "club_org_id": r.club_org_id,
            "club_source": r.club_source,
            "email": r.email,
            "phone": r.phone,
            "association": r.association,
            "grades": r.grades,
            "storage": r.storage,
            "timeline": r.timeline,
            "club_url": r.club_url,
            "message": r.message,
            "role": r.role,
            "founded_year": r.founded_year,
            "playhq_status": r.playhq_status,
            "has_historical": r.has_historical,
            "interests": r.interests,
            "heard_about": r.heard_about,
            "contact_method": r.contact_method,
            "status": r.status,
            "created_at": r.created_at.isoformat() if r.created_at else None,
            "source": r.source,
            # First-party visitor id (same one the Usage Breadcrumbs page keys
            # on) so staff can jump from an enquiry to the page-view journey
            # that led to it.
            "visitor_id": r.visitor_id,
        }
        for r in result.scalars().all()
    ]


@router.get("/super/webinar-registrations")
async def list_webinar_registrations(
    _: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    """Everyone registered for the webinar, newest first, with the campaign
    each registration came from.

    Deliberately a separate list from the onboarding enquiries above: somebody
    who signed up to watch a demo has not asked to be onboarded, and putting a
    hundred of them in front of the staff who work that queue would bury the
    clubs who did ask. The UTM columns are what make this reconcilable against
    Meta's own attributed numbers — the two will not match, since Meta counts
    on a 7-day click window.
    """
    from sqlalchemy import text as _text
    rows = (await db.execute(_text("""
        SELECT id, event_key, name, first_name, last_name, email, club, phone, role,
               utm_source, utm_medium, utm_campaign, utm_content, utm_term,
               click_id, click_source, referrer, landing_path,
               visitor_id, email_sent, email_error,
               reminder_sent_at, reminder_error,
               streamyard_id, streamyard_error, created_at
          FROM webinar_registrations
         ORDER BY created_at DESC
         LIMIT 5000
    """))).mappings().all()
    return [
        {
            **{k: v for k, v in row.items()
               if k not in ("id", "created_at", "reminder_sent_at")},
            "id": str(row["id"]),
            "created_at": row["created_at"].isoformat() if row["created_at"] else None,
            "reminder_sent_at": (
                row["reminder_sent_at"].isoformat() if row["reminder_sent_at"] else None
            ),
        }
        for row in rows
    ]


@router.post("/super/webinar-reminders")
async def send_webinar_reminders_now(
    _: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    """Send the day-of reminder now, rather than waiting for the hourly sweep.

    The escape hatch, not the mechanism — `jobs/scheduler.send_webinar_reminders`
    is what normally does this. It exists because the reminder has exactly one
    chance to be useful: if the sweep is missed on the night (a restart landing
    on the wrong minute, the window arithmetic being wrong about a timezone),
    there is no second run that matters.

    Runs the SAME `webinar.send_reminders`, so the two cannot disagree about
    who has already had one — and because the claim is on the row, pressing
    this after the sweep has run emails nobody twice.
    """
    from app.services import webinar as _webinar
    return await _webinar.send_reminders(db)


@router.post("/super/webinar-streamyard-sync")
async def sync_webinar_streamyard_now(
    _: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    """Push every registrant StreamYard does not have yet, now.

    The register route pushes each one as it arrives and the hourly upkeep pass
    catches up anything it missed, so this exists for the two cases where an
    hour is too long to wait: the registrations taken BEFORE the push was
    built, and a run of failures somebody has just fixed at the StreamYard end.

    Runs the SAME `webinar.sync_streamyard`, and a row already pushed is
    skipped before any request is made — so pressing it twice registers nobody
    twice and costs nothing.
    """
    from app.services import webinar as _webinar
    return await _webinar.sync_streamyard(db)


class WebinarRegistrationPatch(BaseModel):
    name: Optional[str] = None


@router.patch("/super/webinar-registrations/{registration_id}")
async def patch_webinar_registration(
    registration_id: str,
    body: WebinarRegistrationPatch,
    _: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    """Correct a registrant's name.

    THIS EXISTS BECAUSE A SKIP HAS TO BE FIXABLE. StreamYard's own form has
    first name and last name as two separate REQUIRED fields and refuses a
    blank surname outright (a 400, verified against the live endpoint), while
    ours asks for one Name — so somebody who typed a single word cannot be
    pushed, and `streamyard.push_registration` records that rather than
    inventing a surname to sit beside their chat messages in front of everyone
    watching. Without a way to correct the name, the reason could never stop
    being true and the row was stuck for good.

    `sync_streamyard` deliberately retries a previously-skipped row, so
    correcting the name here and pressing Push is the whole loop.

    ONLY THE NAME. The email is the identity these rows fold on
    (`(event_key, lower(email))`) and is what StreamYard's own idempotency
    keys on, so letting it be edited would separate our row from the
    registration it already made at their end. The campaign fields are the
    record of where the registration came from and are not ours to rewrite.
    """
    from sqlalchemy import text as _text
    from app.services import streamyard as _streamyard, webinar as _webinar

    if body.name is None:
        raise HTTPException(status_code=422, detail="Nothing to change.")
    name = (body.name or "").strip()
    if not name:
        raise HTTPException(status_code=422, detail="A name is required.")

    try:
        _uuid = uuid.UUID(registration_id)
    except (ValueError, AttributeError, TypeError):
        raise HTTPException(status_code=404, detail="Registration not found.")

    # The halves move with it, or the row would still push the OLD name —
    # `push_to_streamyard` prefers them over splitting `name`, which is the
    # whole point of them. Split here because a staff correction is one typed
    # string, and a pair derived that way is better than a stale one: it is
    # what somebody just looked at the row and wrote.
    first, last = _streamyard.split_name(name)
    updated = (await db.execute(_text("""
        UPDATE webinar_registrations
           SET name = :name, first_name = :first, last_name = :last,
               updated_at = NOW()
         WHERE id = CAST(:id AS uuid)
        RETURNING id
    """), {"id": str(_uuid),
           "name": _webinar._clip(name, _webinar.MAX_LENGTHS["name"]),
           "first": _webinar._clip(first, _webinar.MAX_LENGTHS["name"]),
           "last": _webinar._clip(last, _webinar.MAX_LENGTHS["name"])})).first()
    if not updated:
        await db.rollback()
        raise HTTPException(status_code=404, detail="Registration not found.")
    await db.commit()
    return {"ok": True, "name": name}


_ONBOARDING_STATUSES = {"new", "contacted", "onboarded", "closed"}


class OnboardingStatusIn(BaseModel):
    status: str


@router.patch("/super/onboarding-requests/{request_id}")
async def update_onboarding_request(
    request_id: uuid.UUID,
    payload: OnboardingStatusIn,
    _: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    """Move an enquiry through the follow-up states (new, contacted, onboarded, closed)."""
    status_value = (payload.status or "").strip().lower()
    if status_value not in _ONBOARDING_STATUSES:
        raise HTTPException(status_code=422, detail="Unknown status.")
    row = await db.get(ClubOnboardingRequest, request_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Request not found.")
    row.status = status_value
    await db.commit()
    return {"ok": True, "status": status_value}


@router.delete("/super/onboarding-requests/{request_id}")
async def delete_onboarding_request(
    request_id: uuid.UUID,
    _: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    """Remove a junk/duplicate/spam enquiry from the onboarding list."""
    row = await db.get(ClubOnboardingRequest, request_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Request not found.")
    await db.delete(row)
    await db.commit()
    return {"ok": True}


# ─── Unpause requests (password-protected trial-ended pages) ─────────────────
# The queue behind a lapsed-trial club's public "email me for access" form —
# see routers/clubs.py POST /clubs/{slug}/request-unpause. This is the sales-
# conversion lead list: Super Admin actions a request and opens a conversation
# with the requester directly (their email is right there on the row).

_UNPAUSE_STATUSES = {"pending", "actioned", "dismissed"}


@router.get("/super/unpause-requests")
async def list_unpause_requests(
    status: str | None = None,
    _: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    q = select(ClubUnpauseRequest, Organisation).join(
        Organisation, Organisation.id == ClubUnpauseRequest.organisation_id
    )
    if status and status in _UNPAUSE_STATUSES:
        q = q.where(ClubUnpauseRequest.status == status)
    q = q.order_by(ClubUnpauseRequest.created_at.desc()).limit(500)
    rows = (await db.execute(q)).all()
    return [
        {
            "id": str(r.id),
            "organisation_id": str(org.id),
            "club_name": org.name,
            "club_slug": org.slug,
            "email": r.email,
            "message": r.message,
            "status": r.status,
            "created_at": r.created_at.isoformat() if r.created_at else None,
            "actioned_at": r.actioned_at.isoformat() if r.actioned_at else None,
        }
        for r, org in rows
    ]


class UnpauseRequestStatusIn(BaseModel):
    status: str


@router.patch("/super/unpause-requests/{request_id}")
async def update_unpause_request(
    request_id: uuid.UUID,
    payload: UnpauseRequestStatusIn,
    current_user: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    """Move a request through the follow-up states (pending, actioned, dismissed)."""
    status_value = (payload.status or "").strip().lower()
    if status_value not in _UNPAUSE_STATUSES:
        raise HTTPException(status_code=422, detail="Unknown status.")
    row = await db.get(ClubUnpauseRequest, request_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Request not found.")
    row.status = status_value
    if status_value != "pending":
        row.actioned_at = _datetime.now(_timezone.utc)
        row.actioned_by = current_user.id
    else:
        row.actioned_at = None
        row.actioned_by = None
    await db.commit()
    return {"ok": True, "status": status_value}


@router.post("/super/users", status_code=201)
async def create_user(
    data: UserCreate,
    _: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    username = data.username.lower().strip()
    if not username or len(username) < 3 or len(username) > 32:
        raise HTTPException(status_code=422, detail="Username must be 3-32 characters")

    existing = await db.execute(select(User).where(User.username == username))
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="Username already taken")

    if len(data.password) < 10:
        raise HTTPException(status_code=422, detail="Password must be at least 10 characters")

    email = (data.email or "").strip().lower()
    if email and not _INVITE_EMAIL_RE.match(email):
        raise HTTPException(status_code=422, detail="That doesn't look like a valid email address")
    mobile = _clean_mobile(data.mobile_number)

    role = data.role if data.role in ("super_admin", "club_admin", "sales") else "club_admin"

    if role == "sales":
        # A 'sales' membership only ever makes sense against the platform's
        # own outreach org (Sales Workspace's require_sales_or_super checks
        # the ROLE, not the club — but a real cricket club's own admin list
        # is not where an internal sales rep account belongs, and reusing
        # the outreach org keeps this consistent with how it already anchors
        # BetterComms' directory sends — see services/marketing_org.py).
        from app.services.marketing_org import get_outreach_org
        outreach = await get_outreach_org(db)
        if outreach is None:
            raise HTTPException(
                status_code=422,
                detail="No outreach organisation is configured — designate one from BetterComms first",
            )
        club = outreach
    else:
        club = await db.get(Organisation, uuid.UUID(data.club_id))
        if not club:
            raise HTTPException(status_code=404, detail="Club not found")

    user = User(
        username=username,
        password_hash=_hash_password(data.password),
        display_name=data.display_name,
        email=email or None,
        mobile_number=mobile,
    )
    db.add(user)
    await db.flush()

    membership = ClubMembership(club_id=club.id, user_id=user.id, role=role)
    db.add(membership)
    await db.flush()
    # The first club_admin of a club is its primary/owner admin.
    if membership.role == "club_admin":
        from app.services.memberships import ensure_primary_admin
        await ensure_primary_admin(db, club.id)
    await db.commit()
    if membership.role == "club_admin":
        _queue_admin_contact_sync(club.id)

    return {"id": str(user.id), "username": user.username, "email": user.email,
            "mobile_number": user.mobile_number, "club_id": str(club.id),
            "role": membership.role}


class PasswordReset(BaseModel):
    new_password: str


@router.post("/super/users/{user_id}/reset-password")
async def reset_password(
    user_id: str,
    data: PasswordReset,
    _: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    if len(data.new_password) < 10:
        raise HTTPException(status_code=422, detail="Password must be at least 10 characters")

    user = await db.get(User, uuid.UUID(user_id))
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    user.password_hash = _hash_password(data.new_password)
    user.failed_login_count = 0
    user.locked_until = None
    await db.commit()
    return {"status": "password_reset"}


@router.post("/super/users/{user_id}/send-password-reset")
async def super_send_password_reset_link(
    user_id: str,
    current_user: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    """Super-admin twin of send_password_reset_link: email any club user a reset
    link instead of typing a password for them (reset_password above sends no
    email at all). Names the club the account belongs to."""
    row = await db.execute(
        _text(
            "SELECT u.id, u.email, u.display_name, u.username, cm.club_id "
            "FROM users u LEFT JOIN club_memberships cm ON cm.user_id = u.id "
            "WHERE u.id = :uid"
        ),
        {"uid": user_id},
    )
    target = row.mappings().first()
    if not target:
        raise HTTPException(404, "User not found")
    if not target["email"]:
        raise HTTPException(400, "This user has no email address on file to send a reset link to")
    club = await db.get(Organisation, target["club_id"]) if target["club_id"] else None
    if not club:
        raise HTTPException(400, "This user is not attached to a club")

    await _issue_and_send_password_reset(
        db, club=club, actor_id=current_user.id, target=target, action="send_password_reset_link",
    )
    return {"status": "sent"}


async def _super_admin_count(db: AsyncSession) -> int:
    res = await db.execute(
        select(func.count()).select_from(ClubMembership).where(ClubMembership.role == "super_admin")
    )
    return res.scalar() or 0


class UserUpdate(BaseModel):
    username: Optional[str] = None
    display_name: Optional[str] = None
    email: Optional[str] = None
    mobile_number: Optional[str] = None
    role: Optional[str] = None
    club_id: Optional[str] = None


@router.patch("/super/users/{user_id}")
async def patch_user(
    user_id: str,
    data: UserUpdate,
    current_user: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    user = await db.get(User, uuid.UUID(user_id))
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    fields = data.model_dump(exclude_unset=True)

    if "username" in fields:
        username = (fields["username"] or "").lower().strip()
        if len(username) < 3 or len(username) > 32:
            raise HTTPException(status_code=422, detail="Username must be 3-32 characters")
        clash = await db.execute(
            select(User).where(User.username == username, User.id != user.id)
        )
        if clash.scalar_one_or_none():
            raise HTTPException(status_code=409, detail="Username already taken")
        user.username = username

    if "display_name" in fields:
        user.display_name = (fields["display_name"] or "").strip() or None

    if "email" in fields:
        email = (fields["email"] or "").strip().lower()
        # Optional, and stays that way: create_user collects an email now, but
        # it doesn't demand one, and every account made before it did has none.
        if email and not _INVITE_EMAIL_RE.match(email):
            raise HTTPException(status_code=422, detail="That doesn't look like a valid email address")
        user.email = email or None

    if "mobile_number" in fields:
        # Format-only, same as the per-club Users page — not required to be unique.
        user.mobile_number = _clean_mobile(fields["mobile_number"])

    membership_res = await db.execute(
        select(ClubMembership).where(ClubMembership.user_id == user.id)
    )
    membership = membership_res.scalar_one_or_none()

    new_role = fields.get("role")
    if new_role is not None and new_role not in ("super_admin", "club_admin", "sales"):
        raise HTTPException(status_code=422, detail="Role must be super_admin, club_admin or sales")

    # Block removing the last super admin via a role demotion.
    if (
        new_role == "club_admin"
        and membership
        and membership.role == "super_admin"
        and await _super_admin_count(db) <= 1
    ):
        raise HTTPException(status_code=400, detail="Cannot demote the last super admin")

    if new_role == "sales":
        # A 'sales' membership always anchors to the outreach org — see
        # create_user's own comment above — regardless of whatever club_id
        # the edit form's (unrelated) dropdown happens to be showing.
        from app.services.marketing_org import get_outreach_org
        outreach = await get_outreach_org(db)
        if outreach is None:
            raise HTTPException(
                status_code=422,
                detail="No outreach organisation is configured — designate one from BetterComms first",
            )
        if membership:
            membership.club_id = outreach.id
        else:
            membership = ClubMembership(club_id=outreach.id, user_id=user.id, role="sales")
            db.add(membership)
    elif "club_id" in fields:
        club = await db.get(Organisation, uuid.UUID(fields["club_id"]))
        if not club:
            raise HTTPException(status_code=404, detail="Club not found")
        if membership:
            membership.club_id = club.id
        else:
            membership = ClubMembership(
                club_id=club.id,
                user_id=user.id,
                role=new_role or "club_admin",
            )
            db.add(membership)

    if new_role is not None and membership:
        membership.role = new_role

    await db.commit()
    # A role change is one of the ways someone BECOMES a club admin, so it syncs
    # too — without this the list would only ever pick up admins created as
    # admins, and quietly miss anyone promoted from club_member.
    if membership and membership.role == "club_admin":
        _queue_admin_contact_sync(membership.club_id)
    return {
        "id": str(user.id),
        "username": user.username,
        "display_name": user.display_name,
        "email": user.email,
        "mobile_number": user.mobile_number,
        "role": membership.role if membership else None,
        "club_id": str(membership.club_id) if membership else None,
    }


@router.delete("/super/users/{user_id}")
async def delete_user(
    user_id: str,
    current_user: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    user = await db.get(User, uuid.UUID(user_id))
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    if user.id == current_user.id:
        raise HTTPException(status_code=400, detail="You cannot delete your own account")

    membership_res = await db.execute(
        select(ClubMembership).where(ClubMembership.user_id == user.id)
    )
    membership = membership_res.scalar_one_or_none()
    if membership and membership.role == "super_admin" and await _super_admin_count(db) <= 1:
        raise HTTPException(status_code=400, detail="Cannot delete the last super admin")

    # club_memberships FK to users ON DELETE CASCADE — removed automatically.
    await db.delete(user)
    await db.commit()
    return {"status": "deleted", "id": user_id}


# ---------------------------------------------------------------------------
# Player Sync Requests
# ---------------------------------------------------------------------------

@router.get("/sync-requests", dependencies=[Depends(require_any_cap(RUN_SYNC, MANAGE_MERGES))])
async def list_sync_requests(
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        _text("""
            SELECT
                sr.id, sr.status, sr.requester_note, sr.admin_note,
                sr.created_at, sr.resolved_at,
                p.id::text AS player_id,
                COALESCE(p.display_name_override, p.name) AS player_name,
                p.playhq_id
            FROM player_sync_requests sr
            JOIN players p ON p.id = sr.player_id
            WHERE sr.org_id = :org_id
            ORDER BY sr.created_at DESC
            LIMIT 100
        """),
        {"org_id": str(club.id)},
    )
    rows = result.mappings().all()
    return [
        {
            "id": r["id"],
            "status": r["status"],
            "requester_note": r["requester_note"],
            "admin_note": r["admin_note"],
            "created_at": r["created_at"].isoformat() if r["created_at"] else None,
            "resolved_at": r["resolved_at"].isoformat() if r["resolved_at"] else None,
            "player_id": r["player_id"],
            "player_name": r["player_name"],
            "playhq_id": r["playhq_id"],
        }
        for r in rows
    ]


class SyncRequestAction(BaseModel):
    action: str  # "approve" or "dismiss"
    admin_note: Optional[str] = None


@router.post("/sync-requests/{request_id}", dependencies=[Depends(require_cap(RUN_SYNC))])
async def action_sync_request(
    request_id: int,
    body: SyncRequestAction,
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    from datetime import datetime, timezone
    req = await db.get(PlayerSyncRequest, request_id)
    if not req or str(req.org_id) != str(club.id):
        raise HTTPException(status_code=404, detail="Request not found")
    if req.status != "pending":
        raise HTTPException(status_code=409, detail="Request already resolved")
    if body.action not in ("approve", "dismiss"):
        raise HTTPException(status_code=422, detail="action must be 'approve' or 'dismiss'")

    if body.action == "approve":
        player = await db.get(Player, req.player_id)

        # Pre-checks before approving
        warnings = []
        if not player:
            raise HTTPException(status_code=404, detail="Player no longer exists")
        if not player.playhq_id:
            warnings.append("no_phq_id")
        player_id_str = str(req.player_id)
        if player_id_str in _player_sync_running:
            return {"status": "already_running", "warnings": warnings,
                    "message": "A deep sync is already running for this player"}

        # Return warning to admin without approving yet so they can decide
        if "no_phq_id" in warnings and not body.admin_note:
            return {
                "status": "needs_confirmation",
                "warnings": warnings,
                "message": (
                    f"{player.display_name} has no PlayHQ ID linked — sync will rely on name matching only "
                    "and may miss historical games. Set their PHQ ID first (Admin → PHQ ID Match or Admin → Players), "
                    "then approve again. To proceed anyway, re-approve with any admin note."
                ),
            }

        req.admin_note = body.admin_note
        req.resolved_at = datetime.now(timezone.utc)
        req.status = "approved"
        await db.commit()

        from app.services.sync import deep_sync_player, start_sync_run, finish_sync_run
        _logger = _logging.getLogger(__name__)
        org_id_str = str(club.id)
        _player_sync_running.add(player_id_str)
        run_id = await start_sync_run(
            club.id, "player_deep", player_id=player.id,
            triggered_by_user_id=current_user.id,
        )

        async def _run_and_log():
            _logger.info(f"DeepSync: background task started for player {player_id_str}")
            try:
                result = await deep_sync_player(org_id_str, player_id_str, run_id=run_id)
                _logger.info(f"DeepSync: completed for player {player_id_str}: {result}")
                await finish_sync_run(run_id, result if isinstance(result, dict) and "error" not in result else {}, result.get("error", "") if isinstance(result, dict) else "")
            except Exception as e:
                _logger.error(f"DeepSync: FAILED for player {player_id_str}: {e}", exc_info=True)
                await finish_sync_run(run_id, {}, f"Unexpected error: {e}")
            finally:
                _player_sync_running.discard(player_id_str)
                _background_tasks.discard(asyncio.current_task())

        task = asyncio.create_task(_run_and_log())
        _background_tasks.add(task)
        return {"status": "approved", "warnings": warnings, "message": "Deep sync started in background", "run_id": str(run_id)}

    req.admin_note = body.admin_note
    req.resolved_at = datetime.now(timezone.utc)
    req.status = "dismissed"
    await db.commit()
    return {"status": "dismissed"}


# ---------------------------------------------------------------------------
# Sync runs (hard refresh + history)
# ---------------------------------------------------------------------------

# Per-org hard-refresh locks
_hard_refresh_running: set = set()


@router.post("/hard-refresh", status_code=202)
async def hard_refresh_org(
    current_user: User = Depends(require_cap(RUN_HARD_REFRESH)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Trigger a full historical re-sync of the org.

    Wipes existing game-level data (games + cascading batting / bowling /
    fielding / FOW / partnerships) and re-runs the full sync. Used after
    sync-logic changes (innings split, FOW-vs-dismissal checks, etc.) to
    rebuild from current code rather than top up.

    Only wipes games that have batting rows — PHQ-namespace shells the GR
    API returns 204 for would be unrecoverable, but those have no batting
    rows anyway so the WHERE filter is a no-op for them. Runs in the
    background; poll GET /club-admin/sync-runs/{run_id} for progress.
    """
    from app.services.sync import (
        sync_organisation, start_sync_run, finish_sync_run, update_sync_run,
        pause_sync_run, cancel_sync_run, SyncControlSignal,
    )
    from app.services.rate_limit import enforce
    org_id_str = str(club.id)

    # 1 hard-refresh per club per hour. The operation itself takes 1h+ and
    # the in-progress guard below blocks a *concurrent* second call, but
    # nothing stops a user clicking the button repeatedly during the run or
    # right after it finishes. This window covers both cases.
    # Super admins are exempt — they're the ones who need to immediately
    # retry after a failed rebuild (e.g. a transient upstream connection
    # error), and the in-progress guard already prevents a genuinely
    # concurrent double-run.
    membership = (await db.execute(
        select(ClubMembership).where(ClubMembership.user_id == current_user.id)
    )).scalar_one_or_none()
    is_super_admin = bool(membership and membership.role == "super_admin")
    if not is_super_admin:
        enforce(
            f"hard-refresh:{org_id_str}",
            limit=1,
            window_sec=3600,
            detail="Hard refresh is allowed once per hour. Try again later.",
        )

    if org_id_str in _hard_refresh_running:
        return {"status": "already_running", "org_id": org_id_str}

    run_id = await start_sync_run(club.id, "org_hard_refresh", triggered_by_user_id=current_user.id)
    _hard_refresh_running.add(org_id_str)
    _logger = _logging.getLogger(__name__)

    async def _run():
        _logger.info(f"HardRefresh: starting for org {org_id_str} (run_id={run_id})")
        # The sync asks for the club's public answers to be rebuilt as it finishes; hold the club so that run
        # starts once, after the ANALYZE below (services/public_cache.py).
        from app.services import public_cache as _public_cache
        _public_cache.hold(org_id_str)
        try:
            from app.models.db import async_session_maker
            from sqlalchemy import text as _t

            # Pre-flight probe — DON'T wipe until we've confirmed the Cricket
            # Australia scores API is actually serving match data right now.
            # The wipe below is committed before the re-pull, so if the scores
            # API is down during the re-pull the games are gone and nothing
            # restores them (the run still reports "success" because the
            # aggregate pass uses a different, healthy endpoint). That exact
            # failure wiped a club's entire game-level history once
            # (gr_matches_seen: 0 on a rebuild that had pulled 2400 games an
            # hour earlier). Probing first turns a destructive outage into a
            # harmless "try again later".
            await update_sync_run(run_id, {"progress_phase": "Checking data source", "progress_pct": 0})
            from app.services import grassroots_scores_client as _gsc
            async with async_session_maker() as s:
                probe_rows = (
                    await s.execute(
                        _t(
                            """
                            SELECT COALESCE(gr.grassroots_id, gr.id::text) AS gid
                            FROM grades gr
                            JOIN seasons se ON se.id = gr.season_id
                            WHERE se.organisation_id = :oid
                            ORDER BY se.year DESC NULLS LAST
                            LIMIT 15
                            """
                        ),
                        {"oid": org_id_str},
                    )
                ).all()
            probe_grade_ids = [row.gid for row in probe_rows if row.gid]
            if probe_grade_ids:
                source_alive = False
                for gid in probe_grade_ids:
                    try:
                        if await _gsc.get_grade_matches(gid, force=True):
                            source_alive = True
                            break
                    except Exception:
                        continue
                if not source_alive:
                    _logger.error(
                        f"HardRefresh: ABORTED for org {org_id_str} — scores API returned no "
                        f"matches for any of {len(probe_grade_ids)} probed grades; refusing to "
                        f"wipe game-level data while the upstream looks unavailable."
                    )
                    await finish_sync_run(
                        run_id,
                        {"games_wiped_pre_sync": 0},
                        "Aborted before wiping: the Cricket Australia scores API returned no "
                        "match data for any grade, so a rebuild would have left the club with "
                        "no games. Existing data was left untouched — try again later.",
                    )
                    return

            await update_sync_run(run_id, {"progress_phase": "Clearing stored games", "progress_pct": 0})
            # Wipe phase — games with batting rows whose seasons belong to this org.
            async with async_session_maker() as s:
                r = await s.execute(
                    _t(
                        """
                        DELETE FROM games
                        WHERE id IN (SELECT DISTINCT game_id FROM batting_innings)
                          AND grade_id IN (
                            SELECT gr.id FROM grades gr
                            JOIN seasons se ON se.id = gr.season_id
                            WHERE se.organisation_id = :oid
                          )
                        RETURNING id
                        """
                    ),
                    {"oid": org_id_str},
                )
                wiped = len(list(r))
                await s.commit()
                _logger.info(f"HardRefresh: wiped {wiped} games (cascades cleared all child rows) for org {org_id_str}")

            stats = await sync_organisation(org_id_str, run_id=run_id, kind="org_hard_refresh")
            stats = dict(stats or {})
            stats["games_wiped_pre_sync"] = wiped

            # Backstop — if we wiped games but the re-pull discovered no matches
            # at all, the scores API went down mid-run (the probe passed, then
            # the upstream failed). Report it as an error so it's visible and
            # retried, rather than a silent "success" masking total data loss.
            matches_seen = int(stats.get("gr_matches_seen") or 0)
            new_games = int(stats.get("gr_games_new") or 0)
            if wiped > 0 and matches_seen == 0 and new_games == 0:
                _logger.error(
                    f"HardRefresh: org {org_id_str} wiped {wiped} games but the re-pull saw 0 "
                    f"matches — scores API likely failed mid-run. Re-run when it recovers."
                )
                await finish_sync_run(
                    run_id,
                    stats,
                    f"Wiped {wiped} games but the game-level re-pull returned 0 matches — the "
                    f"Cricket Australia scores API failed mid-rebuild. Re-run Full Rebuild to "
                    f"restore the scorecards once it recovers.",
                )
            else:
                await finish_sync_run(run_id, stats)

                # Auto-generate + auto-publish yearbooks for the last 3 seasons
                # with stats. A rebuild is the signal that the club's data is
                # actually current, so this only runs on the true-success path
                # above — never on the "wiped but 0 matches came back" branch.
                # Isolated try/except: a yearbook failure must never look like
                # a sync failure (finish_sync_run has already recorded success).
                try:
                    async with async_session_maker() as s:
                        from app.routers.yearbooks import auto_generate_and_publish_recent_yearbooks
                        yb_result = await auto_generate_and_publish_recent_yearbooks(s, org_id_str, count=3)
                    _logger.info(f"HardRefresh: yearbook auto-generate for {org_id_str}: {yb_result}")
                except Exception as ye:
                    _logger.warning(f"HardRefresh: yearbook auto-generate failed for {org_id_str}: {ye}")

                # And group the club's grades into competitions, for the same
                # reason and on the same true-success branch: a rebuild rewrites
                # every grade, so this is the moment the associations behind the
                # grouping are freshest. `maybe_group_club` owns the decision and
                # never raises — a club whose remaining gap is Cricket Australia's
                # own is skipped without a single call.
                try:
                    from app.services import competition_grouping
                    grp = await competition_grouping.maybe_group_club(club.id)
                    if grp.get("ran"):
                        _logger.info(f"HardRefresh: competition grouping for {org_id_str}: {grp}")
                except Exception as ge:
                    _logger.warning(f"HardRefresh: competition grouping failed for {org_id_str}: {ge}")

            # AND RE-DERIVE THE MATCH PAIRING, for a club that has also imported
            # its CricketStatz history. A sync brings matches in on the Cricket
            # Australia side, and an imported twin of one of them has to be paired
            # to it or the club counts that match twice. A club that has imported
            # nothing does one cheap count and stops. Never raises: a pairing
            # failure must not read as a sync failure.
            try:
                from app.services import match_pairing
                from app.models.db import async_session_maker as _maker
                async with _maker() as _db:
                    pairs = await match_pairing.reconcile_org(_db, club.id)
                if pairs.get("changed"):
                    _logger.info(f"HardRefresh: match pairing for {org_id_str}: {pairs}")
            except Exception as pe:
                _logger.warning(f"HardRefresh: match pairing failed for {org_id_str}: {pe}")

            # Refresh planner statistics. A hard refresh delete+reinserts the
            # org's whole game-level dataset and rewrites player_season_stats,
            # which leaves Postgres' statistics stale until autovacuum catches
            # up. player_season_stats is a global table (every club), so a stale
            # plan makes the all-seasons leaderboard / summary scan every club's
            # rows and time out (35s → nginx 504) even though the data is fine.
            # ANALYZE is cheap next to the multi-minute rebuild and makes the
            # heavy aggregate reads snap back to ~1s immediately.
            try:
                async with async_session_maker() as s:
                    await s.execute(_t("ANALYZE"))
                    await s.commit()
                _logger.info(f"HardRefresh: ANALYZE complete for org {org_id_str}")
            except Exception as ae:
                _logger.warning(f"HardRefresh: post-sync ANALYZE failed for {org_id_str}: {ae}")
        except SyncControlSignal as sig:
            # Pause/Cancel from the Super Admin All Clubs page — not a crash.
            # The pre-sync wipe (if it ran) already committed, so a paused
            # run is safe to Continue later as a plain incremental sync (see
            # pause_sync_run's docstring) — never re-wipe on Continue.
            wiped_so_far = locals().get("wiped", 0)
            if sig.action == "pause":
                await pause_sync_run(run_id, {"games_wiped_pre_sync": wiped_so_far})
            else:
                await cancel_sync_run(run_id, {"games_wiped_pre_sync": wiped_so_far})
            _logger.info(f"HardRefresh: {sig.action} for {org_id_str}")
        except Exception as e:
            _logger.error(f"HardRefresh: failed for {org_id_str}: {e}", exc_info=True)
            await finish_sync_run(run_id, {}, f"Unexpected error: {e}")
        finally:
            _hard_refresh_running.discard(org_id_str)
            _background_tasks.discard(asyncio.current_task())
            _public_cache.release(org_id_str)

    task = asyncio.create_task(_run())
    _background_tasks.add(task)
    return {"status": "started", "run_id": str(run_id), "org_id": org_id_str}


@router.post("/backfill-aggregates")
async def backfill_aggregates(
    current_user: User = Depends(require_cap(RUN_SYNC)),
    club: Organisation = Depends(get_current_club),
):
    """Synthesise missing player_season_stats rows from per-game scorecard data.

    For (player, season) pairs that have batting / bowling / fielding rows
    but no aggregate row — typically low-volume players omitted by CA's
    Grassroots aggregate API for older seasons — insert a computed
    aggregate so career numbers add up. Lighter than a full hard-refresh.
    """
    from app.services.sync import _backfill_missing_season_stats
    inserted = await _backfill_missing_season_stats(str(club.id))
    return {"inserted": inserted, "org_id": str(club.id)}


@router.post("/public-caches/rebuild", status_code=202)
async def rebuild_public_caches(
    current_user: User = Depends(require_cap(RUN_SYNC)),
    club: Organisation = Depends(get_current_club),
):
    """Rebuild everything the club's public pages keep, now.

    The home page's boards and milestones, the Leaderboard, the Records page, the club's shared StatLab
    reports and the pages of the players the home page links to (services/public_cache.py). It runs in the
    background and visitors keep getting the old answers until each new one lands, so it is safe at any time.
    A sync, a typed game and an import already do this by themselves; this is for the club that wants it now."""
    queued = public_cache.schedule(club.id, "manual", delay=0.0)
    return {"queued": bool(queued), "status": public_cache.status(club.id)}


@router.post("/public-caches/reset", status_code=202)
async def reset_public_caches(
    current_user: User = Depends(require_super_admin),
    club: Organisation = Depends(get_current_club),
):
    """Forget the club's kept public-page answers, then build them all again (Super Admin).

    Unlike the rebuild, visitors wait for a page's first build while this runs. For a club whose kept
    answers are wrong in a way a rebuild does not fix."""
    queued = public_cache.schedule(club.id, "manual", delay=0.0, reset=True)
    return {"queued": bool(queued), "status": public_cache.status(club.id)}


class BulkPublicCacheRebuild(BaseModel):
    club_ids: list[str]


@router.post("/super/public-caches/rebuild", status_code=202)
async def rebuild_public_caches_for_clubs(
    body: BulkPublicCacheRebuild,
    _: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    """Rebuild the public-page caches of the chosen clubs, one club at a time (Super Admin, All Clubs).

    The page picks the clubs (its filters and search); this takes the ids. Only ids that are real clubs
    count; archived clubs are allowed because rebuilding one is a deliberate choice. One run at a time:
    a second request while one is going is answered `started: false` and changes nothing."""
    ids = list(dict.fromkeys(str(i) for i in (body.club_ids or [])))
    if not ids:
        raise HTTPException(status_code=422, detail="Choose at least one club.")
    if len(ids) > public_cache.MAX_BULK_CLUBS:
        raise HTTPException(status_code=422, detail=f"At most {public_cache.MAX_BULK_CLUBS} clubs at a time.")
    try:
        uuids = [uuid.UUID(i) for i in ids]
    except ValueError:
        raise HTTPException(status_code=422, detail="club_ids must be club ids.")
    found = {str(r[0]) for r in (await db.execute(
        select(Organisation.id).where(Organisation.id.in_(uuids), Organisation.workspace_kind.is_(None)))).all()}
    keep = [i for i in ids if i in found]
    if not keep:
        raise HTTPException(status_code=404, detail="None of those clubs exist.")
    started = public_cache.start_bulk(keep, "manual")
    return {"started": started, "queued": len(keep) if started else 0, "skipped": len(ids) - len(keep),
            "bulk": public_cache.bulk_status()}


class BulkPublicCacheSchedule(BaseModel):
    club_ids: list[str]
    run_at: _datetime
    label: str = ""


@router.post("/super/public-caches/schedules", status_code=201)
async def schedule_public_caches_for_clubs(
    body: BulkPublicCacheSchedule,
    current_user: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    """Schedule a rebuild of the chosen clubs' public-page caches for a later time (Super Admin, All Clubs).

    `run_at` must carry a timezone (the page sends the browser's local time as UTC), be at least a minute ahead
    and no more than 60 days. The clubs are fixed now, by id. The schedule is stored, so a restart before it is due
    loses nothing; see services/public_cache_schedule.py for how it runs."""
    from app.services import public_cache_schedule as sched
    if body.run_at.tzinfo is None:
        raise HTTPException(status_code=422, detail="run_at needs a timezone.")
    now = _datetime.now(_timezone.utc)
    if body.run_at < now + _timedelta(seconds=sched.MIN_LEAD_SECONDS):
        raise HTTPException(status_code=422, detail="Pick a time at least a minute from now.")
    if body.run_at > now + _timedelta(days=sched.MAX_LEAD_DAYS):
        raise HTTPException(status_code=422, detail=f"Pick a time within {sched.MAX_LEAD_DAYS} days.")
    ids = list(dict.fromkeys(str(i) for i in (body.club_ids or [])))
    if not ids:
        raise HTTPException(status_code=422, detail="Choose at least one club.")
    if len(ids) > public_cache.MAX_BULK_CLUBS:
        raise HTTPException(status_code=422, detail=f"At most {public_cache.MAX_BULK_CLUBS} clubs at a time.")
    try:
        uuids = [uuid.UUID(i) for i in ids]
    except ValueError:
        raise HTTPException(status_code=422, detail="club_ids must be club ids.")
    found = {str(r[0]) for r in (await db.execute(
        select(Organisation.id).where(Organisation.id.in_(uuids), Organisation.workspace_kind.is_(None)))).all()}
    keep = [i for i in ids if i in found]
    if not keep:
        raise HTTPException(status_code=404, detail="None of those clubs exist.")
    row = await sched.create(run_at=body.run_at, club_ids=keep, label=body.label, user_id=current_user.id)
    return {**row, "skipped": len(ids) - len(keep)}


@router.get("/super/public-caches/schedules", dependencies=[Depends(require_super_admin)])
async def list_public_cache_schedules():
    """Waiting and running schedules (soonest first), then the most recent finished ones."""
    from app.services import public_cache_schedule as sched
    return {"items": await sched.list_schedules()}


@router.post("/super/public-caches/schedules/{schedule_id}/cancel")
async def cancel_public_cache_schedule(
    schedule_id: str,
    current_user: User = Depends(require_super_admin),
):
    """Cancel a schedule that has not started. The row stays in the list, marked cancelled."""
    from app.services import public_cache_schedule as sched
    got = await sched.cancel(schedule_id, current_user.id)
    if got is None:
        raise HTTPException(status_code=404, detail="No such schedule.")
    if got == "not_pending":
        raise HTTPException(status_code=409, detail="That schedule has already started or finished.")
    return got


@router.get("/super/public-caches/bulk-status", dependencies=[Depends(require_super_admin)])
async def bulk_public_cache_status():
    """How far the club-by-club rebuild has got: done / total, the club being built, the last twenty results."""
    return public_cache.bulk_status()


@router.post("/super/public-caches/bulk-cancel", status_code=202, dependencies=[Depends(require_super_admin)])
async def cancel_bulk_public_cache_rebuild():
    """Stop after the club being built now. The clubs already done stay done."""
    return {"cancelled": public_cache.cancel_bulk(), "bulk": public_cache.bulk_status()}


class ClubPagePictureRequest(BaseModel):
    club_ids: list[str]


@router.post("/super/club-page-pictures", status_code=202)
async def build_club_page_pictures(
    body: ClubPagePictureRequest,
    _: User = Depends(require_super_admin),
):
    """Draw, or redraw, the picture of each chosen club's live home page (Super Admin, All Clubs).

    That picture is what trial email 01 embeds as `{{club_page_image_url}}`. The page sends the ids of
    the clubs its filters show. They are drawn one after another in the background; a club with no public
    page (archived, inactive, behind a Draft PIN) or no games yet is named in the result and skipped, never
    drawn empty. One list at a time: while one is running a second request is answered `started: false`
    with the reason and changes nothing."""
    ids = list(dict.fromkeys(str(i) for i in (body.club_ids or [])))
    if not ids:
        raise HTTPException(status_code=422, detail="Choose at least one club.")
    if len(ids) > club_page_images.MAX_MANUAL:
        raise HTTPException(status_code=422, detail=f"At most {club_page_images.MAX_MANUAL} clubs at a time.")
    try:
        ids = [str(uuid.UUID(i)) for i in ids]
    except ValueError:
        raise HTTPException(status_code=422, detail="club_ids must be club ids.")
    from app.models.db import async_session_maker
    res = await club_page_images.start_bulk(async_session_maker, ids)
    return {**res, "bulk": club_page_images.bulk_status()}


@router.get("/super/club-page-pictures/status", dependencies=[Depends(require_super_admin)])
async def club_page_pictures_status():
    """How far the current list has got: done / total, the club being drawn, and how the last sixty ended."""
    return club_page_images.bulk_status()


@router.post("/super/club-page-pictures/cancel", status_code=202, dependencies=[Depends(require_super_admin)])
async def cancel_club_page_pictures():
    """Stop after the club being drawn now. The pictures already drawn stay."""
    return {"cancelled": club_page_images.cancel_bulk(), "bulk": club_page_images.bulk_status()}


@router.get("/public-caches/status", dependencies=[Depends(require_cap(RUN_SYNC))])
async def public_caches_status(
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Whether a rebuild is waiting or running, how the last one ended, and what the club has kept."""
    return {**public_cache.status(club.id), "inventory": await public_cache.inventory(db, club.id)}


@router.get("/sync-drift", dependencies=[Depends(require_any_cap(RUN_SYNC, MANAGE_MERGES))])
async def get_sync_drift(
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Past seasons whose stored figures no longer match Cricket Australia's.

    Written by the monthly drift check (services/sync_drift.py), which is the
    only thing that looks at a club's older seasons now that the scheduled
    sync pulls recent fixtures only. An empty list is the normal answer.
    Read-only: acting on a finding means running a Full Rebuild.
    """
    from app.services import sync_drift
    findings = await sync_drift.open_findings(db, club.id)
    last_checked = (await db.execute(
        _text("SELECT MAX(checked_at) FROM sync_drift_findings WHERE organisation_id = :oid"),
        {"oid": str(club.id)},
    )).scalar()
    return {
        "findings": findings,
        "last_checked_at": last_checked.isoformat() if last_checked else None,
    }


@router.post("/sync-drift/acknowledge")
async def acknowledge_sync_drift(
    current_user: User = Depends(require_cap(RUN_SYNC)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Dismiss the drift notice without rebuilding.

    The figures still differ — this only records that someone has looked. The
    next check that finds a season clean clears it again by itself.
    """
    from app.services import sync_drift
    dismissed = await sync_drift.acknowledge(db, club.id)
    return {"dismissed": dismissed}


@router.delete("/sync-runs", dependencies=[Depends(require_cap(RUN_SYNC))])
async def clear_sync_runs(
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Delete completed/errored sync runs for this org. Preserves any currently-running rows."""
    res = await db.execute(
        _text("DELETE FROM sync_runs WHERE org_id = :oid AND status != 'running'"),
        {"oid": str(club.id)},
    )
    await db.commit()
    return {"deleted": res.rowcount}


@router.delete("/sync-requests/resolved", dependencies=[Depends(require_cap(RUN_SYNC))])
async def clear_resolved_sync_requests(
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Delete approved/dismissed player sync requests for this org. Preserves pending ones."""
    res = await db.execute(
        _text("DELETE FROM player_sync_requests WHERE org_id = :oid AND status != 'pending'"),
        {"oid": str(club.id)},
    )
    await db.commit()
    return {"deleted": res.rowcount}


@router.get("/sync-runs", dependencies=[Depends(require_any_cap(RUN_SYNC, MANAGE_MERGES))])
async def list_sync_runs(
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
    limit: int = 30,
):
    from app.models.db import SyncRun
    res = await db.execute(
        select(SyncRun)
        .where(SyncRun.org_id == club.id)
        .order_by(SyncRun.started_at.desc())
        .limit(min(limit, 100))
    )
    runs = res.scalars().all()
    return [
        {
            "id": str(r.id),
            "kind": r.kind,
            "status": r.status,
            "player_id": str(r.player_id) if r.player_id else None,
            "started_at": r.started_at.isoformat() if r.started_at else None,
            "updated_at": r.updated_at.isoformat() if r.updated_at else None,
            "completed_at": r.completed_at.isoformat() if r.completed_at else None,
            "stats": r.stats or {},
            "error": r.error,
        }
        for r in runs
    ]


@router.get("/sync-runs/{run_id}", dependencies=[Depends(require_any_cap(RUN_SYNC, MANAGE_MERGES))])
async def get_sync_run(
    run_id: str,
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    from app.models.db import SyncRun
    run = await db.get(SyncRun, uuid.UUID(run_id))
    if not run or run.org_id != club.id:
        raise HTTPException(status_code=404, detail="Sync run not found")
    return {
        "id": str(run.id),
        "kind": run.kind,
        "status": run.status,
        "player_id": str(run.player_id) if run.player_id else None,
        "started_at": run.started_at.isoformat() if run.started_at else None,
        "updated_at": run.updated_at.isoformat() if run.updated_at else None,
        "completed_at": run.completed_at.isoformat() if run.completed_at else None,
        "stats": run.stats or {},
        "error": run.error,
    }


# ---------------------------------------------------------------------------
# Sponsors
# ---------------------------------------------------------------------------

def _sponsor_dict(s: Sponsor) -> dict:
    return {
        "id": str(s.id),
        "name": s.name,
        "website_url": s.website_url,
        "logo_url": s.logo_url,
        "display_order": s.display_order,
        "tier": s.tier or sponsor_tiers.DEFAULT_TIER,
        # What the club switched by hand ({"bar": false}); absent keys follow the tier.
        "placement_overrides": sponsor_tiers.clean_overrides(s.placements) or {},
        # Where the sponsor actually shows, tier defaults with the overrides applied.
        "placements": sponsor_tiers.resolve_placements(s.tier, s.placements),
    }


@router.get("/sponsors")
async def list_sponsors(
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(Sponsor)
        .where(Sponsor.organisation_id == club.id)
        .order_by(Sponsor.display_order, Sponsor.created_at)
    )
    return [_sponsor_dict(s) for s in result.scalars().all()]


@router.get("/sponsors/settings")
async def get_sponsor_settings(
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
):
    """The tier and spot definitions the sponsors screen draws itself from, plus
    this club's own tier names."""
    return {
        **sponsor_tiers.tier_meta(),
        "tier_labels": sponsor_tiers.resolve_labels(club.sponsor_tier_labels),
    }


class SponsorSettingsPut(BaseModel):
    tier_labels: Optional[dict[str, Optional[str]]] = None


@router.put("/sponsors/settings")
async def put_sponsor_settings(
    data: SponsorSettingsPut,
    current_user: User = Depends(require_cap(MANAGE_SPONSORS)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    # Not sent leaves the names alone; sent (even empty) replaces them, and a
    # blank or stock name falls back to the stock name.
    if "tier_labels" in data.model_fields_set:
        club.sponsor_tier_labels = sponsor_tiers.clean_labels(data.tier_labels)
        await db.commit()
        await db.refresh(club)
    return {
        **sponsor_tiers.tier_meta(),
        "tier_labels": sponsor_tiers.resolve_labels(club.sponsor_tier_labels),
    }


@router.get("/sponsors/section-names")
async def get_section_names(
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
):
    """Each public section with its standard name and the club's own name and
    linked sponsor, for the Section names panel."""
    return section_names.admin_view(club.section_names)


class SectionNameEntry(BaseModel):
    name: Optional[str] = None
    sponsor_id: Optional[str] = None


class SectionNamesPut(BaseModel):
    sections: dict[str, SectionNameEntry]


@router.put("/sponsors/section-names")
async def put_section_names(
    data: SectionNamesPut,
    current_user: User = Depends(require_cap(MANAGE_SPONSORS)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Replace the club's section names with what is sent. A section left out,
    or sent with no name and no sponsor, goes back to its standard name."""
    rows = (await db.execute(
        select(Sponsor.id).where(Sponsor.organisation_id == club.id)
    )).scalars().all()
    try:
        cleaned = section_names.clean_input(
            {k: v.model_dump() for k, v in data.sections.items()}, [str(r) for r in rows],
        )
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    club.section_names = cleaned
    await db.commit()
    await db.refresh(club)
    return section_names.admin_view(club.section_names)


async def _honour_layout_view(club: Organisation, db: AsyncSession) -> dict:
    """The boards in the order the club's layout gives them, for the Honour
    Board order screen. ``customised`` says whether a layout is saved at all."""
    layout = honour_layout.clean_layout(club.honour_board_layout)
    boards = await honours_service.office_bearer_boards(
        db, club.id, include_life_members=True, layout=layout)
    return {"customised": layout is not None, "layout": layout or {}, "groups": boards["groups"]}


@router.get("/honour-board-layout")
async def get_honour_board_layout(
    current_user: User = Depends(require_cap(MANAGE_AWARDS)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Every group, role and person on the Honour Board in the order the club
    has them now, with the order the club has saved (if any)."""
    return await _honour_layout_view(club, db)


class HonourHolderLayout(BaseModel):
    sort: Optional[str] = None
    order: list[str] = []


class HonourBoardLayoutPut(BaseModel):
    groups: list[str] = []
    roles: dict[str, list[str]] = {}
    holders: dict[str, dict[str, HonourHolderLayout]] = {}


@router.put("/honour-board-layout")
async def put_honour_board_layout(
    data: HonourBoardLayoutPut,
    current_user: User = Depends(require_cap(MANAGE_AWARDS)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Replace the club's Honour Board order with what is sent. Sending nothing
    (or nothing that cleans to anything) goes back to the standard order."""
    cleaned = honour_layout.clean_layout({
        "groups": data.groups,
        "roles": data.roles,
        "holders": {g: {r: c.model_dump() for r, c in by_role.items()}
                    for g, by_role in data.holders.items()},
    })
    # sql null(), not Python None: a JSONB column given None stores the JSON
    # value null, which reads back fine but is not NULL.
    club.honour_board_layout = cleaned if cleaned is not None else _sql_null()
    await db.commit()
    await db.refresh(club)
    return await _honour_layout_view(club, db)


async def _club_sponsor_rows(db: AsyncSession, club: Organisation) -> list[Sponsor]:
    return list((await db.execute(
        select(Sponsor).where(Sponsor.organisation_id == club.id)
        .order_by(Sponsor.display_order, Sponsor.created_at)
    )).scalars().all())


async def _post_default_options(db: AsyncSession, club: Organisation) -> dict:
    """The teams and grades a sponsor can be pinned to: the club's BetterSelect
    teams if it has any, and every grade name its stats land in."""
    from app.services.club_grades import club_grade_rows
    team_rows = (await db.execute(
        select(Team.name, Team.sequence).where(Team.organisation_id == club.id, Team.is_active.is_(True))
    )).all()
    teams = [n for n, _ in sorted(team_rows, key=lambda r: (r[1] is None, r[1] or 0, natural_key(r[0])))]
    grade_rows = await club_grade_rows(db, club.id)
    grades: list[str] = []
    seen: set[str] = set()
    for g in grade_rows:
        label = post_sponsors.clean_name(g.name)
        k = post_sponsors.norm_key(label)
        if k and k not in seen:
            seen.add(k)
            grades.append(label)
    return {
        "teams": [t for t in dict.fromkeys(post_sponsors.clean_name(t) for t in teams) if t],
        "grades": sorted(grades, key=str.lower),
    }


@router.get("/sponsors/post-defaults")
async def get_post_defaults(
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """What the Post sponsors panel draws from: the teams and grades a sponsor can
    be pinned to, what is pinned, and the sponsors a post gets with nothing pinned."""
    sponsors = await _club_sponsor_rows(db, club)
    ids = [str(s.id) for s in sponsors]
    return {
        "options": await _post_default_options(db, club),
        "assignments": post_sponsors.assignments_view(club.post_sponsor_defaults, ids),
        "club_default_ids": post_sponsors.club_default_ids(sponsors),
    }


class PostDefaultsPut(BaseModel):
    teams: dict[str, list[str]] = {}
    grades: dict[str, list[str]] = {}


@router.put("/sponsors/post-defaults")
async def put_post_defaults(
    data: PostDefaultsPut,
    current_user: User = Depends(require_cap(MANAGE_SPONSORS)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Replace the club's pinned team and grade sponsors with what is sent. A name
    sent with no sponsors, or left out, goes back to the club default."""
    sponsors = await _club_sponsor_rows(db, club)
    ids = [str(s.id) for s in sponsors]
    club.post_sponsor_defaults = post_sponsors.clean_assignments(
        {"teams": data.teams, "grades": data.grades}, ids,
    )
    await db.commit()
    await db.refresh(club)
    return {
        "options": await _post_default_options(db, club),
        "assignments": post_sponsors.assignments_view(club.post_sponsor_defaults, ids),
        "club_default_ids": post_sponsors.club_default_ids(sponsors),
    }


def _card_sponsors_payload(club: Organisation, sponsors: list[Sponsor]) -> dict:
    return {
        "surfaces": [{"key": k, "label": card_sponsors.SURFACE_LABELS[k]} for k in card_sponsors.SURFACES],
        "picks": card_sponsors.view(club.card_sponsors, sponsors),
    }


@router.get("/sponsors/card-sponsors")
async def get_card_sponsors(
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """The sponsor picked for the player share card and for the Player Cards. A
    surface with no pick shows the club's top sponsor that has a logo."""
    return _card_sponsors_payload(club, await _club_sponsor_rows(db, club))


class CardSponsorsPut(BaseModel):
    share_card: Optional[str] = None
    player_cards: Optional[str] = None


@router.put("/sponsors/card-sponsors")
async def put_card_sponsors(
    data: CardSponsorsPut,
    current_user: User = Depends(require_cap(MANAGE_SPONSORS)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Pick the sponsor for a card surface. A surface not sent keeps its pick; sent
    as null it goes back to the top sponsor. A sponsor that is not this club's, or
    has no logo, is refused."""
    sponsors = await _club_sponsor_rows(db, club)
    usable = {str(s.id) for s in sponsors if s.logo_url}
    merged = dict(card_sponsors.view(club.card_sponsors, sponsors))
    for surface in data.model_fields_set:
        val = getattr(data, surface)
        if val is not None and val not in usable:
            raise HTTPException(status_code=422, detail="Pick a sponsor of this club that has a logo")
        merged[surface] = val
    club.card_sponsors = card_sponsors.clean(merged, sponsors)
    await db.commit()
    await db.refresh(club)
    return _card_sponsors_payload(club, sponsors)


@router.get("/sponsors/post-default")
async def get_post_default(
    team: Optional[str] = None,
    grade: Optional[str] = None,
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """The sponsors a post for this team and grade starts with, and why."""
    sponsors = await _club_sponsor_rows(db, club)
    ids, source = post_sponsors.resolve(club.post_sponsor_defaults, sponsors, team, grade)
    return {"sponsor_ids": ids, "source": source}


class SponsorCreate(BaseModel):
    name: str
    website_url: Optional[str] = None
    tier: Optional[str] = None


def _tier_or_422(value) -> str:
    try:
        return sponsor_tiers.clean_tier(value)
    except ValueError:
        raise HTTPException(status_code=422, detail="Pick a tier: major, gold, silver or supporter")


@router.post("/sponsors")
async def create_sponsor(
    data: SponsorCreate,
    current_user: User = Depends(require_cap(MANAGE_SPONSORS)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    name = data.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Name is required")
    tier = _tier_or_422(data.tier) if data.tier else sponsor_tiers.DEFAULT_TIER
    # Place new sponsor at the end
    result = await db.execute(
        select(func.max(Sponsor.display_order)).where(Sponsor.organisation_id == club.id)
    )
    max_order = result.scalar() or 0
    sponsor = Sponsor(
        organisation_id=club.id,
        name=name,
        website_url=data.website_url.strip() if data.website_url else None,
        display_order=max_order + 1,
        tier=tier,
    )
    db.add(sponsor)
    await db.commit()
    await db.refresh(sponsor)
    return _sponsor_dict(sponsor)


class SponsorPatch(BaseModel):
    name: Optional[str] = None
    website_url: Optional[str] = None
    tier: Optional[str] = None
    # Spot -> true/false, merged over the stored switches. A null on one spot
    # drops that switch (back to the tier's default); the whole field sent as
    # null clears every switch; not sent leaves them alone.
    placements: Optional[dict[str, Optional[bool]]] = None


@router.patch("/sponsors/{sponsor_id}")
async def patch_sponsor(
    sponsor_id: str,
    data: SponsorPatch,
    current_user: User = Depends(require_cap(MANAGE_SPONSORS)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    sponsor = await db.get(Sponsor, uuid.UUID(sponsor_id))
    if not sponsor or sponsor.organisation_id != club.id:
        raise HTTPException(status_code=404, detail="Sponsor not found")
    if data.name is not None:
        sponsor.name = data.name.strip() or sponsor.name
    if data.website_url is not None:
        sponsor.website_url = data.website_url.strip() or None
    if "tier" in data.model_fields_set and data.tier is not None:
        sponsor.tier = _tier_or_422(data.tier)
    if "placements" in data.model_fields_set:
        if data.placements is None:
            sponsor.placements = None
        else:
            unknown = [k for k in data.placements if k not in sponsor_tiers.PLACEMENTS]
            if unknown:
                raise HTTPException(status_code=422, detail=f"Unknown spot: {unknown[0]}")
            # An explicit null on one spot drops just that switch (back to the
            # tier's default); true/false sets it. Merged over what is stored.
            merged = dict(sponsor_tiers.clean_overrides(sponsor.placements) or {})
            for spot, val in data.placements.items():
                if val is None:
                    merged.pop(spot, None)
                else:
                    merged[spot] = val
            sponsor.placements = sponsor_tiers.clean_overrides(merged)
    await db.commit()
    await db.refresh(sponsor)
    return _sponsor_dict(sponsor)


@router.post("/sponsors/{sponsor_id}/logo")
async def upload_sponsor_logo(
    sponsor_id: str,
    file: UploadFile = File(...),
    current_user: User = Depends(require_cap(MANAGE_SPONSORS)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    sponsor = await db.get(Sponsor, uuid.UUID(sponsor_id))
    if not sponsor or sponsor.organisation_id != club.id:
        raise HTTPException(status_code=404, detail="Sponsor not found")
    if file.content_type not in ("image/png", "image/jpeg", "image/svg+xml", "image/webp", "image/gif"):
        raise HTTPException(status_code=422, detail="Unsupported image type")
    data = await file.read()
    if len(data) > 8 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Logo must be under 8 MB")
    sponsor.logo_data = data
    sponsor.logo_mime = file.content_type
    import time as _time
    sponsor.logo_url = f"/images/sponsors/{sponsor_id}/logo?v={int(_time.time())}"
    await db.commit()
    await db.refresh(sponsor)
    return _sponsor_dict(sponsor)


@router.delete("/sponsors/{sponsor_id}/logo")
async def delete_sponsor_logo(
    sponsor_id: str,
    current_user: User = Depends(require_cap(MANAGE_SPONSORS)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    sponsor = await db.get(Sponsor, uuid.UUID(sponsor_id))
    if not sponsor or sponsor.organisation_id != club.id:
        raise HTTPException(status_code=404, detail="Sponsor not found")
    sponsor.logo_data = None
    sponsor.logo_mime = None
    sponsor.logo_url = None
    await db.commit()
    await db.refresh(sponsor)
    return _sponsor_dict(sponsor)


@router.delete("/sponsors/{sponsor_id}")
async def delete_sponsor(
    sponsor_id: str,
    current_user: User = Depends(require_cap(MANAGE_SPONSORS)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    sponsor = await db.get(Sponsor, uuid.UUID(sponsor_id))
    if not sponsor or sponsor.organisation_id != club.id:
        raise HTTPException(status_code=404, detail="Sponsor not found")
    await db.delete(sponsor)
    await db.commit()
    return {"ok": True}


class SponsorReorderItem(BaseModel):
    id: str
    display_order: int


@router.put("/sponsors/reorder")
async def reorder_sponsors(
    items: list[SponsorReorderItem],
    current_user: User = Depends(require_cap(MANAGE_SPONSORS)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    for item in items:
        sponsor = await db.get(Sponsor, uuid.UUID(item.id))
        if sponsor and sponsor.organisation_id == club.id:
            sponsor.display_order = item.display_order
    await db.commit()
    return {"ok": True}


# ---------------------------------------------------------------------------
# Club user management — Main Admin assigns capabilities to club members
# ---------------------------------------------------------------------------


_INVITE_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
# Digits plus common separators (+, spaces, hyphens, parens); once those are
# stripped out there must be between 7 and 15 digits left — loose enough to
# take AU mobiles/landlines and international numbers, tight enough to catch
# obvious typos (E.164's own max length is 15 digits).
_MOBILE_STRIP_RE = re.compile(r"[\s\-()]")
_MOBILE_DIGITS_RE = re.compile(r"^\+?\d{7,15}$")
_INVITE_TOKEN_TTL_DAYS = 7
_PASSWORD_RESET_TOKEN_TTL_HOURS = 24


def _clean_mobile(raw: Optional[str]) -> Optional[str]:
    """Returns the trimmed mobile number, or raises 400 if it doesn't look
    like a phone number. None/blank passes through as None (the field stays
    optional)."""
    value = (raw or "").strip()
    if not value:
        return None
    if not _MOBILE_DIGITS_RE.match(_MOBILE_STRIP_RE.sub("", value)):
        raise HTTPException(400, "That doesn't look like a valid mobile number")
    return value


class ClubUserCreate(BaseModel):
    username: str
    display_name: Optional[str] = None
    email: str
    mobile_number: Optional[str] = None
    # Retained for backward-compat with older clients; ignored — every club
    # user is created as club_admin and limited afterwards through `access`
    # (services/access.py). super_admin invites go through the Super Admin console.
    role: str = "club_admin"
    capabilities: list[str] = []
    # What the person can open: omitted or {"mode": "full"} is a full club admin;
    # {"mode": "module", "module_key": "select"} locks them to one module;
    # {"mode": "items", "grants": {"select.availability": "view", ...}} gives them
    # a choice of menu items. Only the club's Primary Admin (or a Super Admin)
    # may send a limit.
    access: Optional["UserAccessBody"] = None


class UserAccessBody(BaseModel):
    # "full", "module" (module_key) or "items" (grants: {item id: "view" | "manage"}).
    mode: str = "full"
    module_key: Optional[str] = None
    grants: Optional[dict[str, str]] = None


ClubUserCreate.model_rebuild()


class ClubUserUpdate(BaseModel):
    display_name: Optional[str] = None
    email: Optional[str] = None
    mobile_number: Optional[str] = None
    role: Optional[str] = None
    capabilities: Optional[list[str]] = None
    password: Optional[str] = None
    confirm_password: Optional[str] = None
    # Absent leaves access alone; {"mode": "full"} clears a lock (rule: an absent
    # key is not a clear, so this is read through model_fields_set).
    access: Optional[UserAccessBody] = None


async def _users_actor(db: AsyncSession, current_user: User, club: Organisation, *, needs_primary: bool = False):
    """Who is acting on this club's users, refused unless they may.

    A Super Admin always may. A Club Admin may only inside their OWN club: a
    switched-in admin from a linked club is refused (users and what they can open
    stay with each club's own admins). ``needs_primary`` is the stricter bar for
    changing what someone can open."""
    row = (await db.execute(
        _text("SELECT role, club_id, is_primary_admin FROM club_memberships WHERE user_id = :u"),
        {"u": str(current_user.id)},
    )).mappings().first()
    if row is None:
        raise HTTPException(403, "No club membership found")
    if row["role"] == "super_admin":
        return row
    if str(row["club_id"]) != str(club.id):
        raise HTTPException(
            403,
            "Users and what they can open are managed by each club's own admins. "
            "Switch back to your own club to do this.",
        )
    if needs_primary and not row["is_primary_admin"]:
        raise HTTPException(403, "Only the club's Primary Admin can change what someone can open.")
    return row


def _checked_access(body: Optional["UserAccessBody"]) -> Optional[dict]:
    """The access a request asks for, validated, or None when it asks for nothing."""
    if body is None:
        return None
    mode = (body.mode or "full").strip().lower()
    if mode == "full":
        return {"mode": "full", "module_key": None, "grants": {}}
    if mode == access_service.MODE_MODULE:
        if body.module_key not in access_service.MODULE_ACCESS:
            raise HTTPException(422, "Pick one of the listed modules")
        return {"mode": mode, "module_key": body.module_key, "grants": {}}
    if mode == access_service.MODE_ITEMS:
        try:
            final, _ = access_service.resolve_grants(body.grants or {})
        except access_service.AccessError as e:
            raise HTTPException(e.status, e.message)
        if not final:
            raise HTTPException(422, "Pick at least one menu item, or choose Everything")
        return {"mode": mode, "module_key": None, "grants": dict(body.grants or {})}
    raise HTTPException(422, "Access must be everything, one module or chosen menu items")


async def _apply_access(db: AsyncSession, *, wanted: dict, user_id, club_id, by_user_id) -> dict:
    """Write a limit (module or items) and return what was stored, or raise the
    HTTP error for a refusal. Caller commits. {"capabilities": [...], "added": [...]}."""
    try:
        if wanted["mode"] == access_service.MODE_ITEMS:
            return await access_service.set_item_access(
                db, user_id=user_id, club_id=club_id, grants=wanted["grants"], by_user_id=by_user_id)
        caps = await access_service.lock_to_module(
            db, user_id=user_id, club_id=club_id, module_key=wanted["module_key"], by_user_id=by_user_id)
        return {"capabilities": caps, "added": [], "grants": {}, "view_only": []}
    except access_service.AccessError as e:
        await db.rollback()
        raise HTTPException(e.status, e.message)


@router.get("/users")
async def list_club_users(
    current_user: User = Depends(require_cap(MANAGE_USERS)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """List members of this club with their role + capabilities."""
    await _users_actor(db, current_user, club)
    locked = await access_service.access_for_club(db, club.id)
    rows = await db.execute(
        _text(
            """
            SELECT u.id, u.username, u.display_name, u.email, u.mobile_number, u.last_login_at,
                   cm.role, cm.capabilities, cm.is_primary_admin
            FROM club_memberships cm
            JOIN users u ON u.id = cm.user_id
            WHERE cm.club_id = :org
            ORDER BY cm.role, COALESCE(u.display_name, u.username)
            """
        ),
        {"org": str(club.id)},
    )
    out = []
    for r in rows.mappings().all():
        out.append({
            "id": str(r["id"]),
            "username": r["username"],
            "display_name": r["display_name"],
            "email": r["email"],
            "mobile_number": r["mobile_number"],
            "last_login_at": r["last_login_at"].isoformat() if r["last_login_at"] else None,
            "role": r["role"],
            "capabilities": r["capabilities"] or [],
            "effective_capabilities": effective_capabilities(r["role"], r["capabilities"]),
            "is_primary_admin": bool(r["is_primary_admin"]),
            "access": access_service.describe(locked.get(str(r["id"]))),
        })
    return out


@router.get("/users/capabilities")
async def list_capabilities(
    _user: User = Depends(require_cap(MANAGE_USERS)),
):
    """All known capability constants — used by the UI to render checkboxes —
    and the modules a Primary Admin can lock someone to."""
    return {
        "capabilities": list(ALL_CAPABILITIES),
        "modules": access_service.module_choices(),
        # Every module with its menu items, for the choose-items screen.
        "catalogue": access_service.item_catalogue(),
    }


@router.post("/users")
async def create_club_user(
    data: ClubUserCreate,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(require_cap(MANAGE_USERS)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Invite a colleague as a full club admin. No password is set here — the
    account is created with password_hash NULL plus a random invite token, and
    an email is sent with a link to /login?invite=<token> where the invited
    admin sets their own password (same strength rule as self-serve
    registration, see routers/auth.py's accept_invite) before they can log in.
    Mirrors the self-serve registration's own "don't hand a plaintext password
    around" reasoning, and closes the earlier gap where the inviting admin
    picked the new user's password on their behalf."""
    username = (data.username or "").strip().lower()
    email = (data.email or "").strip().lower()
    if not username:
        raise HTTPException(400, "Username is required")
    if not email or not _INVITE_EMAIL_RE.match(email):
        raise HTTPException(400, "A valid email address is required to invite the new admin")

    wanted_access = _checked_access(data.access)
    locks = bool(wanted_access and wanted_access["mode"] in (access_service.MODE_MODULE, access_service.MODE_ITEMS))
    await _users_actor(db, current_user, club, needs_primary=locks)

    # Invited as a full club admin (club_admin implies all capabilities). A lock
    # is applied below once the membership exists, and rewrites role and caps.
    role = "club_admin"
    caps: list[str] = []

    # Username uniqueness only — email/mobile are format-checked (above /
    # _clean_mobile below) but not required to be unique at the moment.
    existing = await db.execute(_text("SELECT id FROM users WHERE username = :u"), {"u": username})
    if existing.first():
        raise HTTPException(409, "Username already in use")

    new_user_id = uuid.uuid4()
    invite_token = _secrets.token_urlsafe(32)
    invite_expires = _datetime.now(_timezone.utc) + _timedelta(days=_INVITE_TOKEN_TTL_DAYS)
    mobile_number = _clean_mobile(data.mobile_number)
    await db.execute(
        _text(
            "INSERT INTO users (id, username, display_name, email, mobile_number, "
            "password_hash, invite_token, invite_token_expires_at, failed_login_count, ui_preferences) "
            "VALUES (:id, :u, :d, :e, :m, NULL, :tok, :exp, 0, CAST('{}' AS JSONB))"
        ),
        {
            "id": str(new_user_id), "u": username, "d": data.display_name,
            "e": email, "m": mobile_number, "tok": invite_token, "exp": invite_expires,
        },
    )
    await db.execute(
        _text(
            "INSERT INTO club_memberships (id, club_id, user_id, role, capabilities) "
            "VALUES (:id, :club, :uid, :role, CAST(:caps AS JSONB))"
        ),
        {
            "id": str(uuid.uuid4()),
            "club": str(club.id),
            "uid": str(new_user_id),
            "role": role,
            "caps": _json.dumps(caps),
        },
    )
    stored = None
    if locks:
        stored = await _apply_access(db, wanted=wanted_access, user_id=new_user_id,
                                     club_id=club.id, by_user_id=current_user.id)
        caps = stored["capabilities"]
        role = access_service.LOCKED_ROLE

    from app.services.audit_log import log_activity
    await log_activity(
        db, org_id=club.id, user_id=current_user.id,
        action="create_club_user", target_type="user", target_id=str(new_user_id),
        details={"username": username, "email": email, "role": role, "capabilities": caps,
                 "access": wanted_access or {"mode": "full", "module_key": None}},
    )

    await db.commit()

    from app.config.settings import settings as _settings
    from app.services.user_invite import send_invite_email
    invite_link = f"{_settings.public_base_url}/login?invite={invite_token}"
    background_tasks.add_task(
        send_invite_email, email=email, display_name=data.display_name or username,
        club_name=club.name, link=invite_link,
    )

    return {"id": str(new_user_id), "username": username, "role": role, "capabilities": caps, "invited": True,
            "access": access_service.describe(
                {**wanted_access, "grants": stored["grants"]} if locks and stored else None),
            "added": (stored or {}).get("added", [])}


@router.patch("/users/{user_id}")
async def update_club_user(
    user_id: str,
    data: ClubUserUpdate,
    current_user: User = Depends(require_cap(MANAGE_USERS)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    wanted_access = _checked_access(data.access) if "access" in data.model_fields_set else None
    await _users_actor(db, current_user, club, needs_primary=wanted_access is not None)

    # Confirm target is a member of this club
    row = await db.execute(
        _text(
            "SELECT cm.id AS membership_id, cm.role AS current_role, cm.is_primary_admin, u.id AS user_id "
            "FROM club_memberships cm JOIN users u ON u.id = cm.user_id "
            "WHERE u.id = :uid AND cm.club_id = :club"
        ),
        {"uid": user_id, "club": str(club.id)},
    )
    target = row.mappings().first()
    if not target:
        raise HTTPException(404, "User not found in this club")
    # The Primary Admin's own account is theirs: another admin cannot reset the
    # password, change the email or lock them down. A Super Admin still can.
    if target["is_primary_admin"] and str(current_user.id) != str(user_id):
        actor = await _users_actor(db, current_user, club)
        if actor["role"] != "super_admin":
            raise HTTPException(403, "Only the Primary Admin can change their own account.")

    # Role + capabilities are no longer editable here — club_member is retired,
    # so every club user is a full club admin. Display name, email, mobile
    # number and password (via the shared password_policy rule, same as the
    # user's own invite-accept/self-serve-registration flows) are.
    from app.services import password_policy

    changes = {}
    if data.display_name is not None:
        await db.execute(_text("UPDATE users SET display_name = :d WHERE id = :id"), {"d": data.display_name, "id": user_id})
        changes["display_name"] = True
    if data.email is not None:
        email = (data.email or "").strip().lower()
        if not email or not _INVITE_EMAIL_RE.match(email):
            raise HTTPException(400, "A valid email address is required")
        await db.execute(_text("UPDATE users SET email = :e WHERE id = :id"), {"e": email, "id": user_id})
        changes["email"] = True
    if data.mobile_number is not None:
        mobile_number = _clean_mobile(data.mobile_number)
        await db.execute(_text("UPDATE users SET mobile_number = :m WHERE id = :id"), {"m": mobile_number, "id": user_id})
        changes["mobile_number"] = True
    if data.password is not None:
        errors = password_policy.password_errors(data.password, data.confirm_password or "")
        if errors:
            raise HTTPException(status_code=422, detail={"errors": errors})
        await db.execute(_text("UPDATE users SET password_hash = :h WHERE id = :id"), {"h": _hash_password(data.password), "id": user_id})
        changes["password"] = True
    if wanted_access is not None:
        if wanted_access["mode"] in (access_service.MODE_MODULE, access_service.MODE_ITEMS):
            stored = await _apply_access(db, wanted=wanted_access, user_id=user_id,
                                         club_id=club.id, by_user_id=current_user.id)
            changes["access"] = {**wanted_access, "grants": stored.get("grants") or {}}
            # What was switched on because something chosen needs it, so the screen can say so.
            changes["added"] = stored.get("added", [])
        else:
            await access_service.unlock(db, user_id=user_id, club_id=club.id)
            changes["access"] = wanted_access

    from app.services.audit_log import log_activity
    await log_activity(
        db, org_id=club.id, user_id=current_user.id,
        action="update_club_user", target_type="user", target_id=user_id,
        details={"changes": list(changes.keys()), **{k: v for k, v in changes.items() if k in ("role", "capabilities", "access")}},
    )

    await db.commit()
    return {"status": "ok", **changes}


def _reset_email_failure_detail(error: Optional[str]) -> str:
    """Plain-language reason a reset email did not go, for the admin screen."""
    e = (error or "").lower()
    if "no live email provider" in e:
        return "Email sending is not set up on this server, so nothing was sent."
    if e.startswith("blocked"):
        return "This person asked to be removed and is never emailed."
    return "The email provider refused or could not send the message. Nothing was delivered, so try again shortly."


async def _issue_and_send_password_reset(
    db: AsyncSession, *, club: Organisation, actor_id, target, action: str,
) -> None:
    """Mint a reset token for `target` (a users row mapping), email the link and
    raise a readable error if the email did not go. The email is sent before
    returning, not in a background task: the screen used to say "sent" whatever
    happened to the message afterwards. The token is committed first; if the send
    fails it simply expires unused."""
    reset_token = _secrets.token_urlsafe(32)
    reset_expires = _datetime.now(_timezone.utc) + _timedelta(hours=_PASSWORD_RESET_TOKEN_TTL_HOURS)
    await db.execute(
        _text("UPDATE users SET password_reset_token = :tok, password_reset_token_expires_at = :exp WHERE id = :id"),
        {"tok": reset_token, "exp": reset_expires, "id": target["id"]},
    )

    from app.services.audit_log import log_activity
    await log_activity(
        db, org_id=club.id, user_id=actor_id,
        action=action, target_type="user", target_id=str(target["id"]),
    )
    await db.commit()

    from app.config.settings import settings as _settings
    from app.services.user_invite import send_password_reset_email
    reset_link = f"{_settings.public_base_url}/login?reset={reset_token}"
    result = await send_password_reset_email(
        email=target["email"],
        display_name=target["display_name"] or target["username"],
        club_name=club.name, link=reset_link,
    )
    if not result.ok:
        raise HTTPException(502, _reset_email_failure_detail(result.error))


@router.post("/users/{user_id}/send-password-reset")
async def send_password_reset_link(
    user_id: str,
    current_user: User = Depends(require_cap(MANAGE_USERS)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Email an existing club-user account a "reset your password" link,
    admin-triggered from the Club Users edit panel. Unlike the "Invite admin"
    flow (create_club_user), this account already has a working password —
    the reset uses its own token pair (password_reset_token) so the
    invite-accept endpoints (which 404 once password_hash is set) are left
    untouched, and the reset link is short-lived given it can replace a
    password already in active use."""
    await _users_actor(db, current_user, club)
    row = await db.execute(
        _text(
            "SELECT u.id, u.email, u.display_name, u.username, cm.is_primary_admin "
            "FROM club_memberships cm JOIN users u ON u.id = cm.user_id "
            "WHERE u.id = :uid AND cm.club_id = :club"
        ),
        {"uid": user_id, "club": str(club.id)},
    )
    target = row.mappings().first()
    if not target:
        raise HTTPException(404, "User not found in this club")
    if target["is_primary_admin"] and str(current_user.id) != str(user_id):
        actor = await _users_actor(db, current_user, club)
        if actor["role"] != "super_admin":
            raise HTTPException(403, "Only the Primary Admin can change their own account.")
    if not target["email"]:
        raise HTTPException(400, "This user has no email address on file to send a reset link to")

    await _issue_and_send_password_reset(
        db, club=club, actor_id=current_user.id, target=target, action="send_password_reset_link",
    )
    return {"status": "sent"}


@router.delete("/users/{user_id}")
async def remove_club_user(
    user_id: str,
    current_user: User = Depends(require_cap(MANAGE_USERS)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    if str(current_user.id) == user_id:
        raise HTTPException(400, "Can't remove yourself")
    actor = await _users_actor(db, current_user, club)
    primary = (await db.execute(
        _text("SELECT is_primary_admin FROM club_memberships WHERE user_id = :uid AND club_id = :club"),
        {"uid": user_id, "club": str(club.id)},
    )).scalar()
    if primary and actor["role"] != "super_admin":
        raise HTTPException(409, "The Primary Admin can't be removed. Transfer the Primary Admin to someone else first.")

    row = await db.execute(
        _text(
            "DELETE FROM club_memberships "
            "WHERE user_id = :uid AND club_id = :club "
            "RETURNING id"
        ),
        {"uid": user_id, "club": str(club.id)},
    )
    if not row.first():
        raise HTTPException(404, "User not found in this club")
    # A removed person keeps no lock row behind.
    await db.execute(
        _text("DELETE FROM user_access WHERE user_id = :uid AND club_id = :club"),
        {"uid": user_id, "club": str(club.id)},
    )

    # club_memberships.uq_membership_one_per_user means the row just deleted
    # above was this user's ONLY membership, ever — nothing in the app ever
    # attaches a new membership to an existing user row (every invite/
    # self-serve flow mints a brand new one), so this account can never log
    # in again. Free its globally-unique username (and invalidate any
    # outstanding tokens) so the same username can be reused for a genuinely
    # new invite, without hard-deleting the row — every "who did this"
    # reference elsewhere (audit log, created_by/recorded_by columns) is an
    # ON DELETE SET NULL FK, so deleting the row would only orphan those
    # values, while this UPDATE keeps them resolvable. Was previously left
    # as a dangling row that squatted the username forever ("Username
    # already in use" on re-inviting the same person after removing them).
    await db.execute(
        _text(
            "UPDATE users SET username = NULL, password_hash = NULL, "
            "invite_token = NULL, invite_token_expires_at = NULL, "
            "password_reset_token = NULL, password_reset_token_expires_at = NULL "
            "WHERE id = :uid"
        ),
        {"uid": user_id},
    )

    from app.services.audit_log import log_activity
    await log_activity(
        db, org_id=club.id, user_id=current_user.id,
        action="remove_club_user", target_type="user", target_id=user_id,
    )

    await db.commit()
    return {"status": "removed"}


# ---------------------------------------------------------------------------
# Milestones report
# ---------------------------------------------------------------------------

@router.get("/milestones")
async def list_milestones_report(
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Return upcoming + achieved milestones for all club players for admin reporting.

    grade_matches (games played in a named grade) is cross-club: a player who
    moved from another club carries their history in that grade with them,
    matching get_batting_by_grade/get_bowling_by_grade, the grade leaderboards,
    and the public Milestones endpoint (records.py). org_id here only scopes
    which players belong to this club and resolves this club's own grade-name
    aliases/merges; it never restricts which club's games get summed.
    """
    import datetime
    from app.services.milestone_rules import (
        next_threshold, reach_window, crossed_thresholds, is_displayable,
    )
    from app.services import grade_milestone_schemes, milestone_activity, milestone_scan

    org_id = str(club.id)
    # Which grades the club has a side in this season, for the upcoming list.
    activity = await milestone_activity.load_grade_activity(db, org_id)
    # The club's scheme for career milestones; a grade-level one (grade_matches
    # below) reads that grade's own increments where the club set them.
    book = await grade_milestone_schemes.load_book(db, org_id)
    scheme = book.club
    _CAT = {
        "runs": "batting",
        "wickets": "bowling",
        "catches": "fielding",
        "matches": "matches",
        "grade_matches": "matches",
    }

    # ------------------------------------------------------------------
    # Achieved: stored milestones (runs, wickets, matches, catches)
    # ------------------------------------------------------------------
    ach_rows = await db.execute(
        _text("""
            SELECT
                m.milestone_type, m.milestone_value, m.achieved_at, m.detail,
                p.id::text AS player_id,
                COALESCE(p.display_name_override, p.name) AS player_name,
                p.gender AS gender
            FROM milestones m
            JOIN players p ON p.id = m.player_id
            WHERE p.organisation_id = :org_id
              AND p.is_player = TRUE
            ORDER BY m.achieved_at DESC NULLS LAST, m.milestone_value DESC
        """),
        {"org_id": org_id},
    )
    achieved = []
    for r in ach_rows.mappings().all():
        mt = r["milestone_type"]
        mv = r["milestone_value"]
        if not is_displayable(mt, mv, scheme):
            continue
        achieved.append({
            "player_id": r["player_id"],
            "player_name": r["player_name"],
            "gender": r["gender"],
            "type": mt,
            "category": _CAT.get(mt, "matches"),
            "milestone_value": mv,
            "achieved_at": r["achieved_at"].isoformat() if r["achieved_at"] else None,
            "detail": r["detail"],
        })

    # ------------------------------------------------------------------
    # Achieved: computed grade_matches (all players, bulk SQL)
    # ------------------------------------------------------------------
    # One row per game the player appeared in, so the Nth game (the date the
    # milestone was reached) can be read off the list in date order.
    gm_rows = await db.execute(
        _text("""
            WITH played AS (
                SELECT
                    p.id AS player_id,
                    COALESCE(p.display_name_override, p.name) AS player_name,
                    p.gender AS gender,
                    COALESCE(gdn.display_name_override, COALESCE(am.canonical_name, gr.name)) AS grade_name,
                    ga.game_id AS game_id,
                    MIN(g.played_at) AS played_at
                FROM game_appearances ga
                JOIN players p ON p.id = ga.player_id
                JOIN games g ON g.id = ga.game_id
                JOIN grades gr ON gr.id = g.grade_id
                LEFT JOIN LATERAL (
                    SELECT canonical_name FROM grade_merge_logs gml
                    WHERE gml.org_id = CAST(:org_id AS UUID)
                      AND gml.alias_name = gr.name AND gml.undone_at IS NULL
                    LIMIT 1
                ) am ON TRUE
                LEFT JOIN LATERAL (
                    SELECT gr2.display_name_override FROM grades gr2
                    JOIN seasons s2 ON s2.id = gr2.season_id
                    WHERE s2.organisation_id = CAST(:org_id AS UUID)
                      AND gr2.name = COALESCE(am.canonical_name, gr.name)
                      AND gr2.display_name_override IS NOT NULL
                    LIMIT 1
                ) gdn ON TRUE
                WHERE p.organisation_id = :org_id AND p.is_player = TRUE
                GROUP BY p.id, COALESCE(p.display_name_override, p.name), p.gender,
                         COALESCE(gdn.display_name_override, COALESCE(am.canonical_name, gr.name)),
                         ga.game_id
            )
            SELECT
                player_id::text AS player_id, player_name, gender, grade_name,
                COUNT(*) AS matches,
                ARRAY_AGG(played_at ORDER BY played_at NULLS LAST, game_id) AS played_dates
            FROM played
            GROUP BY player_id, player_name, gender, grade_name
            HAVING COUNT(*) >= :min_step
        """),
        {"org_id": org_id, "min_step": book.smallest_step("matches")},
    )
    for r in gm_rows.mappings().all():
        n = int(r["matches"])
        grade_name = r["grade_name"]
        if not grade_name:
            continue
        dates = r["played_dates"] or []
        for threshold in crossed_thresholds("grade_matches", n, book.for_grade(grade_name)):
            # The date of the Nth game in the grade; None when that game has no date.
            reached = dates[threshold - 1] if 0 < threshold <= len(dates) else None
            achieved.append({
                "player_id": r["player_id"],
                "player_name": r["player_name"],
                "gender": r["gender"],
                "type": "grade_matches",
                "category": "matches",
                "milestone_value": threshold,
                "achieved_at": reached.isoformat() if reached else None,
                "detail": grade_name,
            })

    # ------------------------------------------------------------------
    # Upcoming: active players only (stats in last 3 seasons).
    # milestone_scan is the one definition of this — shared with the public
    # Records page and the club dashboard, so the three surfaces cannot
    # disagree about who is close to what.
    # ------------------------------------------------------------------
    current_year = datetime.date.today().year
    cutoff = current_year - 2

    upcoming = list(await milestone_scan.upcoming_career_milestones(db, org_id))

    # Upcoming: grade milestones for active players
    gu_rows = await db.execute(
        _text("""
            WITH active_ids AS (
                SELECT DISTINCT pss.player_id
                FROM player_season_stats pss
                JOIN seasons s ON s.id = pss.season_id
                WHERE s.organisation_id = :org_id
                  AND (s.year IS NULL OR s.year >= :cutoff)
            )
            SELECT
                p.id::text AS player_id,
                COALESCE(p.display_name_override, p.name) AS player_name,
                p.gender AS gender,
                COALESCE(gdn.display_name_override, COALESCE(am.canonical_name, gr.name)) AS grade_name,
                COUNT(DISTINCT ga.game_id) AS matches,
                MAX(g.played_at) AS last_played
            FROM game_appearances ga
            JOIN players p ON p.id = ga.player_id
            JOIN active_ids ai ON ai.player_id = p.id
            JOIN games g ON g.id = ga.game_id
            JOIN grades gr ON gr.id = g.grade_id
            LEFT JOIN LATERAL (
                SELECT canonical_name FROM grade_merge_logs gml
                WHERE gml.org_id = CAST(:org_id AS UUID)
                  AND gml.alias_name = gr.name AND gml.undone_at IS NULL
                LIMIT 1
            ) am ON TRUE
            LEFT JOIN LATERAL (
                SELECT gr2.display_name_override FROM grades gr2
                JOIN seasons s2 ON s2.id = gr2.season_id
                WHERE s2.organisation_id = CAST(:org_id AS UUID)
                  AND gr2.name = COALESCE(am.canonical_name, gr.name)
                  AND gr2.display_name_override IS NOT NULL
                LIMIT 1
            ) gdn ON TRUE
            WHERE p.organisation_id = :org_id AND p.is_player = TRUE
            GROUP BY p.id, COALESCE(p.display_name_override, p.name), p.gender,
                     COALESCE(gdn.display_name_override, COALESCE(am.canonical_name, gr.name))
        """),
        {"org_id": org_id, "cutoff": cutoff},
    )
    for r in gu_rows.mappings().all():
        n = int(r["matches"])
        grade_name = r["grade_name"]
        if not grade_name:
            continue
        # Not a grade he still plays, or one the club has no side in this
        # season: nothing to count down to (services/milestone_activity).
        if not milestone_activity.upcoming_grade_ok(activity, grade_name, r["last_played"]):
            continue
        grade_scheme = book.for_grade(grade_name)
        target = next_threshold("grade_matches", n, grade_scheme)
        if target is None:
            continue
        needed = target - n
        if needed > reach_window("grade_matches", target, grade_scheme):
            continue
        upcoming.append({
            "player_id": r["player_id"],
            "player_name": r["player_name"],
            "gender": r["gender"],
            "type": "grade_matches",
            "category": "matches",
            "current": n,
            "target": target,
            "needed": needed,
            "detail": grade_name,
        })

    upcoming.sort(key=lambda m: m["needed"])

    # What the filter bar reads: the season each player last played and the
    # kind of cricket they play. Derived on read, never stored.
    lens = await milestone_activity.annotate_players(
        db, org_id, [*upcoming, *achieved], activity)

    return {
        "upcoming": upcoming,
        "achieved": achieved,
        "lens": lens,
        "scheme": _scheme_payload(scheme),
        "scheme_options": {f"{stat}_steps": list(MILESTONE_PRESETS[stat]) for stat in MILESTONE_STATS},
        "step_limits": {
            stat: {"min": lo, "max": hi, "multiple": unit}
            for stat, (lo, hi, unit) in MILESTONE_LIMITS.items()
        },
        "grade_schemes": await grade_milestone_schemes.club_grade_choices(
            db, org_id, this_year=current_year),
    }


def _scheme_payload(scheme) -> dict:
    return {f"{stat}_step": scheme.step_for(stat) for stat in MILESTONE_STATS}


class MilestoneSchemeUpdate(BaseModel):
    runs_step: Optional[int] = None
    wickets_step: Optional[int] = None
    matches_step: Optional[int] = None
    catches_step: Optional[int] = None


class MilestoneGradeSchemeUpdate(BaseModel):
    """One grade's own increments. A step left out is not touched; null follows the club."""
    grade: str
    runs_step: Optional[int] = None
    wickets_step: Optional[int] = None
    matches_step: Optional[int] = None
    catches_step: Optional[int] = None


async def _fill_milestone_rungs(org_id) -> None:
    """Write the rungs a new increment adds, as history. Own session, never raises.

    Runs after the caller's commit (rule 14): a club changing its increments
    must not see an error because a rebuild over every player failed. A sync
    fills the same rows on its next run, so a failure here costs a delay only.
    """
    try:
        from app.models.db import async_session_maker
        from app.services.sync import _compute_milestones
        async with async_session_maker() as session:
            ids = [r[0] for r in (await session.execute(
                _text("SELECT id::text FROM players WHERE organisation_id = CAST(:org AS uuid)"
                      " AND is_player = TRUE"), {"org": str(org_id)}))]
            await _compute_milestones(session, ids, org_id, catch_up=True)
    except Exception:
        _logging.getLogger(__name__).exception("milestone scheme backfill failed for %s", org_id)


@router.put("/milestones/scheme")
async def update_milestone_scheme(
    data: MilestoneSchemeUpdate,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(require_cap(MANAGE_MILESTONES)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Pick the club's milestone increments: a preset, or a step of its own.

    A key that is not sent leaves that increment alone; an explicit null puts it
    back to the default. A value outside the limits in ``milestone_rules`` is
    refused, not quietly mapped to the default. Stored rows are never deleted:
    a rung the new step does not use is hidden by ``is_displayable`` and returns
    if the club picks that step again. Rungs the new step adds are filled in,
    undated. A grade's own increments (``/milestones/grade-schemes``) are not
    touched by this.
    """
    from app.services.audit_log import log_activity

    columns = {stat: f"milestone_{stat}_step" for stat in MILESTONE_STATS}
    before = tuple(getattr(club, col) for col in columns.values())
    fields = data.model_fields_set
    for stat, col in columns.items():
        key = f"{stat}_step"
        if key not in fields:
            continue
        value = getattr(data, key)
        if value is not None:
            problem = step_problem(stat, value)
            if problem:
                raise HTTPException(status_code=422, detail=problem)
        setattr(club, col, value)

    changed = before != tuple(getattr(club, col) for col in columns.values())
    await db.commit()
    await db.refresh(club)
    saved = {
        f"{stat}_step": _clean_step(stat, getattr(club, col))
        for stat, col in columns.items()
    }
    if changed:
        # After the commit: a failed audit write must not undo the club's choice.
        await log_activity(
            db, org_id=club.id, user_id=current_user.id,
            action="update_milestone_scheme", target_type="organisation",
            target_id=str(club.id), details=saved, commit=True,
        )
        background_tasks.add_task(_fill_milestone_rungs, club.id)
    return saved


def _clean_step(stat: str, value) -> int:
    return value if step_problem(stat, value) is None else MILESTONE_DEFAULT_STEPS[stat]


@router.put("/milestones/grade-schemes")
async def update_milestone_grade_scheme(
    data: MilestoneGradeSchemeUpdate,
    current_user: User = Depends(require_cap(MANAGE_MILESTONES)),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Give one grade its own milestone increments.

    Covers the milestones inside that grade (100 games in A Grade, 1,000 runs in
    A Grade, the Records page with the grade picked, the grade notices). Career
    milestones keep the club's scheme. A step not sent is left alone, an
    explicit null follows the club's setting again, and a value outside the
    limits is refused. Nothing is stored per player, so nothing is rebuilt: the
    new ladder is read the next time a screen asks.
    """
    import datetime
    from app.services import grade_milestone_schemes
    from app.services.audit_log import log_activity

    choice = await grade_milestone_schemes.resolve_grade(
        db, club.id, data.grade, this_year=datetime.date.today().year)
    if choice is None:
        raise HTTPException(status_code=422, detail="That grade is not one of this club's grades")
    steps = {}
    for stat in MILESTONE_STATS:
        key = f"{stat}_step"
        if key not in data.model_fields_set:
            continue
        value = getattr(data, key)
        if value is not None:
            problem = step_problem(stat, value)
            if problem:
                raise HTTPException(status_code=422, detail=problem)
        steps[stat] = value
    before = dict(choice["steps"])
    saved = await grade_milestone_schemes.save_grade_steps(db, club.id, choice, steps)
    await db.commit()
    if saved != before:
        await log_activity(
            db, org_id=club.id, user_id=current_user.id,
            action="update_milestone_grade_scheme", target_type="organisation",
            target_id=str(club.id),
            details={"grade": choice["name"], "grade_key": choice["key"], "steps": saved},
            commit=True,
        )
    return {"key": choice["key"], "name": choice["name"], "steps": saved}
