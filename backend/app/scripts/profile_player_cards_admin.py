"""Time the Player Cards admin page's server work for one club, statement by statement. Read only.

    python -m app.scripts.profile_player_cards_admin <club-slug>

Runs the bodies of GET /player-cards/settings, /overview and /activity in turn, as the page does, and prints each
step's time and every SQL statement that took longer than half a second (with the first 400 characters of it).
"""
import asyncio
import sys
import time

from sqlalchemy import event, select, text

from app.models.db import Organisation, async_session_maker, engine
from app.routers import player_cards_admin as route
from app.services import player_card_admin as insight
from app.services import player_cards as cards

SLOW = 0.5


async def main(slug: str) -> None:
    # The app's own engine, so every statement runs with the app's connection settings (JIT off among them);
    # a bare engine times JIT compiling that the live page never pays.
    starts: dict = {}

    @event.listens_for(engine.sync_engine, "before_cursor_execute")
    def _before(conn, cur, stmt, params, ctx, many):
        starts[id(cur)] = time.monotonic()

    @event.listens_for(engine.sync_engine, "after_cursor_execute")
    def _after(conn, cur, stmt, params, ctx, many):
        dt = time.monotonic() - starts.pop(id(cur), time.monotonic())
        if dt >= SLOW:
            print(f"    SLOW SQL {dt:7.2f}s  {' '.join(stmt.split())[:400]}", flush=True)

    async with async_session_maker() as db:
        print(f"jit = {(await db.execute(text('SHOW jit'))).scalar()}", flush=True)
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
        import inspect
        if "fresh" in inspect.signature(route._payload).parameters:
            await step("opening the page: settings (cached snapshot)", route._payload(db, club, fresh=False))
        else:
            print("-- opening the page: skipped, the running code predates v9.174.3.3 (deploy it)", flush=True)
        if snap is not None:
            await step("overview", insight.overview(db, club, snap))
            await step("activity", insight.activity(db, club, snap))
        if snap is not None:
            # The Analysis grid step on its own, read in the shipped chunk size and then in one pass, each from cold.
            from app.services import aggregations as agg
            ids = list(snap["figs"])
            shipped = agg._GRID_CHUNK
            for label, size in ((f"grid matches, chunks of {shipped}", shipped), ("grid matches, one chunk", max(1, len(ids)))):
                agg._GRID_CACHE.clear()
                agg._GRID_CHUNK = size
                try:
                    out = await step(f"{label} ({len(ids)} players)", agg.grid_matches_for_players(db, str(club.id), ids, None, None))
                finally:
                    agg._GRID_CHUNK = shipped
                if out is not None:
                    print(f"   totals checksum {sum(out.values())} over {len(out)} players", flush=True)
    await engine.dispose()


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    asyncio.run(main(sys.argv[1]))
