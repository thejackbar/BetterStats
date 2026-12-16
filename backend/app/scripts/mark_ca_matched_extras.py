"""Mark the extras Cricket Australia's own per-grade totals leave out, for a club's whole history.

What it does is `services/ca_matched_extras`: where a player holds more games in a grade than CA's grade
total for them, it reads CA's scorecard for each game in that grade where they did not bat or bowl, and
marks the ones the card shows past the XI (a substitute fielder with a catch keeps the catch). It only
marks when the extras found are no more than the gap, so CA itself agrees each game is extra. The sync
does the same for the seasons it syncs; this covers older seasons.

Dry run by default: prints every grade it would act on and what it would mark. `--apply` writes. Each
mark is a club mark with source `ca_matched` and its own Audit tab entry, so one can be undone there;
taking one off keeps that game as played for good. `--undo --apply` takes off every `ca_matched` mark of
the club (for a club that wants none of them), and does not keep the games as played, so a later run
can mark them again.

Upstream cost: one paced scorecard request per candidate game, cached, bounded by --max-cards. Ctrl-C
stops it before anything is written.

Usage, from the server:
  cd /srv/docker && export COMPOSE_PROJECT_NAME=bltbox_docker_app
  docker compose exec -T betterstats-backend python -m app.scripts.mark_ca_matched_extras <org_id|slug|all> \\
      [--apply] [--max-cards 200] [--pace 0.5] [--year 2016] [--undo]
"""
import argparse
import asyncio
import uuid
from collections import Counter

from sqlalchemy import text

from app.models.db import async_session_maker
from app.services import ca_matched_extras as cx
from app.services import game_exclusions as gx
from app.services import grassroots_scores_client as gr


async def _resolve_org(ref: str) -> list[tuple[str, str]]:
    async with async_session_maker() as s:
        if ref == "all":
            rows = (await s.execute(text("""
                SELECT o.id::text, o.name FROM organisations o
                 WHERE o.archived_at IS NULL AND o.is_active
                   AND EXISTS (SELECT 1 FROM player_season_grade_stats psgs
                                JOIN players p ON p.id = psgs.player_id WHERE p.organisation_id = o.id)
                 ORDER BY o.name"""))).all()
            return [(r[0], r[1]) for r in rows]
        try:
            oid = str(uuid.UUID(ref))
            name = (await s.execute(text("SELECT name FROM organisations WHERE id = CAST(:i AS UUID)"), {"i": oid})).scalar()
        except ValueError:
            row = (await s.execute(text("SELECT id::text, name FROM organisations WHERE slug = :s"), {"s": ref})).first()
            oid, name = (row[0], row[1]) if row else (None, None)
    if not name:
        raise SystemExit(f"No club {ref!r}")
    return [(oid, name)]


async def _season_ids(s, org: str, year) -> list | None:
    if year is None:
        return None
    return [r[0] for r in (await s.execute(text(
        "SELECT id::text FROM seasons WHERE organisation_id = CAST(:o AS UUID) AND year = :y"),
        {"o": org, "y": year})).all()] or ["00000000-0000-0000-0000-000000000000"]


def _print_plan(planned: dict) -> None:
    grades = planned["grades"]
    print(f"  grades where we hold more games than CA's grade total: {len(grades)}")
    for k, n in sorted(Counter(g["outcome"] for g in grades).items()):
        print(f"    {k:<12} {n}")
    for g in grades:
        print(f"\n  {g['outcome']:<11} {g['player_name']}, {g['grade_name']} {g['season_name']}: "
              f"held {g['held']}, CA {g['ca']}, gap {g['gap']}")
        for c in g["candidates"]:
            shape = c.get("shape") or {}
            mark = next((m["reason"] for m in g.get("to_mark") or [] if m["game_id"] == c["game_id"]), None)
            print(f"      {str(c['played_at'])[:10]}  {c['home_team']} v {c['away_team']}  "
                  f"{shape.get('code') or _no_shape(shape)}"
                  f"{(' at ' + str(shape['position'])) if shape.get('position') else ''}"
                  f"{('  -> ' + gx.REASONS[mark]) if mark else ''}  {c['game_id']}")


def _no_shape(shape: dict) -> str:
    if not shape:
        return "card not read (allowance used up)"
    if shape.get("slot") is None:
        return "no card from CA, or not on its team sheet"
    return "inside the XI, or the side never batted"


async def _undo(org: str, apply: bool) -> int:
    async with async_session_maker() as s:
        ids = [r[0] for r in (await s.execute(text(
            "SELECT id FROM game_exclusions WHERE organisation_id = CAST(:o AS UUID) AND source = :src ORDER BY id"),
            {"o": org, "src": cx.SOURCE})).all()]
        print(f"  automatic marks: {len(ids)}")
        if not apply or not ids:
            return 0
        pids = set()
        for i in ids:
            snap = await gx.unmark(s, org, i, remember=False)
            if snap:
                pids.add(snap["player_id"])
                await gx.log_edit(s, org, None, "delete", i, "Automatic mark taken off by mark_ca_matched_extras --undo",
                                  snap, None)
        await s.commit()
        await _after(s, org, pids)
        return len(ids)


async def _after(s, org: str, player_ids) -> None:
    """What a mark made on the match page sets off: milestones counted again, the public pages rebuilt."""
    from app.services import public_cache
    from app.services.sync import _compute_milestones
    if player_ids:
        await _compute_milestones(s, [uuid.UUID(str(p)) for p in player_ids], uuid.UUID(org), reconcile=True)
        await s.commit()
    public_cache.schedule(org, "exclusion", delay=0)
    await public_cache.wait_idle(org)


async def main(args) -> None:
    budget = args.max_cards
    total = 0
    for org, name in await _resolve_org(args.org):
        print(f"\n######## {name} ({org})")
        if args.undo:
            total += await _undo(org, args.apply)
            continue
        if budget <= 0:
            print("  --max-cards allowance used up; this club and later ones were not read")
            break

        async def fetch(gid):
            return await gr.get_match_scorecard(gid)

        async with async_session_maker() as s:
            planned = await cx.plan(s, org, fetch, season_ids=await _season_ids(s, org, args.year),
                                    max_cards=budget, pace=args.pace)
            budget -= planned["cards_read"]
            _print_plan(planned)
            if not args.apply:
                continue
            done = await cx.apply(s, org, planned)
            await s.commit()
            print(f"\n  marked {len(done)}")
            total += len(done)
            await _after(s, org, {d["player_id"] for d in done})
    print(f"\nscorecards read: {args.max_cards - budget} of {args.max_cards} allowed. "
          + (f"{total} written." if args.apply else "Dry run: nothing was written (add --apply)."))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("org", help="org id, club slug, or 'all'")
    ap.add_argument("--apply", action="store_true", help="write the marks (default: dry run)")
    ap.add_argument("--max-cards", type=int, default=200, help="most scorecards to read in the whole run")
    ap.add_argument("--pace", type=float, default=0.5, help="seconds to wait after each scorecard request")
    ap.add_argument("--year", type=int, default=None, help="only seasons with this year")
    ap.add_argument("--undo", action="store_true", help="take off every automatic mark (with --apply)")
    asyncio.run(main(ap.parse_args()))
