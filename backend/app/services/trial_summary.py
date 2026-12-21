"""Trial Summary (Better HQ, Reporting): every club that signed up or went on a trial.

One row per club: when it signed up and how, what it is trialling or paying for, when its
trial ends, and what its own people have done in the platform since. Read only, derived on
read (CLAUDE.md rule 4): nothing here is stored, so a corrected trial date or a late sync
shows the next time the page loads.

Who is listed: a club with a self-serve registration (``organisations.signup_source``) or any
module trial ever started (``org_module_subscriptions.trial_started_at``). That covers the
public /trial sign-ups and the clubs we put on a trial ourselves.

Rules this module keeps:

* Module status comes from ``auth.modules.account_plan_status``, the function the club's own
  Account page reads, so the two can never disagree about a trial or a subscription.
* Organisations carry no created_at. The sign-up date is the registration's own timestamp
  (the earliest ``self_serve_idempotency_keys`` row), else the first trial start, else the first
  module row, and the row says which one it used. None of those: no date, never a guess.
* The club admin shown is the club's lead ``club_admin`` user (primary first). Their committee role is
  read ONLY from a role PlayHQ publicly lists for the club (a Club Directory contact stored from the
  crawl, ``source = 'api'``, still listed, not the club mailbox): the same person by email, or by full
  name under another address (``admin_directory_contacts.ContactIndex``, the one "already a contact"
  rule). A role a rep typed, or "Club Admin" written by a registration, is not a committee role.
* A club that registered for a trial more than once (a lapsed trial, then again) is counted from its
  completed ``self_serve_idempotency_keys`` rows, the only record of it: starting a trial again
  overwrites the module's trial dates.
* Season history counts a club's own seasons that hold data, split by origin: ``grassroots_id`` set is
  synced from Cricket Australia (PlayHQ), NULL is entered by hand or imported. Player contact details
  are counts of players with an email or a mobile; the CA sync writes neither, so any on file were
  loaded by the club.
* Setup progress is the club's own wizard figure (stored ``completed_steps`` over the steps for the
  modules it trialled or pays for); steps detected done persist when the wizard is opened.
* Activity counts only the club's own people: page views signed in by a member of that club
  who is not one of our super admins. A super admin looking at a club is not the club using it.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.auth import modules as mods
from app.models.db import Organisation
from app.services import club_trial_window, meta_ads
from app.services.trial_lifecycle import TRIAL_ENDING_SOON_DAYS as ENDING_SOON_DAYS

# "Ending soon" is the window the trial emails, the All Clubs "Ending soon" tab and the
# trials-ending-soon CSV already use, so every surface reads the same clubs.
# The recent-activity window.
RECENT_DAYS = 7
# Days are counted in Perth, the zone the "N days left" count, the trial segments and the Calendar
# view use, so an "active day" here is the same day the calendar draws it on.
LOCAL_TZ = club_trial_window.TRIAL_TZ_NAME

# Who the page lists (the list and the Calendar view read this one clause): a self-serve
# registration, or any module trial ever started.
LISTED_SQL = """(organisations.signup_source IS NOT NULL OR EXISTS (
    SELECT 1 FROM org_module_subscriptions s
    WHERE s.organisation_id = organisations.id AND s.trial_started_at IS NOT NULL))"""

SIGNUP_CHANNELS = {
    "self_serve_ad": "Self-serve, from a tracked link",
    "self_serve_organic": "Self-serve",
}


def club_status(org, plan: list[dict], now: datetime) -> dict:
    """The one headline status of a club, from its plan rows (account_plan_status).

    archived > paused > paying > on trial > trial ended > no modules. A club paying for one
    module and trialling another is paying; its running trial still shows in `trial_ends_at`."""
    trials = [p for p in plan if p["status"] == mods.STATUS_TRIAL]
    paid = [p for p in plan if p["status"] == mods.STATUS_SUBSCRIBED]
    ended = [p for p in plan if p["status"] == mods.STATUS_TRIAL_EXPIRED]
    ends = sorted(p["trial_ends_at"] for p in trials if p["trial_ends_at"])
    trial_ends_at = ends[0] if ends else None
    open_ended = bool(trials) and not ends
    ended_dates = sorted(p["trial_ends_at"] for p in ended if p["trial_ends_at"])

    if getattr(org, "archived_at", None):
        key = "archived"
    elif not getattr(org, "is_active", True) or (org.subscription_status or "") in (mods.STATUS_PAUSED, mods.STATUS_CANCELLED):
        key = "paused"
    elif paid or getattr(org, "stripe_subscription_id", None):
        key = "paying"
    elif trials:
        key = "on_trial"
    elif ended:
        key = "trial_ended"
    else:
        key = "no_modules"

    days_left = None
    left = None
    if trial_ends_at:
        ends = datetime.fromisoformat(trial_ends_at)
        left = (ends - now).total_seconds() / 86400
        # The one count the segments and {{trial_days_left}} use: calendar days in Perth, so a
        # club that signed up today for 14 days reads 14 here too.
        days_left = club_trial_window.days_left(ends, now)
    return {
        "status": key,
        "trial_ends_at": trial_ends_at,
        "trial_open_ended": open_ended,
        "days_left": days_left,
        "ending_soon": key == "on_trial" and left is not None and 0 <= left <= ENDING_SOON_DAYS,
        "trial_ended_at": ended_dates[-1] if (key == "trial_ended" and ended_dates) else None,
    }


async def _signup_dates(db: AsyncSession, ids: list) -> dict:
    rows = (await db.execute(text("""
        SELECT o.id::text AS org_id,
               (SELECT MIN(k.created_at) FROM self_serve_idempotency_keys k WHERE k.org_id = o.id) AS registered_at,
               (SELECT MIN(s.trial_started_at) FROM org_module_subscriptions s WHERE s.organisation_id = o.id) AS trial_at,
               (SELECT MIN(s.created_at) FROM org_module_subscriptions s WHERE s.organisation_id = o.id) AS module_at
        FROM organisations o WHERE o.id = ANY(CAST(:ids AS uuid[]))
    """), {"ids": ids})).mappings().all()
    out = {}
    for r in rows:
        for field, src in (("registered_at", "registration"), ("trial_at", "trial_start"), ("module_at", "first_module")):
            if r[field]:
                out[r["org_id"]] = (r[field], src)
                break
    return out


async def _people(db: AsyncSession, ids: list) -> dict:
    """Members who are not super admins, their latest sign-in, and the contact: the primary
    admin first, then any member with an email (as the trials-ending-soon CSV picks)."""
    rows = (await db.execute(text("""
        SELECT cm.club_id::text AS org_id,
               COUNT(DISTINCT cm.user_id) AS members,
               MAX(u.last_login_at) AS last_login_at,
               (array_agg(COALESCE(NULLIF(u.display_name, ''), NULLIF(TRIM(CONCAT(u.first_name, ' ', u.last_name)), ''), u.username)
                          ORDER BY cm.is_primary_admin DESC, cm.created_at)
                  FILTER (WHERE NULLIF(u.email, '') IS NOT NULL))[1] AS admin_name,
               (array_agg(u.email ORDER BY cm.is_primary_admin DESC, cm.created_at)
                  FILTER (WHERE NULLIF(u.email, '') IS NOT NULL))[1] AS admin_email
        FROM club_memberships cm
        JOIN users u ON u.id = cm.user_id
        WHERE cm.club_id = ANY(CAST(:ids AS uuid[]))
          AND cm.role <> 'super_admin'
          AND NOT EXISTS (SELECT 1 FROM club_memberships sa WHERE sa.user_id = cm.user_id AND sa.role = 'super_admin')
        GROUP BY cm.club_id
    """), {"ids": ids})).mappings().all()
    return {r["org_id"]: r for r in rows}


async def _directory_contacts(db: AsyncSession, ids: list) -> dict:
    """The top-ranked Club Directory contact, for a club with no member who has an email."""
    rows = (await db.execute(text("""
        SELECT DISTINCT ON (mc.existing_org_id) mc.existing_org_id::text AS org_id, c.full_name, c.email
        FROM marketing_clubs mc JOIN marketing_club_contacts c ON c.marketing_club_id = mc.id
        WHERE mc.existing_org_id = ANY(CAST(:ids AS uuid[])) AND NULLIF(c.email, '') IS NOT NULL
        ORDER BY mc.existing_org_id, c.role_rank ASC
    """), {"ids": ids})).mappings().all()
    return {r["org_id"]: r for r in rows}


async def _activity(db: AsyncSession, ids: list, since_recent: datetime) -> dict:
    """Signed-in page views by each club's own people. A page view carries the user, not the
    club, so it is attributed through that user's membership of the club."""
    base = f"""
        FROM club_memberships cm
        JOIN usage_events ue ON ue.user_id = cm.user_id AND ue.event_type = 'page_view'
        WHERE cm.club_id = ANY(CAST(:ids AS uuid[]))
          AND cm.role <> 'super_admin'
          AND NOT EXISTS (SELECT 1 FROM club_memberships sa WHERE sa.user_id = cm.user_id AND sa.role = 'super_admin')
    """
    rows = (await db.execute(text(f"""
        SELECT cm.club_id::text AS org_id,
               COUNT(*) AS views,
               COUNT(*) FILTER (WHERE ue.created_at >= :recent) AS views_recent,
               COUNT(DISTINCT (ue.created_at AT TIME ZONE '{LOCAL_TZ}')::date) AS active_days,
               COUNT(DISTINCT (ue.created_at AT TIME ZONE '{LOCAL_TZ}')::date) FILTER (WHERE ue.created_at >= :recent) AS active_days_recent,
               COUNT(DISTINCT ue.user_id) AS active_people,
               MAX(ue.created_at) AS last_active_at
        {base}
        GROUP BY cm.club_id
    """), {"ids": ids, "recent": since_recent})).mappings().all()
    out = {r["org_id"]: dict(r) for r in rows}
    # The parts of the admin they used most: the first path segment after /admin.
    areas = (await db.execute(text(f"""
        SELECT org_id, area, n FROM (
            SELECT cm.club_id::text AS org_id,
                   NULLIF(split_part(split_part(ue.path, '?', 1), '/', 3), '') AS area,
                   COUNT(*) AS n,
                   ROW_NUMBER() OVER (PARTITION BY cm.club_id ORDER BY COUNT(*) DESC) AS rk
            {base}
              AND split_part(ue.path, '?', 1) ~* '^/admin/[^/]+'
            GROUP BY cm.club_id, area
        ) t WHERE rk <= 3 AND area IS NOT NULL ORDER BY org_id, n DESC
    """), {"ids": ids})).mappings().all()
    for a in areas:
        out.setdefault(a["org_id"], {}).setdefault("top_areas", []).append({"area": a["area"], "views": int(a["n"])})
    return out


async def _data(db: AsyncSession, ids: list) -> dict:
    """What the club has in the platform: players, games on record, and its last sync."""
    rows = (await db.execute(text("""
        SELECT o::text AS org_id,
               (SELECT COUNT(*) FROM players p WHERE p.organisation_id = o) AS players,
               (SELECT COUNT(*) FROM players p WHERE p.organisation_id = o AND NULLIF(TRIM(p.email), '') IS NOT NULL) AS players_with_email,
               (SELECT COUNT(*) FROM players p WHERE p.organisation_id = o AND NULLIF(TRIM(p.phone), '') IS NOT NULL) AS players_with_mobile,
               (SELECT COUNT(*) FROM comms_contacts cc WHERE cc.organisation_id = o AND cc.source = 'import') AS emails_imported,
               (SELECT COUNT(*) FROM games g WHERE g.home_org_id = o OR g.away_org_id = o) AS games,
               (SELECT MAX(r.completed_at) FROM sync_runs r WHERE r.org_id = o AND r.status = 'success') AS last_sync_at,
               (SELECT r.status FROM sync_runs r WHERE r.org_id = o ORDER BY r.started_at DESC LIMIT 1) AS last_sync_status
        FROM unnest(CAST(:ids AS uuid[])) AS o
    """), {"ids": ids})).mappings().all()
    return {r["org_id"]: r for r in rows}


def _clean(v) -> str:
    return " ".join(str(v or "").split())


def admin_full_name(a: dict) -> str | None:
    """First and last name where the account has both; else the name as typed (display name), the
    first name, then the username. A two-field trial sign-up often holds only a first name."""
    first, last = _clean(a.get("first_name")), _clean(a.get("last_name"))
    if first and last:
        return f"{first} {last}"
    return _clean(a.get("display_name")) or first or last or _clean(a.get("username")) or None


async def _admins(db: AsyncSession, ids: list) -> dict:
    """org_id -> every club_admin user (never a super admin), the primary admin first."""
    rows = (await db.execute(text("""
        SELECT cm.club_id::text AS org_id, u.first_name, u.last_name, u.display_name, u.username, u.email,
               cm.is_primary_admin
        FROM club_memberships cm JOIN users u ON u.id = cm.user_id
        WHERE cm.club_id = ANY(CAST(:ids AS uuid[])) AND cm.role = 'club_admin'
          AND NOT EXISTS (SELECT 1 FROM club_memberships sa WHERE sa.user_id = cm.user_id AND sa.role = 'super_admin')
        ORDER BY cm.club_id, cm.is_primary_admin DESC, cm.created_at
    """), {"ids": ids})).mappings().all()
    out: dict = {}
    for r in rows:
        out.setdefault(r["org_id"], []).append(dict(r))
    return out


async def _committee(db: AsyncSession, ids: list) -> dict:
    """org_id -> the roles PlayHQ publicly lists for the club, as stored in the Club Directory: crawled
    (``source = 'api'``), still listed (not ``former_at``), with a role, and neither the club's generic
    mailbox nor a hand-added rank."""
    from app.services.club_directory import _CLUB_CONTACT_RANK, _HAND_ADDED_RANK
    rows = (await db.execute(text("""
        SELECT mc.existing_org_id::text AS org_id, c.full_name, c.email, c.role
        FROM marketing_clubs mc JOIN marketing_club_contacts c ON c.marketing_club_id = mc.id
        WHERE mc.existing_org_id = ANY(CAST(:ids AS uuid[]))
          AND c.source = 'api' AND c.former_at IS NULL AND NULLIF(TRIM(c.role), '') IS NOT NULL
          AND c.role_rank <> :mailbox AND c.role_rank <> :hand
        ORDER BY mc.existing_org_id, c.role_rank ASC, c.created_at
    """), {"ids": ids, "mailbox": _CLUB_CONTACT_RANK, "hand": _HAND_ADDED_RANK})).mappings().all()
    out: dict = {}
    for r in rows:
        out.setdefault(r["org_id"], []).append(r)
    return out


def admin_committee_role(admin: dict | None, listed: list) -> dict:
    """Whether the lead admin is one of the publicly listed committee, and in what role.
    ``listed`` is False when the club has no listed committee to check against (say so, do not guess)."""
    from types import SimpleNamespace
    from app.services.admin_directory_contacts import ContactIndex, _name_keys
    if not admin:
        return {"role": None, "committee_listed": bool(listed), "on_committee": None}
    index = ContactIndex([SimpleNamespace(email=c["email"], full_name=c["full_name"], role=c["role"], former_at=None)
                          for c in listed])
    email = _clean(admin.get("email")).lower() or None
    hit, via = index.find(email=email, name=admin_full_name(admin) or "", name_keys=_name_keys(SimpleNamespace(**{
        k: admin.get(k) for k in ("display_name", "first_name", "last_name")})))
    return {"role": hit.role if hit is not None else None, "committee_listed": bool(listed),
            "on_committee": (hit is not None) if listed else None, "matched_by": via}


async def _places(db: AsyncSession, ids: list) -> dict:
    """org_id -> the Club Directory's suburb and state, for a club whose own address is blank."""
    rows = (await db.execute(text("""
        SELECT DISTINCT ON (mc.existing_org_id) mc.existing_org_id::text AS org_id, mc.suburb, mc.state
        FROM marketing_clubs mc
        WHERE mc.existing_org_id = ANY(CAST(:ids AS uuid[]))
        ORDER BY mc.existing_org_id, (NULLIF(TRIM(mc.suburb), '') IS NULL), mc.id
    """), {"ids": ids})).mappings().all()
    return {r["org_id"]: r for r in rows}


async def _registrations(db: AsyncSession, ids: list) -> dict:
    """org_id -> when each completed self-serve registration for the club happened, oldest first. More
    than one means the club registered, its trial ran out, and it registered again."""
    rows = (await db.execute(text("""
        SELECT k.org_id::text AS org_id, array_agg(k.created_at ORDER BY k.created_at) AS at
        FROM self_serve_idempotency_keys k
        WHERE k.org_id = ANY(CAST(:ids AS uuid[])) AND k.status = 'completed'
        GROUP BY k.org_id
    """), {"ids": ids})).mappings().all()
    return {r["org_id"]: list(r["at"]) for r in rows}


async def _history(db: AsyncSession, ids: list) -> dict:
    """org_id -> seasons holding data, split by where they came from."""
    rows = (await db.execute(text("""
        SELECT s.organisation_id::text AS org_id,
               COUNT(*) FILTER (WHERE s.grassroots_id IS NOT NULL) AS synced,
               COUNT(*) FILTER (WHERE s.grassroots_id IS NULL) AS manual
        FROM seasons s
        WHERE s.organisation_id = ANY(CAST(:ids AS uuid[]))
          AND (EXISTS (SELECT 1 FROM games g JOIN grades gr ON gr.id = g.grade_id WHERE gr.season_id = s.id)
               -- A shared fixture the other club synced first is filed under THEIR row of the same
               -- Cricket Australia season, with our side recorded on home_org_id / away_org_id.
               OR (s.grassroots_id IS NOT NULL AND EXISTS (
                   SELECT 1 FROM games g JOIN grades gr ON gr.id = g.grade_id
                   JOIN seasons gs ON gs.id = gr.season_id
                   WHERE gs.grassroots_id = s.grassroots_id
                     AND (g.home_org_id = s.organisation_id OR g.away_org_id = s.organisation_id)))
               OR EXISTS (SELECT 1 FROM manual_games mg WHERE mg.season_id = s.id)
               OR EXISTS (SELECT 1 FROM manual_season_adjustments a WHERE a.season_id = s.id)
               OR EXISTS (SELECT 1 FROM player_season_stats ps WHERE ps.season_id = s.id)
               OR EXISTS (SELECT 1 FROM imported_stats i WHERE i.season_id = s.id))
        GROUP BY s.organisation_id
    """), {"ids": ids})).mappings().all()
    return {r["org_id"]: r for r in rows}


async def _setup(db: AsyncSession, orgs: list, plans: dict) -> dict:
    """org_id -> {done, total}: the club's own Setup wizard figure. Total is the steps for the modules the
    club trialled or pays for (a lapsed club is still measured against what it was trialling), less any
    marked not applicable; done is the stored completed steps."""
    from app.models.db import OnboardingWizardState
    from app.routers.onboarding_wizard import _applicable_groups
    states = {str(r.organisation_id): r for r in (await db.execute(
        select(OnboardingWizardState).where(OnboardingWizardState.organisation_id.in_([o.id for o in orgs]))
    )).scalars().all()}
    out = {}
    for o in orgs:
        oid = str(o.id)
        entitled: set = set()
        for m in plans.get(oid, []):
            if m["status"] in (mods.STATUS_TRIAL, mods.STATUS_SUBSCRIBED, mods.STATUS_TRIAL_EXPIRED):
                entitled |= set(mods.MODULE_GROUPS.get(m["module"], (m["module"],)))
        entitled -= {mods.MODULE_CORE}
        st = states.get(oid)
        completed = set((st.completed_steps or []) if st else [])
        na = set((st.na_steps or []) if st else [])
        keys = [s["key"] for g in _applicable_groups(entitled) for s in g["steps"]
                if s["key"] in completed or s["key"] not in na]
        out[oid] = {"done": sum(1 for k in keys if k in completed), "total": len(keys)}
    return out


def _contact(member: dict, directory: dict | None, org) -> dict:
    if member.get("admin_email"):
        return {"admin_name": member.get("admin_name"), "admin_email": member["admin_email"], "contact_source": "club_admin"}
    if directory:
        return {"admin_name": directory["full_name"], "admin_email": directory["email"], "contact_source": "club_directory"}
    if getattr(org, "contact_email", None):
        return {"admin_name": None, "admin_email": org.contact_email, "contact_source": "club_settings"}
    return {"admin_name": None, "admin_email": None, "contact_source": None}


def _iso(v):
    return v.isoformat() if v else None


async def build_summary(db: AsyncSession, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    orgs = (await db.execute(
        select(Organisation)
        .options(selectinload(Organisation.module_subscriptions))
        .where(text(LISTED_SQL))
    )).scalars().all()
    ids = [str(o.id) for o in orgs]
    if not ids:
        return {"clubs": [], "generated_at": now.isoformat(), "recent_days": RECENT_DAYS,
                "ending_soon_days": ENDING_SOON_DAYS}

    signups = await _signup_dates(db, ids)
    people = await _people(db, ids)
    activity = await _activity(db, ids, now - timedelta(days=RECENT_DAYS))
    data = await _data(db, ids)
    directory = await _directory_contacts(db, ids)
    admins = await _admins(db, ids)
    committee = await _committee(db, ids)
    places = await _places(db, ids)
    registrations = await _registrations(db, ids)
    history = await _history(db, ids)
    plans = {str(o.id): mods.account_plan_status(o, now) for o in orgs}
    setup = await _setup(db, orgs, plans)

    clubs = []
    for o in orgs:
        oid = str(o.id)
        plan = plans[oid]
        status = club_status(o, plan, now)
        signed_up = signups.get(oid)
        p = people.get(oid) or {}
        a = activity.get(oid) or {}
        d = data.get(oid) or {}
        attribution = o.signup_attribution if isinstance(o.signup_attribution, dict) else None
        club_admins = admins.get(oid) or []
        lead = club_admins[0] if club_admins else None
        place = places.get(oid) or {}
        town = _clean(o.suburb) or _clean(place.get("suburb")) or None
        state = _clean(o.state) or _clean(place.get("state")) or None
        regs = registrations.get(oid) or []
        h = history.get(oid) or {}
        clubs.append({
            "org_id": oid,
            "name": o.name,
            "slug": o.slug,
            **status,
            "signed_up_at": _iso(signed_up[0]) if signed_up else None,
            "signed_up_from": signed_up[1] if signed_up else None,
            "signup_channel": SIGNUP_CHANNELS.get(o.signup_source or "", "Set up by us"),
            "origin": meta_ads.origin_from_attribution(attribution) if o.signup_source else None,
            "modules": [
                {"module": m["module"], "name": m["name"], "status": m["status"], "trial_ends_at": m["trial_ends_at"]}
                for m in plan if m["status"] in (mods.STATUS_TRIAL, mods.STATUS_SUBSCRIBED, mods.STATUS_TRIAL_EXPIRED)
            ],
            **_contact(p, directory.get(oid), o),
            "town": town,
            "state": state,
            "admin": {
                "name": admin_full_name(lead) if lead else None,
                "email": (lead.get("email") or None) if lead else None,
                "count": len(club_admins),
                **admin_committee_role(lead, committee.get(oid) or []),
            },
            "registrations": {
                "count": len(regs),
                "first_at": _iso(regs[0]) if regs else None,
                "latest_at": _iso(regs[-1]) if regs else None,
                "at": [_iso(x) for x in regs],
            },
            "history": {
                "seasons": int(h.get("synced") or 0) + int(h.get("manual") or 0),
                "synced": int(h.get("synced") or 0),
                "manual": int(h.get("manual") or 0),
            },
            "setup": setup.get(oid) or {"done": 0, "total": 0},
            "members": int(p.get("members") or 0),
            "last_login_at": _iso(p.get("last_login_at")),
            "activity": {
                "views": int(a.get("views") or 0),
                "views_recent": int(a.get("views_recent") or 0),
                "active_days": int(a.get("active_days") or 0),
                "active_days_recent": int(a.get("active_days_recent") or 0),
                "active_people": int(a.get("active_people") or 0),
                "last_active_at": _iso(a.get("last_active_at")),
                "top_areas": a.get("top_areas") or [],
            },
            "data": {
                "players": int(d.get("players") or 0),
                "games": int(d.get("games") or 0),
                "players_with_email": int(d.get("players_with_email") or 0),
                "players_with_mobile": int(d.get("players_with_mobile") or 0),
                "emails_imported": int(d.get("emails_imported") or 0),
                "last_sync_at": _iso(d.get("last_sync_at")),
                "last_sync_status": d.get("last_sync_status"),
            },
        })

    _floor = ""
    clubs.sort(key=lambda c: c["signed_up_at"] or _floor, reverse=True)
    return {"clubs": clubs, "generated_at": now.isoformat(), "recent_days": RECENT_DAYS,
            "ending_soon_days": ENDING_SOON_DAYS}
