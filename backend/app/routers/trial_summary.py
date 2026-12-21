"""Better HQ > Reporting > Trial Summary. Super admins only, read only.
See services/trial_summary.py for who is listed and how each figure is read."""
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import User, get_db
from app.routers.auth import require_super_admin
from app.services import trial_calendar, trial_summary

router = APIRouter(prefix="/club-admin", tags=["trial-summary"])


@router.get("/super/trial-summary")
async def get_trial_summary(
    _: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    """Every club that signed up or went on a trial: sign-up date and channel, modules on
    trial or paid, when the trial ends, and its own people's activity."""
    return await trial_summary.build_summary(db)


@router.get("/super/trial-summary/calendar")
async def get_trial_calendar(
    start: date = Query(..., description="First Perth day to read, YYYY-MM-DD"),
    end: date = Query(..., description="Last Perth day to read, YYYY-MM-DD"),
    _: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    """The Calendar view: each listed club's trial dates, and day by day the emails we sent it,
    the setup steps its people finished and the days they used the admin."""
    try:
        return await trial_calendar.build_calendar(db, start, end)
    except trial_calendar.WindowError as e:
        raise HTTPException(status_code=400, detail=str(e))
