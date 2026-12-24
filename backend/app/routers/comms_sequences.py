"""BetterComms Campaigns: the super-admin API (BetterCricket internal only, for now).

A Campaign here is an automated email sequence; see ``services/comms_sequences.py`` for what it
does and ``services/comms_sequence_reports.py`` for what it reports. The word is reserved in the
URL space too: ``/club-admin/comms/campaigns`` is the Emails screen's single sends, so this lives
under ``/club-admin/comms/sequences``.

Every route needs a super admin acting as the BetterCricket outreach org (``require_super_outreach``).
Opening it to clubs later means replacing that one dependency and widening what ``run_sequence``
accepts; nothing else assumes the outreach org.
"""
from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import (
    CommsContact, CommsSegment, CommsSequence, CommsSequenceBaseline, CommsSequenceEnrolment, CommsSequenceEvent,
    CommsTemplate, Organisation, User, get_db,
)
from app.routers.auth import get_current_club, require_super_admin
from app.services import audit_log
from app.services import comms_entry_snapshots as snapshots
from app.services import comms_sequence_reports as reports
from app.services import comms_sequences as eng
from app.services.marketing_org import org_is_outreach

router = APIRouter(prefix="/club-admin/comms/sequences", tags=["club-admin-comms-sequences"])

_TASKS: set[asyncio.Task] = set()


async def require_super_outreach(
    user: User = Depends(require_super_admin),
    club: Organisation = Depends(get_current_club),
) -> tuple:
    """A super admin, acting as BetterCricket's own outreach org. Returns ``(user, org)``."""
    if not org_is_outreach(club):
        raise HTTPException(status_code=403, detail="Campaigns run from the BetterCricket outreach workspace.")
    return user, club


_require = Depends(require_super_outreach)


# ─── shapes ──────────────────────────────────────────────────────────────────

class SequenceIn(BaseModel):
    name: str
    description: Optional[str] = None
    goal_kind: str = "none"
    goal_label: Optional[str] = None
    goal_segment_id: Optional[str] = None
    # The optional "Leave when" rule. Left out of the body it leaves a saved campaign's rule alone; null clears it.
    leave_segment_id: Optional[str] = None
    entry_segment_id: Optional[str] = None
    recipient_mode: str = "primary_admin"
    recipient_roles: List[str] = Field(default_factory=list)
    schedule_mode: str = "rolling"
    recurrence: dict = Field(default_factory=dict)
    send_time: str = "09:00"
    timezone: Optional[str] = None
    steps: List[dict] = Field(default_factory=list)
    # Only read when a running campaign's entry segment (or its move back to rolling) changes: whether the clubs
    # that already qualify now are enrolled (True) or left alone (False, the default).
    include_existing: Optional[bool] = None
    # marketing | service. Left out of the body it leaves a saved campaign's type alone (a new one is Marketing).
    category: Optional[str] = None


class ActivateIn(BaseModel):
    # False (the default, and what the screen pre-selects) = enrol only new clubs meeting the criteria;
    # True = also enrol the clubs that already qualify now.
    include_existing: bool = False


def _out(q: CommsSequence, *, detail: bool = True) -> dict:
    d = {
        "id": str(q.id), "name": q.name, "description": q.description, "status": q.status,
        "goal_kind": q.goal_kind, "goal_label": q.goal_label,
        "goal_segment_id": str(q.goal_segment_id) if q.goal_segment_id else None,
        "leave_segment_id": str(q.leave_segment_id) if q.leave_segment_id else None,
        "entry_segment_id": str(q.entry_segment_id) if q.entry_segment_id else None,
        "recipient_mode": q.recipient_mode, "recipient_roles": q.recipient_roles or [],
        "schedule_mode": q.schedule_mode, "recurrence": q.recurrence or {},
        "send_time": q.send_time, "timezone": q.timezone, "steps": eng.with_step_ids(q.steps),
        "include_existing": q.include_existing,
        "category": q.category or "marketing",
        "activated_at": q.activated_at.isoformat() if q.activated_at else None,
        "ended_at": q.ended_at.isoformat() if q.ended_at else None,
        "last_run_at": q.last_run_at.isoformat() if q.last_run_at else None,
        "last_run_note": q.last_run_note,
        "created_at": q.created_at.isoformat() if q.created_at else None,
        "updated_at": q.updated_at.isoformat() if q.updated_at else None,
    }
    return d


def _definition(body: SequenceIn) -> dict:
    d = {
        "name": (body.name or "").strip(),
        "description": (body.description or "").strip() or None,
        "goal_kind": body.goal_kind,
        "goal_label": (body.goal_label or "").strip() or None,
        "goal_segment_id": eng._uuid_or_none(body.goal_segment_id),
        "entry_segment_id": eng._uuid_or_none(body.entry_segment_id),
        "recipient_mode": body.recipient_mode,
        "recipient_roles": sorted({str(r).strip() for r in body.recipient_roles if str(r).strip()}),
        "schedule_mode": body.schedule_mode,
        "recurrence": body.recurrence if isinstance(body.recurrence, dict) else {},
        "send_time": (body.send_time or "").strip(),
        "timezone": (body.timezone or eng.DEFAULT_TZ).strip(),
        "steps": eng.clean_steps(body.steps),
    }
    if "category" in body.model_fields_set and body.category is not None:
        d["category"] = (body.category or "").strip().lower()
    if "leave_segment_id" in body.model_fields_set:
        d["leave_segment_id"] = eng._uuid_or_none(body.leave_segment_id)
    return d


def _save_errors(d: dict) -> list[str]:
    """What stops even a DRAFT being saved: a name and values from the known vocabularies. The rest
    can be filled in later; activation checks all of it."""
    errs = []
    if not d["name"]:
        errs.append("Give the campaign a name.")
    if "category" in d and d["category"] not in eng.CATEGORIES:
        errs.append(f"category must be one of: {', '.join(eng.CATEGORIES)}.")
    for key, allowed in (("goal_kind", eng.GOAL_KINDS), ("recipient_mode", eng.RECIPIENT_MODES),
                         ("schedule_mode", eng.SCHEDULE_MODES)):
        if d[key] not in allowed:
            errs.append(f"{key} must be one of: {', '.join(allowed)}.")
    return errs


async def _get(db: AsyncSession, org: Organisation, sid: str) -> CommsSequence:
    u = eng._uuid_or_none(sid)
    q = await db.get(CommsSequence, u) if u else None
    if q is None or q.organisation_id != org.id:
        raise HTTPException(status_code=404, detail="Campaign not found")
    return q


async def _check_references(db: AsyncSession, org: Organisation, q) -> list[str]:
    """Activation-time checks that need the database: the segments and templates the campaign leans
    on exist, and every email it can send has a subject."""
    errs = []
    if q.entry_segment_id is None:
        errs.append("Choose the segment of clubs that qualify.")
    else:
        seg = await db.get(CommsSegment, q.entry_segment_id)
        if seg is None or seg.organisation_id != org.id:
            errs.append("The entry segment no longer exists.")
    if q.goal_kind == "segment":
        seg = await db.get(CommsSegment, q.goal_segment_id) if q.goal_segment_id else None
        if seg is None or seg.organisation_id != org.id:
            errs.append("The goal segment no longer exists.")
    if getattr(q, "leave_segment_id", None) is not None:
        seg = await db.get(CommsSegment, q.leave_segment_id)
        if seg is None or seg.organisation_id != org.id:
            errs.append("The \"Leave when\" segment no longer exists. Choose another or clear the rule.")
    for i, st in enumerate(q.steps or []):
        label = st.get("name") or f"Step {i + 1}"
        for v in st.get("variants") or []:
            tpl = await db.get(CommsTemplate, eng._uuid_or_none(v.get("template_id"))) if v.get("template_id") else None
            if tpl is None or tpl.organisation_id != org.id:
                errs.append(f"{label}: a template no longer exists.")
            elif not ((v.get("subject") or tpl.subject or "").strip()):
                errs.append(f"{label}: the template \"{tpl.name}\" has no subject. Give it one or set one on the step.")
            if v.get("segment_id"):
                seg = await db.get(CommsSegment, eng._uuid_or_none(v["segment_id"]))
                if seg is None or seg.organisation_id != org.id:
                    errs.append(f"{label}: a segment used by the step no longer exists.")
    if q.entry_segment_id is None and (q.recipient_mode == "segment_contacts" or any(
            st.get("recipient_mode") == "segment_contacts" for st in (q.steps or []))):
        errs.append("Choose the entry segment, since its contacts are the recipients.")
    return errs


def _actor(user: User) -> str:
    return (user.display_name or user.username or user.email or "an admin").strip()


# ─── options, list, CRUD ─────────────────────────────────────────────────────

@router.get("/options")
async def options(ctx=_require, db: AsyncSession = Depends(get_db)):
    _, org = ctx
    segs = (await db.execute(select(CommsSegment).where(CommsSegment.organisation_id == org.id)
                             .order_by(CommsSegment.name))).scalars().all()
    tpls = (await db.execute(select(CommsTemplate).where(CommsTemplate.organisation_id == org.id)
                             .order_by(CommsTemplate.name))).scalars().all()
    roles = (await db.execute(select(CommsContact.role, func.count(CommsContact.id)).where(
        CommsContact.organisation_id == org.id, CommsContact.role.is_not(None), CommsContact.role != "")
        .group_by(CommsContact.role).order_by(func.count(CommsContact.id).desc()))).all()
    return {
        "segments": [{"id": str(s.id), "name": s.name, "source": s.source, "origin": s.origin} for s in segs],
        "templates": [{"id": str(t.id), "name": t.name, "subject": t.subject} for t in tpls],
        "roles": [{"role": r, "contacts": int(n)} for r, n in roles],
        "goal_kinds": list(eng.GOAL_KINDS), "recipient_modes": list(eng.RECIPIENT_MODES),
        "schedule_modes": list(eng.SCHEDULE_MODES), "frequencies": list(eng.FREQUENCIES),
        "anchors": list(eng.ANCHORS), "timezone": eng.DEFAULT_TZ,
    }


@router.get("")
async def list_sequences(ctx=_require, db: AsyncSession = Depends(get_db)):
    _, org = ctx
    rows = (await db.execute(select(CommsSequence).where(CommsSequence.organisation_id == org.id)
                             .order_by(CommsSequence.created_at.desc()))).scalars().all()
    out = []
    for q in rows:
        o = await reports.overview(db, q)
        out.append({**_out(q, detail=False), "summary": {k: o[k] for k in (
            "enrolled", "active", "completed", "goal_reached", "unique_contacts_emailed", "emails_sent",
            "next_activity_at", "next_activity_label")}})
    return out


@router.post("")
async def create_sequence(body: SequenceIn, ctx=_require, db: AsyncSession = Depends(get_db)):
    user, org = ctx
    d = _definition(body)
    errs = _save_errors(d)
    if errs:
        raise HTTPException(status_code=422, detail=" ".join(errs))
    q = CommsSequence(organisation_id=org.id, created_by=user.id, status="draft", **d)
    db.add(q)
    try:
        await db.flush()
        if q.category == "service":
            await _log_category(db, org, user, q, None)
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=409, detail="A campaign with that name already exists.")
    await db.refresh(q)
    return _out(q)


async def _log_category(db: AsyncSession, org, user, q: CommsSequence, before: Optional[str]) -> None:
    """Choosing Service means the campaign ignores the marketing unsubscribe, so the choice is recorded with who made it."""
    await audit_log.log_activity(
        db, org_id=org.id, user_id=user.id, action="comms_campaign_type_changed", target_type="comms_sequence",
        target_id=str(q.id), details={"campaign": q.name, "from": before, "to": q.category})


async def _unique_copy_name(db: AsyncSession, org_id, base: str) -> str:
    """``comms_sequences`` is unique on (org, name): "Trial onboarding (copy)", then "(copy 2)", "(copy 3)" ..."""
    taken = set((await db.execute(select(CommsSequence.name).where(CommsSequence.organisation_id == org_id))).scalars().all())
    first = f"{base} (copy)"
    if first not in taken:
        return first
    for n in range(2, 1000):
        cand = f"{base} (copy {n})"
        if cand not in taken:
            return cand
    return f"{base} (copy {uuid.uuid4().hex[:6]})"


class RenameIn(BaseModel):
    name: str


@router.patch("/{sequence_id}/name")
async def rename_sequence(sequence_id: str, body: RenameIn, ctx=_require, db: AsyncSession = Depends(get_db)):
    """Change only the name, in any state (a running or ended campaign too). A name is a label, not part of the setup,
    so this does not go through the full-definition save, does not need the campaign to be sendable, touches no club,
    and leaves ``updated_at`` alone (the Setup screen restarts its form when that moves, which would drop edits)."""
    _, org = ctx
    q = await _get(db, org, sequence_id)
    name = (body.name or "").strip()
    if not name:
        raise HTTPException(status_code=422, detail="Give the campaign a name.")
    if len(name) > 200:
        raise HTTPException(status_code=422, detail="Keep the name to 200 characters or fewer.")
    if name != q.name:
        q.name = name
        try:
            await db.commit()
        except IntegrityError:
            await db.rollback()
            raise HTTPException(status_code=409, detail="A campaign with that name already exists.")
        await db.refresh(q)
    return _out(q)


@router.post("/{sequence_id}/duplicate")
async def duplicate_sequence(sequence_id: str, ctx=_require, db: AsyncSession = Depends(get_db)):
    """A new DRAFT with the same setup: goal, entry segment, who receives each email, schedule, time zone and every
    email step (templates, segment rows, timing). Works on a campaign in any state, ended ones included.

    What it never copies is anything the campaign DID: no clubs, no enrolments, no baseline of clubs left alone, no
    history, no run state. The copy starts clean and has to be previewed and activated like any new campaign. It
    shares the segments and templates it points at; it does not copy them. Step ids are minted fresh, since an id
    only means something inside one campaign."""
    user, org = ctx
    src = await _get(db, org, sequence_id)
    steps = eng.clean_steps([{k: v for k, v in st.items() if k != "id"} for st in (src.steps or [])])
    name = await _unique_copy_name(db, org.id, src.name)
    copy = CommsSequence(
        organisation_id=org.id, created_by=user.id, status="draft", name=name, description=src.description,
        goal_kind=src.goal_kind, goal_label=src.goal_label, goal_segment_id=src.goal_segment_id,
        leave_segment_id=src.leave_segment_id,
        entry_segment_id=src.entry_segment_id, recipient_mode=src.recipient_mode,
        recipient_roles=list(src.recipient_roles or []), schedule_mode=src.schedule_mode,
        recurrence=dict(src.recurrence or {}), send_time=src.send_time, timezone=src.timezone, steps=steps,
        category=src.category or "marketing")
    db.add(copy)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=409, detail="Another copy was made at the same moment. Try again.")
    await db.refresh(copy)
    return _out(copy)


@router.get("/segment-summary")
async def segment_summary(segment_id: str, category: str = "marketing", ctx=_require,
                          db: AsyncSession = Depends(get_db)):
    """Clubs and contacts a saved segment would qualify as an entry segment, for the Setup screen. ``category`` is the
    campaign's type: a Service campaign counts people who have unsubscribed from marketing."""
    _, org = ctx
    return await reports.segment_summary(db, org, segment_id, service=(category == "service"))


@router.get("/{sequence_id}")
async def get_sequence(sequence_id: str, ctx=_require, db: AsyncSession = Depends(get_db)):
    _, org = ctx
    return _out(await _get(db, org, sequence_id))


@router.put("/{sequence_id}")
async def update_sequence(sequence_id: str, body: SequenceIn, ctx=_require, db: AsyncSession = Depends(get_db)):
    """Replace the definition. A draft saves freely. A running or paused campaign can be changed too:
    the whole definition has to be sound (as it does to activate), the clubs already in it keep their place
    by step (see ``eng.remap_next_step``), and nothing a save does sends an email on its own. Only an ended
    campaign is closed."""
    user, org = ctx
    q = await _get(db, org, sequence_id)
    if q.status == "ended":
        raise HTTPException(status_code=409, detail="This campaign has ended.")
    live = q.status in ("active", "paused")
    if live:
        # Wait out a pass that is planning right now, and read the definition it left.
        await db.refresh(q, with_for_update=True)
    d = _definition(body)
    errs = _save_errors(d)
    if errs:
        raise HTTPException(status_code=422, detail=" ".join(errs))
    was = q.category or "marketing"
    if not live:
        for k, v in d.items():
            setattr(q, k, v)
        q.updated_at = datetime.now(timezone.utc)
        try:
            if (q.category or "marketing") != was:
                await _log_category(db, org, user, q, was)
            await db.commit()
        except IntegrityError:
            await db.rollback()
            raise HTTPException(status_code=409, detail="A campaign with that name already exists.")
        await db.refresh(q)
        return _out(q)

    old = {"entry": q.entry_segment_id, "mode": q.schedule_mode,
           "sched": (q.schedule_mode, q.recurrence or {}, q.send_time, q.timezone), "ids": [x["id"] for x in eng.with_step_ids(q.steps)]}
    # A running campaign has to stay sendable: the same checks as activation, before anything is changed.
    probe = SimpleNamespace(**{**d, "id": q.id, "status": q.status})
    problems = eng.validate_definition({**d, "id": str(q.id)}) + await _check_references(db, org, probe)
    if problems:
        raise HTTPException(status_code=422, detail=" ".join(problems))
    for k, v in d.items():
        setattr(q, k, v)
    now = datetime.now(timezone.utc)
    q.updated_at = now
    if (q.category or "marketing") != was:
        await _log_category(db, org, user, q, was)
        type_note = f"This is now a {'Service' if q.category == 'service' else 'Marketing'} campaign."
    else:
        type_note = None
    impact: dict = {"clubs_in_campaign": 0, "clubs_moved": 0, "clubs_finishing": 0, "enrolled_now": 0,
                    "notes": [type_note] if type_note else []}

    # 1. Clubs already part-way through follow their step, not its position.
    new_ids = [x["id"] for x in q.steps]
    active = (await db.execute(select(CommsSequenceEnrolment).where(
        CommsSequenceEnrolment.sequence_id == q.id, CommsSequenceEnrolment.status == "active"))).scalars().all()
    impact["clubs_in_campaign"] = len(active)
    had: dict = {}
    for eid, step_id in (await db.execute(select(CommsSequenceEvent.enrolment_id, CommsSequenceEvent.criteria["step_id"].astext).where(
            CommsSequenceEvent.sequence_id == q.id, CommsSequenceEvent.event_type.in_(("sent", "queued", "failed", "skipped")),
            CommsSequenceEvent.criteria["step_id"].astext.isnot(None)).distinct())).all():
        had.setdefault(eid, set()).add(step_id)
    for e in active:
        to = eng.remap_next_step(old["ids"], new_ids, e.next_step, frozenset(had.get(e.id, ())))
        if to != e.next_step:
            e.next_step = to
            impact["clubs_moved"] += 1
        if to >= len(new_ids):
            impact["clubs_finishing"] += 1
    if impact["clubs_finishing"]:
        impact["notes"].append(f"{impact['clubs_finishing']} club{'s' if impact['clubs_finishing'] != 1 else ''} had nothing left to receive and will be marked finished.")

    # 1b. What the Overview and Recipients report is the stored next due time, which the background pass only refreshes
    # every ten minutes. Recompute it now, against the new setup (send time, time zone, step timing and steps), so the
    # screen is right the moment the save returns.
    await db.flush()
    impact["rescheduled"] = await eng.refresh_due_times(db, q, now)
    if impact["rescheduled"]:
        n_r = impact["rescheduled"]
        impact["notes"].append(f"The next email time was recalculated for {n_r} club{'s' if n_r != 1 else ''}.")

    # 2. A new entry segment, or a return to rolling, must not enrol everyone who qualifies by surprise.
    rolling = q.schedule_mode == "rolling"
    if rolling and (q.entry_segment_id != old["entry"] or old["mode"] != "rolling"):
        include = bool(body.include_existing)
        await db.execute(delete(CommsSequenceBaseline).where(CommsSequenceBaseline.sequence_id == q.id))
        q.include_existing = include
        q.last_scan_at = None if include else q.last_scan_at
        if not include:
            units = await eng.segment_units(db, org, q.entry_segment_id, {}, service=eng.is_service(q))
            # A segment that has just been changed has no trustworthy start-of-day record, so this leaves everyone
            # who qualifies now alone, exactly as before.
            keys, _basis = await snapshots.baseline_for(db, q, units or {}, now)
            for k in keys:
                db.add(CommsSequenceBaseline(sequence_id=q.id, unit_key=k))
            impact["notes"].append("Clubs that already qualify under the new settings were left alone; only clubs that qualify from now on are enrolled.")
        else:
            impact["notes"].append("Clubs that already qualify under the new settings are enrolled on the next pass.")

    # 3. A new schedule must not make a past run due now.
    if q.schedule_mode == "recurring" and (q.schedule_mode, q.recurrence or {}, q.send_time, q.timezone) != old["sched"]:
        due = eng.due_cycle(q, now)
        if due is not None:
            q.last_cycle = due[0]
            impact["notes"].append("The run that would have been due under the new schedule was skipped. The next scheduled run goes ahead as normal.")
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=409, detail="A campaign with that name already exists.")
    await db.refresh(q)
    return {**_out(q), "impact": impact}


@router.delete("/{sequence_id}")
async def delete_sequence(sequence_id: str, ctx=_require, db: AsyncSession = Depends(get_db)):
    """Only a draft that never ran. Anything that has enrolled a club is history and is kept: end it instead."""
    _, org = ctx
    q = await _get(db, org, sequence_id)
    n = int((await db.scalar(select(func.count(CommsSequenceEnrolment.id)).where(
        CommsSequenceEnrolment.sequence_id == q.id)) or 0))
    if q.status != "draft" or n:
        raise HTTPException(status_code=409, detail="A campaign that has run keeps its history. End it instead.")
    await db.delete(q)
    await db.commit()
    return {"deleted": True}


# ─── lifecycle ───────────────────────────────────────────────────────────────

@router.post("/{sequence_id}/preview")
async def preview_sequence(sequence_id: str, only_new: bool = False, ctx=_require, db: AsyncSession = Depends(get_db)):
    """How many clubs qualify, how many contacts would get the first email, and per club the
    recipients, send date and template. Changes nothing. With ``only_new`` it shows what activating with "only new
    clubs meeting the criteria" would do: only the clubs that started qualifying today."""
    _, org = ctx
    q = await _get(db, org, sequence_id)
    errs = eng.validate_definition(_out(q)) + await _check_references(db, org, q)
    res = await reports.preview(db, org, q, only_new=only_new)
    res["blocking"] = errs
    return res


@router.post("/{sequence_id}/activate")
async def activate_sequence(sequence_id: str, body: ActivateIn, ctx=_require, db: AsyncSession = Depends(get_db)):
    user, org = ctx
    q = await _get(db, org, sequence_id)
    if q.status not in ("draft", "paused"):
        raise HTTPException(status_code=409, detail=f"The campaign is {q.status}.")
    errs = eng.validate_definition(_out(q)) + await _check_references(db, org, q)
    if errs:
        raise HTTPException(status_code=422, detail=" ".join(errs))
    now = datetime.now(timezone.utc)
    first = q.status == "draft"
    enrol_basis: dict = {}
    if first:
        q.activated_at = now
        q.activated_by = user.id
        q.include_existing = body.include_existing
        if not body.include_existing and q.schedule_mode == "rolling":
            # "Only new clubs": the clubs that were already qualifying at the start of today are left alone until they
            # stop qualifying. A club that started qualifying today is new, and is enrolled by the pass below.
            units = await eng.segment_units(db, org, q.entry_segment_id, {}, service=eng.is_service(q))
            keys, basis = await snapshots.baseline_for(db, q, units or {}, now)
            for k in keys:
                db.add(CommsSequenceBaseline(sequence_id=q.id, unit_key=k))
            enrol_basis = {"basis": basis, "left_alone": len(keys), "new_today": len(units or {}) - len(keys)}
    q.status = "active"
    q.last_scan_at = None
    await db.commit()
    task = asyncio.create_task(eng.run_sequence(q.id, force_scan=True))
    _TASKS.add(task)
    task.add_done_callback(_TASKS.discard)
    return {"status": "active", "include_existing": q.include_existing, **enrol_basis}


@router.post("/{sequence_id}/pause")
async def pause_sequence(sequence_id: str, ctx=_require, db: AsyncSession = Depends(get_db)):
    _, org = ctx
    q = await _get(db, org, sequence_id)
    if q.status != "active":
        raise HTTPException(status_code=409, detail="Only an active campaign can be paused.")
    q.status = "paused"
    await db.commit()
    return {"status": "paused"}


@router.post("/{sequence_id}/resume")
async def resume_sequence(sequence_id: str, ctx=_require, db: AsyncSession = Depends(get_db)):
    user, org = ctx
    q = await _get(db, org, sequence_id)
    if q.status != "paused":
        raise HTTPException(status_code=409, detail="Only a paused campaign can be resumed.")
    errs = eng.validate_definition(_out(q)) + await _check_references(db, org, q)
    if errs:
        raise HTTPException(status_code=422, detail=" ".join(errs))
    q.status = "active"
    q.last_scan_at = None
    await db.commit()
    return {"status": "active"}


@router.post("/{sequence_id}/end")
async def end_sequence(sequence_id: str, ctx=_require, db: AsyncSession = Depends(get_db)):
    """End the campaign for good: every club still in it stops and what it had left is logged as
    cancelled. History is kept."""
    user, org = ctx
    q = await _get(db, org, sequence_id)
    if q.status == "ended":
        raise HTTPException(status_code=409, detail="The campaign has already ended.")
    now = datetime.now(timezone.utc)
    n = await eng.stop_enrolments(db, q, f"The campaign was ended by {_actor(user)}.", now)
    q.status, q.ended_at, q.ended_by = "ended", now, user.id
    await db.commit()
    return {"status": "ended", "stopped": n}


@router.post("/{sequence_id}/run-now")
async def run_now(sequence_id: str, ctx=_require, db: AsyncSession = Depends(get_db)):
    """Run one pass now, instead of waiting for the next scheduled one. Acts only on what is due."""
    _, org = ctx
    q = await _get(db, org, sequence_id)
    if q.status != "active":
        raise HTTPException(status_code=409, detail="Only an active campaign runs.")
    return await eng.run_sequence(q.id, force_scan=True)


# ─── reporting ───────────────────────────────────────────────────────────────

@router.get("/{sequence_id}/overview")
async def overview(sequence_id: str, ctx=_require, db: AsyncSession = Depends(get_db)):
    _, org = ctx
    return await reports.overview(db, await _get(db, org, sequence_id))


@router.get("/{sequence_id}/cannot-be-emailed")
async def cannot_be_emailed(sequence_id: str, limit: int = 200, ctx=_require, db: AsyncSession = Depends(get_db)):
    """Clubs the entry segment matches that have nobody who can be emailed, with the reason. Such a club never
    enters the campaign, so nothing else shows it."""
    _, org = ctx
    return await reports.unreachable(db, org, await _get(db, org, sequence_id), limit=max(1, min(limit, 500)))


@router.get("/{sequence_id}/recipients")
async def recipients(sequence_id: str, q: str = "", state: str = "", limit: int = 50, offset: int = 0,
                     ctx=_require, db: AsyncSession = Depends(get_db)):
    _, org = ctx
    seq = await _get(db, org, sequence_id)
    if state and state not in reports.STATE_FILTERS:
        raise HTTPException(status_code=422, detail=f"state must be one of: {', '.join(reports.STATE_FILTERS)}")
    return await reports.recipients(db, seq, q=q, state=state, limit=max(1, min(limit, 200)), offset=max(0, offset))


def _log_filters(date_from: str, date_to: str, club: str, contact: str, template: str, segment: str, step: str, result: str) -> dict:
    if result and result not in reports.LOG_RESULTS:
        raise HTTPException(status_code=422, detail=f"result must be one of: {', '.join(reports.LOG_RESULTS)}")
    for label, v in (("from", date_from), ("to", date_to)):
        if v:
            try:
                datetime.strptime(v, "%Y-%m-%d")
            except ValueError:
                raise HTTPException(status_code=422, detail=f"The {label} date must look like 2026-12-09.")
    if date_from and date_to and date_from > date_to:
        raise HTTPException(status_code=422, detail="The from date is after the to date.")
    return dict(date_from=date_from, date_to=date_to, club=club, contact=contact, template=template,
                segment=segment, step=step, result=result)


@router.get("/{sequence_id}/log")
async def campaign_log(sequence_id: str, date_from: str = "", date_to: str = "", club: str = "", contact: str = "",
                       template: str = "", segment: str = "", step: str = "", result: str = "",
                       limit: int = 50, offset: int = 0, ctx=_require, db: AsyncSession = Depends(get_db)):
    """Every email this campaign has sent, failed or skipped, newest first, searchable by date range, club,
    contact, template, segment, step and result."""
    _, org = ctx
    seq = await _get(db, org, sequence_id)
    f = _log_filters(date_from, date_to, club, contact, template, segment, step, result)
    return await reports.campaign_log(db, seq, limit=max(1, min(limit, 200)), offset=max(0, offset), **f)


@router.get("/{sequence_id}/log.csv")
async def campaign_log_csv(sequence_id: str, date_from: str = "", date_to: str = "", club: str = "", contact: str = "",
                           template: str = "", segment: str = "", step: str = "", result: str = "",
                           ctx=_require, db: AsyncSession = Depends(get_db)):
    """The same filtered log as a CSV download."""
    from fastapi.responses import Response
    _, org = ctx
    seq = await _get(db, org, sequence_id)
    f = _log_filters(date_from, date_to, club, contact, template, segment, step, result)
    body = await reports.campaign_log_csv(db, seq, **f)
    name = "".join(c if c.isalnum() or c in "-_" else "-" for c in (seq.name or "campaign").lower()).strip("-") or "campaign"
    return Response(content=body, media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{name}-log.csv"'})


@router.get("/{sequence_id}/enrolments/{enrolment_id}")
async def enrolment(sequence_id: str, enrolment_id: str, ctx=_require, db: AsyncSession = Depends(get_db)):
    _, org = ctx
    seq = await _get(db, org, sequence_id)
    eid = eng._uuid_or_none(enrolment_id)
    e = await db.get(CommsSequenceEnrolment, eid) if eid else None
    if e is None or e.sequence_id != seq.id:
        raise HTTPException(status_code=404, detail="Not found")
    return await reports.enrolment_history(db, org, seq, e)


@router.post("/{sequence_id}/enrolments/{enrolment_id}/remove")
async def remove_enrolment(sequence_id: str, enrolment_id: str, ctx=_require, db: AsyncSession = Depends(get_db)):
    """Take one club out of the campaign: its remaining emails are cancelled and it is not enrolled in this
    campaign again. Nothing else about the club changes (its trial, its other campaigns, its contacts)."""
    user, org = ctx
    seq = await _get(db, org, sequence_id)
    # The same lock a pass holds while it plans, so a removal never lands between planning a send and sending it.
    await db.refresh(seq, with_for_update=True)
    eid = eng._uuid_or_none(enrolment_id)
    e = await db.get(CommsSequenceEnrolment, eid, with_for_update=True) if eid else None
    if e is None or e.sequence_id != seq.id:
        raise HTTPException(status_code=404, detail="Not found")
    now = datetime.now(timezone.utc)
    if not eng.remove_enrolment(db, seq, e, _actor(user), now):
        raise HTTPException(status_code=409, detail="This club is no longer in the campaign.")
    await audit_log.log_activity(
        db, org_id=org.id, user_id=user.id, action="comms_campaign_club_removed", target_type="comms_sequence",
        target_id=str(seq.id), details={"campaign": seq.name, "club": e.label, "enrolment_id": str(e.id)})
    await db.commit()
    return {"status": "removed", "enrolment_id": str(e.id), "club": e.label}


@router.get("/{sequence_id}/steps")
async def steps(sequence_id: str, ctx=_require, db: AsyncSession = Depends(get_db)):
    _, org = ctx
    return await reports.step_report(db, await _get(db, org, sequence_id))


@router.get("/contacts/{contact_id}/history")
async def contact_history(contact_id: str, ctx=_require, db: AsyncSession = Depends(get_db)):
    _, org = ctx
    cid = eng._uuid_or_none(contact_id)
    c = await db.get(CommsContact, cid) if cid else None
    if c is None or c.organisation_id != org.id:
        raise HTTPException(status_code=404, detail="Contact not found")
    return await reports.contact_history(db, org, c)
