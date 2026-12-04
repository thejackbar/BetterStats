"""Verification: four more reads count a shared fixture the other club synced first (v9.170.10).

A fixture two synced clubs played is ONE `games` row, filed under the grade and season of whichever
club synced it first, with `opp_org_id`/`opp_club_name` stamped from THAT club's side (so on a game
the other club synced first, they name us). Checked through the shipped functions:

  * `iq_vs_us._scan_candidates` (Ask IQ's "how did <name> go against us" last-resort scan) reads the
    shared game, and reads its opponent as the other club, not us.
  * `iq_opponent._our_games_vs` (that player's head-to-head list) includes the shared game under the
    other club's key, beside our own game against them, and keys both the same way.
  * `records.build_milestones` with a grade picked counts runs from a shared game filed in the other
    club's grade row when our grade of the same name is renamed (the rename lives on our row).
  * `trial_summary._history` counts a synced season whose only games are shared fixtures filed under
    the other club's row of the same season.

Each presence check has a control beside it (the club's own game is there), and the opponent check
pairs "not us" with "is them".

CONTROL: against the previous commit the shared-game checks fail and are reported, not crashed on.

Run:  DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/bstest \\
      python verification/verify_shared_fixture_misc.py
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


def check(label, ok, detail=""):
    base.check(label, bool(ok), "" if ok else str(detail)[:400])


ORG, OTHER, TRIAL = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
SEASON, OTHER_SEASON, TRIAL_SEASON = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
GRADE, OTHER_GRADE = uuid.uuid4(), uuid.uuid4()
ANNA, SAM = uuid.uuid4(), uuid.uuid4()
G_OWN, G_SHARED, G_TRIAL = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
RECENT = date.today() - timedelta(days=30)


async def seed(s) -> None:
    async def ex(sql, **kw):
        await s.execute(text(sql), kw)

    for oid, nm, slug in ((ORG, "Our Club", "our-club"), (OTHER, "Other Club", "other-club"), (TRIAL, "Trial Club", "trial-club")):
        await ex("INSERT INTO organisations (id, name, slug, is_active) VALUES (:i, :n, :s, true)", i=oid, n=nm, s=slug)
    yr = RECENT.year if RECENT.month >= 7 else RECENT.year - 1
    for sid, org in ((SEASON, ORG), (OTHER_SEASON, OTHER), (TRIAL_SEASON, TRIAL)):
        await ex("INSERT INTO seasons (id, organisation_id, name, year, grassroots_id) VALUES (:i, :o, 'This summer', :y, 'ca-season')",
                 i=sid, o=org, y=yr)
    # Our grade is renamed "A Grade"; the other club's row of the same grade is not.
    await ex("INSERT INTO grades (id, season_id, name, display_name_override, category) "
             "VALUES (:i, :s, '1st Grade', 'A Grade', 'senior')", i=GRADE, s=SEASON)
    await ex("INSERT INTO grades (id, season_id, name, category) VALUES (:i, :s, '1st Grade', 'senior')", i=OTHER_GRADE, s=OTHER_SEASON)
    for pid, org, nm in ((ANNA, ORG, "Anna Allrounder"), (SAM, OTHER, "Sam Stranger")):
        await ex("INSERT INTO players (id, organisation_id, name, is_player) VALUES (:i, :o, :n, true)", i=pid, o=org, n=nm)

    # Our own game against Other: we synced it, so the opponent columns name them.
    await ex("INSERT INTO games (id, grade_id, played_at, home_team, away_team, home_club, away_club, opp_org_id, "
             "opp_club_name, result, match_format, home_org_id, away_org_id) VALUES (:i, :gr, :d, 'Our Club 1st XI', "
             "'Other 1st XI', 'Our Club', 'Other Club', :oth, 'Other Club', 'WIN', 'One Day', :o, :oth_u)",
             i=G_OWN, gr=GRADE, d=RECENT - timedelta(days=7), oth=str(OTHER), o=ORG, oth_u=OTHER)
    # The return game: Other synced it first, so it sits in their grade and its opponent columns name US.
    await ex("INSERT INTO games (id, grade_id, played_at, home_team, away_team, home_club, away_club, opp_org_id, "
             "opp_club_name, result, match_format, home_org_id, away_org_id) VALUES (:i, :gr, :d, 'Other 1st XI', "
             "'Our Club 1st XI', 'Other Club', 'Our Club', :us, 'Our Club', 'LOSS', 'One Day', :oth_u, :o)",
             i=G_SHARED, gr=OTHER_GRADE, d=RECENT, us=str(ORG), o=ORG, oth_u=OTHER)
    for g, runs in ((G_OWN, 520), (G_SHARED, 500)):
        await ex("INSERT INTO game_appearances (game_id, player_id, team_name) VALUES (:g, :p, 'Our Club 1st XI')", g=g, p=ANNA)
        await ex("INSERT INTO batting_innings (game_id, player_id, innings_number, runs, balls, not_out, batting_position, "
                 "did_not_bat, dismissal_type) VALUES (:g, :p, 1, :r, :r, false, 1, false, 'caught')", g=g, p=ANNA, r=runs)
        await ex("INSERT INTO game_appearances (game_id, player_id, team_name) VALUES (:g, :p, 'Other 1st XI')", g=g, p=SAM)
    await ex("INSERT INTO player_season_stats (player_id, season_id, matches, batting_innings, runs, not_outs, balls_faced, "
             "high_score, fifties, hundreds, ducks, fours, sixes) VALUES (:p, :s, 2, 2, 1020, 0, 1020, 520, 0, 2, 0, 0, 0)",
             p=ANNA, s=SEASON)
    # A trial club whose only game this season is a shared one, filed under Other's season row.
    await ex("INSERT INTO games (id, grade_id, played_at, home_team, away_team, result, match_format, home_org_id, away_org_id) "
             "VALUES (:i, :gr, :d, 'Other 1st XI', 'Trial 1st XI', 'WIN', 'One Day', :oth, :t)",
             i=G_TRIAL, gr=OTHER_GRADE, d=RECENT, oth=OTHER, t=TRIAL)
    await s.commit()


async def attempt(s, label, fn):
    try:
        return await fn()
    except Exception as e:  # noqa: BLE001
        check(f"{label}: runs at all", False, f"{type(e).__name__}: {str(e)[:240]}")
        await s.rollback()
        return None


async def main() -> None:
    await base.build_schema()
    async with base.engine.begin() as conn:
        # Lifespan DDL these reads touch.
        try:
            from app.services.opposition_merge_ddl import STATEMENTS as OM
        except ImportError:
            OM = ["""CREATE TABLE IF NOT EXISTS opposition_merges (id SERIAL PRIMARY KEY, org_id UUID NOT NULL,
                     alias_key TEXT NOT NULL, canonical_key TEXT NOT NULL, canonical_name TEXT, undone_at TIMESTAMPTZ)"""]
        for st in OM:
            await conn.execute(text(st))
        # The milestone schemes the Records milestones read (lifespan DDL).
        for mod in ("milestone_scheme_ddl", "milestone_grade_scheme_ddl"):
            m = __import__(f"app.services.{mod}", fromlist=["STATEMENTS"])
            for st in m.STATEMENTS:
                await conn.execute(text(st))
    async with base.Session() as s:
        await seed(s)

        print("\n— Ask IQ's team-sheet scan —")
        from app.services import iq_vs_us
        seen: list[dict] = []

        async def fake_cards(ids):
            return {i: {"id": i} for i in ids}

        def fake_find(sc, *, our_org_id, opp_org_id, opp_name):
            seen.append({"id": sc["id"], "opp_org_id": opp_org_id, "opp_name": opp_name})
            return {"players": [{"participantId": "ca-sam", "displayName": "Sam Stranger"}]}

        iq_vs_us._fetch_cards, iq_vs_us._find_opponent_team = fake_cards, fake_find
        cands = await attempt(s, "scan", lambda: iq_vs_us._scan_candidates(s, str(ORG), "Sam Stranger")) or []
        by_game = {x["id"]: x for x in seen}
        check("control: our own game against Other is scanned", str(G_OWN) in by_game, list(by_game))
        check("the shared game Other synced first is scanned", str(G_SHARED) in by_game, list(by_game))
        sh = by_game.get(str(G_SHARED)) or {}
        check("...with Other as the opponent, not us",
              sh.get("opp_org_id") == str(OTHER) and sh.get("opp_name") == "Other Club", sh)
        keys = {c["opp_key"] for c in cands}
        check("every candidate is keyed to Other, never to us", keys == {str(OTHER)}, cands)

        print("\n— the head-to-head list —")
        from app.services import iq_opponent
        games = await attempt(s, "head-to-head", lambda: iq_opponent._our_games_vs(s, str(ORG), str(OTHER))) or []
        ids = {g["id"] for g in games}
        check("control: our own game against Other is listed", str(G_OWN) in ids, ids)
        check("the shared game Other synced first is listed under the same key", str(G_SHARED) in ids, ids)
        ours = await attempt(s, "head-to-head vs us", lambda: iq_opponent._our_games_vs(s, str(ORG), str(ORG))) or []
        check("nothing is listed with US as the opponent", ours == [], ours)

        print("\n— milestones in a renamed grade —")
        from app.routers import records
        built = await attempt(s, "milestones", lambda: records.build_milestones(s, str(ORG), grade_name="A Grade")) or {}
        runs = [m for m in (built.get("achieved") or [])
                if m.get("type") == "grade_runs" and m.get("player_id") == str(ANNA)]
        reached = {m.get("milestone_value") for m in runs}
        check("control: Anna's 520 in our own A Grade game reach 500 in the grade", 500 in reached, built)
        check("her 500 in the shared game (filed in Other's '1st Grade') count too: 1,020, past 1,000",
              1000 in reached, runs)

        print("\n— trial summary seasons —")
        from app.services import trial_summary
        hist = await attempt(s, "history", lambda: trial_summary._history(s, [str(TRIAL), str(ORG)])) or {}
        check("control: our club's season with games under it counts", int((hist.get(str(ORG)) or {}).get("synced") or 0) == 1, hist)
        check("a season whose only game is shared, filed under Other's row, counts",
              int((hist.get(str(TRIAL)) or {}).get("synced") or 0) == 1, hist)

    print(f"\n{base.PASS} passed, {base.FAIL} failed")
    if base.FAIL:
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
