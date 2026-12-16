"""A stand on the Records page is listed once even when a typed record spells a batter differently. Real Postgres.

Reported: the club's record 1st-wicket stand (254, One Day Grade 2, 2016/17) showed twice in the
Top 25, once as "Matt Campbell & Mark Hullett" and again as "Matthew Campbell & Mark Hullett". The
scorecard names the player one way and the club's typed (or CSV-imported) partnership record the
other. The records route de-duplicated on the exact name pair only, so the two copies survived in
the Top 25 and in each wicket's top 10. The best-per-grade table keeps one row per wicket, so it
showed the stand once, which is why it doubled on some boards and not others.

Drives the SHIPPED `routers/records.get_records` route body over a real Postgres:

  * a typed record matched to the players (ids set) but spelt "Matthew" is dropped against the
    scorecard's "Matt" stand, in the Top 25 and the 1st-wicket top 10; the kept row links its match;
  * a typed record the import could not match to players (no ids), spelt "Campbell, M", is also
    dropped against the scorecard stand;
  * controls that must stay: a typed stand with the same runs and wicket by a DIFFERENT pair, and
    two real stands of equal runs at different wickets.

Control run: against the previous commit the 254 shows twice in the Top 25 and the 1st wicket, and
the "Campbell, M" copy of the 190 shows twice too.

Run:  DATABASE_URL=postgresql+asyncpg://root@/recnamedup?host=/var/run/postgresql \
      python verification/verify_records_partnership_name_variant_dedup.py
"""
from __future__ import annotations

import asyncio
import os
import sys
import uuid
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("SECRET_KEY", "verify-secret-key-for-tests-only")
os.environ.setdefault("BETTERSTATS_RECORDS_CACHE_TTL", "0")

from sqlalchemy import text

import verify_club_records as base   # its engine, schema and views; main() is guarded
from app.routers.records import get_records

Session, engine = base.Session, base.engine
OURS = base.OURS
check = base.check

S, G = uuid.uuid4(), uuid.uuid4()
GAME1, GAME2 = uuid.uuid4(), uuid.uuid4()
P = {k: uuid.uuid4() for k in ("matt", "mark", "sam", "tom")}
NAMES = {"matt": "Matt Campbell", "mark": "Mark Hullett", "sam": "Sam Ross", "tom": "Tom Lee"}


async def seed() -> None:
    async with Session() as s:
        async def ex(sql, **kw):
            await s.execute(text(sql), kw)
        await ex("INSERT INTO organisations (id, name, is_active, slug) VALUES (:i, 'Our Club', true, 'our-club')", i=OURS)
        await ex("INSERT INTO seasons (id, organisation_id, name, year) VALUES (:i, :o, '2016/17', 2016)", i=S, o=OURS)
        await ex("INSERT INTO grades (id, season_id, name, category) VALUES (:i, :s, 'One Day Grade 2', 'senior')", i=G, s=S)
        for k, n in NAMES.items():
            await ex("INSERT INTO players (id, organisation_id, name, grassroots_id) VALUES (:i, :o, :n, :g)",
                     i=P[k], o=OURS, n=n, g=str(uuid.uuid4()))
        for gid, d in ((GAME1, date(2016, 11, 5)), (GAME2, date(2017, 1, 14))):
            await ex(
                "INSERT INTO games (id, grade_id, played_at, home_team, away_team, home_club, away_club, "
                " opp_club_name, result, home_org_id, away_org_id, venue, match_format, is_final) "
                "VALUES (:i, :g, :d, 'Our Club', 'Opp', 'Our Club', 'Opp', 'Opp', 'WIN', :ho, NULL, 'Oval', "
                " 'One Day', false)", i=gid, g=G, d=d, ho=OURS)
        stands = (
            (GAME1, 1, 254, "matt", "mark"),   # the record stand
            (GAME2, 1, 190, "matt", "sam"),    # a stand the club also typed, with no player match
            (GAME2, 2, 120, "sam", "tom"),     # control: same runs as below, a different wicket
            (GAME1, 3, 120, "mark", "tom"),
        )
        for gid, w, runs, a, b in stands:
            await ex("INSERT INTO partnerships (game_id, innings_number, wicket_number, batter1_id, batter2_id, runs, "
                     " batter1_runs, batter2_runs, is_club_innings) VALUES (:g, 1, :w, :a, :b, :r, 90, 90, true)",
                     g=gid, w=w, a=P[a], b=P[b], r=runs)
        # Typed copy of the 254, matched to the players but spelt "Matthew".
        await ex("INSERT INTO manual_partnership_records (org_id, batter1_id, batter1_name, batter2_id, batter2_name, "
                 " grade_name, season_year, wicket_number, runs) VALUES (:o, :a, 'Matthew Campbell', :b, 'Mark Hullett', "
                 " 'One Day Grade 2', 2016, 1, 254)", o=OURS, a=P["matt"], b=P["mark"])
        # Typed copy of the 190 the import could not match to players.
        await ex("INSERT INTO manual_partnership_records (org_id, batter1_name, batter2_name, grade_name, season_year, "
                 " wicket_number, runs) VALUES (:o, 'Campbell, M', 'Sam Ross', 'One Day Grade 2', 2016, 1, 190)", o=OURS)
        # Control: same runs, wicket, grade and season as the 254, a different pair. Must stay.
        await ex("INSERT INTO manual_partnership_records (org_id, batter1_name, batter2_name, grade_name, season_year, "
                 " wicket_number, runs) VALUES (:o, 'Greg Pennefather', 'Brad Weir', 'One Day Grade 2', 2016, 1, 254)",
                 o=OURS)
        await s.commit()


async def records() -> dict:
    async with Session() as s:
        p = await get_records(
            str(OURS), season_id=None, grade_id=None, grade_name=None, finals_only=False,
            captain_only=False, gender=None, categories="all", formats=None, competitions=None,
            debug_timing=False, db=s, viewer=None)
    return p["partnerships"]


def pair(r: dict) -> str:
    return f"{r.get('player1_name')} & {r.get('player2_name')} {r.get('runs')}"


def campbell_254(rows: list[dict]) -> list[dict]:
    return [r for r in rows if r.get("runs") == 254 and "Campbell" in (r.get("player1_name") or "") + (r.get("player2_name") or "")]


def campbell_190(rows: list[dict]) -> list[dict]:
    return [r for r in rows if r.get("runs") == 190]


async def main() -> None:
    await base.build_schema()
    async with engine.begin() as conn:
        await conn.execute(text("""CREATE TABLE IF NOT EXISTS merge_logs (
            id SERIAL PRIMARY KEY, org_id UUID, keep_player_id UUID, removed_player_id UUID, undone_at TIMESTAMPTZ)"""))
    await seed()
    part = await records()
    top = part["top_partnerships"]
    w1 = part.get("wicket_1", [])
    print("Top 25:", [pair(r) for r in top])

    print("The record stand")
    check("the 254 is on the Top 25 (it could be shown)", len(campbell_254(top)) >= 1)
    check("the Campbell and Hullett 254 is listed once in the Top 25", len(campbell_254(top)) == 1,
          str([pair(r) for r in campbell_254(top)]))
    check("the kept 254 is the scorecard row and opens its match",
          (campbell_254(top) or [{}])[0].get("game_id") == str(GAME1), str(campbell_254(top)))
    check("the Campbell and Hullett 254 is listed once in the 1st wicket top 10", len(campbell_254(w1)) == 1,
          str([pair(r) for r in campbell_254(w1)]))

    print("A typed record with no player match")
    check("the 190 is on the Top 25 (it could be shown)", len(campbell_190(top)) >= 1)
    check("the 'Campbell, M' copy of the 190 is dropped", len(campbell_190(top)) == 1,
          str([pair(r) for r in campbell_190(top)]))

    print("Controls that must stay")
    check("a different pair's typed 254 at the same wicket stays",
          any(r.get("runs") == 254 and r.get("player1_name") == "Greg Pennefather" for r in top))
    check("two real 120s at different wickets both stay", sum(1 for r in top if r.get("runs") == 120) == 2)
    grade_rows = {r["wicket_number"]: r for r in part["by_grade"].get("One Day Grade 2", [])}
    check("the by-grade table still shows one best 1st wicket stand (254)", grade_rows.get(1, {}).get("runs") == 254)

    print(f"\n{base.PASS} passed, {base.FAIL} failed")
    await engine.dispose()
    sys.exit(1 if base.FAIL else 0)


if __name__ == "__main__":
    asyncio.run(main())
