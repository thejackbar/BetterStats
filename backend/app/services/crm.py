"""BetterCRM — People/Contacts + the internal & club-facing Deal pipeline.

One engine, two scopes:
  - **platform**: BetterCricket's own sales pipeline (organisation_id NULL,
    deals usually linked to a ``marketing_clubs`` prospect row), and since the
    external CRM was retired the only sales board there is. Exactly one
    pipeline always exists (``ensure_platform_pipeline``), auto-seeded on
    first touch.
  - **club**: the BetterAdmin CRM module (organisation_id set) — a club adds
    zero or more opt-in "trackers" (pipelines) from a small preset catalogue
    (Sponsors / Grants / Alumni & Fundraising) or builds a fully custom one.
    Nothing is auto-seeded here: formal sponsorship pursuit, grant
    applications and alumni fundraising are not universal to every club, so
    unlike the platform pipeline a club starts with NO trackers until it adds
    one (see PIPELINE_TEMPLATES / tracker_catalogue / add_tracker below).

A Deal always belongs to exactly one Pipeline, which is stage-ordered
(``CrmStage.position``); a stage's ``key`` is a stable slug the auto-creation
hooks below look up by, independent of whatever display ``name`` a super
admin / club admin has renamed it to. Weighted pipeline value
(``value_cents`` x effective probability) is computed on read, never stored,
so editing a stage's default probability or a deal's own override is
immediately reflected everywhere.

``CrmPerson`` is a generic contact — one row per real person, tagged with
roles via ``CrmPersonRole`` rather than a table per role (player / parent /
coach / committee / volunteer / sponsor contact / …). It's deliberately
additive: ``player_id`` is a nullable bridge to the existing per-club Player
identity for a future unified profile, but the Player table's own
uuid5-on-collision scheme is untouched by this module.
"""
from __future__ import annotations

import logging
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import bindparam, select, func, text, update as sa_update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.db import (
    CrmPerson, CrmPersonRole, CrmPipeline, CrmStage, CrmDeal, CrmDealContact, CrmActivity,
    CrmEvent, MarketingClub, MarketingClubContact, User, ClubMembership, Organisation,
    ClubOnboardingRequest, OrgModuleSubscription, Season, Grade, Player, OnboardingWizardState,
)
from app.services.billing_pricing import price_for
from app.services import club_trial_window

logger = logging.getLogger(__name__)

SCOPE_PLATFORM = "platform"
SCOPE_CLUB = "club"
ALL_SCOPES = (SCOPE_PLATFORM, SCOPE_CLUB)

PERSON_ROLES = (
    "player", "parent", "coach", "committee", "volunteer", "sponsor_contact",
    "donor", "association_official", "school_contact", "council_contact",
    "supplier", "media", "other",
)

ACTIVITY_TYPES = ("call", "email", "meeting", "note", "system")
DEAL_STATUSES = ("open", "won", "lost")

# (key, name, default_probability, is_won, is_lost) — mirrored the retired
# external CRM's own Opportunity pipeline exactly, so a deal's stage
# means the same thing whichever system is looked at during/after cutover.
# "manually_added" is BetterCricket's own addition — the
# landing stage for a club pushed straight from the Club Directory rather
# than arriving via an enquiry/trial/webhook signal.
PLATFORM_DEFAULT_STAGES = [
    ("manually_added", "Manually Added", 5, False, False),
    ("target", "Target", 10, False, False),
    ("contacted", "Contacted", 20, False, False),
    ("engaged", "Engaged", 35, False, False),
    ("trial", "Trial", 50, False, False),
    ("self_serve_trial", "Self-Serve Trial", 50, False, False),
    ("proposal", "Proposal", 70, False, False),
    ("won", "Won", 100, True, False),
    ("lost_dormant", "Lost / Dormant", 0, False, True),
]

# Renames from the ORIGINAL platform stage set onto the
# one above — applied in place by _reconcile_platform_stages so a pipeline
# created before this list changed doesn't fork from it forever.
_PLATFORM_STAGE_RENAMES = {
    "new_lead": "target",
    "qualified": "engaged",
    "lost": "lost_dormant",
}
# There is no equivalent of the old "negotiation" stage — any deal sitting
# there folds into "proposal" (the stage immediately before Won).
_PLATFORM_STAGE_MERGES = {
    "negotiation": "proposal",
}

# ─── Club-scope tracker catalogue ────────────────────────────────────────────
# Per direct instruction: a club shouldn't be presumed to run formal
# sponsorship, grants or alumni-fundraising activity — these are opt-in
# "trackers" a club adds (or never adds) from this small catalogue, same
# posture as a template email a club may or may not use. Each template
# carries its own stage names AND its own vocabulary (`terms`, consumed by
# the frontend's shared Kanban/detail components) so "Won"/"Lost"/"deal"
# never leaks through as generic sales language.
PIPELINE_TEMPLATES = {
    "sponsors": {
        "label": "Sponsors",
        "blurb": "Sponsorship prospects through to a signed agreement and renewal.",
        "stages": [
            ("prospect", "Prospect", 10, False, False),
            ("contacted", "Contacted", 25, False, False),
            ("proposal_sent", "Proposal Sent", 50, False, False),
            ("signed", "Signed", 100, True, False),
            ("renewal_due", "Renewal Due", 60, False, False),
            ("not_proceeding", "Not Proceeding", 0, False, True),
        ],
        "terms": {"won": "Signed", "lost": "Not Proceeding",
                  "itemSingular": "sponsor", "itemPlural": "sponsors", "titleLabel": "Sponsor name"},
    },
    "grants": {
        "label": "Grants",
        "blurb": "Grant opportunities from research through to the outcome.",
        "stages": [
            ("researching", "Researching", 10, False, False),
            ("drafting", "Drafting", 30, False, False),
            ("submitted", "Submitted", 50, False, False),
            ("awarded", "Awarded", 100, True, False),
            ("declined", "Declined", 0, False, True),
        ],
        "terms": {"won": "Awarded", "lost": "Declined",
                  "itemSingular": "grant", "itemPlural": "grants", "titleLabel": "Grant name"},
    },
    "alumni": {
        "label": "Alumni & Fundraising",
        "blurb": "Former players, life members and fundraising asks.",
        "stages": [
            ("identified", "Identified", 10, False, False),
            ("contacted", "Contacted", 25, False, False),
            ("asked", "Asked", 50, False, False),
            ("given", "Given", 100, True, False),
            ("declined", "Declined", 0, False, True),
        ],
        "terms": {"won": "Given", "lost": "Declined",
                  "itemSingular": "supporter", "itemPlural": "supporters", "titleLabel": "Supporter name"},
    },
}

# Seeded for a fully custom, club-authored tracker — deliberately generic
# (renamed/added/removed freely via the stage CRUD functions below).
CUSTOM_DEFAULT_STAGES = [
    ("prospect", "Prospect", 10, False, False),
    ("contacted", "Contacted", 25, False, False),
    ("proposal", "Proposal", 50, False, False),
    ("won", "Won", 100, True, False),
    ("lost", "Lost", 0, False, True),
]
CUSTOM_TERMS = {"won": "Won", "lost": "Lost", "itemSingular": "record", "itemPlural": "records", "titleLabel": "Title"}


# ─── Pipelines / stages ──────────────────────────────────────────────────────

async def _reconcile_platform_stages(session: AsyncSession, pipeline: CrmPipeline) -> bool:
    """Bring an already-existing platform pipeline's stages in line with the
    current PLATFORM_DEFAULT_STAGES — renames/merges the old set onto the new
    one (see _PLATFORM_STAGE_RENAMES/_PLATFORM_STAGE_MERGES), creates any
    still-missing stage (e.g. a brand new "self_serve_trial"), and fixes
    ordering. No deal is ever dropped: a merge/rename moves deals off the old
    stage's id before it's deleted. Returns True if anything changed, so the
    caller knows whether a commit + refresh is needed — a no-op once already
    reconciled. MUST run before any CrmDeal is loaded into this session (the
    bulk stage_id reassignment below bypasses the ORM identity map)."""
    by_key = {s.key: s for s in pipeline.stages}
    removed = set(pipeline.removed_stage_keys or [])
    changed = False

    for old_key, new_key in _PLATFORM_STAGE_RENAMES.items():
        old_stage = by_key.pop(old_key, None)
        if old_stage is None:
            continue
        existing_new = by_key.get(new_key)
        if existing_new is not None:
            # Both keys exist (shouldn't normally happen) — move any deals off
            # the old stage before dropping it (CrmDeal.stage_id is ON DELETE
            # RESTRICT).
            await session.execute(
                sa_update(CrmDeal).where(CrmDeal.stage_id == old_stage.id)
                .values(stage_id=existing_new.id))
            await session.delete(old_stage)
        else:
            new_name = next(n for k, n, *_r in PLATFORM_DEFAULT_STAGES if k == new_key)
            old_stage.key = new_key
            old_stage.name = new_name
            by_key[new_key] = old_stage
        changed = True

    for old_key, new_key in _PLATFORM_STAGE_MERGES.items():
        old_stage = by_key.pop(old_key, None)
        if old_stage is None:
            continue
        target = by_key.get(new_key)
        if target is not None:
            await session.execute(
                sa_update(CrmDeal).where(CrmDeal.stage_id == old_stage.id)
                .values(stage_id=target.id))
        await session.delete(old_stage)
        changed = True

    for position, (key, name, prob, is_won, is_lost) in enumerate(PLATFORM_DEFAULT_STAGES):
        if key in removed:
            # A super admin deliberately deleted this default stage — never
            # auto-recreate it just because it's now "missing" from the set.
            continue
        stage = by_key.get(key)
        if stage is None:
            stage = CrmStage(pipeline_id=pipeline.id, key=key, name=name, position=position,
                             default_probability=prob, is_won=is_won, is_lost=is_lost)
            session.add(stage)
            by_key[key] = stage
            changed = True
        elif stage.position != position:
            stage.position = position
            changed = True

    if changed:
        await session.flush()
    return changed


async def ensure_platform_pipeline(session: AsyncSession, _retrying: bool = False) -> CrmPipeline:
    """Get-or-create BetterCricket's own sales pipeline. Exactly one always
    exists — unlike the club scope, this one is NOT optional.

    This runs on nearly every platform CRM read endpoint, so under real
    concurrent traffic more than one in-flight request can decide "a default
    stage is missing here, let me add it" at the same moment — right after
    one is deleted (the reconciliation loop backfills anything in
    PLATFORM_DEFAULT_STAGES it doesn't find), or the first time a brand-new
    default stage ships. The loser of that race hits a UNIQUE
    (pipeline_id, key) violation on flush/commit — previously an unhandled
    500 on what looks like an ordinary read. Caught once here: roll back,
    then re-fetch — the winner's write already committed, so the retry just
    sees a complete, correct pipeline with nothing left to reconcile.
    """
    stmt = select(CrmPipeline).options(selectinload(CrmPipeline.stages)).where(
        CrmPipeline.scope == SCOPE_PLATFORM, CrmPipeline.organisation_id.is_(None),
        CrmPipeline.is_default.is_(True))
    pipeline = (await session.execute(stmt)).scalars().first()
    if pipeline is not None:
        try:
            if await _reconcile_platform_stages(session, pipeline):
                await session.commit()
                await session.refresh(pipeline, attribute_names=["stages"])
        except IntegrityError:
            await session.rollback()
            if _retrying:
                raise
            return await ensure_platform_pipeline(session, _retrying=True)
        return pipeline
    pipeline = CrmPipeline(scope=SCOPE_PLATFORM, organisation_id=None, name="BetterCricket Sales", is_default=True)
    session.add(pipeline)
    try:
        await session.flush()
        for position, (key, name, prob, is_won, is_lost) in enumerate(PLATFORM_DEFAULT_STAGES):
            session.add(CrmStage(
                pipeline_id=pipeline.id, key=key, name=name, position=position,
                default_probability=prob, is_won=is_won, is_lost=is_lost,
            ))
        # Commit here — this branch used to rely on the CALLER to commit,
        # but several read-only endpoints never do, so a brand-new platform
        # pipeline could be flushed, returned for that one response, and then
        # silently rolled back when the request's session closed.
        await session.commit()
    except IntegrityError:
        await session.rollback()
        if _retrying:
            raise
        return await ensure_platform_pipeline(session, _retrying=True)
    await session.refresh(pipeline, attribute_names=["stages"])
    return pipeline


async def get_pipeline_for_org(session: AsyncSession, pipeline_id, organisation_id) -> Optional[CrmPipeline]:
    """A club-scope pipeline owned by this org, with its stages loaded — the
    ownership check every club-scope tracker/board/deal endpoint gates on."""
    stmt = select(CrmPipeline).options(selectinload(CrmPipeline.stages)).where(CrmPipeline.id == pipeline_id)
    pipeline = (await session.execute(stmt)).scalars().first()
    if pipeline is None or pipeline.scope != SCOPE_CLUB or str(pipeline.organisation_id) != str(organisation_id):
        return None
    return pipeline


def terms_for_pipeline(pipeline: CrmPipeline) -> dict:
    if pipeline.template_key and pipeline.template_key in PIPELINE_TEMPLATES:
        return PIPELINE_TEMPLATES[pipeline.template_key]["terms"]
    return CUSTOM_TERMS


async def tracker_catalogue(session: AsyncSession, organisation_id) -> dict:
    """The "Add a tracker" screen's data: every preset template (with whether
    this club already has it active, and its pipeline id if so) plus this
    club's own custom trackers, active or not."""
    existing = (await session.execute(
        select(CrmPipeline).where(CrmPipeline.scope == SCOPE_CLUB, CrmPipeline.organisation_id == organisation_id)
    )).scalars().all()
    by_template = {p.template_key: p for p in existing if p.template_key}
    presets = []
    for key, tpl in PIPELINE_TEMPLATES.items():
        existing_p = by_template.get(key)
        presets.append({
            "key": key, "label": tpl["label"], "blurb": tpl["blurb"],
            "active": bool(existing_p and existing_p.is_active),
            "pipeline_id": str(existing_p.id) if existing_p else None,
        })
    customs = [
        {"id": str(p.id), "name": p.name, "active": p.is_active}
        for p in existing if not p.template_key
    ]
    return {"presets": presets, "custom": customs}


async def active_trackers(session: AsyncSession, organisation_id) -> list[dict]:
    """Every tracker this club currently has switched on — what the module's
    nav is built from. Each carries its own vocabulary (`terms`)."""
    rows = (await session.execute(
        select(CrmPipeline).where(
            CrmPipeline.scope == SCOPE_CLUB, CrmPipeline.organisation_id == organisation_id,
            CrmPipeline.is_active.is_(True))
        .order_by(CrmPipeline.created_at)
    )).scalars().all()
    return [
        {"id": str(p.id), "name": p.name, "template_key": p.template_key, "terms": terms_for_pipeline(p)}
        for p in rows
    ]


async def add_tracker(session: AsyncSession, organisation_id, *,
                      template_key: Optional[str] = None, name: Optional[str] = None) -> CrmPipeline:
    """Turn a preset template on (minting it the first time, reactivating it
    if the club had switched it off before — so history survives a re-add),
    or create a brand new custom tracker."""
    if template_key:
        tpl = PIPELINE_TEMPLATES.get(template_key)
        if tpl is None:
            raise ValueError(f"Unknown tracker template: {template_key}")
        existing = (await session.execute(
            select(CrmPipeline).options(selectinload(CrmPipeline.stages)).where(
                CrmPipeline.scope == SCOPE_CLUB, CrmPipeline.organisation_id == organisation_id,
                CrmPipeline.template_key == template_key)
        )).scalars().first()
        if existing is not None:
            existing.is_active = True
            return existing
        pipeline = CrmPipeline(scope=SCOPE_CLUB, organisation_id=organisation_id,
                              name=tpl["label"], template_key=template_key, is_active=True)
        stages_def = tpl["stages"]
    else:
        if not name or not name.strip():
            raise ValueError("A custom tracker needs a name")
        pipeline = CrmPipeline(scope=SCOPE_CLUB, organisation_id=organisation_id,
                              name=name.strip()[:120], template_key=None, is_active=True)
        stages_def = CUSTOM_DEFAULT_STAGES
    session.add(pipeline)
    await session.flush()
    for position, (key, sname, prob, is_won, is_lost) in enumerate(stages_def):
        session.add(CrmStage(pipeline_id=pipeline.id, key=key, name=sname, position=position,
                             default_probability=prob, is_won=is_won, is_lost=is_lost))
    await session.flush()
    await session.refresh(pipeline, attribute_names=["stages"])
    return pipeline


async def deactivate_tracker(session: AsyncSession, pipeline: CrmPipeline) -> None:
    """"Removing" a tracker just hides it — its deals stay, and re-adding the
    same preset later reactivates this same pipeline rather than duplicating."""
    pipeline.is_active = False


async def reactivate_tracker(session: AsyncSession, pipeline: CrmPipeline) -> None:
    """Turn a previously-removed tracker back on. A preset is more commonly
    reactivated via ``add_tracker`` (which finds it by template_key), but a
    custom tracker has no template_key to re-find it by, so it's reactivated
    directly by id instead."""
    pipeline.is_active = True


_SLUG_RE = re.compile(r"[^a-z0-9]+")


def _slug(text: str) -> str:
    s = _SLUG_RE.sub("_", text.strip().lower()).strip("_")
    return s or "stage"


async def add_stage(session: AsyncSession, pipeline: CrmPipeline, *, name: str,
                    default_probability: int = 0, is_won: bool = False, is_lost: bool = False,
                    hidden_from_board: bool = False, minimized: bool = False) -> CrmStage:
    base = _slug(name)
    existing_keys = {s.key for s in pipeline.stages}
    key, n = base, 2
    while key in existing_keys:
        key = f"{base}_{n}"
        n += 1
    stage = CrmStage(
        pipeline_id=pipeline.id, key=key, name=(name or "New stage")[:80], position=len(pipeline.stages),
        default_probability=max(0, min(100, int(default_probability or 0))), is_won=is_won, is_lost=is_lost,
        hidden_from_board=hidden_from_board, minimized=minimized,
    )
    session.add(stage)
    await session.flush()
    return stage


async def update_stage(session: AsyncSession, stage: CrmStage, **fields) -> CrmStage:
    for f in ("name", "default_probability", "is_won", "is_lost", "position", "hidden_from_board", "minimized"):
        if f in fields and fields[f] is not None:
            setattr(stage, f, fields[f])
    return stage


async def delete_stage(session: AsyncSession, stage: CrmStage) -> None:
    in_use = (await session.execute(
        select(func.count()).select_from(CrmDeal).where(CrmDeal.stage_id == stage.id)
    )).scalar_one()
    if in_use:
        raise ValueError("This stage still has records in it — move or archive them first")
    # If this is one of the platform pipeline's own PLATFORM_DEFAULT_STAGES,
    # record its key so _reconcile_platform_stages doesn't silently recreate
    # it on the very next read (a super admin deleting "Self-Serve Trial"
    # otherwise saw it reappear immediately).
    pipeline = await session.get(CrmPipeline, stage.pipeline_id)
    if pipeline is not None and pipeline.scope == SCOPE_PLATFORM:
        removed = list(pipeline.removed_stage_keys or [])
        if stage.key not in removed:
            removed.append(stage.key)
            pipeline.removed_stage_keys = removed
    await session.delete(stage)


def stage_dicts(pipeline: CrmPipeline) -> list[dict]:
    return [
        {"id": str(s.id), "key": s.key, "name": s.name, "position": s.position,
         "default_probability": s.default_probability, "is_won": s.is_won, "is_lost": s.is_lost,
         "hidden_from_board": s.hidden_from_board, "minimized": s.minimized}
        for s in pipeline.stages
    ]


def _effective_probability(deal: CrmDeal, stage: Optional[CrmStage]) -> Optional[int]:
    if deal.probability is not None:
        return deal.probability
    return stage.default_probability if stage else None


def _effective_value_cents(deal: CrmDeal) -> int:
    """``value_cents`` (the module-derived, bundle-discounted base price) minus
    a super admin's own discretionary discount, if any — at most one of
    amount/percent applies at a time (amount wins if somehow both are set).
    This is what pipeline totals/weighted value are computed from; the raw
    ``value_cents`` stays the undiscounted reference figure."""
    base = deal.value_cents or 0
    if deal.discount_amount_cents:
        return max(0, base - int(deal.discount_amount_cents))
    if deal.discount_percent:
        pct = max(0, min(100, int(deal.discount_percent)))
        return max(0, round(base * (100 - pct) / 100))
    return base


# Public aliases for the two above. A deal's dollar figure and its likelihood
# have exactly ONE definition, and anything computing money off a deal — the
# pipeline board here, the commission forecast in services/sales_commissions.py
# — reads it rather than keeping a second copy. A rep's forecast disagreeing
# with the board's own total is precisely what a second copy produces.
effective_value_cents = _effective_value_cents
effective_probability = _effective_probability


def _engagement_delta_dir(club: Optional[MarketingClub]) -> Optional[str]:
    """'up' / 'down' / None for a club's engagement score vs the last value it
    held on an earlier calendar day (marketing_clubs.engagement_score_prev, set
    by engagement._apply_engagement_cache). None when either side is missing
    (never scored, or no prior day recorded yet) or the score is unchanged."""
    if club is None:
        return None
    cur, prev = club.engagement_score, club.engagement_score_prev
    if cur is None or prev is None:
        return None
    if cur > prev:
        return "up"
    if cur < prev:
        return "down"
    return None


def _deal_dict(deal: CrmDeal, stage: Optional[CrmStage] = None,
               club: Optional[MarketingClub] = None) -> dict:
    eff = _effective_probability(deal, stage)
    effective_value = _effective_value_cents(deal)
    return {
        "id": str(deal.id),
        "scope": deal.scope,
        "organisation_id": str(deal.organisation_id) if deal.organisation_id else None,
        "marketing_club_id": str(deal.marketing_club_id) if deal.marketing_club_id else None,
        # Engagement score/tier are never computed here — they're the cached
        # number, sourced straight from marketing_clubs.engagement_score
        # (engagement._engagement()). `club` is only ever set for a platform
        # deal linked to a prospect; a club-scope deal has no marketing_club_id
        # so this is always None there.
        "engagement_score": club.engagement_score if club else None,
        "engagement_tier": club.engagement_tier if club else None,
        # Day-over-day direction for the pipeline card's up/down arrow: 'up' if
        # today's score is higher than the last score recorded on an earlier
        # calendar day, 'down' if lower, None if unchanged / no prior day / not
        # scored (marketing_clubs.engagement_score_prev, migration 192).
        "engagement_delta_dir": _engagement_delta_dir(club),
        "marketing_club_name": club.name if club else None,
        # State is already association-abbreviated at source (PlayHQ's own
        # address payload, see club_directory.py) — no conversion needed.
        # `associations` is the full competition list (Club Directory's own
        # crawl, `[{"id","name","competition"}, …]`, None = not yet crawled,
        # [] = crawled, none found); `association` stays as the single
        # PRIMARY name for the existing filter bar/back-compat.
        "marketing_club_state": club.state if club else None,
        "marketing_club_suburb": club.suburb if club else None,
        "marketing_club_association": club.association_name if club else None,
        "marketing_club_associations": club.associations if club else None,
        "is_customer": bool(club.existing_org_id) if club else None,
        "pipeline_id": str(deal.pipeline_id),
        "stage_id": str(deal.stage_id),
        "stage_key": stage.key if stage else None,
        "stage_name": stage.name if stage else None,
        "title": deal.title,
        "value_cents": deal.value_cents,
        "discount_amount_cents": deal.discount_amount_cents,
        "discount_percent": deal.discount_percent,
        "discount_reason": deal.discount_reason,
        "effective_value_cents": effective_value,
        "currency": deal.currency,
        "probability": deal.probability,
        "effective_probability": eff,
        "weighted_value_cents": round(effective_value * eff / 100) if eff is not None else None,
        "module_keys": deal.module_keys or [],
        "expected_close_date": deal.expected_close_date.isoformat() if deal.expected_close_date else None,
        "status": deal.status,
        "lost_reason": deal.lost_reason,
        "owner_user_id": str(deal.owner_user_id) if deal.owner_user_id else None,
        # Commission attribution — who EARNED the club, as distinct from
        # owner_user_id above. See models/db.py::CrmDeal.
        "commission_rep_user_id": str(deal.commission_rep_user_id) if deal.commission_rep_user_id else None,
        "commission_attributed_at": deal.commission_attributed_at.isoformat() if deal.commission_attributed_at else None,
        "commission_attributed_via": deal.commission_attributed_via,
        "source": deal.source,
        "onboarding_method": deal.onboarding_method,
        "lead_source": deal.lead_source,
        "product_interest_source": deal.product_interest_source,
        "stage_auto_locked": deal.stage_auto_locked,
        "archived_at": deal.archived_at.isoformat() if deal.archived_at else None,
        "created_at": deal.created_at.isoformat() if deal.created_at else None,
        "updated_at": deal.updated_at.isoformat() if deal.updated_at else None,
        "closed_at": deal.closed_at.isoformat() if deal.closed_at else None,
    }


def _person_dict(person: CrmPerson) -> dict:
    return {
        "id": str(person.id),
        "organisation_id": str(person.organisation_id) if person.organisation_id else None,
        "marketing_club_id": str(person.marketing_club_id) if person.marketing_club_id else None,
        "player_id": str(person.player_id) if person.player_id else None,
        "full_name": person.full_name,
        "email": person.email,
        "phone": person.phone,
        "notes": person.notes,
        "roles": [
            {"id": str(r.id), "role": r.role, "title": r.title,
             "started_at": r.started_at.isoformat() if r.started_at else None,
             "ended_at": r.ended_at.isoformat() if r.ended_at else None}
            for r in (person.roles or [])
        ],
    }


def _activity_dict(activity: CrmActivity) -> dict:
    return {
        "id": str(activity.id),
        "deal_id": str(activity.deal_id) if activity.deal_id else None,
        "person_id": str(activity.person_id) if activity.person_id else None,
        "organisation_id": str(activity.organisation_id) if activity.organisation_id else None,
        "type": activity.type,
        "body": activity.body,
        "outcome": activity.outcome,
        "next_follow_up_at": activity.next_follow_up_at.isoformat() if activity.next_follow_up_at else None,
        "follow_up_done_at": activity.follow_up_done_at.isoformat() if activity.follow_up_done_at else None,
        "occurred_at": activity.occurred_at.isoformat() if activity.occurred_at else None,
        "created_by_user_id": str(activity.created_by_user_id) if activity.created_by_user_id else None,
        "meta": activity.meta,
    }


def pipeline_board(pipeline: CrmPipeline, deals: list[CrmDeal],
                   club_by_id: Optional[dict] = None) -> dict:
    """Stages with their open deals + weighted value per stage and overall —
    the Kanban board's shape, computed from an already-loaded pipeline
    (stages) and its (non-archived) deals. Pure/sync: callers fetch both.
    ``club_by_id`` (marketing_club_id -> MarketingClub) lets platform-scope
    cards carry the linked prospect's engagement score without this function
    making its own query — see clubs_by_ids()."""
    club_by_id = club_by_id or {}
    by_stage: dict = {}
    for d in deals:
        by_stage.setdefault(d.stage_id, []).append(d)

    stages_out = []
    total_open_value = 0
    total_weighted = 0
    total_open_count = 0
    for stage in pipeline.stages:
        stage_deals = by_stage.get(stage.id, [])
        stage_value = 0
        stage_weighted = 0
        deals_out = []
        for d in stage_deals:
            deals_out.append(_deal_dict(d, stage, club_by_id.get(d.marketing_club_id)))
            if d.status == "open":
                eff = _effective_probability(d, stage) or 0
                effective_value = _effective_value_cents(d)
                stage_value += effective_value
                stage_weighted += round(effective_value * eff / 100)
                total_open_count += 1
        total_open_value += stage_value
        total_weighted += stage_weighted
        stages_out.append({
            "id": str(stage.id), "key": stage.key, "name": stage.name,
            "position": stage.position, "default_probability": stage.default_probability,
            "is_won": stage.is_won, "is_lost": stage.is_lost, "hidden_from_board": stage.hidden_from_board,
            "minimized": stage.minimized,
            "deal_count": len(stage_deals),
            "value_cents": stage_value,
            "weighted_value_cents": stage_weighted,
            "deals": deals_out,
        })
    return {
        "pipeline": {"id": str(pipeline.id), "name": pipeline.name, "scope": pipeline.scope,
                    "terms": terms_for_pipeline(pipeline)},
        "stages": stages_out,
        "totals": {
            "open_value_cents": total_open_value,
            "weighted_value_cents": total_weighted,
            "open_count": total_open_count,
        },
    }


# ─── Deals ────────────────────────────────────────────────────────────────────

async def list_deals(session: AsyncSession, pipeline_id, *,
                     status: Optional[str] = None, include_archived: bool = False,
                     owner_user_id=None) -> list[CrmDeal]:
    stmt = select(CrmDeal).where(CrmDeal.pipeline_id == pipeline_id)
    if not include_archived:
        stmt = stmt.where(CrmDeal.archived_at.is_(None))
    if status:
        stmt = stmt.where(CrmDeal.status == status)
    # Sales Workspace's row-level restriction for a 'sales'-role user — see
    # routers/sales_workspace.py. None (the default, every other caller)
    # applies no filter at all, same shape as list_events's owner_user_id.
    if owner_user_id is not None:
        stmt = stmt.where(CrmDeal.owner_user_id == owner_user_id)
    stmt = stmt.order_by(CrmDeal.updated_at.desc())
    return (await session.execute(stmt)).scalars().all()


async def get_deal(session: AsyncSession, deal_id, scope: str, organisation_id=None) -> Optional[CrmDeal]:
    deal = await session.get(CrmDeal, deal_id)
    if deal is None or deal.scope != scope:
        return None
    if scope == SCOPE_CLUB and str(deal.organisation_id) != str(organisation_id):
        return None
    return deal


async def get_deal_pipeline(session: AsyncSession, deal: CrmDeal) -> Optional[CrmPipeline]:
    """The (stages-loaded) pipeline a deal belongs to — for serialising a
    single deal without the caller needing to already know which pipeline."""
    stmt = select(CrmPipeline).options(selectinload(CrmPipeline.stages)).where(CrmPipeline.id == deal.pipeline_id)
    return (await session.execute(stmt)).scalars().first()


def value_from_modules(module_keys) -> int:
    """The bundle-discounted module price (billing_pricing.price_for), in
    cents — the ONE place a platform deal's Product-Interest-driven Value is
    computed from, so it can never silently drift from module_keys."""
    keys = sorted(set(module_keys or []))
    if not keys:
        return 0
    return int(round(price_for(keys)["total"] * 100))


async def recalc_product_interest(session: AsyncSession, deal: CrmDeal, club: Optional[MarketingClub]) -> bool:
    """Re-derive a platform deal's Product Interest (module_keys) from the
    linked club's tracked website visits (club_directory.club_visit_detail's
    ranked ``inferred_modules``), and recompute value_cents to match. Always
    switches the deal back to 'auto' — the counterpart to a super admin
    manually overriding a module chip (which sets 'manual'). A deal with no
    linked club, or a club with no tracked visits at all, falls back to
    ``['core']`` (never leaves module_keys empty). Returns whether any real
    tracked visit was actually found — a caller/UI can tell "recalculated
    from N page views" apart from "no analytics yet, defaulted to Stats",
    which otherwise look identical when the deal was already just ['core']."""
    from app.services import club_directory
    inferred = ["core"]
    had_data = False
    if club is not None:
        detail = await club_directory.club_visit_detail(session, club.id)
        if detail.get("inferred_modules"):
            inferred = detail["inferred_modules"]
            had_data = bool(detail.get("views"))
    deal.module_keys = inferred
    deal.value_cents = value_from_modules(inferred)
    deal.product_interest_source = "auto"
    deal.updated_at = func.now()
    return had_data


async def create_deal(session: AsyncSession, *, scope: str, pipeline_id, stage_id,
                      title: str, organisation_id=None, marketing_club_id=None,
                      value_cents: int = 0, currency: str = "AUD",
                      probability: Optional[int] = None, module_keys=None,
                      expected_close_date=None, owner_user_id=None,
                      source: str = "manual", onboarding_method: Optional[str] = None,
                      lead_source: Optional[str] = None,
                      commission_rep_user_id=None, commission_attributed_at=None,
                      commission_attributed_via: Optional[str] = None) -> CrmDeal:
    keys = list(module_keys or [])
    # A platform deal's Value is Product-Interest-driven (see value_from_modules)
    # — a club-scope tracker (sponsors/grants/custom) has no module_keys concept
    # and keeps value_cents fully manual, same as before.
    if scope == SCOPE_PLATFORM and keys:
        value_cents = value_from_modules(keys)
    # A deal created directly INTO a Won/Lost stage must not default to the
    # model's plain "open" — move_stage already derives status from the
    # target stage's terminal flags for an existing deal's transition; a
    # brand-new deal minted straight into that stage needs the same
    # derivation, or it reads "open" forever until something happens to move
    # it again (a real desync a stage-scoped filter elsewhere then has to
    # work around — see routers/sales_workspace.py's queue).
    stage = await session.get(CrmStage, stage_id)
    status = "won" if (stage and stage.is_won) else "lost" if (stage and stage.is_lost) else "open"
    # A plain Python value here, NOT func.now() (what move_stage/close_deal use
    # for the same field) — assigning a raw SQL expression to a mapped column
    # marks it expired after flush, and this function's callers routinely
    # serialise the deal (reading .closed_at) right after create_deal returns,
    # with no refresh in between. A real datetime avoids that MissingGreenlet
    # trap entirely; the couple of seconds it might lag an immediately-following
    # commit's clock doesn't matter for a "when was this closed" field.
    deal = CrmDeal(
        scope=scope, organisation_id=organisation_id, marketing_club_id=marketing_club_id,
        pipeline_id=pipeline_id, stage_id=stage_id, title=(title or "Untitled deal")[:300],
        value_cents=max(0, int(value_cents or 0)), currency=currency or "AUD",
        probability=probability, module_keys=keys, status=status,
        closed_at=datetime.now(timezone.utc) if status != "open" else None,
        expected_close_date=expected_close_date, owner_user_id=owner_user_id, source=source,
        onboarding_method=onboarding_method, lead_source=lead_source,
        # Carried from the club's earlier deal when this is repeat business —
        # see sync_platform_deal_for_club. Set BEFORE the rate is stamped
        # below, or an upsell won at payment time would be rated as though
        # nobody had earned the club.
        commission_rep_user_id=commission_rep_user_id,
        commission_attributed_at=commission_attributed_at,
        commission_attributed_via=commission_attributed_via,
    )
    session.add(deal)
    await session.flush()
    return deal


_DEAL_CLEARABLE_FIELDS = ("probability", "expected_close_date", "owner_user_id",
                         "onboarding_method", "lead_source",
                         "discount_amount_cents", "discount_percent", "discount_reason")


async def update_deal(session: AsyncSession, deal: CrmDeal, **fields) -> CrmDeal:
    for key in ("title", "value_cents", "currency", "probability", "module_keys",
                "expected_close_date", "owner_user_id", "onboarding_method", "lead_source",
                "discount_amount_cents", "discount_percent", "discount_reason",
                "product_interest_source"):
        if key not in fields:
            continue
        # Most fields never take an explicit null (title/value_cents/module_keys
        # shouldn't ever be wiped by omission-vs-null ambiguity), but these are
        # legitimately clearable (e.g. "unassign the owner", "remove the
        # discount") — the request body sending an explicit None for them
        # means "clear it", not "no change" (an unsent field is simply absent
        # from `fields` at all, since the router calls
        # model_dump(exclude_unset=True)).
        if fields[key] is not None or key in _DEAL_CLEARABLE_FIELDS:
            setattr(deal, key, fields[key])
    # Product Interest drives Value automatically for a platform deal — editing
    # module_keys recomputes value_cents from the bundle-discounted module
    # price, so the two fields can never silently drift apart. Club-scope
    # deals (sponsors/grants/custom trackers) keep value_cents fully manual.
    if deal.scope == SCOPE_PLATFORM and "module_keys" in fields and fields["module_keys"] is not None:
        keys = sorted(set(fields["module_keys"]))
        # A platform deal always sells SOMETHING, so at least one module must
        # stay picked. Deliberately not "Stats must be picked": a club already
        # paying for Stats and trialling Select is a real deal for Select
        # alone, and forcing Core back on would overstate it. What is refused
        # is nothing at all — an opportunity to sell no product is not an
        # opportunity, and the empty state is also what left a stale dollar
        # figure standing beside "no modules".
        if not keys:
            raise ValueError("Pick at least one module — a deal has to be for something.")
        # The value is the price of what was picked, and follows it in both
        # directions. Anything else lets value and modules drift apart.
        deal.value_cents = value_from_modules(keys)
    if (deal.discount_amount_cents or deal.discount_percent) and not (deal.discount_reason or "").strip():
        raise ValueError("A discretionary discount requires a reason")
    deal.updated_at = func.now()
    return deal


async def move_stage(session: AsyncSession, deal: CrmDeal, stage: CrmStage, *,
                     probability: Optional[int] = None) -> CrmDeal:
    deal.stage_id = stage.id
    if probability is not None:
        deal.probability = probability
    deal.updated_at = func.now()
    if stage.is_won:
        deal.status = "won"
        deal.closed_at = func.now()
    elif stage.is_lost:
        deal.status = "lost"
        deal.closed_at = func.now()
    else:
        deal.status = "open"
        deal.closed_at = None
    return deal


async def close_deal(session: AsyncSession, deal: CrmDeal, pipeline: CrmPipeline, *,
                     status: str, lost_reason: Optional[str] = None) -> CrmDeal:
    target = next((s for s in pipeline.stages if (s.is_won if status == "won" else s.is_lost)), None)
    if target is not None:
        deal.stage_id = target.id
    deal.status = status
    deal.lost_reason = lost_reason if status == "lost" else None
    deal.closed_at = func.now()
    deal.updated_at = func.now()
    return deal


async def archive_deal(session: AsyncSession, deal: CrmDeal) -> CrmDeal:
    deal.archived_at = func.now()
    return deal


async def delete_deal(session: AsyncSession, deal: CrmDeal) -> None:
    """A real, permanent delete — unlike archive_deal, which just hides it.
    CrmActivity.deal_id and CrmDealContact.deal_id are both ON DELETE CASCADE,
    so the deal's notes/activity log and contact links go with it; no
    manual child cleanup needed."""
    await session.delete(deal)


async def hard_delete_registered_club(session: AsyncSession, org_id) -> None:
    """Permanently removes a REGISTERED club (Organisation) and its own login
    accounts — the club side of the super-admin CRM test-club purge (see
    routers/crm.py::super_delete_deal_permanent). Deliberately does NOT commit;
    the caller owns the transaction.

    - Deletes any user whose ONLY club membership was this club — never a super
      admin, and never a user who also belongs to another club (their other
      membership survives, so we leave the account alone).
    - Deletes the Organisation. Its FK ON DELETE CASCADE children (seasons /
      grades / games / players / per-game stats / memberships / module
      subscriptions / …) go with it; the handful of org-keyed tables that carry
      no FK are cleaned explicitly — this list MUST stay in sync with
      club_admin.py::delete_club, which does the same (migration 142 fixed the
      FK-cascade drift that used to 500 this on a club with real data).
    - Pre-deletes the per-game stat tables that carry an ON DELETE SET NULL FK
      (partnerships / fall_of_wickets / bowler_wickets / milestones) BEFORE the
      org delete — otherwise the cascade can still 500 with a spurious
      "partnerships_game_id_fkey … game_id not present in games" (see the
      inline note below). This is the fix for the reported CRM "delete
      permanently" failure.
    - marketing_clubs.existing_org_id is ON DELETE SET NULL, so the club's Club
      Directory row is UNLINKED but KEPT — a delete of this kind must never
      remove the club from the Club Directory.
    """
    oid = str(org_id)
    await session.execute(text("""
        DELETE FROM users u
        WHERE EXISTS (SELECT 1 FROM club_memberships m
                      WHERE m.user_id = u.id AND m.club_id = CAST(:id AS UUID))
          AND NOT EXISTS (SELECT 1 FROM club_memberships m2
                          WHERE m2.user_id = u.id AND m2.club_id <> CAST(:id AS UUID))
          AND NOT EXISTS (SELECT 1 FROM club_memberships ms
                          WHERE ms.user_id = u.id AND ms.role = 'super_admin')
    """), {"id": oid})
    for table in ("merge_logs", "merge_pair_ignores", "grade_merge_logs", "player_achievements"):
        await session.execute(text(f"DELETE FROM {table} WHERE org_id = CAST(:id AS UUID)"), {"id": oid})

    # Pre-delete the per-game stat rows that carry an ON DELETE SET NULL FK to
    # players (partnerships.batter1/2_id, fall_of_wickets.player_id,
    # bowler_wickets.fielder_id) or, for milestones, an ON DELETE SET NULL FK
    # to games. If these are left to the organisation-delete cascade below,
    # the delete can 500 with a spurious
    #   "partnerships_game_id_fkey ... Key (game_id)=(…) is not present in table games"
    # (the reported Trinity College bug). Cause: when a single row references
    # BOTH a to-be-deleted game (its game_id FK is ON DELETE CASCADE) AND a
    # to-be-deleted player (its batter/fielder FK is ON DELETE SET NULL),
    # Postgres can run the SET NULL *UPDATE* on that row after the game row is
    # already gone, and the UPDATE re-validates the row's game_id FK against a
    # now-missing game. The same fires for genuinely orphaned rows — a game_id
    # no longer present in `games` at all (left behind while migration 142's FK
    # was still NOT VALID) whose batter/fielder is one of this club's players.
    # Deleting these rows up-front, scoped to this org's games and players,
    # removes the SET NULL work entirely so the cascade never re-validates.
    # The CASCADE-only stat tables (batting_innings / bowling_spells /
    # fielding_stats / game_appearances) are safe to leave to the cascade — a
    # cascade row-delete never re-validates a FK.
    org_games = ("SELECT g.id FROM games g "
                 "JOIN grades gr ON gr.id = g.grade_id "
                 "JOIN seasons s ON s.id = gr.season_id "
                 "WHERE s.organisation_id = CAST(:id AS UUID)")
    org_players = "SELECT id FROM players WHERE organisation_id = CAST(:id AS UUID)"
    await session.execute(text(
        f"DELETE FROM partnerships p WHERE p.game_id IN ({org_games}) "
        f"OR p.batter1_id IN ({org_players}) OR p.batter2_id IN ({org_players})"
    ), {"id": oid})
    await session.execute(text(
        f"DELETE FROM fall_of_wickets f WHERE f.game_id IN ({org_games}) "
        f"OR f.player_id IN ({org_players})"
    ), {"id": oid})
    await session.execute(text(
        f"DELETE FROM bowler_wickets b WHERE b.game_id IN ({org_games}) "
        f"OR b.bowler_id IN ({org_players}) OR b.fielder_id IN ({org_players})"
    ), {"id": oid})
    await session.execute(text(
        f"DELETE FROM milestones m WHERE m.game_id IN ({org_games}) "
        f"OR m.player_id IN ({org_players})"
    ), {"id": oid})

    await session.execute(text("DELETE FROM organisations WHERE id = CAST(:id AS UUID)"), {"id": oid})


async def reset_marketing_club_engagement(session: AsyncSession, club: MarketingClub) -> None:
    """Wipe every sales-pipeline/engagement signal a super admin can have set
    on a prospect club (see engagement._engagement — this clears every
    input that function reads besides real web/email activity and
    club_onboarding_requests, which aren't safely scoped to one club without
    a direct FK) — for purging TEST activity on a real club's directory row,
    so a later genuine self-serve signup or enquiry scores itself fresh
    rather than inheriting stale test state. Does NOT delete the
    MarketingClub row itself — it's the club's real directory entry, not
    test data.

    Sets the fields DIRECTLY and does NOT commit — the caller owns the unit of
    work (super_delete_deal_permanent deletes the deal in the same
    transaction). This used to delegate to club_directory.set_sales_state,
    which runs its OWN session.commit() mid-flow; that committed (and expired)
    the caller's already-loaded deal object before it was deleted, which broke
    the delete and surfaced as a 500 with nothing removed. set_sales_state's
    trial-request / CRM side effects only fire when a module is ADDED,
    so a reset (which only clears) never triggered them anyway — nothing is
    lost by setting the same fields here directly."""
    club.trial_modules = []
    club.requested_trial_modules = []
    club.demo_status = None
    club.not_interested = False
    club.emailed_at = None
    club.emailed_via = None
    club.emailed_note = None
    club.engagement_score = None
    club.engagement_tier = None
    club.engagement_scored_at = None
    club.engagement_score_prev = None
    club.engagement_score_prev_date = None
    club.updated_at = func.now()


# ─── People / contacts ───────────────────────────────────────────────────────

async def resolve_person(session: AsyncSession, *, full_name: str, organisation_id=None,
                         marketing_club_id=None, email: Optional[str] = None,
                         phone: Optional[str] = None) -> CrmPerson:
    """Find-or-create a Person scoped to a club (or a prospect marketing club),
    deduped by email first, else an exact case-insensitive name match. Fills
    gaps on an existing match; never overwrites a value already on file."""
    email_l = (email or "").strip().lower() or None
    stmt = select(CrmPerson).options(selectinload(CrmPerson.roles))
    if organisation_id is not None:
        stmt = stmt.where(CrmPerson.organisation_id == organisation_id)
    elif marketing_club_id is not None:
        stmt = stmt.where(CrmPerson.marketing_club_id == marketing_club_id)
    else:
        stmt = stmt.where(CrmPerson.organisation_id.is_(None), CrmPerson.marketing_club_id.is_(None))

    person = None
    if email_l:
        person = (await session.execute(stmt.where(func.lower(CrmPerson.email) == email_l))).scalars().first()
    if person is None and full_name:
        person = (await session.execute(
            stmt.where(func.lower(CrmPerson.full_name) == full_name.strip().lower())
        )).scalars().first()
    if person is not None:
        if email_l and not person.email:
            person.email = email_l
        if phone and not person.phone:
            person.phone = phone
        return person

    person = CrmPerson(
        organisation_id=organisation_id, marketing_club_id=marketing_club_id,
        full_name=(full_name or "Unknown").strip()[:200] or "Unknown",
        email=email_l, phone=phone,
    )
    session.add(person)
    await session.flush()
    return person


async def list_people(session: AsyncSession, *, organisation_id=None, marketing_club_id=None,
                      q: Optional[str] = None, limit: int = 200) -> list[CrmPerson]:
    stmt = select(CrmPerson).options(selectinload(CrmPerson.roles))
    if organisation_id is not None:
        stmt = stmt.where(CrmPerson.organisation_id == organisation_id)
    if marketing_club_id is not None:
        stmt = stmt.where(CrmPerson.marketing_club_id == marketing_club_id)
    if q:
        needle = f"%{q.strip().lower()}%"
        stmt = stmt.where(func.lower(CrmPerson.full_name).like(needle) | func.lower(CrmPerson.email).like(needle))
    stmt = stmt.order_by(CrmPerson.full_name).limit(limit)
    return (await session.execute(stmt)).scalars().all()


async def add_person_role(session: AsyncSession, person_id, *, role: str,
                          organisation_id=None, title: Optional[str] = None,
                          started_at=None, ended_at=None, notes: Optional[str] = None) -> CrmPersonRole:
    role_row = CrmPersonRole(
        person_id=person_id, organisation_id=organisation_id,
        role=role if role in PERSON_ROLES else "other", title=title,
        started_at=started_at, ended_at=ended_at, notes=notes,
    )
    session.add(role_row)
    await session.flush()
    return role_row


async def link_deal_contact(session: AsyncSession, deal_id, person_id,
                            role_on_deal: Optional[str] = None) -> CrmDealContact:
    existing = (await session.execute(
        select(CrmDealContact).where(CrmDealContact.deal_id == deal_id, CrmDealContact.person_id == person_id)
    )).scalars().first()
    if existing is not None:
        if role_on_deal is not None:
            existing.role_on_deal = role_on_deal
        return existing
    link = CrmDealContact(deal_id=deal_id, person_id=person_id, role_on_deal=role_on_deal)
    session.add(link)
    await session.flush()
    return link


# Convention, not a column: at most one CrmDealContact per deal carries this
# role at a time (enforced by set_point_of_contact clearing any other holder)
# — mirrors the single "Point of Contact" field an Opportunity carries, on
# top of our own model's richer many-contacts-per-deal shape.
POINT_OF_CONTACT_ROLE = "point_of_contact"


async def set_point_of_contact(session: AsyncSession, deal_id, person_id) -> CrmDealContact:
    """Designate ``person_id`` as the deal's ONE point of contact, demoting
    whoever held that role before (their link stays, just loses the role) —
    without this, re-designating would leave two contacts both flagged as
    the point of contact."""
    await session.execute(
        sa_update(CrmDealContact).where(
            CrmDealContact.deal_id == deal_id, CrmDealContact.role_on_deal == POINT_OF_CONTACT_ROLE,
            CrmDealContact.person_id != person_id,
        ).values(role_on_deal=None))
    return await link_deal_contact(session, deal_id, person_id, role_on_deal=POINT_OF_CONTACT_ROLE)


async def best_known_contact_for_deal(session: AsyncSession, deal: CrmDeal) -> Optional[dict]:
    """Best-known ``{full_name, email, phone}`` for a deal that has no linked
    CRM contact yet — used both when a deal is auto-created (to seed its
    contact) and by the backfill script. Sources, in strict priority order:

      1. The **self-serve registering admin** — the
         ``MarketingClubContact`` with ``source='self_serve_trial'`` on the
         deal's prospect club (the person who actually signed the club up).
      2. The linked customer org's **PRIMARY admin ``User``** — the club-admin
         details shown on ``/admin/super/clubs`` (name / email / mobile). The
         authoritative account record, so it beats any generic directory row.
      3. Any other ``MarketingClubContact`` on the club — the usual reason a
         deal exists for a club that never onboarded (anonymous page views
         tracked via the club's utm_code put it on the board). Here the point
         is to end up with someone we can actually contact, so a row that
         carries an **email** wins first, then one that also has a **name**,
         then the most senior officer (lowest ``role_rank``), then the oldest.
      4. The marketing club's own ``contact_email`` / ``contact_phone`` role
         mailbox, named after the club as a last resort.

    Returns ``None`` when nothing usable is on file."""
    club_id = deal.marketing_club_id

    def _from_contact_row(row) -> Optional[dict]:
        if row is not None and (row.full_name or row.email or row.mobile):
            return {"full_name": row.full_name, "email": row.email, "phone": row.mobile}
        return None

    # 1. The self-serve registering admin.
    if club_id is not None:
        row = (await session.execute(
            select(MarketingClubContact)
            .where(MarketingClubContact.marketing_club_id == club_id,
                   MarketingClubContact.source == "self_serve_trial")
            .order_by(
                (MarketingClubContact.email.isnot(None)).desc(),
                MarketingClubContact.created_at.asc(),
            ).limit(1)
        )).scalars().first()
        got = _from_contact_row(row)
        if got is not None:
            return got

    # 2. The linked customer org's PRIMARY admin (the /admin/super/clubs
    #    club-admin details) — authoritative, so it ranks above the generic
    #    directory rows below.
    org_id = deal.organisation_id
    if org_id is None and club_id is not None:
        club = await session.get(MarketingClub, club_id)
        org_id = club.existing_org_id if club else None
    if org_id is not None:
        user = (await session.execute(
            select(User)
            .join(ClubMembership, ClubMembership.user_id == User.id)
            .where(ClubMembership.club_id == org_id)
            .order_by(ClubMembership.is_primary_admin.desc(), ClubMembership.created_at.asc())
            .limit(1)
        )).scalars().first()
        if user is not None:
            # Prefer the full first+last name (what the registration form
            # captured, e.g. "Andrew Auciello") over a short display_name
            # ("Andrew").
            name = (" ".join(p for p in (user.first_name, user.last_name) if p).strip()
                    or user.display_name
                    or None)
            if name or user.email or user.mobile_number:
                return {"full_name": name, "email": user.email, "phone": user.mobile_number}

    # 3. Any other directory contact on the club — for a club that never
    #    onboarded (on the board via anonymous utm_code page views) the goal
    #    is a contactable person: prefer a row with an email, then one that
    #    also has a name, then the most senior officer.
    if club_id is not None:
        row = (await session.execute(
            select(MarketingClubContact)
            .where(MarketingClubContact.marketing_club_id == club_id)
            .order_by(
                (MarketingClubContact.email.isnot(None)).desc(),
                (MarketingClubContact.full_name.isnot(None)).desc(),
                MarketingClubContact.role_rank.asc(),
                MarketingClubContact.created_at.asc(),
            ).limit(1)
        )).scalars().first()
        got = _from_contact_row(row)
        if got is not None:
            return got

    # 4. The marketing club's own role mailbox.
    if club_id is not None:
        club = await session.get(MarketingClub, club_id)
        if club is not None and (club.contact_email or club.contact_phone):
            return {"full_name": club.name, "email": club.contact_email, "phone": club.contact_phone}

    return None


async def ensure_deal_contact(session: AsyncSession, deal: CrmDeal, *,
                              full_name: Optional[str] = None, email: Optional[str] = None,
                              phone: Optional[str] = None,
                              set_poc: bool = True, force: bool = False) -> Optional[CrmDealContact]:
    """Resolve-or-create a ``CrmPerson`` from the given contact details (or,
    when none are passed, the deal's best-known club contact) and link it to
    ``deal``. A **no-op** — returns ``None`` — if the deal already has a linked
    contact, or no usable contact details are available. When ``set_poc`` is
    true (the default) the person is also flagged as the deal's point of
    contact so it shows on the pipeline card, not just in the deal's Contacts
    list.

    ``force=True`` (used by the backfill's "all deals" mode) skips the
    already-has-a-contact short-circuit, re-resolving the best-known contact
    and re-pointing the deal at it — an existing point of contact is demoted
    (kept as a linked contact, just no longer the POC), never deleted, so no
    history is lost. Caller commits."""
    if not force:
        already = (await session.execute(
            select(CrmDealContact.id).where(CrmDealContact.deal_id == deal.id).limit(1)
        )).scalar_one_or_none()
        if already is not None:
            return None

    name, mail, ph = (full_name or "").strip() or None, (email or "").strip() or None, (phone or "").strip() or None
    if not (name or mail or ph):
        best = await best_known_contact_for_deal(session, deal)
        if best is None:
            return None
        name, mail, ph = best.get("full_name"), best.get("email"), best.get("phone")
    if not (name or mail or ph):
        return None

    person = await resolve_person(
        session, organisation_id=deal.organisation_id,
        marketing_club_id=deal.marketing_club_id,
        full_name=name or "Committee Members", email=mail, phone=ph)
    if set_poc:
        return await set_point_of_contact(session, deal.id, person.id)
    return await link_deal_contact(session, deal.id, person.id)


async def clubs_by_ids(session: AsyncSession, club_ids) -> dict:
    """marketing_club_id -> MarketingClub, for the set of ids actually
    referenced by a batch of deals — avoids an N+1 query per deal when
    serialising a board/list."""
    ids = {c for c in club_ids if c is not None}
    if not ids:
        return {}
    rows = (await session.execute(select(MarketingClub).where(MarketingClub.id.in_(ids)))).scalars().all()
    return {c.id: c for c in rows}


async def poc_contacts_by_deal(session: AsyncSession, deal_ids) -> dict:
    """deal_id -> {"name", "email"} for its designated point of contact,
    batched for the platform deal list's search/filter bar (poc_name) AND
    the "Create a BetterComms list" preview (which shows the email and
    highlights a deal missing either one)."""
    ids = list(deal_ids)
    if not ids:
        return {}
    rows = (await session.execute(
        select(CrmDealContact.deal_id, CrmPerson.full_name, CrmPerson.email)
        .join(CrmPerson, CrmPerson.id == CrmDealContact.person_id)
        .where(CrmDealContact.deal_id.in_(ids), CrmDealContact.role_on_deal == POINT_OF_CONTACT_ROLE)
    )).all()
    return {deal_id: {"name": name, "email": email} for deal_id, name, email in rows}


async def acquisition_channels_by_club(session: AsyncSession, club_by_id: dict) -> dict:
    """marketing_club_id -> a best-guess acquisition channel label, for the
    Super Admin CRM's "Source" filter — batched (no N+1 per deal). Priority,
    most-specific first:
      1. The linked Organisation's real signup attribution
         (signup_attribution.utm_source, e.g. "google"/"facebook" — only set
         for a self-serve ad-driven registration; else signup_source itself,
         "self_serve_ad"/"self_serve_organic").
      2. The most recent club_onboarding_requests row matching one of the
         club's own contact emails ("contact_form" = the full Contact page,
         "cta_quick_form" = the quick "Get your club on BetterCricket" modal).
    Returns None for a club with neither signal — the caller falls back to
    the deal's own `source` (manual/auto_enquiry/auto_trial/twenty_import)."""
    out: dict = {}
    org_ids = {c.existing_org_id for c in club_by_id.values() if c.existing_org_id}
    orgs: dict = {}
    if org_ids:
        rows = (await session.execute(
            select(Organisation.id, Organisation.signup_source, Organisation.signup_attribution)
            .where(Organisation.id.in_(org_ids))
        )).all()
        orgs = {r[0]: (r[1], r[2]) for r in rows}

    club_ids = list(club_by_id.keys())
    club_by_email: dict = {}
    if club_ids:
        contact_rows = (await session.execute(
            select(MarketingClubContact.marketing_club_id, MarketingClubContact.email)
            .where(MarketingClubContact.marketing_club_id.in_(club_ids),
                  MarketingClubContact.email.isnot(None), MarketingClubContact.email != "")
        )).all()
        for cid, email in contact_rows:
            club_by_email.setdefault(email.strip().lower(), cid)

    onboarding_source_by_club: dict = {}
    if club_by_email:
        rows = (await session.execute(
            select(ClubOnboardingRequest.email, ClubOnboardingRequest.source)
            .where(func.lower(ClubOnboardingRequest.email).in_(club_by_email.keys()))
            .order_by(ClubOnboardingRequest.created_at.desc())
        )).all()
        for email, source in rows:
            cid = club_by_email.get((email or "").strip().lower())
            if cid is not None and cid not in onboarding_source_by_club:
                onboarding_source_by_club[cid] = source

    for cid, club in club_by_id.items():
        channel = None
        if club.existing_org_id and club.existing_org_id in orgs:
            signup_source, attribution = orgs[club.existing_org_id]
            utm_source = (attribution or {}).get("utm_source") if isinstance(attribution, dict) else None
            channel = utm_source or signup_source
        if not channel:
            channel = onboarding_source_by_club.get(cid)
        out[cid] = channel
    return out


async def trial_days_remaining_by_club(session: AsyncSession, club_by_id: dict) -> dict:
    """marketing_club_id -> {billable_module_key: days_remaining}, for every
    club linked to an onboarded org with at least one currently-tracked
    module trial (status still ``trial`` — see module_subscriptions.
    sweep_expired_trials, which leaves an expired trial's row/status alone
    and just refreshes the held-modules cache) — batched (no N+1). Powers
    the CRM card's per-module trial countdown, the "trial expiring between X
    and Y days" filter, and the expired-trial badge. A prospect that's never
    been onboarded (no existing_org_id) has no tracked trial_ends_at at all
    and is simply absent from the result.

    ``days_remaining`` is ``club_trial_window.days_left``: calendar days in Perth while the
    trial runs (a club that signed up today for 14 days reads 14), SIGNED and NOT clamped at 0 —
    negative means the trial's end date has already passed (e.g. -3 = expired 3 days ago),
    which is the whole point: a caller needs to tell "expires today" (0)
    apart from "already expired" (< 0) to render an EXPIRED badge instead of
    a countdown. Do not clamp this back to 0 in a new caller — that's the
    exact bug this fixed (every already-expired trial used to read
    identically to one expiring today)."""
    from app.auth.modules import STATUS_TRIAL, billing_key_for
    org_to_club = {c.existing_org_id: cid for cid, c in club_by_id.items() if c.existing_org_id}
    if not org_to_club:
        return {}
    rows = (await session.execute(
        select(OrgModuleSubscription.organisation_id, OrgModuleSubscription.module_key,
              OrgModuleSubscription.trial_ends_at)
        .where(OrgModuleSubscription.organisation_id.in_(org_to_club.keys()),
              OrgModuleSubscription.status == STATUS_TRIAL,
              OrgModuleSubscription.trial_ends_at.isnot(None))
    )).all()
    now = datetime.now(timezone.utc)
    out: dict = {}
    for org_id, module_key, ends_at in rows:
        cid = org_to_club.get(org_id)
        if cid is None:
            continue
        # The one count the segments, Trial Summary and {{trial_days_left}} use: calendar days in
        # Perth while the trial runs, negative once it has finished.
        days = club_trial_window.days_left(ends_at, now)
        out.setdefault(cid, {})[billing_key_for(module_key)] = days
    return out


async def subscribed_modules_by_club(session: AsyncSession, club_by_id: dict) -> dict:
    """marketing_club_id -> [billable_module_key, ...] the club is ALREADY a
    PAYING subscriber for (active/past_due, never a trial) — the counterpart
    to trial_days_remaining_by_club. Lets the card grey out a module chip and
    suppress its trial countdown once the club has actually bought it,
    instead of showing a stale "days remaining" for a module they no longer
    need to trial."""
    from app.auth.modules import PAID_STATUSES, billing_key_for
    org_to_club = {c.existing_org_id: cid for cid, c in club_by_id.items() if c.existing_org_id}
    if not org_to_club:
        return {}
    rows = (await session.execute(
        select(OrgModuleSubscription.organisation_id, OrgModuleSubscription.module_key)
        .where(OrgModuleSubscription.organisation_id.in_(org_to_club.keys()),
              OrgModuleSubscription.status.in_(PAID_STATUSES))
    )).all()
    out: dict = {}
    for org_id, module_key in rows:
        cid = org_to_club.get(org_id)
        if cid is None:
            continue
        out.setdefault(cid, set()).add(billing_key_for(module_key))
    return {cid: sorted(keys) for cid, keys in out.items()}


# Page-view activity is recency-focused (the "New Deal Activity" filter only
# asks Today / a date range), so the resolved-visit scan is bounded to a recent
# window rather than the whole usage_events history — an old prospect visit
# doesn't count as "recent activity" and the durable signals (deal edits,
# subscription changes, onboarding steps, logged activities) carry full history
# regardless.
_ACTIVITY_PAGEVIEW_LOOKBACK_DAYS = 90


async def last_activity_at_by_deal(session: AsyncSession, deals, club_by_id: dict) -> dict:
    """deal_id (UUID) -> the most recent 'activity' datetime for the deal, for
    the CRM pipeline's "New Deal Activity" recency filter. Aggregates, per deal,
    the latest of:
      - the deal's own created_at / updated_at — covers manual edits and every
        stage promotion, whether done by hand (super/club move_stage) or
        automatically (engagement-score promotion, sync_platform_deal_for_club
        from an enquiry / wizard lead / self-serve or super-admin trial), all of
        which bump updated_at;
      - its latest CrmActivity (logged notes + auto-promotion system rows);
      - for a linked/onboarded org: the latest module-subscription change
        (trial start, new subscription, cancel, pause — all maintain updated_at,
        see services/module_subscriptions.py) and the latest onboarding-wizard
        update (a setup step completed/skipped/marked N-A);
      - the club's latest tracked page view — the club's own org traffic
        (customer branch) plus, for a prospect, resolved marketing-page/UTM
        visits, both bounded to the last _ACTIVITY_PAGEVIEW_LOOKBACK_DAYS.

    Batched (no N+1). Each DB step is individually guarded so one slow/failing
    query (e.g. the heavier prospect page-view resolution) degrades that one
    signal rather than losing the durable deal/subscription/wizard timestamps —
    the deal's own updated_at is always present."""
    out: dict = {}

    def bump(deal_id, dt):
        if dt is None:
            return
        cur = out.get(deal_id)
        if cur is None or dt > cur:
            out[deal_id] = dt

    deals = list(deals)
    for d in deals:
        bump(d.id, d.updated_at)
        bump(d.id, d.created_at)
    deal_ids = [d.id for d in deals]
    if not deal_ids:
        return out

    since = datetime.now(timezone.utc) - timedelta(days=_ACTIVITY_PAGEVIEW_LOOKBACK_DAYS)

    # Latest logged/automatic activity per deal.
    try:
        for deal_id, last_at in (await session.execute(
            select(CrmActivity.deal_id, func.max(CrmActivity.occurred_at))
            .where(CrmActivity.deal_id.in_(deal_ids))
            .group_by(CrmActivity.deal_id)
        )).all():
            bump(deal_id, last_at)
    except Exception:  # noqa: BLE001
        logger.exception("last_activity_at_by_deal: CrmActivity max failed")

    # Org-linked signals — map each linked org to the deals whose club uses it.
    deals_by_org: dict = {}
    for d in deals:
        club = club_by_id.get(d.marketing_club_id) if d.marketing_club_id else None
        if club is not None and club.existing_org_id:
            deals_by_org.setdefault(club.existing_org_id, []).append(d.id)
    org_ids = list(deals_by_org.keys())

    if org_ids:
        try:
            for org_id, last_at in (await session.execute(
                select(OrgModuleSubscription.organisation_id,
                       func.max(OrgModuleSubscription.updated_at))
                .where(OrgModuleSubscription.organisation_id.in_(org_ids))
                .group_by(OrgModuleSubscription.organisation_id)
            )).all():
                for did in deals_by_org.get(org_id, ()):
                    bump(did, last_at)
        except Exception:  # noqa: BLE001
            logger.exception("last_activity_at_by_deal: module-subscription max failed")
        try:
            for org_id, last_at in (await session.execute(
                select(OnboardingWizardState.organisation_id, OnboardingWizardState.updated_at)
                .where(OnboardingWizardState.organisation_id.in_(org_ids))
            )).all():
                for did in deals_by_org.get(org_id, ()):
                    bump(did, last_at)
        except Exception:  # noqa: BLE001
            logger.exception("last_activity_at_by_deal: onboarding-wizard update failed")
        # Customer page views — the club's own (org-attributed) traffic.
        try:
            rows = (await session.execute(
                text("SELECT org_id, MAX(created_at) AS last_at FROM usage_events "
                     "WHERE org_id IN :orgs AND created_at >= :since GROUP BY org_id")
                .bindparams(bindparam("orgs", expanding=True), bindparam("since")),
                {"orgs": org_ids, "since": since},
            )).all()
            for org_id, last_at in rows:
                for did in deals_by_org.get(org_id, ()):
                    bump(did, last_at)
        except Exception:  # noqa: BLE001
            logger.exception("last_activity_at_by_deal: customer page-view max failed")

    # Prospect page views — resolved marketing-page/UTM visits (a prospect has
    # no org, so its browsing never lands in the org-attributed branch above).
    deals_by_club_str: dict = {}
    for d in deals:
        if d.marketing_club_id:
            deals_by_club_str.setdefault(str(d.marketing_club_id), []).append(d.id)
    prospect_club_ids = [
        str(cid) for cid, c in club_by_id.items()
        if c is not None and not c.existing_org_id and str(cid) in deals_by_club_str
    ]
    if prospect_club_ids:
        try:
            from app.services.club_directory import _RESOLVED_VISITS
            # The `AND ue.created_at >= :since` is pushed INSIDE _RESOLVED_VISITS
            # (its own WHERE clause) so the window filters the scan before the
            # per-row correlated club resolution runs — that ordering is what
            # keeps this bounded rather than resolving the whole history.
            rows = (await session.execute(
                text(f"SELECT v.cid, MAX(v.created_at) AS last_at "
                     f"FROM ({_RESOLVED_VISITS} AND ue.created_at >= :since) v "
                     "WHERE v.cid IN :cids GROUP BY v.cid")
                .bindparams(bindparam("cids", expanding=True), bindparam("since")),
                {"cids": prospect_club_ids, "since": since},
            )).all()
            for cid, last_at in rows:
                for did in deals_by_club_str.get(str(cid), ()):
                    bump(did, last_at)
        except Exception:  # noqa: BLE001
            logger.exception("last_activity_at_by_deal: prospect page-view resolution failed")

    return out


# ─── Tier 2: incremental pipeline-card recompute (the ~1-min background sweep) ──
# Re-score ONLY the clubs that currently have a deal card AND had new telemetry
# in the last lookback window — cheap enough to run every minute. Tier 1
# (check_web_signal_promotion) already re-scores a matched club instantly on
# each event; this is the periodic backstop that guarantees freshness and
# catches signals the web hook doesn't (a subscription/onboarding change), while
# the full Club-Directory sweep (recalc_engagement, Tier 3) handles slow decay.

async def _card_clubs_with_recent_activity(session: AsyncSession, card_clubs_by_id: dict, since) -> set:
    """Of the clubs that currently hold a deal card, the subset whose telemetry
    changed since ``since``: a page view (own org traffic, or a resolved
    prospect/public visit via the pre-stamped resolved_marketing_club_id index),
    a module-subscription change (trial/subscribe/cancel/pause), or an
    onboarding-wizard update. Uses the indexed resolved_marketing_club_id column
    the instant path already stamps (NOT the 7-subquery _RESOLVED_CID scan), so
    it's cheap at a per-minute cadence. Email opens/clicks aren't scanned here —
    they already fire the instant Tier-1 recompute via ses_events, and Tier 3 is
    the backstop. Each sub-query is guarded so one failure can't abort the
    sweep."""
    changed: set = set()
    if not card_clubs_by_id:
        return changed
    org_to_clubs: dict = {}
    for cid, c in card_clubs_by_id.items():
        if c is not None and c.existing_org_id:
            org_to_clubs.setdefault(c.existing_org_id, []).append(cid)
    org_ids = list(org_to_clubs.keys())
    all_ids = list(card_clubs_by_id.keys())

    if org_ids:
        try:
            for (org_id,) in (await session.execute(
                select(OrgModuleSubscription.organisation_id).distinct()
                .where(OrgModuleSubscription.organisation_id.in_(org_ids),
                       OrgModuleSubscription.updated_at >= since)
            )).all():
                changed.update(org_to_clubs.get(org_id, ()))
        except Exception:  # noqa: BLE001
            logger.exception("_card_clubs_with_recent_activity: module-subscription scan failed")
        try:
            for (org_id,) in (await session.execute(
                select(OnboardingWizardState.organisation_id)
                .where(OnboardingWizardState.organisation_id.in_(org_ids),
                       OnboardingWizardState.updated_at >= since)
            )).all():
                changed.update(org_to_clubs.get(org_id, ()))
        except Exception:  # noqa: BLE001
            logger.exception("_card_clubs_with_recent_activity: onboarding scan failed")
        try:
            for (org_id,) in (await session.execute(
                text("SELECT DISTINCT org_id FROM usage_events "
                     "WHERE org_id IN :orgs AND created_at >= :since")
                .bindparams(bindparam("orgs", expanding=True), bindparam("since")),
                {"orgs": org_ids, "since": since},
            )).all():
                changed.update(org_to_clubs.get(org_id, ()))
        except Exception:  # noqa: BLE001
            logger.exception("_card_clubs_with_recent_activity: customer page-view scan failed")

    # Resolved prospect/public page views — the indexed resolved_marketing_club_id
    # column (stamped by the instant path for both a prospect visit AND a
    # customer's own anonymous public traffic), so an equality on it is cheap.
    if all_ids:
        try:
            for (cid,) in (await session.execute(
                text("SELECT DISTINCT resolved_marketing_club_id FROM usage_events "
                     "WHERE resolved_marketing_club_id IN :cids AND created_at >= :since")
                .bindparams(bindparam("cids", expanding=True), bindparam("since")),
                {"cids": all_ids, "since": since},
            )).all():
                if cid in card_clubs_by_id:
                    changed.add(cid)
        except Exception:  # noqa: BLE001
            logger.exception("_card_clubs_with_recent_activity: resolved page-view scan failed")
    return changed


async def recalc_pipeline_cards(lookback_seconds: int = 120) -> dict:
    """Tier 2 — the frequent incremental sweep. Re-score ONLY the clubs that (a)
    currently hold an open deal card on the platform pipeline and (b) had new
    telemetry in the last ``lookback_seconds``, then re-run each one's pipeline
    membership + score-based promotion (sync_engagement_promotion, fast_web).
    Opens its own session, commits per club, and never raises — returns a small
    summary. Cheap by construction: the activity scan is indexed and the
    re-score runs only on the (usually few) changed clubs. recalc_engagement
    (Tier 3) is the full-directory backstop for slow decay / anything missed."""
    from app.models.db import async_session_maker
    since = datetime.now(timezone.utc) - timedelta(seconds=max(1, lookback_seconds))
    processed = promoted = errors = 0
    try:
        async with async_session_maker() as session:
            pipeline = await ensure_platform_pipeline(session)
            club_ids = [row[0] for row in (await session.execute(
                select(CrmDeal.marketing_club_id).distinct().where(
                    CrmDeal.pipeline_id == pipeline.id,
                    CrmDeal.status == "open",
                    CrmDeal.archived_at.is_(None),
                    CrmDeal.marketing_club_id.isnot(None),
                )
            )).all()]
            if not club_ids:
                return {"candidates": 0, "changed": 0, "processed": 0, "promoted": 0, "errors": 0}
            card_clubs = {c.id: c for c in (await session.execute(
                select(MarketingClub).where(MarketingClub.id.in_(club_ids))
            )).scalars().all()}
            changed = await _card_clubs_with_recent_activity(session, card_clubs, since)
            # One parameter resolution for the whole sweep, so a save landing
            # mid-run cannot score half the cards by one set of weights.
            from app.services import engagement_params
            sweep_params = await engagement_params.get_params(session)
            # Re-fetch each club FRESH inside the loop (never touch the pre-loaded
            # card_clubs objects here): a commit/rollback below expires every
            # attached ORM object, so reading a stale one's attribute would fire a
            # lazy load and raise MissingGreenlet — the same trap recalc_engagement
            # documents. `changed` holds plain UUIDs, so it's safe to iterate.
            for cid in changed:
                try:
                    club = await session.get(MarketingClub, cid)
                    if club is None:
                        continue
                    org = (await session.get(
                        Organisation, club.existing_org_id,
                        options=[selectinload(Organisation.module_subscriptions)])
                        if club.existing_org_id else None)
                    deal = await sync_engagement_promotion(session, club, org,
                                                          fast_web=True,
                                                          params=sweep_params)
                    if deal is not None:
                        promoted += 1
                    processed += 1
                    await session.commit()
                except Exception:  # noqa: BLE001 — one club must not abort the sweep
                    errors += 1
                    await session.rollback()
                    logger.exception("recalc_pipeline_cards: re-score failed for club %s", cid)
            return {"candidates": len(card_clubs), "changed": len(changed),
                    "processed": processed, "promoted": promoted, "errors": errors}
    except Exception:  # noqa: BLE001
        logger.exception("recalc_pipeline_cards failed")
        return {"error": "failed", "processed": processed, "promoted": promoted, "errors": errors}


async def club_stats_by_club(session: AsyncSession, club_by_id: dict) -> dict:
    """marketing_club_id -> onboarded-club facts for the Kanban card's state
    line (a subscriber/trialing club only): seasons/grades/players counts,
    setup progress (done/total), and 'active since' (the earliest module
    subscription start). Mirrors the All Clubs page's own per-club stats
    (club_admin.list_all_clubs) but scoped to just the orgs linked to CRM
    deals, and batched (no N+1). A prospect that's never been onboarded (no
    existing_org_id) has no org-level facts and is simply absent from the
    result."""
    # Deferred import: onboarding_wizard imports auth.modules which pulls in a
    # chain that would be circular at module load; club_admin does the same
    # deferred import for the same reason.
    from app.auth.modules import org_entitled_modules
    from app.routers.onboarding_wizard import _applicable_groups

    org_to_club = {c.existing_org_id: cid for cid, c in club_by_id.items() if c.existing_org_id}
    if not org_to_club:
        return {}
    org_ids = list(org_to_club.keys())

    orgs = (await session.execute(
        select(Organisation)
        .options(selectinload(Organisation.module_subscriptions))
        .where(Organisation.id.in_(org_ids))
    )).scalars().all()

    seasons_by_org = {row[0]: row[1] for row in (await session.execute(
        select(Season.organisation_id, func.count(Season.id))
        .where(Season.organisation_id.in_(org_ids))
        .group_by(Season.organisation_id)
    )).all()}
    players_by_org = {row[0]: row[1] for row in (await session.execute(
        select(Player.organisation_id, func.count(Player.id))
        .where(Player.organisation_id.in_(org_ids))
        .group_by(Player.organisation_id)
    )).all()}
    grades_by_org = {row[0]: row[1] for row in (await session.execute(
        select(Season.organisation_id, func.count(Grade.id))
        .select_from(Grade)
        .join(Season, Season.id == Grade.season_id)
        .where(Season.organisation_id.in_(org_ids))
        .group_by(Season.organisation_id)
    )).all()}
    wizard_by_org = {s.organisation_id: s for s in (await session.execute(
        select(OnboardingWizardState).where(OnboardingWizardState.organisation_id.in_(org_ids))
    )).scalars().all()}
    # "Active since" = when the club first held any module (trial or paid).
    # started_at has a server default so it's always set; coalesce the trial
    # start under it in case a trial row predates its own started_at.
    active_since_by_org = {row[0]: row[1] for row in (await session.execute(
        select(OrgModuleSubscription.organisation_id,
              func.min(func.coalesce(OrgModuleSubscription.trial_started_at,
                                     OrgModuleSubscription.started_at)))
        .where(OrgModuleSubscription.organisation_id.in_(org_ids))
        .group_by(OrgModuleSubscription.organisation_id)
    )).all()}

    out: dict = {}
    for o in orgs:
        cid = org_to_club.get(o.id)
        if cid is None:
            continue
        entitled = org_entitled_modules(o)
        keys = [s["key"] for g in _applicable_groups(entitled) for s in g["steps"]]
        wiz = wizard_by_org.get(o.id)
        completed = set((wiz.completed_steps or []) if wiz else [])
        active_since = active_since_by_org.get(o.id)
        out[cid] = {
            "seasons_count": seasons_by_org.get(o.id, 0),
            "grades_count": grades_by_org.get(o.id, 0),
            "players_count": players_by_org.get(o.id, 0),
            "setup_done": sum(1 for k in keys if k in completed),
            "setup_total": len(keys),
            "active_since": active_since.isoformat() if active_since else None,
        }
    return out


# The internal BetterCricket staff a platform deal or event can be owned by:
# super admins AND sales reps. A rep is not a separate entity — they are a
# User whose one ClubMembership carries role 'sales' (see routers/
# sales_workspace.py) — and `crm_deals.owner_user_id` is exactly the column
# the Sales Workspace assigns them with, so a rep-owned deal was always in
# the pipeline while the owner picker listed super admins alone and could
# never name, let alone filter to, whoever actually owns it.
OWNER_ROLES = ("super_admin", "sales")


def _owner_label_key(user: User) -> str:
    """The name a reader actually sees, normalised. Grouping key for the
    fold below."""
    return " ".join(((user.display_name or user.username or "").strip().lower()).split())


def _owner_primary_rank(user: User) -> tuple:
    """Highest wins: an account that can log in beats one that never could,
    then most-recently used, then oldest. This picks the id an assignment
    writes, so ownership settles on the account the person actually uses."""
    return (
        1 if user.password_hash else 0,
        user.last_login_at.timestamp() if user.last_login_at else 0.0,
        -(user.created_at.timestamp() if user.created_at else 0.0),
    )


async def list_platform_owners(session: AsyncSession, roles=OWNER_ROLES) -> list[dict]:
    """The staff pool a platform deal's owner_user_id is picked from (not a
    club's own users) — super admins and sales reps by default, ONE entry
    per person. ``roles`` narrows the pool (e.g. sales_workspace's /staff
    endpoint passes ("super_admin",) for its staff-only handoff picker) —
    the fold below is what every such caller actually needs, not just the
    unrestricted platform-wide list.

    A person can hold more than one account: `users.email` is deliberately
    not unique (migration 145) and nothing stops a second super-admin
    account being created for someone who already has one. A single account
    can also hold more than one ClubMembership row (each JOIN match is a
    separate row from this query), which duplicates a person the exact same
    way. Every picker renders the display name alone, so either shape reads
    as a duplicate AND makes the filter a coin toss — picking one returns
    only the deals that happened to land on that account. Accounts (and
    membership rows) sharing a display label are therefore folded into ONE
    entry carrying every account id (`ids`), which is what the filter
    matches on, so no deal can hide behind the account that was not picked.
    Two genuinely different people under one display name would fold
    together too: they are already indistinguishable to a reader, and the
    fix for that is distinct display names, not a second identical row in
    the list."""
    rows = (await session.execute(
        select(User, ClubMembership.role)
        .join(ClubMembership, ClubMembership.user_id == User.id)
        .where(ClubMembership.role.in_(roles))
        .order_by(User.display_name, User.username)
    )).all()

    grouped: dict[str, dict] = {}
    for user, role in rows:
        # An account with no name at all falls back to its own id, so it can
        # never be folded into someone else's entry.
        key = _owner_label_key(user) or str(user.id)
        g = grouped.setdefault(key, {"users": [], "roles": set()})
        g["users"].append(user)
        g["roles"].add(role)

    out = []
    for g in grouped.values():
        primary = max(g["users"], key=_owner_primary_rank)
        # Super admin wins the label if one person somehow holds both.
        is_rep = "super_admin" not in g["roles"]
        out.append({
            "id": str(primary.id),
            "ids": [str(u.id) for u in g["users"]],
            "name": primary.display_name or primary.username,
            "email": primary.email,
            "role": "sales" if is_rep else "super_admin",
            "is_sales_rep": is_rep,
        })
    # Super admins first, each half alphabetical — the two groups are drawn
    # under their own headings in the picker.
    out.sort(key=lambda o: (o["is_sales_rep"], (o["name"] or "").lower()))
    return out


async def get_person(session: AsyncSession, person_id) -> Optional[CrmPerson]:
    """A single Person with ``roles`` eager-loaded — the safe way to fetch one
    for ``_person_dict()``. Plain ``session.get(CrmPerson, id)``/an unadorned
    ``select(CrmPerson)`` leaves ``roles`` unloaded; touching it from
    ``_person_dict`` in an async session then raises (MissingGreenlet), which
    FastAPI's default handler turns into a bare "Internal Server Error" with
    no JSON body — surfaced by the CRM's every deal/person read that reaches
    a person this way (list_deal_contacts below, and every router call site
    that used to load a person with a plain ``db.get``)."""
    return (await session.execute(
        select(CrmPerson).options(selectinload(CrmPerson.roles)).where(CrmPerson.id == person_id)
    )).scalars().first()


async def list_deal_contacts(session: AsyncSession, deal_id) -> list[dict]:
    rows = (await session.execute(
        select(CrmDealContact, CrmPerson).options(selectinload(CrmPerson.roles))
        .join(CrmPerson, CrmPerson.id == CrmDealContact.person_id)
        .where(CrmDealContact.deal_id == deal_id)
    )).all()
    out = []
    for link, person in rows:
        d = _person_dict(person)
        d["role_on_deal"] = link.role_on_deal
        out.append(d)
    return out


async def unlink_deal_contact(session: AsyncSession, deal_id, person_id) -> bool:
    existing = (await session.execute(
        select(CrmDealContact).where(CrmDealContact.deal_id == deal_id, CrmDealContact.person_id == person_id)
    )).scalars().first()
    if existing is None:
        return False
    await session.delete(existing)
    return True


# ─── Activities (timeline) ───────────────────────────────────────────────────

async def log_activity(session: AsyncSession, *, deal_id=None, person_id=None,
                       organisation_id=None, type: str = "note", body: Optional[str] = None,
                       created_by_user_id=None, meta: Optional[dict] = None,
                       outcome: Optional[str] = None, next_follow_up_at=None) -> CrmActivity:
    activity = CrmActivity(
        deal_id=deal_id, person_id=person_id, organisation_id=organisation_id,
        type=type if type in ACTIVITY_TYPES else "note", body=body,
        created_by_user_id=created_by_user_id, meta=meta,
        outcome=outcome, next_follow_up_at=next_follow_up_at,
    )
    session.add(activity)
    await session.flush()
    return activity


async def edit_note(session: AsyncSession, *, activity: CrmActivity,
                    body: Optional[str] = None, pinned: Optional[bool] = None) -> CrmActivity:
    """Rewrites a note's text and/or its pin state in place. A note is a rep's
    own free-text record and the only activity kind anything here lets anyone
    rewrite — a call/email/system entry is a log of something that actually
    happened, not an editable draft.

    Both fields are optional and only a field that is PASSED is touched, so
    the deal card's one-click pin toggle cannot blank the text and the Sales
    Workspace's edit form can still save both at once.

    ``meta.edited_at`` (ISO, alongside the existing ``pinned`` flag) is the
    only audit trail kept — a plain marker rather than a new column, matching
    how ``pinned`` itself already rides in this JSONB rather than a schema
    change. It is stamped ONLY when the body actually changes: pinning a note
    does not rewrite a word of it, and marking it "(edited)" for that would
    make the marker mean something it doesn't.

    Lives here rather than in the Sales Workspace for the same reason
    user_names_by_ids does — a note is a CRM record and the workspace is one
    editor of it, not its owner. ``services.sales_workspace.edit_note``
    delegates to it."""
    body_changed = body is not None and body != activity.body
    if body is not None:
        activity.body = body
    meta = {**(activity.meta or {})}
    if pinned is not None:
        meta["pinned"] = bool(pinned)
    if body_changed:
        meta["edited_at"] = datetime.now(timezone.utc).isoformat()
    # Reassigned rather than mutated: SQLAlchemy does not track an in-place
    # change to a JSONB dict.
    activity.meta = meta
    await session.flush()
    return activity


async def user_names_by_ids(session: AsyncSession, ids) -> dict:
    """user_id -> display name, batched. Every write on a deal — a call log, a
    note, an email send, an assign, an extend-trial — already stamps
    ``created_by_user_id`` on its activity row; this is the one place that id
    becomes a name a timeline can show, without a per-row lookup.

    Lives here rather than in the Sales Workspace because an activity's author
    is a CRM fact and the workspace is one reader of it, not its owner — the
    deal card's own timeline (routers/crm.py) names its rows through this same
    function, so the two screens can never disagree about who wrote a note.
    ``services.sales_workspace.user_names_by_ids`` delegates to it."""
    ids = {i for i in ids if i}
    if not ids:
        return {}
    rows = (await session.execute(select(User).where(User.id.in_(ids)))).scalars().all()
    return {u.id: (u.display_name or u.username) for u in rows}


async def list_activities(session: AsyncSession, *, deal_id=None, person_id=None,
                          limit: int = 200) -> list[CrmActivity]:
    stmt = select(CrmActivity).order_by(CrmActivity.occurred_at.desc()).limit(limit)
    if deal_id is not None:
        stmt = stmt.where(CrmActivity.deal_id == deal_id)
    if person_id is not None:
        stmt = stmt.where(CrmActivity.person_id == person_id)
    return (await session.execute(stmt)).scalars().all()


# ─── Calendar events (scheduled, richer than an activity note) ───────────────

EVENT_TYPES = ("call", "demo", "meeting", "review_deal", "follow_up", "other")
ALERT_CODES = ("at_time", "5m", "10m", "15m", "30m", "1h", "2h", "1d", "2d", "1w")

# Minutes-before-start each alert code represents (for computing the alert time
# on read; "at_time" is 0). Kept here alongside the codes so the API can return
# a concrete alert_at without the frontend re-deriving it.
_ALERT_MINUTES = {
    "at_time": 0, "5m": 5, "10m": 10, "15m": 15, "30m": 30,
    "1h": 60, "2h": 120, "1d": 1440, "2d": 2880, "1w": 10080,
}


def _clean_event_type(value: Optional[str]) -> str:
    return value if value in EVENT_TYPES else "meeting"


def _clean_alert(value: Optional[str]) -> Optional[str]:
    return value if value in ALERT_CODES else None


def _alert_at(starts_at, code: Optional[str]):
    """The datetime an alert fires — starts_at minus the code's offset."""
    if not starts_at or code not in _ALERT_MINUTES:
        return None
    return starts_at - timedelta(minutes=_ALERT_MINUTES[code])


def _event_dict(event: CrmEvent, *, club=None, owner=None, contact=None, deal=None) -> dict:
    """Serialize an event. The optional related objects (already-loaded to
    avoid N+1) enrich it with display names; each is looked up by the caller."""
    return {
        "id": str(event.id),
        "deal_id": str(event.deal_id) if event.deal_id else None,
        "deal_title": deal.title if deal is not None else None,
        "marketing_club_id": str(event.marketing_club_id) if event.marketing_club_id else None,
        "marketing_club_name": club.name if club is not None else None,
        "contact_person_id": str(event.contact_person_id) if event.contact_person_id else None,
        "contact_name": contact.full_name if contact is not None else None,
        "owner_user_id": str(event.owner_user_id) if event.owner_user_id else None,
        "owner_name": (owner.display_name or owner.username) if owner is not None else None,
        "event_type": event.event_type,
        "title": event.title,
        "location": event.location,
        "body": event.body,
        "starts_at": event.starts_at.isoformat() if event.starts_at else None,
        "first_alert": event.first_alert,
        "second_alert": event.second_alert,
        "first_alert_at": _iso(_alert_at(event.starts_at, event.first_alert)),
        "second_alert_at": _iso(_alert_at(event.starts_at, event.second_alert)),
        "created_by_user_id": str(event.created_by_user_id) if event.created_by_user_id else None,
        "created_at": _iso(event.created_at),
        "updated_at": _iso(event.updated_at),
    }


def _iso(dt):
    return dt.isoformat() if dt else None


async def create_event(session: AsyncSession, *, deal_id=None, marketing_club_id=None,
                       contact_person_id=None, owner_user_id=None, event_type="meeting",
                       title=None, location=None, body=None, starts_at=None,
                       first_alert=None, second_alert=None, created_by_user_id=None) -> CrmEvent:
    event = CrmEvent(
        deal_id=deal_id, marketing_club_id=marketing_club_id, contact_person_id=contact_person_id,
        owner_user_id=owner_user_id, event_type=_clean_event_type(event_type),
        title=(title or None), location=(location or None), body=(body or None),
        starts_at=starts_at, first_alert=_clean_alert(first_alert), second_alert=_clean_alert(second_alert),
        created_by_user_id=created_by_user_id,
    )
    session.add(event)
    await session.flush()
    return event


async def get_event(session: AsyncSession, event_id) -> Optional[CrmEvent]:
    return (await session.execute(
        select(CrmEvent).where(CrmEvent.id == event_id))).scalars().first()


async def serialize_event(session: AsyncSession, event: CrmEvent) -> dict:
    """One event with its display names resolved (club/owner/contact/deal) —
    the single-event equivalent of what list_events does in batch."""
    club = await session.get(MarketingClub, event.marketing_club_id) if event.marketing_club_id else None
    owner = await session.get(User, event.owner_user_id) if event.owner_user_id else None
    contact = await session.get(CrmPerson, event.contact_person_id) if event.contact_person_id else None
    deal = await session.get(CrmDeal, event.deal_id) if event.deal_id else None
    return _event_dict(event, club=club, owner=owner, contact=contact, deal=deal)


async def update_event(session: AsyncSession, event: CrmEvent, **fields) -> CrmEvent:
    if "event_type" in fields:
        event.event_type = _clean_event_type(fields["event_type"])
    if "first_alert" in fields:
        event.first_alert = _clean_alert(fields["first_alert"])
    if "second_alert" in fields:
        event.second_alert = _clean_alert(fields["second_alert"])
    for f in ("marketing_club_id", "contact_person_id", "owner_user_id",
              "title", "location", "body", "starts_at"):
        if f in fields:
            setattr(event, f, fields[f] or None if f in ("title", "location", "body") else fields[f])
    event.updated_at = func.now()
    await session.flush()
    return event


async def delete_event(session: AsyncSession, event: CrmEvent) -> None:
    await session.delete(event)
    await session.flush()


async def list_events(session: AsyncSession, *, deal_id=None, marketing_club_id=None,
                      owner_user_id=None, created_by_user_id=None, date_from=None, date_to=None,
                      q=None, limit: int = 1000) -> list[dict]:
    """Events with their display names resolved in-batch (club / owner / contact
    / deal), newest-first is wrong for a calendar so this returns them sorted by
    ``starts_at`` ascending. All filters are optional and combine (AND)."""
    stmt = select(CrmEvent)
    if deal_id is not None:
        stmt = stmt.where(CrmEvent.deal_id == deal_id)
    if marketing_club_id is not None:
        stmt = stmt.where(CrmEvent.marketing_club_id == marketing_club_id)
    if owner_user_id is not None:
        stmt = stmt.where(CrmEvent.owner_user_id == owner_user_id)
    if created_by_user_id is not None:
        stmt = stmt.where(CrmEvent.created_by_user_id == created_by_user_id)
    if date_from is not None:
        stmt = stmt.where(CrmEvent.starts_at >= date_from)
    if date_to is not None:
        stmt = stmt.where(CrmEvent.starts_at <= date_to)
    stmt = stmt.order_by(CrmEvent.starts_at.asc()).limit(limit)
    events = (await session.execute(stmt)).scalars().all()

    club_ids = {e.marketing_club_id for e in events if e.marketing_club_id}
    owner_ids = {e.owner_user_id for e in events if e.owner_user_id}
    contact_ids = {e.contact_person_id for e in events if e.contact_person_id}
    deal_ids = {e.deal_id for e in events if e.deal_id}
    clubs = {c.id: c for c in ((await session.execute(
        select(MarketingClub).where(MarketingClub.id.in_(club_ids)))).scalars().all() if club_ids else [])}
    owners = {u.id: u for u in ((await session.execute(
        select(User).where(User.id.in_(owner_ids)))).scalars().all() if owner_ids else [])}
    contacts = {p.id: p for p in ((await session.execute(
        select(CrmPerson).where(CrmPerson.id.in_(contact_ids)))).scalars().all() if contact_ids else [])}
    deals = {d.id: d for d in ((await session.execute(
        select(CrmDeal).where(CrmDeal.id.in_(deal_ids)))).scalars().all() if deal_ids else [])}

    out = []
    needle = (q or "").strip().lower()
    for e in events:
        club = clubs.get(e.marketing_club_id)
        deal = deals.get(e.deal_id)
        row = _event_dict(e, club=club, owner=owners.get(e.owner_user_id),
                          contact=contacts.get(e.contact_person_id), deal=deal)
        if needle:
            hay = " ".join(filter(None, [
                row.get("title"), row.get("marketing_club_name"), row.get("deal_title"),
                row.get("contact_name"), row.get("body"),
            ])).lower()
            if needle not in hay:
                continue
        out.append(row)
    return out


async def next_events_by_deal(session: AsyncSession, deal_ids, *, now=None) -> dict:
    """Map deal_id -> its soonest upcoming (or, if none upcoming, most recent
    past) event, as a lean dict for the Kanban card summary. One query. Each
    summary carries ``is_past`` and ``stale`` (past AND older than the
    super-admin-set event-stale window) so the board can grey out an
    old, been-and-gone event — while a soonest upcoming event always wins over
    any past one, so adding a future event stops the past one showing at all."""
    ids = [d for d in deal_ids if d]
    if not ids:
        return {}
    now = now or datetime.now(timezone.utc)
    from app.services import platform_settings as ps
    stale_before = now - timedelta(hours=await ps.get_crm_event_stale_hours(session))
    show_past = await ps.get_crm_show_past_events(session)
    rows = (await session.execute(
        select(CrmEvent).where(CrmEvent.deal_id.in_(ids)).order_by(CrmEvent.starts_at.asc())
    )).scalars().all()
    upcoming, past = {}, {}
    for e in rows:
        summary = {
            "id": str(e.id), "event_type": e.event_type, "title": e.title,
            "starts_at": _iso(e.starts_at),
            "is_past": bool(e.starts_at and e.starts_at < now),
            "stale": bool(e.starts_at and e.starts_at < stale_before),
        }
        if e.starts_at and e.starts_at >= now:
            upcoming.setdefault(e.deal_id, summary)  # first (soonest) upcoming wins
        else:
            past[e.deal_id] = summary  # keep overwriting → last (most recent) past wins
    out = {}
    for did in ids:
        # A soonest upcoming event always wins; a past event only shows when
        # "Show past events" is on (then greyed once older than the stale window).
        out[did] = upcoming.get(did) or (past.get(did) if show_past else None)
    return out


# ─── Auto-creation: platform deals from existing engagement/trial signals ───
# Mirrors engagement.py's own trigger points (a direct enquiry, a trial
# request/start) so the local pipeline stays in step with the same signals
# that used to ONLY push into the retired external CRM — see the call sites in
# routers/public_contact.py and services/club_directory.py::set_sales_state.

async def _last_attributed_deal_for_club(session: AsyncSession, pipeline_id, club_id) -> Optional[CrmDeal]:
    """The club's most recently attributed deal, if it has ever had one — the
    rep repeat business is carried to. Archived deals count: archiving hides a
    deal from the board, it does not unmake the work that earned the club."""
    return (await session.execute(
        select(CrmDeal).where(
            CrmDeal.pipeline_id == pipeline_id,
            CrmDeal.marketing_club_id == club_id,
            CrmDeal.commission_rep_user_id.isnot(None),
        ).order_by(CrmDeal.commission_attributed_at.desc().nullslast(),
                   CrmDeal.created_at.desc())
    )).scalars().first()


async def sync_platform_deal_for_club(session: AsyncSession, club: MarketingClub, *,
                                      stage_key: str, source: str,
                                      module_keys=None, person_id=None,
                                      advance_only: bool = True,
                                      exact_value: bool = False) -> CrmDeal:
    """Get-or-create the ONE open platform deal for a prospect club, advancing
    it towards ``stage_key``. ``advance_only`` (the default) never moves a
    deal BACKWARD — a fresh low-signal enquiry can't demote a deal that's
    already in Proposal. Value is priced from ``module_keys`` via the same
    ``billing_pricing.price_for()`` the Account page / Stripe Checkout use, so
    the pipeline's dollar figure is never a second, drifting estimate.

    A deal with ``stage_auto_locked`` set (a super admin has deliberately
    moved its stage by hand) is never auto-advanced — module_keys/value_cents
    still merge in, only the stage move is skipped.

    ``exact_value`` REPLACES the deal's modules and value with ``module_keys``
    rather than merging them in, and is what a real payment uses: the ordinary
    merge is right for a forecast built up out of successive signals, and
    wrong the moment money changes hands, where the answer is simply what was
    bought. Without it a club forecast at the full bundle and buying Stats
    alone would be recorded as a win at the forecast figure, and an add-on
    would be recorded at the club's whole holding rather than the modules just
    paid for — either way overstating the commission owed on it."""
    pipeline = await ensure_platform_pipeline(session)
    stage_by_key = {s.key: s for s in pipeline.stages}
    target_stage = stage_by_key.get(stage_key)
    if target_stage is None:
        raise ValueError(f"Unknown platform pipeline stage key: {stage_key}")

    existing = (await session.execute(
        select(CrmDeal).where(
            CrmDeal.pipeline_id == pipeline.id,
            CrmDeal.marketing_club_id == club.id,
            CrmDeal.status == "open",
            CrmDeal.archived_at.is_(None),
        ).order_by(CrmDeal.created_at.desc())
    )).scalars().first()

    keys = sorted(set(module_keys or []))
    value_cents = int(round(price_for(keys)["total"] * 100)) if keys else 0

    if existing is None:
        # A WIN has to be for something. With no modules resolved there is
        # nothing to record — the club bought nothing we can name and the
        # price is 0 — so minting a deal here would file a $0 "win" against
        # the club and, because every later firing finds no OPEN deal either,
        # another one each time. Reported live as three deals for one club,
        # two of them empty. The club's own most recent deal is handed back
        # instead, so callers still get a real deal to work with.
        if target_stage.is_won and not keys:
            recent = (await session.execute(
                select(CrmDeal).where(
                    CrmDeal.pipeline_id == pipeline.id,
                    CrmDeal.marketing_club_id == club.id,
                    CrmDeal.archived_at.is_(None),
                ).order_by(CrmDeal.created_at.desc())
            )).scalars().first()
            if recent is not None:
                return recent
        # Repeat business: the club's own earlier deal is closed, so this is a
        # brand-new one — and on an upsell it is created straight into Won by
        # the payment itself, with nobody having had the chance to earn it.
        # The rep who earned the club keeps it, which is what stops an upsell
        # to a club they brought in paying them nothing.
        prior = await _last_attributed_deal_for_club(session, pipeline.id, club.id)
        deal = await create_deal(
            session, scope=SCOPE_PLATFORM, marketing_club_id=club.id,
            pipeline_id=pipeline.id, stage_id=target_stage.id, title=club.name,
            value_cents=value_cents, module_keys=keys, source=source,
            commission_rep_user_id=prior.commission_rep_user_id if prior else None,
            commission_attributed_at=prior.commission_attributed_at if prior else None,
            commission_attributed_via=prior.commission_attributed_via if prior else None,
        )
    else:
        deal = existing
        current_stage = stage_by_key.get(
            next((s.key for s in pipeline.stages if s.id == deal.stage_id), None))
        should_move = (not deal.stage_auto_locked and
                      (not advance_only or current_stage is None
                       or target_stage.position > current_stage.position))
        if exact_value:
            # Set before the stage move, so the rate stamped at the win is
            # captured against the value that was actually paid.
            deal.module_keys = keys
            deal.value_cents = value_cents
        if should_move:
            await move_stage(session, deal, target_stage)
        if not exact_value:
            # A platform deal's value IS the price of its modules — recomputed
            # from the merged set, never ratcheted. This used to keep whichever
            # figure was highest, which meant a deal once valued at the full
            # bundle held that price after its modules were narrowed: reported
            # live as a deal reading "Stats" next to $998, the all-six price.
            # Value and modules are one fact and must not be able to drift.
            merged = sorted(set(deal.module_keys or []) | set(keys))
            deal.module_keys = merged
            if merged:
                deal.value_cents = value_from_modules(merged)
        deal.updated_at = func.now()

    if person_id:
        # On a brand-new deal, the first known contact is naturally its point
        # of contact (so the pipeline card shows a name/email, not just the
        # deal's Contacts list). On an existing deal, only link — never demote
        # a point of contact a super admin may have set by hand.
        if existing is None:
            await set_point_of_contact(session, deal.id, person_id)
        else:
            await link_deal_contact(session, deal.id, person_id)
    return deal


async def maybe_promote_by_engagement_score(session: AsyncSession, club: MarketingClub) -> Optional[CrmDeal]:
    """Promote a club's existing open platform deal per the super-admin-
    configured 'engagement_score' automation rules (services/crm_rules.py) —
    the threshold and target stage are no longer hardcoded. Never creates a
    deal from nothing (a score alone, with no deal on the board yet, isn't
    itself a reason to start one); never moves a deal backward (advance-only,
    via sync_platform_deal_for_club) or one with ``stage_auto_locked`` set.
    Caller is responsible for having already computed/cached
    ``club.engagement_score`` this call — this function does no scoring
    itself. A no-op (returns None) if every 'engagement_score' rule is
    disabled, or none is satisfied by the current score."""
    from app.services import crm_rules
    score = club.engagement_score
    if score is None:
        return None
    pipeline = await ensure_platform_pipeline(session)
    deal = (await session.execute(
        select(CrmDeal).where(
            CrmDeal.pipeline_id == pipeline.id,
            CrmDeal.marketing_club_id == club.id,
            CrmDeal.status == "open",
            CrmDeal.archived_at.is_(None),
        ).order_by(CrmDeal.created_at.desc())
    )).scalars().first()
    if deal is None or deal.stage_auto_locked:
        return None
    match = await crm_rules.resolve(session, pipeline, "engagement_score", score=score)
    if match is None:
        return None
    stage_by_key = {s.key: s for s in pipeline.stages}
    target_stage = stage_by_key[match["stage_key"]]
    current_stage = stage_by_key.get(next((s.key for s in pipeline.stages if s.id == deal.stage_id), None))
    should_move = (match["force"] or current_stage is None or target_stage.position > current_stage.position)
    if not should_move or target_stage.id == deal.stage_id:
        return None
    await move_stage(session, deal, target_stage)
    await log_activity(
        session, deal_id=deal.id, type="system",
        body=f"Auto-promoted to {target_stage.name}: engagement score {score} (rule: engagement_score)")
    return deal


# The default valuation for a club that enters the pipeline: BetterStats (Core)
# at $399 — every prospect is at least a Stats prospect. price_for(["core"]) is
# 399; kept as a constant so it's obvious and cheap.
_DEFAULT_DEAL_MODULES = ["core"]
_DEFAULT_DEAL_VALUE_CENTS = 39900

# The ONE deal source that pipeline-membership never auto-removes or auto-revalues:
# "manual" is create_deal's default, i.e. a deal a super admin added by hand. Every
# OTHER source is system-created — an engagement auto-add ("engagement"), a legacy
# Twenty bulk import ("twenty_import"), an enquiry/trial signal ("auto_enquiry",
# "auto_trial", "self_serve_trial") — and so IS managed by the sweep below: a 0-score
# one parked at Target is archived out, and a $0 one is topped up to the Stats default.
# Using "not manual" (rather than an explicit allow-list) means any future/legacy auto
# source is handled too, while a hand-added deal is always left alone.
_PROTECTED_DEAL_SOURCE = "manual"


async def sync_pipeline_membership(session: AsyncSession, club: MarketingClub,
                                   params: Optional[dict] = None) -> Optional[CrmDeal]:
    """Keep a club's presence on the pipeline in step with its engagement score:

      - score at or above PIPELINE_ADD_MIN and NOT on the board -> create a
        Target deal, valued at the Stats/$399 default. (Never re-adds a club
        that already has any non-archived deal, so a won/lost or already-worked
        club can't be dragged back on.)
      - score below PIPELINE_REMOVE_BELOW and it's an AUTO-added deal still
        sitting at Target -> archive it (out of the pipeline). It re-enters
        automatically if it re-engages, because an archived deal doesn't count
        as "already has a deal" above.

    Both thresholds are Super Admin parameters (services/engagement_params.py),
    defaulting to 1 — which is byte-for-byte the "> 0 to add, == 0 to remove"
    this used to hardcode. They are TWO numbers rather than one deliberately.
    At zero the boundary is naturally sticky, because a zero score means no
    attributed activity at all. Anywhere mid-range it is not, and a club
    drifting across it does not merely flap a log line: re-entry creates a NEW
    deal row, since the "already has a deal" guard excludes archived deals. The
    gap between the two is the deadband that prevents that, so keep remove at or
    below add.

    Deliberately NEVER touched (so manual work is safe): a deal whose
    ``source`` is ``manual`` (a super admin added it by hand — every other
    source, including a legacy ``twenty_import`` bulk import, is system-created
    and IS managed here), one that is ``stage_auto_locked`` (hand-moved), or one
    that has advanced past Target (Contacted / Engaged / Trial / Won / Lost). A
    $0 auto Target deal is also topped up to the Stats/$399 default here. Caller
    commits."""
    from app.services import engagement_params
    if params is None:
        params = await engagement_params.get_params(session)
    add_min = params["PIPELINE_ADD_MIN"]
    remove_below = min(params["PIPELINE_REMOVE_BELOW"], add_min)
    score = club.engagement_score or 0
    pipeline = await ensure_platform_pipeline(session)
    target = next((s for s in pipeline.stages if s.key == "target"), None)
    open_deal = (await session.execute(
        select(CrmDeal).where(
            CrmDeal.pipeline_id == pipeline.id,
            CrmDeal.marketing_club_id == club.id,
            CrmDeal.status == "open",
            CrmDeal.archived_at.is_(None),
        ).order_by(CrmDeal.created_at.desc())
    )).scalars().first()

    if score >= add_min:
        any_deal = (await session.execute(
            select(CrmDeal.id).where(
                CrmDeal.pipeline_id == pipeline.id,
                CrmDeal.marketing_club_id == club.id,
                CrmDeal.archived_at.is_(None),
            ).limit(1)
        )).scalar_one_or_none()
        if any_deal is None:
            deal = await sync_platform_deal_for_club(
                session, club, stage_key="target", source="engagement",
                module_keys=_DEFAULT_DEAL_MODULES)
            # Seed the deal's contact from the club's best-known contact, if any.
            await ensure_deal_contact(session, deal)
            await log_activity(
                session, deal_id=deal.id, type="system",
                body=f"Auto-added to pipeline (Target): engagement score {score}"
                     + (f" (threshold {add_min})" if add_min > 1 else ""))
            return deal
        # Existing auto Target deal with no value -> top up to the Stats default.
        if (open_deal is not None and open_deal.source != _PROTECTED_DEAL_SOURCE
                and (open_deal.value_cents or 0) < _DEFAULT_DEAL_VALUE_CENTS
                and target is not None and open_deal.stage_id == target.id
                and not open_deal.stage_auto_locked):
            open_deal.module_keys = sorted(set(open_deal.module_keys or []) | {"core"})
            open_deal.value_cents = _DEFAULT_DEAL_VALUE_CENTS
            open_deal.updated_at = func.now()
        return open_deal

    # Below the remove threshold: archive an AUTO-added deal (any source but
    # hand-added "manual", e.g. a legacy "twenty_import") still parked at Target.
    # A club scoring between the two thresholds is left exactly as it is.
    if score >= remove_below:
        return None
    if (open_deal is not None and open_deal.source != _PROTECTED_DEAL_SOURCE
            and not open_deal.stage_auto_locked
            and target is not None and open_deal.stage_id == target.id):
        open_deal.archived_at = func.now()
        await log_activity(
            session, deal_id=open_deal.id, type="system",
            body=(f"Auto-removed from pipeline: engagement score {score} is below "
                  f"the {remove_below} needed to stay on the board."))
        return None
    return None


async def sync_engagement_promotion(session: AsyncSession, club: MarketingClub,
                                    org: Optional[Organisation] = None,
                                    web_stats: Optional[dict] = None,
                                    email_stats: Optional[dict] = None,
                                    fast_web: bool = False,
                                    params: Optional[dict] = None,
                                    keep_prev: bool = False) -> Optional[CrmDeal]:
    """Recompute one club's engagement score, ensure it's on the pipeline once
    the score is above zero, and immediately check the score-based
    Target/Contacted -> Engaged promotion, right now, in the caller's own
    session. ``engagement._engagement`` is a pure local read/compute over our own
    tables (usage_events/email_events/etc), with no external call in it at all.
    A single-club recompute is a handful of indexed
    queries, cheap enough to run inline wherever a real signal event already has
    a session+club in hand (an enquiry, a trial request/grant, a subscription
    change) rather than waiting for a scheduled sweep. Caller commits."""
    from app.services import engagement_params
    from app.services.engagement import _engagement
    if params is None:
        params = await engagement_params.get_params(session)
    await _engagement(session, club, org, web_stats=web_stats,
                      email_stats=email_stats, fast_web=fast_web, params=params,
                      keep_prev=keep_prev)
    membership = await sync_pipeline_membership(session, club, params)
    promoted = await maybe_promote_by_engagement_score(session, club)
    return promoted or membership


async def recalc_all_engagement(session: AsyncSession, *, name: Optional[str] = None,
                                dry_run: bool = False, keep_prev: bool = False,
                                params: Optional[dict] = None,
                                on_club=None, progress: Optional[dict] = None,
                                commit_every: int = 100) -> dict:
    """Rescore EVERY club and re-run the pipeline promotion, in one pass.

    The platform-wide sweep behind both the nightly job and the Club Directory's
    own Refresh button, and the operator script
    (``app.scripts.recalc_engagement``) runs the same loop with an ``on_club``
    callback for its histograms — so there is one definition of "rescore the
    whole directory" rather than a copy per caller.

    **No external CRM anywhere.** ``_engagement`` is a local read/compute over
    our own tables and caches its result onto the club row, which is what the
    Club Directory, BetterComms Lists/Segments and the CRM board all read. The
    old nightly job pushed to Twenty and returned immediately when Twenty was
    not configured, only ever touching clubs already exported to it — so once
    Twenty was retired the platform-wide refresh had stopped entirely and every
    cached score was frozen wherever it last happened to be touched.

    The two batch stat passes are what make this affordable: resolving web and
    email activity per club re-reads every event for every club (O(events x
    clubs), which took ~14 hours), so both are precomputed for the whole table
    in one pass and injected. 6k clubs then run in minutes.

    One bad club never aborts the sweep — it rolls back, is counted, and the
    loop carries on. Opens no session and commits its own batches (or rolls
    them back under ``dry_run``); the caller owns the session."""
    from app.services import engagement_params
    from app.services.engagement import batch_email_stats, batch_web_stats
    if params is None:
        params = await engagement_params.get_params(session)

    idq = select(MarketingClub.id, MarketingClub.name).order_by(MarketingClub.id)
    if name:
        idq = idq.where(func.lower(MarketingClub.name).like(f"%{name.lower()}%"))
    rows = (await session.execute(idq)).all()
    total = len(rows)
    if progress is not None:
        progress.update({"total": total, "processed": 0, "promoted": 0, "errors": 0})

    web_map = await batch_web_stats(session, params)
    email_map = await batch_email_stats(session, params)

    processed = promoted = errors = batch = 0
    for cid, cname in rows:
        try:
            club = await session.get(MarketingClub, cid)
            if club is None:
                continue
            org = (await session.get(
                Organisation, club.existing_org_id,
                options=[selectinload(Organisation.module_subscriptions)])
                if club.existing_org_id else None)
            deal = await sync_engagement_promotion(
                session, club, org, web_stats=web_map, email_stats=email_map,
                params=params, keep_prev=keep_prev)
            if deal is not None:
                promoted += 1
            if on_club is not None:
                on_club(club, deal)
            processed += 1
            batch += 1
            if batch >= commit_every:
                await (session.rollback() if dry_run else session.commit())
                batch = 0
                if progress is not None:
                    progress.update({"processed": processed, "promoted": promoted,
                                     "errors": errors})
        except Exception:  # noqa: BLE001 — one bad club must not abort the sweep
            errors += 1
            await session.rollback()   # reset the session BEFORE any logging
            batch = 0
            logger.exception("recalc_all_engagement failed for club id=%s name=%r",
                             cid, cname)
    await (session.rollback() if dry_run else session.commit())
    out = {"total": total, "processed": processed, "promoted": promoted,
           "errors": errors, "dry_run": dry_run}
    if progress is not None:
        progress.update(out)
    logger.info("recalc_all_engagement: %s", out)
    return out


async def reset_auto_promoted_engaged(session: AsyncSession) -> int:
    """One-off cleanup: move deals the retired ``engagement_score`` rule
    auto-promoted to Engaged back to Target. Engaged now means a real two-way
    conversation, so a score-driven promotion doesn't belong there.

    Targets ONLY score-rule promotions — a deal with a CrmActivity carrying the
    '(rule: engagement_score)' signature — and only open, non-archived,
    non-``stage_auto_locked`` deals still sitting at Engaged. A hand-moved
    Engaged deal (locked) or one moved there by a contact-form enquiry (no such
    activity) is left alone. Returns how many were moved. Caller commits."""
    pipeline = await ensure_platform_pipeline(session)
    stage_by_key = {s.key: s for s in pipeline.stages}
    engaged, target = stage_by_key.get("engaged"), stage_by_key.get("target")
    if engaged is None or target is None:
        return 0
    deals = (await session.execute(
        select(CrmDeal).where(
            CrmDeal.pipeline_id == pipeline.id,
            CrmDeal.stage_id == engaged.id,
            CrmDeal.status == "open",
            CrmDeal.archived_at.is_(None),
            CrmDeal.stage_auto_locked.is_(False),
            CrmDeal.id.in_(
                select(CrmActivity.deal_id).where(
                    CrmActivity.body.ilike("%(rule: engagement_score)%"))
            ),
        )
    )).scalars().all()
    for deal in deals:
        await move_stage(session, deal, target)
        await log_activity(
            session, deal_id=deal.id, type="system",
            body="Reset to Target: the engagement-score auto-promotion rule was retired "
                 "(Engaged is now for real conversations only).")
    return len(deals)


# Per-club debounce for the live recompute below: {club_id_str -> monotonic ts of
# last recompute}. In-process (single-uvicorn deploy, same as the rate limiter),
# bounded by club count, never persisted — a lost entry just means one extra
# recompute after a restart. The FIRST signal after quiet always fires (no entry
# yet), so a genuinely new bit of activity is still scored effectively instantly.
_LAST_SCORE_RECOMPUTE: dict = {}
_SCORE_RECOMPUTE_DEBOUNCE_S = 20.0


async def check_web_signal_promotion(*, org_id=None, utm_id=None, utm_source=None,
                                     path=None, email=None, user_id=None,
                                     event_id=None) -> dict:
    """Fully event-driven — fired directly from the write path of a web
    page-view/API event (usage_tracker.record_event) or an email open/click
    (ses_events), in place of any periodic sweep. No polling anywhere: this
    IS the check, run at the moment the signal happens, so a club's cached
    engagement score is refreshed live on ANY activity that could change it.

    Cheap and safe to fire on a genuinely hot path:
      1. ``resolve_marketing_club_id`` — does this event's org/utm/path/email
         match a known club at all? Unrecognised traffic stops here.
      2. Stamp this event's row with its resolved club
         (``resolved_marketing_club_id``) so future recomputes read an indexed
         column instead of re-resolving the whole table.
      3. A per-club debounce (``_SCORE_RECOMPUTE_DEBOUNCE_S``) collapses a burst
         of activity into one recompute, so "recompute on every signal" can
         never become a recompute storm.
      4. The recompute itself uses ``fast_web=True`` — the indexed-column path,
         milliseconds not the ~6s table scan — which is what makes firing this
         per-event actually viable (the slow scan holding a row lock per event
         is what wedged the table before).

    The SCORE is always refreshed for a matched club (that's the point — any
    activity keeps it current); ``sync_pipeline_membership`` / promotion still
    apply their own stage gates, so a won/lost or already-advanced club is
    never dragged backward, only its cached number is kept live. Opens its own
    session; never raises — this must never affect the request it fired
    alongside."""
    if not (org_id or utm_id or utm_source or path or email):
        return {"skipped": "no signal"}
    from app.models.db import async_session_maker
    from app.services.club_directory import (resolve_marketing_club_id,
                                             resolve_prospect_club_id)
    try:
        async with async_session_maker() as session:
            club_id = await resolve_marketing_club_id(
                session, org_id=org_id, utm_id=utm_id, utm_source=utm_source,
                path=path, email=email, user_id=user_id)
            if club_id is None:
                return {"skipped": "no club match"}

            # Materialise this event's prospect attribution onto its own row, so
            # the fast_web recompute (and every future one) reads an indexed
            # column. Uses the utm/path resolution (== _RESOLVED_CID), which can
            # differ from the gate's club_id (that prefers org_id/email): a web
            # prospect visit resolves the same either way; an in-app/org event
            # stamps NULL here (its attribution is the org_id branch, not this
            # column) which is exactly right.
            stamped = False
            if event_id is not None and (utm_id or utm_source or path):
                stamp_cid = await resolve_prospect_club_id(
                    session, utm_id=utm_id, utm_source=utm_source, path=path)
                if stamp_cid is not None:
                    await session.execute(text(
                        "UPDATE usage_events SET resolved_marketing_club_id = CAST(:cid AS uuid) "
                        "WHERE id = :eid AND resolved_marketing_club_id IS NULL"
                    ), {"cid": stamp_cid, "eid": event_id})
                    stamped = True

            # Debounce: at most one recompute per club per window. First signal
            # after quiet fires immediately (no prior entry).
            now = time.monotonic()
            last = _LAST_SCORE_RECOMPUTE.get(club_id)
            if last is not None and (now - last) < _SCORE_RECOMPUTE_DEBOUNCE_S:
                if stamped:
                    await session.commit()  # keep the stamp even when debounced
                return {"skipped": "debounced"}
            _LAST_SCORE_RECOMPUTE[club_id] = now

            club = await session.get(MarketingClub, club_id)
            if club is None:
                return {"skipped": "no club row"}
            org = (await session.get(
                        Organisation, club.existing_org_id,
                        options=[selectinload(Organisation.module_subscriptions)])
                   if club.existing_org_id else None)
            deal = await sync_engagement_promotion(session, club, org, fast_web=True)
            await session.commit()
            return {"promoted": bool(deal)}
    except Exception:  # noqa: BLE001 - fired from a hot path, must never raise
        logger.exception("crm: web/email-signal promotion check failed")
        return {"error": "failed"}


async def sync_deal_for_enquiry(*, club_name: str, contact_name: str = "",
                                email: str = "", phone: Optional[str] = None,
                                org_id: Optional[str] = None) -> dict:
    """A
    direct 'onboard my club' enquiry (either the short CTA modal or the full
    Contact page) is the strongest buying signal a prospect can give, so it
    also ensures a platform deal exists (or advances an existing one).

    Per direct instruction, the enquiry COUNT decides the target stage: the
    first-ever Contact-Us submission from this club moves the deal straight
    to Contacted (a fresh deal is created there, never left sitting at
    Target); a second (or later) submission moves it on to Engaged. Reuses
    ``engagement._onboarding_signal`` — the same email/visitor/club-name
    matching the engagement-score formula already counts this signal by — so
    "how many times has this club contacted us" can never drift from what the
    score itself already believes. The row this call is counting was already
    committed by ``routers/public_contact.py`` before this background task
    fires, so the just-submitted enquiry is included in the count. Opens its
    own session; never raises.

    ``org_id`` is the CA organisation guid of the club the enquirer picked from
    the Contact form's club search, passed straight through so this and the
    onboarding signal resolve the same directory row."""
    from app.models.db import async_session_maker
    from app.services.engagement import _resolve_onboarding_club, _onboarding_signal
    try:
        async with async_session_maker() as session:
            club, contact = await _resolve_onboarding_club(
                session, club_name=club_name, contact_name=contact_name, email=email,
                phone=phone, org_id=org_id)
            if club is None:
                return {"skipped": "no club"}
            person = await resolve_person(
                session, marketing_club_id=club.id,
                full_name=contact_name or (contact.full_name if contact else "") or club_name,
                email=email, phone=phone)
            count, _last_at = await _onboarding_signal(session, club, club.utm_code)
            from app.services import crm_rules
            pipeline = await ensure_platform_pipeline(session)
            match = await crm_rules.resolve(session, pipeline, "enquiry_count", count=count)
            if match is None:
                # Every 'enquiry_count' rule is disabled (or none is satisfied
                # yet, e.g. only a count>=2 rule exists) — per the configured
                # criteria, this enquiry alone isn't reason enough to
                # create/advance a deal. The score-based check below still runs.
                deal = None
            else:
                deal = await sync_platform_deal_for_club(
                    session, club, stage_key=match["stage_key"], source="auto_enquiry",
                    person_id=person.id, advance_only=not match["force"])
            # This enquiry may itself be enough to push the (freshly recomputed)
            # engagement score over the threshold — check right now rather than
            # waiting for the sweep, in the same session/commit.
            org = (await session.get(Organisation, club.existing_org_id,
                                     options=[selectinload(Organisation.module_subscriptions)])
                   if club.existing_org_id else None)
            await sync_engagement_promotion(session, club, org)
            await session.commit()
            return {"deal_id": str(deal.id) if deal else None, "onboarding_request_count": count}
    except Exception:  # noqa: BLE001 - best-effort, never raises into the caller
        logger.exception("crm: failed to sync deal for enquiry (%s)", club_name)
        return {"error": "failed"}


async def sync_deal_for_wizard_lead(*, club_name: str, email: str = "",
                                    contact_name: str = "", phone: Optional[str] = None,
                                    furthest_step: str = "Reached Terms & privacy") -> dict:
    """A prospect who started the self-serve trial wizard and got as far as the
    Terms & Privacy step — but hasn't (yet) completed registration — is a real,
    contactable lead (they've supplied a club name AND an email), not the
    anonymous/crawler noise a bare 'club selected' beacon can be. A completed
    registration already lands a deal (sync_self_serve_trial_registration); this
    closes the gap for the ones that stall mid-wizard, so a salesperson can
    follow up from the Sales Pipeline instead of only the Meta Ads table.

    Get-or-creates the club's ONE open platform deal at Target (advance_only, so
    it never demotes a warmer deal) valued at the Core default, and logs a CRM
    activity naming the furthest wizard step reached. Opens its own session;
    best-effort; never raises. Fires from routers/self_serve_trial.py::acknowledge
    (both the internal and public self-serve routers register that handler)."""
    from app.models.db import async_session_maker
    from app.services.engagement import _resolve_onboarding_club
    if not (club_name or "").strip():
        return {"skipped": "no club name"}
    try:
        async with async_session_maker() as session:
            club, contact = await _resolve_onboarding_club(
                session, club_name=club_name, contact_name=contact_name, email=email, phone=phone)
            if club is None:
                return {"skipped": "no club"}
            person = await resolve_person(
                session, marketing_club_id=club.id,
                full_name=contact_name or (contact.full_name if contact else "") or club_name,
                email=email, phone=phone)
            deal = await sync_platform_deal_for_club(
                session, club, stage_key="target", source="wizard_lead",
                module_keys=_DEFAULT_DEAL_MODULES, person_id=person.id, advance_only=True)
            await log_activity(
                session, deal_id=deal.id, person_id=person.id, type="system",
                body=f"Started the self-serve trial wizard — {furthest_step}"
                     + (f" ({email})" if email else ""))
            # This touch may be enough to promote the freshly-recomputed score;
            # check now in the same session/commit (harmless no-op otherwise).
            org = (await session.get(Organisation, club.existing_org_id,
                                     options=[selectinload(Organisation.module_subscriptions)])
                   if club.existing_org_id else None)
            await sync_engagement_promotion(session, club, org)
            await session.commit()
            return {"deal_id": str(deal.id)}
    except Exception:  # noqa: BLE001 - best-effort, mirrors sync_deal_for_enquiry
        logger.exception("crm: failed to sync deal for wizard lead (%s)", club_name)
        return {"error": "failed"}


# ─── Self-serve trial registration → local CRM deal ──────────────────────────
# A self-serve registration (routers/self_serve_trial.py's shared submit(), hit
# by both the super-admin-testing internal flow and the public /trial flow)
# starts a 14-day trial of every module the registrant picked, with no human
# in the loop — the same real signal the registration itself already
# gave the retired external CRM. The local pipeline deserves the same
# treatment, and gets it unconditionally.

# Domains from frontend/src/lib/visitor.js's CLICK_IDS ad-network table (only
# the ones this classifier distinguishes) plus common AI assistant/search
# referrers — used to bucket a registrant's first-touch acquisition into the
# deal detail modal's own Lead Source vocabulary (ui.jsx LEAD_SOURCE_OPTIONS).
_META_ADS_UTM_SOURCES = {"facebook", "meta", "fb", "instagram"}
_GOOGLE_REFERRER_HOSTS = ("google.com", "google.com.au", "google.co.")
_AI_ASSISTANT_REFERRER_HOSTS = (
    "chatgpt.com", "chat.openai.com", "perplexity.ai", "claude.ai",
    "gemini.google.com", "copilot.microsoft.com", "you.com",
)


def lead_source_from_attribution(attribution: Optional[dict]) -> Optional[str]:
    """Best-effort classification of a registrant's first-touch acquisition
    (frontend/src/lib/visitor.js getAttribution() — utm_source/utm_campaign/
    click_source/landing_referrer) into the deal's own lead_source vocabulary.
    Order matters — an EDM link's own utm_campaign wins over an ad-network
    click id it might also carry (e.g. an EDM link opened from inside a
    Facebook in-app browser). Returns None (leave "Not set") when nothing
    recognisable is present — never guesses "other" on no signal at all.
    Tolerant of an unclipped, client-supplied dict (this may run against the
    raw request body, not the allowlisted/clipped copy public_self_serve.py
    stores onto the org) — a non-string value for a known key is treated as
    absent rather than raising."""
    if not isinstance(attribution, dict):
        return None
    def _s(key: str) -> str:
        v = attribution.get(key)
        return v.strip().lower() if isinstance(v, str) else ""
    utm_campaign = _s("utm_campaign")
    utm_source = _s("utm_source")
    click_source = _s("click_source")
    referrer = _s("landing_referrer")

    if utm_campaign == "edm":
        return "edm"
    if click_source == "facebook" or utm_source in _META_ADS_UTM_SOURCES:
        return "meta_ads"
    if click_source == "google" or utm_source == "google" or any(h in referrer for h in _GOOGLE_REFERRER_HOSTS):
        return "google_search"
    if any(h in referrer for h in _AI_ASSISTANT_REFERRER_HOSTS):
        return "ai_search_assistants"
    return None


async def sync_self_serve_trial_deal(session: AsyncSession, club: MarketingClub, *,
                                     lead_source: Optional[str] = None) -> Optional[CrmDeal]:
    """Get-or-create the ONE open platform deal for a club that just completed
    self-serve trial registration, and pin it to what that registration always
    means: Trial stage, 'Self-Serve Trial' onboarding method, and BetterStats'
    own $399 base value. module_keys is deliberately left alone (empty on a
    fresh deal) rather than filled with every trialled module — the deal
    detail modal's own Product Interest chips already default an empty list to
    showing Stats selected (see crm_recalc_trial_deals.py's docstring for the
    same convention), and pricing every trialled module in would inflate Value
    ($) well past $399. A super admin (or the recalc script) can broaden
    Product Interest and reprice later once real analytics/trial usage backs
    it up.

    Per the super-admin-configured 'self_serve_signup' automation rule
    (services/crm_rules.py — seeded to force=True, matching the historical
    behaviour), this normally always wins even over a deal that's further
    along: a self-serve signup is real news, not a step backward. Delegates
    the actual create-or-advance to ``sync_platform_deal_for_club`` (passing
    ``advance_only=not match["force"]``) rather than moving the stage
    directly, so — unlike before this became configurable — a deal a super
    admin has deliberately ``stage_auto_locked`` is now respected here too,
    consistent with every other automatic trigger. ``lead_source`` is
    optional since only the public flow has first-touch ad attribution to
    derive one from (see lead_source_from_attribution) — pass None to leave
    it as-is. Returns None if the 'self_serve_signup' rule is disabled or its
    target stage doesn't exist."""
    return await _sync_trial_registration_deal(
        session, club, trigger="self_serve_signup", onboarding_method="self_serve_trial",
        lead_source=lead_source)


async def sync_super_admin_trial_deal(session: AsyncSession, club: MarketingClub) -> Optional[CrmDeal]:
    """The same thing for a club a SUPER ADMIN registered on its behalf
    (routers/club_admin.py::create_club — All Clubs → New Club), which now
    always starts the club on a trial of every module exactly as the
    self-serve wizard does.

    Two deliberate differences from its self-serve sibling. The trigger is
    the existing ``trial_started`` rule rather than ``self_serve_signup`` —
    that IS what happened, and it keeps this honest against a super admin who
    has retargeted or disabled either rule (a club that didn't sign itself up
    must not fire the self-serve rule). And there's no ``lead_source``: a
    staff member typing a club into All Clubs has no first-touch ad
    attribution behind it, and guessing one would put a fabricated
    acquisition channel on the card.

    The onboarding method is stamped 'Super Admin Trial' either way, so the
    pipeline can tell the two apart at a glance and crm_targets' trial
    win/loss split (which already counts both methods) keeps working."""
    return await _sync_trial_registration_deal(
        session, club, trigger="trial_started", onboarding_method="super_admin_trial")


async def _sync_trial_registration_deal(session: AsyncSession, club: MarketingClub, *,
                                        trigger: str, onboarding_method: str,
                                        lead_source: Optional[str] = None) -> Optional[CrmDeal]:
    """Shared body of the two functions above — one implementation so a
    self-serve trial and a super-admin trial can never end up with differently
    shaped deals. Returns None if ``trigger``'s rule is disabled or its target
    stage doesn't exist."""
    from app.services import crm_rules
    pipeline = await ensure_platform_pipeline(session)
    match = await crm_rules.resolve(session, pipeline, trigger)
    if match is None:
        return None
    deal = await sync_platform_deal_for_club(
        session, club, stage_key=match["stage_key"], source=onboarding_method,
        advance_only=not match["force"])
    deal.onboarding_method = onboarding_method
    if lead_source:
        deal.lead_source = lead_source
    if not deal.module_keys:
        deal.value_cents = value_from_modules(["core"])
    deal.updated_at = func.now()
    return deal


async def sync_self_serve_trial_registration(*, org_id, org_name: str, contact_name: str = "",
                                             email: str = "", phone: Optional[str] = None,
                                             attribution: Optional[dict] = None) -> dict:
    """Backgrounded counterpart to (and fired alongside)
    Creates/advances the ONE local
    BetterCRM platform deal for a brand-new self-serve trial registration.
    Runs unconditionally, unlike the retired external push it replaces
    (which no-opped entirely when that CRM was unconfigured): BetterCricket's own
    pipeline must reflect a real registration regardless of that external
    integration's state, so this resolves the MarketingClub itself rather than
    relying on an external push having already done so. Opens its own session;
    never raises."""
    return await _sync_trial_registration(
        org_id=org_id, org_name=org_name, contact_name=contact_name, email=email,
        phone=phone, source="self_serve_trial",
        deal_factory=lambda session, club: sync_self_serve_trial_deal(
            session, club, lead_source=lead_source_from_attribution(attribution)),
    )


async def sync_super_admin_trial_registration(*, org_id, org_name: str, contact_name: str = "",
                                              email: str = "", phone: Optional[str] = None) -> dict:
    """Same, for Super Admin → All Clubs → New Club. Fired as a background
    task from routers/club_admin.py::create_club so the club lands on the
    Sales Pipeline the moment it's created, with the deal card marked
    'Super Admin Trial' — before this, a super-admin-created club had no deal
    at all until someone made one by hand, or a later trial/subscription
    change happened to fire ``_sync_club_to_crm``'s own crm_trigger."""
    return await _sync_trial_registration(
        org_id=org_id, org_name=org_name, contact_name=contact_name, email=email,
        phone=phone, source="super_admin_trial", deal_factory=sync_super_admin_trial_deal,
    )


async def _sync_trial_registration(*, org_id, org_name: str, contact_name: str, email: str,
                                   phone: Optional[str], source: str, deal_factory) -> dict:
    """Resolve the club's directory row + registering admin, build its deal,
    and link that admin as the deal's point of contact. Opens its own session;
    never raises — a CRM hiccup can't undo the registration that already
    committed."""
    from app.models.db import async_session_maker
    from app.services.engagement import _resolve_self_serve_club
    try:
        async with async_session_maker() as session:
            club, contact = await _resolve_self_serve_club(
                session, org_id=org_id, org_name=org_name, contact_name=contact_name,
                email=email, phone=phone, source=source)
            deal = await deal_factory(session, club)
            if deal is not None:
                # Link the registering admin as the deal's point of contact —
                # without this the deal card's Contact Name/Email/Mobile is
                # empty even though the registration supplied all three.
                await ensure_deal_contact(
                    session, deal,
                    full_name=contact_name or (contact.full_name if contact else "") or org_name,
                    email=email, phone=phone)
            await session.commit()
            result = {"deal_id": str(deal.id)} if deal else {"skipped": "no trial stage"}
    except Exception:  # noqa: BLE001 - a CRM hiccup can't undo the registration that already committed
        logger.exception("crm: failed to sync %s deal for org %s", source, org_id)
        return {"error": "failed"}

    # The club's Directory row exists now, and may only have been CREATED just above (a club the
    # crawl never found has none at registration, and onboarding's link is a no-op for it). The
    # admin-list sync the registration queued ran BEFORE this, so it filed the admin on BetterCricket's
    # internal Comms list with no club on it ({{club}} and the trial figures blank, a named-club
    # segment never matching). Running it again links them: it is idempotent and only ever fills a
    # blank club link. Its own session, after our commit, and it never raises.
    from app.services.admin_contact_list import run_sync as admin_contact_sync
    await admin_contact_sync(org_id)
    return result
