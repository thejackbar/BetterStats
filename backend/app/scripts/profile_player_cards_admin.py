"""Time the Player Cards admin page's server work for one club, statement by statement. Read only.

    python -m app.scripts.profile_player_cards_admin <club-slug>

Runs the bodies of GET /player-cards/settings, /overview and /activity in turn, as the page does, and prints each
step's time and every SQL statement that took longer than half a second (with the first 400 characters of it).
"""
import asyncio
import os
import sys
import time

from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models.db import Organisation
from app.routers import player_cards_admin as route
from app.services import player_card_admin as insight
from app.services import player_cards as cards

SLOW = 0.5


async def main(slug: str) -> None:
    engine = create_async_engine(os.environ["DATABASE_URL"])
    starts: dict = {}

    @event.listens_for(engine.sync_engine, "before_cursor_execute")
    def _before(conn, cur, stmt, params, ctx, many):
        starts[id(cur)] = time.monotonic()

    @event.listens_for(engine.sync_engine, "after_cursor_execute")
    def _after(conn, cur, stmt, params, ctx, many):
        dt = time.monotonic() - starts.pop(id(cur), time.monotonic())
        if dt >= SLOW:
            print(f"    SLOW SQL {dt:7.2f}s  {' '.join(stmt.split())[:400]}", flush=True)

    Session = async_sessionmaker(engine, expire_on_commit=False)
    async with Session() as db:
        club = (await db.execute(select(Organisation).where(Organisation.slug == slug))).scalar_one_or_none()
        if club is None:
            sys.exit(f"no club with slug {slug!r}")
        settings = await cards.load_settings(db, club.id)
        print(f"club {club.name} ({club.id}), include_juniors={settings['include_juniors']}", flush=True)

        async def step(label, coro):
            print(f"-- {label}", flush=True)
            t = time.monotonic()
            try:
                out = await coro
            except Exception as exc:  # noqa: BLE001 - report and carry on to the next step
                print(f"   FAILED after {time.monotonic() - t:.2f}s: {exc!r}", flush=True)
                await db.rollback()
                return None
            print(f"   {time.monotonic() - t:.2f}s", flush=True)
            return out

        await step("snapshot: club players", cards._club_players(db, club.id))
        await step("snapshot: junior lookup", cards._junior_only(db, club.id))
        cards.forget(club.id)
        snap = await step("snapshot: whole build (fresh)", cards.club_snapshot(db, club, fresh=True))
        await step("settings route body (_payload)", route._payload(db, club))
        if snap is not None:
            await step("overview", insight.overview(db, club, snap))
            await step("activity", insight.activity(db, club, snap))
    await engine.dispose()


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    asyncio.run(main(sys.argv[1]))
