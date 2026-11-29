"""Undo the joins `link_import_players` made, all at once, except the ones the club confirms.

`link_import_players` merges an import's initial-only player ("Abbasov, I") into the synced player it
looks like, on the evidence of paired matches. A club that cannot yet vouch for every one of them
(Payneham, Nov 2026: 85 single-match joins, one confirmed) asks for them to be reversed so the
club can review them one at a time. `undo_player_merge` reverses a merge by log id; this finds the
log ids, so nobody has to list 80 of them by hand.

It selects the live merges the join made (the ones with an `auto_merge_import_player` audit
entry, not a merge a person made in the Merge Players screen) and runs the SHIPPED undo on each, newest
first, so two joins into the same player (Williams, BL and Williams, BM into Williams, B) come apart in
the right order. A merge moves records and never deletes them: undoing it re-creates the import's
player (same id) and hands back the rows the merge recorded. Games that synced AFTER a merge are not in
its log and stay on the kept player.

Dry run by default: it prints one line per merge (what it removed, what it was joined to, how many
games would move back and their date span) and changes nothing.

    python -m app.scripts.undo_import_player_merges <org-id-or-slug>                     # dry run
    python -m app.scripts.undo_import_player_merges <org-id-or-slug> --apply
        [--keep "Ashwood, MS|Other, X"]   import names (as listed) the club confirmed: left merged
        [--only "Abbasov, I|Baltutis, R"] undo only these names (everything else is left alone)
        [--report PATH]                   also write every merge, undone or not, as CSV for the review
        [--by "name"]                     who asked, recorded in the audit log

Names are the import player's name, case does not matter, `|` separates them.

IMPORTANT, afterwards: an undone join is a player the club still has to judge, and
`link_import_players` would propose the same join again if it were run. If it is run again,
give it the `--skip` string this script prints at the end. Every undo is in `audit_logs`
(`undo_merge_players`, one `undo_merge_players_script` per merge, one `undo_import_player_merges`
for the run) and a merge can be redone from the Merge Players screen.

From the server:

    cd /srv/docker && export COMPOSE_PROJECT_NAME=bltbox_docker_app
    docker compose exec -T betterstats-backend python -m app.scripts.undo_import_player_merges \\
        payneham-cricket-club --keep "Ashwood, MS"
"""
from __future__ import annotations

import asyncio
import csv
import sys

from sqlalchemy import text

from app.models.db import async_session_maker
from app.scripts import undo_player_merge


def _opt(argv: list[str], name: str, default=None):
    if name not in argv:
        return default
    i = argv.index(name)
    if i + 1 >= len(argv):
        raise SystemExit(f"{name} needs a value")
    return argv[i + 1]


def _names(value) -> set[str]:
    return {n.strip().lower() for n in (value or "").split("|") if n.strip()}


_AUDITED = """
    SELECT details->'removed_player'->>'id'
      FROM audit_logs
     WHERE org_id = CAST(:org AS UUID) AND action = 'auto_merge_import_player'
"""
_MERGES = """
    SELECT id, removed_player_id::text AS removed_id, removed_player_name AS removed_name,
           keep_player_id::text AS keep_id, keep_player_name AS keep_name, merged_at
      FROM merge_logs
     WHERE org_id = CAST(:org AS UUID) AND undone_at IS NULL
       AND removed_player_id::text = ANY(CAST(:ids AS TEXT[]))
     ORDER BY id DESC
"""


async def select(db, club_id, *, keep: set[str], only: set[str]) -> tuple[list[dict], list[dict]]:
    """(to undo, left merged), both newest merge first. Only joins the import-player link made."""
    ids = [r[0] for r in (await db.execute(text(_AUDITED), {"org": str(club_id)})).all() if r[0]]
    rows = (await db.execute(text(_MERGES), {"org": str(club_id), "ids": ids})).mappings().all()
    undo, left = [], []
    for r in rows:
        key = (r["removed_name"] or "").strip().lower()
        (left if (key in keep or (only and key not in only)) else undo).append(dict(r))
    return undo, left


async def run(target: str, *, apply: bool, keep: set[str], only: set[str], by: str,
              report: str | None = None) -> int:
    from app.services.audit_log import log_activity

    async with async_session_maker() as db:
        club_id, club_name = await undo_player_merge._club(db, target)
        undo, left = await select(db, club_id, keep=keep, only=only)
        details = {}
        for m in undo + left:
            details[m["id"]] = await undo_player_merge.describe(db, club_id, m["id"])
    print(f"{club_name}: {'APPLY' if apply else 'dry run'}. "
          f"{len(undo)} import join(s) to undo, {len(left)} left merged.")
    if not undo and not left:
        print("No live merges made by the import-player link for this club.")
        return 0

    chosen = {m["id"] for m in undo}

    def line(m: dict, verb: str) -> str:
        d = details[m["id"]] or {}
        a, b = d.get("span", (None, None))
        span = f" ({a} to {b})" if a else ""
        games = d.get("appearances_on_keep", 0)
        # A newer merge into the same player is fine when this run undoes it first.
        block = [i for i in d.get("later_merges", []) if i not in chosen]
        warn = f"  BLOCKED by newer merge(s) {block}: undo those first" if block else ""
        return (f"  {verb} merge {m['id']}: {m['removed_name']} -> {m['keep_name']}, "
                f"{games} game(s) to move back{span}{warn}")

    for m in undo:
        print(line(m, "undo "))
    for m in left:
        print(line(m, "keep "))

    if report:
        with open(report, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["Merge log id", "Import record (CSFW)", "Joined to (Cricket Australia)", "Games moved",
                        "First game", "Last game", "Action"])
            for m, action in [(x, "undo") for x in undo] + [(x, "kept merged") for x in left]:
                d = details[m["id"]] or {}
                a, b = d.get("span", (None, None))
                w.writerow([m["id"], m["removed_name"], m["keep_name"], d.get("appearances_on_keep", 0),
                            a or "", b or "", action])
        print(f"\nWrote {report}")

    skip = "|".join(m["removed_name"] for m in undo)
    if not apply:
        print("\nDry run: nothing changed. Run again with --apply.")
        return 0
    if not undo:
        return 0

    code = await undo_player_merge.run(target, [m["id"] for m in undo], True, by)
    async with async_session_maker() as db:
        await log_activity(
            db, org_id=club_id, action="undo_import_player_merges", target_type="player",
            target_id=None, details={"merge_log_ids": [m["id"] for m in undo],
                                      "kept_merged": [m["removed_name"] for m in left], "by": by},
            commit=True)
    print("\nIf link_import_players is run again for this club, give it:")
    print(f'    --skip "{skip}"')
    return code


if __name__ == "__main__":
    argv = sys.argv[1:]
    # option values are positional-looking, so take the club as the first argument only
    if not argv or argv[0].startswith("--"):
        raise SystemExit(__doc__)
    sys.exit(asyncio.run(run(
        argv[0], apply="--apply" in argv, keep=_names(_opt(argv, "--keep")),
        only=_names(_opt(argv, "--only")), by=_opt(argv, "--by", "script"),
        report=_opt(argv, "--report"))))
