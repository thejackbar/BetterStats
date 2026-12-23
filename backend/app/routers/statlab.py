"""StatLab routes — flexible query engine + saved reports."""
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, Query, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update, delete, text, func
from pydantic import BaseModel, Field
from typing import Optional, Any
import json
import re
import uuid

from app.auth.capabilities import (
    MANAGE_REPORTS, membership_has_capability, PRIVILEGED_ROLES,
)
from app.models.db import get_db, SavedReport, User, ClubMembership, Organisation
from app.routers.auth import get_current_user, get_current_club, get_optional_user, public_junior_hiding
from app.services import player_visibility
from app.services import statlab as svc
from app.services import grade_scope
from app.services import statlab_cache


async def _user_can_manage_reports(db: AsyncSession, user: User, club: Organisation) -> bool:
    """True when the user has the MANAGE_REPORTS capability on this club.

    A user has one membership, at their home club. Anywhere else the request's
    club is an acted-as one: a super admin may act in any club, and a club admin
    in a club a Super Admin has linked to theirs (services/club_links.py). Both
    imply every capability. (This used to read ``user.role``, which does not
    exist on the User model, so it raised for anyone outside their home club.)"""
    row = await db.execute(
        select(ClubMembership).where(ClubMembership.user_id == user.id)
    )
    m = row.scalar_one_or_none()
    if not m:
        return False
    if m.club_id == club.id:
        return membership_has_capability(m.role, m.capabilities, MANAGE_REPORTS) and (
            m.role in PRIVILEGED_ROLES or MANAGE_REPORTS not in (getattr(m, "view_only_caps", None) or []))
    if m.role == "super_admin":
        return True
    if m.role == "club_admin":
        from app.services import club_links
        return await club_links.covers_club(db, m.club_id, club.id)
    return False


router = APIRouter(prefix="/statlab", tags=["statlab"])


# ─── Schema ─────────────────────────────────────────────────────────────────────

@router.get("/schema")
async def get_schema():
    """Return the catalogue of query targets, metrics, context filters, operators
    and derived queries available to the StatLab UI."""
    return svc.schema()


# ─── Main query ────────────────────────────────────────────────────────────────

def _serialise(rows: list[dict]) -> list[dict]:
    def clean(v: Any):
        if v is None:
            return None
        t = type(v).__name__
        if t in ("Decimal", "UUID"):
            return str(v)
        if t == "date":
            return v.isoformat()
        return v
    return [{k: clean(v) for k, v in row.items()} for row in rows]


# Keys we extract from the query string into the StatLab context dict.
# Anything not in this list is silently ignored.
_CTX_KEYS_TEXT = {
    "season_id", "grade_id", "grade_name", "opposition", "venue", "date_from", "date_to",
    "result", "dismissal",
    "gender", "player_role", "overseas",
    "award_category", "award_subcategory", "award_name", "office_bearer",
    "family_id",
    # One player: narrows the finished rows, never the figures on them.
    "player_id",
    # Pair reports: which fielders a bowler/fielder table counts (all, keeper, fielder).
    "fielder_role",
}
_CTX_KEYS_INT = {
    "min_year", "max_year", "position_min", "position_max",
    "first_n_matches", "milestone_runs",
    # At most N rows per player on the season, grade, innings and spell
    # tables (statlab._final_select).
    "per_player",
    # Pair reports: the games floor on "Best win rate together".
    "min_games",
}
_CTX_KEYS_BOOL = {
    "finals_only", "captain_only", "keeper_only", "on_this_day",
    # Spell list: leave out spells whose figures break a rule of the game (spell_check).
    "plausible_only",
}
# Multi-select ID filters — read as lists from either a repeated query param
# (?season_ids=a&season_ids=b) or a comma-separated single value
# (?season_ids=a,b). Distinct from the single-value season_id / grade_id keys
# above, which are kept for back-compat with old saved-report URLs.
_CTX_KEYS_LIST = {
    "season_ids", "grade_ids",
}
# Multi-select TEXT filters — repeated query param only
# (?grade_names=1st+Grade&grade_names=3rd+Grade). NOT comma-split: a grade
# name is free text and may contain a comma, which the id lists never can.
# `results` and `dismissals` come from a fixed vocabulary rather than free
# text, but they're read the same way so there's one rule for text lists.
_CTX_KEYS_LIST_TEXT = {
    "grade_names", "results", "dismissals",
}


def _ctx_from_request(request: Request) -> dict:
    """Pull StatLab context filters from query-string params. Whitelist-based
    so unknown params (or stray API junk) don't leak into the SQL builder."""
    ctx: dict = {}
    qp = request.query_params
    for k in _CTX_KEYS_TEXT:
        v = qp.get(k)
        if v not in (None, ""):
            ctx[k] = v
    for k in _CTX_KEYS_LIST:
        # Try repeated form first, then comma-separated fallback.
        raw = qp.getlist(k)
        if not raw:
            single = qp.get(k)
            if single:
                raw = [single]
        values: list[str] = []
        for r in raw:
            if r in (None, ""):
                continue
            values.extend(s.strip() for s in str(r).split(",") if s.strip())
        if values:
            ctx[k] = values
    for k in _CTX_KEYS_LIST_TEXT:
        values = [v for v in (str(r).strip() for r in qp.getlist(k)) if v]
        if values:
            ctx[k] = values
    for k in _CTX_KEYS_INT:
        v = qp.get(k)
        if v not in (None, ""):
            try:
                ctx[k] = int(float(v))
            except (TypeError, ValueError):
                pass
    for k in _CTX_KEYS_BOOL:
        v = qp.get(k)
        if v not in (None, ""):
            ctx[k] = str(v).lower() in ("1", "true", "yes", "on")
    return ctx


@router.get("/query")
async def statlab_query(
    request: Request,
    org_id: str,
    target: str = Query("player_career"),
    sort_by: str = Query("runs"),
    sort_dir: str = Query("desc", pattern="^(asc|desc)$"),
    limit: int = Query(100, ge=1, le=500),
    page: int = Query(1, ge=1),
    filters: list[str] = Query(default=[]),
    filter_tree: Optional[str] = Query(None, description="URL-encoded JSON filter tree (overrides `filters` when present)"),
    categories: Optional[str] = Query(
        None,
        description=(
            "Comma-separated grade types to count — senior, junior, womens, "
            "masters, mixed, or 'all'. Omitted uses the club's own default, "
            "which is what every other stats surface does."
        ),
    ),
    formats: Optional[str] = Query(
        None,
        description=(
            "Comma-separated match formats to count — two_day, one_day, t20, or "
            "'all'. Matched per FIXTURE against each game's own match_format, "
            "so a grade that plays several is split correctly. Omitted applies "
            "no format filter."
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
    """Run a StatLab query against one of the registered targets.
    Context filters are read directly from the URL — see _CTX_KEYS_* whitelists."""
    if target not in svc.TARGET_DISPATCH:
        raise HTTPException(status_code=400, detail=f"Unknown query target: {target}")
    parsed_tree = None
    if filter_tree:
        try:
            parsed_tree = json.loads(filter_tree)
        except json.JSONDecodeError:
            raise HTTPException(status_code=400, detail="filter_tree must be valid JSON")
    ctx = _ctx_from_request(request)
    hiding = await public_junior_hiding(db, viewer, org_id)
    asked = dict(target=target, sort_by=sort_by, sort_dir=sort_dir, limit=limit, page=page, filters=filters,
                 filter_tree=parsed_tree, ctx=ctx, categories=categories, formats=formats,
                 competitions=competitions)
    try:
        if statlab_cache.cacheable("query", **asked):
            # Kept per club and rebuilt after every sync (services/statlab_cache.py). The kept payload is the
            # answer BEFORE the hidden-player pass below, which runs per request.
            result = await statlab_cache.get(db, "query", org_id, hidden_grade_ids=hiding.grade_ids, **asked)
        else:
            result = await build_query(db, org_id, hidden_grade_ids=hiding.grade_ids, **asked)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {
        # A junior-only player a club hides (services/junior_hiding) is not
        # named on a StatLab table either.
        "rows": player_visibility.drop_hidden(result["rows"], hiding.player_ids),
        "has_more": result["has_more"],
        "page": result["page"],
        # So the page can say which grades its figures leave out, the same way
        # every other stats screen does.
        "scope": result["scope"],
    }


async def build_query(db: AsyncSession, org_id, *, target, sort_by, sort_dir, limit, page, filters, filter_tree,
                      ctx, categories, formats, competitions, hidden_grade_ids=()) -> dict:
    """The /statlab/query answer BEFORE the hidden-player pass: serialised rows, has_more, page and the scope's
    meta. Raises ValueError for a query StatLab cannot run. `services/statlab_cache.py` keeps this."""
    ctx = dict(ctx or {})
    scope = await grade_scope.resolve_scope(
        db, org_id, categories, formats=formats, competitions=competitions,
        hidden_grade_ids=hidden_grade_ids, senior_tally=svc.wants_senior_tally(ctx))
    ctx[svc._SCOPE_KEY] = scope
    result = await svc.run_query(
        db,
        org_id=org_id,
        target=target,
        sort_by=sort_by,
        sort_dir=sort_dir,
        limit=limit,
        page=page,
        metric_filters=filters,
        filter_tree=filter_tree,
        context=ctx,
    )
    return {"rows": _serialise(result["rows"]), "has_more": result["has_more"], "page": result["page"],
            "scope": scope.as_meta()}


@router.get("/derived/{name}")
async def statlab_derived(
    name: str,
    request: Request,
    org_id: str,
    limit: int = Query(100, ge=1, le=500),
    page: int = Query(1, ge=1),
    categories: Optional[str] = Query(
        None,
        description=(
            "Comma-separated grade types to count — senior, junior, womens, "
            "masters, mixed, or 'all'. Omitted uses the club's own default, "
            "which is what every other stats surface does."
        ),
    ),
    formats: Optional[str] = Query(
        None,
        description=(
            "Comma-separated match formats to count — two_day, one_day, t20, or "
            "'all'. Matched per FIXTURE against each game's own match_format, "
            "so a grade that plays several is split correctly. Omitted applies "
            "no format filter."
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
    if name not in svc.DERIVED_QUERIES:
        raise HTTPException(status_code=400, detail=f"Unknown derived query: {name}")
    ctx = _ctx_from_request(request)
    hiding = await public_junior_hiding(db, viewer, org_id)
    asked = dict(name=name, limit=limit, page=page, ctx=ctx, categories=categories, formats=formats,
                 competitions=competitions)
    try:
        if statlab_cache.cacheable("derived", **asked):
            result = await statlab_cache.get(db, "derived", org_id, hidden_grade_ids=hiding.grade_ids, **asked)
        else:
            result = await build_derived(db, org_id, hidden_grade_ids=hiding.grade_ids, **asked)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Derived query error: {e}")
    return {
        # A junior-only player a club hides (services/junior_hiding) is not
        # named on a StatLab table either.
        "rows": player_visibility.drop_hidden(result["rows"], hiding.player_ids),
        "has_more": result["has_more"],
        "page": result["page"],
        "scope": result["scope"],
    }


async def build_derived(db: AsyncSession, org_id, *, name, limit, page, ctx, categories, formats, competitions,
                        hidden_grade_ids=()) -> dict:
    """The /statlab/derived/{name} answer BEFORE the hidden-player pass (see `build_query`)."""
    ctx = dict(ctx or {})
    scope = await grade_scope.resolve_scope(
        db, org_id, categories, formats=formats, competitions=competitions,
        hidden_grade_ids=hidden_grade_ids, senior_tally=svc.wants_senior_tally(ctx))
    ctx[svc._SCOPE_KEY] = scope
    result = await svc.run_derived(db, name=name, org_id=org_id, limit=limit, page=page, context=ctx)
    return {"rows": _serialise(result["rows"]), "has_more": result["has_more"], "page": result["page"],
            "scope": scope.as_meta()}


@router.get("/picker-values")
async def picker_values(
    org_id: str,
    kind: str = Query(..., pattern="^(player_role|gender|award_category|award_subcategory|award_name|office_bearer|venue)$"),
    search: str = Query("", max_length=80),
    db: AsyncSession = Depends(get_db),
):
    """Return distinct values for an attribute picker. Used by the StatLab
    Context panel for autocomplete dropdowns (gender, player role, awards,
    office bearers, the grounds the club has played at)."""
    q = (search or "").strip().lower()
    params = {"org_id": org_id, "q": f"%{q}%" if q else "%"}
    if kind == "player_role":
        sql = """
            SELECT DISTINCT player_role AS value
            FROM players
            WHERE organisation_id = CAST(:org_id AS UUID)
              AND COALESCE(player_role, '') <> ''
              AND LOWER(player_role) LIKE :q
            ORDER BY value
            LIMIT 50
        """
    elif kind == "gender":
        sql = """
            SELECT DISTINCT gender AS value
            FROM players
            WHERE organisation_id = CAST(:org_id AS UUID)
              AND COALESCE(gender, '') <> ''
              AND LOWER(gender) LIKE :q
            ORDER BY value
            LIMIT 50
        """
    elif kind == "award_category":
        sql = """
            SELECT DISTINCT category AS value
            FROM player_achievements
            WHERE org_id = CAST(:org_id AS UUID)
              AND COALESCE(category, '') <> ''
              AND LOWER(category) LIKE :q
            ORDER BY value
            LIMIT 50
        """
    elif kind == "award_subcategory":
        sql = """
            SELECT DISTINCT subcategory AS value
            FROM player_achievements
            WHERE org_id = CAST(:org_id AS UUID)
              AND COALESCE(subcategory, '') <> ''
              AND LOWER(subcategory) LIKE :q
            ORDER BY value
            LIMIT 50
        """
    elif kind == "award_name":
        sql = """
            SELECT DISTINCT achievement AS value
            FROM player_achievements
            WHERE org_id = CAST(:org_id AS UUID)
              AND COALESCE(achievement, '') <> ''
              AND LOWER(achievement) LIKE :q
            ORDER BY value
            LIMIT 50
        """
    elif kind == "office_bearer":
        sql = """
            SELECT DISTINCT achievement AS value
            FROM player_achievements
            WHERE org_id = CAST(:org_id AS UUID)
              AND LOWER(COALESCE(category, '')) = 'office bearer'
              AND COALESCE(achievement, '') <> ''
              AND LOWER(achievement) LIKE :q
            ORDER BY value
            LIMIT 50
        """
    elif kind == "venue":
        # Every ground on a card of a game the club was a side in, busiest first. The same
        # "one of the two sides" test StatLab's game universe applies, so a shared fixture
        # filed under the other club's season still lists its ground here.
        # Named as the club reads it: merged spellings list once, under the merged name.
        from app.services.venue_names import venue_sql
        sql = f"""
            SELECT value FROM (
                SELECT {venue_sql('g.venue', game_id='g.id')} AS value
                FROM v_effective_games g
                JOIN grades gr ON gr.id = g.grade_id
                JOIN seasons s ON s.id = gr.season_id
                WHERE (s.organisation_id = CAST(:org_id AS UUID)
                       OR g.home_org_id = CAST(:org_id AS UUID)
                       OR g.away_org_id = CAST(:org_id AS UUID))
            ) v
            WHERE value IS NOT NULL AND LOWER(value) LIKE :q
            GROUP BY value
            ORDER BY COUNT(*) DESC, value
            LIMIT 50
        """
    else:
        raise HTTPException(status_code=400, detail="Unknown picker kind")
    result = await db.execute(text(sql), params)
    return [{"value": r[0]} for r in result.fetchall()]


# ─── Saved Reports ─────────────────────────────────────────────────────────────

class SaveReportIn(BaseModel):
    title: str = Field(..., min_length=2, max_length=120)
    description: Optional[str] = Field(None, max_length=500)
    query_json: dict
    visibility: str = Field("club", pattern="^(club|private)$")
    slug: Optional[str] = Field(None, max_length=80)


class UpdateReportIn(BaseModel):
    title: Optional[str] = Field(None, min_length=2, max_length=120)
    description: Optional[str] = Field(None, max_length=500)
    query_json: Optional[dict] = None
    visibility: Optional[str] = Field(None, pattern="^(club|private)$")


def _slugify(s: str) -> str:
    s = s.strip().lower()
    s = re.sub(r"[^a-z0-9]+", "-", s)
    s = re.sub(r"-+", "-", s).strip("-")
    return s[:80] or "report"


async def _unique_slug(db: AsyncSession, org_id: uuid.UUID, base: str, existing_id: Optional[uuid.UUID] = None) -> str:
    candidate = base
    n = 2
    while True:
        q = select(SavedReport.id).where(SavedReport.org_id == org_id, SavedReport.slug == candidate)
        if existing_id is not None:
            q = q.where(SavedReport.id != existing_id)
        existing = (await db.execute(q)).scalar_one_or_none()
        if existing is None:
            return candidate
        candidate = f"{base}-{n}"
        n += 1


def _report_to_dict(r: SavedReport, owner_name: Optional[str] = None) -> dict:
    return {
        "id": str(r.id),
        "org_id": str(r.org_id),
        "owner_user_id": str(r.owner_user_id) if r.owner_user_id else None,
        "owner_name": owner_name,
        "slug": r.slug,
        "title": r.title,
        "description": r.description,
        "query_json": r.query_json,
        "visibility": r.visibility,
        "view_count": r.view_count,
        "status": r.status,
        "reviewed_at": r.reviewed_at.isoformat() if r.reviewed_at else None,
        "review_note": r.review_note,
        "created_at": r.created_at.isoformat() if r.created_at else None,
        "updated_at": r.updated_at.isoformat() if r.updated_at else None,
    }


@router.get("/reports")
async def list_reports(
    org_id: str,
    db: AsyncSession = Depends(get_db),
):
    """Public list of club-visible saved reports for an organisation.
    Only returns reports that have been approved by an admin."""
    rows = (await db.execute(
        select(SavedReport, User.display_name, User.username)
        .outerjoin(User, User.id == SavedReport.owner_user_id)
        .where(
            SavedReport.org_id == org_id,
            SavedReport.visibility == "club",
            SavedReport.status == "approved",
        )
        .order_by(SavedReport.view_count.desc(), SavedReport.created_at.desc())
        .limit(200)
    )).all()
    return [
        _report_to_dict(r, owner_name=(dn or un))
        for r, dn, un in rows
    ]


@router.get("/reports/pending")
async def list_pending_reports(
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Admin-only list of club-visible reports awaiting approval."""
    if not await _user_can_manage_reports(db, current_user, club):
        raise HTTPException(status_code=403, detail="Missing capability: manage_reports")
    rows = (await db.execute(
        select(SavedReport, User.display_name, User.username)
        .outerjoin(User, User.id == SavedReport.owner_user_id)
        .where(
            SavedReport.org_id == club.id,
            SavedReport.visibility == "club",
            SavedReport.status == "pending",
        )
        .order_by(SavedReport.created_at.asc())
    )).all()
    return [
        _report_to_dict(r, owner_name=(dn or un))
        for r, dn, un in rows
    ]


@router.get("/reports/pending/count")
async def pending_reports_count(
    current_user: User = Depends(get_current_user),
    club: Organisation = Depends(get_current_club),
    db: AsyncSession = Depends(get_db),
):
    """Cheap count for the admin notification badge."""
    if not await _user_can_manage_reports(db, current_user, club):
        return {"count": 0}
    count = await db.scalar(
        select(func.count(SavedReport.id))
        .where(
            SavedReport.org_id == club.id,
            SavedReport.visibility == "club",
            SavedReport.status == "pending",
        )
    ) or 0
    return {"count": count}


@router.get("/reports/{slug}")
async def get_report(
    slug: str,
    org_id: str,
    db: AsyncSession = Depends(get_db),
):
    row = (await db.execute(
        select(SavedReport, User.display_name, User.username)
        .outerjoin(User, User.id == SavedReport.owner_user_id)
        .where(SavedReport.org_id == org_id, SavedReport.slug == slug)
    )).first()
    if not row:
        raise HTTPException(status_code=404, detail="Report not found")
    r, dn, un = row
    if r.visibility == "private":
        # Private reports require auth and ownership — defer to a separate route
        # path. Keeping it simple: 404 to avoid leaking existence.
        raise HTTPException(status_code=404, detail="Report not found")
    if r.status != "approved":
        # Pending/rejected reports are not publicly visible.
        raise HTTPException(status_code=404, detail="Report not found")
    await db.execute(
        update(SavedReport).where(SavedReport.id == r.id).values(view_count=SavedReport.view_count + 1)
    )
    await db.commit()
    return _report_to_dict(r, owner_name=(dn or un))


@router.post("/reports")
async def create_report(
    payload: SaveReportIn,
    club: Organisation = Depends(get_current_club),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    base = _slugify(payload.slug or payload.title)
    slug = await _unique_slug(db, club.id, base)

    # Club-visibility reports go to admin approval queue first unless the
    # author already has the MANAGE_REPORTS capability (admins can self-approve
    # their own saves). Private reports auto-approve since they're not listed
    # publicly anyway.
    is_admin = await _user_can_manage_reports(db, current_user, club)
    if payload.visibility == "club" and not is_admin:
        status = "pending"
    else:
        status = "approved"

    r = SavedReport(
        org_id=club.id,
        owner_user_id=current_user.id,
        slug=slug,
        title=payload.title.strip(),
        description=payload.description,
        query_json=payload.query_json,
        visibility=payload.visibility,
        status=status,
        reviewed_by_user_id=current_user.id if status == "approved" else None,
        reviewed_at=datetime.now(timezone.utc) if status == "approved" else None,
    )
    db.add(r)
    await db.commit()
    await db.refresh(r)
    return _report_to_dict(r)


@router.patch("/reports/{report_id}")
async def patch_report(
    report_id: str,
    payload: UpdateReportIn,
    club: Organisation = Depends(get_current_club),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    r = await db.get(SavedReport, report_id)
    if not r or r.org_id != club.id:
        raise HTTPException(status_code=404, detail="Report not found")
    is_admin = await _user_can_manage_reports(db, current_user, club)
    if payload.title is not None:
        r.title = payload.title.strip()
    if payload.description is not None:
        r.description = payload.description
    if payload.query_json is not None:
        r.query_json = payload.query_json
    # If a non-admin edits an approved club report or flips a private report
    # to club visibility, drop it back to pending so the admin re-checks.
    if payload.visibility is not None:
        flipping_to_club = (payload.visibility == "club" and r.visibility != "club")
        r.visibility = payload.visibility
        if flipping_to_club and not is_admin:
            r.status = "pending"
            r.reviewed_at = None
            r.reviewed_by_user_id = None
    elif r.visibility == "club" and payload.query_json is not None and not is_admin:
        # Query content changed — re-queue for approval.
        r.status = "pending"
        r.reviewed_at = None
        r.reviewed_by_user_id = None
    from sqlalchemy.sql import func as sql_func
    r.updated_at = sql_func.now()
    await db.commit()
    await db.refresh(r)
    return _report_to_dict(r)


class ReviewReportIn(BaseModel):
    action: str = Field(..., pattern="^(approve|reject)$")
    note: Optional[str] = Field(None, max_length=500)


@router.post("/reports/{report_id}/review")
async def review_report(
    report_id: str,
    payload: ReviewReportIn,
    club: Organisation = Depends(get_current_club),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Admin approval/rejection of a pending club-visibility report."""
    if not await _user_can_manage_reports(db, current_user, club):
        raise HTTPException(status_code=403, detail="Missing capability: manage_reports")
    r = await db.get(SavedReport, report_id)
    if not r or r.org_id != club.id:
        raise HTTPException(status_code=404, detail="Report not found")
    r.status = "approved" if payload.action == "approve" else "rejected"
    r.reviewed_by_user_id = current_user.id
    r.reviewed_at = datetime.now(timezone.utc)
    r.review_note = payload.note
    await db.commit()
    await db.refresh(r)
    return _report_to_dict(r)


@router.delete("/reports/{report_id}")
async def delete_report(
    report_id: str,
    club: Organisation = Depends(get_current_club),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    r = await db.get(SavedReport, report_id)
    if not r or r.org_id != club.id:
        raise HTTPException(status_code=404, detail="Report not found")
    # The author may delete their own report; anyone else needs the capability
    # that approves reports. Before, any signed-in club user could delete any of
    # the club's saved reports.
    if r.owner_user_id != current_user.id and not await _user_can_manage_reports(db, current_user, club):
        raise HTTPException(status_code=403, detail="Only the report's author or a reports manager can delete it")
    await db.delete(r)
    await db.commit()
    return {"ok": True}


# ─── Back-compat ────────────────────────────────────────────────────────────────
# The original /statlab/fields endpoint is preserved so any old bookmarks /
# external pages continue to work; new UI should use /statlab/schema.

@router.get("/fields")
async def get_fields():
    return {
        "player": list(svc.PLAYER_AGG_METRICS.keys()),
        "grade": list(svc.PLAYER_AGG_METRICS.keys()),
        "team": list(svc.PLAYER_AGG_METRICS.keys()),
        "operators": list(svc.OPERATOR_MAP.keys()),
    }
