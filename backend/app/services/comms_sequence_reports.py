"""BetterComms Campaigns: what a campaign did, and what it is about to do.

Everything here is read-only. It answers two questions for a super admin:

  * "How is the campaign performing?"  -> ``overview``, ``step_report``
  * "Who at this club received which email, when, and what are they due next?"
                                        -> ``recipients``, ``enrolment_history``, ``contact_history``

plus the pre-activation ``preview``. Unique contacts and total sends are always counted
separately: one admin who gets three emails is one contact and three sends.

Delivery and bounce outcomes are read from ``email_events`` (the SES webhook's audit), joined on the
``recipient_id`` each sent event carries. Where the provider has not confirmed anything the status is
"sent", never "delivered".
"""
from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Optional

from sqlalchemy import and_, distinct, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import (
    CommsContact, CommsSequence, CommsSequenceEnrolment, CommsSequenceEvent, CommsTemplate,
    EmailEvent, MarketingClub,
)
from app.services import club_trial_window
from app.services import comms_segments
from app.services import comms_sequences as eng

E = CommsSequenceEnrolment
V = CommsSequenceEvent

#: Event types that mean "the engine tried to deliver, or decided not to, at a step".
ATTEMPT_TYPES = ("sent", "failed", "skipped", "queued")

STATE_FILTERS = ("sent", "waiting", "skipped", "failed", "goal_reached")


def _iso(dt) -> Optional[str]:
    return dt.isoformat() if dt else None


async def _delivery_by_recipient(s: AsyncSession, recipient_ids) -> dict:
    """``recipient_id -> 'delivered' | 'bounced' | 'complained' | 'rejected'`` where the provider has
    said so. A recipient with nothing recorded is simply absent (the caller says "sent")."""
    ids = [r for r in set(recipient_ids) if r]
    if not ids:
        return {}
    rows = (await s.execute(
        select(EmailEvent.recipient_id, EmailEvent.event_type)
        .where(EmailEvent.recipient_id.in_(ids)))).all()
    rank = {"delivery": 1, "open": 1, "click": 1, "deliverydelay": 0,
            "reject": 3, "bounce": 4, "complaint": 5}
    word = {"delivery": "delivered", "open": "delivered", "click": "delivered", "deliverydelay": None,
            "reject": "rejected", "bounce": "bounced", "complaint": "complained"}
    best: dict = {}
    for rid, et in rows:
        r = rank.get(et, -1)
        if r > best.get(rid, (-1, None))[0] and word.get(et):
            best[rid] = (r, word[et])
    return {rid: w for rid, (_, w) in best.items()}


# ─── overview ────────────────────────────────────────────────────────────────

async def overview(s: AsyncSession, seq: CommsSequence, now: Optional[datetime] = None) -> dict:
    now = now or datetime.now(timezone.utc)
    by_status = dict((await s.execute(
        select(E.status, func.count(E.id)).where(E.sequence_id == seq.id).group_by(E.status))).all())
    enrolled_total = int(sum(by_status.values()))
    clubs = int((await s.scalar(select(func.count(distinct(E.unit_key))).where(E.sequence_id == seq.id))) or 0)
    ev = dict((await s.execute(
        select(V.event_type, func.count(V.id)).where(V.sequence_id == seq.id).group_by(V.event_type))).all())
    unique_contacts = int((await s.scalar(select(func.count(distinct(V.contact_id))).where(
        V.sequence_id == seq.id, V.event_type == "sent"))) or 0)
    unique_clubs_emailed = int((await s.scalar(select(func.count(distinct(V.enrolment_id))).where(
        V.sequence_id == seq.id, V.event_type == "sent"))) or 0)
    sent_rids = [r for (r,) in (await s.execute(select(V.recipient_id).where(
        V.sequence_id == seq.id, V.event_type == "sent"))).all()]
    deliv = await _delivery_by_recipient(s, sent_rids)
    delivered = sum(1 for v in deliv.values() if v == "delivered")
    bounced = sum(1 for v in deliv.values() if v == "bounced")
    nxt = await s.scalar(select(func.min(E.next_due_at)).where(
        E.sequence_id == seq.id, E.status == "active", E.next_due_at.is_not(None)))
    held = int((await s.scalar(select(func.count(E.id)).where(
        E.sequence_id == seq.id, E.status == "active", E.hold_reason.is_not(None)))) or 0)
    next_label, next_at = None, nxt
    if seq.status == "active" and seq.schedule_mode == "recurring":
        nr = next_run(seq, now)
        if nr is not None and (next_at is None or nr < next_at):
            next_at, next_label = nr, "Next scheduled run"
    elif nxt is not None:
        next_label = "Next email due"
    return {
        "status": seq.status,
        "next_activity_at": _iso(next_at), "next_activity_label": next_label,
        "last_run_at": _iso(seq.last_run_at), "last_run_note": seq.last_run_note,
        "enrolled": enrolled_total, "unique_clubs": clubs,
        "active": int(by_status.get("active", 0)),
        "completed": int(by_status.get("completed", 0)),
        "goal_reached": int(by_status.get("goal_reached", 0)),
        "stopped": int(by_status.get("stopped", 0)),
        "removed": int(by_status.get("removed", 0)),
        "held": held,
        "unique_contacts_emailed": unique_contacts,
        "clubs_emailed": unique_clubs_emailed,
        "emails_sent": int(ev.get("sent", 0)),
        "emails_failed": int(ev.get("failed", 0)),
        "emails_skipped": int(ev.get("skipped", 0)),
        "emails_in_flight": int(ev.get("queued", 0)),
        "delivered": delivered, "bounced": bounced,
    }


def next_run(seq, now: datetime) -> Optional[datetime]:
    """The next scheduled run of a recurring campaign, for the overview. Found by asking
    ``due_cycle`` the same question at later and later moments, so it can never disagree with
    what the engine will do."""
    from datetime import timedelta
    probe = now
    probe_seq = SimpleNamespace(**{c: getattr(seq, c) for c in (
        "recurrence", "send_time", "timezone", "activated_at")}, last_cycle=seq.last_cycle)
    for _ in range(0, 400):
        probe += timedelta(hours=12)
        due = eng.due_cycle(probe_seq, probe)
        if due is not None and due[0] != seq.last_cycle:
            return due[1]
    return None


# ─── recipients ──────────────────────────────────────────────────────────────

def _agg_subquery(seq_id):
    return (select(
        V.enrolment_id.label("eid"),
        func.count(V.id).filter(V.event_type == "sent").label("n_sent"),
        func.count(V.id).filter(V.event_type == "failed").label("n_failed"),
        func.count(V.id).filter(V.event_type == "skipped").label("n_skipped"),
    ).where(V.sequence_id == seq_id).group_by(V.enrolment_id).subquery())


async def recipients(s: AsyncSession, seq: CommsSequence, *, q: str = "", state: str = "",
                     limit: int = 50, offset: int = 0) -> dict:
    """A searchable row per enrolment: club, who was emailed, the last email, delivery status,
    current step and what is next. ``state`` filters to sent / waiting / skipped / failed / goal_reached."""
    agg = _agg_subquery(seq.id)
    base = (select(E, agg.c.n_sent, agg.c.n_failed, agg.c.n_skipped)
            .outerjoin(agg, agg.c.eid == E.id).where(E.sequence_id == seq.id))
    n_sent = func.coalesce(agg.c.n_sent, 0)
    n_failed = func.coalesce(agg.c.n_failed, 0)
    n_skipped = func.coalesce(agg.c.n_skipped, 0)
    if state == "goal_reached":
        base = base.where(E.status == "goal_reached")
    elif state == "sent":
        base = base.where(n_sent > 0)
    elif state == "failed":
        base = base.where(n_failed > 0)
    elif state == "skipped":
        base = base.where(n_skipped > 0)
    elif state == "waiting":
        base = base.where(E.status == "active", n_sent == 0, n_failed == 0)
    term = (q or "").strip()
    if term:
        like = f"%{term}%"
        base = base.where(or_(
            E.label.ilike(like),
            exists().where(V.enrolment_id == E.id, or_(V.email.ilike(like), V.contact_name.ilike(like))),
        ))
    total = int((await s.scalar(select(func.count()).select_from(base.subquery()))) or 0)
    rows = (await s.execute(base.order_by(E.enrolled_at.desc(), E.label).limit(limit).offset(offset))).all()
    eids = [r[0].id for r in rows]
    events_by: dict = {}
    if eids:
        for ev in (await s.execute(select(V).where(V.enrolment_id.in_(eids), V.event_type.in_(ATTEMPT_TYPES))
                                   .order_by(V.created_at))).scalars().all():
            events_by.setdefault(ev.enrolment_id, []).append(ev)
    # Read live: a club archived since the last pass is shown as leaving, never as waiting for its next email.
    archived = await eng.archived_units(s, [(r[0].unit_key, r[0].marketing_club_id) for r in rows
                                            if r[0].status == "active"])
    steps = seq.steps or []
    last_sent = {k: next((x for x in reversed(v) if x.event_type == "sent"), None) for k, v in events_by.items()}
    deliv = await _delivery_by_recipient(s, [x.recipient_id for x in last_sent.values() if x])
    out = []
    for e, ns, nf, nk in rows:
        evs = events_by.get(e.id, [])
        last = evs[-1] if evs else None
        ls = last_sent.get(e.id)
        if e.status == "goal_reached":
            badge = "goal_reached"
        elif last is None:
            badge = "waiting"
        else:
            badge = {"sent": "sent", "failed": "failed", "skipped": "skipped", "queued": "sent"}[last.event_type]
        contact_ev = ls or last
        total_steps = len(steps)
        if e.status != "active":
            step_txt = {"completed": "Finished", "goal_reached": "Left at goal", "stopped": "Stopped",
                        "removed": "Removed"}.get(e.status, e.status)
        elif e.unit_key in archived:
            step_txt = "Leaving: club archived"
        elif e.next_step < total_steps:
            step_txt = f"Step {e.next_step + 1} of {total_steps}: {steps[e.next_step].get('name')}"
        else:
            step_txt = "Finishing"
        out.append({
            "enrolment_id": str(e.id), "club": e.label, "marketing_club_id": str(e.marketing_club_id) if e.marketing_club_id else None,
            "contact_id": str(contact_ev.contact_id) if contact_ev and contact_ev.contact_id else None,
            "contact_name": contact_ev.contact_name if contact_ev else None,
            "email": contact_ev.email if contact_ev else None,
            "last_email": ({"template": ls.template_name, "step": ls.step_name, "at": _iso(ls.created_at)} if ls else None),
            "delivery": (deliv.get(ls.recipient_id) or "sent") if ls else None,
            "state": badge, "enrolment_status": e.status, "end_reason": e.end_reason,
            "current_step": step_txt,
            "next_email_at": _iso(e.next_due_at) if e.status == "active" and e.unit_key not in archived else None,
            "hold_reason": e.hold_reason if e.status == "active" and e.unit_key not in archived else None,
            "sent": int(ns or 0), "failed": int(nf or 0), "skipped": int(nk or 0),
            "enrolled_at": _iso(e.enrolled_at), "cycle": e.cycle or None,
            # Only a club still in the campaign can be taken out of it.
            "can_remove": e.status == "active",
        })
    return {"total": total, "rows": out, "limit": limit, "offset": offset}


# ─── one club's history ──────────────────────────────────────────────────────

def _event_out(ev: CommsSequenceEvent, deliv: dict) -> dict:
    return {
        "id": str(ev.id), "type": ev.event_type, "at": _iso(ev.created_at),
        "step": ev.step, "step_name": ev.step_name,
        "contact_id": str(ev.contact_id) if ev.contact_id else None,
        "contact_name": ev.contact_name, "email": ev.email,
        "template_id": str(ev.template_id) if ev.template_id else None,
        "template": ev.template_name, "reason": ev.reason, "criteria": ev.criteria or {},
        "delivery": (deliv.get(ev.recipient_id) or "sent") if ev.event_type == "sent" else None,
    }


async def enrolment_history(s: AsyncSession, org, seq: CommsSequence, enrolment: CommsSequenceEnrolment,
                            now: Optional[datetime] = None) -> dict:
    """Every event for one club, in order, and what it is due to receive next."""
    now = now or datetime.now(timezone.utc)
    evs = (await s.execute(select(V).where(V.enrolment_id == enrolment.id)
                           .order_by(V.created_at, V.id))).scalars().all()
    deliv = await _delivery_by_recipient(s, [x.recipient_id for x in evs if x.event_type == "sent"])
    upcoming = []
    cache: dict = {"__service__": eng.is_service(seq)}
    if enrolment.status == "active":
        steps = seq.steps or []
        windows = await eng._windows_for_units(s, [enrolment.marketing_club_id], now)
        org_id = (await s.scalar(select(MarketingClub.existing_org_id).where(
            MarketingClub.id == enrolment.marketing_club_id))) if enrolment.marketing_club_id else None
        w = windows.get(org_id)
        sim = SimpleNamespace(enrolled_at=enrolment.enrolled_at, last_step_at=enrolment.last_step_at)
        for i in range(enrolment.next_step, len(steps)):
            kind, val = eng.compute_due(seq, steps[i], sim, w, now)
            variant, tpl, seg_name, _p = await eng.choose_variant(s, org, steps[i], enrolment.unit_key, cache)
            # Each step has its own recipient rule, so who gets it is worked out per step.
            recips = (await eng.resolve_recipients(s, org, seq, [enrolment], cache, step=steps[i])).get(enrolment.unit_key)
            upcoming.append({
                "step": i, "step_name": steps[i].get("name"),
                "due_at": _iso(val) if kind == "at" else None,
                "skip_reason": val if kind == "skip" else None,
                "template": tpl.name if tpl else None, "matched_segment": seg_name,
                "recipient_mode": eng.step_recipient_rule(seq, steps[i])[0],
                "to": [{"name": c.name, "email": c.email} for c in (recips.contacts if recips else [])],
                "to_note": recips.note if recips else None,
            })
            if i == enrolment.next_step and kind == "at":
                sim.last_step_at = val
    return {
        "enrolment": {
            "id": str(enrolment.id), "club": enrolment.label, "status": enrolment.status,
            "enrolled_at": _iso(enrolment.enrolled_at), "end_reason": enrolment.end_reason,
            "entry_criteria": enrolment.entry_criteria or {}, "cycle": enrolment.cycle or None,
            "hold_reason": enrolment.hold_reason,
            "marketing_club_id": str(enrolment.marketing_club_id) if enrolment.marketing_club_id else None,
        },
        "events": [_event_out(x, deliv) for x in evs],
        "upcoming": upcoming,
    }


async def contact_history(s: AsyncSession, org, contact: CommsContact) -> dict:
    """Everything any campaign has done for one contact, newest first, across campaigns. Matched
    on the contact id and, for a contact that was re-created, on the address."""
    evs = (await s.execute(
        select(V, CommsSequence.name)
        .join(CommsSequence, CommsSequence.id == V.sequence_id)
        .where(V.organisation_id == org.id,
               or_(V.contact_id == contact.id, func.lower(V.email) == func.lower(contact.email)))
        .order_by(V.created_at.desc()).limit(200))).all()
    deliv = await _delivery_by_recipient(s, [v.recipient_id for v, _ in evs if v.event_type == "sent"])
    return {"events": [{**_event_out(v, deliv), "campaign": name,
                        "sequence_id": str(v.sequence_id), "enrolment_id": str(v.enrolment_id)}
                       for v, name in evs]}


# ─── step and template results ───────────────────────────────────────────────

async def step_report(s: AsyncSession, seq: CommsSequence) -> dict:
    """Per step and per template: clubs reached, emails sent, skipped, failed, and what the provider
    confirmed (delivered, bounced, opened, clicked)."""
    evs = (await s.execute(select(V).where(V.sequence_id == seq.id, V.event_type.in_(ATTEMPT_TYPES)))).scalars().all()
    rids = [x.recipient_id for x in evs if x.recipient_id]
    prov: dict = {}
    if rids:
        for rid, et in (await s.execute(select(EmailEvent.recipient_id, EmailEvent.event_type)
                                        .where(EmailEvent.recipient_id.in_(rids)))).all():
            prov.setdefault(rid, set()).add(et)
    steps = eng.with_step_ids(seq.steps)

    def _sid(x):    # the step an event belongs to: by id, so editing the steps never re-labels history
        return (x.criteria or {}).get("step_id") or (f"legacy-{x.step}" if x.step is not None else None)

    live_ids = {st["id"] for st in steps}
    # Steps that were removed from the campaign keep their results, after the current ones.
    removed: dict = {}
    for x in sorted(evs, key=lambda e: e.created_at or datetime.min.replace(tzinfo=timezone.utc)):
        k = _sid(x)
        if k and k not in live_ids:
            removed[k] = {"id": k, "name": f"{x.step_name or 'Step'} (removed)", "anchor": None, "offset_days": None, "removed": True}
    out = []
    for i, st in enumerate([*steps, *removed.values()]):
        mine = [x for x in evs if _sid(x) == st["id"]]
        tpls: dict = {}
        for x in mine:
            key = str(x.template_id) if x.template_id else None
            t = tpls.setdefault(key, {"template_id": key, "template": x.template_name, "sent": 0, "failed": 0,
                                      "skipped": 0, "delivered": 0, "bounced": 0, "opened": 0, "clicked": 0,
                                      "contacts": set()})
            if x.template_name and not t["template"]:
                t["template"] = x.template_name
            if x.event_type in ("sent", "queued"):
                t["sent"] += 1
                t["contacts"].add(x.contact_id)
                p = prov.get(x.recipient_id, set())
                t["delivered"] += 1 if ("delivery" in p or "open" in p or "click" in p) else 0
                t["bounced"] += 1 if "bounce" in p else 0
                t["opened"] += 1 if "open" in p else 0
                t["clicked"] += 1 if "click" in p else 0
            elif x.event_type == "failed":
                t["failed"] += 1
            elif x.event_type == "skipped":
                t["skipped"] += 1
        out.append({
            "step": i, "name": st.get("name"), "anchor": st.get("anchor"), "offset_days": st.get("offset_days"),
            "removed": bool(st.get("removed")),
            "clubs_reached": len({x.enrolment_id for x in mine}),
            "sent": sum(1 for x in mine if x.event_type in ("sent", "queued")),
            "failed": sum(1 for x in mine if x.event_type == "failed"),
            "skipped": sum(1 for x in mine if x.event_type == "skipped"),
            "unique_contacts": len({x.contact_id for x in mine if x.event_type in ("sent", "queued") and x.contact_id}),
            "templates": [{**{k: v for k, v in t.items() if k != "contacts"}, "unique_contacts": len(t["contacts"])}
                          for t in sorted(tpls.values(), key=lambda t: -t["sent"])],
        })
    return {"steps": out}


# ─── preview before activation ───────────────────────────────────────────────

async def preview(s: AsyncSession, org, seq, *, limit: int = 100, now: Optional[datetime] = None, only_new: bool = False) -> dict:
    """What activating this campaign would do right now: how many clubs qualify, how many contacts
    would get the first email, and per club the recipients, send date and template."""
    now = now or datetime.now(timezone.utc)
    cache: dict = {"__service__": eng.is_service(seq)}
    units = await eng.segment_units(s, org, seq.entry_segment_id, cache)
    if units is None:
        return {"problem": "Choose a saved segment for the campaign to draw clubs from."}
    keys = list(units)
    at_goal, gproblem = await eng.goal_units(s, org, seq, [(k, units[k].club_id) for k in keys], cache)
    qualifying = [k for k in keys if k not in at_goal]
    # "Only new clubs meeting the criteria": the clubs that started qualifying today. Those already qualifying at the
    # start of today are left alone; with no trustworthy start-of-day record, everyone who qualifies now is.
    basis = None
    left_alone = 0
    if only_new and seq.schedule_mode == "rolling":
        from app.services import comms_entry_snapshots as snaps
        base_keys, basis = await snaps.baseline_for(s, seq, units, now)
        left_set = set(base_keys)
        left_alone = sum(1 for k in qualifying if k in left_set)
        qualifying = [k for k in qualifying if k not in left_set]
    already = set()
    if getattr(seq, "id", None) is not None and seq.schedule_mode == "rolling":
        already = set((await s.execute(select(E.unit_key).where(E.sequence_id == seq.id, E.cycle == ""))).scalars().all())
    sims = [SimpleNamespace(unit_key=k, marketing_club_id=units[k].club_id, anchor_contact_id=units[k].contact_id,
                            enrolled_at=now, last_step_at=None) for k in qualifying]
    first_step = (seq.steps or [None])[0]
    recips = await eng.resolve_recipients(s, org, seq, sims, cache, step=first_step)   # the first email's rule
    windows = await eng._windows_for_units(s, [units[k].club_id for k in qualifying], now)
    club_ids = [units[k].club_id for k in qualifying if units[k].club_id]
    org_of = {}
    if club_ids:
        org_of = {cid: oid for cid, oid in (await s.execute(
            select(MarketingClub.id, MarketingClub.existing_org_id).where(MarketingClub.id.in_(club_ids)))).all()}
    steps = seq.steps or []
    to_enrol = [k for k in qualifying if k not in already]
    trial_ended = sum(1 for k in to_enrol
                      if (w := windows.get(org_of.get(units[k].club_id))) is not None and w.expired)
    contacts_total = sum(len(recips[k].contacts) for k in qualifying)
    no_recipient = sum(1 for k in qualifying if not recips[k].contacts)
    # A recurring campaign picks its clubs afresh at each run, so its dates are relative to a run that
    # has not happened yet; only a rolling one has dates to show.
    step_plan = (await _step_plan(s, org, seq, [x for x in sims if x.unit_key not in already], recips, units,
                                  windows, org_of, now, cache)) if seq.schedule_mode == "rolling" else []
    rows = []
    for sim in sims[:limit]:
        u = units[sim.unit_key]
        r = recips[sim.unit_key]
        w = windows.get(org_of.get(u.club_id))
        row = {"unit_key": sim.unit_key, "club": u.label, "already_enrolled": sim.unit_key in already,
               "recipients": [{"name": c.name, "email": c.email} for c in r.contacts],
               "not_emailable": [{"name": c.name, "email": c.email, "reason": why} for c, why in r.dropped],
               "note": r.note, "fallback": r.fallback, "send_at": None, "step": None, "template": None, "matched_segment": None,
               "trial_days_left": (club_trial_window.days_left(w.ends_at, now) if (w is not None and w.ends_at) else None)}
        if steps:
            kind, val = eng.compute_due(seq, steps[0], sim, w, now)
            variant, tpl, seg_name, _p = await eng.choose_variant(s, org, steps[0], sim.unit_key, cache)
            row.update(step=steps[0].get("name"), template=tpl.name if tpl else None, matched_segment=seg_name,
                       send_at=_iso(val) if kind == "at" else None,
                       note=(val if kind == "skip" else row["note"]) or (None if tpl else "No template row matches this club."))
        rows.append(row)
    return {
        "clubs_qualify": len(keys), "already_at_goal": len(at_goal),
        "clubs_to_enrol": len(to_enrol),
        # Clubs that would start the sequence although their trial has already finished: the usual
        # sign of an entry segment that describes history ("started a trial") instead of now.
        "trial_ended_clubs": trial_ended,
        "clubs_with_recipients": len(qualifying) - no_recipient, "clubs_without_recipients": no_recipient,
        "contacts_first_email": contacts_total, "step_plan": step_plan,
        # Which clubs "only new" would join: "start_of_today" (the clubs that started qualifying today), or
        # "activation_moment" when there is no start-of-day record for this segment and everyone qualifying is left alone.
        "only_new": bool(only_new), "enrol_basis": basis, "left_alone": left_alone,
        "shown": len(rows), "rows": rows, "problem": gproblem,
    }


async def _step_plan(s, org, seq, sims, recips, units, windows, org_of, now, cache) -> list:
    """For each step: how many clubs and contacts would get an email, on which dates, which templates,
    and how many clubs would skip it (and why), if the clubs that would be enrolled today were enrolled
    right now. Built from the engine's own ``compute_due`` and ``choose_variant``, so it matches what
    would be sent. A step already due goes out on the first pass, so its date is today. A step that
    follows the previous step counts from when that one goes out (a skipped step does not move it)."""
    steps = seq.steps or []
    tz = eng._tz(seq.timezone)
    sims = list(sims)
    base = {x.unit_key: now for x in sims}          # when the club last had a step go out
    by_rule: dict = {}                               # one resolution per distinct recipient rule
    plan = []
    for i, st in enumerate(steps):
        mode, roles = eng.step_recipient_rule(seq, st)
        rule = (mode, tuple(roles))
        if rule not in by_rule:
            by_rule[rule] = recips if i == 0 else await eng.resolve_recipients(s, org, seq, sims, cache, step=st)
        step_recips = by_rule[rule]
        dates: dict = {}
        tpls: dict = {}
        skips: dict = {}
        clubs = contacts = no_tpl = no_recipient = 0
        for sim in sims:
            r = step_recips[sim.unit_key]
            w = windows.get(org_of.get(units[sim.unit_key].club_id))
            probe = SimpleNamespace(unit_key=sim.unit_key, marketing_club_id=sim.marketing_club_id,
                                    anchor_contact_id=sim.anchor_contact_id, enrolled_at=now,
                                    last_step_at=base[sim.unit_key] if i else None)
            kind, val = eng.compute_due(seq, st, probe, w, now)
            if kind != "at":
                skips[val] = skips.get(val, 0) + 1
                continue
            _v, tpl, _seg, _p = await eng.choose_variant(s, org, st, sim.unit_key, cache)
            if tpl is None:
                no_tpl += 1
                continue
            when = max(val, now)
            base[sim.unit_key] = when
            if not r.contacts:
                no_recipient += 1
                continue
            clubs += 1
            contacts += len(r.contacts)
            day = when.astimezone(tz).date().isoformat()
            d = dates.setdefault(day, {"date": day, "first_at": when, "clubs": 0, "contacts": 0})
            d["first_at"] = min(d["first_at"], when)
            d["clubs"] += 1
            d["contacts"] += len(r.contacts)
            t = tpls.setdefault(tpl.name, {"template": tpl.name, "clubs": 0, "contacts": 0})
            t["clubs"] += 1
            t["contacts"] += len(r.contacts)
        plan.append({
            "step": i, "name": st.get("name"), "anchor": st.get("anchor"), "offset_days": st.get("offset_days"),
            "recipient_mode": mode, "recipient_roles": list(roles),
            "clubs": clubs, "contacts": contacts, "clubs_skipped": sum(skips.values()),
            "clubs_no_template": no_tpl, "clubs_no_recipient": no_recipient,
            "skip_reasons": [{"reason": k, "clubs": v} for k, v in sorted(skips.items(), key=lambda kv: -kv[1])],
            "dates": [{**d, "first_at": _iso(d["first_at"])} for d in sorted(dates.values(), key=lambda d: d["date"])],
            "templates": sorted(tpls.values(), key=lambda t: -t["clubs"]),
        })
    return plan


async def segment_summary(s: AsyncSession, org, segment_id, *, now: Optional[datetime] = None,
                          service: bool = False) -> dict:
    """What choosing this segment as a campaign's entry segment would qualify, right now: clubs, the
    contacts reachable by email in them (the same gate as every audience), and how many of those
    clubs are in a running trial, have a finished one, or have none."""
    now = now or datetime.now(timezone.utc)
    units = await eng.segment_units(s, org, segment_id, {}, service=service)
    if units is None:
        return {"problem": "That segment no longer exists."}
    club_ids = [u.club_id for u in units.values() if u.club_id]
    windows = await eng._windows_for_units(s, club_ids, now)
    org_of = {}
    if club_ids:
        org_of = {cid: oid for cid, oid in (await s.execute(
            select(MarketingClub.id, MarketingClub.existing_org_id).where(MarketingClub.id.in_(club_ids)))).all()}
    in_trial = ended = 0
    for u in units.values():
        if not u.club_id:
            continue
        w = windows.get(org_of.get(u.club_id))
        if w is None:
            continue
        in_trial += 1 if w.in_trial else 0
        ended += 1 if w.expired else 0
    return {"clubs": len(units), "contacts": sum(len(u.contacts) for u in units.values()),
            "clubs_in_trial": in_trial, "clubs_trial_ended": ended}


# ─── the campaign log ────────────────────────────────────────────────────────

#: What the log's Result filter offers. "sending" is an email written to the log but not yet handed to the provider.
LOG_RESULTS = ("sent", "failed", "skipped")
LOG_MAX_EXPORT = 50000


#: The log is always read in Perth, Western Australia time (BetterCricket's home time), whatever time zone the
#: campaign's own send times use. Dates, day headings, times and the CSV all follow it.
LOG_TZ_NAME = "Australia/Perth"


def _day_bounds(seq, date_from: str, date_to: str):
    """``(start, end)`` UTC instants for a date range read as calendar days in Perth time, so "9 Dec" means
    the Perth day. ``end`` is exclusive. Either may be None. A malformed date raises ValueError, which the
    route turns into a 422."""
    from datetime import date, time, timedelta
    tz = eng._tz(LOG_TZ_NAME)
    start = end = None
    if date_from:
        start = datetime.combine(date.fromisoformat(date_from), time.min, tzinfo=tz).astimezone(timezone.utc)
    if date_to:
        end = datetime.combine(date.fromisoformat(date_to) + timedelta(days=1), time.min, tzinfo=tz).astimezone(timezone.utc)
    return start, end


def _log_query(seq, *, date_from="", date_to="", club="", contact="", template="", segment="", step="", result=""):
    """The one query behind the log, the totals, the facets and the CSV, so they can never disagree.
    One row per attempt at one contact: an email sent, one that failed, or one a step skipped."""
    entry_seg = E.entry_criteria["segment"].astext
    row_seg = V.criteria["matched_segment"].astext
    q = (select(V, E.label, E.marketing_club_id, entry_seg.label("entry_segment"))
         .join(E, E.id == V.enrolment_id)
         .where(V.sequence_id == seq.id, V.event_type.in_(ATTEMPT_TYPES)))
    if result:
        q = q.where(V.event_type.in_(("sent", "queued")) if result == "sent" else V.event_type == result)
    start, end = _day_bounds(seq, date_from, date_to)
    if start is not None:
        q = q.where(V.created_at >= start)
    if end is not None:
        q = q.where(V.created_at < end)
    if (club or "").strip():
        q = q.where(E.label.ilike(f"%{club.strip()}%"))
    if (contact or "").strip():
        like = f"%{contact.strip()}%"
        q = q.where(or_(V.email.ilike(like), V.contact_name.ilike(like)))
    if (template or "").strip():
        q = q.where(V.template_name == template.strip())
    if (segment or "").strip():
        # The segment that chose the template row, or the entry segment the club came in through.
        q = q.where(or_(row_seg == segment.strip(), entry_seg == segment.strip()))
    if (step or "").strip():
        q = q.where(V.step_name == step.strip())
    return q


def _log_row(ev, club, club_id, entry_segment, deliv) -> dict:
    kind = {"queued": "sending"}.get(ev.event_type, ev.event_type)
    crit = ev.criteria or {}
    return {
        "id": str(ev.id), "at": _iso(ev.created_at), "enrolment_id": str(ev.enrolment_id),
        "club": club, "marketing_club_id": str(club_id) if club_id else None,
        "contact_id": str(ev.contact_id) if ev.contact_id else None,
        "contact_name": ev.contact_name, "email": ev.email,
        "step": ev.step, "step_name": ev.step_name,
        "template_id": str(ev.template_id) if ev.template_id else None, "template": ev.template_name,
        # The segment row that chose this template (null: the step's default row), and the entry segment.
        "segment": crit.get("matched_segment"), "entry_segment": entry_segment,
        "recipient_rule": crit.get("recipient_rule"),
        # The type the campaign had when this email was decided (it can be changed later), and the sentence saying
        # why a Marketing email went to someone other than the person the rule chose.
        "campaign_type": crit.get("campaign_type") or "marketing",
        "recipient_fallback": crit.get("recipient_fallback"),
        "result": kind, "reason": ev.reason,
        "delivery": (deliv.get(ev.recipient_id) or "sent") if ev.event_type == "sent" else None,
    }


async def campaign_log(s: AsyncSession, seq: CommsSequence, *, limit: int = 50, offset: int = 0, **filters) -> dict:
    """A searchable log of every email attempt in one campaign, newest first. Filters (all optional, all
    combinable): ``date_from`` / ``date_to`` (campaign-time-zone days, inclusive), ``club``, ``contact``
    (name or email), ``template``, ``segment`` (the row's segment or the entry segment), ``step``, ``result``.
    Returns the page of rows, the totals for the WHOLE filtered set, and the facets the dropdowns offer."""
    base = _log_query(seq, **filters)
    sub = base.with_only_columns(V.id, V.event_type, V.enrolment_id, V.email).order_by(None).subquery()
    tot = (await s.execute(select(
        func.count(),
        func.count().filter(sub.c.event_type.in_(("sent", "queued"))),
        func.count().filter(sub.c.event_type == "failed"),
        func.count().filter(sub.c.event_type == "skipped"),
        func.count(distinct(sub.c.enrolment_id)),
        func.count(distinct(func.lower(sub.c.email))).filter(sub.c.email.isnot(None)),
    ).select_from(sub))).one()
    rows = (await s.execute(base.order_by(V.created_at.desc(), V.id).limit(limit).offset(offset))).all()
    deliv = await _delivery_by_recipient(s, [r[0].recipient_id for r in rows if r[0].event_type == "sent"])
    return {
        "total": int(tot[0]), "limit": limit, "offset": offset,
        "totals": {"sent": int(tot[1]), "failed": int(tot[2]), "skipped": int(tot[3]),
                   "clubs": int(tot[4]), "contacts": int(tot[5])},
        "timezone": LOG_TZ_NAME,
        "rows": [_log_row(ev, club, cid, eseg, deliv) for ev, club, cid, eseg in rows],
        "facets": await log_facets(s, seq),
    }


async def log_facets(s: AsyncSession, seq: CommsSequence) -> dict:
    """The names the log's dropdowns offer, from what this campaign has actually done."""
    scope = (V.sequence_id == seq.id, V.event_type.in_(ATTEMPT_TYPES))
    templates = (await s.execute(select(V.template_name).where(*scope, V.template_name.isnot(None))
                                 .group_by(V.template_name).order_by(V.template_name))).scalars().all()
    steps = (await s.execute(select(V.step, V.step_name).where(*scope, V.step_name.isnot(None))
                             .group_by(V.step, V.step_name).order_by(V.step))).all()
    row_segs = (await s.execute(select(V.criteria["matched_segment"].astext).where(*scope).distinct())).scalars().all()
    entry_segs = (await s.execute(select(E.entry_criteria["segment"].astext).where(E.sequence_id == seq.id).distinct())).scalars().all()
    return {"templates": list(templates), "steps": list(dict.fromkeys(n for _, n in steps)),
            "segments": sorted({x for x in (*row_segs, *entry_segs) if x}, key=str.lower)}


async def campaign_log_csv(s: AsyncSession, seq: CommsSequence, **filters) -> str:
    """The same filtered log as a CSV, in Perth time. Cells that a spreadsheet would read as a
    formula are quoted with a leading apostrophe. Times are Perth time."""
    import csv
    import io
    tz = eng._tz(LOG_TZ_NAME)
    base = _log_query(seq, **filters)
    rows = (await s.execute(base.order_by(V.created_at.desc(), V.id).limit(LOG_MAX_EXPORT))).all()
    deliv = await _delivery_by_recipient(s, [r[0].recipient_id for r in rows if r[0].event_type == "sent"])

    def safe(v):
        v = "" if v is None else str(v)
        return "'" + v if v[:1] in ("=", "+", "-", "@", "\t", "\r") else v

    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Date", "Time", "Club", "Contact", "Email", "Step", "Template", "Segment (template row)",
                "Entry segment", "Type", "Result", "Delivery", "Reason"])
    for ev, club, cid, eseg in rows:
        r = _log_row(ev, club, cid, eseg, deliv)
        local = ev.created_at.astimezone(tz)
        w.writerow([safe(x) for x in (local.strftime("%Y-%m-%d"), local.strftime("%H:%M"), r["club"], r["contact_name"], r["email"],
                                      r["step_name"], r["template"], r["segment"] or "", r["entry_segment"] or "",
                                      "Service" if r["campaign_type"] == "service" else "Marketing", r["result"],
                                      r["delivery"] or "", r["reason"])])
    return buf.getvalue()


# ─── clubs the campaign can never reach ──────────────────────────────────────

async def unreachable(s: AsyncSession, org, seq, *, limit: int = 200) -> dict:
    """Clubs (or club-less contacts) the entry segment matches, with nobody who can be emailed.

    A segment only ever lists people the campaign may email, so a club whose only matching contacts have
    unsubscribed, bounced or are suppressed never enters the campaign and nothing is logged against it. This is the
    other half of that picture: the entry rule is read WITHOUT the send gate, and every club it matches but the gated
    reading drops is listed with the reason. It never decides a send.

    Reasons: ``only_contact_unsubscribed`` (the club has one contact and they have unsubscribed, so there is nobody
    else to fall back to) and ``nobody_reachable`` (every matching contact has unsubscribed or cannot be emailed).
    A Service campaign does not count the marketing unsubscribe, so it lists only addresses that cannot be written to."""
    service = eng.is_service(seq)
    if not seq.entry_segment_id:
        return {"count": 0, "shown": 0, "rows": [], "service": service, "problem": "No entry segment is chosen."}
    cache: dict = {"__service__": service}
    gated = await eng.segment_units(s, org, seq.entry_segment_id, cache)
    everyone = await eng.segment_units(s, org, seq.entry_segment_id, cache, everyone=True)
    if gated is None or everyone is None:
        return {"count": 0, "shown": 0, "rows": [], "service": service, "problem": "That segment no longer exists."}
    missing = [k for k in everyone if k not in gated]
    club_ids = [everyone[k].club_id for k in missing if everyone[k].club_id]
    totals: dict = {}
    if club_ids:
        totals = {cid: n for cid, n in (await s.execute(
            select(CommsContact.marketing_club_id, func.count()).where(
                CommsContact.organisation_id == org.id, CommsContact.marketing_club_id.in_(club_ids),
                *comms_segments._not_removed_person()).group_by(CommsContact.marketing_club_id))).all()}
    rows = []
    for k in missing:
        u = everyone[k]
        details = [{"name": c.name, "email": c.email, "why": eng._why_unsendable(c, service)} for c in u.contacts]
        everyone_unsub = all(eng.is_unsubscribed(c) for c in u.contacts)
        only_one = (totals.get(u.club_id, len(u.contacts)) if u.club_id else 1) == 1 and len(u.contacts) == 1
        if only_one and everyone_unsub and not service:
            code, text = "only_contact_unsubscribed", "The only contact has unsubscribed, so there is nobody else to email."
        else:
            code, text = "nobody_reachable", "Every contact has unsubscribed or cannot be emailed."
            if service:
                text = "Every contact is bounced, suppressed or excluded, so nobody can be emailed."
        rows.append({"unit_key": k, "club": u.label, "marketing_club_id": str(u.club_id) if u.club_id else None,
                     "reason_code": code, "reason": text, "contacts": details})
    rows.sort(key=lambda r: (r["club"] or "").lower())
    by_code: dict = {}
    for r in rows:
        by_code[r["reason_code"]] = by_code.get(r["reason_code"], 0) + 1
    return {"count": len(rows), "shown": min(len(rows), limit), "rows": rows[:limit], "by_reason": by_code,
            "service": service, "problem": None}
