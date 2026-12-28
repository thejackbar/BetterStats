"""Who was already qualifying for a campaign at the start of today.

"Only new clubs meeting the criteria" means clubs that started qualifying TODAY (the current calendar day in the
campaign's time zone), not clubs that qualified at some point before activation. A segment only says who qualifies now,
so the answer comes from a record taken once a day, just after local midnight, of the entry segment of every draft,
running or paused rolling campaign. A club in that record was already qualifying before today; a club that qualifies
now but is not in it is new today.

It is a record of a moment, so it is only trusted when it is certainly right, and otherwise the older, safer behaviour
applies (everyone who qualifies at activation is left alone). It is never used when:

* no record was taken today (a campaign or segment that did not exist at midnight, or the job missed its window),
* the segment was edited after the record was taken (the edit, not the day, may have brought clubs in).

Leaving a club out can only mean a missed email; including the wrong club means emailing someone who should not be.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import CommsSegment, CommsSequence, Organisation
from app.services import comms_sequences as eng

logger = logging.getLogger(__name__)

#: A record is only taken in this many hours after local midnight. Later than that it would describe the middle of the
#: day, and "already qualifying at the start of today" would quietly stop being true.
TAKE_WITHIN_HOURS = 1
KEEP_DAYS = 8


def _local_day(now: datetime, tz_name: Optional[str]):
    tz = eng._tz(tz_name)
    local = now.astimezone(tz)
    return local, local.date(), tz


async def take_all(session: AsyncSession, now: Optional[datetime] = None) -> dict:
    """Record the entry segment of every draft, running or paused rolling campaign whose local day has just begun.
    Safe to run as often as you like: one record per segment, time zone and day, and none outside the first hour."""
    from sqlalchemy import select
    now = now or datetime.now(timezone.utc)
    stats = {"taken": 0, "skipped_late": 0, "already": 0, "problem": 0}
    rows = (await session.execute(select(CommsSequence).where(
        CommsSequence.schedule_mode == "rolling", CommsSequence.status.in_(("draft", "active", "paused")),
        CommsSequence.entry_segment_id.isnot(None)))).scalars().all()
    seen: set = set()
    for seq in rows:
        local, day, _tz = _local_day(now, seq.timezone)
        key = (seq.entry_segment_id, seq.timezone or eng.DEFAULT_TZ, day)
        if key in seen:
            continue
        seen.add(key)
        if local.hour >= TAKE_WITHIN_HOURS:
            stats["skipped_late"] += 1
            continue
        have = (await session.execute(text(
            "SELECT 1 FROM comms_entry_snapshots WHERE segment_id = :s AND tz = :tz AND day = :d"),
            {"s": str(key[0]), "tz": key[1], "d": day})).first()
        if have:
            stats["already"] += 1
            continue
        try:
            org = await session.get(Organisation, seq.organisation_id)
            units = await eng.segment_units(session, org, seq.entry_segment_id, {}, service=eng.is_service(seq))
        except Exception:  # noqa: BLE001 - one broken segment never stops the others
            logger.exception("entry snapshot failed for segment %s", seq.entry_segment_id)
            await session.rollback()
            stats["problem"] += 1
            continue
        if units is None:
            stats["problem"] += 1
            continue
        import json
        await session.execute(text("""
            INSERT INTO comms_entry_snapshots (segment_id, tz, day, taken_at, unit_keys)
            VALUES (:s, :tz, :d, :at, CAST(:keys AS jsonb)) ON CONFLICT DO NOTHING"""),
            {"s": str(key[0]), "tz": key[1], "d": day, "at": now, "keys": json.dumps(sorted(units))})
        stats["taken"] += 1
    await session.execute(text("DELETE FROM comms_entry_snapshots WHERE day < :d"), {"d": (now - timedelta(days=KEEP_DAYS)).date()})
    await session.commit()
    return stats


async def start_of_today(session: AsyncSession, seq, now: Optional[datetime] = None) -> Optional[set]:
    """The unit keys that were already qualifying at the start of today (campaign time zone), or None when that is
    not known for certain (see the module docstring)."""
    now = now or datetime.now(timezone.utc)
    if seq.entry_segment_id is None:
        return None
    _local, day, _tz = _local_day(now, seq.timezone)
    row = (await session.execute(text("""
        SELECT taken_at, unit_keys FROM comms_entry_snapshots WHERE segment_id = :s AND tz = :tz AND day = :d"""),
        {"s": str(seq.entry_segment_id), "tz": seq.timezone or eng.DEFAULT_TZ, "d": day})).first()
    if row is None:
        return None
    seg = await session.get(CommsSegment, seq.entry_segment_id)
    if seg is None:
        return None
    updated = seg.updated_at
    if updated is not None:
        updated = updated if updated.tzinfo else updated.replace(tzinfo=timezone.utc)
        taken = row[0] if row[0].tzinfo else row[0].replace(tzinfo=timezone.utc)
        if updated > taken:
            return None
    return set(row[1] or [])


async def baseline_for(session: AsyncSession, seq, units: dict, now: Optional[datetime] = None) -> tuple[list, str]:
    """The clubs an "only new clubs" activation leaves alone, and how that was decided.

    ``("start_of_today")``: the clubs in ``units`` that were already qualifying at the start of today. Anyone else in
    ``units`` is new today and is enrolled.
    ``("activation_moment")``: no trustworthy start-of-day record, so everyone qualifying now is left alone."""
    known = await start_of_today(session, seq, now)
    if known is None:
        return list(units), "activation_moment"
    return [k for k in units if k in known], "start_of_today"
