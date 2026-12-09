"""The picture of a club's live home page, embedded in its welcome email.

  GET /public/club-page/{slug}/image.png

Unauthenticated, like the page it shows. The file is drawn by
``services/club_page_images`` and is only served while the club's page is itself public: an
archived or paused club, or one that has since put its site behind a Draft PIN, answers 404, so
a picture already sitting in somebody's inbox stops loading rather than leaking a page the club
has locked. No rate limit, for the same reason as the teaser pictures: mail clients and image
proxies fetch from shared addresses in bursts. It is one indexed lookup and a file read. The
address carries ``?v=<mtime>``, so it can be cached hard and a redraw gets a new address.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import get_db
from app.services import club_page_images

router = APIRouter(prefix="/public/club-page", tags=["public-club-page"])


@router.get("/{slug}/image.png")
async def get_club_page_image(slug: str, db: AsyncSession = Depends(get_db)):
    if not club_page_images.valid_slug(slug):
        raise HTTPException(status_code=404, detail="Not found")
    public = await db.scalar(text("""
        SELECT 1 FROM organisations
        WHERE slug = :s AND archived_at IS NULL AND is_active
          AND NOT COALESCE(password_protected, false)
    """), {"s": slug})
    path = club_page_images.image_path(slug)
    if not public or not path.is_file():
        raise HTTPException(status_code=404, detail="Not found")
    return FileResponse(path, media_type="image/png",
                        headers={"Cache-Control": "public, max-age=86400", "X-Robots-Tag": "noindex"})
