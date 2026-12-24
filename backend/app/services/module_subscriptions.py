"""Per-module subscription writes (migration 118).

``org_module_subscriptions`` is the source of truth for which modules a club holds
and each module's own status / renewal / trial window. ``organisations.module_overrides``
is kept in sync here as a denormalised currently-held cache, so the fast synchronous
gate in ``app/auth/modules.py`` keeps working everywhere without eager-loading.

Every write goes through here so the cache never drifts. The org passed in must have
its ``module_subscriptions`` relationship loaded (callers selectinload it).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.auth.modules import (
    ALL_MODULES, MODULE_COMMS, MODULE_CORE, STATUS_ACTIVE, STATUS_CANCELLED, STATUS_TRIAL,
    sub_is_live, sub_is_trial_expired, org_default_trial_days, expand_billing_module,
)
from app.models.db import OrgModuleSubscription, Organisation
from app.services import comms_limits


from app.services import trial_early_end  # noqa: E402

def _now() -> datetime:
    return datetime.now(timezone.utc)


def held_module_keys(org, now: datetime | None = None) -> list[str]:
    """The modules a club currently holds (per-module status live, trial not expired).
    Ignores the org-level master switch — a paused club keeps its held set and gets
    it back on unpause, exactly as before."""
    now = now or _now()
    return sorted(
        s.module_key for s in (org.module_subscriptions or [])
        if s.module_key in ALL_MODULES and sub_is_live(s, now)
    )


def recompute_overrides_cache(org, now: datetime | None = None) -> None:
    """Sync ``module_overrides`` to the live held set. Call after every write."""
    org.module_overrides = held_module_keys(org, now)


def _find(org, module_key: str):
    return next((s for s in (org.module_subscriptions or []) if s.module_key == module_key), None)


def _follow_comms_tier(org, module_key: str, previous_status, new_status) -> None:
    """BetterComms sending limits follow the BetterComms module (BetterAdmin
    covers it): going active lifts a Sandbox club to Production, paused or
    cancelled returns it. Every status write below calls this, so no billing
    path (Stripe, invoice, a super admin's convert) has to remember to."""
    if module_key == MODULE_COMMS:
        comms_limits.apply_comms_subscription_tier(org, previous_status, new_status)


def _note_cut_short(org, sub, status, trial_started_at, trial_ends_at, now) -> None:
    """Record an early end when a RUNNING trial's row is replaced by a shorter or cancelled one.

    This is the path the Super Admin club screen takes: its trial "Update" re-posts the trial with new
    dates (``start_trial_billing``), it does not call ``set_trial_end_billing``. The same trial with an
    earlier end is cut short. A trial started afresh (a later start) is a new trial, not a shortened
    one, even when its end happens to fall before the old end. Never raises."""
    try:
        if not trial_early_end.trial_is_running(sub, now):
            return
        if status == STATUS_CANCELLED:
            trial_early_end.note(org, sub.module_key, trial_early_end.HOW_CANCELLED, ended_at=now)
            return
        if status != STATUS_TRIAL or trial_ends_at is None:
            return
        old_start, old_end = sub.trial_started_at, sub.trial_ends_at
        same_trial = (old_start is None or trial_started_at is None
                      or trial_started_at <= old_start + timedelta(minutes=1))
        if same_trial and (old_end is None or trial_ends_at < old_end):
            trial_early_end.note(org, sub.module_key, trial_early_end.HOW_END_MOVED,
                                 ended_at=max(trial_ends_at, now))
    except TypeError:
        pass  # a date with no time zone cannot be compared; the change itself still applies


def upsert_subscription(
    org,
    module_key: str,
    *,
    status: str = STATUS_ACTIVE,
    renewal_date=None,
    trial_started_at: datetime | None = None,
    trial_ends_at: datetime | None = None,
    now: datetime | None = None,
):
    """Create or replace a module's subscription row with the given explicit state,
    then refresh the cache. The caller supplies the full desired state."""
    now = now or _now()
    sub = _find(org, module_key)
    previous_status = sub.status if sub is not None else None
    if sub is None:
        sub = OrgModuleSubscription(organisation_id=org.id, module_key=module_key, started_at=now)
        org.module_subscriptions.append(sub)
    else:
        _note_cut_short(org, sub, status, trial_started_at, trial_ends_at, now)
    sub.status = status
    sub.renewal_date = renewal_date
    sub.trial_started_at = trial_started_at
    sub.trial_ends_at = trial_ends_at
    sub.updated_at = now
    recompute_overrides_cache(org, now)
    _follow_comms_tier(org, module_key, previous_status, status)
    return sub


def start_trial(
    org,
    module_key: str,
    *,
    start: datetime | None = None,
    end: datetime | None = None,
    days: int | None = None,
    now: datetime | None = None,
):
    """Start (or restart) a trial for a module. ``start`` defaults to now and ``end``
    to ``start + days`` (days defaults to the club's Club General Settings value)."""
    now = now or _now()
    start = start or now
    if end is None:
        end = start + timedelta(days=days if days and days > 0 else org_default_trial_days(org))
    return upsert_subscription(
        org, module_key, status=STATUS_TRIAL,
        trial_started_at=start, trial_ends_at=end, now=now,
    )


def set_status(org, module_key: str, status: str, *, renewal_date=..., now: datetime | None = None):
    """Change a module's status (e.g. trial -> active on conversion, or -> paused).
    Leaves trial dates intact; pass ``renewal_date`` to also set the renewal."""
    now = now or _now()
    sub = _find(org, module_key)
    if sub is None:
        return upsert_subscription(
            org, module_key, status=status,
            renewal_date=None if renewal_date is ... else renewal_date, now=now,
        )
    previous_status = sub.status
    # Cancelling a trial that is still running cuts it short.
    if status == STATUS_CANCELLED and trial_early_end.trial_is_running(sub, now):
        trial_early_end.note(org, module_key, trial_early_end.HOW_CANCELLED, ended_at=now)
    sub.status = status
    if renewal_date is not ...:
        sub.renewal_date = renewal_date
    sub.updated_at = now
    recompute_overrides_cache(org, now)
    _follow_comms_tier(org, module_key, previous_status, status)
    return sub


def ensure_core_subscription(org, *, now: datetime | None = None):
    """Make sure a club holds an active BetterStats (Core) subscription. Called when a
    club is created so Core is tracked from day one (the migration backfills existing
    clubs). Requires module_subscriptions loaded (a fresh org has an empty collection)."""
    now = now or _now()
    if _find(org, MODULE_CORE) is None:
        org.module_subscriptions.append(
            OrgModuleSubscription(organisation_id=org.id, module_key=MODULE_CORE,
                                  status=STATUS_ACTIVE, started_at=now)
        )


def reconcile_held_modules(org, desired_keys, *, now: datetime | None = None) -> None:
    """Make the club hold exactly ``desired_keys``: add an ``active`` row (inheriting
    the club's legacy renewal_date) for each newly-granted module, drop the row for
    each removed one, and leave existing rows' status/dates untouched. Backs the
    simple module-toggle UI while keeping the per-module table the source of truth."""
    now = now or _now()
    want = {k for k in (desired_keys or []) if k in ALL_MODULES}
    have = {s.module_key for s in (org.module_subscriptions or [])}
    for key in want - have:
        upsert_subscription(
            org, key, status=STATUS_ACTIVE,
            renewal_date=getattr(org, "renewal_date", None), now=now,
        )
    for key in have - want:
        remove_module(org, key, now=now)
    recompute_overrides_cache(org, now)


def remove_module(org, module_key: str, *, now: datetime | None = None) -> bool:
    """Drop a module entirely (delete the row). Returns True if a row existed."""
    sub = _find(org, module_key)
    if sub is None:
        return False
    previous_status = sub.status
    # Removing a module deletes its row, so this record is all that is left to say
    # a running trial was taken away (services/trial_early_end.py).
    stamp = now or _now()
    if trial_early_end.trial_is_running(sub, stamp):
        trial_early_end.note(org, module_key, trial_early_end.HOW_REMOVED, ended_at=stamp)
    org.module_subscriptions.remove(sub)
    recompute_overrides_cache(org, now or _now())
    # A module taken away is a lapse as far as the sending limit goes.
    _follow_comms_tier(org, module_key, previous_status, STATUS_CANCELLED)
    return True


# ─── Billable-module wrappers ─────────────────────────────────────────────────
# A billable module (BetterAdmin) can cover several entitlement keys; these apply
# the same change to every member so the group always moves as one unit.

def start_trial_billing(org, billing_key: str, *, start=None, end=None, days=None, now=None):
    """Start a trial for a billable module across all its entitlement keys, with the
    SAME start/end for each so the group reads as one trial."""
    now = now or _now()
    start = start or now
    if end is None:
        end = start + timedelta(days=days if days and days > 0 else org_default_trial_days(org))
    return [
        upsert_subscription(org, ek, status=STATUS_TRIAL,
                            trial_started_at=start, trial_ends_at=end, now=now)
        for ek in expand_billing_module(billing_key)
    ]


def set_status_billing(org, billing_key: str, status: str, *, renewal_date=..., now=None):
    now = now or _now()
    return [
        set_status(org, ek, status, renewal_date=renewal_date, now=now)
        for ek in expand_billing_module(billing_key)
    ]


def set_billing_source(org, billing_key: str, source: str | None, *, now=None) -> None:
    """Record what pays for a billable module's current period (migration 308)
    across all its entitlement keys: 'invoice' (BetterCricket annual invoice),
    'stripe' (a Stripe Subscription) or None. Only an 'invoice' row is renewed
    or lapsed by services/invoice_billing.py, so every path that grants a paid
    module stamps it — otherwise a module that moved from invoice to card
    would go on being invoiced."""
    now = now or _now()
    for ek in expand_billing_module(billing_key):
        sub = _find(org, ek)
        if sub is not None:
            sub.billing_source = source
            sub.updated_at = now


def set_trial_end_billing(org, billing_key: str, trial_ends_at, *, now=None) -> None:
    now = now or _now()
    for ek in expand_billing_module(billing_key):
        sub = _find(org, ek)
        if sub is not None:
            # A running trial whose end is moved EARLIER is cut short. The record is dated
            # at the new end (or now, if that is already past), so it starts counting when
            # the trial actually stops and an end moved later again outdates it.
            try:
                old = sub.trial_ends_at
                if (trial_ends_at is not None and trial_early_end.trial_is_running(sub, now)
                        and (old is None or trial_ends_at < old)):
                    trial_early_end.note(org, ek, trial_early_end.HOW_END_MOVED,
                                         ended_at=max(trial_ends_at, now))
            except TypeError:
                pass  # a date with no time zone cannot be compared; the change itself still applies
            sub.trial_ends_at = trial_ends_at
            sub.updated_at = now
    recompute_overrides_cache(org, now)


def remove_billing(org, billing_key: str, *, now=None) -> bool:
    removed = False
    for ek in expand_billing_module(billing_key):
        removed = remove_module(org, ek, now=now) or removed
    return removed


def extend_trial_for_org(org, *, days: int, reset_start: bool, now: datetime | None = None) -> list:
    """A sales rep's "Extend Trial" action — extends every module CURRENTLY
    on trial (status == STATUS_TRIAL) for this org, uniformly. An
    active/paused/cancelled row is left alone; there's no trial there to
    extend.

    ``trial_ends_at`` is always set to ``now + days`` (not the existing end
    date plus ``days``) — "extend by N days, from now" per the brief, so a
    long-expired trial doesn't still read as expired after a rep just
    extended it. ``trial_started_at`` is only reset to ``now`` when
    ``reset_start`` is True (the club's trial had already expired — the
    fresh look the reset gives it), never for an active trial, which keeps
    its original start date and simply gets more runway on the end.

    Requires ``org.module_subscriptions`` to already be loaded. Returns the
    subscription rows that were touched (empty if the org has no module
    currently on trial)."""
    now = now or _now()
    new_end = now + timedelta(days=days)
    touched = []
    for sub in (org.module_subscriptions or []):
        if sub.status != STATUS_TRIAL:
            continue
        if reset_start:
            sub.trial_started_at = now
        sub.trial_ends_at = new_end
        sub.updated_at = now
        touched.append(sub)
    recompute_overrides_cache(org, now)
    return touched


async def sweep_expired_trials(db: AsyncSession, *, now: datetime | None = None) -> list[str]:
    """Refresh the held cache for any club whose trial has passed its end, so
    unloaded synchronous reads drop the module too (the loaded gate already does).
    Returns the affected organisation ids. Commits. The expired row is left as a
    record (status stays ``trial`` with a past end); a super admin converts or
    removes it. Run daily by the scheduler.
    """
    now = now or _now()
    rows = (await db.execute(
        select(OrgModuleSubscription.organisation_id)
        .where(
            OrgModuleSubscription.status == STATUS_TRIAL,
            OrgModuleSubscription.trial_ends_at.isnot(None),
            OrgModuleSubscription.trial_ends_at < now,
        )
        .distinct()
    )).scalars().all()
    affected: list[str] = []
    for org_id in rows:
        org = await db.get(
            Organisation, org_id,
            options=[selectinload(Organisation.module_subscriptions)],
        )
        if org is None:
            continue
        before = list(org.module_overrides or [])
        recompute_overrides_cache(org, now)
        if list(org.module_overrides or []) != before:
            affected.append(str(org_id))
    if affected:
        await db.commit()
    return affected


def align_to_core_renewal(org, billing_key: str, *, today=None) -> dict:
    """Where a module a Super Admin is about to set Active by hand should
    renew, and what that part-year costs, so every module lines up with the
    club's BetterStats renewal date.

    Returns ``{"aligned": bool, "renewal_date": iso|None, "reason": str|None,
    "days", "of_days", "full_price", "amount"}``. ``amount`` is the list price
    prorated from today to the renewal date, in dollars before GST, with no
    bundle discount or code: it is what to collect, not an invoice. When it
    cannot be worked out (BetterStats is not paid, has no renewal date, or
    renews today or in the past) ``aligned`` is False and ``reason`` says why,
    so the screen explains itself instead of leaving a blank date."""
    from zoneinfo import ZoneInfo
    from app.auth.modules import core_renewal_date
    from app.services import billing_pricing

    today = today or _now().astimezone(ZoneInfo("Australia/Perth")).date()
    out = {"module": billing_key, "aligned": False, "renewal_date": None, "reason": None,
           "days": None, "of_days": None, "full_price": None, "amount": None}
    renewal = core_renewal_date(org)
    if renewal is None:
        out["reason"] = ("BetterStats has no renewal date to line this module up with. "
                         "Set BetterStats Active with its renewal date first.")
        return out
    price = next((li["price"] for li in billing_pricing.price_for_addon([billing_key])["line_items"]), None)
    pr = billing_pricing.prorate_to_renewal(price or 0, today, renewal)
    if pr is None:
        out["reason"] = ("BetterStats renews today, has already passed its renewal date or renews more "
                         "than a year away, so there is no part-year to prorate. Set the renewal date by hand.")
        return out
    out.update(aligned=True, renewal_date=renewal.isoformat(), days=pr["days"], of_days=pr["of_days"],
               full_price=price, amount=pr["amount_cents"] / 100 if price else None)
    return out
