"""Rebuild a club's career-sheet import, and optionally set the last season a sheet covers.

WHY
---
Until this release the import reconciler compared a club's career sheet with
Cricket Australia's season totals only. Where the club holds synced scorecards
for seasons CA keeps no total for, the sheet was added on top of games the
profile already counts (Oak Park St Francis de Sales, Dec 2026: a player on
about 210 games read 300 and the club was emailed a "300 matches" milestone).
The reconciler now counts those scorecards (``import_reconcile._add_held_scorecards``),
and every club's next sync rebuilds its import and its milestones by itself.
This script does the same for one club straight away, shows what moves first,
and can also record that a sheet stops at a season when nobody said so at
upload (``import_batches.through_year``; see ``services/import_cut_off.py``).

WHAT IT CHANGES
---------------
Never the club's own figures (``imported_stats``). It rebuilds the derived
``import_effective_deltas``, reconciles the stored milestones (anything newly
reached is written undated, so a correction is never emailed as "just
reached"), and, with ``--batch``, changes the batch's cut-off and writes one
audit entry the club can undo from the audit page, or with ``--undo``.

USAGE
-----
    cd /srv/docker
    export COMPOSE_PROJECT_NAME=bltbox_docker_app

    # dry run: what the fixed reconciler moves for one club
    docker compose exec -T betterstats-backend \\
      python -m app.scripts.import_sheet_cut_off oak-park-st-francis-de-sales-cricket-club

    # dry run: the same, with a sheet read as stopping at 2023/24
    docker compose exec -T betterstats-backend \\
      python -m app.scripts.import_sheet_cut_off oak-park-st-francis-de-sales-cricket-club \\
        --batch "Statistics - up until the end of 2023-24.xlsx" --through 2023/24

    # write it (prints the audit id)
    ... the same command with --apply

    # put the earlier cut-off back (dry run, then --apply)
    docker compose exec -T betterstats-backend \\
      python -m app.scripts.import_sheet_cut_off oak-park-st-francis-de-sales-cricket-club --undo AUDIT_ID

    # every club with an import, dry run only reports (no --batch with all)
    docker compose exec -T betterstats-backend python -m app.scripts.import_sheet_cut_off all

``--through none`` clears a cut-off. Dry run by default, per the house rule.
"""
from __future__ import annotations

import asyncio
import sys
import uuid
from typing import Optional

from sqlalchemy import select, text

from app.models.db import ManualEditLog, Organisation, Player, async_session_maker
from app.services import import_cut_off as cut
from app.services import milestone_totals
from app.services.import_reconcile import reconcile_in_session
from app.services.sync import _compute_milestones


async def _clubs(session, target: str) -> list:
    if target.lower() == "all":
        rows = (await session.execute(text(
            "SELECT DISTINCT o.id, o.name, o.slug FROM organisations o"
            " JOIN imported_stats i ON i.organisation_id = o.id ORDER BY o.name"))).all()
        return [tuple(r) for r in rows]
    try:
        club = await session.get(Organisation, uuid.UUID(target))
    except (ValueError, AttributeError):
        club = (await session.execute(
            select(Organisation).where(Organisation.slug == target))).scalar_one_or_none()
    return [(club.id, club.name, club.slug)] if club else []


async def _lumps(session, org_id) -> dict:
    """{player id: (matches, runs, wickets)} the import currently adds, career and season rows together."""
    rows = (await session.execute(text("""
        SELECT player_id::text, COALESCE(SUM(matches), 0), COALESCE(SUM(runs), 0), COALESCE(SUM(wickets), 0)
          FROM import_effective_deltas WHERE organisation_id = CAST(:o AS uuid)
         GROUP BY player_id
    """), {"o": str(org_id)})).all()
    return {r[0]: (int(r[1]), int(r[2]), int(r[3])) for r in rows}


async def _career_matches(session, org_id, pids) -> dict:
    """The matches figure a milestone is measured on (the whole career, raised to the grid)."""
    got = await milestone_totals.totals_under(session, org_id, pids, None)
    return {p: int((got.get(p) or {}).get("matches") or 0) for p in pids}


async def _one_club(org_id, name, slug, *, batch_ref: Optional[str], through: Optional[int],
                    clear: bool, undo: Optional[int], apply: bool, quiet: bool) -> dict:
    async with async_session_maker() as session:
        # The rebuild reads the effective views many times; JIT costs more than it saves.
        await session.execute(text("SET jit = off"))
        players = (await session.execute(
            select(Player.id, Player.display_name_override, Player.name)
            .where(Player.organisation_id == org_id))).all()
        names = {str(p): (o or n) for p, o, n in players}
        imported = sorted({str(r[0]) for r in (await session.execute(text(
            "SELECT DISTINCT player_id FROM imported_stats WHERE organisation_id = CAST(:o AS uuid)"),
            {"o": str(org_id)})).all()})
        if not imported:
            if not quiet:
                print(f"{name}: no career sheet imported, nothing to do.")
            return {"changed": 0, "removed": 0, "added": 0}

        lumps_before = await _lumps(session, org_id)
        career_before = await _career_matches(session, org_id, imported)

        entry_id = None
        if undo is not None:
            log = await session.get(ManualEditLog, undo)
            if log is None:
                raise cut.Refused(f"No audit entry {undo}.")
            batch = await cut.undo_cut_off(session, org_id, log)
            print(f"Undo audit entry {undo}: “{batch.filename}” goes back to "
                  f"{batch.through_label or 'the career as at its upload'}.")
        elif batch_ref is not None:
            batch = await cut.find_batch(session, org_id, batch_ref)
            when = f"{batch.committed_at:%d %b %Y}" if batch.committed_at else "date unknown"
            print(f"Import “{batch.filename}” ({batch.id}), committed {when}: "
                  f"cut-off {batch.through_label or 'none (career as at upload)'} -> "
                  f"{cut.through_label_for(through) if not clear else 'none (career as at upload)'}")
            entry = await cut.set_cut_off(session, org_id, batch, None if clear else through,
                                          why="scripts/import_sheet_cut_off")
            entry_id = entry.id  # read now: the commit below expires the object

        await reconcile_in_session(session, org_id)
        lumps_after = await _lumps(session, org_id)
        career_after = await _career_matches(session, org_id, imported)

        changed = []
        for pid in imported:
            lb, la = lumps_before.get(pid, (0, 0, 0)), lumps_after.get(pid, (0, 0, 0))
            cb, ca = career_before.get(pid, 0), career_after.get(pid, 0)
            if lb != la or cb != ca:
                changed.append((pid, cb, ca, lb, la))

        # Milestones for the whole club, as a sync does. Additions undated (catch_up):
        # a corrected figure is history, not something that just happened.
        report = await _compute_milestones(
            session, list(names), org_id, reconcile=True, dry_run=not apply, catch_up=True)
        # Not a dry run: _compute_milestones has committed the cut-off, the audit entry,
        # the rebuilt deltas and the milestones together.

    if changed or report["removed"] or report["added"] or not quiet:
        print(f"\n{name} ({slug}): {len(imported)} players on a sheet, {len(changed)} change")
        if changed:
            print(f"  {'player':<32} {'career matches':>16}   {'import adds (games/runs/wkts)':>32}")
        for pid, cb, ca, lb, la in sorted(changed, key=lambda c: (c[2] - c[1], names.get(c[0], ""))):
            print(f"  {names.get(pid, pid):<32} {cb:>7} -> {ca:<6}  "
                  f"{lb[0]:>5}/{lb[1]:>6}/{lb[2]:>4} -> {la[0]}/{la[1]}/{la[2]}")
        for pid, mt, value in sorted(report["removed"], key=lambda x: (names.get(x[0], ""), x[1], x[2])):
            print(f"  REMOVE milestone  {names.get(pid, pid):<32} {value:>6,} {mt}")
        for pid, mt, value in sorted(report["added"], key=lambda x: (names.get(x[0], ""), x[1], x[2])):
            print(f"  ADD milestone     {names.get(pid, pid):<32} {value:>6,} {mt} (undated)")
        moved = sum(c[2] - c[1] for c in changed)
        print(f"  Career matches move by {moved:+,} across these players;"
              f" {len(report['removed'])} milestone(s) {'removed' if apply else 'would be removed'},"
              f" {len(report['added'])} {'added' if apply else 'would be added'}.")
    if entry_id is not None and apply:
        print(f"  Audit entry {entry_id} (undo from the club's audit page, or with --undo {entry_id}).")
    return {"changed": len(changed), "removed": len(report["removed"]), "added": len(report["added"])}


async def run(target: str, *, batch_ref, through_raw, undo, apply) -> int:
    clear = False
    through = None
    if batch_ref is not None:
        if through_raw is None:
            print("--batch needs --through (a season like 2023/24, or none to clear it).")
            return 2
        try:
            through = cut.parse_through(through_raw)
        except cut.Refused as e:
            print(e)
            return 2
        clear = through is None
    async with async_session_maker() as session:
        clubs = await _clubs(session, target)
    if not clubs:
        print(f"No club found for {target!r}")
        return 1
    if len(clubs) > 1 and (batch_ref is not None or undo is not None):
        print("--batch and --undo name one club's import: give that club, not all.")
        return 2

    totals = {"changed": 0, "removed": 0, "added": 0}
    for org_id, name, slug in clubs:
        try:
            r = await _one_club(org_id, name, slug, batch_ref=batch_ref, through=through, clear=clear,
                                undo=undo, apply=apply, quiet=len(clubs) > 1)
        except cut.Refused as e:
            print(f"{name}: {e}")
            return 1
        for k in totals:
            totals[k] += r[k]
    print(f"\n{totals['changed']} player(s) change, {totals['removed']} milestone(s) "
          f"{'removed' if apply else 'to remove'}, {totals['added']} {'added' if apply else 'to add'}.")
    if not apply:
        print("DRY RUN — nothing changed. Re-run with --apply to write it.")
    return 0


def _opt(flag: str):
    if flag in sys.argv:
        i = sys.argv.index(flag)
        if i + 1 < len(sys.argv):
            return sys.argv[i + 1]
    return None


def main() -> None:
    sys.stdout.reconfigure(line_buffering=True)
    valued = ("--batch", "--through", "--undo")
    args = [a for i, a in enumerate(sys.argv[1:], 1)
            if not a.startswith("--") and sys.argv[i - 1] not in valued]
    if not args:
        print(__doc__)
        sys.exit(2)
    undo = _opt("--undo")
    sys.exit(asyncio.run(run(
        args[0], batch_ref=_opt("--batch"), through_raw=_opt("--through"),
        undo=int(undo) if undo else None, apply="--apply" in sys.argv)))


if __name__ == "__main__":
    main()
