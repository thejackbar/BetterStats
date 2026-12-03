"""Verification for starting a BetterFantasyCricket competition part way through the season.

Asked for: "set up the fantasy league to run after Christmas for the back half of the season ... the
ability to set a fixture round or particular date that the fantasy league starts on". Before this the
rounds were always the whole draw from its first weekend, so round 1 was October and there was no way
to start later.

This runs the SHIPPED route bodies (`routers/fantasy.start_options`, `set_start`) and
`services/fantasy_engine` over a real Postgres with the `v_effective_*` views, with only the
Play-Cricket network calls replaced by a draw shaped like the real `/scores/grades/{id}/matches`
payload: three weekends before Christmas, a two day game on 9 and 16 Jan, then 23 Jan and 6 Feb.

Second report (Dec 2026): a club that created its season early saw "The start can't be moved now: 8
rounds already confirmed; teams already have points" with no teams playing. The nightly job confirms
finished rounds on its own and that writes player points, which the first version counted as teams.
Sections 9 to 11 cover it.

CONTROL (`--control`): the engine at git HEAD (the first version) is loaded and its blockers read over
three rounds the nightly job confirmed with no teams. It must refuse, naming teams that do not exist.

Run:  DATABASE_URL=postgresql+asyncpg://root@/fantasy_start?host=/var/run/postgresql \\
      python verification/verify_fantasy_start_date.py [--control]
"""
from __future__ import annotations

import asyncio
import importlib.util
import subprocess
import sys
import uuid
from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import verify_fantasy_rounds as base   # schema builder, draw row shapes, the same DATABASE_URL
from sqlalchemy import select, text

from app.models.db import (Organisation, Season, Grade, Game, Player, FantasySeason, FantasyRound,
                           FantasyLeague, FantasyManager, FantasySquad)
from app.services import grassroots_scores_client as gr
from app.services import playhq_client
from app.services import fantasy_engine, fantasy_audit
from app.routers import fantasy as fantasy_router

Session = base.Session
PASS = FAIL = 0


def check(label: str, ok: bool, detail: str = "") -> None:
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  ok   {label}")
    else:
        FAIL += 1
        print(f"  FAIL {label}{('  - ' + detail) if detail else ''}")


XM = uuid.uuid4()
GUID = "ca-grade-xmas"
DRAW = [
    base.match("2026-10-17", "Xmas CC", "Rovers", 3, str(XM)),
    base.match("2026-10-24", "Tigers", "Xmas CC", 0, None, str(XM)),
    base.match("2026-12-12", "Xmas CC", "Lions", 0, str(XM)),
    base.two_day("2027-01-09", "2027-01-16", XM),
    base.match("2027-01-23", "Xmas CC", "Eagles", 0, str(XM)),
    base.match("2027-02-06", "Sharks", "Xmas CC", 0, None, str(XM)),
]


async def fake_matches(grade_id: str, *, force: bool = False):
    return list(DRAW) if grade_id == GUID else []


async def fake_seasons(org_id: str):
    return [{"id": "ca-season-2026", "name": "Summer 2026/27", "startDate": "2026-07-01"}]


async def fake_teams(org_id: str, season_id: str):
    return [{"id": "t1", "grades": [{"id": GUID, "name": "Firsts"}]}]


async def seed() -> uuid.UUID:
    async with Session() as s:
        s.add(Organisation(id=XM, name="Xmas Cricket Club", slug="xmas", is_active=True))
        await s.flush()
        sx = Season(id=uuid.uuid4(), organisation_id=XM, name="Summer 2026/27", year=2026, grassroots_id="ca-season-2026")
        s.add(sx)
        await s.flush()
        g = Grade(id=uuid.uuid4(), season_id=sx.id, name="Firsts", grassroots_id=GUID)
        s.add(g)
        await s.flush()
        # A game already played and stored before Christmas.
        s.add(Game(id=uuid.uuid4(), grade_id=g.id, played_at=date(2026, 10, 17), home_team="Xmas CC",
                   away_team="Rovers", home_org_id=XM, status="COMPLETED"))
        fs = FantasySeason(organisation_id=XM, season_year=2026, name="2026/27 Fantasy",
                           status="setup", scoring={}, rules={})
        s.add(fs)
        await s.commit()
        return fs.id


async def auto_confirm(fs_id, n: int) -> None:
    """What the nightly job does on the live site: settle the first n rounds with no teams in them,
    then a player's points on round 1 as settlement writes them (no ``manual`` flag)."""
    async with Session() as s:
        fs = await s.get(FantasySeason, fs_id)
        rs = (await s.execute(select(FantasyRound).where(FantasyRound.fantasy_season_id == fs_id)
                              .order_by(FantasyRound.round_number))).scalars().all()
        for rnd in rs[:n]:
            await fantasy_engine.settle_round(s, fs, rnd)
        # A round with player figures flips the season to active as it settles (settle_round); this harness
        # stores no figures, so settle_round takes its empty-round path, which does not. Set it as the live
        # site has it, so "goes back to open" is tested against the real starting state.
        await s.execute(text("UPDATE fantasy_seasons SET status = 'active' WHERE id = :f"), {"f": fs_id})
        pid = uuid.uuid4()
        s.add(Player(id=pid, name="Engine Scored", organisation_id=XM))
        await s.flush()
        await s.execute(text("INSERT INTO fantasy_player_round_scores (id, fantasy_season_id, round_id, player_id, total_points, breakdown) "
                             "VALUES (gen_random_uuid(), :f, :r, :p, 30, '{}'::jsonb)"), {"f": fs_id, "r": rs[0].id, "p": pid})
        await s.commit()


async def late_squad(fs_id) -> uuid.UUID:
    """A team registered after those rounds were confirmed (so it has no round rows), stamped as a late join."""
    async with Session() as s:
        lg = FantasyLeague(fantasy_season_id=fs_id, organisation_id=XM, kind="global_salary_cap", name="Club ladder")
        mg = FantasyManager(organisation_id=XM, display_name="Late Manager")
        s.add_all([lg, mg])
        await s.flush()
        sq = FantasySquad(fantasy_season_id=fs_id, league_id=lg.id, manager_id=mg.id, organisation_id=XM,
                          team_name="Late XI", free_transfers=2, joined_round=4, catchup_points=0)
        s.add(sq)
        await s.commit()
        return sq.id


async def windows(fs_id) -> list[tuple[str, str]]:
    async with Session() as s:
        rs = (await s.execute(select(FantasyRound).where(FantasyRound.fantasy_season_id == fs_id)
                              .order_by(FantasyRound.round_number))).scalars().all()
        return [(r.start_date.isoformat(), r.end_date.isoformat()) for r in rs]


async def rules_of(fs_id) -> dict:
    async with Session() as s:
        return dict((await s.get(FantasySeason, fs_id)).rules or {})


async def put_start(fs_id, value, *, send=True):
    body = fantasy_router.StartUpdate(start_date=value) if send else fantasy_router.StartUpdate()
    async with Session() as s:
        try:
            return 200, await fantasy_router.set_start(str(fs_id), body, club=SimpleNamespace(id=XM), user=SimpleNamespace(username='admin'), db=s, _=None)
        except fantasy_router.HTTPException as e:
            return e.status_code, e.detail


async def run_control() -> int:
    src = subprocess.check_output(["git", "show", "HEAD:backend/app/services/fantasy_engine.py"],
                                  cwd=Path(__file__).resolve().parent.parent.parent, text=True)
    tmp = Path(__file__).resolve().parent / "_fantasy_engine_start_control.py"
    tmp.write_text(src)
    try:
        spec = importlib.util.spec_from_file_location("fantasy_engine_start_control", tmp)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        fs_id = await seed()
        async with Session() as s:
            await mod.generate_rounds(s, await s.get(FantasySeason, fs_id))
            await s.commit()
        await auto_confirm(fs_id, 3)
        async with Session() as s:
            b = await mod.start_change_blockers(s, await s.get(FantasySeason, fs_id))
        print(f"CONTROL (HEAD engine) blockers for rounds the nightly job confirmed with no teams: {b!r}")
        check("control reproduces the club's screen: refused with 'teams already have points' and no team exists",
              any("confirmed" in x for x in b) and any("teams already have points" in x for x in b), repr(b))
        return 0 if FAIL == 0 else 1
    finally:
        tmp.unlink(missing_ok=True)


async def main() -> int:
    await base.build_schema()
    async with base.engine.begin() as conn:   # lifespan raw-SQL table, column for column (main.py)
        await conn.execute(text("""CREATE TABLE IF NOT EXISTS audit_logs (id SERIAL PRIMARY KEY, created_at TIMESTAMPTZ DEFAULT NOW(),
            org_id UUID NOT NULL, user_id UUID, action TEXT NOT NULL, target_type TEXT, target_id TEXT, details JSONB DEFAULT '{}')"""))
    gr.get_grade_matches = fake_matches
    playhq_client.get_seasons = fake_seasons
    playhq_client.get_teams = fake_teams
    if "--control" in sys.argv:
        return await run_control()

    fs_id = await seed()
    club = SimpleNamespace(id=XM)

    print("1. No start date: the whole season, as before")
    async with Session() as s:
        res = await fantasy_engine.generate_rounds(s, await s.get(FantasySeason, fs_id))
        await s.commit()
    w = await windows(fs_id)
    check("six rounds, round 1 is the October weekend", len(w) == 6 and w[0] == ("2026-10-17", "2026-10-17"), repr(w))
    check("no start sentence in the detail", "Round 1 is the first weekend" not in res.get("detail", ""), res.get("detail", ""))

    print("2. The picker lists the whole draw, and nothing blocks a move yet")
    async with Session() as s:
        opts = await fantasy_router.start_options(str(fs_id), club=club, db=s, _=None)
    check("start_date is null", opts.get("start_date") is None, repr(opts.get("start_date")))
    check("draw has all six weekends numbered from 1",
          [d["weekend"] for d in opts.get("draw", [])] == [1, 2, 3, 4, 5, 6], repr(opts.get("draw")))
    check("weekend 4 is the two day game, 9 to 16 Jan",
          opts["draw"][3]["start"] == "2027-01-09" and opts["draw"][3]["end"] == "2027-01-16", repr(opts["draw"][3]))
    check("no blockers", opts.get("blockers") == [], repr(opts.get("blockers")))

    print("3. A manual lock on round 1, then start after Christmas")
    async with Session() as s:
        r1 = (await s.execute(select(FantasyRound).where(FantasyRound.fantasy_season_id == fs_id,
                                                          FantasyRound.round_number == 1))).scalar_one()
        r1.lock_at, r1.lock_manual = datetime(2026, 10, 17, 1, 0, tzinfo=timezone.utc), True
        await s.commit()
    code, res = await put_start(fs_id, date(2027, 1, 1))
    check("PUT start 1 Jan answers 200", code == 200, repr(res))
    w = await windows(fs_id)
    check("three rounds: 9-16 Jan, 23 Jan, 6 Feb",
          w == [("2027-01-09", "2027-01-16"), ("2027-01-23", "2027-01-23"), ("2027-02-06", "2027-02-06")], repr(w))
    check("detail names the start", "1 Jan 2027" in (res.get("detail") or ""), res.get("detail") if code == 200 else "")
    check("detail says the hand-set lock went back to the default", "set by hand" in (res.get("detail") or ""), res.get("detail") if code == 200 else "")
    async with Session() as s:
        r1 = (await s.execute(select(FantasyRound).where(FantasyRound.fantasy_season_id == fs_id,
                                                          FantasyRound.round_number == 1))).scalar_one()
        check("round 1 is not lock_manual and locks on 9 Jan", (not r1.lock_manual) and r1.lock_at.date().isoformat() in ("2027-01-09", "2027-01-08"),
              f"{r1.lock_manual} {r1.lock_at}")
    check("rules store the start", (await rules_of(fs_id)).get("start_date") == "2027-01-01")
    async with Session() as s:
        opts = await fantasy_router.start_options(str(fs_id), club=club, db=s, _=None)
    check("picker still lists the whole draw after the start moved", len(opts.get("draw", [])) == 6, repr(opts.get("draw")))
    check("picker shows the start", opts.get("start_date") == "2027-01-01")

    print("4. The October game is outside the competition, and the audit does not call it a fault")
    async with Session() as s:
        fs = await s.get(FantasySeason, fs_id)
        a = await fantasy_audit.audit_season(s, fs, check_draw=False, today=date(2027, 2, 20))
        check("audit lists no uncovered game", a.get("uncovered_games") == [], repr(a.get("uncovered_games")))
        fs.rules = {}   # in memory only: the same rounds without a start would leave October uncovered
        a2 = await fantasy_audit.audit_season(s, fs, check_draw=False, today=date(2027, 2, 20))
        check("pair: without the start, the audit does flag the October game",
              [g["date"] for g in a2.get("uncovered_games", [])] == ["2026-10-17"], repr(a2.get("uncovered_games")))
        await s.rollback()

    print("5. A start inside the two day game leaves that game out rather than dragging round 1 back")
    code, res = await put_start(fs_id, date(2027, 1, 12))
    w = await windows(fs_id)
    check("PUT start 12 Jan answers 200", code == 200, repr(res))
    check("two rounds: 23 Jan and 6 Feb", w == [("2027-01-23", "2027-01-23"), ("2027-02-06", "2027-02-06")], repr(w))

    print("6. A start with nothing after it is refused and changes nothing")
    code, res = await put_start(fs_id, date(2027, 3, 1))
    check("answers 400", code == 400, repr(res))
    check("names the date", "1 Mar 2027" in str(res), str(res))
    check("rules keep 12 Jan", (await rules_of(fs_id)).get("start_date") == "2027-01-12")
    check("rounds unchanged", await windows(fs_id) == w)

    print("7. An absent key is not a clear")
    code, res = await put_start(fs_id, None, send=False)
    check("answers 400", code == 400, repr(res))
    check("rules keep 12 Jan", (await rules_of(fs_id)).get("start_date") == "2027-01-12")

    print("8. Explicit null runs the whole season again")
    code, res = await put_start(fs_id, None)
    check("answers 200", code == 200, repr(res))
    w = await windows(fs_id)
    check("six rounds from October again", len(w) == 6 and w[0][0] == "2026-10-17", repr(w))
    check("start_date gone from rules", "start_date" not in await rules_of(fs_id))

    print("9. The nightly job confirmed rounds with nobody playing (the reported club): the start still moves")
    await auto_confirm(fs_id, 3)
    squad_id = await late_squad(fs_id)
    async with Session() as s:
        opts = await fantasy_router.start_options(str(fs_id), club=club, db=s, _=None)
    check("no blockers for engine-only rounds", opts.get("blockers") == [], repr(opts.get("blockers")))
    check("picker says 3 rounds would be reopened", opts.get("reopens") == 3, repr(opts.get("reopens")))
    async with Session() as s:
        check("season is active before the change (as on the live site)", (await s.get(FantasySeason, fs_id)).status == "active")
    code, res = await put_start(fs_id, date(2027, 1, 1))
    check("PUT start 1 Jan answers 200", code == 200, repr(res))
    w = await windows(fs_id)
    check("three rounds from 9 Jan", w == [("2027-01-09", "2027-01-16"), ("2027-01-23", "2027-01-23"), ("2027-02-06", "2027-02-06")], repr(w))
    check("detail says the confirmed rounds were cleared", "3 rounds confirmed before had no teams" in (res.get("detail") or ""),
          res.get("detail") if code == 200 else "")
    async with Session() as s:
        st = [r[0] for r in (await s.execute(text(
            "SELECT status FROM fantasy_rounds WHERE fantasy_season_id = :f ORDER BY round_number"), {"f": fs_id})).all()]
        check("every round is upcoming", st == ["upcoming"] * 3, repr(st))
        n = (await s.execute(text("SELECT COUNT(*) FROM fantasy_player_round_scores WHERE fantasy_season_id = :f"), {"f": fs_id})).scalar_one()
        check("the engine's player points are gone", n == 0, f"{n} rows")
        check("season is open again, so teams can still be built", (await s.get(FantasySeason, fs_id)).status == "open")
        sq = (await s.execute(text("SELECT free_transfers, joined_round, catchup_points FROM fantasy_squads WHERE id = :i"),
                              {"i": squad_id})).one()
        check("a team that joined mid-season keeps its free transfers and now starts at round 1",
              sq[0] == 2 and sq[1] is None and float(sq[2]) == 0, repr(tuple(sq)))
        audit = (await s.execute(text("SELECT details FROM audit_logs WHERE action = 'fantasy_set_start'"))).scalars().all()
        check("one audit entry per start change in this run, the last naming 3 rounds reopened",
              bool(audit) and audit[-1].get("rounds_reopened") == 3 and audit[-1].get("after") == "2027-01-01", repr(audit[-1:]))

    print("10. A team that has played a round still locks the start")
    async with Session() as s:
        r1 = (await s.execute(text("SELECT id FROM fantasy_rounds WHERE fantasy_season_id = :f AND round_number = 1"), {"f": fs_id})).scalar_one()
        await s.execute(text("INSERT INTO fantasy_squad_round_scores (id, squad_id, round_id, points, raw_points, transfer_hit, transfers_made) "
                             "VALUES (gen_random_uuid(), :sq, :r, 40, 40, 0, 0)"), {"sq": squad_id, "r": r1})
        await s.commit()
    code, res = await put_start(fs_id, None)
    check("answers 409", code == 409, repr(res))
    check("says a team has played", "1 team has already played a round" in str(res), str(res))
    check("start unchanged", (await rules_of(fs_id)).get("start_date") == "2027-01-01")
    async with Session() as s:
        await s.execute(text("DELETE FROM fantasy_squad_round_scores WHERE squad_id = :sq"), {"sq": squad_id})
        await s.commit()

    print("11. A hand-typed score locks the start")
    async with Session() as s:
        pid = uuid.uuid4()
        s.add(Player(id=pid, name="Hand Typed", organisation_id=XM))
        await s.flush()
        await s.execute(text("INSERT INTO fantasy_player_round_scores (id, fantasy_season_id, round_id, player_id, total_points, breakdown) "
                             "VALUES (gen_random_uuid(), :f, :r, :p, 12, CAST(:b AS JSONB))"),
                        {"f": fs_id, "r": r1, "p": pid, "b": '{"manual": true}'})
        await s.commit()
    code, res = await put_start(fs_id, None)
    check("answers 409", code == 409, repr(res))
    check("says a score was typed in by hand", "1 player score was typed in by hand" in str(res), str(res))
    async with Session() as s:
        opts = await fantasy_router.start_options(str(fs_id), club=club, db=s, _=None)
    check("picker shows the blocker", opts.get("blockers") == ["1 player score was typed in by hand"], repr(opts.get("blockers")))

    print(f"\n{PASS} passed, {FAIL} failed")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
