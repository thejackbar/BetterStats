"""Does each typed scorecard add up? Read only: nothing is written.

WHY THIS EXISTS
---------------
Hamilton Veterans (Dec 2026): while checking their error sheet, the cards that were wrong all failed the
same few sums, and every one was found by hand: an opposition total typed into the wickets box (180 and 167
where 2 and 4 belonged), a card whose bowlers add to 37 overs when the innings was 40, bowlers' wickets that
add to more than the innings lost, a batter listed out for 0 with no balls faced who never batted. This runs
those sums over every typed game a club holds and lists what does not add up, so the club gets one complete
list instead of questions as they turn up.

WHAT IT CHECKS, per innings (a check is skipped where the card does not hold what it needs, never guessed)
  WRONG BOX   wickets above 10 on an innings: the total was probably typed in the wickets box.
  BATTERS     batters' runs plus extras against the stored innings total.
  DISMISSALS  batters marked out against the wickets stored for the innings.
  OVERS       the bowlers' overs added up against the innings' overs.
  RUNS        the bowlers' runs plus byes and leg byes against the innings total.
  WICKETS     the bowlers' wickets against the wickets lost. More than the innings lost is impossible; fewer is
              fine (run outs), so only "more" is reported.
  NOT BATTED  a batter marked out, 0 runs, no balls faced, on an innings where other batters do have balls
              faced: usually a player who did not bat. Not reported where no one on the innings has balls (old
              scorebook cards), because there a duck is a duck.
  TWICE       one name on the same innings' batting list twice. The table refuses one player twice, so this is
              a duplicate player record, which a merge would fix.

A bowling line is filed under the innings the batting side was in, so the check works for a game of one club
side against an opposition and for a game between two club sides alike. Where our own innings has no stored
total, its total is worked out from its batters and extras (as the match page does) when the card gives extras.

An "unknown bowler" or a missing spell shows up as OVERS and RUNS short: that is the check doing its job.

Usage, from the server:
  cd /srv/docker && export COMPOSE_PROJECT_NAME=bltbox_docker_app
  docker compose exec -T betterstats-backend python -u -m app.scripts.audit_manual_game_totals <org-id-or-slug> [--csv /tmp/out.csv]
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import uuid
from collections import Counter, defaultdict
from typing import Optional

from sqlalchemy import text

from app.models.db import async_session_maker
from app.scripts.audit_twelfth_man import _resolve_org, say

KINDS = ("WRONG BOX", "BATTERS", "DISMISSALS", "OVERS", "RUNS", "WICKETS", "NOT BATTED", "TWICE")


def balls(overs) -> int:
    o = float(overs or 0)
    whole = int(o)
    return whole * 6 + int(round((o - whole) * 10))


def overs_text(b: int) -> str:
    return f"{b // 6}.{b % 6}" if b % 6 else str(b // 6)


def extras_of(inn: dict) -> Optional[int]:
    parts = [inn["byes"], inn["leg_byes"], inn["wides"], inn["no_balls"], inn["penalty"]]
    if any(p is not None for p in parts):
        return sum(p or 0 for p in parts)
    return inn["extras_total"]


def check_game(g: dict, innings: dict, batting: list, bowling: list) -> list[tuple[str, str]]:
    """The problems on one game, as (kind, sentence). Pure: reads only what it is handed."""
    out: list[tuple[str, str]] = []
    nums = sorted({*innings, *(b["innings"] for b in batting), *(b["innings"] for b in bowling)})
    for n in nums:
        inn = innings.get(n)
        side = None if inn is None else ("ours" if inn["side"] == "us" else "theirs")
        label = f"innings {n}" + (f" ({side})" if side else "")
        bats = [b for b in batting if b["innings"] == n and not b["dnb"]]
        bowls = [b for b in bowling if b["innings"] == n]

        seen = Counter(b["player"] for b in bats)
        for who, k in seen.items():
            if k > 1:
                out.append(("TWICE", f"{label}: {who} is on the batting list {k} times (a duplicate player record?)"))
        # Only where balls faced were kept for this innings: on a scorebook-era card no one has balls, so a duck
        # there is a duck, not a player who did not bat.
        balls_kept = any(b["balls"] is not None for b in bats)
        for b in bats:
            if balls_kept and not b["not_out"] and (b["runs"] or 0) == 0 and b["balls"] is None:
                out.append(("NOT BATTED", f"{label}: {b['player']} is out for 0 with no balls faced; did they bat?"))

        if inn is None:
            continue
        wkts, total = inn["wickets"], inn["total"]
        if wkts is not None and wkts > 10:
            out.append(("WRONG BOX", f"{label}: wickets read {wkts}"
                        + (f" and the total is blank" if total is None else f" with a total of {total}")
                        + "; the total was probably typed in the wickets box"))
            wkts = None
        batters_runs = sum(b["runs"] or 0 for b in bats)
        ex = extras_of(inn)
        derived = batters_runs + ex if (bats and ex is not None) else None

        if total is not None and derived is not None and bats and total != derived:
            out.append(("BATTERS", f"{label}: batters {batters_runs} + extras {ex} = {derived}, stored total {total}"))
        if wkts is not None and bats:
            outs = sum(1 for b in bats if not b["not_out"])
            if outs != wkts:
                out.append(("DISMISSALS", f"{label}: {outs} batters out on the card, {wkts} wickets stored"))

        if bowls:
            if inn["overs"] is not None:
                got, want = sum(balls(b["overs"]) for b in bowls), balls(inn["overs"])
                if got != want:
                    out.append(("OVERS", f"{label}: the bowlers add to {overs_text(got)} overs, the innings is {overs_text(want)}"))
            known = total if total is not None else derived
            if known is not None:
                charged = (inn["byes"] or 0) + (inn["leg_byes"] or 0) + (inn["penalty"] or 0)
                if inn["byes"] is None and inn["leg_byes"] is None and inn["penalty"] is None and inn["extras_total"] is not None:
                    charged = None      # one sundries figure: cannot split byes from wides
                if charged is not None:
                    runs = sum(b["runs"] or 0 for b in bowls)
                    if runs + charged != known:
                        out.append(("RUNS", f"{label}: the bowlers' {runs} runs + byes and leg byes {charged} = {runs + charged}, "
                                            f"the innings is {known}"))
            if wkts is not None:
                w = sum(b["wickets"] or 0 for b in bowls)
                if w > wkts:
                    out.append(("WICKETS", f"{label}: the bowlers took {w} wickets, the innings lost {wkts}"))
    return out


async def load(org: str):
    async with async_session_maker() as s:
        games = [dict(r._mapping) for r in (await s.execute(text(
            "SELECT id, played_at::date AS played, home_team, away_team, opposition FROM manual_games "
            "WHERE organisation_id = CAST(:o AS uuid) ORDER BY played_at, id"), {"o": org})).all()]
        ids = [g["id"] for g in games]
        if not ids:
            return games, {}, {}, {}
        arr = {"ids": ids}
        name = "COALESCE(p.display_name_override, p.name)"
        innings = defaultdict(dict)
        for r in (await s.execute(text(
                "SELECT manual_game_id AS gid, innings_number AS n, batting_side AS side, byes, leg_byes, wides, no_balls, penalty, "
                "extras_total, total_runs AS total, total_wickets AS wickets, overs FROM manual_innings "
                "WHERE manual_game_id = ANY(CAST(:ids AS uuid[]))"), arr)).all():
            m = dict(r._mapping)
            innings[m["gid"]][m["n"]] = m
        batting = defaultdict(list)
        for r in (await s.execute(text(
                f"SELECT b.manual_game_id AS gid, b.innings_number AS innings, {name} AS player, b.runs, b.balls, b.not_out, "
                "COALESCE(b.did_not_bat, false) AS dnb FROM manual_batting_innings b JOIN players p ON p.id = b.player_id "
                "WHERE b.manual_game_id = ANY(CAST(:ids AS uuid[]))"), arr)).all():
            batting[r.gid].append(dict(r._mapping))
        bowling = defaultdict(list)
        for r in (await s.execute(text(
                f"SELECT b.manual_game_id AS gid, b.innings_number AS innings, {name} AS player, b.overs, b.runs, b.wickets "
                "FROM manual_bowling_spells b JOIN players p ON p.id = b.player_id "
                "WHERE b.manual_game_id = ANY(CAST(:ids AS uuid[]))"), arr)).all():
            bowling[r.gid].append(dict(r._mapping))
    return games, innings, batting, bowling


async def run(org_ref: str, csv_path: Optional[str] = None) -> dict:
    org = await _resolve_org(org_ref)
    games, innings, batting, bowling = await load(org)
    say(f"{len(games)} typed game(s) for {org_ref}")
    flagged, kinds, rows = 0, Counter(), []
    for g in games:
        problems = check_game(g, innings.get(g["id"], {}), batting.get(g["id"], []), bowling.get(g["id"], []))
        if not problems:
            continue
        flagged += 1
        match = f"{g['home_team'] or '?'} v {g['away_team'] or g['opposition'] or '?'}"
        say(f"\n{g['played']:%d/%m/%Y}  {match}")
        for kind, sentence in problems:
            kinds[kind] += 1
            rows.append({"date": g["played"].isoformat(), "match": match, "check": kind, "detail": sentence})
            say(f"  {kind:<10} {sentence}")
    say(f"\n{flagged} of {len(games)} game(s) have something that does not add up. "
        + (", ".join(f"{kinds[k]} {k.lower()}" for k in KINDS if kinds[k]) or "Nothing to report."))
    if csv_path:
        with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=["date", "match", "check", "detail"])
            w.writeheader()
            w.writerows(rows)
        say(f"Written to {csv_path}")
    return {"games": len(games), "flagged": flagged, "kinds": dict(kinds), "rows": rows}


def main() -> None:
    ap = argparse.ArgumentParser(description="Does each typed scorecard add up? Read only.")
    ap.add_argument("org", help="club id or slug")
    ap.add_argument("--csv", help="also write the findings to this CSV")
    a = ap.parse_args()
    asyncio.run(run(a.org, a.csv))


if __name__ == "__main__":
    main()
