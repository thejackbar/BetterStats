"""BetterComms Campaigns: the automated email sequence engine.

A Campaign (``CommsSequence``) connects things that already exist: a saved Segment decides which
clubs qualify, a recipient rule decides which of the club's contacts are emailed, and each step
sends an existing Template. This module enrols clubs, works out when each step is due, re-checks
the rules before every send, sends through the same path the Emails screen uses, and writes an
audit trail of everything it did or chose not to do.

Super admin and the BetterCricket outreach org only (the router enforces it; ``run_sequence``
refuses any other org as well).

The rules this file is built on:

* **The unit is a club.** A segment resolves to contacts; contacts that belong to a Clubs
  Directory club are grouped into one enrolment per club (``club:<id>``), a contact with no club
  is its own unit (``contact:<id>``). The club is what qualifies, reaches the goal and keeps its
  place in the sequence. Who is emailed is decided afresh at every step, so "the current Primary
  Club Admin" is whoever holds the role when the step goes out.
* **Entry is a moment, not a membership.** A club that qualifies is enrolled once and then keeps
  its place whatever the segment says afterwards ("the 14-day condition governs entry").
* **Trial steps follow the club's current trial end.** A step anchored to the trial is computed
  from the live window at every tick and never stored, so extending a trial moves its pending
  reminders. The same ``club_trial_window.days_left`` (calendar days in Perth) the segment and ``{{trial_days_left}}``
  read decides, so "7 days left" means the figure the email prints. A trial step whose day has
  gone by is skipped with the reason, never sent late.
* **Nothing is sent without re-checking.** Before every send: campaign still active, goal not
  reached, recipient still sendable (``comms_segments.sendable_where``, the one definition), a
  template chosen by the variant rules. Every "no" is recorded with its reason.
* **Advance first, then send.** The enrolment moves to its next step in the same commit that
  queues the recipient rows, so a crash between the two can never send a step twice. A row left
  ``queued`` is marked failed ("interrupted"), never retried.
* **The console provider is not a send.** With no live provider the tick records that and does
  nothing else.
"""
from __future__ import annotations

import asyncio
import logging
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from types import SimpleNamespace
from typing import Optional
from zoneinfo import ZoneInfo

from sqlalchemy import delete, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import (
    ClubMembership, CommsCampaign, CommsContact, CommsRecipient, CommsSegment,
    CommsSegmentMember, CommsSequence, CommsSequenceBaseline, CommsSequenceEnrolment,
    CommsSequenceEvent, CommsTemplate, MarketingClub, Organisation, OrgModuleSubscription, User,
    async_session_maker,
)
from app.services import club_page_images, club_trial_signup, club_trial_window, comms_limits, comms_segments
from app.services.marketing_org import org_is_outreach
from app.services.send_rate_limiter import send_limiter

logger = logging.getLogger(__name__)

# ─── vocabulary ──────────────────────────────────────────────────────────────

GOAL_KINDS = ("none", "paid_module", "segment")
#: What a campaign is for. Marketing respects the marketing unsubscribe; Service is functional email about the person's
#: own account or trial, with no promotion, and ignores it. See ``is_service`` and ``comms_segments.service_where``.
CATEGORIES = ("marketing", "service")
RECIPIENT_MODES = ("primary_admin", "club_admins", "all_contacts", "segment_contacts", "roles")
SCHEDULE_MODES = ("rolling", "recurring")
FREQUENCIES = ("daily", "weekly", "fortnightly", "monthly")
ANCHORS = ("enrolment", "previous_step", "trial_end", "trial_end_after")
STATUSES = ("draft", "active", "paused", "ended")

#: How often an active rolling campaign looks for newly qualifying clubs. The tick itself runs more
#: often (to send what is due); resolving a segment is the dear part, so it is throttled.
SCAN_EVERY = timedelta(minutes=30)
#: A recipient row still ``queued`` this long after the tick that made it was cut off mid-send.
INTERRUPTED_AFTER = timedelta(minutes=30)
MAX_STEPS = 30
DEFAULT_TZ = "Australia/Perth"
#: The ``cycle`` of a rolling campaign's enrolment made because the club registered again after its
#: trial lapsed. A rolling campaign otherwise holds one enrolment per club with cycle ``""``; the unique
#: key (sequence, club, cycle) needs a second value for the fresh start. Followed by the Perth date. Its
#: sends are filed under their own Emails-screen row too: a recipient row is unique per email address per
#: campaign email, so the club's second welcome cannot join the first one's row.
REREGISTERED_CYCLE = "registered again "


def is_reregistration(cycle: Optional[str]) -> bool:
    return bool(cycle) and cycle.startswith(REREGISTERED_CYCLE)

SEND_CONCURRENCY = 6


# ─── definition validation ───────────────────────────────────────────────────

def _uuid_or_none(raw) -> Optional[uuid.UUID]:
    try:
        return uuid.UUID(str(raw))
    except (ValueError, TypeError, AttributeError):
        return None


def parse_send_time(raw) -> Optional[time]:
    m = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*", str(raw or ""))
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2))
    if h > 23 or mi > 59:
        return None
    return time(h, mi)


def _tz(name: Optional[str]) -> ZoneInfo:
    try:
        return ZoneInfo(name or DEFAULT_TZ)
    except Exception:  # noqa: BLE001 - an unknown zone name must not stop a send
        return ZoneInfo(DEFAULT_TZ)


_STEP_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,40}$")


def with_step_ids(steps) -> list[dict]:
    """The steps with a stable ``id`` on every one. A campaign saved before steps had ids reads as
    ``legacy-0``, ``legacy-1`` ...: deterministic, so the first save that stores them keeps every
    club's place. The engine moves clubs by id, never by position, so a step can be added, removed or
    reordered under a running campaign without anybody being resent or skipped."""
    return [{**st, "id": st.get("id") or f"legacy-{i}"} for i, st in enumerate(steps or []) if isinstance(st, dict)]


def step_id_at(steps, index) -> Optional[str]:
    """The id of the step at ``index`` (``legacy-N`` when it has none yet), or None out of range."""
    if index is None or not isinstance(index, int) or index < 0 or index >= len(steps or []):
        return None
    return (steps[index] or {}).get("id") or f"legacy-{index}"


def remap_next_step(old_ids: list, new_ids: list, i: int, had: frozenset = frozenset()) -> int:
    """Where a club that was waiting for step ``i`` of ``old_ids`` waits after the steps become ``new_ids``.

    ``had`` is every step id the club has already had an attempt at (sent, failed or skipped), read from its
    history, because reordering can put a step it has had after one it has not. A club is never sent a step
    twice and never goes backwards.

    * Its waiting step still exists: it follows that step, wherever it moved. Steps inserted before it
      are NOT sent to this club.
    * Its waiting step was removed: it takes the next step that was after it and still exists.
    * Nothing after it survives: the first brand new step that sits after the steps it has already had,
      else the end of the sequence, where it is completed on the next run.
    """
    if i >= len(old_ids):
        return len(new_ids)
    gone = set(old_ids[:i]) | set(had)
    if old_ids[i] in new_ids and old_ids[i] not in had:
        return new_ids.index(old_ids[i])
    for later in old_ids[i + 1:]:
        if later in new_ids and later not in gone:
            return new_ids.index(later)
    done = [new_ids.index(x) for x in gone if x in new_ids]
    last_done = max(done) if done else -1
    fresh = [j for j, x in enumerate(new_ids) if x not in old_ids and j > last_done]
    return min(fresh) if fresh else len(new_ids)


def clean_steps(raw) -> list[dict]:
    """The steps as stored: only known keys, junk dropped, ids as strings. Every step keeps the
    ``id`` it came with (a new step is given one), so a saved campaign's steps stay the same steps."""
    out = []
    seen_ids: set = set()
    for i, st in enumerate(raw or []):
        if not isinstance(st, dict):
            continue
        variants = []
        for v in (st.get("variants") or []):
            if not isinstance(v, dict):
                continue
            tid = _uuid_or_none(v.get("template_id"))
            sid = _uuid_or_none(v.get("segment_id")) if v.get("segment_id") else None
            variants.append({
                "template_id": str(tid) if tid else None,
                "segment_id": str(sid) if sid else None,
                "subject": (str(v.get("subject")).strip() or None) if v.get("subject") else None,
            })
        try:
            offset = max(0, min(365, int(st.get("offset_days") or 0)))
        except (TypeError, ValueError):
            offset = 0
        # Who gets THIS email. Absent (None) means "the campaign's default", which is also what every
        # campaign saved before steps had their own rule keeps doing.
        mode = st.get("recipient_mode") if st.get("recipient_mode") in RECIPIENT_MODES else None
        roles = sorted({str(r).strip() for r in (st.get("recipient_roles") or []) if str(r).strip()}) if mode == "roles" else []
        sid = st.get("id") if isinstance(st.get("id"), str) and _STEP_ID_RE.match(st.get("id")) else None
        if not sid or sid in seen_ids:      # a copied step must not share its original's id
            sid = uuid.uuid4().hex[:12]
        seen_ids.add(sid)
        out.append({
            "id": sid,
            "name": (str(st.get("name") or "").strip() or f"Step {i + 1}")[:120],
            "anchor": st.get("anchor") if st.get("anchor") in ANCHORS else "enrolment",
            "offset_days": offset,
            "recipient_mode": mode,
            "recipient_roles": roles,
            "variants": variants,
        })
    return out[:MAX_STEPS]


def validate_definition(d: dict) -> list[str]:
    """Human-readable problems that stop a campaign being saved or activated. ``d`` is the
    cleaned definition (name, steps, ...). Empty list means it is sound."""
    errs = []
    if not (d.get("name") or "").strip():
        errs.append("Give the campaign a name.")
    if d.get("goal_kind") not in GOAL_KINDS:
        errs.append("Choose what ends the campaign for a club: nothing, a paid module, or a segment.")
    if d.get("goal_kind") == "segment" and not d.get("goal_segment_id"):
        errs.append("Pick the segment that counts as reaching the goal.")
    if d.get("recipient_mode") not in RECIPIENT_MODES:
        errs.append("Choose who at the club receives the emails.")
    if d.get("recipient_mode") == "roles" and not d.get("recipient_roles"):
        errs.append("Pick at least one contact role to email.")
    if d.get("schedule_mode") not in SCHEDULE_MODES:
        errs.append("Choose a schedule.")
    if parse_send_time(d.get("send_time")) is None:
        errs.append("Send time must look like 09:00.")
    if d.get("schedule_mode") == "recurring":
        rec = d.get("recurrence") or {}
        if rec.get("frequency") not in FREQUENCIES:
            errs.append("A recurring campaign needs a frequency.")
        if rec.get("frequency") == "monthly":
            try:
                if not 1 <= int(rec.get("day_of_month")) <= 28:
                    raise ValueError
            except (TypeError, ValueError):
                errs.append("Pick a day of the month from 1 to 28.")
        if rec.get("frequency") in ("weekly", "fortnightly"):
            try:
                if not 0 <= int(rec.get("weekday")) <= 6:
                    raise ValueError
            except (TypeError, ValueError):
                errs.append("Pick the day of the week.")
    steps = d.get("steps") or []
    if not steps:
        errs.append("Add at least one email step.")
    for i, st in enumerate(steps):
        label = st.get("name") or f"Step {i + 1}"
        if not st.get("variants"):
            errs.append(f"{label}: choose a template.")
        for v in st.get("variants") or []:
            if not v.get("template_id"):
                errs.append(f"{label}: every row needs a template.")
        if st.get("recipient_mode") == "roles" and not st.get("recipient_roles"):
            errs.append(f"{label}: pick at least one contact role to email.")
        if st.get("anchor") == "previous_step" and i == 0:
            errs.append(f"{label}: the first step cannot be timed from a previous step.")
        # A segment row with no default row beneath it is allowed (it means "only these clubs");
        # the engine records the skip with its reason.
    return errs


# ─── time ────────────────────────────────────────────────────────────────────

def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _local_instant(day: date, at: time, tz: ZoneInfo) -> datetime:
    return datetime.combine(day, at, tzinfo=tz).astimezone(timezone.utc)


def compute_due(seq, step: dict, enrol, window, now: datetime) -> tuple[str, object]:
    """When one step is due. ``("at", datetime)`` or ``("skip", reason)``.

    An enrolment-anchored step with 0 days goes out at the send time on the day the club joined, or straight away
    the same day if that time has already passed. ``window`` is the club's ``TrialWindow`` or None. Trial steps are worked out from it live, so a
    trial extended after enrolment moves them; they are never written down.
    """
    tz = _tz(seq.timezone)
    at = parse_send_time(seq.send_time) or time(9, 0)
    anchor = step.get("anchor") or "enrolment"
    offset = int(step.get("offset_days") or 0)

    if anchor in ("enrolment", "previous_step"):
        base = _aware(enrol.enrolled_at)
        if anchor == "previous_step" and enrol.last_step_at is not None:
            base = _aware(enrol.last_step_at)
        if offset == 0 and anchor == "enrolment":
            # The first email, "0 days after the club joins": at the campaign's send time on the day the club
            # joined if that time is still ahead. If the send time has already passed, the club still gets it TODAY,
            # straight away (the next pass), and a step whose email needs data that is not ready yet, such as the
            # picture of the club's home page, is held for that data rather than pushed to tomorrow
            # (``club_page_images.should_hold``, which counts from this due time).
            day = base.astimezone(tz).date()
            cand = _local_instant(day, at, tz)
            return "at", (cand if cand > base else base)
        if offset == 0:
            # "0 days after the previous email": straight after it, as before.
            return "at", base
        day = base.astimezone(tz).date() + timedelta(days=offset)
        return "at", _local_instant(day, at, tz)

    # Trial anchored.
    if window is None or window.ends_at is None or window.open_ended or not window.has_trial:
        return "skip", "The club has no dated trial to count from."
    ends = window.ends_at
    if anchor == "trial_end":
        left = club_trial_window.days_left(ends, now)
        if left is not None and left < offset:
            return "skip", (f"This step was for {offset} days left and the club has "
                            f"{max(left, 0) if left >= 0 else 'no'} days left, so the day has passed.")
        # The day the club's figure reads `offset` is the Perth date `offset` days before the end
        # date, so the step goes out at the send time on that date and the number the email prints
        # equals `offset` (the same Perth calendar count the segment uses). A send time that would
        # land after the trial has already finished that day is skipped, never sent late.
        day = ends.astimezone(club_trial_window.TRIAL_TZ).date() - timedelta(days=offset)
        cand = _local_instant(day, at, tz)
        if cand >= ends:
            return "skip", "The trial ends before this step's send time on its day."
        return "at", cand
    # trial_end_after
    t0 = ends + timedelta(days=offset)
    cand = _local_instant(t0.astimezone(tz).date(), at, tz)
    if cand < t0:
        cand = _local_instant(t0.astimezone(tz).date() + timedelta(days=1), at, tz)
    return "at", cand


def due_cycle(seq, now: datetime) -> Optional[tuple[str, datetime]]:
    """For a recurring campaign: the latest scheduled run that has come due and not yet run, as
    ``(cycle_key, instant)``. Only the LATEST occurrence is ever returned: a campaign that was
    paused for three months does not send three months of newsletters when it resumes. A run
    scheduled before the campaign was activated is never due."""
    rec = seq.recurrence or {}
    freq = rec.get("frequency")
    if freq not in FREQUENCIES or seq.activated_at is None:
        return None
    tz = _tz(seq.timezone)
    at = parse_send_time(seq.send_time) or time(9, 0)
    today = now.astimezone(tz).date()
    cand: Optional[date] = None
    if freq == "daily":
        cand = today
        if _local_instant(cand, at, tz) > now:
            cand -= timedelta(days=1)
    elif freq == "weekly":
        wd = int(rec.get("weekday", 0))
        cand = today - timedelta(days=(today.weekday() - wd) % 7)
        if _local_instant(cand, at, tz) > now:
            cand -= timedelta(days=7)
    elif freq == "fortnightly":
        wd = int(rec.get("weekday", 0))
        act_day = _aware(seq.activated_at).astimezone(tz).date()
        first = act_day + timedelta(days=(wd - act_day.weekday()) % 7)
        if _local_instant(first, at, tz) <= _aware(seq.activated_at):
            first += timedelta(days=7)
        if today < first:
            return None
        cand = first + timedelta(days=((today - first).days // 14) * 14)
        if _local_instant(cand, at, tz) > now:
            cand -= timedelta(days=14)
            if cand < first:
                return None
    elif freq == "monthly":
        dom = max(1, min(28, int(rec.get("day_of_month", 1))))
        cand = date(today.year, today.month, dom)
        if _local_instant(cand, at, tz) > now:
            y, m = (today.year, today.month - 1) if today.month > 1 else (today.year - 1, 12)
            cand = date(y, m, dom)
    instant = _local_instant(cand, at, tz)
    if instant <= _aware(seq.activated_at) or instant > now:
        return None
    key = cand.isoformat()
    if seq.last_cycle == key:
        return None
    return key, instant


# ─── segments → units ────────────────────────────────────────────────────────

@dataclass
class Unit:
    key: str
    club_id: Optional[uuid.UUID]
    contact_id: Optional[uuid.UUID]
    label: str
    contacts: list = field(default_factory=list)   # the entry segment's own contacts in this unit


def unit_key_for(contact) -> str:
    return f"club:{contact.marketing_club_id}" if contact.marketing_club_id else f"contact:{contact.id}"


def is_service(seq) -> bool:
    """True for a Service campaign: functional email, no promotion. It uses ``comms_segments.service_where``
    (the marketing unsubscribe does not stop it) instead of ``sendable_where``. Anything else is Marketing."""
    return (getattr(seq, "category", None) or "marketing") == "service"


async def segment_units(s: AsyncSession, org, segment_id, cache: dict, service: Optional[bool] = None,
                        everyone: bool = False) -> Optional[dict]:
    """``unit_key -> Unit`` for a saved segment, or None when the segment no longer exists (or is
    not this org's). None is a hard stop for the caller: a missing segment must never read as
    "everyone".

    ``service`` picks the send gate the segment is resolved under: a Service campaign's entry segment keeps
    a marketing-unsubscribed contact (it can still be sent a service email). Left as None it follows the
    ``"__service__"`` flag on ``cache``, which a run or a preview sets from the campaign once; the result is
    cached per gate, so a Marketing and a Service campaign never share one answer.

    ``everyone`` skips the send gate altogether and returns every club the entry rule matches, whether or not any
    of its people can be emailed. It exists only for the "cannot be emailed" report; never decide a send from it."""
    sid = _uuid_or_none(segment_id)
    if sid is None:
        return None
    if service is None:
        service = bool(cache.get("__service__"))
    ckey = (sid, bool(service), bool(everyone))
    if ckey in cache:
        return cache[ckey]
    seg = await s.get(CommsSegment, sid)
    if seg is None or seg.organisation_id != org.id:
        cache[ckey] = None
        return None
    static = list((await s.execute(
        select(CommsSegmentMember.contact_id).where(CommsSegmentMember.segment_id == sid))).scalars().all())
    contacts = await comms_segments.resolve_contacts(s, org, seg.definition or {}, static_ids=static,
                                                     service=bool(service), sendable_only=not everyone)
    club_ids = {c.marketing_club_id for c in contacts if c.marketing_club_id}
    names = {}
    if club_ids:
        names = {mid: nm for mid, nm in (await s.execute(
            select(MarketingClub.id, MarketingClub.name).where(MarketingClub.id.in_(club_ids)))).all()}
    units: dict = {}
    for c in contacts:
        k = unit_key_for(c)
        u = units.get(k)
        if u is None:
            label = names.get(c.marketing_club_id) if c.marketing_club_id else (c.name or c.email)
            u = units[k] = Unit(k, c.marketing_club_id, None if c.marketing_club_id else c.id,
                                label or c.email or "", [])
        u.contacts.append(c)
    cache[ckey] = units
    return units


def describe_definition(defn: dict) -> str:
    """The entry rule as a sentence, stored with the enrolment so the history can say what the
    criteria WERE when the club qualified, even after the segment is edited."""
    parts = []
    for r in (defn or {}).get("rules") or []:
        if not isinstance(r, dict) or not r.get("field"):
            continue
        val = r.get("value")
        if isinstance(val, list):
            val = ", ".join(str(v) for v in val)
        parts.append(f"{r.get('field')} {r.get('op') or 'is'} {val}".strip())
    if (defn or {}).get("include_segments"):
        parts.append(f"plus {len(defn['include_segments'])} included segment(s)")
    if (defn or {}).get("exclude_segments"):
        parts.append(f"minus {len(defn['exclude_segments'])} excluded segment(s)")
    return " and ".join(parts) if parts else "every sendable contact"


# ─── goal ────────────────────────────────────────────────────────────────────

async def goal_units(s: AsyncSession, org, seq, units: list[tuple], cache: dict) -> tuple[set, Optional[str]]:
    """Which of ``units`` (``(unit_key, marketing_club_id)``) have reached the campaign goal.
    Returns ``(unit_keys, problem)``; a problem (the goal segment is gone) means "cannot tell",
    which the caller treats as not reached and reports."""
    if seq.goal_kind == "paid_module":
        club_ids = [c for _, c in units if c]
        if not club_ids:
            return set(), None
        paid = (await s.execute(text("""
            SELECT mc.id FROM marketing_clubs mc
            JOIN organisations o ON o.id = mc.existing_org_id
            WHERE mc.id = ANY(CAST(:ids AS uuid[]))
              AND (o.stripe_subscription_id IS NOT NULL
                   OR EXISTS (SELECT 1 FROM org_module_subscriptions m
                              WHERE m.organisation_id = o.id AND m.status = 'active'
                                AND m.billing_source IN ('stripe', 'invoice')))
        """), {"ids": club_ids})).scalars().all()
        paid = set(paid)
        return {k for k, c in units if c in paid}, None
    if seq.goal_kind == "segment":
        gu = await segment_units(s, org, seq.goal_segment_id, cache, service=is_service(seq))
        if gu is None:
            return set(), "The goal segment no longer exists, so goals are not being checked."
        return {k for k, _ in units if k in gu}, None
    return set(), None


#: Why an enrolment ended when its club was archived. Read by the Recipients tab and the Log.
ARCHIVED_REASON = "The club has been archived, so it left the campaign and its remaining emails were cancelled."


async def archived_units(s: AsyncSession, units: list[tuple]) -> set:
    """Which of ``units`` (``(unit_key, marketing_club_id)``) belong to a club that is archived now. Read on every
    pass, so a club archived halfway through a campaign stops at its next email. A club-less contact is never in it."""
    club_ids = [c for _, c in units if c]
    if not club_ids:
        return set()
    gone = set((await s.execute(
        select(MarketingClub.id).where(MarketingClub.id.in_(comms_segments.archived_club_ids()),
                                       MarketingClub.id.in_(club_ids)))).scalars().all())
    return {k for k, c in units if c in gone}


#: Said when a campaign's leave rule points at a segment that has been deleted. Sends are held while it stands:
#: carrying on without the check could email a club the rule was there to take out.
LEAVE_SEGMENT_GONE = ("The \"Leave when\" segment no longer exists, so nothing is being sent. "
                      "Choose another segment or clear the rule in Setup.")


async def leave_units(s: AsyncSession, org, seq, units: list[tuple], cache: dict) -> tuple[set, Optional[str], Optional[str]]:
    """Which of ``units`` (``(unit_key, marketing_club_id)``) match the campaign's optional "Leave when" segment
    now. Returns ``(unit_keys, segment_name, problem)``; no rule is ``(set(), None, None)``.

    Read WITHOUT the send gate (``everyone=True``): the rule decides who is taken out, never who is sent to, and a
    club whose people have all unsubscribed must still be able to leave. A problem means the segment is gone, which
    the caller treats as "hold every send"."""
    sid = getattr(seq, "leave_segment_id", None)
    if sid is None:
        return set(), None, None
    lu = await segment_units(s, org, sid, cache, everyone=True)
    if lu is None:
        return set(), None, LEAVE_SEGMENT_GONE
    seg = await s.get(CommsSegment, sid)
    return {k for k, _ in units if k in lu}, (seg.name if seg else None), None


async def removed_keys(s: AsyncSession, seq) -> set:
    """Clubs a person took out of this campaign by hand. They are never enrolled in it again, by a later scan, a
    new registration or a recurring campaign's next run."""
    return set((await s.execute(select(CommsSequenceEnrolment.unit_key).where(
        CommsSequenceEnrolment.sequence_id == seq.id, CommsSequenceEnrolment.status == "removed"))).scalars().all())


def goal_reason(seq) -> str:
    if seq.goal_kind == "paid_module":
        return "The club has bought a module (live Stripe subscription or an active paid module)."
    if seq.goal_kind == "segment":
        return "The club is now in the goal segment."
    return "Goal reached."


# ─── recipients ──────────────────────────────────────────────────────────────

@dataclass
class Recipients:
    contacts: list = field(default_factory=list)
    dropped: list = field(default_factory=list)   # (contact, reason)
    note: Optional[str] = None
    # Set when the chosen person(s) had unsubscribed and the step went to the club's other people instead.
    # It is the sentence the Log shows beside each email sent this way.
    fallback: Optional[str] = None


def is_unsubscribed(c: CommsContact) -> bool:
    """Opted out of marketing and nothing else. A hard bounce also clears ``subscribed``, so a bounced, complained or
    excluded contact is NOT "unsubscribed": it cannot be emailed whatever it chooses, and it must not trigger the
    fallback or be described as an opt-out."""
    return not c.subscribed and not (c.bounced or c.complained or c.excluded)


def _why_unsendable(c: CommsContact, service: bool = False) -> str:
    if c.bounced:
        return "The address has bounced."
    if c.complained:
        return "The person complained, so the address is suppressed."
    if c.excluded:
        return "Excluded from sending."
    if not c.subscribed and not service:
        return "Unsubscribed."
    return "The address is suppressed."


def step_recipient_rule(seq, step: Optional[dict]) -> tuple[str, list]:
    """``(mode, roles)`` for one step: its own rule when it has one, else the campaign's default."""
    if step and step.get("recipient_mode") in RECIPIENT_MODES:
        return step["recipient_mode"], list(step.get("recipient_roles") or [])
    return seq.recipient_mode, list(seq.recipient_roles or [])


async def resolve_recipients(s: AsyncSession, org, seq, enrolments: list, cache: dict,
                             step: Optional[dict] = None) -> dict:
    """``unit_key -> Recipients`` for a batch of enrolments (or enrolment-like objects with
    ``unit_key``, ``marketing_club_id`` and ``anchor_contact_id``), in a handful of queries.

    Decided fresh each time, which is the point: the current Primary Club Admin is whoever holds
    the role now. Every candidate then passes ``sendable_where``, the one definition of "can be
    sent to"; a candidate who fails it is recorded with the reason rather than silently dropped."""
    out = {e.unit_key: Recipients() for e in enrolments}
    cands: dict = {e.unit_key: [] for e in enrolments}
    club_enrols = [e for e in enrolments if e.marketing_club_id]
    solo = [e for e in enrolments if not e.marketing_club_id and e.anchor_contact_id]
    mode, rule_roles = step_recipient_rule(seq, step)
    service = is_service(seq)

    if solo:
        rows = (await s.execute(select(CommsContact).where(
            CommsContact.organisation_id == org.id,
            CommsContact.id.in_([e.anchor_contact_id for e in solo])))).scalars().all()
        by_id = {c.id: c for c in rows}
        for e in solo:
            c = by_id.get(e.anchor_contact_id)
            if c is not None:
                cands[e.unit_key].append(c)
            else:
                out[e.unit_key].note = "The contact no longer exists."

    if club_enrols:
        club_ids = [e.marketing_club_id for e in club_enrols]
        if mode in ("primary_admin", "club_admins"):
            # Both read the club's admin ACCOUNTS now and match each to its BetterCricket contact
            # by email. "club_admins" is every club_admin (there can be several); "primary_admin"
            # is the one flagged primary.
            only_primary = mode == "primary_admin"
            who = "Primary Club Admin" if only_primary else "Club Admin"
            org_by_club = {cid: oid for cid, oid in (await s.execute(
                select(MarketingClub.id, MarketingClub.existing_org_id)
                .where(MarketingClub.id.in_(club_ids)))).all()}
            org_ids = [o for o in org_by_club.values() if o]
            emails_by_org: dict = {}
            if org_ids:
                for oid, email in (await s.execute(
                        select(ClubMembership.club_id, User.email)
                        .join(User, User.id == ClubMembership.user_id)
                        .where(ClubMembership.club_id.in_(org_ids),
                               ClubMembership.role == "club_admin",
                               *([ClubMembership.is_primary_admin.is_(True)] if only_primary else []))
                        .order_by(User.created_at))).all():
                    if email:
                        emails_by_org.setdefault(oid, []).append(email.strip().lower())
            all_emails = {e for v in emails_by_org.values() for e in v}
            contact_by_email: dict = {}
            if all_emails:
                for c in (await s.execute(select(CommsContact).where(
                        CommsContact.organisation_id == org.id,
                        func.lower(CommsContact.email).in_(all_emails)))).scalars().all():
                    contact_by_email[(c.email or "").lower()] = c
            for e in club_enrols:
                oid = org_by_club.get(e.marketing_club_id)
                if oid is None:
                    out[e.unit_key].note = f"The club has no BetterCricket account, so it has no {who}."
                    continue
                emails = emails_by_org.get(oid) or []
                if not emails:
                    out[e.unit_key].note = f"The club has no {who}."
                    continue
                found = [contact_by_email[m] for m in emails if m in contact_by_email]
                missing = [m for m in emails if m not in contact_by_email]
                if not found:
                    out[e.unit_key].note = (f"The {who} ({emails[0]}) is not on the "
                                            "BetterCricket contact list." if len(emails) == 1 else
                                            f"None of the club's {len(emails)} admins are on the BetterCricket contact list.")
                elif missing:
                    out[e.unit_key].note = f"Not on the BetterCricket contact list: {', '.join(missing)}."
                cands[e.unit_key].extend(found)
        elif mode == "segment_contacts":
            ents = await segment_units(s, org, seq.entry_segment_id, cache, service=is_service(seq)) or {}
            for e in club_enrols:
                u = ents.get(e.unit_key)
                if u is not None:
                    cands[e.unit_key].extend(u.contacts)
                else:
                    out[e.unit_key].note = "The club is not in the entry segment right now, so no contact is chosen."
        else:   # all_contacts | roles
            roles = {str(r).strip().lower() for r in rule_roles if str(r).strip()}
            rows = (await s.execute(select(CommsContact).where(
                CommsContact.organisation_id == org.id,
                CommsContact.marketing_club_id.in_(club_ids)).order_by(CommsContact.email))).scalars().all()
            by_club: dict = {}
            for c in rows:
                by_club.setdefault(c.marketing_club_id, []).append(c)
            for e in club_enrols:
                pool = by_club.get(e.marketing_club_id, [])
                if mode == "roles":
                    pool = [c for c in pool if (c.role or "").strip().lower() in roles]
                if not pool:
                    out[e.unit_key].note = ("No contact at the club holds the chosen role."
                                            if mode == "roles" else "The club has no contacts.")
                cands[e.unit_key].extend(pool)

    all_ids = {c.id for v in cands.values() for c in v}
    ok_ids: set = set()
    if all_ids:
        gate = comms_segments.service_where(org.id) if service else comms_segments.sendable_where(org.id)
        ok_ids = set((await s.execute(select(CommsContact.id).where(
            *gate, CommsContact.id.in_(all_ids)))).scalars().all())
    for k, pool in cands.items():
        seen = set()
        for c in pool:
            if c.id in seen:
                continue
            seen.add(c.id)
            if c.id in ok_ids:
                out[k].contacts.append(c)
            else:
                out[k].dropped.append((c, _why_unsendable(c, service)))
    if not service and mode in ("primary_admin", "club_admins"):
        await _fallback_recipients(s, org, out, club_enrols, primary=mode == "primary_admin")
    return out


async def _fallback_recipients(s: AsyncSession, org, out: dict, club_enrols: list, *, primary: bool) -> None:
    """Marketing only. The chosen Club Admin(s) had unsubscribed and so nobody was left: send to the club's OTHER
    Club Admin accounts first, and if none of them can be emailed either, to every other contact at the club who can.

    It runs only when the rule produced nobody BECAUSE someone it chose had unsubscribed. A club with no admin at
    all, an admin who is missing from the contact list, or an admin who merely bounced is not "unsubscribed" and
    keeps the existing outcome. The unsubscribed person is never emailed: they stay in ``dropped`` so the Log still
    says ``Unsubscribed.`` against them, and everyone who is emailed carries the reason in ``Recipients.fallback``."""
    needy = [e for e in club_enrols
             if not out[e.unit_key].contacts and any(is_unsubscribed(c) for c, _ in out[e.unit_key].dropped)]
    if not needy:
        return
    club_ids = [e.marketing_club_id for e in needy]
    org_by_club = {cid: oid for cid, oid in (await s.execute(
        select(MarketingClub.id, MarketingClub.existing_org_id).where(MarketingClub.id.in_(club_ids)))).all()}
    org_ids = [o for o in org_by_club.values() if o]
    admin_emails: dict = {}
    if org_ids:
        for oid, email in (await s.execute(
                select(ClubMembership.club_id, User.email).join(User, User.id == ClubMembership.user_id)
                .where(ClubMembership.club_id.in_(org_ids), ClubMembership.role == "club_admin"))).all():
            if email:
                admin_emails.setdefault(oid, set()).add(email.strip().lower())
    pool_by_club: dict = {}
    for c in (await s.execute(select(CommsContact).where(
            *comms_segments.sendable_where(org.id),
            CommsContact.marketing_club_id.in_(club_ids)).order_by(CommsContact.email))).scalars().all():
        pool_by_club.setdefault(c.marketing_club_id, []).append(c)
    for e in needy:
        r = out[e.unit_key]
        chosen_ids = {c.id for c, _ in r.dropped}
        pool = [c for c in pool_by_club.get(e.marketing_club_id, []) if c.id not in chosen_ids]
        admins = admin_emails.get(org_by_club.get(e.marketing_club_id), set())
        others = [c for c in pool if (c.email or "").strip().lower() in admins]
        if others:
            r.contacts, where = others, "the club's other Club Admins"
        elif pool:
            r.contacts, where = pool, "the club's other contacts"
        else:
            continue
        gone = [c.email for c, _ in r.dropped if is_unsubscribed(c) and c.email]
        label = "Primary Club Admin" if primary and len(gone) == 1 else "Club Admin"
        who = (f"The {label} ({gone[0]}) has" if len(gone) == 1
               else f"The Club Admins ({', '.join(gone)}) have")
        r.fallback = f"{who} unsubscribed, so this went to {where}."


# ─── audit trail ─────────────────────────────────────────────────────────────

def _event(s: AsyncSession, seq, enrol, etype: str, *, step: Optional[int] = None,
           step_name: Optional[str] = None, contact=None, template=None,
           reason: Optional[str] = None, criteria: Optional[dict] = None,
           recipient_id=None, campaign_id=None, at: Optional[datetime] = None) -> CommsSequenceEvent:
    sid_ = step_id_at(seq.steps or [], step)
    if sid_:
        criteria = {**(criteria or {}), "step_id": sid_}   # reports follow the step, not its position
    ev = CommsSequenceEvent(
        sequence_id=seq.id, enrolment_id=enrol.id, organisation_id=seq.organisation_id,
        step=step, step_name=step_name, event_type=etype,
        contact_id=getattr(contact, "id", None), email=getattr(contact, "email", None),
        contact_name=getattr(contact, "name", None),
        template_id=getattr(template, "id", None), template_name=getattr(template, "name", None),
        reason=reason, criteria=criteria or {}, recipient_id=recipient_id, campaign_id=campaign_id,
    )
    if at is not None:
        ev.created_at = at
    s.add(ev)
    return ev


# ─── enrolment ───────────────────────────────────────────────────────────────

async def _enrol(s: AsyncSession, org, seq, units: dict, keys: list, cycle: str,
                 now: datetime, cache: dict, windows: dict, note: str) -> tuple[int, int]:
    """Enrol ``keys`` (a subset of ``units``). Returns ``(enrolled, already_at_goal)``. A club that
    has already reached the goal is not enrolled: it has nothing left to be nudged towards."""
    if not keys:
        return 0, 0
    # Never enrolled: a club somebody removed from this campaign, and a club the "Leave when" rule already matches.
    gone = await removed_keys(s, seq)
    leaving, _lname, _lproblem = await leave_units(s, org, seq, [(k, units[k].club_id) for k in keys], cache)
    keys = [k for k in keys if k not in gone and k not in leaving]
    if not keys:
        return 0, 0
    at_goal, _problem = await goal_units(s, org, seq, [(k, units[k].club_id) for k in keys], cache)
    seg = await s.get(CommsSegment, seq.entry_segment_id)
    rule = describe_definition(seg.definition if seg else {})
    mc_org = {}
    club_ids = [units[k].club_id for k in keys if units[k].club_id]
    if club_ids:
        mc_org = {cid: oid for cid, oid in (await s.execute(
            select(MarketingClub.id, MarketingClub.existing_org_id)
            .where(MarketingClub.id.in_(club_ids)))).all()}
    n = skipped = 0
    for k in keys:
        if k in at_goal:
            skipped += 1
            continue
        u = units[k]
        crit = {"segment_id": str(seq.entry_segment_id), "segment": seg.name if seg else None,
                "rule": rule, "matched_contacts": len(u.contacts), "when": note}
        w = windows.get(mc_org.get(u.club_id))
        if w is not None:
            crit["trial_days_left"] = club_trial_window.days_left(w.ends_at, now) if w.ends_at else None
            crit["trial_ends_at"] = w.ends_at.isoformat() if w.ends_at else None
        if cycle:
            crit["cycle"] = cycle
        e = CommsSequenceEnrolment(
            sequence_id=seq.id, organisation_id=org.id, unit_key=k, cycle=cycle,
            marketing_club_id=u.club_id, anchor_contact_id=u.contact_id, label=u.label,
            status="active", enrolled_at=now, entry_criteria=crit, next_step=0)
        s.add(e)
        await s.flush()
        if is_reregistration(cycle):
            why = (f"The club registered again on {cycle[len(REREGISTERED_CYCLE):]} after its trial lapsed, "
                   f"so it starts the campaign afresh. Qualified: {rule}")
        else:
            why = f"Qualified: {rule}" + (f" (run of {cycle})" if cycle else "")
        _event(s, seq, e, "enrolled", at=now, criteria=crit, reason=why)
        n += 1
    return n, skipped


async def refresh_due_times(s: AsyncSession, seq, now: Optional[datetime] = None) -> int:
    """Recompute ``next_due_at`` for every active enrolment against the campaign's CURRENT setup, and return how many
    changed. The Overview and the Recipients tab read this stored time, and the background pass only refreshes it every
    ten minutes, so a live save (a new send time, time zone, step timing) calls this to make what the screen reports
    true at once. It changes only the stored time; it sends nothing and moves no club between steps."""
    now = now or datetime.now(timezone.utc)
    steps = seq.steps or []
    enrols = (await s.execute(select(CommsSequenceEnrolment).where(
        CommsSequenceEnrolment.sequence_id == seq.id, CommsSequenceEnrolment.status == "active"))).scalars().all()
    if not enrols:
        return 0
    windows = await _windows_for_units(s, [e.marketing_club_id for e in enrols], now)
    club_ids = [e.marketing_club_id for e in enrols if e.marketing_club_id]
    org_of = {}
    if club_ids:
        org_of = {cid: oid for cid, oid in (await s.execute(
            select(MarketingClub.id, MarketingClub.existing_org_id).where(MarketingClub.id.in_(club_ids)))).all()}
    changed = 0
    for e in enrols:
        if e.next_step >= len(steps):
            new = None
        else:
            kind, val = compute_due(seq, steps[e.next_step], e, windows.get(org_of.get(e.marketing_club_id)), now)
            new = val if kind == "at" else None
        if new != e.next_due_at:
            e.next_due_at = new
            changed += 1
    return changed


async def _windows_for_units(s: AsyncSession, club_ids, now: datetime) -> dict:
    """``existing_org_id -> TrialWindow`` for the given directory clubs, batched."""
    ids = [c for c in set(club_ids) if c]
    if not ids:
        return {}
    org_ids = [o for (o,) in (await s.execute(
        select(MarketingClub.existing_org_id).where(MarketingClub.id.in_(ids)))).all() if o]
    return await club_trial_window.windows_for_orgs(s, org_ids, now=now)


async def scan_rolling(s: AsyncSession, org, seq, now: datetime, cache: dict, *, force=False) -> dict:
    """Enrol clubs that qualify now and are not already enrolled. Honours the baseline written at
    activation ("enrol only those that qualify from now on"): a baseline club is not enrolled
    while it keeps qualifying, and drops off the baseline the moment it stops, so it counts as a
    new qualifier if it comes back."""
    info = {"enrolled": 0, "at_goal": 0, "scanned": False}
    if not force and seq.last_scan_at is not None and now - _aware(seq.last_scan_at) < SCAN_EVERY:
        return info
    units = await segment_units(s, org, seq.entry_segment_id, cache, service=is_service(seq))
    if units is None:
        info["problem"] = "The entry segment no longer exists, so nobody new is being enrolled."
        return info
    info["scanned"] = True
    seq.last_scan_at = now
    E = CommsSequenceEnrolment
    rolling_cycle = (E.cycle == "") | E.cycle.startswith(REREGISTERED_CYCLE)
    prior = {k: (last, active, cycles) for k, last, active, cycles in (await s.execute(
        select(E.unit_key, func.max(E.enrolled_at), func.bool_or(E.status == "active"), func.array_agg(E.cycle))
        .where(E.sequence_id == seq.id, rolling_cycle).group_by(E.unit_key))).all()}
    existing = set(prior)
    baseline_at = dict((await s.execute(select(CommsSequenceBaseline.unit_key, CommsSequenceBaseline.created_at).where(
        CommsSequenceBaseline.sequence_id == seq.id))).all())
    baseline = set(baseline_at)
    gone = [k for k in baseline if k not in units]
    if gone:
        await s.execute(delete(CommsSequenceBaseline).where(
            CommsSequenceBaseline.sequence_id == seq.id, CommsSequenceBaseline.unit_key.in_(gone)))

    # A club whose trial lapsed and that registered again since the campaign last looked at it is a new
    # signup: it comes off the "leave alone" list, or starts the series again after its earlier run.
    # Without this a campaign whose entry segment describes history ("started a trial") never reaches it.
    regs = await latest_registrations(s, [units[k].club_id for k in units if k in existing or k in baseline])
    readmit, rerun = [], {}
    for k in units:
        reg = regs.get(units[k].club_id)
        if reg is None:
            continue
        if k in existing:
            last, _active, cycles = prior[k]
            if last is not None and reg > _aware(last):
                cyc = REREGISTERED_CYCLE + reg.astimezone(ZoneInfo(DEFAULT_TZ)).date().isoformat()
                if cyc not in (cycles or []):
                    rerun.setdefault(cyc, []).append(k)
        elif k in baseline and reg > _aware(baseline_at[k]):
            readmit.append(k)
    if readmit:
        await s.execute(delete(CommsSequenceBaseline).where(
            CommsSequenceBaseline.sequence_id == seq.id, CommsSequenceBaseline.unit_key.in_(readmit)))
        baseline -= set(readmit)

    new_keys = [k for k in units if k not in existing and k not in baseline]
    windows = await _windows_for_units(s, [units[k].club_id for k in new_keys], now)
    info["enrolled"], info["at_goal"] = await _enrol(
        s, org, seq, units, new_keys, "", now, cache, windows, "newly qualifying")
    for cyc, keys in rerun.items():
        await _end_for_reregistration(s, seq, keys, now)
        w2 = await _windows_for_units(s, [units[k].club_id for k in keys], now)
        n, g = await _enrol(s, org, seq, units, keys, cyc, now, cache, w2, "registered again")
        info["enrolled"] += n
        info["at_goal"] += g
    return info


async def latest_registrations(s: AsyncSession, club_ids) -> dict:
    """Directory club id -> when its club last completed a self-serve registration. The same rows the
    Trial Summary and All Clubs read; a lapsed club registers again onto its old row, so this is the
    only record of the new signup."""
    ids = [c for c in set(club_ids) if c]
    if not ids:
        return {}
    rows = (await s.execute(text("""
        SELECT mc.id AS club_id, MAX(k.created_at) AS at
        FROM marketing_clubs mc
        JOIN self_serve_idempotency_keys k ON k.org_id = mc.existing_org_id AND k.status = 'completed'
        WHERE mc.id = ANY(CAST(:ids AS uuid[]))
        GROUP BY mc.id
    """), {"ids": [str(i) for i in ids]})).all()
    return {r.club_id: _aware(r.at) for r in rows if r.at is not None}


async def _end_for_reregistration(s: AsyncSession, seq, keys: list, now: datetime) -> None:
    """A club still part-way through its earlier run when it registered again: that run stops, with
    what it had left recorded as cancelled, before the fresh one starts. History is kept."""
    rows = (await s.execute(select(CommsSequenceEnrolment).where(
        CommsSequenceEnrolment.sequence_id == seq.id, CommsSequenceEnrolment.unit_key.in_(keys),
        CommsSequenceEnrolment.status == "active"))).scalars().all()
    steps = seq.steps or []
    reason = "The club registered again, so this run stopped and the campaign starts afresh."
    for e in rows:
        for i in range(e.next_step, len(steps)):
            _event(s, seq, e, "cancelled", step=i, step_name=steps[i].get("name"), reason=reason, at=now)
        _event(s, seq, e, "stopped", reason=reason, at=now)
        e.status, e.ended_at, e.end_reason, e.next_due_at, e.hold_reason = "stopped", now, reason, None, None
    if rows:
        await s.flush()


async def run_due_cycle(s: AsyncSession, org, seq, now: datetime, cache: dict) -> dict:
    """A recurring campaign selects its audience afresh at each scheduled run."""
    info = {"enrolled": 0, "at_goal": 0, "cycle": None}
    due = due_cycle(seq, now)
    if due is None:
        return info
    key, _instant = due
    units = await segment_units(s, org, seq.entry_segment_id, cache, service=is_service(seq))
    if units is None:
        info["problem"] = "The entry segment no longer exists, so this run selected nobody."
        return info
    seq.last_cycle = key
    seq.last_scan_at = now
    existing = set((await s.execute(select(CommsSequenceEnrolment.unit_key).where(
        CommsSequenceEnrolment.sequence_id == seq.id, CommsSequenceEnrolment.cycle == key))).scalars().all())
    new_keys = [k for k in units if k not in existing]
    windows = await _windows_for_units(s, [units[k].club_id for k in new_keys], now)
    info["cycle"] = key
    info["enrolled"], info["at_goal"] = await _enrol(
        s, org, seq, units, new_keys, key, now, cache, windows, f"scheduled run of {key}")
    return info


# ─── variants and the ledger email ───────────────────────────────────────────

async def choose_variant(s: AsyncSession, org, step: dict, unit_key: str, cache: dict):
    """The first row of the step whose segment contains the club, else the default row (no
    segment). Returns ``(variant, template, matched_segment_name, problem)``."""
    problem = None
    for v in step.get("variants") or []:
        sid = v.get("segment_id")
        if sid:
            units = await segment_units(s, org, sid, cache)
            if units is None:
                problem = "A segment used by this step no longer exists."
                continue
            if unit_key not in units:
                continue
            seg = await s.get(CommsSegment, _uuid_or_none(sid))
            name = seg.name if seg else None
        else:
            name = None
        tid = _uuid_or_none(v.get("template_id"))
        tpl = await s.get(CommsTemplate, tid) if tid else None
        if tpl is None or tpl.organisation_id != org.id:
            problem = "The template for this step no longer exists."
            continue
        return v, tpl, name, problem
    return None, None, None, problem


async def _ledger(s: AsyncSession, org, seq, step_idx: int, step: dict, variant: dict, tpl, cycle: str,
                  now: datetime) -> CommsCampaign:
    """The one ``comms_campaigns`` row that stands for "this step, this template, this run". It is
    what lets a sent campaign email use everything the Emails screen already has: recipient rows,
    provider message ids, SES delivery / bounce / open events, unsubscribe attribution."""
    sid_ = step.get("id") or f"legacy-{step_idx}"
    key = {"type": "sequence", "sequence_id": str(seq.id), "step_id": sid_,
           "template_id": str(tpl.id), "cycle": cycle}
    camp = (await s.execute(select(CommsCampaign).where(
        CommsCampaign.organisation_id == org.id, CommsCampaign.audience.contains(key)
    ).limit(1))).scalars().first()
    if camp is not None:
        return camp
    if sid_.startswith("legacy-"):
        # Written before steps had ids: found by position, then carried forward under the id.
        old = {"type": "sequence", "sequence_id": str(seq.id), "step": step_idx,
               "template_id": str(tpl.id), "cycle": cycle}
        camp = (await s.execute(select(CommsCampaign).where(
            CommsCampaign.organisation_id == org.id, CommsCampaign.audience.contains(old)
        ).limit(1))).scalars().first()
        if camp is not None:
            camp.audience = {**(camp.audience or {}), "step_id": sid_}
            return camp
    subject = variant.get("subject") or tpl.subject or ""
    slug = re.sub(r"[^a-z0-9]+", "-", (seq.name or "campaign").lower()).strip("-") or "campaign"
    nm = f"{seq.name} · {step.get('name')} · {tpl.name}" + (f" · {cycle}" if cycle else "")
    camp = CommsCampaign(
        organisation_id=org.id, subject=subject, name=nm[:250],
        description=f"Sent by the campaign \"{seq.name}\".",
        body_html=tpl.html, audience=key, template_id=tpl.id, status="sent", sent_at=now,
        utm={"utm_source": "bettercricket", "utm_medium": "email", "utm_campaign": slug},
        stats={"recipients": 0, "sent": 0, "failed": 0, "deferred": 0})
    s.add(camp)
    await s.flush()
    return camp


# ─── the tick ────────────────────────────────────────────────────────────────

async def _recover_interrupted(s: AsyncSession, seq, now: datetime) -> int:
    """A ``queued`` event long after its tick is a send that was cut off. We cannot know whether
    the provider took it, so it is marked failed and never retried: the one outcome worse than a
    missed reminder is a duplicate."""
    cutoff = now - INTERRUPTED_AFTER
    rows = (await s.execute(select(CommsSequenceEvent).where(
        CommsSequenceEvent.sequence_id == seq.id, CommsSequenceEvent.event_type == "queued",
        CommsSequenceEvent.created_at < cutoff))).scalars().all()
    msg = "Interrupted before the provider confirmed. Not retried, to avoid a duplicate."
    for ev in rows:
        ev.event_type, ev.reason = "failed", msg
        if ev.recipient_id:
            await s.execute(update(CommsRecipient).where(
                CommsRecipient.id == ev.recipient_id, CommsRecipient.status == "queued"
            ).values(status="failed", error=msg))
    return len(rows)


async def run_sequence(seq_id, *, now: Optional[datetime] = None, provider=None,
                       force_scan: bool = False) -> dict:
    """One pass over one active campaign: enrol, then work through what is due. Safe to call at
    any time and as often as you like; it only acts on what is due."""
    from app.routers import comms as C   # the send primitives live with the Emails screen
    from app.services.email_service import get_email_provider

    now = now or datetime.now(timezone.utc)
    sid = _uuid_or_none(seq_id)
    summary = {"enrolled": 0, "sent": 0, "failed": 0, "skipped": 0, "goal_reached": 0,
               "completed": 0, "held": 0, "archived": 0, "left": 0, "note": None}
    provider = provider or get_email_provider()
    live = getattr(provider, "name", "console") != "console"
    plans: list = []

    async with async_session_maker() as s:
        # The row lock is what lets a campaign be edited while it runs: a save waits for this planning
        # transaction to commit (before anything is sent), and a pass waits for a save, so the steps a
        # pass plans against and the step numbers it writes onto clubs are always the same list.
        seq = await s.get(CommsSequence, sid, with_for_update=True)
        if seq is None or seq.status != "active":
            return summary
        org = await s.get(Organisation, seq.organisation_id)
        if org is None or not org_is_outreach(org):
            return summary
        cache: dict = {"__service__": is_service(seq)}
        notes: list[str] = []
        await _recover_interrupted(s, seq, now)

        try:
            if seq.schedule_mode == "recurring":
                info = await run_due_cycle(s, org, seq, now, cache)
            else:
                info = await scan_rolling(s, org, seq, now, cache, force=force_scan)
            summary["enrolled"] = info.get("enrolled", 0)
            if info.get("problem"):
                notes.append(info["problem"])
        except Exception as e:  # noqa: BLE001 - one broken segment must not stop sends already due
            logger.error("Campaign %s enrolment failed: %s", sid, e, exc_info=True)
            await s.rollback()
            seq = await s.get(CommsSequence, sid)
            org = await s.get(Organisation, seq.organisation_id)
            notes.append(f"Enrolment failed: {e}")
        await s.commit()
        await s.refresh(seq, with_for_update=True)   # the commit released the lock: take it again for the planning

        # Sending guards.
        can_send, block = True, None
        if not live:
            can_send, block = False, "No live email provider is configured, so nothing was sent."
        else:
            pf = await comms_limits.preflight(s, org)
            if getattr(org, "ses_tenant_paused", False):
                can_send, block = False, pf.get("blocked") or "The SES tenant is paused."
            elif pf["tier"] == comms_limits.TIER_SUSPENDED:
                can_send, block = False, pf.get("blocked") or "Sending is suspended pending review."
            elif pf.get("breaker_reason"):
                can_send, block = False, f"Sending is paused: {pf['breaker_reason']}."
            elif pf["account_remaining"] <= 0:
                can_send, block = False, "The platform's daily send limit is reached."
        allowance = (await comms_limits.send_allowance(s, org)) if can_send else 0

        enrols = list((await s.execute(
            select(CommsSequenceEnrolment).where(
                CommsSequenceEnrolment.sequence_id == seq.id,
                CommsSequenceEnrolment.status == "active")
            .order_by(CommsSequenceEnrolment.enrolled_at).limit(5000))).scalars().all())
        steps = seq.steps or []

        windows = await _windows_for_units(s, [e.marketing_club_id for e in enrols], now)
        club_ids_all = [e.marketing_club_id for e in enrols if e.marketing_club_id]
        org_of = {}
        if club_ids_all:
            org_of = {cid: oid for cid, oid in (await s.execute(
                select(MarketingClub.id, MarketingClub.existing_org_id)
                .where(MarketingClub.id.in_(club_ids_all)))).all()}
        at_goal, gproblem = await goal_units(
            s, org, seq, [(e.unit_key, e.marketing_club_id) for e in enrols], cache)
        if gproblem:
            notes.append(gproblem)
        archived = await archived_units(s, [(e.unit_key, e.marketing_club_id) for e in enrols])
        leaving, leave_name, lproblem = await leave_units(
            s, org, seq, [(e.unit_key, e.marketing_club_id) for e in enrols], cache)
        if lproblem:
            # The rule cannot be checked, so nothing goes out until it is fixed or cleared.
            if can_send:
                can_send, block, allowance = False, lproblem, 0
            else:
                notes.append(lproblem)

        # Decide every enrolment's next action. A skipped step can leave the next one due in the
        # same pass, so each club is walked until it has something to wait for or send.
        due_now: list = []
        for e in enrols:
            w = windows.get(org_of.get(e.marketing_club_id))
            for _ in range(len(steps) + 2):
                if e.status != "active":
                    break
                if e.unit_key in archived:
                    # Checked before the goal and before anything is sent: a club that has been archived
                    # gets nothing more, whatever step it was waiting for.
                    _end_archived(s, seq, e, steps, now)
                    summary["archived"] += 1
                    break
                if e.unit_key in at_goal:
                    await _end_goal(s, seq, e, steps, now)
                    summary["goal_reached"] += 1
                    break
                if e.unit_key in leaving:
                    # After the goal (a club that converted is a win, not a leaver), before anything is sent.
                    _end_left(s, seq, e, steps, now, leave_name)
                    summary["left"] += 1
                    break
                if e.next_step >= len(steps):
                    _complete(s, seq, e, now, "Finished the sequence.")
                    summary["completed"] += 1
                    break
                kind, val = compute_due(seq, steps[e.next_step], e, w, now)
                if kind == "skip":
                    await _skip_step(s, seq, e, steps, val, now, summary, w)
                    continue
                e.next_due_at = val
                if val <= now:
                    due_now.append((e, w))
                break
        await s.flush()

        # Skips can leave a club with a further step due in the same pass, so loop until stable.
        guard = 0
        while due_now and guard < MAX_STEPS + 2:
            guard += 1
            # Each step can have its own recipient rule, so clubs due at different steps are resolved apart.
            recips_by_step: dict = {}
            for idx in sorted({e.next_step for e, _ in due_now}):
                recips_by_step[idx] = await resolve_recipients(
                    s, org, seq, [e for e, _ in due_now if e.next_step == idx], cache, step=steps[idx])
            still: list = []
            to_send: list = []
            for e, w in due_now:
                idx = e.next_step
                step = steps[idx]
                variant, tpl, seg_name, vproblem = await choose_variant(s, org, step, e.unit_key, cache)
                crit = {"recipient_rule": step_recipient_rule(seq, step)[0], "matched_segment": seg_name,
                        "campaign_type": "service" if is_service(seq) else "marketing",
                        "trial_days_left": (club_trial_window.days_left(w.ends_at, now)
                                            if (w is not None and w.ends_at) else None),
                        "anchor": step.get("anchor"), "offset_days": step.get("offset_days")}
                if variant is None:
                    why = vproblem or ("No template row matches this club"
                                       + (": none of the segments chosen for the step contain it." if any(
                                           v.get("segment_id") for v in step.get("variants") or []) else "."))
                    await _skip_step(s, seq, e, steps, why, now, summary, w, crit)
                    if e.status == "active" and e.next_step < len(steps):
                        w2 = w
                        k2, v2 = compute_due(seq, steps[e.next_step], e, w2, now)
                        if k2 == "at" and v2 <= now:
                            still.append((e, w))
                    continue
                r = recips_by_step[idx].get(e.unit_key) or Recipients()
                if r.fallback:
                    crit = {**crit, "recipient_fallback": r.fallback}
                if not r.contacts:
                    # Nothing can go: every contact that was chosen but cannot be emailed is
                    # recorded by name with the reason, then the step as a whole.
                    for c, reason in r.dropped:
                        _event(s, seq, e, "skipped", step=idx, step_name=step.get("name"), contact=c,
                               template=tpl, reason=reason, criteria=crit, at=now)
                    why = r.note or ("None of the chosen contacts can be emailed." if r.dropped
                                     else "There is nobody to send to.")
                    await _skip_step(s, seq, e, steps, why, now, summary, w, crit, template=tpl,
                                     log=not r.dropped)
                    if e.status == "active" and e.next_step < len(steps):
                        k2, v2 = compute_due(seq, steps[e.next_step], e, w, now)
                        if k2 == "at" and v2 <= now:
                            still.append((e, w))
                    continue
                if e.marketing_club_id and club_page_images.template_needs_picture(tpl.html):
                    # The step shows the club's live home page. Wait for the page to fill and the
                    # picture to be drawn; after WAIT_HOURS it goes out without that section.
                    pv = (await club_page_images.vars_by_club_ids(s, [e.marketing_club_id])).get(
                        e.marketing_club_id)
                    if club_page_images.should_hold(pv, e.next_due_at, now):
                        e.hold_reason = club_page_images.HOLD_REASON
                        summary["held"] += 1
                        continue
                if not can_send or len(r.contacts) > allowance:
                    # Held, not skipped: it stays due and is tried again. Dropped contacts are
                    # logged only when the step actually proceeds, so a held retry never repeats them.
                    e.hold_reason = block or ("Held: today's sending limit is used up. "
                                              "It goes out when the limit resets.")
                    summary["held"] += 1
                    continue
                for c, reason in r.dropped:
                    _event(s, seq, e, "skipped", step=idx, step_name=step.get("name"), contact=c,
                           template=tpl, reason=reason, criteria=crit, at=now)
                allowance -= len(r.contacts)
                to_send.append((e, w, idx, step, variant, tpl, seg_name, crit, r.contacts))

            if to_send:
                trial_by_club, teaser_by_club, page_by_club, signup_by_club, mcs = {}, {}, {}, {}, {}
                club_ids = [e.marketing_club_id for e, *_ in to_send if e.marketing_club_id]
                if club_ids:
                    mcs = {m.id: m for m in (await s.execute(
                        select(MarketingClub).where(MarketingClub.id.in_(club_ids)))).scalars().all()}
                    from app.services import club_teaser_images
                    trial_by_club = await club_trial_window.vars_by_marketing_club(s, list(mcs.values()), now=now)
                    teaser_by_club = await club_teaser_images.vars_by_marketing_club(s, list(mcs.values()))
                    page_by_club = await club_page_images.vars_by_club_ids(s, list(mcs.keys()))
                    signup_by_club = await club_trial_signup.vars_by_club_ids(s, list(mcs.keys()))
                _, _, _, footer = C._sender(org)
                for e, w, idx, step, variant, tpl, seg_name, crit, contacts in to_send:
                    camp = await _ledger(s, org, seq, idx, step, variant, tpl, e.cycle or "", now)
                    mc = mcs.get(e.marketing_club_id) if e.marketing_club_id else None
                    for c in contacts:
                        rec = CommsRecipient(campaign_id=camp.id, organisation_id=org.id, contact_id=c.id,
                                             email=c.email, name=c.name, status="queued")
                        s.add(rec)
                        await s.flush()
                        extra = C._contact_vars(
                            mc, c.merge_vars,
                            {**trial_by_club.get(mc.id, club_trial_window.BLANK_TRIAL_VARS),
                             **teaser_by_club.get(mc.id, {}),
                             **page_by_club.get(mc.id, club_page_images.BLANK_VARS),
                             **signup_by_club.get(mc.id, club_trial_signup.BLANK_VARS)}
                            if mc is not None else None)
                        unsub = C._unsub_url(C._unsub_token(org.id, c.id, camp.id))
                        msg = C._render(org, camp, email=c.email, name=c.name, unsub_url=unsub,
                                        footer=footer, extra_vars=extra)
                        # Written before the send, so a crash always leaves a row: _recover_interrupted
                        # turns an old 'queued' event into a failure instead of a silent gap.
                        qev = _event(s, seq, e, "queued", step=idx, step_name=step.get("name"), contact=c,
                                     template=tpl, criteria=crit, recipient_id=rec.id, campaign_id=camp.id,
                                     reason="Queued to send.", at=now)
                        await s.flush()
                        plans.append({
                            "ev_id": qev.id, "rid": rec.id, "msg": msg, "enrol_id": e.id, "step": idx,
                            "step_name": step.get("name"), "tpl_id": tpl.id, "tpl_name": tpl.name,
                            "contact_id": c.id, "email": c.email, "name": c.name, "camp_id": camp.id,
                            "club_id": e.marketing_club_id, "crit": crit,
                            "fallback": crit.get("recipient_fallback"),
                        })
                    # Advance in THIS commit, before anything is sent.
                    e.next_step = idx + 1
                    e.last_step_at = now
                    e.hold_reason = None
                    if e.next_step >= len(steps):
                        e.status = "completed"
                        e.ended_at = now
                        e.end_reason = "Finished the sequence."
                        e.next_due_at = None
                        summary["completed"] += 1
                    else:
                        k2, v2 = compute_due(seq, steps[e.next_step], e, w, now)
                        e.next_due_at = v2 if k2 == "at" else None
            due_now = still
        seq.last_run_at = now
        seq.last_run_note = " ".join(notes + ([block] if block else [])) or None
        summary["note"] = seq.last_run_note
        await s.commit()

    if plans:
        sem = asyncio.Semaphore(SEND_CONCURRENCY)

        async def _one(p):
            async with sem:
                await send_limiter.acquire()
                try:
                    return p, await provider.send(p["msg"])
                except Exception as e:  # noqa: BLE001 - a provider crash is a failed send, not a dead tick
                    return p, SimpleNamespace(ok=False, message_id=None, error=str(e))

        results = await asyncio.gather(*[_one(p) for p in plans])
        await _record_results(seq_id=sid, results=results, summary=summary)
    return summary


async def _record_results(*, seq_id, results, summary: dict) -> None:
    sent_by_club: dict = {}
    async with async_session_maker() as s:
        seq = await s.get(CommsSequence, seq_id)
        now = datetime.now(timezone.utc)
        touched_camps: set = set()
        enrol_cache: dict = {}
        for p, res in results:
            rec = await s.get(CommsRecipient, p["rid"])
            enrol = enrol_cache.get(p["enrol_id"]) or await s.get(CommsSequenceEnrolment, p["enrol_id"])
            enrol_cache[p["enrol_id"]] = enrol
            if rec is None or enrol is None:
                continue
            touched_camps.add(p["camp_id"])
            if res.ok:
                rec.status, rec.provider_message_id, rec.sent_at = "sent", res.message_id, now
                enrol.last_sent_at = now
                summary["sent"] += 1
                sent_by_club.setdefault(p["club_id"], set()).add(p["contact_id"])
                ev = await s.get(CommsSequenceEvent, p["ev_id"])
                if ev is not None and ev.event_type == "queued":
                    ev.event_type, ev.created_at = "sent", now
                    ev.reason = "Sent." + (f" {p['fallback']}" if p.get("fallback") else "")
            else:
                rec.status, rec.error = "failed", (res.error or "")[:500]
                summary["failed"] += 1
                ev = await s.get(CommsSequenceEvent, p["ev_id"])
                if ev is not None and ev.event_type == "queued":
                    ev.event_type, ev.created_at = "failed", now
                    ev.reason = (res.error or "The provider refused the send.")[:500]
        await s.flush()
        for cid in touched_camps:
            tot = (await s.execute(select(
                func.count(CommsRecipient.id),
                func.count(CommsRecipient.id).filter(CommsRecipient.status == "sent"),
                func.count(CommsRecipient.id).filter(CommsRecipient.status == "failed"),
            ).where(CommsRecipient.campaign_id == cid))).one()
            camp = await s.get(CommsCampaign, cid)
            if camp is not None:
                camp.stats = {"recipients": int(tot[0]), "sent": int(tot[1]), "failed": int(tot[2]), "deferred": 0}
                camp.sent_at = now
        for e in enrol_cache.values():
            if e.status == "completed":
                already = (await s.execute(select(CommsSequenceEvent.id).where(
                    CommsSequenceEvent.enrolment_id == e.id,
                    CommsSequenceEvent.event_type == "completed").limit(1))).first()
                if not already:
                    _event(s, seq, e, "completed", reason=e.end_reason or "Finished the sequence.", at=now)
        # Reflect an outreach send back onto the directory, as the Emails screen does.
        for club_id in [c for c in sent_by_club if c]:
            await s.execute(text("""UPDATE marketing_clubs SET emailed_at = :now, emailed_via = 'campaign',
                                    updated_at = NOW() WHERE id = :id AND emailed_at IS NULL"""),
                            {"now": now, "id": club_id})
        await s.commit()
    from app.services import crm as crm_service
    for club_id in [c for c in sent_by_club if c]:
        try:
            async with async_session_maker() as s:
                mc = await s.get(MarketingClub, club_id)
                if mc is None:
                    continue
                from sqlalchemy.orm import selectinload
                org_row = (await s.get(Organisation, mc.existing_org_id,
                                       options=[selectinload(Organisation.module_subscriptions)])
                           if mc.existing_org_id else None)
                await crm_service.sync_engagement_promotion(s, mc, org_row)
                await s.commit()
        except Exception:  # noqa: BLE001 - a CRM hiccup must never affect a send
            logger.exception("engagement rescore failed for club %s", club_id)


def _complete(s, seq, e, now, reason: str) -> None:
    e.status, e.ended_at, e.end_reason, e.next_due_at = "completed", now, reason, None
    _event(s, seq, e, "completed", reason=reason, at=now)


async def _end_goal(s, seq, e, steps, now) -> None:
    """Goal reached: the club leaves the sequence and every step it had left is recorded as cancelled."""
    why = goal_reason(seq)
    for i in range(e.next_step, len(steps)):
        _event(s, seq, e, "cancelled", step=i, step_name=steps[i].get("name"),
               reason=f"Cancelled: goal reached. {why}", at=now)
    _event(s, seq, e, "goal_reached", reason=why, at=now,
           criteria={"goal_kind": seq.goal_kind, "goal_label": seq.goal_label})
    e.status, e.ended_at, e.end_reason, e.next_due_at = "goal_reached", now, "Goal reached", None
    e.hold_reason = None


def _end_archived(s, seq, e, steps, now) -> None:
    """The club was archived: it leaves the campaign and every step it had left is recorded as cancelled.
    It is not reopened if the club is restored; a club that registers again starts afresh (``scan_rolling``)."""
    for i in range(e.next_step, len(steps)):
        _event(s, seq, e, "cancelled", step=i, step_name=steps[i].get("name"),
               reason="Cancelled: the club has been archived.", at=now)
    _event(s, seq, e, "stopped", reason=ARCHIVED_REASON, at=now, criteria={"left_because": "club_archived"})
    e.status, e.ended_at, e.end_reason, e.next_due_at = "stopped", now, "Club archived", None
    e.hold_reason = None


def _end_left(s, seq, e, steps, now, segment_name: Optional[str]) -> None:
    """The club matches the campaign's "Leave when" rule: it leaves and every step it had left is cancelled."""
    named = f' ("{segment_name}")' if segment_name else ""
    for i in range(e.next_step, len(steps)):
        _event(s, seq, e, "cancelled", step=i, step_name=steps[i].get("name"),
               reason="Cancelled: the club met the campaign's leave rule.", at=now)
    _event(s, seq, e, "stopped", at=now,
           reason=f"The club met the campaign's leave rule{named}, so it left and its remaining emails were cancelled.",
           criteria={"left_because": "leave_rule", "leave_segment": segment_name})
    e.status, e.ended_at, e.end_reason, e.next_due_at = "stopped", now, "Met the leave rule", None
    e.hold_reason = None


def remove_enrolment(s, seq, e, who: str, now) -> bool:
    """A person took this club out of the campaign. Its remaining emails are cancelled and it is never enrolled
    in this campaign again (``removed_keys``). Returns False, changing nothing, when the run had already ended."""
    if e.status != "active":
        return False
    steps = seq.steps or []
    for i in range(e.next_step, len(steps)):
        _event(s, seq, e, "cancelled", step=i, step_name=steps[i].get("name"),
               reason=f"Cancelled: removed from the campaign by {who}.", at=now)
    _event(s, seq, e, "stopped", at=now, reason=f"Removed from the campaign by {who}.",
           criteria={"left_because": "removed", "removed_by": who})
    e.status, e.ended_at, e.end_reason, e.next_due_at = "removed", now, f"Removed by {who}", None
    e.hold_reason = None
    return True


async def _skip_step(s, seq, e, steps, reason: str, now, summary, window, crit: Optional[dict] = None,
                     *, template=None, log: bool = True) -> None:
    """Record why a step was not sent and move the club on. The next step is judged on the next
    pass (or immediately by the caller's loop)."""
    idx = e.next_step
    if log:
        _event(s, seq, e, "skipped", step=idx, step_name=steps[idx].get("name"), template=template,
               reason=reason, criteria=crit or {}, at=now)
    summary["skipped"] += 1
    e.next_step = idx + 1
    e.last_step_at = now
    e.hold_reason = None
    if e.next_step >= len(steps):
        _complete(s, seq, e, now, "Finished the sequence.")
        summary["completed"] += 1
    else:
        k, v = compute_due(seq, steps[e.next_step], e, window, now)
        e.next_due_at = v if k == "at" else None


async def stop_archived_enrolments(s: AsyncSession, *, org_id=None, now: Optional[datetime] = None) -> int:
    """End every active enrolment whose club is archived, in EVERY campaign whatever its state (a paused campaign
    has no pass of its own, so ``run_sequence`` never reaches it). ``org_id`` narrows it to one club: what the
    archive button passes, so the Recipients tab is right the moment the club is archived instead of after the
    next pass. Does not commit. Returns how many runs it ended."""
    now = now or datetime.now(timezone.utc)
    E = CommsSequenceEnrolment
    gone = select(MarketingClub.id).where(MarketingClub.id.in_(comms_segments.archived_club_ids()))
    if org_id is not None:
        gone = gone.where(MarketingClub.existing_org_id == org_id)
    rows = (await s.execute(select(E).where(E.status == "active", E.marketing_club_id.in_(gone))
                            .with_for_update())).scalars().all()
    seqs: dict = {}
    for e in rows:
        if e.sequence_id not in seqs:
            seqs[e.sequence_id] = await s.get(CommsSequence, e.sequence_id)
        seq = seqs[e.sequence_id]
        if seq is None:
            continue
        _end_archived(s, seq, e, seq.steps or [], now)
    return len(rows)


async def stop_enrolments(s: AsyncSession, seq, reason: str, now: datetime) -> int:
    """An admin ended the campaign: every club still in it stops, and what it had left is
    recorded as cancelled. History is kept."""
    rows = (await s.execute(select(CommsSequenceEnrolment).where(
        CommsSequenceEnrolment.sequence_id == seq.id,
        CommsSequenceEnrolment.status == "active"))).scalars().all()
    steps = seq.steps or []
    for e in rows:
        for i in range(e.next_step, len(steps)):
            _event(s, seq, e, "cancelled", step=i, step_name=steps[i].get("name"), reason=reason, at=now)
        _event(s, seq, e, "stopped", reason=reason, at=now)
        e.status, e.ended_at, e.end_reason, e.next_due_at = "stopped", now, reason, None
    return len(rows)


async def run_all_active() -> dict:
    """The scheduler's entry point: one pass over every active campaign, each isolated from the others."""
    async with async_session_maker() as s:
        ids = list((await s.execute(select(CommsSequence.id).where(CommsSequence.status == "active"))).scalars().all())
    try:
        # Before any campaign runs: clubs archived since the last pass leave every campaign, paused ones included.
        async with async_session_maker() as s:
            if await stop_archived_enrolments(s):
                await s.commit()
    except Exception as e:  # noqa: BLE001 - each campaign's own pass still stops them before it sends
        logger.error("Stopping archived clubs' campaign runs failed: %s", e, exc_info=True)
    out = {}
    for sid in ids:
        try:
            out[str(sid)] = await run_sequence(sid)
        except Exception as e:  # noqa: BLE001
            logger.error("Campaign %s tick failed: %s", sid, e, exc_info=True)
    return out
