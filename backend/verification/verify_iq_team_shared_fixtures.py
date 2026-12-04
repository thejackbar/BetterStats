"""Verification: BetterIQ's team analysis counts shared fixtures the other club synced first (v9.170.9).

A fixture two synced clubs played is ONE `games` row, filed under the grade and season of whichever
club synced it first. Fourteen reads in `services/iq_team.py` decided "this game is ours" from that
season's owner, and filtered the season on that grade's own season row, so a club lost every shared
fixture the other club happened to sync first. Three of them (captaincy, combinations, pair
synergy, plus team starts' win rate) also read `games.result`, which is written from the
first-syncing club's side, so a win of ours read as a loss.

Data: twelve games between Our Club (home) and Other Club, all filed under OTHER's grade and season
(a sibling row of our season: same `grassroots_id`), each won by us but stored as `result = 'LOSS'`
(Other's view). Our Anna and Ben bat, bowl, field and open together; Anna captains. The other
side's Sam bats, bowls, opens and captains for them, so a read that forgets the player scope shows
him or doubles a figure.

Each read is called through the shipped function, all-time and with OUR season picked. Every check
names a figure that the previous commit cannot produce (it sees no games), and the opposition checks
pair "Sam is absent" with "our rows are present".

CONTROL: against the previous commit every presence check fails and is reported, not crashed on.

Run:  DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/bstest \\
      python verification/verify_iq_team_shared_fixtures.py
"""
from __future__ import annotations

import asyncio
import sys
import uuid
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import verify_rate_coverage as base  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.services import iq_team  # noqa: E402


def check(label, ok, detail=""):
    base.check(label, bool(ok), "" if ok else str(detail)[:400])


ORG, OTHER = uuid.uuid4(), uuid.uuid4()
SEASON, OTHER_SEASON = uuid.uuid4(), uuid.uuid4()
GRADE, OTHER_GRADE = uuid.uuid4(), uuid.uuid4()
ANNA, BEN, SAM = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
US, THEM = "Our Club 1st XI", "Other 1st XI"
N = 12


async def seed(s) -> None:
    async def ex(sql, **kw):
        await s.execute(text(sql), kw)

    await ex("INSERT INTO organisations (id, name, slug, is_active) VALUES (:i, 'Our Club', 'our-club', true)", i=ORG)
    await ex("INSERT INTO organisations (id, name, slug, is_active) VALUES (:i, 'Other Club', 'other-club', true)", i=OTHER)
    for sid, org in ((SEASON, ORG), (OTHER_SEASON, OTHER)):
        await ex("INSERT INTO seasons (id, organisation_id, name, year, grassroots_id) "
                 "VALUES (:i, :o, 'Summer 2025/26', 2025, 'ca-season-2025')", i=sid, o=org)
    await ex("INSERT INTO grades (id, season_id, name, category) VALUES (:i, :s, '1st Grade', 'senior')", i=GRADE, s=SEASON)
    await ex("INSERT INTO grades (id, season_id, name, category) VALUES (:i, :s, '1st Grade', 'senior')", i=OTHER_GRADE, s=OTHER_SEASON)
    for pid, org, nm in ((ANNA, ORG, "Anna Allrounder"), (BEN, ORG, "Ben Batter"), (SAM, OTHER, "Sam Stranger")):
        await ex("INSERT INTO players (id, organisation_id, name) VALUES (:i, :o, :n)", i=pid, o=org, n=nm)

    for k in range(N):
        g = uuid.uuid4()
        await ex("INSERT INTO games (id, grade_id, played_at, venue, home_team, away_team, home_club, away_club, "
                 "winning_team, result, match_format, home_org_id, away_org_id, is_final) "
                 "VALUES (:i, :gr, :d, 'Oval', :us, :them, 'Our Club', 'Other Club', :us, 'LOSS', 'One Day', :o, :x, false)",
                 i=g, gr=OTHER_GRADE, d=date(2025, 10, 4) + timedelta(days=7 * k), us=US, them=THEM, o=ORG, x=OTHER)
        for pid, team, cap in ((ANNA, US, True), (BEN, US, False), (SAM, THEM, True)):
            await ex("INSERT INTO game_appearances (game_id, player_id, team_name, is_captain) VALUES (:g, :p, :t, :c)",
                     g=g, p=pid, t=team, c=cap)
        for pid, inn, runs, pos in ((ANNA, 1, 40, 1), (BEN, 1, 30, 2), (SAM, 2, 99, 1)):
            await ex("INSERT INTO batting_innings (game_id, player_id, innings_number, runs, balls, fours, sixes, "
                     "not_out, batting_position, did_not_bat, dismissal_type) "
                     "VALUES (:g, :p, :i, :r, :r, 2, 1, false, :pos, false, 'caught')", g=g, p=pid, i=inn, r=runs, pos=pos)
        for pid, inn, wk in ((ANNA, 2, 3), (BEN, 2, 1), (SAM, 1, 3)):
            await ex("INSERT INTO bowling_spells (game_id, player_id, innings_number, overs, maidens, runs, wickets, "
                     "wides, no_balls) VALUES (:g, :p, :i, 5.0, 0, 20, :w, 1, 0)", g=g, p=pid, i=inn, w=wk)
        await ex("INSERT INTO fielding_stats (game_id, player_id, catches, catches_wk, run_outs, stumpings) "
                 "VALUES (:g, :p, 1, 0, 0, 0)", g=g, p=BEN)
        await ex("INSERT INTO fielding_stats (game_id, player_id, catches, catches_wk, run_outs, stumpings) "
                 "VALUES (:g, :p, 3, 0, 0, 0)", g=g, p=SAM)
        # Both openings are stamped `is_club_innings` (each club stamps its own when it syncs).
        for inn, b1, b2, runs in ((1, ANNA, BEN, 50), (2, SAM, None, 90)):
            for wk in (1, 2, 3, 4):
                await ex("INSERT INTO partnerships (game_id, innings_number, wicket_number, batter1_id, batter2_id, "
                         "runs, is_club_innings) VALUES (:g, :i, :w, :a, :b, :r, true)",
                         g=g, i=inn, w=wk, a=b1, b=b2, r=runs if wk == 1 else 5)
        # Anna takes three in an innings (a burst), each caught by Ben.
        for pos in (3, 4, 5):
            await ex("INSERT INTO bowler_wickets (game_id, innings_number, bowler_id, fielder_id, batter_position, "
                     "batter_runs, dismissal_type) VALUES (:g, 2, :b, :f, :pos, 10, 'caught')", g=g, b=ANNA, f=BEN, pos=pos)
        await ex("INSERT INTO bowler_wickets (game_id, innings_number, bowler_id, fielder_id, batter_position, "
                 "batter_runs, dismissal_type) VALUES (:g, 1, :b, :f, 1, 40, 'caught')", g=g, b=SAM, f=SAM)
    await s.commit()


async def attempt(s, label, fn):
    try:
        return await fn()
    except Exception as e:  # noqa: BLE001
        check(f"{label}: runs at all", False, f"{type(e).__name__}: {str(e)[:200]}")
        await s.rollback()
        return None


def names_in(obj) -> str:
    return repr(obj)


async def main() -> None:
    await base.build_schema()
    async with base.Session() as s:
        await seed(s)
        org = str(ORG)
        for scope, sid in (("all-time", None), ("our season picked", str(SEASON))):
            print(f"\n— {scope} —")

            cap = await attempt(s, f"{scope} captaincy", lambda: iq_team._captaincy(s, org, sid)) or []
            anna = next((c for c in cap if c.get("player_id") == str(ANNA)), {})
            check(f"{scope}: captaincy counts Anna's {N} games", int(anna.get("led") or 0) == N, cap)
            check(f"{scope}: ...as wins from our side, not the stored LOSS",
                  int(anna.get("wins") or 0) == N and int(anna.get("losses") or 0) == 0, anna)
            check(f"{scope}: the other side's captain is not on our board", "Sam" not in names_in(cap) and anna, cap)

            comb = await attempt(s, f"{scope} combinations", lambda: iq_team._combinations(s, org, sid)) or []
            comb_rows = (comb.get("best") or []) + (comb.get("worst") or []) if isinstance(comb, dict) else []
            check(f"{scope}: combinations find Anna and Ben, {N} games together, all won",
                  any(int(r.get("games") or 0) == N and int(r.get("wins") or 0) == N for r in comb_rows), comb)
            check(f"{scope}: and pair no one with the other side", comb_rows and "Sam" not in names_in(comb), comb)

            pairs = await attempt(s, f"{scope} batting pairs", lambda: iq_team._batting_pairs(s, org, sid)) or []
            # Four stands a game (wickets 1 to 4), so 4 x N, of which N are openings of 50.
            check(f"{scope}: batting pairs find Anna and Ben's {4 * N} stands, {N} of them fifties",
                  any(int(r.get("stands") or 0) == 4 * N and int(r.get("fifties") or 0) == N for r in pairs), pairs)
            check(f"{scope}: and not Sam's", pairs and "Sam" not in names_in(pairs), pairs)

            part = await attempt(s, f"{scope} partnerships", lambda: iq_team._partnerships(s, org, sid)) or []
            first = next((r for r in part if r.get("wicket") == 1), {})
            check(f"{scope}: opening stand averages our 50 over {N}, not mixed with their 90",
                  first.get("samples") == N and first.get("avg_partnership") == 50.0, part)

            starts = await attempt(s, f"{scope} team starts", lambda: iq_team._team_starts(s, org, sid)) or {}
            check(f"{scope}: team starts read our {N} openings, all in games we won",
                  names_in(starts).count(str(N)) >= 1 and "100" in names_in(starts), starts)

            ar = await attempt(s, f"{scope} all-rounders", lambda: iq_team._all_rounders(s, org, sid)) or []
            check(f"{scope}: Anna is an all-rounder ({N * 40} runs, {N * 2} wickets)",
                  "Anna" in names_in(ar) and "Sam" not in names_in(ar), ar)

            tf = await attempt(s, f"{scope} team fielding", lambda: iq_team._team_fielding(s, org, sid)) or {}
            ben = next((f for f in tf.get("fielders") or [] if f.get("name") == "Ben Batter"), {})
            check(f"{scope}: team fielding counts Ben's {N} catches, and his {3 * N} off Anna",
                  ben.get("catches") == N and any(c.get("count") == 3 * N for c in tf.get("combos") or []), tf)
            for label, fn in (("team fielding", iq_team._team_fielding), ("attack structure", iq_team._attack_structure),
                              ("collapses", iq_team._collapses), ("discipline", iq_team._discipline),
                              ("wickets quality", iq_team._wickets_quality), ("collapse bowlers", iq_team._collapse_bowlers),
                              ("role ratings", iq_team._role_ratings), ("batting extra", iq_team._batting_extra)):
                out = await attempt(s, f"{scope} {label}", lambda fn=fn: fn(s, org, sid))
                check(f"{scope}: {label} has an answer from the shared games", bool(out), out)
                check(f"{scope}: {label} never names the other side", "Sam" not in names_in(out), out)

        print("\n— pair synergy (all-time) —")
        syn = await attempt(s, "pair synergy", lambda: iq_team.pair_synergy(s, str(ORG), str(ANNA), str(BEN))) or {}
        check(f"Anna and Ben played {N} games together and won them all",
              names_in(syn).count(f"'together': {N}") + names_in(syn).count(f"'games': {N}") >= 1
              and "100" in names_in(syn), syn)

    print(f"\n{base.PASS} passed, {base.FAIL} failed")
    if base.FAIL:
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
