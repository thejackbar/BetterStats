"""Undo the joins `link_import_players` made, a chosen few at a time, and find the merges it did not make.

`link_import_players` merges an import's initial-only player ("Abbasov, I") into the synced player it
looks like, on the evidence of paired matches. A club that cannot vouch for a join asks for it to be
reversed so it can be reviewed on its own. `undo_player_merge` reverses a merge by log id; this finds
the log ids, so nobody has to list them by hand.

It selects the live merges the join made (the ones with an `auto_merge_import_player` audit entry,
not a merge a person made in the Merge Players screen) and runs the SHIPPED undo on each, newest
first, so two joins into the same player come apart in the right order. A merge moves records and
never deletes them: undoing it re-creates the import's player (same id) and hands back the rows the
merge recorded, the club's own scorecard rows included. Games that synced AFTER a merge are not in
its log and stay on the kept player.

A club can have made several runs of joins over time (Payneham: three, about 1,000 in all). Reversing
all of them is almost never what is wanted, so an undo with `--apply` REQUIRES a scope:

    --only "Abbasov, I|Baltutis, R"   just these import names
    --from-id N [--to-id M]           just the merge-log ids in a range (a run is a run of ids)
    --all                             every join, on purpose

Dry run by default: one line per merge (what it removed, what it was joined to, how many games would
move back and their date span) and nothing changes.

    python -m app.scripts.undo_import_player_merges <org-id-or-slug> --from-id 9357 --keep "Ashwood, MS"
    python -m app.scripts.undo_import_player_merges <org-id-or-slug> --from-id 9357 --keep "Ashwood, MS" --apply
        [--keep "A, B|C, D"]   import names (as listed) the club confirmed: left merged
        [--report PATH]        also write every merge in scope as CSV for the review
        [--by "name"]          who asked, recorded in the audit log

To FIND a merge that was not made by the join (a name merged by hand, or by another script), so it can
be undone with `undo_player_merge <org> <log-id>`:

    python -m app.scripts.undo_import_player_merges <org-id-or-slug> --find "Williams|Eckermann"

`--find` lists every live merge whose removed or kept name contains any of the words, whoever made
it, and changes nothing.

To WRITE THE SPREADSHEET for the club's review, for merges that are already reversed as well as ones still
live (the copy a run writes sits inside the container and goes when it is redeployed), by merge-log id:

    python -m app.scripts.undo_import_player_merges <org-id-or-slug> --report-ids 9357-9376,9393-9395 --report /tmp/joins.csv

`--report-ids` takes ids and ranges, writes the CSV, and changes nothing. Each row says whether the merge is
"Still merged" or "Reversed" (with the date), how many games it holds and their first and last date.

Names are the import player's name, case does not matter, `|` separates them. IMPORTANT, afterwards:
an undone join is a player the club still has to judge, and `link_import_players` would propose the
same join again if it were run. If it is run again, give it the `--skip` string this script prints.
Every undo is in `audit_logs` (`undo_merge_players`, one `undo_merge_players_script` per merge, one
`undo_import_player_merges` for the run) and a merge can be redone from the Merge Players screen.

From the server:

    cd /srv/docker && export COMPOSE_PROJECT_NAME=bltbox_docker_app
    docker compose exec -T betterstats-backend python -m app.scripts.undo_import_player_merges \\
        payneham-cricket-club --from-id 9357 --keep "Ashwood, MS"
"""
from __future__ import annotations

import asyncio
import csv
import json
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


def _int_opt(argv: list[str], name: str):
    v = _opt(argv, name)
    if v is None:
        return None
    if not v.isdigit():
        raise SystemExit(f"{name} needs a merge log id (a number)")
    return int(v)


def _id_list(value: str) -> list[int]:
    """'9357-9376,9393' -> [9357, ..., 9376, 9393]. Anything else stops the run."""
    out: list[int] = []
    for part in (value or "").split(","):
        part = part.strip()
        if not part:
            continue
        lo, _, hi = part.partition("-")
        if not lo.isdigit() or (hi and not hi.isdigit()):
            raise SystemExit(f"{part!r} is not a merge log id or a range like 9357-9376")
        a, b = int(lo), int(hi or lo)
        if b < a or b - a > 5000:
            raise SystemExit(f"{part!r} is not a sensible range")
        out.extend(range(a, b + 1))
    if not out:
        raise SystemExit("--report-ids needs ids or ranges, like 9357-9376,9393")
    return out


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
_REPORT = """
    SELECT id, removed_player_name AS removed_name, keep_player_name AS keep_name, undone_at
      FROM merge_logs
     WHERE org_id = CAST(:org AS UUID) AND id = ANY(CAST(:ids AS BIGINT[]))
     ORDER BY id
"""
_FIND = """
    SELECT id, removed_player_id::text AS removed_id, removed_player_name AS removed_name,
           keep_player_id::text AS keep_id, keep_player_name AS keep_name, merged_at
      FROM merge_logs
     WHERE org_id = CAST(:org AS UUID) AND undone_at IS NULL
       AND (removed_player_name ILIKE ANY(CAST(:pats AS TEXT[])) OR keep_player_name ILIKE ANY(CAST(:pats AS TEXT[])))
     ORDER BY id DESC
"""

# The club's own scorecard rows a merge moved, by the table.column the merge log keys them under.
_MANUAL_ROWS = (
    ("manual_batting_innings.player_id", "manual_batting_innings"),
    ("manual_bowling_spells.player_id", "manual_bowling_spells"),
    ("manual_fielding_stats.player_id", "manual_fielding_stats"),
)


async def footprint(db, log_id: int) -> dict:
    """The games a merge moved: the club's own scorecards (carried rows) and synced appearances.

    `undo_player_merge.describe` counts only synced `game_appearances`, which is none of an import
    player's games: those are manual scorecards, recorded in the log as carried rows.
    """
    log = (await db.execute(text("SELECT carried_row_ids, appearance_game_ids FROM merge_logs WHERE id = :i"),
                            {"i": log_id})).mappings().first() or {}
    carried = log.get("carried_row_ids") or {}
    if isinstance(carried, str):
        carried = json.loads(carried or "{}")
    games: dict[tuple[str, str], object] = {}
    for key, table in _MANUAL_ROWS:
        ids = [int(i) for i in (carried.get(key) or [])]
        if not ids:
            continue
        for gid, played in (await db.execute(text(
                f"SELECT DISTINCT mg.id::text, mg.played_at FROM manual_games mg "
                f"JOIN {table} t ON t.manual_game_id = mg.id WHERE t.id = ANY(CAST(:ids AS BIGINT[]))"),
                {"ids": ids})).all():
            games[("m", gid)] = played
    appear = [str(a) for a in (log.get("appearance_game_ids") or [])]
    if appear:
        for gid, played in (await db.execute(text(
                "SELECT id::text, played_at FROM games WHERE id::text = ANY(CAST(:ids AS TEXT[]))"),
                {"ids": appear})).all():
            games[("s", gid)] = played
    dates = sorted(str(d)[:10] for d in games.values() if d)
    return {"games": len(games), "first": dates[0] if dates else None, "last": dates[-1] if dates else None}


async def select(db, club_id, *, keep: set[str], only: set[str], from_id=None, to_id=None) -> tuple[list[dict], list[dict]]:
    """(to undo, left merged), both newest merge first. Only joins the import-player link made."""
    ids = [r[0] for r in (await db.execute(text(_AUDITED), {"org": str(club_id)})).all() if r[0]]
    rows = (await db.execute(text(_MERGES), {"org": str(club_id), "ids": ids})).mappings().all()
    undo, left = [], []
    for r in rows:
        if (from_id is not None and r["id"] < from_id) or (to_id is not None and r["id"] > to_id):
            continue
        key = (r["removed_name"] or "").strip().lower()
        (left if (key in keep or (only and key not in only)) else undo).append(dict(r))
    return undo, left


def _span(f: dict) -> str:
    return f" ({f['first']} to {f['last']})" if f.get("first") else ""


async def report_ids(target: str, ids: list[int], path: str) -> int:
    """Write one CSV row per merge-log id (of this club), reversed or not. Changes nothing."""
    async with async_session_maker() as db:
        club_id, club_name = await undo_player_merge._club(db, target)
        rows = (await db.execute(text(_REPORT), {"org": str(club_id), "ids": ids})).mappings().all()
        out = [(dict(r), await footprint(db, r["id"])) for r in rows]
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["Merge log id", "Import record (CSFW)", "Joined to (Cricket Australia)", "Games moved",
                    "First game", "Last game", "Status"])
        for m, f in out:
            status = "Still merged" if m["undone_at"] is None else f"Reversed {str(m['undone_at'])[:10]}"
            w.writerow([m["id"], m["removed_name"], m["keep_name"], f["games"], f["first"] or "", f["last"] or "", status])
    missing = sorted(set(ids) - {m["id"] for m, _ in out})
    print(f"{club_name}: wrote {len(out)} merge(s) to {path}")
    if missing:
        print(f"  not found for this club: {missing[:20]}{' ...' if len(missing) > 20 else ''}")
    return 0


async def find(target: str, words: set[str]) -> int:
    """List live merges by name, whoever made them. Changes nothing."""
    async with async_session_maker() as db:
        club_id, club_name = await undo_player_merge._club(db, target)
        joined = {r[0] for r in (await db.execute(text(_AUDITED), {"org": str(club_id)})).all() if r[0]}
        rows = (await db.execute(text(_FIND), {"org": str(club_id), "pats": [f"%{w}%" for w in words]})).mappings().all()
        out = [(dict(r), await footprint(db, r["id"])) for r in rows]
    print(f"{club_name}: {len(out)} live merge(s) matching {', '.join(sorted(words))}")
    for m, f in out:
        origin = "import join" if m["removed_id"] in joined else "other (hand or script)"
        print(f"  merge {m['id']} [{origin}]: {m['removed_name']} -> {m['keep_name']}, "
              f"{f['games']} game(s){_span(f)}")
    if out:
        print("\nTo undo one of these: python -m app.scripts.undo_player_merge "
              f"{target} <merge-id> [--apply]   (newest first when two use the same player)")
    return 0


async def run(target: str, *, apply: bool, keep: set[str], only: set[str], by: str,
              report: str | None = None, from_id=None, to_id=None, everything: bool = False) -> int:
    from app.services.audit_log import log_activity

    scoped = bool(only) or from_id is not None or to_id is not None
    if apply and not (scoped or everything):
        print("REFUSED: an undo with --apply needs a scope. Give --only, --from-id/--to-id, or --all "
              "on purpose. Nothing was changed.")
        return 2
    async with async_session_maker() as db:
        club_id, club_name = await undo_player_merge._club(db, target)
        undo, left = await select(db, club_id, keep=keep, only=only, from_id=from_id, to_id=to_id)
        total = len(await select_all_ids(db, club_id))
        details, feet = {}, {}
        for m in undo + left:
            details[m["id"]] = await undo_player_merge.describe(db, club_id, m["id"])
            feet[m["id"]] = await footprint(db, m["id"])
    print(f"{club_name}: {'APPLY' if apply else 'dry run'}. {total} live import join(s) in all; "
          f"{len(undo)} in scope to undo, {len(left)} in scope left merged.")
    if not scoped and not everything:
        print(f"  NOTE: no scope given, so this lists ALL {total}. Undoing them needs --only, --from-id or --all.")
    if not undo and not left:
        print("No live merges made by the import-player link in scope.")
        return 0

    chosen = {m["id"] for m in undo}

    def line(m: dict, verb: str) -> str:
        d = details[m["id"]] or {}
        f = feet[m["id"]]
        # A newer merge into the same player is fine when this run undoes it first.
        block = [i for i in d.get("later_merges", []) if i not in chosen]
        warn = f"  BLOCKED by newer merge(s) {block}: undo those first" if block else ""
        return (f"  {verb} merge {m['id']}: {m['removed_name']} -> {m['keep_name']}, "
                f"{f['games']} game(s) to move back{_span(f)}{warn}")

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
                f = feet[m["id"]]
                w.writerow([m["id"], m["removed_name"], m["keep_name"], f["games"],
                            f["first"] or "", f["last"] or "", action])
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


async def select_all_ids(db, club_id) -> list[int]:
    ids = [r[0] for r in (await db.execute(text(_AUDITED), {"org": str(club_id)})).all() if r[0]]
    return [r[0] for r in (await db.execute(text(
        "SELECT id FROM merge_logs WHERE org_id = CAST(:org AS UUID) AND undone_at IS NULL "
        "AND removed_player_id::text = ANY(CAST(:ids AS TEXT[]))"), {"org": str(club_id), "ids": ids})).all()]


if __name__ == "__main__":
    argv = sys.argv[1:]
    # option values look like positionals, so the club is the first argument only
    if not argv or argv[0].startswith("--"):
        raise SystemExit(__doc__)
    if "--report-ids" in argv:
        out_path = _opt(argv, "--report")
        if not out_path:
            raise SystemExit("--report-ids needs --report PATH")
        sys.exit(asyncio.run(report_ids(argv[0], _id_list(_opt(argv, "--report-ids")), out_path)))
    if "--find" in argv:
        words = _names(_opt(argv, "--find"))
        if not words:
            raise SystemExit("--find needs one or more names, separated by |")
        sys.exit(asyncio.run(find(argv[0], words)))
    sys.exit(asyncio.run(run(
        argv[0], apply="--apply" in argv, keep=_names(_opt(argv, "--keep")),
        only=_names(_opt(argv, "--only")), by=_opt(argv, "--by", "script"),
        report=_opt(argv, "--report"), from_id=_int_opt(argv, "--from-id"),
        to_id=_int_opt(argv, "--to-id"), everything="--all" in argv)))
