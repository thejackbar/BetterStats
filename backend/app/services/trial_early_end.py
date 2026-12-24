"""A module's trial that was cut short: writing the record, and reading whether it still counts.

WRITE. ``note`` is called from the three places in ``services/module_subscriptions`` that can end a running
trial before its time: the end date is moved earlier, the module is removed, or the trial is cancelled. It
adds one row to the caller's own session, so it commits or rolls back with the change it describes. It never
raises: the record is a by-product and must not be able to fail the change.

A trial that simply runs out is never recorded, and neither is a club buying the module.

READ. ``early_end_exists`` is the one definition of "ended early", as SQL. A record counts while nothing has
happened since to give the module back:

  * no row for the module is paid (active or past due), and
  * no trial row for the module ends after the record (an extension or a fresh trial), or is open ended.

So extending or restarting a trial clears it without anything being deleted. A record dated in the future (an
end date moved earlier but not yet reached) does not count until that date passes.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import and_, exists, func, or_
from sqlalchemy.orm import aliased, object_session

from app.auth.modules import PAID_STATUSES, STATUS_TRIAL
from app.models.db import ModuleTrialEarlyEnd, OrgModuleSubscription

logger = logging.getLogger(__name__)

HOW_END_MOVED = "end_moved"
HOW_REMOVED = "removed"
HOW_CANCELLED = "cancelled"


def trial_is_running(sub, now: datetime) -> bool:
    """A trial row whose end has not passed (no end date counts as running)."""
    if sub is None or (getattr(sub, "status", None) or "") != STATUS_TRIAL:
        return False
    ends = getattr(sub, "trial_ends_at", None)
    return ends is None or ends > now


def note(org, module_key: str, how: str, *, ended_at: datetime) -> bool:
    """Record that ``module_key``'s trial at ``org`` was cut short. Returns whether a row was added."""
    try:
        session = object_session(org)
        if session is None:
            return False
        session.add(ModuleTrialEarlyEnd(
            id=uuid.uuid4(), organisation_id=org.id, module_key=module_key, ended_at=ended_at, how=how))
        return True
    except Exception:  # noqa: BLE001 - a by-product; never fail the change it describes
        logger.exception("could not record an early trial end for %s / %s", getattr(org, "id", None), module_key)
        return False


def early_end_exists(org_id_col, module_keys: Optional[list] = None):
    """Correlated EXISTS: this organisation has a trial that was ended early and not given back since.

    ``module_keys`` limits it to one billable module's entitlement keys; None is any module."""
    rec = aliased(ModuleTrialEarlyEnd)
    sub = aliased(OrgModuleSubscription)
    given_back = exists().where(
        sub.organisation_id == rec.organisation_id,
        sub.module_key == rec.module_key,
        or_(sub.status.in_(sorted(PAID_STATUSES)),
            and_(sub.status == STATUS_TRIAL,
                 or_(sub.trial_ends_at.is_(None), sub.trial_ends_at > rec.ended_at))),
    )
    where = [rec.organisation_id == org_id_col, rec.ended_at <= func.now(), ~given_back]
    if module_keys is not None:
        where.append(rec.module_key.in_(list(module_keys)))
    return exists().where(*where)
