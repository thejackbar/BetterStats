"""Verification for the Selection Whiteboard's one-request board, against a real Postgres.

`GET /selection/board?ids=a,b,c` builds the club-wide part of every team's selection once
(`build_pool_context`) and sends each player's record once, with only what differs per team
(`pool_diff`). This proves it changes nothing a screen can see:

  dump OUT.json     seed the club and record what `GET /selection/{id}` returns for every
                    fixture, whole pool and trimmed. Run it on the PREVIOUS commit.
  check GOLDEN.json [--out DIR]
                    on this commit, in the same database:
                    1. every fixture's `GET /selection/{id}` is byte-for-byte what the previous
                       commit returned (the refactor into a shared context changed nothing),
                    2. the board answer, put back together, is byte-for-byte those same answers,
                       for each day, for a single team, for any order of teams, whole and trimmed,
                    3. the paths where teams differ are really in the data (fees, rules, nets, a
                       two-day game, clashes, drafts, juniors, an old player in an XI), so the
                       equality is not an empty one,
                    4. the board is smaller than the separate answers.
                    `--out` also writes the real responses for the browser check.

Control: on the previous commit `check` fails at once on "the board route exists" and on
nothing it has no way to answer.

  DATABASE_URL=postgresql+asyncpg://... python verification/verify_whiteboard_board.py dump /tmp/golden.json
  DATABASE_URL=postgresql+asyncpg://... python verification/verify_whiteboard_board.py check /tmp/golden.json --out /tmp/dumps
  DATABASE_URL=postgresql+asyncpg://... python verification/verify_whiteboard_board.py serve 8765
      serves the real /selection routes over the seeded club for the browser check
      (frontend/verification/verify_whiteboard_board_browser.mjs), which reads this server's own answers.
"""
from __future__ import annotations

import asyncio
import json
import os
import random
import re
import sys
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("SECRET_KEY", "verify-secret-key-for-tests-only")

from fastapi.encoders import jsonable_encoder
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from _view_ddl import view_statements
from app.models.db import (
    Base, Organisation, Player, Team, TeamMember, Grade, Season, Fixture, FixtureLineup,
    FeeSchedule, FeeMember, FeeMemberSeason,
)
from app.services.selection_rule_ddl import SELECTION_RULE_STATEMENTS

MAIN = Path(__file__).resolve().parent.parent / "app/main.py"
DB = os.environ["DATABASE_URL"]
engine = create_async_engine(DB, echo=False)
Session = async_sessionmaker(engine, expire_on_commit=False)
NS = uuid.UUID("5a1f0000-0000-4000-8000-00000000b0a2")
U = lambda *k: uuid.uuid5(NS, "/".join(map(str, k)))

PASS = FAIL = 0
FAILURES: list[str] = []


def check(label, got, want=True):
    global PASS, FAIL
    if got == want:
        PASS += 1
        print(f"  ok   {label}")
    else:
        FAIL += 1
        FAILURES.append(label)
        g, w = repr(got), repr(want)
        print(f"  FAIL {label}: got {g[:160]}, want {w[:160]}")


def canon(x) -> str:
    return json.dumps(jsonable_encoder(x), sort_keys=True)


def _create_stmt(table):
    m = re.search(r"(CREATE TABLE IF NOT EXISTS " + table + r" \([\s\S]*?\n\s*\))", MAIN.read_text())
    return m.group(1) if m else None


async def schema():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await conn.execute(text("ALTER TABLE games ADD COLUMN IF NOT EXISTS innings_totals JSONB"))
        await conn.execute(text(
            "DO $$ BEGIN IF (SELECT data_type FROM information_schema.columns WHERE table_name='games' "
            "AND column_name='raw_payload') = 'json' THEN "
            "ALTER TABLE games ALTER COLUMN raw_payload TYPE jsonb USING raw_payload::jsonb; END IF; END $$"))
        for t in ("net_sessions", "net_attendance"):
            stmt = _create_stmt(t)
            if stmt:
                await conn.execute(text(stmt))
        from app.services.selection_draft_ddl import STATEMENTS as D
        from app.services.selection_lock_ddl import STATEMENTS as L
        from app.services.team_sides_ddl import STATEMENTS as S
        for stmt in list(D) + list(L) + list(S):
            await conn.execute(text(stmt))
        for stmt in SELECTION_RULE_STATEMENTS:
            await conn.execute(text(stmt))
        stmts = view_statements()
        for _ in range(2):
            for name, sql in stmts:
                await conn.execute(text(f"DROP VIEW IF EXISTS {name} CASCADE"))
                await conn.execute(text(sql.replace("OR REPLACE ", "")))
        for stmt in (
            """CREATE TABLE IF NOT EXISTS season_aliases (id SERIAL PRIMARY KEY, merged_at TIMESTAMPTZ DEFAULT NOW(),
                org_id UUID NOT NULL, canonical_season_id UUID NOT NULL REFERENCES seasons(id) ON DELETE CASCADE,
                alias_season_id UUID NOT NULL REFERENCES seasons(id) ON DELETE CASCADE, undone_at TIMESTAMPTZ)""",
            """CREATE TABLE IF NOT EXISTS grade_merge_logs (id SERIAL PRIMARY KEY, merged_at TIMESTAMPTZ DEFAULT NOW(),
                org_id UUID NOT NULL, canonical_name TEXT NOT NULL, alias_name TEXT NOT NULL, undone_at TIMESTAMPTZ)""",
        ):
            await conn.execute(text(stmt))


TEAMS = [("1st XI", 1), ("2nd XI", 2), ("3rd XI", 3), ("4th XI", 4), ("Women's 1st", 1), ("Year 4", 0), ("Old Boys", 0)]
ORG = U("org")


def days():
    today = date.today()
    sat = today + timedelta(days=(5 - today.weekday()) % 7 or 7)
    return today, sat, sat + timedelta(days=7)


FX_PLAN = [  # key, team, day index, end_on offset
    ("a1", "1st XI", 0, None), ("a2", "2nd XI", 0, None), ("a3", "3rd XI", 0, None),
    ("a4", "4th XI", 0, 7),                       # a two-day game: this Saturday and next
    ("aw", "Women's 1st", 0, None), ("ay", "Year 4", 0, None),
    ("b1", "1st XI", 1, None), ("b2", "2nd XI", 1, None),
]


async def seed():
    today, sat, sat2 = days()
    async with Session() as db:
        if await db.get(Organisation, ORG):
            return
    rnd = random.Random(20261207)
    days_back = lambda n: today - timedelta(days=n)

    async with Session() as db:
        db.add(Organisation(id=ORG, name="Board CC", slug="board-cc", module_overrides=["fees"],
                            selection_rules_config={"played_years": {"selection": 3, "availability": 0}}))
        await db.flush()
        seasons = [U("season", i) for i in range(2)]
        for i, sid in enumerate(seasons):
            db.add(Season(id=sid, organisation_id=ORG, name=f"S{i}", year=today.year - i))
        await db.flush()
        grade = {}
        for i, sid in enumerate(seasons):
            for n, _ in TEAMS:
                grade[(i, n)] = U("grade", i, n)
                db.add(Grade(id=grade[(i, n)], season_id=sid, name=n, fee_format="women" if n.startswith("Women") else None))
        await db.flush()
        team = {}
        for n, seq in TEAMS:
            team[n] = U("team", n)
            db.add(Team(id=team[n], organisation_id=ORG, name=n, sequence=seq, grade_id=grade[(0, n)]))
        await db.flush()

        # players, in eras
        P = []   # (key, last_played|None, kwargs, squads)
        for i in range(120):
            P.append((f"r{i}", days_back(3 + (i * 7) % 300), {"gender": "female" if i % 6 == 0 else "male"},
                      [TEAMS[i % 5][0]] + ([TEAMS[(i + 1) % 3][0]] if i % 7 == 0 else [])))
        for i in range(40):
            P.append((f"m{i}", days_back(365 * 2 + i * 9), {}, [TEAMS[i % 4][0]]))
        edge = date(today.year - 3, today.month, min(today.day, 28))
        for i, off in enumerate((-30, -4, -2, 0, 1, 40)):
            P.append((f"e{i}", edge + timedelta(days=off), {}, ["3rd XI"]))
        for i in range(176):
            P.append((f"o{i}", days_back(365 * 4 + i * 17), {"gender": "female" if i % 5 == 0 else "male"},
                      ["Old Boys"] if i % 2 == 0 else []))
        for i in range(10):
            P.append((f"j{i}", days_back(365 * 5 + i * 11), {}, ["Year 4"]))
        for i in range(4):
            P.append((f"x{i}", days_back(365 * 6 + i * 30), {"status": "inactive"}, ["Old Boys"]))
        for i in range(4):
            P.append((f"n{i}", None, {}, ["3rd XI"] if i % 2 else []))
        P.append(("cleared", days_back(365 * 8), {"dormancy_cleared_on": days_back(20)}, ["Old Boys"]))
        P.append(("rinact", days_back(9), {"status": "inactive"}, []))
        pid = {k: U("player", k) for k, *_ in P}
        for k, last, kw, squads in P:
            db.add(Player(id=pid[k], organisation_id=ORG, name=f"{k.upper()} Person", is_player=True,
                          status=kw.get("status", "active"), gender=kw.get("gender", "male"),
                          dormancy_cleared_on=kw.get("dormancy_cleared_on"),
                          is_overseas=True if k in ("r5", "r10", "r15", "r20", "m3") else None,
                          skill_positions=rnd.choice([["BAT"], ["BWL"], ["ALL"], ["BAT", "WKT"]])))
        await db.flush()
        for k, last, kw, squads in P:
            for sq in dict.fromkeys(squads):
                db.add(TeamMember(team_id=team[sq], player_id=pid[k], organisation_id=ORG))
        await db.commit()

    # history, in bulk
    games, apps, bats, bowls = [], [], [], []
    for k, last, kw, squads in P:
        if last is None:
            continue
        for g in range(6):
            gid = U("game", k, g)
            when = last - timedelta(days=14 * g)
            tn = squads[0] if squads else "1st XI"
            games.append({"id": gid, "grade": grade[(0, tn)] if tn in dict(TEAMS) else grade[(0, "1st XI")], "at": when})
            apps.append({"g": gid, "p": pid[k], "t": tn})
            bats.append({"g": gid, "p": pid[k], "r": rnd.randint(0, 80)})
            if rnd.random() < 0.5:
                bowls.append({"g": gid, "p": pid[k], "w": rnd.randint(0, 5)})
    async with engine.begin() as c:
        await c.execute(text("INSERT INTO games (id, grade_id, played_at, is_final, status) VALUES (:id, :grade, :at, false, 'completed')"), games)
        await c.execute(text("INSERT INTO game_appearances (game_id, player_id, team_name) VALUES (:g, :p, :t)"), apps)
        await c.execute(text("INSERT INTO batting_innings (game_id, player_id, innings_number, runs, balls, did_not_bat, not_out, batting_position) VALUES (:g, :p, 1, :r, 30, false, false, 1)"), bats)
        await c.execute(text("INSERT INTO bowling_spells (game_id, player_id, innings_number, overs, runs, wickets) VALUES (:g, :p, 1, 4, 20, :w)"), bowls)
        await c.execute(text(
            "INSERT INTO player_season_stats (player_id, season_id, matches, batting_innings, runs, batting_average, wickets, bowling_innings, source) "
            "SELECT p.id, :s, 12, 11, 220, 20.0, 9, 8, 'api' FROM players p WHERE p.organisation_id = :o AND p.name LIKE 'R%'"),
            {"s": U("season", 0), "o": ORG})
        # availability: explicit for most, a period for a few
        rows = []
        for d in (sat, sat + timedelta(days=7)):
            for k, *_ in P:
                if rnd.random() < 0.7:
                    rows.append({"o": ORG, "p": pid[k], "d": d, "s": rnd.choice(["AVAILABLE", "AVAILABLE", "UNAVAILABLE", "MAYBE"])})
        await c.execute(text("INSERT INTO player_availability (organisation_id, player_id, avail_date, status, source) VALUES (:o, :p, :d, :s, 'player')"), rows)
        for i in range(12):
            await c.execute(text(
                "INSERT INTO player_availability_periods (organisation_id, player_id, start_date, end_date, status, reason) "
                "VALUES (:o, :p, :a, :b, 'UNAVAILABLE', 'away')"), {"o": ORG, "p": pid[f"r{30+i}"], "a": sat - timedelta(days=2), "b": sat + timedelta(days=9)})
        # nets: a session last week, forty came
        nsid = U("net")
        await c.execute(text("INSERT INTO net_sessions (id, organisation_id, session_date) VALUES (:i, :o, :d)"), {"i": nsid, "o": ORG, "d": days_back(8)})
        for i in range(40):
            await c.execute(text("INSERT INTO net_attendance (id, session_id, organisation_id, player_id) VALUES (:i, :s, :o, :p)"),
                            {"i": U("na", i), "s": nsid, "o": ORG, "p": pid[f"r{i*2}"]})

    async with Session() as db:
        # fees: sixty members owe their membership
        sched = FeeSchedule(id=U("sched"), organisation_id=ORG, season_id=U("season", 0), name="Senior", membership_amount=100, match_day_rate=0)
        db.add(sched)
        await db.flush()
        for i in range(60):
            fm = FeeMember(id=U("fm", i), organisation_id=ORG, player_id=pid[f"r{i}"], full_name=f"R{i} Person")
            db.add(fm)
            await db.flush()
            db.add(FeeMemberSeason(id=U("fms", i), member_id=fm.id, season_id=U("season", 0), organisation_id=ORG, fee_schedule_id=sched.id))
        # fixtures
        fixtures = {}
        for key, tn, di, end_off in FX_PLAN:
            d = sat if di == 0 else sat2
            fixtures[key] = U("fx", key)
            db.add(Fixture(id=fixtures[key], organisation_id=ORG, played_on=d, end_on=d + timedelta(days=end_off) if end_off else None,
                           start_time="12:00", status="UPCOMING", source="manual", team_id=team[tn], grade_id=grade[(0, tn)],
                           opponent_name=f"Opp {key}", label=key,
                           locked_at=datetime.now(timezone.utc) if key == "aw" else None))
        await db.flush()

        def xi(key, keys):
            for bo, k in enumerate(keys, 1):
                db.add(FixtureLineup(fixture_id=fixtures[key], player_id=pid[k], organisation_id=ORG, batting_order=bo))
        xi("a1", [f"r{i}" for i in range(11)])
        xi("a2", [f"r{i}" for i in range(11, 21)] + ["o2"])                # an old player in an XI
        xi("a3", [f"r{i}" for i in range(22, 29)] + ["r3"])                # r3 is also in the 1st XI: a clash
        xi("a4", [f"r{i}" for i in range(29, 36)])
        xi("aw", [f"r{i}" for i in range(0, 60, 6)])
        xi("ay", ["j0", "j1", "r50"])
        xi("b1", [f"r{i}" for i in range(60, 71)])
        xi("b2", [f"r{i}" for i in range(71, 80)] + ["o4"])
        await db.commit()
    async with engine.begin() as c:
        d2 = {"slots": [str(pid["o6"]), None, str(pid["o8"]), str(pid["r90"])], "captain_id": str(pid["o8"]), "wicket_keeper_id": None,
              "demotions": [{"player_id": str(pid["r1"]), "fixture_id": str(fixtures["a3"]), "batting_order": 2, "callup_id": str(pid["o10"])}]}
        d3 = {"slots": [str(pid[f"r{i}"]) for i in range(40, 46)], "captain_id": None, "wicket_keeper_id": None, "demotions": []}
        for key, dr in (("a2", d2), ("a3", d3)):
            await c.execute(text("INSERT INTO selection_drafts (fixture_id, organisation_id, draft, version) VALUES (:f, :o, CAST(:d AS jsonb), 1)"),
                            {"f": fixtures[key], "o": ORG, "d": json.dumps(dr)})
        # rules the club has written
        from app.services import selection_rules as rules_svc
        wrote = []
        for kind, cfg in (("overseas", {"max_in_xi": 1}), ("rest", {}), ("registration", {}), ("training", {}), ("fees", {})):
            try:
                config = rules_svc.clean_config(kind, cfg)
            except Exception:
                continue
            await c.execute(text(
                "INSERT INTO selection_rules (organisation_id, kind, name, enabled, severity, scope, config, position) "
                "VALUES (:o, :k, :n, true, :sev, CAST(:sc AS jsonb), CAST(:cf AS jsonb), :pos)"),
                {"o": ORG, "k": kind, "n": kind, "sev": rules_svc.clean_severity(kind, None), "sc": json.dumps({}), "cf": json.dumps(config), "pos": len(wrote)})
            wrote.append(kind)
        print("  rules written:", wrote)


def fx_ids():
    return {key: str(U("fx", key)) for key, *_ in FX_PLAN}


async def singles(db, club, trim):
    from app.routers.selection import get_selection
    out = {}
    for key, fid in fx_ids().items():
        out[key] = canon(await (get_selection(fid, db, club, trim_old=True) if trim else get_selection(fid, db, club)))
    return out


def rebuild(board):
    """The browser's side (frontend/src/pages/admin/betterselect/selectionBoard.js), in Python."""
    out = {}
    for fx in board["fixtures"]:
        d = {k: v for k, v in fx.items() if k not in ("pool_order", "pool_diff")}
        pool = []
        for pid in fx["pool_order"]:
            rec = dict(board["players"][pid])
            diff = fx["pool_diff"].get(pid)
            if diff:
                rec.update({k: v for k, v in diff.items() if k != "_drop"})
                for k in diff.get("_drop", []):
                    rec.pop(k, None)
            pool.append(rec)
        d["pool"] = pool
        out[d["fixture"]["id"]] = canon(d)
    return out


async def serve(port):
    """The real selection router over the seeded club: the routes' own bodies, the database's own data.
    Only the sign-in is replaced (every capability held)."""
    import uvicorn
    from fastapi import FastAPI
    from app.models.db import get_db
    from app.routers import selection as sel
    from app.routers.auth import get_current_club, get_current_user

    class Me:
        id = uuid.uuid4()
        username = "verify"
        email = "verify@example.com"
        role = "club_admin"

    async def one_db():
        async with Session() as db:
            yield db

    async def club_dep():
        async with Session() as db:
            return await db.get(Organisation, ORG)

    app = FastAPI()
    app.include_router(sel.router, prefix="/api")
    app.dependency_overrides[get_db] = one_db
    app.dependency_overrides[get_current_club] = club_dep
    app.dependency_overrides[get_current_user] = lambda: Me()
    for r in sel.router.routes:                    # every capability gate the router declares
        for d in r.dependant.dependencies:
            if getattr(d.call, "required_caps", None):
                app.dependency_overrides[d.call] = lambda: Me()
    await uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=int(port), log_level="warning")).serve()


async def main():
    mode = sys.argv[1]
    await schema()
    await seed()
    if mode == "serve":
        return await serve(sys.argv[2])
    async with Session() as db:
        club = await db.get(Organisation, ORG)
        ids = fx_ids()

        if mode == "dump":
            golden = {"plain": await singles(db, club, False), "trim": await singles(db, club, True)}
            Path(sys.argv[2]).write_text(json.dumps(golden))
            print(f"recorded {len(ids)} fixtures x 2 ({sum(len(v) for v in golden['plain'].values())} bytes whole)")
            return

        golden = json.loads(Path(sys.argv[2]).read_text())
        out_dir = Path(sys.argv[sys.argv.index("--out") + 1]) if "--out" in sys.argv else None

        print("\n# the refactor: GET /selection/{id} is what the previous commit returned")
        now_plain, now_trim = await singles(db, club, False), await singles(db, club, True)
        for key in ids:
            check(f"{key}: whole pool, byte for byte", now_plain[key] == golden["plain"][key])
            check(f"{key}: trimmed pool, byte for byte", now_trim[key] == golden["trim"][key])

        print("\n# the data really exercises the paths where teams differ")
        one = json.loads(now_plain["a1"])
        two = json.loads(now_plain["a4"])
        check("fees: 'who owes' is answered from BetterFees", one["flags"]["financial"], "fees")
        check("fees: someone owes", any(p["is_financial"] is False for p in one["pool"]))
        check("rules: the club's rules apply", one["rules"]["active"])
        check("rules: a player carries a rule flag", any(p["rule_flags"] for p in one["pool"]))
        check("nets: someone trained recently", any(p["trained_recently"] for p in one["pool"]))
        check("a two-day game carries each weekend's answer", any(p["availability_days"] for p in two["pool"]))
        check("a player is in two XIs the same day (clash)", any(p["clash"] for p in json.loads(now_plain["a3"])["pool"]))
        check("a player is in another side's draft", any(p["in_draft_of"] for p in one["pool"]))
        check("the locked side says so", json.loads(now_plain["aw"])["fixture"]["locked"])
        check("juniors are in the pool", any(p["is_junior"] for p in one["pool"]))
        t1 = json.loads(now_trim["a1"])
        check("the trimmed pool leaves someone out", t1["pool_trimmed"]["count"] > 0 and len(t1["pool"]) < len(one["pool"]))
        check("an old player in an XI is kept when trimmed", any(p["id"] == str(U("player", "o2")) for p in t1["pool"]))
        check("two sides differ for the same player (tier)", len({next(p["tier"] for p in json.loads(now_plain[k])["pool"] if p["id"] == str(U("player", "r12"))) for k in ("a1", "a2", "a3")}) > 1)

        print("\n# the board, put back together, is those answers")
        try:
            from app.routers.selection import get_board
        except ImportError:
            get_board = None
        check("the board route exists (control: fails on the previous commit)", get_board is not None)
        if get_board is None:
            print(f"\n{PASS} passed, {FAIL} failed")
            sys.exit(1)

        async def board(keys, trim):
            return jsonable_encoder(await get_board(",".join(ids[k] for k in keys), db, club, trim_old=trim))

        groups = {
            "this Saturday (6 teams)": ["a1", "a2", "a3", "a4", "aw", "ay"],
            "next Saturday (2 teams)": ["b1", "b2"],
            "the two-day game's second weekend with next Saturday": ["a4", "b1", "b2"],
            "one team": ["a2"],
            "teams in another order": ["ay", "a3", "a1", "b2"],
            "every team": list(ids),
        }
        sizes = {}
        for trim, label in ((False, "whole"), (True, "trimmed")):
            for name, keys in groups.items():
                b = await board(keys, trim)
                got = rebuild(b)
                want = now_trim if trim else now_plain
                check(f"{label}, {name}: each team is byte for byte its own answer",
                      [got[ids[k]] for k in keys] == [want[k] for k in keys])
                check(f"{label}, {name}: teams come back in the order asked", [f["fixture"]["id"] for f in b["fixtures"]] == [ids[k] for k in keys])
            b = await board(groups["this Saturday (6 teams)"], trim)
            sizes[label] = (len(json.dumps(b)), sum(len(now_trim[k] if trim else now_plain[k]) for k in groups["this Saturday (6 teams)"]))
        for label, (board_b, sep_b) in sizes.items():
            print(f"  {label}: board {board_b} bytes vs {sep_b} bytes as separate answers")
            check(f"{label}: the board is smaller than the separate answers", board_b < sep_b)
        b = await board(groups["this Saturday (6 teams)"], False)
        check("most players differ in only a few keys between teams",
              max(len(d) for f in b["fixtures"] for d in f["pool_diff"].values()) < 25)
        check("a bad id is refused", await _refused(get_board, db, club, "not-a-uuid"))
        check("another club's fixture is refused", await _refused(get_board, db, club, str(uuid.uuid4())))

        if out_dir:
            out_dir.mkdir(parents=True, exist_ok=True)
            from app.routers.selection import selection_overview
            (out_dir / "overview.json").write_text(json.dumps(jsonable_encoder(await selection_overview(db, club, hide_juniors=False))))
            (out_dir / "singles_full.json").write_text(json.dumps({ids[k]: json.loads(v) for k, v in now_plain.items()}))
            (out_dir / "singles_trim.json").write_text(json.dumps({ids[k]: json.loads(v) for k, v in now_trim.items()}))
            (out_dir / "board_full.json").write_text(json.dumps(await board(list(ids), False)))
            (out_dir / "board_trim.json").write_text(json.dumps(await board(list(ids), True)))
            (out_dir / "fixtures.json").write_text(json.dumps(ids))
            print("  wrote the real responses to", out_dir)

    print(f"\n{PASS} passed, {FAIL} failed")
    for f in FAILURES:
        print("  FAIL:", f)
    sys.exit(1 if FAIL else 0)


async def _refused(fn, db, club, ids):
    from fastapi import HTTPException
    try:
        await fn(ids, db, club)
    except HTTPException as e:
        return e.status_code in (400, 404)
    return False


asyncio.run(main())
