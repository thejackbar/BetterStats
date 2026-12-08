"""Recent form: each roundup row's team, its last five results in its grade.

Asked for (December 2026, North Perth): the W/L chips beside each grade on the
results roundup read as the team's recent form, but they were the club's record
against that week's opponent across every grade, newest on the left. The club
now picks recent form (the default) or head to head; this checks the recent
form answer through the SHIPPED route body (`admin.get_social_recent_form_batch`)
over `v_effective_games` on a real Postgres.

The traps it is written against:
  * Form is one team's (one grade's) results against ANYONE: another grade's
    games, and games between two other clubs, never count.
  * A shared fixture the opponent synced first sits in THEIR season with THEIR
    'WIN' in `result`: it counts, as our loss.
  * A washout takes no chip, and a bye has no game row, so five chips are five
    results.
  * Form stops at the season break: last March's results do not lead round 1.
  * On a Results post the row's own result is the newest chip, and our stored
    copy of that game (a two-day game started the week before) is not counted
    a second time. A row with no stored copy yet still gets its result.
  * Newest first in the answer (the frontend turns it round to read oldest on
    the left), one answer per row, in order, capped at forty.

Run:
  DATABASE_URL=postgresql+asyncpg://postgres@/rf_verify?host=/tmp&port=5439 \
  python verification/verify_social_recent_form.py
Control: against the previous commit the route does not exist; every check
reports FAIL (read through a presence-safe accessor) instead of crashing.
"""
from __future__ import annotations

import asyncio
import os
import sys
import uuid
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("SECRET_KEY", "verify-secret-key-for-tests-only")

from sqlalchemy import text

import verify_records_timing as base
from app.routers import admin as admin_router
from app.services import superseded_ddl

PASS = FAIL = 0


def check(label: str, ok: bool, detail: str = "") -> None:
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"PASS {label}")
    else:
        FAIL += 1
        print(f"FAIL {label}" + (f"  {detail}" if detail else ""))


U = lambda n: uuid.UUID(f"5b000000-0000-0000-0000-{n:012d}")
ORG, SUBI, GOS, MID = U(1), U(2), U(3), U(4)
S_OURS, S_SUBI, S_GOS = U(11), U(12), U(13)
G_A, G_B, G_C, G_SUBI_A, G_GOS = U(21), U(22), U(23), U(24), U(25)
today = date.today()
D = lambda days: today - timedelta(days=days)
CLUB = SimpleNamespace(id=str(ORG), name="Willetton Cricket Club", short_name="Willetton", playhq_id=None, workspace_kind=None)


async def seed() -> None:
    async with base.Session() as s:
        ex = lambda q, **kw: s.execute(text(q), kw)
        for oid, name, short, slug in ((ORG, "Willetton Cricket Club", "Willetton", "willetton"),
                                       (SUBI, "Subiaco-Floreat Cricket Club", "Subiaco-Floreat", "subi"),
                                       (GOS, "Gosnells Cricket Club", "Gosnells", "gos"),
                                       (MID, "Midland-Guildford Cricket Club", "Midland-Guildford", "mid")):
            await ex("INSERT INTO organisations (id, name, short_name, slug, is_active) VALUES (:i, :n, :s, :g, true)", i=oid, n=name, s=short, g=slug)
        for sid, org in ((S_OURS, ORG), (S_SUBI, SUBI), (S_GOS, GOS)):
            await ex("INSERT INTO seasons (id, organisation_id, name, year) VALUES (:i, :o, '2025-26', 2025)", i=sid, o=org)
        for gid, sid, nm in ((G_A, S_OURS, 'A Grade'), (G_B, S_OURS, 'B Grade'), (G_C, S_OURS, 'C Grade'),
                             (G_SUBI_A, S_SUBI, 'A Grade'), (G_GOS, S_GOS, 'A Grade')):
            await ex("INSERT INTO grades (id, season_id, name) VALUES (:i, :s, :n)", i=gid, s=sid, n=nm)

        async def game(n, grade, days, home, away, home_org, away_org, winner, result, status='COMPLETED'):
            await ex("""INSERT INTO games (id, grade_id, played_at, home_team, away_team, home_club, away_club,
                        home_org_id, away_org_id, winning_team, result, status, is_final)
                        VALUES (:i, :g, :d, :h, :a, :h, :a, :ho, :ao, :w, :r, :st, false)""",
                     i=U(100 + n), g=grade, d=D(days), h=home, a=away, ho=home_org, ao=away_org, w=winner, r=result, st=status)
        W1 = 'Willetton 1st XI'
        # A Grade, this season, oldest to newest. Day 49 is a bye: no row.
        await game(1, G_A, 63, W1, 'Gosnells 1st XI', ORG, None, W1, 'WIN')                      # W
        await game(2, G_A, 56, W1, 'Midland-Guildford 1st XI', ORG, None, 'Midland-Guildford 1st XI', 'LOSS')  # L
        await game(3, G_A, 42, W1, 'Gosnells 1st XI', ORG, None, W1, 'WIN')                      # W
        await game(4, G_A, 35, W1, 'Midland-Guildford 1st XI', ORG, None, None, 'ABANDONED')     # washout: no chip
        # Shared: Subiaco synced it first, in THEIR season, their 'WIN'. Our loss.
        await game(5, G_SUBI_A, 28, 'Subiaco-Floreat 1st XI', W1, SUBI, ORG, 'Subiaco-Floreat 1st XI', 'WIN')  # L
        await game(6, G_A, 21, W1, 'Gosnells 1st XI', ORG, None, W1, 'WIN')                      # W
        # This round's two-day game against Subiaco: started day 7, the post is day 0.
        await game(7, G_A, 7, W1, 'Subiaco-Floreat 1st XI', ORG, None, W1, 'WIN')                # W (stored copy)
        # Last season, past the break.
        await game(8, G_A, 280, W1, 'Gosnells 1st XI', ORG, None, 'Gosnells 1st XI', 'LOSS')
        # B Grade: never in A Grade's form.
        await game(9, G_B, 14, 'Willetton 2nd XI', 'Gosnells 2nd XI', ORG, None, 'Gosnells 2nd XI', 'LOSS')
        # Two other clubs, in Gosnells' A Grade season.
        await game(10, G_GOS, 10, 'Gosnells 1st XI', 'Subiaco-Floreat 1st XI', GOS, SUBI, 'Gosnells 1st XI', 'WIN')
        # C Grade: only last season.
        await game(11, G_C, 250, 'Willetton 3rd XI', 'Gosnells 3rd XI', ORG, None, 'Willetton 3rd XI', 'WIN')
        await s.commit()


async def batch(**kw) -> dict:
    fn = getattr(admin_router, "get_social_recent_form_batch", None)
    if fn is None:
        return {}
    async with base.Session() as s:
        return await fn(db=s, club=CLUB, **{"g": [], "on": [], "o": [], "r": [], **kw})


async def main() -> None:
    await base.build_schema()
    async with base.engine.begin() as conn:
        for stmt in superseded_ddl.STATEMENTS:
            await conn.execute(text(stmt))
    await seed()

    # A Fixtures post this week: nothing of this round yet, so the last five.
    res = (await batch(g=["A Grade"], on=[D(0).isoformat()], o=["Gosnells"], r=[""])).get("results") or [{}]
    a = res[0]
    check("found, marked as recent form", a.get("found") is True and a.get("kind") == "form", str(a)[:200])
    check("the last five A Grade results against anyone, newest first (washout and bye take no chip)",
          a.get("form") == ["W", "W", "L", "W", "L"], str(a.get("form")))
    rec = a.get("recent") or []
    check("the shared game in Subiaco's season counts, as our loss", any(x.get("their_team", "").startswith("Subiaco") and x.get("outcome") == "L" for x in rec), str([(x.get('played_at'), x.get('outcome')) for x in rec]))
    check("B Grade and a game between two other clubs never count",
          len(rec) == 5 and not any("2nd XI" in (x.get("our_team") or "") for x in rec) and all("Willetton" in (x.get("our_team") or "") for x in rec))
    check("against several opponents, not one", len({x.get("their_team") for x in rec}) >= 3, str({x.get("their_team") for x in rec}))

    # A Results post on day 0, the row says we beat Subiaco: the row's own result is
    # the newest chip, and the stored copy of that two-day game is not counted again.
    r2 = ((await batch(g=["A Grade"], on=[D(0).isoformat()], o=["SUBIACO-FLOREAT"], r=["W"])).get("results") or [{}])[0]
    check("results: this week's result leads, and its stored copy is not counted twice",
          r2.get("form") == ["W", "W", "L", "W", "L"] and (r2.get("recent") or [{}])[0].get("source") == "round"
          and sum(1 for x in (r2.get("recent") or []) if x.get("played_at") == D(7).isoformat()) == 0,
          str([(x.get('played_at'), x.get('outcome'), x.get('source')) for x in (r2.get('recent') or [])]))
    r3 = ((await batch(g=["A Grade"], on=[D(0).isoformat()], o=["SUBIACO-FLOREAT"], r=["L"])).get("results") or [{}])[0]
    check("results: the row's own word wins over a stored copy that disagrees", (r3.get("form") or [None])[0] == "L", str(r3.get("form")))

    # A Fixtures post three weeks back: form stops at that round.
    r4 = ((await batch(g=["A Grade"], on=[D(22).isoformat()], o=[""], r=[""])).get("results") or [{}])[0]
    check("an earlier round's form stops at that round", r4.get("form") == ["L", "W", "L", "W"], str(r4.get("form")))
    check("and last season's result is past the break", len(r4.get("recent") or []) == 4 and all(x.get("played_at") >= D(70).isoformat() for x in (r4.get("recent") or [])), str([x.get('played_at') for x in (r4.get('recent') or [])]))

    # Round 1 of a new season: last season says nothing.
    r5 = ((await batch(g=["C Grade"], on=[D(0).isoformat()], o=[""], r=[""])).get("results") or [{}])[0]
    check("round 1: a grade with only last season's games has no form", r5.get("found") is False and r5.get("form") == [] and r5.get("reason"), str(r5)[:160])
    r6 = ((await batch(g=["C Grade"], on=[D(0).isoformat()], o=["Gosnells"], r=["W"])).get("results") or [{}])[0]
    check("round 1 results: just this week's result", r6.get("form") == ["W"] and r6.get("meetings") == 1, str(r6.get("form")))

    # B Grade on its own.
    r7 = ((await batch(g=["B Grade"], on=[D(0).isoformat()], o=[""], r=[""])).get("results") or [{}])[0]
    check("each grade is its own team (B Grade: one loss)", r7.get("form") == ["L"], str(r7.get("form")))

    many = (await batch(g=["A Grade", "B Grade", "", "C Grade"], on=[D(0).isoformat()] * 4, o=[""] * 4, r=[""] * 4)).get("results") or []
    check("batch: one answer per row, in order", [x.get("found") for x in many] == [True, True, False, False] and many[2].get("reason") == "no grade to match", str([(x.get('grade'), x.get('found')) for x in many]))
    capped = (await batch(g=["A Grade"] * 55)).get("results") or []
    check("batch: capped at forty", len(capped) == 40, str(len(capped)))
    check("batch: an empty list is an empty answer", (await batch()) == {"results": []})

    print(f"\n{PASS} passed, {FAIL} failed")
    await base.engine.dispose()
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    asyncio.run(main())
