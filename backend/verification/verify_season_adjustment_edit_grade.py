"""Editing a season adjustment can move it to another grade (or season). Real Postgres.

Reported by Payneham (Dec 2026): Peter Freeman's Women's filter read 31 matches, Cricket Australia's
per-grade tally for Womens 1st Grade across three seasons. The club typed a -8, -10 and -13 season
adjustment, but picked "Women's 1st IX" (the scorecard import's grade, with no games) instead of
"Womens 1st Grade", so the figure did not move. Choosing the right grade in the screen's Edit and
saving did nothing: `update_season_adjustment` popped `player_id`, `season_id` and `grade_id` from the
body and kept only the numbers, so the screen said it saved and the row stayed on the wrong grade.

Runs the SHIPPED route bodies (`create_season_adjustment`, `update_season_adjustment`) and reads the
result through the shipped profile route (`players.get_player_stats`, the Women's grade type).

  E1 the report: -8 on the wrong grade leaves the Women's filter at 8; edit it to the right grade -> 0
  E2 an edit that does not send grade_id leaves the grade alone and still updates the numbers
  E3 an edit that sends an empty grade clears it to "whole season"
  E4 a grade from another season is refused (404) and the row is unchanged
  E5 a grade that already holds this player's adjustment is refused (409), and the row is unchanged
  E6 a different season with a grade of that season moves both together

Run on its own database:
  DATABASE_URL=postgresql+asyncpg://postgres@/adj_edit?host=/tmp&port=5439 \\
  python verification/verify_season_adjustment_edit_grade.py

Control run: this file against the previous commit. It reports the missing behaviour instead of crashing.
"""
from __future__ import annotations

import asyncio
import os
import sys
import uuid
from datetime import date
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("SECRET_KEY", "verify-secret-key-for-tests-only")

from fastapi import HTTPException
from sqlalchemy import text

import verify_milestone_adjustments as h          # its engine, schema builder and check()
from app.models.db import Organisation
from app.routers import manual_entries as me
from app.routers import players as pr

check, Session = h.check, h.Session
ORG, PETER = uuid.uuid4(), uuid.uuid4()
S1, S2 = uuid.uuid4(), uuid.uuid4()
W1, IX1, OTHER_S1 = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()    # season 1: CA grade, import grade, a third
W2 = uuid.uuid4()                                                # season 2's Women's grade
USER = SimpleNamespace(id=None)


async def seed() -> None:
    async with Session() as s:
        async def ex(sql, **kw):
            await s.execute(text(sql), kw)
        await ex("INSERT INTO organisations (id, name, slug, is_active) VALUES (:i, 'Payneham', 'pn', true)", i=ORG)
        await ex("INSERT INTO players (id, organisation_id, name, is_player, status) "
                 "VALUES (:i, :o, 'Freeman, Peter', true, 'active')", i=PETER, o=ORG)
        for sid, yr in ((S1, 2019), (S2, 2020)):
            await ex("INSERT INTO seasons (id, organisation_id, name, year, import_authoritative) "
                     "VALUES (:i, :o, :n, :y, true)", i=sid, o=ORG, n=f"Summer {yr}/{str(yr + 1)[2:]}", y=yr)
        for gid, sid, name in ((W1, S1, "Womens 1st Grade"), (IX1, S1, "1st IX"),
                               (OTHER_S1, S1, "Womens 2nd Grade"), (W2, S2, "Womens 1st Grade")):
            await ex("INSERT INTO grades (id, season_id, name, category, categories) "
                     "VALUES (:i, :s, :n, 'womens', ARRAY['womens'])", i=gid, s=sid, n=name)
        # CA's season total and its per-grade tally for the Women's grade: 8 matches in season 1.
        await ex("INSERT INTO player_season_stats (player_id, season_id, matches, runs, wickets, catches, batting_innings) "
                 "VALUES (:p, :s, 8, 0, 0, 0, 0)", p=PETER, s=S1)
        await ex("INSERT INTO player_season_grade_stats (player_id, season_id, grade_id, matches) "
                 "VALUES (:p, :s, :g, 8)", p=PETER, s=S1, g=W1)
        await s.commit()


def body(season, grade, games, **extra):
    return me.SeasonAdjustmentIn(player_id=str(PETER), season_id=str(season),
                                 grade_id=str(grade) if grade else None, games_played=games, **extra)


async def women_matches() -> int:
    async with Session() as s:
        r = await pr.get_player_stats(player_id=str(PETER), season_id=None, grade_id=None, last_n_games=None,
                                      start_date=None, end_date=None, categories="womens", formats=None,
                                      competitions=None, grades=None, db=s)
    return (r["career_batting"] or {}).get("games")


async def row(adj_id):
    async with Session() as s:
        r = (await s.execute(text("SELECT season_id, grade_id, games_played FROM manual_season_adjustments "
                                  "WHERE id = :i"), {"i": adj_id})).first()
    return r


async def edit(adj_id, **kw):
    async with Session() as s:
        club = await s.get(Organisation, ORG)
        try:
            await me.update_season_adjustment(adj_id, me.SeasonAdjustmentIn(player_id=str(PETER), **kw), USER, club, s)
            return None
        except HTTPException as exc:
            return exc.status_code


async def main() -> None:
    await h.build_schema()
    await seed()

    print("\n-- E1: THE REPORT --")
    async with Session() as s:
        club = await s.get(Organisation, ORG)
        made = await me.create_season_adjustment(body(S1, IX1, -8), USER, club, s)
    adj = made["id"]
    check("before the edit: the Women's filter reads 8 (the adjustment is on the wrong grade)",
          await women_matches() == 8, str(await women_matches()))
    err = await edit(adj, season_id=str(S1), grade_id=str(W1), games_played=-8)
    r = await row(adj)
    check("the edit saves", err is None, str(err))
    check("the row is now on Womens 1st Grade", r is not None and r[1] == W1, str(r))
    check("the Women's filter reads 0", await women_matches() == 0, str(await women_matches()))

    print("\n-- E2: GRADE NOT SENT LEAVES IT ALONE --")
    err = await edit(adj, season_id=str(S1), games_played=-3)
    r = await row(adj)
    check("the grade stays, the numbers update", err is None and r is not None and r[1] == W1 and r[2] == -3, str(r))

    print("\n-- E3: AN EXPLICIT EMPTY GRADE CLEARS IT --")
    err = await edit(adj, season_id=str(S1), grade_id="", games_played=-3)
    r = await row(adj)
    check("the row goes to the whole season", err is None and r is not None and r[1] is None, str(r))
    await edit(adj, season_id=str(S1), grade_id=str(W1), games_played=-8)

    print("\n-- E4: A GRADE FROM ANOTHER SEASON --")
    err = await edit(adj, season_id=str(S1), grade_id=str(W2), games_played=-8)
    r = await row(adj)
    check("refused with 404", err == 404, str(err))
    check("the row is unchanged", r is not None and r[1] == W1, str(r))

    print("\n-- E5: A GRADE THAT ALREADY HOLDS THIS PLAYER'S ADJUSTMENT --")
    async with Session() as s:
        club = await s.get(Organisation, ORG)
        other = await me.create_season_adjustment(body(S1, OTHER_S1, -1), USER, club, s)
    err = await edit(other["id"], season_id=str(S1), grade_id=str(W1), games_played=-1)
    r = await row(other["id"])
    check("refused with 409", err == 409, str(err))
    check("the row is unchanged", r is not None and r[1] == OTHER_S1, str(r))

    print("\n-- E6: A DIFFERENT SEASON MOVES WITH ITS GRADE --")
    err = await edit(other["id"], season_id=str(S2), grade_id=str(W2), games_played=-1)
    r = await row(other["id"])
    check("season and grade both move", err is None and r is not None and r[0] == S2 and r[1] == W2, f"{err} {r}")

    print(f"\n{h.PASS} passed, {h.FAIL} failed")
    await h.engine.dispose()
    sys.exit(1 if h.FAIL else 0)


if __name__ == "__main__":
    asyncio.run(main())
