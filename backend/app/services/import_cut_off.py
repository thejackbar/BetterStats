"""Set, change or clear the last season a committed career sheet covers.

A sheet can say it stops at a season ("Statistics - up until the end of
2023-24.xlsx"), and since v9.149.1 the importer asks for that at upload
(``import_batches.through_year``). A sheet uploaded before that, or with the
box left empty, is read as the career as at its upload day, so the online
games of any season between the sheet's last season and the upload are
absorbed into it instead of being added on top.

This sets the cut-off on a batch after the fact. It changes one batch row and
nothing the club typed: the club's figures (``imported_stats``) are untouched,
and ``import_effective_deltas`` is derived from them and rebuilt by
``import_reconcile``. Every change writes one entry to the club's audit log
(``manual_edit_logs``, target ``import_batches``, action ``set_cut_off``) with
the old and new cut-off, and that entry can be undone from the audit page or
with ``scripts/import_sheet_cut_off --undo``.

The caller rebuilds the deltas and the milestones afterwards; this module only
writes the batch row and the audit entry, so a dry run can roll it all back.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import ImportBatch, ImportedStat, ManualEditLog
from app.services.import_reconcile import through_label_for
from app.services.season_resolve import season_start_year

AUDIT_TABLE = "import_batches"
AUDIT_ACTION = "set_cut_off"


class Refused(Exception):
    """A change that cannot be made, with the reason a person can read."""


def parse_through(raw: Optional[str]) -> Optional[int]:
    """"2023/24" or "2023-24" -> 2023. "none" or empty clears the cut-off (None).

    Only a consecutive pair is read, as at upload (``routers/imports._through``):
    a bare year is ambiguous.
    """
    text = (raw or "").strip()
    if not text or text.lower() in ("none", "clear"):
        return None
    year = season_start_year(text)
    if year is None or not (1850 <= year <= datetime.now(timezone.utc).year + 1):
        raise Refused(f"{raw!r} is not a season. Write it as two years, like 2023/24.")
    return year


async def find_batch(session: AsyncSession, org_id, ref: str) -> ImportBatch:
    """A committed, live batch of this club, by id or by its exact file name."""
    q = select(ImportBatch).where(ImportBatch.organisation_id == org_id)
    try:
        q = q.where(ImportBatch.id == uuid.UUID(str(ref)))
    except (ValueError, AttributeError):
        q = q.where(ImportBatch.filename == ref)
    found = (await session.execute(q)).scalars().all()
    if not found:
        raise Refused(f"No import called {ref!r} at this club.")
    if len(found) > 1:
        raise Refused(f"{len(found)} imports are called {ref!r}. Give the batch id instead: "
                      + ", ".join(str(b.id) for b in found))
    batch = found[0]
    if batch.status != "committed" or batch.undone_at is not None:
        raise Refused(f"That import is {batch.status}, not a live committed import.")
    return batch


async def batch_player_ids(session: AsyncSession, batch_id) -> list:
    return list((await session.execute(
        select(ImportedStat.player_id).where(ImportedStat.import_batch_id == batch_id).distinct()
    )).scalars().all())


async def set_cut_off(session: AsyncSession, org_id, batch: ImportBatch, year: Optional[int],
                      user_id=None, why: str = "") -> ManualEditLog:
    """Write the cut-off and its audit entry. Flushes, never commits."""
    if batch.organisation_id != org_id:
        raise Refused("That import belongs to another club.")
    before = {"batch_id": str(batch.id), "through_year": batch.through_year,
              "through_label": batch.through_label}
    if batch.through_year == year:
        raise Refused(f"That import already reads {through_label_for(year) or 'as at its upload'}.")
    batch.through_year = year
    batch.through_label = through_label_for(year)
    after = {"batch_id": str(batch.id), "through_year": year, "through_label": batch.through_label}
    name = batch.filename or str(batch.id)
    summary = (f"Import “{name}” now reads as a history up to the end of {batch.through_label}"
               if year is not None else
               f"Import “{name}” now reads as the career on the day it was uploaded")
    if why:
        summary += f" ({why})"
    entry = ManualEditLog(
        organisation_id=org_id, user_id=user_id, action=AUDIT_ACTION,
        target_table=AUDIT_TABLE, target_id=str(batch.id), summary=summary,
        before_json=before, after_json=after,
    )
    session.add(entry)
    await session.flush()
    return entry


async def undo_cut_off(session: AsyncSession, org_id, log: ManualEditLog, user_id=None) -> ImportBatch:
    """Put the batch's earlier cut-off back and mark the entry undone. Flushes, never commits.

    Refused when the batch has been changed again since, so an older undo never
    overwrites a newer change.
    """
    if log.organisation_id != org_id or log.target_table != AUDIT_TABLE or log.action != AUDIT_ACTION:
        raise Refused("That audit entry is not a cut-off change at this club.")
    if log.undone_at is not None:
        raise Refused("That change has already been undone.")
    batch = await session.get(ImportBatch, uuid.UUID(log.target_id))
    if batch is None or batch.organisation_id != org_id:
        raise Refused("The import that change was made to is no longer there.")
    if batch.undone_at is not None:
        raise Refused("That import has been undone, so its cut-off no longer counts.")
    after = log.after_json or {}
    if batch.through_year != after.get("through_year"):
        raise Refused("The cut-off has been changed again since. Undo the later change first.")
    before = log.before_json or {}
    batch.through_year = before.get("through_year")
    batch.through_label = before.get("through_label")
    log.undone_at = datetime.now(timezone.utc)
    log.undone_by_user_id = user_id
    await session.flush()
    return batch
