import logging
from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import func, select, text
import re as _re
from pydantic import BaseModel
import uuid

from app.models.db import Organisation, Season, Grade, User, ClubMembership, MarketingClub, get_db
from app.services import playhq_client
from app.services import fonts as font_service
from app.services import grade_scope
from app.services.season_kind import season_kind
from app.services import game_sides
from app.services.club_grades import club_game_ids, club_game_ids_clause
from app.services import player_visibility
from app.services import senior_tally
from app.services.sync import sync_organisation, upsert_organisation
from app.services.aggregations import get_upcoming_milestones_for_org, get_recently_achieved_milestones_for_org, get_club_summary
from app.services.fixtures_source import org_grassroots_fixtures
from app.services.season_aliases import resolve_season_filter
from app.routers.auth import get_current_user, get_optional_user, public_junior_hiding, user_can_view_org_private
from app.auth.capabilities import require_cap, RUN_SYNC

router = APIRouter(prefix="/organisations", tags=["organisations"])

_org_sync_running: set = set()
logger = logging.getLogger(__name__)


class OnboardRequest(BaseModel):
    org_id: str
    org_name: str = ""


class OrganisationOut(BaseModel):
    id: uuid.UUID
    name: str
    short_name: str | None
    slug: str | None = None
    primary_color: str | None = None
    accent_color: str | None = None
    logo_url: str | None = None
    # Set when the club has been archived. A post does not use an archived club's stored
    # crest (it is a stale upload; Cricket Australia's own is the better source).
    archived_at: datetime | None = None
    hero_image_url: str | None = None
    theme_mode: str | None = None
    theme_config: dict | None = None
    player_name_format: str | None = None
    # Typography — font_config comes straight off the row; the resolved
    # upload URL/format fields are computed by font_service.public_font_fields
    # and only populated by get_organisation (the list endpoint returns None).
    # Without these, a page that resolves its club through /organisations/{id}
    # (the player profile, the scorecard) themes the club's colours but
    # silently drops its fonts — the club-slug pages get them via /clubs/{slug}.
    font_config: dict | None = None
    font_display_url: str | None = None
    font_display_format: str | None = None
    font_body_url: str | None = None
    font_body_format: str | None = None
    font_mono_url: str | None = None
    font_mono_format: str | None = None

    class Config:
        from_attributes = True


@router.get("/search")
async def search_organisations(q: str = "", _: User = Depends(get_current_user)):
    if not q or len(q.strip()) < 2:
        return []
    results = await playhq_client.search_organisations(q.strip())
    return results


async def _onboard_club_core(
    db: AsyncSession, background_tasks: BackgroundTasks, org_id: str, org_name: str = "",
    auto_yearbooks: bool = False,
) -> tuple[Organisation, uuid.UUID, str]:
    """Create/upsert the club, kick off its first full sync, and best-effort
    link + push its Marketing Directory row — the part of onboarding that's
    identical regardless of who's attaching to it afterwards: an already-
    authenticated user (onboard_organisation, below) or a brand-new one
    created in the same breath (self-serve trial registration,
    routers/self_serve_trial.py). Deliberately does NOT touch club membership
    — callers attach the user themselves, since that part genuinely differs
    (an existing user vs. a new one; a super admin is never attached at all).

    `auto_yearbooks=True` (self-serve trial registration only — see that
    router) builds, narrates and publishes every past season's yearbook once
    this first sync succeeds; the ordinary authenticated-onboard path leaves
    yearbooks untouched, same as it always has.

    NOTE on atomicity: upsert_organisation commits internally (pre-existing
    behaviour, out of scope to change here — it's used elsewhere too). That
    commit durably commits the *whole* session, including anything the caller
    added earlier but hasn't committed yet. Callers that need "nothing exists
    until everything succeeds" should do their own pre-org-creation writes
    (e.g. a new User row) as flush-only before calling this, and treat
    anything after this call's return as no longer cleanly rollback-able."""
    org_data = await playhq_client.get_organisation(org_id)
    if not org_data:
        raise HTTPException(status_code=404, detail="Organisation not found")

    name = org_name.strip() or org_data.get("name") or org_id
    org_data["name"] = name

    from app.services.sync import start_sync_run
    org = await upsert_organisation(db, org_data)
    run_id = await start_sync_run(org.id, "org_full")
    # Same in-memory guard trigger_sync uses, so an admin who clicks "Sync
    # Now" on this club while its own first sync is still running gets
    # "already_running" instead of a second sync racing the first.
    _org_sync_running.add(org_id)
    # The club's crest and colours from Cricket Australia, so a new club looks like
    # itself from the first visit (services/starter_brand.py). Queued BEFORE the
    # sync because background tasks run one after another and a first sync can take
    # an hour; it is one search and one crest fetch, capped by its own timeout, and
    # it never raises. It only fills what is empty, so the New Club form's colours
    # (applied by the caller after this returns, and committed before any
    # background task runs) are left alone.
    background_tasks.add_task(_starter_brand_safe, org.id, org_id, name)
    background_tasks.add_task(_sync_safe, org_id, run_id, "org_full", auto_yearbooks)

    # Link this now-synced org back to its Marketing Directory row immediately —
    # otherwise the link only happens the next time the directory crawler
    # revisits this club (club_directory._link_existing_org), which could be
    # days away. Same matching priority (PlayHQ id, then name), reversed to look
    # up FROM the org. Best-effort: a club that isn't in the directory at all is
    # a normal no-op. Rescoring now (rather than waiting for the nightly
    # refresh) is what makes "we synced the club" show up in the CRM lifecycle/
    # engagement score right away.
    mc = await db.scalar(
        select(MarketingClub).where(MarketingClub.existing_org_id.is_(None),
                                    MarketingClub.playhq_id == org_id))
    if mc is None:
        mc = await db.scalar(
            select(MarketingClub).where(MarketingClub.existing_org_id.is_(None),
                                        func.lower(MarketingClub.name) == name.lower()))
    if mc is not None:
        mc.existing_org_id = org.id
        await db.commit()
        # club_admin's own helper: links the directory row and re-runs the
        # score-based CRM promotion on its own session, after our commit.
        from app.routers.club_admin import _sync_club_to_crm
        _sync_club_to_crm(org.id)

    return org, run_id, name


@router.post("/onboard", status_code=202)
async def onboard_organisation(
    data: OnboardRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    # Determine the caller's single club membership / role.
    membership_res = await db.execute(
        select(ClubMembership).where(ClubMembership.user_id == current_user.id)
    )
    membership = membership_res.scalar_one_or_none()
    is_super = membership is not None and membership.role == "super_admin"

    # A club admin gets one onboard. Once their linked club has data, they're
    # locked out — only a super admin can onboard further clubs.
    if not is_super and membership is not None:
        already = await db.execute(
            text("SELECT 1 FROM seasons WHERE organisation_id = :cid LIMIT 1"),
            {"cid": str(membership.club_id)},
        )
        if already.scalar():
            raise HTTPException(
                status_code=403,
                detail="Your account is already linked to a club. Contact a super admin to onboard another.",
            )

    org, run_id, name = await _onboard_club_core(db, background_tasks, data.org_id, data.org_name)

    # The onboarded club becomes the club admin's linked club.
    if not is_super:
        if membership is not None:
            membership.club_id = org.id
        else:
            db.add(ClubMembership(club_id=org.id, user_id=current_user.id, role="club_admin"))
        await db.flush()
        # The first admin of a club is its primary/owner admin.
        from app.services.memberships import ensure_primary_admin
        await ensure_primary_admin(db, org.id)
        await db.commit()
        # ...and belongs on BetterCricket's internal club-admin list. After the
        # commit, on its own session — never inside this transaction.
        from app.services.admin_contact_list import queue_sync as queue_admin_contact_sync
        queue_admin_contact_sync(org.id)

    return {
        "status": "sync_started",
        "org_id": data.org_id,
        "name": name,
        "run_id": str(run_id),
    }


@router.get("", response_model=list[OrganisationOut])
async def list_organisations(db: AsyncSession = Depends(get_db)):
    # Clubs only: an association socials workspace is not a club (migration 392).
    result = await db.execute(
        select(Organisation).where(Organisation.workspace_kind.is_(None)).order_by(Organisation.name)
    )
    return result.scalars().all()


@router.get("/{org_id}", response_model=OrganisationOut)
async def get_organisation(org_id: str, db: AsyncSession = Depends(get_db)):
    org = await db.get(Organisation, uuid.UUID(org_id))
    if not org:
        raise HTTPException(status_code=404, detail="Organisation not found")
    payload = OrganisationOut.model_validate(org).model_dump()
    # Same resolver the public club payload (clubs.py) uses, so a club's fonts
    # read identically whether the frontend found it by slug or by id.
    payload.update(font_service.public_font_fields(org))
    return payload


def _season_sort_key(s):
    m = _re.search(r'[0-9]{4}', s.name or '')
    year = int(m.group()) if m else 0
    order = s.display_order if s.display_order is not None else 999999
    return (order, -year, s.name or '')


def _year_from_name(name):
    m = _re.search(r'[0-9]{4}', name or '')
    return int(m.group()) if m else 0


@router.get("/{org_id}/seasons")
async def get_org_seasons(org_id: str, db: AsyncSession = Depends(get_db)):
    from app.services.season_aliases import load_active_alias_map, load_reverse_alias_map

    result = await db.execute(
        select(Season).where(Season.organisation_id == uuid.UUID(org_id))
    )
    all_seasons = list(result.scalars().all())
    alias_map = await load_active_alias_map(db, org_id)
    reverse_map = await load_reverse_alias_map(db, org_id)
    name_by_id = {str(s.id): s.name for s in all_seasons}

    # Hide rows that are currently merged into another season.
    canonical_seasons = [s for s in all_seasons if str(s.id) not in reverse_map]
    # Newest first. Within one year the summer season (which starts in October)
    # comes before the winter one (which ended that September), as the dropdown
    # reads best newest to oldest.
    canonical_seasons.sort(key=lambda s: (
        -_year_from_name(s.name), season_kind(s.name) != "", s.name or ''))
    # A club that counts winter and summer as one season lists one row per year:
    # picking either returns the whole year (resolve_season_filter), so two
    # entries would be the same answer twice. The summer row stands for the year,
    # the same row the season table folds onto (aggregations._SEASON_FOLD_CTE).
    org_row = await db.get(Organisation, uuid.UUID(org_id))
    if org_row is not None and org_row.amalgamate_seasons:
        picked: dict = {}
        for s in sorted(canonical_seasons, key=lambda x: (season_kind(x.name) != "", str(x.id))):
            if s.year is not None and s.year not in picked:
                picked[s.year] = s.id
        canonical_seasons = [s for s in canonical_seasons
                             if s.year is None or picked.get(s.year) == s.id]

    out = []
    for s in canonical_seasons:
        aliases = [
            {"id": aid, "name": name_by_id.get(aid, "")}
            for aid in alias_map.get(str(s.id), [])
        ]
        out.append({
            "id": str(s.id),
            "name": s.name,
            "year": s.year,
            "synced_at": s.synced_at,
            "aliases": aliases,
        })
    return out


@router.get("/{org_id}/grades")
async def get_org_grades(
    org_id: str,
    season_id: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    viewer: User | None = Depends(get_optional_user),
):
    params = {"org_id": org_id}
    season_clause = ""
    if season_id:
        # A club's real-world season can be split across several Season rows
        # (one per competition/grassroots season GUID — e.g. an Over 60s comp
        # reports under a different season id than the mainline grades even
        # though it's "the same year"), so scope to every season row sharing
        # the picked season's year/aliases, not just its exact id.
        season_ids = await resolve_season_filter(db, org_id, season_id)
        season_clause = "AND g.season_id = ANY(:season_ids)"
        params["season_ids"] = season_ids
    # Public callers only see grades the club shares; its own admins see all.
    public_clause = ""
    if not await user_can_view_org_private(db, viewer, org_id):
        public_clause = "AND g.is_public IS NOT FALSE"
    # A club that hides its juniors also drops their grades from the picker.
    hiding = await public_junior_hiding(db, viewer, org_id, with_players=False)
    if hiding.active:
        public_clause += " AND NOT (g.id = ANY(CAST(:jh_grades AS uuid[])))"
        params["jh_grades"] = [str(x) for x in hiding.grade_ids]
    result = await db.execute(
        text(f"""
            SELECT display_name FROM (
                SELECT DISTINCT COALESCE(gdn.display_name_override, am.canonical_name, g.name) AS display_name
                FROM grades g
                JOIN seasons s ON s.id = g.season_id
                LEFT JOIN LATERAL (
                    -- A grade merge renames an alias (e.g. CA's newer "Men's
                    -- First Grade") to a canonical name (e.g. "1st Grade") for
                    -- continuity of records. Map aliased rows to their
                    -- canonical name rather than dropping them, or a season
                    -- whose grade row only exists under the alias name (like
                    -- the current one, post CA rename) loses the grade
                    -- entirely instead of showing it under its canonical name.
                    SELECT canonical_name FROM grade_merge_logs gml
                    WHERE gml.org_id = CAST(:org_id AS UUID)
                      AND gml.alias_name = g.name
                      AND gml.undone_at IS NULL
                    LIMIT 1
                ) am ON TRUE
                LEFT JOIN LATERAL (
                    SELECT g2.display_name_override FROM grades g2
                    JOIN seasons s2 ON s2.id = g2.season_id
                    WHERE s2.organisation_id = CAST(:org_id AS UUID)
                      AND g2.name = COALESCE(am.canonical_name, g.name)
                      AND g2.display_name_override IS NOT NULL
                    LIMIT 1
                ) gdn ON TRUE
                WHERE s.organisation_id = CAST(:org_id AS UUID)
                  {season_clause}
                  {public_clause}
            ) sub
            ORDER BY
                NULLIF(regexp_replace(display_name, '[^0-9].*', ''), '')::int NULLS LAST,
                display_name
        """),
        params,
    )
    # The club's own reading order (Manage Grades -> Order) rides along so a
    # picker can follow it. Additive: `name` and the row order are exactly what
    # they were, and a grade the club has not placed carries null.
    from app.services.aggregations import _org_grade_display_orders
    orders = await _org_grade_display_orders(db, org_id)
    return [{"name": row.display_name, "display_order": orders.get(row.display_name)}
            for row in result]


@router.get("/{org_id}/grade-categories")
async def get_org_grade_categories(
    org_id: str,
    db: AsyncSession = Depends(get_db),
    viewer: User | None = Depends(get_optional_user),
):
    """Which grade categories and formats this club runs, and what counts by default.

    Public and cheap: every stats page needs it to decide which toggles to draw
    at all. A club with no junior programme gets an empty `available` and
    therefore no toggles, which is also the case where the filter itself is a
    no-op — the two answers agree by construction. `available_formats` follows
    the same rule for the match-type axis, and is legitimately empty for a club
    whose games predate `games.match_format` being recorded and whose grade
    names say nothing about format.
    """
    hiding = await public_junior_hiding(db, viewer, org_id, with_players=False)
    available = await grade_scope.org_available_categories(db, org_id)
    competitions = await grade_scope.org_available_competitions(db, org_id)
    if hiding.active:
        # The Juniors toggle and the junior competitions are for a club that
        # shows its juniors. A pill that can only ever answer "nothing" is
        # worse than no pill.
        available = [c for c in available if c != "junior"]
        competitions = [c for c in competitions if c["id"] not in hiding.competition_ids]
    tally = await senior_tally.load_rules(db, org_id)
    return {
        "juniors_hidden": bool(hiding.active),
        "available": available,
        # What this club leaves out of its senior tally, so a board can say so.
        # Same shape as `grade_scope.not_senior`. None for a club that counts it all.
        "not_senior": ({"formats": list(tally.formats),
                        "names": [*tally.competition_names, *tally.grade_names]} if tally.any else None),
        "default": list(await grade_scope.club_default_categories(db, org_id)),
        "available_formats": await grade_scope.org_available_formats(db, org_id),
        # The club's competitions, so a page can draw the third filter row from
        # the request it already makes. A club with fewer than two has nothing
        # to choose between and the row doesn't render — the same rule the
        # empty `available` above follows.
        "available_competitions": competitions,
        # Whether the club has opted its public Competition surfaces in. Off by
        # default; it gates the filter pill row and decides what "All" means
        # (the club's own competitions summed, vs Cricket Australia's lifetime
        # totals — see useGradeFilters).
        "show_competition_filters": await grade_scope.org_show_competition_filters(db, org_id),
    }


@router.get("/{org_id}/competitions")
async def get_org_competitions(
    org_id: str,
    season_id: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    viewer: User | None = Depends(get_optional_user),
):
    """The club's record in each competition it has played, and its grades.

    Answers "how did we go in the Border Cup" without switching a filter, and
    is the CLUB half of the by-competition breakdown; ``grades`` is the TEAM
    half, every grade listed under its own competition — which is what
    separates a side that plays in more than one during a single season.

    Public, and read from the per-innings scorecards, because Cricket
    Australia's season aggregates carry no grade and so can say nothing about
    which competition a run was scored in.
    """
    from app.services import competition_stats
    # A club that hides its juniors drops their competitions from every list here.
    hiding = await public_junior_hiding(db, viewer, org_id, with_players=False)
    drop = hiding.competition_ids if hiding.active else ()
    club = competition_stats.without_competitions(
        await competition_stats.club_competition_breakdown(db, org_id, season_id), drop)
    return {
        **club,
        "grades": competition_stats.without_competitions(
            await competition_stats.competition_grade_breakdown(db, org_id, season_id), drop),
        "available": [
            c for c in await grade_scope.org_available_competitions(db, org_id)
            if c["id"] not in set(drop)
        ],
    }


@router.get("/{org_id}/seasons/{season_id}/grades")
async def get_season_grades(
    org_id: str, season_id: str,
    db: AsyncSession = Depends(get_db),
    viewer: User | None = Depends(get_optional_user),
):
    hiding = await public_junior_hiding(db, viewer, org_id, with_players=False)
    q = select(Grade).where(Grade.season_id == uuid.UUID(season_id))
    if hiding.active:
        q = q.where(Grade.id.not_in(list(hiding.grade_ids)))
    result = await db.execute(
        q.order_by(text("NULLIF(regexp_replace(grades.name, '[^0-9].*', ''), '')::int NULLS LAST"), Grade.name)
    )
    grades = result.scalars().all()
    if grades:
        seen: set[str] = set()
        out = []
        for g in grades:
            if g.name not in seen:
                seen.add(g.name)
                out.append({"id": str(g.id), "name": g.name})
        return out

    # Grades are seeded into the DB during sync; no live API fallback needed.
    return []


async def _hidden_for(db, org_id, viewer) -> set:
    """Players this viewer must not be shown, or an empty set for a club admin."""
    if await user_can_view_org_private(db, viewer, org_id):
        return set()
    return await player_visibility.hidden_player_ids(db, org_id)


@router.get("/{org_id}/upcoming-milestones")
async def get_upcoming_milestones(
    org_id: str,
    limit: int = 20,
    db: AsyncSession = Depends(get_db),
    viewer: User | None = Depends(get_optional_user),
):
    rows = await get_upcoming_milestones_for_org(db, org_id, limit)
    return player_visibility.drop_hidden(rows, await _hidden_for(db, org_id, viewer))


@router.get("/{org_id}/recently-achieved-milestones")
async def get_recently_achieved_milestones(
    org_id: str,
    db: AsyncSession = Depends(get_db),
    viewer: User | None = Depends(get_optional_user),
):
    rows = await get_recently_achieved_milestones_for_org(db, org_id)
    return player_visibility.drop_hidden(rows, await _hidden_for(db, org_id, viewer))


@router.get("/{org_id}/summary")
async def get_org_summary(
    org_id: str,
    season_id: str | None = None,
    grade_id: str | None = None,
    categories: str | None = Query(
        None,
        description=(
            "Comma-separated grade categories to count — senior, junior, womens, "
            "masters, mixed, or 'all'. Omit for the club's own default."
        ),
    ),
    formats: str | None = Query(
        None,
        description=(
            "Comma-separated match formats to count — two_day, one_day, t20, or "
            "'all'. Matched per fixture off each game's own match_format. "
            "Omit for no format filter."
        ),
    ),
    competitions: str | None = Query(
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
    # W/L/D/total_games/win_rate are computed from our own synced games inside
    # get_club_summary (DB-first) — the old PlayHQ Partner override is retired.
    hiding = await public_junior_hiding(db, viewer, org_id, with_players=False)
    scope = await grade_scope.resolve_scope(
        db, org_id, categories, formats=formats, competitions=competitions,
        hidden_grade_ids=hiding.grade_ids, senior_tally=True,
    )
    summary = await get_club_summary(db, org_id, season_id, grade_id, scope=scope)
    summary["scope"] = scope.as_meta()
    # The club-level totals stay whole (a hidden player's runs still happened
    # and the club still scored them); only the named per-player shelves —
    # leading run scorer, wicket taker and the like — lose a hidden name.
    return player_visibility.prune_hidden(summary, await _hidden_for(db, org_id, viewer))


@router.get("/{org_id}/fixtures")
async def get_org_fixtures(
    org_id: str,
    db: AsyncSession = Depends(get_db),
    viewer: User | None = Depends(get_optional_user),
):
    """Fetch upcoming fixtures from the Grassroots /scores API (DB grades → live
    per-grade match list). Replaces the retired PlayHQ Partner path."""
    org = await db.get(Organisation, uuid.UUID(org_id))
    if not org:
        return []
    hiding = await public_junior_hiding(db, viewer, org_id, with_players=False)
    fixtures = await org_grassroots_fixtures(db, org, hidden_grade_ids=hiding.grade_ids)
    upcoming = [
        {
            "id": fx["id"],
            "home_team": fx["home_team"],
            "away_team": fx["away_team"],
            "date": fx["played_at"],
            "time": fx.get("time"),
            "grade": fx.get("grade_name") or "",
            "season": fx.get("season_name") or "",
            "round": fx.get("round"),
            "venue": fx.get("venue"),
        }
        for fx in fixtures
    ]
    return upcoming[:20]


@router.get("/{org_id}/lineups")
async def get_org_lineups(
    org_id: str,
    mode: str = Query("upcoming", pattern="^(upcoming|past)$"),
    season_id: str | None = None,
    grade_id: str | None = None,
    category: str | None = None,
    finals_only: bool = False,
    offset: int = Query(0, ge=0),
    limit: int = Query(6, ge=1, le=20),
    db: AsyncSession = Depends(get_db),
    viewer: User | None = Depends(get_optional_user),
):
    """Published team lists, live from the Grassroots feed (public).

    Clubs publish their side on play.cricket.com.au ahead of the game and
    Grassroots serves it on the plain match record — see services/lineups.py.
    ``mode=upcoming`` reads the club's scheduled fixtures (falling back to its
    most recent games when nothing is scheduled, so the page is never blank in
    the off-season); ``mode=past`` walks back through played games, optionally
    filtered by season and grade, with ``offset``/``limit`` paging.

    ``category`` (one of `grade_labels.GRADE_CATEGORIES` — senior/junior/
    womens/masters/mixed) filters to grades classified that way — a club's
    actual Senior/Junior/Women's split, not a per-player attribute. ``finals_only``
    filters to games whose round name says so (the same `is_final` flag
    `sync.py` sets once a match is played).

    A side its club hasn't published yet comes back with an empty player list
    and ``published: false`` rather than being hidden — "not named yet" is the
    normal state early in the week and worth showing as such.

    Bounded on purpose: each match is a live upstream fetch (short-TTL cached),
    so a page asks for a handful at a time rather than a whole season.
    """
    org = await db.get(Organisation, uuid.UUID(org_id))
    if not org:
        raise HTTPException(status_code=404, detail="Organisation not found")

    from app.services.lineups import org_lineups
    from app.services.grade_labels import (
        GRADE_CATEGORIES, category_for_name, category_label, org_grade_categories,
    )

    if category and category not in GRADE_CATEGORIES:
        raise HTTPException(status_code=400, detail="Invalid category")

    categories = await org_grade_categories(db, org.id)
    hiding = await public_junior_hiding(db, viewer, org_id, with_players=False)
    # Which categories actually occur among the org's grades — so the frontend
    # only ever offers a filter option that could return something. A club that
    # hides its juniors is not offered the Juniors tab.
    available_categories = [
        {"key": c, "label": category_label(c)}
        for c in ("senior", "junior", "womens", "masters", "mixed")
        if c in categories.values() and not (hiding.active and c == "junior")
    ]

    # Grade rows whose effective category matches the request — resolved once
    # in Python (category may be an unconfirmed suggestion, not a DB column) so
    # the games query below can filter on a plain grade_id list.
    category_grade_ids: list[uuid.UUID] | None = None
    if category:
        gid_res = await db.execute(
            text(
                "SELECT gr.id, gr.name FROM grades gr "
                "JOIN seasons s ON s.id = gr.season_id WHERE s.organisation_id = :org"
            ),
            {"org": org.id},
        )
        category_grade_ids = [
            gid for gid, gname in gid_res.fetchall()
            if category_for_name(categories, gname) == category
        ]

    async def _played(off: int, lim: int) -> list[str]:
        """Synced games, newest first. Only 'api' games have a Grassroots match
        behind them — a manually-uploaded scorecard has no upstream team list."""
        # A game belongs to no club: a fixture another synced club created first sits under
        # THAT club's season and grade rows, so "ours" is owner OR home/away side (the same
        # predicate the Games list below uses), and season and grade match across clubs.
        where = ["(g.organisation_id = :org OR g.home_org_id = :org OR g.away_org_id = :org)",
                 "g.source = 'api'", "g.played_at IS NOT NULL"]
        params: dict = {"org": org.id, "lim": lim, "off": off}
        if season_id:
            # Expand to the season's aliases so a merged-away season id still
            # matches its canonical games, and to the other clubs' rows of the same season.
            season_ids = await resolve_season_filter(db, org.id, season_id, include_shared=True)
            where.append("g.season_id = ANY(:season_ids)")
            params["season_ids"] = [uuid.UUID(s) for s in (season_ids or [season_id])]
        if grade_id:
            where.append(
                "g.grade_id IN (SELECT gx.id FROM grades gx WHERE gx.id = :grade_id"
                " OR (gx.grassroots_id IS NOT NULL AND gx.grassroots_id ="
                " (SELECT gy.grassroots_id FROM grades gy WHERE gy.id = :grade_id)))")
            params["grade_id"] = uuid.UUID(grade_id)
        if category_grade_ids is not None:
            where.append("g.grade_id = ANY(:category_grade_ids)")
            params["category_grade_ids"] = category_grade_ids
        if finals_only:
            where.append("g.is_final = TRUE")
        if hiding.active:
            where.append("(g.grade_id IS NULL OR NOT (g.grade_id = ANY(:jh_grades)))")
            params["jh_grades"] = list(hiding.grade_ids)
        res = await db.execute(
            text(
                f"SELECT g.id::text FROM v_effective_games g WHERE {' AND '.join(where)} "
                "ORDER BY g.played_at DESC, g.id LIMIT :lim OFFSET :off"
            ),
            params,
        )
        return [r[0] for r in res.fetchall()]

    if mode == "past":
        # One extra row tells the page whether a "load more" is worth offering.
        ids = await _played(offset, limit + 1)
        has_more = len(ids) > limit
        match_ids, source = ids[:limit], "past"
    else:
        fixtures = await org_grassroots_fixtures(db, org, hidden_grade_ids=hiding.grade_ids)
        if category:
            fixtures = [fx for fx in fixtures if fx.get("category") == category]
        if finals_only:
            fixtures = [fx for fx in fixtures if fx.get("is_final")]
        by_id = {fx["id"]: fx for fx in fixtures if fx.get("id")}
        match_ids = list(by_id.keys())[:limit]
        has_more = False
        source = "fixtures"
        if not match_ids:
            ids = await _played(0, limit + 1)
            has_more = len(ids) > limit
            match_ids, source = ids[:limit], "recent"

    matches = await org_lineups(db, org, match_ids) if match_ids else []
    if source in ("past", "recent"):
        # Annotate each DB-sourced match with its own grade's category/is_final
        # — org_lineups() returns Grassroots' own payload shape, which knows
        # nothing about our category system.
        g_res = await db.execute(
            text(
                "SELECT g.id::text, gr.name, g.is_final FROM v_effective_games g "
                "LEFT JOIN grades gr ON gr.id = g.grade_id WHERE g.id::text = ANY(:ids)"
            ),
            {"ids": [m["match_id"] for m in matches]},
        )
        by_match = {mid: (gname, is_final) for mid, gname, is_final in g_res.fetchall()}
        for m in matches:
            gname, is_final = by_match.get(m["match_id"], (None, False))
            cat = category_for_name(categories, gname) if gname else None
            m["category"] = cat
            m["category_label"] = category_label(cat) if cat else None
            m["is_final"] = bool(is_final)
    else:
        # 'fixtures' source already carries category/is_final per fixture.
        for m in matches:
            fx = by_id.get(m["match_id"])
            m["category"] = fx.get("category") if fx else None
            m["category_label"] = category_label(fx["category"]) if fx and fx.get("category") else None
            m["is_final"] = bool(fx.get("is_final")) if fx else False

    return {
        "source": source,
        "offset": offset,
        "has_more": has_more,
        "categories": available_categories,
        "matches": matches,
    }


@router.get("/{org_id}/lineups/{match_id}")
async def get_org_lineup_one(
    org_id: str, match_id: str,
    db: AsyncSession = Depends(get_db),
    viewer: User | None = Depends(get_optional_user),
):
    """One match's published lineup — for deep-linking straight from a
    Fixtures-page row instead of making a supporter hunt through the Lineups
    list for it. Same payload shape as one entry of the list endpoint's
    ``matches`` array, so the frontend renders it with the same component."""
    org = await db.get(Organisation, uuid.UUID(org_id))
    if not org:
        raise HTTPException(status_code=404, detail="Organisation not found")
    # A junior game's lineup reads as absent to the public of a club that hides
    # its juniors. Only a game we hold can be placed; an upcoming fixture that
    # is not in our database yet carries no grade of ours to judge it by.
    hiding = await public_junior_hiding(db, viewer, org_id, with_players=False)
    if hiding.active:
        gid = await db.scalar(
            text("SELECT grade_id FROM v_effective_games WHERE id::text = :m"), {"m": match_id})
        if gid is not None and gid in hiding.grade_ids:
            raise HTTPException(status_code=404, detail="No lineup found for that match")
    from app.services.lineups import match_lineups
    data = await match_lineups(db, org, match_id)
    if not data:
        raise HTTPException(status_code=404, detail="No lineup found for that match")
    return data


STARTER_BRAND_TIMEOUT = 45.0


async def _starter_brand_safe(org_uuid: uuid.UUID, ca_org_id: str, name: str) -> None:
    """Give a new club its starter crest and colours, never holding up the first
    sync queued behind it for longer than ``STARTER_BRAND_TIMEOUT``."""
    import asyncio
    import logging
    from app.services.starter_brand import apply_starter_brand
    try:
        await asyncio.wait_for(apply_starter_brand(org_uuid, ca_org_id, name), STARTER_BRAND_TIMEOUT)
    except Exception as e:  # noqa: BLE001 - includes the timeout; never fails onboarding
        logging.getLogger(__name__).warning(f"Starter brand skipped for {ca_org_id}: {e!r}")


async def _sync_safe(org_id: str, run_id: uuid.UUID, kind: str = "org_full", auto_yearbooks: bool = False,
                     since: date | None = None):
    from app.services.sync import finish_sync_run, pause_sync_run, cancel_sync_run, SyncControlSignal
    from app.services import public_cache
    import logging
    try:
        stats = await sync_organisation(org_id, run_id=run_id, kind=kind, since=since)
        await finish_sync_run(run_id, stats if isinstance(stats, dict) else {})

        # Self-serve registration's first full sync: build, narrate and publish
        # every past season's yearbook once the club's data is actually in, so
        # a brand-new club gets a full yearbook archive with no admin action
        # needed. Isolated try/except with its own session — a yearbook
        # failure must never look like a sync failure (finish_sync_run has
        # already recorded success above).
        if auto_yearbooks:
            try:
                from app.models.db import async_session_maker
                from app.routers.yearbooks import auto_generate_and_publish_all_yearbooks
                async with async_session_maker() as s:
                    yb_result = await auto_generate_and_publish_all_yearbooks(s, org_id)
                logging.getLogger(__name__).info(f"Self-serve yearbook auto-generate for {org_id}: {yb_result}")
            except Exception as ye:
                logging.getLogger(__name__).warning(f"Self-serve yearbook auto-generate failed for {org_id}: {ye}")

        # Group the club's grades into competitions the moment its first full
        # sync lands, rather than leaving a brand-new club to wait for the
        # 02:30 nightly pass and open Manage Grades on "not in a competition".
        # The sync writes each grade's association as it goes, so by here the
        # club has everything the grouping needs.
        #
        # `maybe_group_club` owns the decision and never raises: it skips a
        # club whose remaining gap is Cricket Australia's own, and skips a run
        # already in flight, so calling it after every full sync costs nothing
        # once a club has settled. The nightly job stays as it is — a club that
        # played nothing in a period never reaches a sync at all, which is why
        # that pass exists.
        try:
            from app.services import competition_grouping
            grouped = await competition_grouping.maybe_group_club(org_id)
            if grouped.get("ran"):
                logging.getLogger(__name__).info(
                    f"Competition grouping after full sync for {org_id}: {grouped}")
                # The sync has already asked for the club's public answers to be built, and a club's first
                # sync should not wait on the yearbooks above; grouping changes what a competition filter
                # counts, so build them again.
                public_cache.schedule(org_id, "post_sync")
        except Exception as ge:
            logging.getLogger(__name__).warning(
                f"Competition grouping after full sync failed for {org_id}: {ge}")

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
                pairs = await match_pairing.reconcile_org(_db, org_id)
            if pairs.get("changed"):
                logging.getLogger(__name__).info(
                    f"Match pairing after full sync for {org_id}: {pairs}")
                # Pairing changes which matches count, so the public answers built at the end of the sync
                # are out of date.
                public_cache.schedule(org_id, "post_sync")
        except Exception as pe:
            logging.getLogger(__name__).warning(
                f"Match pairing after full sync failed for {org_id}: {pe}")
    except SyncControlSignal as sig:
        # Pause/Cancel from the Super Admin All Clubs page — not a crash.
        if sig.action == "pause":
            await pause_sync_run(run_id, {})
        else:
            await cancel_sync_run(run_id, {})
        logging.getLogger(__name__).info(f"Sync {sig.action} for {org_id}")
    except Exception as exc:
        import traceback
        logging.getLogger(__name__).error(f"Sync crashed for {org_id}: {exc}\n{traceback.format_exc()}")
        await finish_sync_run(run_id, {}, f"Unexpected error: {exc}")
    finally:
        _org_sync_running.discard(org_id)


@router.post("/{org_id}/sync", status_code=202)
async def trigger_sync(org_id: str, background_tasks: BackgroundTasks, _user: User = Depends(require_cap(RUN_SYNC))):
    from app.services.sync import start_sync_run
    if org_id in _org_sync_running:
        return {"status": "already_running", "org_id": org_id}
    org_uuid = uuid.UUID(org_id)
    run_id = await start_sync_run(org_uuid, "org_full", triggered_by_user_id=_user.id)
    _org_sync_running.add(org_id)
    background_tasks.add_task(_sync_safe, org_id, run_id, "org_full")
    return {"status": "sync_started", "org_id": org_id, "run_id": str(run_id)}


@router.post("/{org_id}/sync/quick", status_code=202)
async def trigger_quick_sync(org_id: str, background_tasks: BackgroundTasks, _user: User = Depends(require_cap(RUN_SYNC))):
    """Quick Sync: pull only the last QUICK_LOOKBACK_DAYS of fixtures.

    The same incremental code path the scheduled sync uses (``since=``), so it
    is a full sync with a smaller input set and never a different one. Run
    under its own kind, ``org_quick``, which is NOT a watermark kind: a quick
    sync after a month of silence must not make the next scheduled run think
    the club is up to date and skip the weeks in between."""
    from app.services import auto_sync
    from app.services.sync import start_sync_run
    if org_id in _org_sync_running:
        return {"status": "already_running", "org_id": org_id}
    org_uuid = uuid.UUID(org_id)
    since = auto_sync.quick_sync_since()
    run_id = await start_sync_run(org_uuid, auto_sync.QUICK_KIND, triggered_by_user_id=_user.id)
    _org_sync_running.add(org_id)
    background_tasks.add_task(_sync_safe, org_id, run_id, auto_sync.QUICK_KIND, False, since)
    return {"status": "sync_started", "org_id": org_id, "run_id": str(run_id),
            "since": since.isoformat()}


@router.get("/{org_id}/results")
async def get_org_results(
    org_id: str,
    season_id: str | None = None,
    grade_id: str | None = None,
    finals_only: bool = False,
    categories: str | None = Query(
        None,
        description=(
            "Comma-separated grade categories to count — senior, junior, womens, "
            "masters, mixed, or 'all'. Omit for the club's own default."
        ),
    ),
    formats: str | None = Query(
        None,
        description=(
            "Comma-separated match formats to count — two_day, one_day, t20, or "
            "'all'. Matched per fixture off each game's own match_format. "
            "Omit for no format filter."
        ),
    ),
    competitions: str | None = Query(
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
    """Return all synced game results for the org from the DB, grouped-friendly flat list."""
    # A game is 'ours' if any of: (a) we're recorded as home_org_id/away_org_id
    # on the row itself — the reliable per-club signal set at sync time (see
    # migration 167) for a shared games.id row between two both-synced clubs,
    # (b) the game's own grade belongs to our org (the ordinary, non-shared
    # case), (c) one of our players has a recorded appearance in it
    # (belt-and-suspenders for a shared row synced before its home/away org id
    # was backfilled), or (d) it's a manual game we created (checked via the
    # view's own `organisation_id` — see migration 169; a bare `g.source =
    # 'manual'` here used to mean ANY club's manual game read as "ours" on
    # every other club's results, a cross-club leak). NOT purely
    # grade-ownership — a shared grade's game.grade_id belongs to whichever
    # club's sync created the row first, so a club that synced second would
    # otherwise never see its own wins at all (the historical bug: an INNER
    # JOIN through grade->season->org silently excluded these before the
    # WHERE clause's appearance check was even reached). Matching the org's
    # name against the free-text home_team/away_team CA supplies is
    # deliberately avoided — silently zeroes every result for a club whose
    # CA-recorded team text doesn't literally contain the org's first
    # name-token (e.g. a hyphenated name like "Bayswater-Postels" spelled
    # differently by CA). Mirrors ``_club_results`` so the headline matches
    # this list.
    #
    # grade_id is LEFT JOINed (not INNER) so a shared game whose grade_id
    # belongs to the OTHER club still returns a row — grade_name then
    # describes whichever club's grade row is actually attached, which is
    # fine since it's just descriptive text for the same real competition.
    # season is now joined off the view's own `season_id` (migration 169),
    # not via grade->season — a manual game always has `season_id` set even
    # when it has no grade (the upload form allows "— none —" for Grade), so
    # this is what actually fixed those games disappearing from this page. A
    # grade_id/season_id filter still needs to match a shared game under a
    # foreign grade row, so it compares via grassroots_id (the raw CA guid,
    # shared across every club's per-club grade/season rows for the same
    # real grade/season — see migration 067) rather than requiring the
    # literal id to match.
    # g.result is ALSO relative to whichever club's sync wrote it first
    # (classify_match_result computes it against that syncing org's own
    # team) — the exact same single-column-can't-hold-two-perspectives issue
    # opp_org_id had. Now that shared games are visible to the OTHER club
    # too, its stored result can read backwards for them. g.winning_team is
    # the actual winning team's name (neutral, not org-relative), so it's
    # re-derived here against OUR home/away side instead of trusted as
    # stored — falling back to the raw g.result when winning_team is NULL
    # (a symmetric draw/tie/no-result, or a row where home_org_id/
    # away_org_id can't place either side, e.g. not yet backfilled).
    # A match imported from a club's own scorebook names its opposition and
    # leaves home/away blank, because the scorebook never recorded which was
    # which. The list still has to name both sides, so a blank pair on a
    # manual game falls back to the club and its opposition, and
    # home_away_known says the order is not a claim. Same rule the match page
    # (games.get_scorecard) applies, so the list and the page agree.
    sides = game_sides.sides_sql(
        "g", "SELECT o.name FROM organisations o WHERE o.id = CAST(:org_id AS UUID)")
    query = f"""
        SELECT g.id, g.played_at,
               {sides},
               CASE
                   WHEN g.winning_team IS NULL THEN g.result
                   WHEN g.home_org_id = CAST(:org_id AS UUID) AND g.winning_team = g.home_team THEN 'WIN'
                   WHEN g.home_org_id = CAST(:org_id AS UUID) AND g.winning_team = g.away_team THEN 'LOSS'
                   WHEN g.away_org_id = CAST(:org_id AS UUID) AND g.winning_team = g.away_team THEN 'WIN'
                   WHEN g.away_org_id = CAST(:org_id AS UUID) AND g.winning_team = g.home_team THEN 'LOSS'
                   ELSE g.result
               END AS result,
               g.winning_team,
               COALESCE(gr.display_name_override, gr.name) AS grade_name,
               gr.id AS grade_id,
               g.match_format,
               g.status,
               s.id AS season_id, s.name AS season_name
        FROM v_effective_games g
        LEFT JOIN grades gr ON gr.id = g.grade_id
        LEFT JOIN seasons s ON s.id = g.season_id
        WHERE {club_game_ids_clause()}
    """
    params: dict = {"org_id": org_id, "club_game_ids": await club_game_ids(db, org_id)}

    if season_id:
        query += """ AND (
            s.id = CAST(:season_id AS UUID)
            OR (s.grassroots_id IS NOT NULL AND s.grassroots_id = (
                SELECT grassroots_id FROM seasons WHERE id = CAST(:season_id AS UUID)
            ))
        )"""
        params["season_id"] = season_id
    if grade_id:
        query += """ AND (
            gr.id = CAST(:grade_id AS UUID)
            OR (gr.grassroots_id IS NOT NULL AND gr.grassroots_id = (
                SELECT grassroots_id FROM grades WHERE id = CAST(:grade_id AS UUID)
            ))
        )"""
        params["grade_id"] = grade_id
    if finals_only:
        query += " AND g.is_final = TRUE"
    # Grade-type / match-type scope. An explicitly picked grade beats it, the
    # same rule the leaderboards follow.
    hiding = await public_junior_hiding(db, viewer, org_id, with_players=False)
    scope = await grade_scope.resolve_scope(
        db, org_id, categories, formats=formats, competitions=competitions,
        hidden_grade_ids=hiding.grade_ids,
    )
    if grade_id:
        scope = scope.formats_only()
    if scope.active:
        query += scope.clause("g.grade_id")
        scope.bind(params)
    query += " ORDER BY g.played_at DESC"
    rows = await db.execute(text(query), params)
    return [
        {
            "id": str(r.id),
            "played_at": r.played_at.isoformat() if r.played_at else None,
            "home_team": r.home_team,
            "away_team": r.away_team,
            # False for a scorebook import whose sides are named from the
            # club and its opposition rather than a recorded home/away.
            "home_away_known": bool(r.home_away_known),
            "result": r.result,
            "winning_team": r.winning_team,
            "grade_name": r.grade_name,
            "grade_id": str(r.grade_id) if r.grade_id else None,
            # The fixture's own format, so a results list can label a game
            # rather than making the reader guess from the grade name.
            "match_format": r.match_format,
            # CA's own status for the fixture (migration 266). Carried so a
            # results list can say ABANDONED instead of leaving the result
            # column blank and reading as though the game is missing.
            "status": r.status,
            "season_id": str(r.season_id) if r.season_id else None,
            "season_name": r.season_name,
        }
        for r in rows
    ]


@router.get("/{org_id}/grades/{grade_id}/info")
async def get_grade_info(org_id: str, grade_id: str, db: AsyncSession = Depends(get_db)):
    grade = await db.get(Grade, uuid.UUID(grade_id))
    if not grade:
        raise HTTPException(status_code=404, detail="Grade not found")
    season = await db.get(Season, grade.season_id)
    return {
        "id": str(grade.id),
        "name": grade.display_name_override or grade.name,
        "season_id": str(grade.season_id),
        "season_name": season.name if season else None,
    }


@router.get("/{org_id}/sync-logs")
async def get_sync_logs(org_id: str, db: AsyncSession = Depends(get_db)):
    from app.models.db import SyncRun
    org_uuid = uuid.UUID(org_id)
    res = await db.execute(
        select(SyncRun)
        .where(SyncRun.org_id == org_uuid)
        .order_by(SyncRun.started_at.desc())
        .limit(30)
    )
    runs = res.scalars().all()
    return [
        {
            "id": str(r.id),
            "kind": r.kind,
            "status": r.status,
            "started_at": r.started_at.isoformat() if r.started_at else None,
            "completed_at": r.completed_at.isoformat() if r.completed_at else None,
            "stats": r.stats or {},
            "error": r.error,
        }
        for r in runs
    ]
