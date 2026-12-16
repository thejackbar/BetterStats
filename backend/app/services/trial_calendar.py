"""Trial Summary, Calendar view (Better HQ, Reporting): what happened to each trial club, day by day.

The list (services/trial_summary.py) says where each club stands today. The calendar says when
things happened: the days the trial covers, each email we sent the club, each setup step its
people finished, and the days they used the admin. Read only and derived on read (CLAUDE.md
rule 4).

Rules this module keeps:

* Every day is a calendar day in Perth (``club_trial_window.TRIAL_TZ_NAME``), the zone the "N
  days left" count, the trial segments and the campaign sends already use.
* The clubs are exactly the clubs the list holds (``trial_summary.LISTED_SQL``), and each club's
  trial dates come from the same ``club_status`` the list prints, so a bar can never end on a
  different day from the list's "Trial ends" column. Only when the list has no end date (a paying
  club whose trial is over) is the latest module trial end read instead. A paying club has no
  recorded day it started paying, so none is drawn.
* Campaign emails are the ``sent`` rows of ``comms_sequence_events``, tied to a club through the
  enrolment's Club Directory club (``marketing_clubs.existing_org_id``). One row is one recipient.
* One-off BetterComms emails are the ``sent`` recipients of emails the outreach org sent
  (``marketing_org.get_outreach_org``): a club's own newsletters to its members are never ours.
  A recipient belongs to a club through their contact's Directory club, or by being a member of
  the club (never a super admin). A campaign step also writes a ``comms_campaigns`` row; any email
  named in ``comms_sequence_events.campaign_id`` is a campaign step and is not counted twice.
  With no outreach org designated there are no one-off emails to read, and the payload says so.
* Setup steps are dated from the audit log: ``setup_wizard_step_done`` (someone ticked it) or
  ``setup_wizard_step_detected`` (the wizard found it done when the Setup page was opened; the date
  is when it was noticed and nobody is named). A step ticked by one of our super admins is left out:
  it is our work, not the club's. Each step shows once, on the first day it was done. A step done
  before the detected log existed has no date and is not drawn.
* Activity is signed-in page views by the club's own people, never a super admin, as the list counts.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.auth import modules as mods
from app.models.db import Organisation
from app.services import trial_summary
from app.services.club_trial_window import TRIAL_TZ_NAME
from app.services.marketing_org import get_outreach_org

TZ = ZoneInfo(TRIAL_TZ_NAME)
# The widest window one call reads: a month view with its leading and trailing days is 42.
MAX_SPAN_DAYS = 62
# How many of a day's admin areas the hover names.
AREAS_PER_DAY = 3

_NOT_SUPER_ADMIN = """NOT EXISTS (SELECT 1 FROM club_memberships sa
                                  WHERE sa.user_id = {col} AND sa.role = 'super_admin')"""


class WindowError(ValueError):
    """The requested dates cannot be read (bad order or too wide)."""


def local_day(v) -> date | None:
    """The Perth calendar day of a timestamp (an ISO string or a datetime)."""
    if not v:
        return None
    if isinstance(v, str):
        v = datetime.fromisoformat(v)
    if v.tzinfo is None:
        v = v.replace(tzinfo=timezone.utc)
    return v.astimezone(TZ).date()


def window_bounds(start: date, end: date) -> tuple[datetime, datetime]:
    """The UTC instants that bound Perth days ``start`` to ``end`` inclusive."""
    if end < start:
        raise WindowError("The end date is before the start date.")
    if (end - start).days + 1 > MAX_SPAN_DAYS:
        raise WindowError(f"Pick at most {MAX_SPAN_DAYS} days at a time.")
    lo = datetime.combine(start, time.min, tzinfo=TZ).astimezone(timezone.utc)
    hi = datetime.combine(end + timedelta(days=1), time.min, tzinfo=TZ).astimezone(timezone.utc)
    return lo, hi


def trial_window(org, status: dict, signed_up_at) -> dict:
    """The days a club's trial covers, as Perth dates.

    The end is the list's own date (``trial_ends_at`` while a trial runs, ``trial_ended_at`` once it
    has ended), else the latest trial end on any module row (a paying club whose trial is over). The
    start is the earliest module trial start (re-registering overwrites these, so it is the current
    trial's), else the sign-up date. None of them: no window, never a guess."""
    subs = list(getattr(org, "module_subscriptions", None) or [])
    starts = [s.trial_started_at for s in subs if s.trial_started_at]
    module_ends = [s.trial_ends_at for s in subs if s.trial_ends_at]
    if starts:
        start, start_from = local_day(min(starts)), "trial_start"
    elif signed_up_at:
        start, start_from = local_day(signed_up_at), "signed_up"
    else:
        start, start_from = None, None
    end = status.get("trial_ends_at") or status.get("trial_ended_at")
    end_from = "list" if end else None
    if not end and module_ends and not status.get("trial_open_ended"):
        end, end_from = max(module_ends), "latest_module_trial"
    end_day = local_day(end)
    if start and end_day and end_day < start:
        # A trial end from an earlier registration, before this one's start: not this trial's end.
        end_day, end_from = None, None
    return {
        "start": start.isoformat() if start else None,
        "start_from": start_from,
        "end": end_day.isoformat() if end_day else None,
        "end_from": end_from,
        "open_ended": bool(status.get("trial_open_ended")) and not end_day,
    }


async def _sequence_emails(db: AsyncSession, ids: list, lo: datetime, hi: datetime) -> list:
    return (await db.execute(text(f"""
        SELECT mc.existing_org_id::text AS org_id,
               (e.created_at AT TIME ZONE '{TRIAL_TZ_NAME}')::date AS day,
               e.sequence_id::text AS sequence_id, s.name AS sequence_name,
               e.step, MAX(e.step_name) AS step_name, MAX(e.template_name) AS template_name,
               COUNT(*) AS recipients
        FROM comms_sequence_events e
        JOIN comms_sequence_enrolments en ON en.id = e.enrolment_id
        JOIN marketing_clubs mc ON mc.id = en.marketing_club_id
        JOIN comms_sequences s ON s.id = e.sequence_id
        WHERE e.event_type = 'sent'
          AND mc.existing_org_id = ANY(CAST(:ids AS uuid[]))
          AND e.created_at >= :lo AND e.created_at < :hi
        GROUP BY 1, 2, 3, 4, 5
    """), {"ids": ids, "lo": lo, "hi": hi})).mappings().all()


async def _one_off_emails(db: AsyncSession, outreach_id, ids: list, lo: datetime, hi: datetime) -> list:
    return (await db.execute(text(f"""
        WITH sent AS (
            SELECT r.id, r.campaign_id, r.contact_id, lower(r.email) AS email,
                   COALESCE(r.sent_at, c.sent_at) AS at
            FROM comms_recipients r
            JOIN comms_campaigns c ON c.id = r.campaign_id
            WHERE c.organisation_id = :outreach AND r.status = 'sent'
              AND COALESCE(r.sent_at, c.sent_at) >= :lo AND COALESCE(r.sent_at, c.sent_at) < :hi
              AND NOT EXISTS (SELECT 1 FROM comms_sequence_events e WHERE e.campaign_id = c.id)
        ), clubbed AS (
            SELECT s.id, s.campaign_id, s.at, mc.existing_org_id AS org_id
            FROM sent s
            JOIN comms_contacts cc ON cc.id = s.contact_id
            JOIN marketing_clubs mc ON mc.id = cc.marketing_club_id
            WHERE mc.existing_org_id = ANY(CAST(:ids AS uuid[]))
            UNION
            SELECT s.id, s.campaign_id, s.at, cm.club_id AS org_id
            FROM sent s
            JOIN users u ON lower(u.email) = s.email
            JOIN club_memberships cm ON cm.user_id = u.id
            WHERE cm.club_id = ANY(CAST(:ids AS uuid[])) AND cm.role <> 'super_admin'
              AND {_NOT_SUPER_ADMIN.format(col='u.id')}
        )
        SELECT k.org_id::text AS org_id, (k.at AT TIME ZONE '{TRIAL_TZ_NAME}')::date AS day,
               c.id::text AS campaign_id, NULLIF(TRIM(c.name), '') AS name, c.subject,
               COUNT(DISTINCT k.id) AS recipients
        FROM clubbed k JOIN comms_campaigns c ON c.id = k.campaign_id
        GROUP BY 1, 2, 3, 4, 5
    """), {"outreach": outreach_id, "ids": ids, "lo": lo, "hi": hi})).mappings().all()


async def _setup_steps(db: AsyncSession, ids: list, lo: datetime, hi: datetime) -> list:
    """The first time each step was done, by the club's own people or found done by the wizard."""
    rows = (await db.execute(text(f"""
        SELECT org_id, step, how, at FROM (
            SELECT DISTINCT ON (al.org_id, al.target_id)
                   al.org_id::text AS org_id, al.target_id AS step, al.created_at AS at,
                   CASE WHEN al.action = 'setup_wizard_step_done' THEN 'ticked' ELSE 'found' END AS how
            FROM audit_logs al
            WHERE al.org_id = ANY(CAST(:ids AS uuid[]))
              AND al.action IN ('setup_wizard_step_done', 'setup_wizard_step_detected')
              AND NOT (al.action = 'setup_wizard_step_done' AND al.user_id IS NOT NULL
                       AND NOT {_NOT_SUPER_ADMIN.format(col='al.user_id')})
            ORDER BY al.org_id, al.target_id, al.created_at
        ) first_done
        WHERE at >= :lo AND at < :hi
    """), {"ids": ids, "lo": lo, "hi": hi})).mappings().all()
    return rows


async def _activity(db: AsyncSession, ids: list, lo: datetime, hi: datetime) -> tuple[list, list]:
    base = f"""
        FROM club_memberships cm
        JOIN usage_events ue ON ue.user_id = cm.user_id AND ue.event_type = 'page_view'
        WHERE cm.club_id = ANY(CAST(:ids AS uuid[]))
          AND cm.role <> 'super_admin'
          AND {_NOT_SUPER_ADMIN.format(col='cm.user_id')}
          AND ue.created_at >= :lo AND ue.created_at < :hi
    """
    params = {"ids": ids, "lo": lo, "hi": hi}
    days = (await db.execute(text(f"""
        SELECT cm.club_id::text AS org_id, (ue.created_at AT TIME ZONE '{TRIAL_TZ_NAME}')::date AS day,
               COUNT(*) AS views, COUNT(DISTINCT ue.user_id) AS people
        {base}
        GROUP BY 1, 2
    """), params)).mappings().all()
    areas = (await db.execute(text(f"""
        SELECT cm.club_id::text AS org_id, (ue.created_at AT TIME ZONE '{TRIAL_TZ_NAME}')::date AS day,
               NULLIF(split_part(split_part(ue.path, '?', 1), '/', 3), '') AS area, COUNT(*) AS n
        {base}
          AND split_part(ue.path, '?', 1) ~* '^/admin/[^/]+'
        GROUP BY 1, 2, 3
    """), params)).mappings().all()
    return days, areas


def _step_titles() -> dict:
    from app.routers.onboarding_wizard import GROUPS
    return {s["key"]: s.get("title") or s["key"] for g in GROUPS for s in g["steps"]}


async def build_calendar(db: AsyncSession, start: date, end: date, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    lo, hi = window_bounds(start, end)
    orgs = (await db.execute(
        select(Organisation).options(selectinload(Organisation.module_subscriptions))
        .where(text(trial_summary.LISTED_SQL))
    )).scalars().all()
    outreach = await get_outreach_org(db)
    out = {
        "tz": TRIAL_TZ_NAME,
        "start": start.isoformat(),
        "end": end.isoformat(),
        "today": local_day(now).isoformat(),
        "one_off_emails_readable": outreach is not None,
        "clubs": {},
    }
    if not orgs:
        return out
    ids = [str(o.id) for o in orgs]
    signups = await trial_summary._signup_dates(db, ids)

    clubs: dict = {}
    for o in orgs:
        oid = str(o.id)
        status = trial_summary.club_status(o, mods.account_plan_status(o, now), now)
        signed = signups.get(oid)
        clubs[oid] = {
            "signed_up_on": local_day(signed[0]).isoformat() if signed else None,
            "trial": trial_window(o, status, signed[0] if signed else None),
            "days": defaultdict(lambda: {"emails": [], "steps": [], "activity": None}),
        }

    for r in await _sequence_emails(db, ids, lo, hi):
        clubs[r["org_id"]]["days"][r["day"].isoformat()]["emails"].append({
            "kind": "campaign",
            "sequence_id": r["sequence_id"],
            "sequence_name": r["sequence_name"],
            "step": r["step"],
            "step_name": r["step_name"],
            "template_name": r["template_name"],
            "recipients": int(r["recipients"]),
        })
    if outreach is not None:
        for r in await _one_off_emails(db, outreach.id, ids, lo, hi):
            clubs[r["org_id"]]["days"][r["day"].isoformat()]["emails"].append({
                "kind": "one_off",
                "campaign_id": r["campaign_id"],
                "name": r["name"] or r["subject"],
                "subject": r["subject"],
                "recipients": int(r["recipients"]),
            })
    titles = _step_titles()
    for r in await _setup_steps(db, ids, lo, hi):
        clubs[r["org_id"]]["days"][local_day(r["at"]).isoformat()]["steps"].append({
            "key": r["step"], "title": titles.get(r["step"], r["step"]), "how": r["how"],
        })
    days, areas = await _activity(db, ids, lo, hi)
    for r in days:
        clubs[r["org_id"]]["days"][r["day"].isoformat()]["activity"] = {
            "views": int(r["views"]), "people": int(r["people"]), "areas": [],
        }
    by_day: dict = defaultdict(list)
    for r in areas:
        if r["area"]:
            by_day[(r["org_id"], r["day"].isoformat())].append((int(r["n"]), r["area"]))
    for (oid, d), hits in by_day.items():
        act = clubs[oid]["days"][d]["activity"]
        if act is not None:
            act["areas"] = [a for _, a in sorted(hits, key=lambda h: (-h[0], h[1]))[:AREAS_PER_DAY]]

    for oid, c in clubs.items():
        for d in c["days"].values():
            d["emails"].sort(key=lambda e: (e["kind"] != "campaign", e.get("step") or 0, e.get("name") or ""))
            d["steps"].sort(key=lambda s: s["title"])
        c["days"] = dict(sorted(c["days"].items()))
    out["clubs"] = clubs
    return out
