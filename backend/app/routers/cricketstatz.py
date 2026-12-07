"""Import a club's history from its own public CricketStatz site.

A club that keeps its records in CricketStatz pastes the address of its own
club page; this walks every season, every match and every scorecard behind it,
plus the record book CricketStatz has already computed, and writes it into the
manual-game tables so it reaches every existing read path.

    POST /inspect          — what that address holds, before anything is written
    POST /import           — start the pull (a background task; the screen polls)
    GET  /status           — the running or most recent import
    GET  /imports          — past imports
    POST /imports/{id}/undo— remove everything one import wrote
    GET  /records          — the imported record book

Gated by MANAGE_MANUAL_ENTRIES, the same core onboarding capability the
historical CSV importer and the scorecard uploader use — bringing a club's own
history in is onboarding, not a paid add-on.

This is a data-portability path a club runs against its OWN records: one club
at a time, on demand, at the club's instruction. The client keeps a low
concurrency ceiling and identifies itself.
"""
from __future__ import annotations

import asyncio
import logging
import uuid
from typing import Optional, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.capabilities import MANAGE_MANUAL_ENTRIES, require_cap
from app.models.db import Organisation, User, get_db
from app.routers.auth import get_current_club, get_current_user
from app.services import cricketstatz_import as importer
from app.services import match_pairing
from app.services import public_cache
from app.services.cricketstatz_client import CricketStatzUnavailable
from app.services.cricketstatz_import import STALL_AFTER_SECONDS
from app.services.cricketstatz_parse import CricketStatzError, parse_club_url

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/club-admin/cricketstatz",
    tags=["cricketstatz"],
    dependencies=[
        Depends(require_cap(MANAGE_MANUAL_ENTRIES)),
        # An undo and a pairing rebuild change what the public pages show: rebuild their kept answers after
        # them. `/notes` (honours, no figures) is skipped, and so are `/import` and `/stop`: the import runs
        # detached, long after its route returns, and its task schedules the rebuild when it ends.
        Depends(public_cache.rebuild_after("import", skip=("/import", "/stop", "/notes"))),
    ],
)


# Detached import tasks, held so they are not garbage-collected mid-run.
_RUNNING: dict[str, asyncio.Task] = {}


class ClubUrl(BaseModel):
    url: str
    # What to do with the seasons the club ALREADY syncs from Cricket
    # Australia. 'skip' (the default) imports only the history the sync cannot
    # reach; 'cricketstatz' imports them too and marks those seasons so the
    # synced copy steps aside. There is deliberately no option that keeps both
    # — that is the double count this exists to prevent.
    synced_years: Literal["skip", "cricketstatz"] = "skip"
    # HOW THIS COMPETITION SCORES A BARE "absent" on a card, which only the
    # club can answer: 'did_not_bat' adds neither an innings nor a dismissal
    # (Cricket Australia's reading, and the default so nothing changes for a
    # club that never answers), 'out' adds both and the batter wears the duck.
    # It touches the BARE word only - a card that says "absent out" or "absent
    # hurt" has already said which it is and is read as written either way.
    absent_reading: Literal["did_not_bat", "out"] = "did_not_bat"



def _handle(exc: Exception) -> HTTPException:
    if isinstance(exc, CricketStatzError):
        return HTTPException(status_code=422, detail=str(exc))
    if isinstance(exc, CricketStatzUnavailable):
        return HTTPException(status_code=503, detail=str(exc))
    logger.exception("CricketStatz request failed")
    return HTTPException(status_code=500, detail="Could not read that CricketStatz site.")


@router.post("/inspect")
async def inspect(
    body: ClubUrl,
    db: AsyncSession = Depends(get_db),
    club: Organisation = Depends(get_current_club),
):
    """What the club's CricketStatz site holds — shown before anything runs.

    Also what the club ALREADY holds from its Cricket Australia sync, so the
    overlap is on screen before an import runs rather than discovered later as
    a career total that reads half as much again as it should.
    """
    try:
        found = await importer.inspect_club(body.url)
    except Exception as exc:
        raise _handle(exc)
    covered = await importer.synced_coverage(db, club.id)
    found["synced_years"] = sorted(covered)
    found["synced_games"] = sum(covered.values())
    found["superseded_years"] = await importer.superseded_years(db, club.id)
    found["pairing"] = await match_pairing.summary(db, club.id)
    return found


@router.post("/pairing/rebuild")
async def rebuild_pairing(
    db: AsyncSession = Depends(get_db),
    club: Organisation = Depends(get_current_club),
):
    """Work out again which imported matches the sync also holds.

    Runs by itself after an import and after a full sync, so this is the
    escape hatch for a club that has just had matches arrive and would rather
    not wait — and the recovery for a run that stopped part way. Idempotent:
    it re-derives from the data as it stands, so running it twice is running
    it once.
    """
    result = await match_pairing.reconcile_org(db, club.id)
    return result


@router.post("/import")
async def start_import(
    body: ClubUrl,
    db: AsyncSession = Depends(get_db),
    club: Organisation = Depends(get_current_club),
    user: User = Depends(get_current_user),
):
    """Start the full pull. Returns immediately; the screen polls /status."""
    club_id = parse_club_url(body.url)
    if not club_id:
        raise HTTPException(
            status_code=422,
            detail="Paste the link to your club's CricketStatz stats page.",
        )

    running = (await db.execute(text("""
        SELECT id,
               EXTRACT(EPOCH FROM (NOW() - COALESCE(updated_at, started_at))) AS quiet
          FROM cricketstatz_imports
         WHERE organisation_id = :org AND status = 'running'
         ORDER BY started_at DESC LIMIT 1
    """), {"org": str(club.id)})).first()
    if running:
        # An import whose process was lost (a redeploy, a restart) leaves its
        # row 'running' with nothing behind it. Without this the club is locked
        # out of ever trying again.
        if (running[1] or 0) > STALL_AFTER_SECONDS:
            await db.execute(text("""
                UPDATE cricketstatz_imports
                   SET status = 'error', finished_at = NOW(),
                       error = 'Stopped responding — the import was restarted.'
                 WHERE id = :id
            """), {"id": str(running[0])})
            await db.commit()
        else:
            raise HTTPException(
                status_code=409,
                detail="An import is already running for this club.",
            )

    import_id = uuid.uuid4()
    await db.execute(text("""
        INSERT INTO cricketstatz_imports
            (id, organisation_id, club_id, source_url, status, phase,
             created_by_user_id)
        VALUES (:id, :org, :club, :url, 'running', 'starting', :user)
    """), {
        "id": str(import_id), "org": str(club.id), "club": club_id,
        "url": body.url, "user": str(user.id) if user else None,
    })
    await db.commit()

    from app.models.db import async_session_maker

    # Detached, and held so it is not garbage-collected mid-run — the same
    # pattern the opposition-dossier builder uses.
    task = asyncio.create_task(
        importer.run_import(async_session_maker, club.id, import_id, club_id,
                            synced_years=body.synced_years,
                            bare_absent_is_out=body.absent_reading == "out"))
    _RUNNING[str(import_id)] = task
    task.add_done_callback(lambda _t: _RUNNING.pop(str(import_id), None))
    # However it ends (finished, failed or stopped) what it wrote stays, so the public pages' kept answers are
    # rebuilt then, not when this route returns.
    task.add_done_callback(lambda _t: public_cache.schedule(club.id, "import"))

    return {"import_id": str(import_id), "status": "running"}


@router.post("/notes")
async def read_player_notes(
    db: AsyncSession = Depends(get_db),
    club: Organisation = Depends(get_current_club),
):
    """Read the club's player notes and file the honour board, on its own.

    The notes pass is the LAST phase of an import, so it is the first thing a
    run loses when it is cut off — and re-importing to recover it would re-pull
    every scorecard for a pass that needs none of them. Runs against the club's
    most recent import, reusing its batch id, so undoing that import still
    removes the honours it writes.
    """
    row = (await db.execute(text("""
        SELECT id, club_id,
               EXTRACT(EPOCH FROM (NOW() - COALESCE(updated_at, started_at))) AS quiet,
               status
          FROM cricketstatz_imports
         WHERE organisation_id = :org AND undone_at IS NULL
         ORDER BY started_at DESC LIMIT 1
    """), {"org": str(club.id)})).first()
    if not row:
        raise HTTPException(
            status_code=409,
            detail="Import your CricketStatz history first — the honour board "
                   "is read off the players it creates.",
        )
    if row[3] == "running" and (row[2] or 0) <= STALL_AFTER_SECONDS:
        raise HTTPException(
            status_code=409,
            detail="An import is already running for this club.",
        )

    from app.models.db import async_session_maker

    import_id = row[0]
    task = asyncio.create_task(
        importer.run_notes_pass(async_session_maker, club.id, import_id,
                                row[1]))
    _RUNNING[str(import_id)] = task
    task.add_done_callback(lambda _t: _RUNNING.pop(str(import_id), None))
    return {"import_id": str(import_id), "status": "running"}


@router.get("/status")
async def status(db: AsyncSession = Depends(get_db),
                 club: Organisation = Depends(get_current_club)):
    """The running import, or the most recent one."""
    row = (await db.execute(text("""
        SELECT id, club_id, club_name, source_url, status, phase, progress,
               stats, error, started_at, finished_at, undone_at, updated_at,
               EXTRACT(EPOCH FROM (NOW() - COALESCE(updated_at, started_at)))
                   AS seconds_since_progress,
               EXTRACT(EPOCH FROM (NOW() - started_at)) AS seconds_running
          FROM cricketstatz_imports
         WHERE organisation_id = :org
         ORDER BY started_at DESC LIMIT 1
    """), {"org": str(club.id)})).mappings().first()
    club_id = getattr(club, "cricketstatz_club_id", None)
    if not row:
        return {"import": None, "club_id": club_id}

    data = dict(row)
    for key in ("seconds_since_progress", "seconds_running"):
        if data.get(key) is not None:
            data[key] = int(data[key])
    # A club watching a full history come across sees the same figures for
    # long stretches, so say plainly whether it is still moving.
    data["stalled"] = bool(
        data["status"] == "running"
        and (data.get("seconds_since_progress") or 0) > STALL_AFTER_SECONDS
    )
    return {"import": data, "club_id": club_id}


@router.get("/imports")
async def list_imports(db: AsyncSession = Depends(get_db),
                       club: Organisation = Depends(get_current_club)):
    rows = (await db.execute(text("""
        SELECT i.id, i.club_id, i.club_name, i.status, i.phase, i.stats,
               i.error, i.started_at, i.finished_at, i.undone_at,
               (SELECT COUNT(*) FROM manual_games g
                 WHERE g.cricketstatz_import_id = i.id) AS matches
          FROM cricketstatz_imports i
         WHERE i.organisation_id = :org
         ORDER BY i.started_at DESC LIMIT 25
    """), {"org": str(club.id)})).mappings().all()
    return {"imports": [dict(r) for r in rows]}


@router.post("/imports/{import_id}/undo")
async def undo(import_id: uuid.UUID,
               db: AsyncSession = Depends(get_db),
               club: Organisation = Depends(get_current_club)):
    """Remove every match and record one import wrote."""
    owned = (await db.execute(text("""
        SELECT status FROM cricketstatz_imports
         WHERE id = :id AND organisation_id = :org
    """), {"id": str(import_id), "org": str(club.id)})).first()
    if not owned:
        raise HTTPException(status_code=404, detail="No such import.")
    if owned[0] == "running":
        raise HTTPException(
            status_code=409,
            detail="That import is still running — wait for it to finish first.",
        )
    return await importer.undo_import(db, club.id, import_id)


@router.post("/imports/{import_id}/stop")
async def stop(import_id: uuid.UUID,
               db: AsyncSession = Depends(get_db),
               club: Organisation = Depends(get_current_club)):
    """Stop an import that is still marked as running.

    What it has already written is kept — every match is committed as its own
    unit of work — so this ends the run rather than undoing it. Use undo to
    take the matches back out.
    """
    owned = (await db.execute(text("""
        SELECT status FROM cricketstatz_imports
         WHERE id = :id AND organisation_id = :org
    """), {"id": str(import_id), "org": str(club.id)})).first()
    if not owned:
        raise HTTPException(status_code=404, detail="No such import.")
    if owned[0] != "running":
        raise HTTPException(status_code=409, detail="That import is not running.")

    task = _RUNNING.pop(str(import_id), None)
    if task is not None:
        task.cancel()
    await db.execute(text("""
        UPDATE cricketstatz_imports
           SET status = 'stopped', finished_at = NOW(),
               error = 'Stopped by an administrator.'
         WHERE id = :id
    """), {"id": str(import_id)})
    await db.commit()
    return {"stopped": True}


@router.get("/records")
async def records(db: AsyncSession = Depends(get_db),
                  club: Organisation = Depends(get_current_club)):
    """The club's CricketStatz record book, as captured."""
    rows = (await db.execute(text("""
        SELECT mode, section, title, scope, headers, rows, row_count, captured_at
          FROM cricketstatz_records
         WHERE organisation_id = :org
         ORDER BY section, title
    """), {"org": str(club.id)})).mappings().all()
    return {"records": [dict(r) for r in rows]}
