"""Take out a synced game's surplus fielding rows: a player listed twice for one innings fielded.

Reported off Applecross v Bentley, 8th Grade, 18 Feb 2017 (game 8a5f61d3): Bentley batted once and
Cricket Australia's card lists each of the seven Applecross fielders once, but `fielding_stats` held
two rows for every one of them, so the match page listed each fielder twice (Ryan Carmody's two rows
did not even agree on his keeper's catch) and every per-game reader that sums the rows counted the
catches and run outs twice.

A player's fielding is one row per innings fielded, with no innings number on it
(`card_figures_refresh`), so two rows are right in a two-day game where the other side batted twice.
A row is surplus only when the player holds MORE rows on the game than the number of innings the
other side batted. That number is worked out from the game alone:

* the innings the card holds: `games.innings_totals` (one entry per innings, written by sync);
* less the club's own innings: innings where one of the club's players has a batting row that is
  not a did-not-bat.

A game with no stored `innings_totals`, or where that leaves no innings for the other side, is left
alone and listed as one the script cannot judge. Nothing is guessed.

Which rows stay: the player's newest rows (highest id) up to the number allowed, since they were
written by the newest code. Where a removed row's figures differ from the kept one the dry run says
so. A row that a fill-in link or a fill-in addition names (`fill_in_hidden_links.row_ids`,
`fill_in_additions.added`) is never touched, nor any other row of that player on that game: those
are a club's decision and have their own Remove.

Only `fielding_stats` (synced games). A hand-typed card's `manual_fielding_stats` is the club's own
and is not read.

Each game's delete is written with an `audit_events` row (area `scorecard`, action
`fielding_dedupe`) in the SAME transaction, holding every removed row whole, so `--undo` puts them
back under their own ids. Dry run by default:

    python -m app.scripts.dedupe_fielding_rows <org-id-or-slug|all> [--game GAME_ID] [--apply]
    python -m app.scripts.dedupe_fielding_rows <org-id-or-slug|all> --undo [--apply]
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from typing import Optional

from sqlalchemy import text

from app.models.db import async_session_maker

AUDIT_AREA = "scorecard"
AUDIT_ACTION = "fielding_dedupe"
SCRIPT_USER = "dedupe_fielding_rows script"
FIELDS = ("catches", "catches_wk", "run_outs", "stumpings")


def _innings_count(totals) -> Optional[int]:
    """How many innings the stored card holds, or None when it was never stored."""
    if totals is None:
        return None
    if isinstance(totals, str):
        try:
            totals = json.loads(totals)
        except ValueError:
            return None
    if isinstance(totals, list):
        nums = {(t or {}).get("innings_number") for t in totals if isinstance(t, dict)}
        nums.discard(None)
        return len(nums) or (len(totals) or None)
    if isinstance(totals, dict):
        return len(totals) or None
    return None


async def _protected_ids(db) -> set[int]:
    """Fielding row ids a fill-in link or a fill-in addition names. Tables a database may not have
    yet are read as naming nothing, in a savepoint so the session stays usable."""
    ids: set[int] = set()
    for table, col in (("fill_in_hidden_links", "row_ids"), ("fill_in_additions", "added")):
        try:
            async with db.begin_nested():
                rows = (await db.execute(text(f"""
                    SELECT CAST(x AS INTEGER) FROM {table},
                           jsonb_array_elements_text(CASE WHEN jsonb_typeof({col}::jsonb -> 'fielding') = 'array'
                                                          THEN {col}::jsonb -> 'fielding' ELSE '[]'::jsonb END) AS x
                """))).scalars().all()
            ids |= {int(r) for r in rows}
        except Exception:  # noqa: BLE001 - table not there: nothing protected by it
            continue
    return ids


async def plan_club(db, org_id: str, game_id: Optional[str] = None) -> dict:
    """What would be removed for one club. Writes nothing.

    Returns {"games": [{game_id, played_at, allowed, players: [{player_id, player_name, keep: [row],
    remove: [row], differs: bool}]}], "unjudged": [{game_id, played_at, reason}]}."""
    params = {"o": org_id}
    game_clause = ""
    if game_id:
        game_clause = "AND fs.game_id = CAST(:g AS UUID)"
        params["g"] = game_id
    rows = (await db.execute(text(f"""
        SELECT fs.id, fs.game_id::text AS game_id, fs.player_id::text AS player_id,
               COALESCE(p.display_name_override, p.name) AS player_name,
               fs.catches, fs.catches_wk, fs.run_outs, fs.stumpings, fs.player_name AS stored_name
        FROM fielding_stats fs
        JOIN players p ON p.id = fs.player_id
        WHERE p.organisation_id = CAST(:o AS UUID) {game_clause}
          AND (fs.game_id, fs.player_id) IN (
              SELECT fs2.game_id, fs2.player_id FROM fielding_stats fs2
              JOIN players p2 ON p2.id = fs2.player_id
              WHERE p2.organisation_id = CAST(:o AS UUID)
              GROUP BY fs2.game_id, fs2.player_id HAVING COUNT(*) > 1)
        ORDER BY fs.game_id, fs.player_id, fs.id DESC
    """), params)).mappings().all()
    out = {"games": [], "unjudged": []}
    if not rows:
        return out

    gids = sorted({r["game_id"] for r in rows})
    games = {r["id"]: r for r in (await db.execute(text("""
        SELECT id::text AS id, played_at, innings_totals FROM games WHERE id = ANY(CAST(:g AS UUID[]))
    """), {"g": gids})).mappings().all()}
    club_inns: dict[str, set] = {}
    for r in (await db.execute(text("""
        SELECT DISTINCT bi.game_id::text AS game_id, bi.innings_number
        FROM batting_innings bi JOIN players p ON p.id = bi.player_id
        WHERE bi.game_id = ANY(CAST(:g AS UUID[])) AND p.organisation_id = CAST(:o AS UUID)
          AND NOT COALESCE(bi.did_not_bat, FALSE)
    """), {"g": gids, "o": org_id})).mappings().all():
        club_inns.setdefault(r["game_id"], set()).add(r["innings_number"] or 1)
    protected = await _protected_ids(db)

    by_game: dict[str, dict[str, list]] = {}
    for r in rows:
        by_game.setdefault(r["game_id"], {}).setdefault(r["player_id"], []).append(dict(r))

    for gid in gids:
        g = games.get(gid) or {}
        played = str(g.get("played_at")) if g.get("played_at") else None
        total = _innings_count(g.get("innings_totals"))
        if total is None:
            out["unjudged"].append({"game_id": gid, "played_at": played,
                                    "reason": "no innings totals stored, so the innings fielded are not known"})
            continue
        allowed = total - len(club_inns.get(gid, set()))
        if allowed < 1:
            out["unjudged"].append({"game_id": gid, "played_at": played,
                                    "reason": f"the card holds {total} innings and the club batted in all of them"})
            continue
        players = []
        for pid, prow in by_game[gid].items():
            if len(prow) <= allowed:
                continue
            if any(r["id"] in protected for r in prow):
                out["unjudged"].append({"game_id": gid, "played_at": played,
                                        "reason": f"{prow[0]['player_name']}: a fill-in link names one of the rows"})
                continue
            keep, remove = prow[:allowed], prow[allowed:]
            differs = any(tuple(r[f] or 0 for f in FIELDS) != tuple(keep[0][f] or 0 for f in FIELDS)
                          for r in remove)
            players.append({"player_id": pid, "player_name": prow[0]["player_name"],
                            "keep": keep, "remove": remove, "differs": differs})
        if players:
            out["games"].append({"game_id": gid, "played_at": played, "allowed": allowed, "players": players})
    return out


async def apply_game(db, org_id: str, game: dict) -> int:
    """Delete one game's surplus rows and write the audit row holding them, in the caller's
    transaction. Returns the number of rows removed."""
    removed = [r for p in game["players"] for r in p["remove"]]
    if not removed:
        return 0
    n = (await db.execute(text("DELETE FROM fielding_stats WHERE id = ANY(CAST(:ids AS INTEGER[]))"),
                          {"ids": [r["id"] for r in removed]})).rowcount
    detail = {
        "game_id": game["game_id"],
        "rows": [{"id": r["id"], "game_id": r["game_id"], "player_id": r["player_id"],
                  "player_name": r["stored_name"], **{f: r[f] for f in FIELDS}} for r in removed],
        "undone_at": None,
    }
    names = sorted({p["player_name"] or "?" for p in game["players"]})
    await db.execute(text("""
        INSERT INTO audit_events (organisation_id, user_name, via, area, action, fixture_id, summary, detail)
        VALUES (CAST(:o AS UUID), :u, 'script', :area, :a, CAST(:g AS UUID), :s, CAST(:d AS JSONB))"""),
        {"o": org_id, "u": SCRIPT_USER, "area": AUDIT_AREA, "a": AUDIT_ACTION, "g": game["game_id"],
         "s": f"Removed {n} repeated fielding row{'' if n == 1 else 's'} ({', '.join(names)})",
         "d": json.dumps(detail, default=str)})
    return n


async def undo_club(db, org_id: str, apply: bool) -> list[dict]:
    """Put back every row a run removed and that has not been put back. Restores each row under its
    own id; a row whose id is taken again, or whose player or game is gone, is skipped and named."""
    events = (await db.execute(text("""
        SELECT id, detail FROM audit_events
        WHERE organisation_id = CAST(:o AS UUID) AND area = :area AND action = :a
          AND (detail ->> 'undone_at') IS NULL
        ORDER BY created_at
    """), {"o": org_id, "area": AUDIT_AREA, "a": AUDIT_ACTION})).mappings().all()
    report = []
    for ev in events:
        detail = ev["detail"] if isinstance(ev["detail"], dict) else json.loads(ev["detail"])
        put, skipped = 0, []
        for r in detail.get("rows") or []:
            if not apply:
                put += 1
                continue
            try:
                async with db.begin_nested():
                    await db.execute(text("""
                        INSERT INTO fielding_stats (id, game_id, player_id, player_name, catches, catches_wk,
                                                    run_outs, stumpings)
                        VALUES (:id, CAST(:g AS UUID), CAST(:p AS UUID), :n, :c, :cw, :ro, :st)"""),
                        {"id": r["id"], "g": r["game_id"], "p": r["player_id"], "n": r.get("player_name"),
                         "c": r.get("catches"), "cw": r.get("catches_wk"), "ro": r.get("run_outs"),
                         "st": r.get("stumpings")})
                put += 1
            except Exception as exc:  # noqa: BLE001 - one row that cannot go back does not stop the rest
                skipped.append({"id": r["id"], "why": str(exc).splitlines()[0]})
        if apply:
            detail["undo_skipped"] = skipped
            await db.execute(text("""
                UPDATE audit_events SET detail = CAST(:d AS JSONB) || jsonb_build_object('undone_at', NOW())
                WHERE id = :i"""), {"d": json.dumps(detail, default=str), "i": ev["id"]})
        report.append({"game_id": detail.get("game_id"), "rows": put, "skipped": skipped})
    return report


async def _clubs(db, org: str) -> list[tuple[str, str]]:
    if org == "all":
        rows = await db.execute(text("SELECT id::text, name FROM organisations ORDER BY name"))
    else:
        rows = await db.execute(text(
            "SELECT id::text, name FROM organisations WHERE id::text = :o OR slug = :o"), {"o": org})
    clubs = [(r[0], r[1]) for r in rows.all()]
    if not clubs:
        raise SystemExit(f"no club matches {org!r}")
    return clubs


def _fmt(r: dict) -> str:
    return "ct {catches} wk {catches_wk} ro {run_outs} st {stumpings}".format(**{f: r[f] or 0 for f in FIELDS})


async def run(org: str, apply: bool, game_id: Optional[str] = None, undo: bool = False) -> dict:
    tally = {"games": 0, "rows": 0, "unjudged": 0, "restored": 0}
    async with async_session_maker() as db:
        clubs = await _clubs(db, org)
    for club_id, name in clubs:
        async with async_session_maker() as db:
            if undo:
                report = await undo_club(db, club_id, apply)
                if apply:
                    await db.commit()
                for e in report:
                    print(f"{name}: {'put back' if apply else 'would put back'} {e['rows']} row(s) on game {e['game_id']}")
                    for s in e["skipped"]:
                        print(f"    row {s['id']} not put back: {s['why']}")
                    tally["restored"] += e["rows"]
                continue
            plan = await plan_club(db, club_id, game_id)
            for u in plan["unjudged"]:
                print(f"{name}: {u['played_at']} game {u['game_id']} left alone: {u['reason']}")
                tally["unjudged"] += 1
            for g in plan["games"]:
                print(f"{name}: {g['played_at']} game {g['game_id']} (other side batted {g['allowed']} innings)")
                for p in g["players"]:
                    note = "  figures differ" if p["differs"] else ""
                    print(f"    {p['player_name']}: keep {_fmt(p['keep'][0])} (row {p['keep'][0]['id']}), "
                          f"remove {len(p['remove'])} row(s): "
                          + "; ".join(f"{_fmt(r)} (row {r['id']})" for r in p["remove"]) + note)
                tally["games"] += 1
                if apply:
                    tally["rows"] += await apply_game(db, club_id, g)
                else:
                    tally["rows"] += sum(len(p["remove"]) for p in g["players"])
            if apply:
                await db.commit()
    verb = "restored" if undo else "removed"
    if undo:
        print(f"\n{'' if apply else 'DRY RUN: '}{tally['restored']} row(s) {verb if apply else 'would be ' + verb}.")
    else:
        print(f"\n{'' if apply else 'DRY RUN: '}{tally['rows']} row(s) on {tally['games']} game(s) "
              f"{verb if apply else 'would be ' + verb}; {tally['unjudged']} left alone.")
        if not apply and tally["rows"]:
            print("Run again with --apply to remove them. Each game gets an audit entry; --undo puts them back.")
    return tally


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("org", help="club id or slug, or 'all'")
    ap.add_argument("--game", help="only this game id")
    ap.add_argument("--apply", action="store_true", help="write (dry run without it)")
    ap.add_argument("--undo", action="store_true", help="put back rows earlier runs removed")
    a = ap.parse_args(argv)
    asyncio.run(run(a.org, a.apply, a.game, a.undo))


if __name__ == "__main__":
    main(sys.argv[1:])
