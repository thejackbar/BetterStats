"""Which clubs the automatic home-page picture job draws (club_page_images.candidates), on a real Postgres.

Reported: Melville Cricket Club registered again on 18/12/2026 after its trial lapsed. Its welcome email sat
"Held: waiting for the club's home page..." for hours. The job only looked at clubs whose organisations.created_at
was in the last 60 days, and a returning club keeps its first created_at (16/06/2026), so the picture was never
drawn and the email would have gone out a day late without it.

    python -m verification.verify_club_page_candidates
    VERIFY_CONTROL=old python -m verification.verify_club_page_candidates   # the old SQL: must FAIL the returning club
"""
from __future__ import annotations

import asyncio
import datetime as dt
import os
import sys
import tempfile
import uuid

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

DB_URL = os.environ.get("VERIFY_DATABASE_URL", "postgresql+asyncpg://postgres:pw@127.0.0.1:5432/verify_page_candidates")
os.environ["DATABASE_URL"] = DB_URL

from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402

from app.models.db import (  # noqa: E402
    Base, MarketingClub, Organisation, OrgModuleSubscription, Player, SelfServeIdempotencyKey,
)
from app.services import club_page_images as cpi  # noqa: E402
from app.services import club_teaser_images  # noqa: E402

CONTROL = os.environ.get("VERIFY_CONTROL", "")
FAILS: list[str] = []
TMP = tempfile.mkdtemp(prefix="club-page-cands-")
club_teaser_images.image_root = lambda: __import__("pathlib").Path(TMP)   # no picture exists for anyone

if CONTROL == "old":
    import inspect
    import re
    src = inspect.getsource(cpi.candidates)
    src = re.sub(r"GREATEST\(o\.created_at, reg\.at\)", "o.created_at", src)
    src = re.sub(r"\s*-- A club whose trial lapsed.*?\) reg ON true", "", src, flags=re.S)
    ns: dict = {}
    exec(compile(src, "candidates_old", "exec"), cpi.__dict__, ns)   # noqa: S102 - control run only
    cpi.candidates = ns["candidates"]


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'}  {name}{'' if ok else f'  ({detail})'}")
    if not ok:
        FAILS.append(name)


async def main() -> int:
    engine = create_async_engine(DB_URL)
    async with engine.begin() as conn:
        await conn.execute(text("DROP SCHEMA public CASCADE"))
        await conn.execute(text("CREATE SCHEMA public"))
        await conn.run_sync(Base.metadata.create_all)
    Session = async_sessionmaker(engine, expire_on_commit=False)
    now = dt.datetime.now(dt.timezone.utc)

    async with Session() as db:
        async def club(label, *, created, registrations=()):
            o = Organisation(id=uuid.uuid4(), name=f"{label} CC", slug=f"{label.lower()}-cc", is_active=True,
                             created_at=created)
            db.add(o)
            await db.flush()
            db.add(MarketingClub(id=uuid.uuid4(), name=o.name, grassroots_guid=f"g-{label}", existing_org_id=o.id,
                                 utm_code=o.slug, state="WA"))
            db.add(OrgModuleSubscription(id=uuid.uuid4(), organisation_id=o.id, module_key="core", status="trial",
                                         trial_ends_at=now + dt.timedelta(days=14)))
            db.add(Player(id=str(uuid.uuid4()), organisation_id=o.id, name=f"{label} Player"))
            for i, at in enumerate(registrations):
                db.add(SelfServeIdempotencyKey(idempotency_key=f"{label}-{i}", email=f"a@{label}.test",
                                               status="completed", org_id=o.id, created_at=at))
            await db.flush()

        await club("Returning", created=now - dt.timedelta(days=185),
                   registrations=[now - dt.timedelta(days=185), now - dt.timedelta(minutes=90)])
        await club("Brandnew", created=now - dt.timedelta(hours=2), registrations=[now - dt.timedelta(hours=2)])
        await club("Oldtimer", created=now - dt.timedelta(days=185), registrations=[now - dt.timedelta(days=185)])
        await db.commit()

        got = [c["slug"] for c in await cpi.candidates(db, 50)]
        print(f"\n── {'CONTROL (old SQL)' if CONTROL else 'shipped'}: due = {got}")
        check("a club that registered again 90 minutes ago is due a picture", "returning-cc" in got, got)
        check("a brand-new club is still due a picture", "brandnew-cc" in got, got)
        check("an old club that never registered again is not", "oldtimer-cc" not in got, got)
        check("newest registration first", got[:2] == ["returning-cc", "brandnew-cc"], got)
        one = [c["slug"] for c in await cpi.candidates(db, 50, club_slug="returning-cc")]
        check("asking for the returning club by name finds it", one == ["returning-cc"], one)

    await engine.dispose()
    print(f"\n{len(FAILS)} failure(s)")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
