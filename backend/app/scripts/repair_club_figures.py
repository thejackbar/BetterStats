"""Put right junior grades stored as senior, and games left behind by a club merge.

WHY
---
Oak Park St Francis de Sales, Dec 2026: a player on about 156 senior matches was
announced as "5 from 200", and St Francis games that Craigieburn had synced first
were missing from everybody's totals. Two causes, both in stored rows, so deploying
the code fix alone does not correct a club already on file. See
``services/club_figure_repairs`` for each.

WHAT IT CHANGES
---------------
1. ``grades.category``/``categories`` on grades that still hold the old name rule's
   answer and now read as junior. A category the club chose is never touched, except
   that a club which chose Men's for a grade named like a junior one cannot be told
   apart from the old rule: read the list, and pass ``--keep-senior`` for any of those.
2. ``games.home_org_id``/``away_org_id`` on games still naming a merged-away club.

Then it rebuilds the club's career-sheet import and its milestones, as a sync does.
A milestone newly reached is written undated, so it is not emailed as "just reached".
Each part writes one audit entry, undone from the club's audit page or with ``--undo``.

USAGE
-----
    cd /srv/docker
    export COMPOSE_PROJECT_NAME=bltbox_docker_app

    # dry run, one club (or all)
    docker compose exec -T betterstats-backend \\
      python -m app.scripts.repair_club_figures oak-park-st-francis-de-sales-cricket-club

    # write it
    ... the same command with --apply

    # one part only, or leave named grades as Men's
    ... --only grades        ... --only games        ... --keep-senior "Riverside 12 A|Lakes 16 B"

    # put one part back (dry run, then --apply)
    ... --undo AUDIT_ID
"""
from __future__ import annotations

import argparse
import asyncio
import sys
import uuid

from sqlalchemy import select, text

from app.models.db import ManualEditLog, Organisation, Player, async_session_maker
from app.services import club_figure_repairs as repairs
from app.services import milestone_totals
from app.services.import_reconcile import reconcile_in_session
from app.services.sync import _compute_milestones

STATS = ("matches", "runs", "wickets", "catches")


async def _clubs(session, target: str) -> list:
    if target.lower() == "all":
        return [tuple(r) for r in (await session.execute(
            select(Organisation.id, Organisation.name)
            .where(Organisation.archived_at.is_(None), Organisation.workspace_kind.is_(None))
            .order_by(Organisation.name))).all()]
    try:
        where = Organisation.id == uuid.UUID(target)
    except ValueError:
        where = Organisation.slug == target
    return [tuple(r) for r in (await session.execute(
        select(Organisation.id, Organisation.name).where(where))).all()]


async def _figures(session, org_id, pids) -> dict:
    """{player id: (career figures, figures without junior matches)}"""
    got = await milestone_totals.profile_totals(session, org_id, pids)
    whole = await milestone_totals.totals_under(session, org_id, pids, None)
    out = {}
    for pid in pids:
        split = (got.get(pid) or {}).get("split") or {}
        career = whole.get(pid) or {}
        out[pid] = tuple(tuple(int((src or {}).get(s) or 0) for s in STATS)
                         for src in (career, split.get("without_junior") or career))
    return out


async def _one_club(org_id, name, args, *, quiet: bool) -> bool:
    async with async_session_maker() as session:
        await session.execute(text("SET jit = off"))
        lines, entries = [], []

        async def repair():
            if args.undo is not None:
                log = await session.get(ManualEditLog, args.undo)
                if log is None:
                    raise repairs.Refused(f"No audit entry {args.undo}.")
                n = await repairs.undo(session, org_id, log)
                lines.append(f"  Undo audit entry {args.undo}: {n} row(s) put back.")
                return
            if args.only != "games":
                rows = await repairs.junior_grades_to_fix(session, org_id, args.keep_senior.split("|"))
                by_name: dict = {}
                for r in rows:
                    by_name.setdefault(r["name"], []).append(r)
                for g, rs in by_name.items():
                    lines.append(f"  JUNIOR  {g:<34} {len(rs)} season(s), {sum(r['games'] for r in rs)} games"
                                 f"  ({rs[0]['season']} to {rs[-1]['season']})")
                entry = await repairs.reclassify_junior_grades(session, org_id, rows)
                if entry:
                    entries.append(entry.id)
            if args.only != "grades":
                entry, moved = await repairs.move_merged_games(session, org_id)
                for m in moved:
                    lines.append(f"  GAMES   {len(m['games'])} played as {m['source']} now count for {name}")
                if entry:
                    entries.append(entry.id)

        # Find out whether there is anything to do before the expensive figures.
        async with session.begin_nested() as probe:
            await repair()
            found = bool(lines)
            await probe.rollback()
        if not found:
            if not quiet:
                print(f"{name}: nothing to repair.")
            return False
        lines.clear(); entries.clear()

        people = (await session.execute(
            select(Player.id, Player.display_name_override, Player.name)
            .where(Player.organisation_id == org_id))).all()
        names = {str(p): (o or n) for p, o, n in people}
        pids = sorted(names)
        before = await _figures(session, org_id, pids)
        await repair()
        await reconcile_in_session(session, org_id)   # also forgets the remembered roster grid
        after = await _figures(session, org_id, pids)
        # Last: not a dry run, this commits the repair, its audit entries, the rebuilt
        # import and the milestones together.
        report = await _compute_milestones(session, pids, org_id, reconcile=True,
                                           dry_run=not args.apply, catch_up=True)

    print(f"\n{name}")
    print("\n".join(lines))
    changed = [p for p in pids if before[p] != after[p]]
    changed.sort(key=lambda p: -abs(before[p][1][0] - after[p][1][0]))
    if changed:
        print(f"\n  {len(changed)} player(s) change. Matches/runs/wickets/catches, then the same without junior matches.")
    for p in changed[:None if args.all_players else 40]:
        f = lambda t: "/".join(map(str, t))  # noqa: E731
        print(f"  {names[p]:<30} {f(before[p][0])} -> {f(after[p][0])}   senior {f(before[p][1])} -> {f(after[p][1])}")
    if len(changed) > 40 and not args.all_players:
        print(f"  ... and {len(changed) - 40} more (--all-players lists them)")
    for word, key in (("REMOVE", "removed"), ("ADD", "added")):
        for pid, mt, value in sorted(report[key], key=lambda x: (names.get(str(x[0]), ""), x[1], x[2])):
            print(f"  {word} milestone  {names.get(str(pid), pid):<30} {value:>6,} {mt}")
    if args.apply:
        for e in entries:
            print(f"  Audit entry {e} (undo from the club's audit page, or with --undo {e}).")
        from app.services import public_cache
        if public_cache.schedule(org_id, "manual", delay=0):
            await public_cache.wait_idle(org_id)
    return True


def parse(argv) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("target", help="club id, slug, or all")
    p.add_argument("--apply", action="store_true")
    p.add_argument("--only", choices=("grades", "games"))
    p.add_argument("--keep-senior", default="", help="grade names to leave as they are, separated by |")
    p.add_argument("--undo", type=int, metavar="AUDIT_ID")
    p.add_argument("--all-players", action="store_true")
    return p.parse_args(argv)


async def run(args) -> int:
    async with async_session_maker() as session:
        clubs = await _clubs(session, args.target)
    if not clubs:
        print(f"No club found for {args.target!r}")
        return 1
    if len(clubs) > 1 and args.undo is not None:
        print("--undo names one club's change: give that club, not all.")
        return 2
    n = 0
    for org_id, name in clubs:
        try:
            n += await _one_club(org_id, name, args, quiet=len(clubs) > 1)
        except repairs.Refused as e:
            print(f"{name}: {e}")
            return 1
    print(f"\n{n} club(s) {'repaired' if args.apply else 'to repair'}.")
    if not args.apply:
        print("DRY RUN: nothing changed. Re-run with --apply to write it.")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(line_buffering=True)
    sys.exit(asyncio.run(run(parse(sys.argv[1:]))))
