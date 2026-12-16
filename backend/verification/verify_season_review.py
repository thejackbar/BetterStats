"""Mid Season Review: the club's season so far (v9.175.0).

Runs the SHIPPED route bodies (`routers/season_review`) on a real Postgres.

The traps it is written against:
  * A fixture between two synced clubs is ONE games row. When the opponent synced it
    first it sits in THEIR season with `result` 'WIN' from THEIR side. It must count in
    our A Grade, and as OUR win when `winning_team` names our side.
  * The other side's players in that shared fixture are never read as ours.
  * A player the club hides from its public site is on no list (the posts are public).
  * A not out is not an out: 60* and 40 average 100, not 50.
  * Dates bound the review; a grade pick narrows every figure but still lists every grade.
  * Saved words merge: an absent key stays, an explicit null clears.
  * An association workspace gets 404.

Run:
  DATABASE_URL=postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/bsverify \
  python verification/verify_season_review.py
Control: against the previous commit the router does not exist; every check reports FAIL.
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
from app.services import superseded_ddl

try:
    from app.routers import season_review as R
except Exception:  # control run: the router does not exist yet
    R = None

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
ORG, SUBI = U(1), U(2)
S_OURS, S_SUBI = U(11), U(12)
G_A, G_B, G_SUBI_A = U(21), U(22), U(23)
P_SAM, P_JO, P_HID, P_SUBI = U(31), U(32), U(33), U(34)
START = date(2026, 9, 1)
D = lambda m, d: date(2026, m, d)
CLUB = SimpleNamespace(id=str(ORG), name="Willetton Cricket Club", short_name="Willetton", playhq_id=None, workspace_kind=None)


async def seed() -> None:
    async with base.Session() as s:
        ex = lambda q, **kw: s.execute(text(q), kw)
        for oid, name, short, slug in ((ORG, "Willetton Cricket Club", "Willetton", "willetton"),
                                       (SUBI, "Subiaco-Floreat Cricket Club", "Subiaco-Floreat", "subi")):
            await ex("INSERT INTO organisations (id, name, short_name, slug, is_active) VALUES (:i, :n, :s, :g, true)", i=oid, n=name, s=short, g=slug)
        for sid, org in ((S_OURS, ORG), (S_SUBI, SUBI)):
            await ex("INSERT INTO seasons (id, organisation_id, name, year) VALUES (:i, :o, '2026-27', 2026)", i=sid, o=org)
        for gid, sid, nm in ((G_A, S_OURS, 'A Grade'), (G_B, S_OURS, 'B Grade'), (G_SUBI_A, S_SUBI, 'A Grade')):
            await ex("INSERT INTO grades (id, season_id, name) VALUES (:i, :s, :n)", i=gid, s=sid, n=nm)
        # The lifespan's own ALTER (main.py): the club's reading order, B before A here.
        await ex("ALTER TABLE grades ADD COLUMN IF NOT EXISTS display_order INTEGER")
        await ex("UPDATE grades SET display_order = CASE id WHEN :b THEN 1 WHEN :a THEN 2 END WHERE id IN (:a, :b)", a=G_A, b=G_B)
        for pid, org, nm, pub in ((P_SAM, ORG, 'Sam Smith', True), (P_JO, ORG, 'Jo Jones', True),
                                  (P_HID, ORG, 'Hidden Harry', False), (P_SUBI, SUBI, 'Subi Steve', True)):
            await ex("INSERT INTO players (id, name, organisation_id, is_public) VALUES (:i, :n, :o, :p)", i=pid, n=nm, o=org, p=pub)

        async def game(n, grade, day, home, away, home_org, away_org, winner, result):
            await ex("""INSERT INTO games (id, grade_id, played_at, home_team, away_team, home_club, away_club,
                        home_org_id, away_org_id, winning_team, result, status, is_final)
                        VALUES (:i, :g, :d, :h, :a, :h, :a, :ho, :ao, :w, :r, 'COMPLETED', false)""",
                     i=U(100 + n), g=grade, d=day, h=home, a=away, ho=home_org, ao=away_org, w=winner, r=result)
        # 1. Ours, A Grade, we won.
        await game(1, G_A, D(10, 3), 'Willetton 1st XI', 'Gosnells 1st XI', ORG, None, 'Willetton 1st XI', 'WIN')
        # 2. Shared, in SUBIACO's season, their result word is a LOSS for them but we won.
        await game(2, G_SUBI_A, D(10, 10), 'Subiaco-Floreat 1st XI', 'Willetton 1st XI', SUBI, ORG, 'Willetton 1st XI', 'LOSS')
        # 3. Ours, B Grade, we lost.
        await game(3, G_B, D(11, 7), 'Willetton 2nd XI', 'Rossmoyne 2nd XI', ORG, None, 'Rossmoyne 2nd XI', 'LOSS')
        # 4. Last season: outside the window.
        await game(4, G_A, date(2026, 3, 1), 'Willetton 1st XI', 'Gosnells 1st XI', ORG, None, 'Willetton 1st XI', 'WIN')

        async def bat(game_n, pid, runs, balls, how, fours=0, sixes=0):
            await ex("""INSERT INTO batting_innings (game_id, player_id, innings_number, runs, balls, fours, sixes, dismissal_type, not_out, did_not_bat)
                        VALUES (:g, :p, 1, :r, :b, :f, :s, :d, :no, false)""",
                     g=U(100 + game_n), p=pid, r=runs, b=balls, f=fours, s=sixes, d=how, no=(how == 'Not Out'))

        await bat(1, P_SAM, 60, 50, 'Not Out', 6, 2)
        await bat(2, P_SAM, 40, 40, 'Caught', 4, 0)
        await bat(2, P_JO, 102, 90, 'Bowled', 10, 3)
        await bat(2, P_SUBI, 150, 100, 'Caught', 15, 5)   # their player in the shared game
        await bat(2, P_HID, 99, 70, 'Bowled')             # hidden from the public site
        await bat(3, P_JO, 0, 3, 'LBW')
        await bat(4, P_SAM, 200, 120, 'Caught')            # last season

        async def bowl(game_n, pid, overs, runs, wkts, maidens=0):
            await ex("""INSERT INTO bowling_spells (game_id, player_id, innings_number, overs, maidens, runs, wickets)
                        VALUES (:g, :p, 1, :o, :m, :r, :w)""", g=U(100 + game_n), p=pid, o=overs, m=maidens, r=runs, w=wkts)
        await bowl(1, P_JO, 10, 30, 5, 2)
        await bowl(2, P_JO, 8.3, 40, 2)
        await bowl(2, P_SUBI, 10, 20, 6)
        await bowl(3, P_SAM, 6, 36, 1)

        await ex("""INSERT INTO fielding_stats (game_id, player_id, catches, catches_wk, run_outs, stumpings)
                    VALUES (:g, :p, 2, 0, 1, 0)""", g=U(101), p=P_SAM)
        await ex("""INSERT INTO fielding_stats (game_id, player_id, catches, catches_wk, run_outs, stumpings)
                    VALUES (:g, :p, 4, 0, 0, 0)""", g=U(102), p=P_SUBI)
        for pid, typ, val, day in ((P_SAM, 'runs', 1000, D(10, 3)), (P_HID, 'runs', 1000, D(10, 10)),
                                    (P_JO, 'wickets', 100, date(2026, 3, 1)), (P_SUBI, 'runs', 2000, D(10, 10))):
            await ex("INSERT INTO milestones (player_id, milestone_type, milestone_value, achieved_at) VALUES (:p, :t, :v, :d)",
                     p=pid, t=typ, v=val, d=day)
        await s.commit()


async def review(**kw) -> dict:
    fn = getattr(R, "get_season_review", None)
    if fn is None:
        return {}
    args = {"start": START.isoformat(), "end": "2026-12-15", "g": []}
    args.update(kw)
    async with base.Session() as s:
        return await fn(db=s, club=CLUB, **args)


def by(rows, key, val):
    return next((r for r in rows or [] if r.get(key) == val), None)


async def main() -> None:
    await base.build_schema()
    async with base.engine.begin() as conn:
        for stmt in superseded_ddl.STATEMENTS:
            await conn.execute(text(stmt))
        try:
            from app.services.season_review_ddl import STATEMENTS as SR
        except ImportError:  # control run
            SR = []
        for stmt in SR:
            await conn.execute(text(stmt))
    await seed()

    r = await review()
    grades = r.get("grades") or []
    a = by(grades, "key", "a grade") or {}
    b = by(grades, "key", "b grade") or {}
    check("two grades listed, named by the club", {g.get("name") for g in grades} == {"A Grade", "B Grade"}, str([g.get("name") for g in grades]))
    check("each grade carries the club's own order (B first, A second)", (b.get("order"), a.get("order")) == (1, 2), str((b.get("order"), a.get("order"))))
    check("A Grade: the shared fixture in Subiaco's season counts, two played", a.get("played") == 2, str(a))
    check("A Grade: both wins, re-read from winning_team (their result word said LOSS)", a.get("won") == 2 and a.get("lost") == 0, str(a))
    check("B Grade: one loss", b.get("played") == 1 and b.get("lost") == 1, str(b))
    check("form reads oldest to latest", a.get("form") == ["W", "W"], str(a.get("form")))
    club = r.get("club") or {}
    check("club: three games in the window (last season left out)", club.get("games") == 3, str(club))
    check("club: 2 won 1 lost, 67%", (club.get("won"), club.get("lost"), club.get("win_pct")) == (2, 1, 67), str(club))
    check("club: runs are our players' only (60+40+102+0), not Subi's 150 or the hidden 99",
          club.get("runs") == 202, str(club.get("runs")))
    check("club: one hundred, one fifty", (club.get("hundreds"), club.get("fifties")) == (1, 1), str(club))
    check("club: wickets 5+2+1, Subi's six not ours", club.get("wickets") == 8, str(club.get("wickets")))
    check("club: one five-for", club.get("five_fors") == 1)
    sam = by(r.get("batting"), "name", "Sam Smith") or {}
    check("Sam: 100 runs, average 100 (60* is not an out)", sam.get("runs") == 100 and sam.get("average") == 100.0, str(sam))
    check("Sam: strike rate from covered balls 100/90", sam.get("strike_rate") == 111.1, str(sam.get("strike_rate")))
    check("batting order: Jo (102) then Sam (100)", [x.get("name") for x in r.get("batting") or []][:2] == ["Jo Jones", "Sam Smith"])
    names = {x.get("name") for k in ("batting", "bowling", "fielding", "top_scores", "best_bowling") for x in r.get(k) or []}
    check("the other club's player is on no list", "Subi Steve" not in names, str(names))
    check("the hidden player is on no list", "Hidden Harry" not in names, str(names))
    check("and a list does carry our players (guard)", {"Sam Smith", "Jo Jones"} <= names)
    jo = by(r.get("bowling"), "name", "Jo Jones") or {}
    check("Jo bowling: 7 wickets, 18.3 overs, best 5/30", (jo.get("wickets"), jo.get("overs"), jo.get("best")) == (7, "18.3", "5/30"), str(jo))
    top = (r.get("top_scores") or [{}])[0]
    check("top score is Jo's 102 against Subiaco, A Grade", (top.get("runs"), top.get("grade"), top.get("opp")) == (102, "A Grade", "Subiaco-Floreat 1st XI"), str(top))
    bb = (r.get("best_bowling") or [{}])[0]
    check("best bowling 5/30", (bb.get("wickets"), bb.get("runs")) == (5, 30), str(bb))
    check("fielding: Sam 3 dismissals", (by(r.get("fielding"), "name", "Sam Smith") or {}).get("dismissals") == 3)
    check("months: Oct and Nov", [m.get("month") for m in r.get("months") or []] == ["2026-10", "2026-11"], str(r.get("months")))
    check("players used: Sam and Jo", r.get("players") == 2, str(r.get("players")))

    ms = r.get("milestones") or []
    check("milestones: Sam's 1000 runs in the window", any(m.get("name") == "Sam Smith" and m.get("value") == 1000 for m in ms), str(ms))
    check("milestones: not the hidden player, not last season's, not another club's", len(ms) == 1, str(ms))

    ra = await review(g=["a grade"])
    check("a grade pick narrows figures: 2 games, Jo's duck in B Grade gone", (ra.get("club") or {}).get("games") == 2 and (by(ra.get("batting"), "name", "Jo Jones") or {}).get("innings") == 1, str(ra.get("club")))
    check("and still lists every grade for the filter", len(ra.get("grades") or []) == 2)
    rd = await review(start="2026-11-01")
    check("a later start leaves only November", (rd.get("club") or {}).get("games") == 1, str(rd.get("club")))
    check("period key: start and open end", (await review(end=None)).get("period", {}).get("key") == "2026-09-01:now")

    put, get = getattr(R, "put_notes", None), getattr(R, "get_notes", None)
    if put and get:
        user = SimpleNamespace(id=None)
        async with base.Session() as s:
            await put(key="2026-09-01:now", patch={"headline": "Flying start", "notes": "Keep it up"}, db=s, club=CLUB, user=user)
        async with base.Session() as s:
            await put(key="2026-09-01:now", patch={"notes": None, "star": "x"}, db=s, club=CLUB, user=user)
        async with base.Session() as s:
            n = await get(key="2026-09-01:now", db=s, club=CLUB)
    else:
        n = {}
    d = (n or {}).get("data") or {}
    check("notes: an absent key is kept, a null clears, a new key lands", d == {"headline": "Flying start", "star": "x"}, str(d))

    from fastapi import HTTPException
    req = getattr(R, "require_club", None)
    try:
        if req is None:
            raise RuntimeError("no gate")
        await req(club=SimpleNamespace(id=str(ORG), workspace_kind="association"))
        refused = False
    except HTTPException as e:
        refused = e.status_code == 404
    except Exception:
        refused = False
    check("an association workspace is refused with 404", refused)

    print(f"\n{PASS} passed, {FAIL} failed")
    await base.engine.dispose()
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    asyncio.run(main())
