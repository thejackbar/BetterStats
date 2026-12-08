"""Verification for the Selection Whiteboard's trimmed pool, against a real Postgres.

The Whiteboard asks `GET /selection/{id}?trim_old=true`, so the server leaves out the
players the club's "Played within" window would hide anyway (on a club with a long
history that is most of the pool). This exercises the SHIPPED route body, and proves the
screen would show the same thing either way:

  * with the parameter off (BetterIQ, the Selection board, everything else) the answer is
    the whole pool, as before, with no `pool_trimmed` key
  * the list the BROWSER would build (the window as ui.jsx `playedWithinYears` applies it)
    is the same set of players whole or trimmed, for windows of 1, 2, 3 and 10 years,
    each player's record is identical in both, and the order is kept
  * nobody a side needs is trimmed whatever their last game: the XI, the draft (slots,
    captain, keeper, call-ups), and anyone in another side's XI or draft that day
  * "any time" (0) and "this season" (-1) trim nothing
  * the gender, squad and juniors controls read the same from the trimmed pool plus
    `pool_trimmed` as from the whole pool
  * a search (no parameter) still finds a player the window hides

Control run: against the previous commit the route takes no `trim_old`, so the check that
the trimmed pool is smaller must FAIL there (presence-safe: it is reported, not a crash).

Run:  DATABASE_URL=postgresql+asyncpg://... python verification/verify_whiteboard_pool_trim.py
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import uuid
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("SECRET_KEY", "verify-secret-key-for-tests-only")

from fastapi.encoders import jsonable_encoder
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from _view_ddl import view_statements
from app.models.db import (
    Base, Organisation, Player, Team, TeamMember, Grade, Season, Game, GameAppearance, Fixture, FixtureLineup,
)
from app.services.selection_rule_ddl import SELECTION_RULE_STATEMENTS

MAIN = Path(__file__).resolve().parent.parent / "app/main.py"
DB = os.environ["DATABASE_URL"]
engine = create_async_engine(DB, echo=False)
Session = async_sessionmaker(engine, expire_on_commit=False)

PASS = FAIL = 0
FAILURES: list[str] = []


def check(label, got, want=True):
    global PASS, FAIL
    if got == want:
        PASS += 1
        print(f"  ok   {label}")
    else:
        FAIL += 1
        FAILURES.append(f"{label}: got {got!r}, want {want!r}")
        print(f"  FAIL {label}: got {got!r}, want {want!r}")


def _create_stmt(table):
    m = re.search(r"(CREATE TABLE IF NOT EXISTS " + table + r" \([\s\S]*?\n\s*\))", MAIN.read_text())
    return m.group(1) if m else None


async def schema():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await conn.execute(text("ALTER TABLE games ADD COLUMN IF NOT EXISTS innings_totals JSONB"))
        # Production has it as jsonb (the ORM says json); only convert when it is not, so a re-run is safe.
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


# ── what the browser does with the pool ──────────────────────────────────────
def js_edge(years: int, today: date) -> date:
    """`cutoff.setFullYear(cutoff.getFullYear() - years)`: 29 Feb rolls to 1 March."""
    try:
        return today.replace(year=today.year - years)
    except ValueError:
        return date(today.year - years, 3, 1)


def recency_of(p):
    last = p.get("last_played")
    if not last:
        return None
    back = p.get("dormancy_cleared_on")
    return back if back and back > last else last


def browser_visible(p, years: int, today: date) -> bool:
    """ui.jsx playedWithinYears(recencyOf(p), years) for a plain 'within N years' window. The
    browser compares local midnight of the day against the cutoff WITH today's time of day, so
    a last game exactly N years ago is already out: visible means strictly after the edge."""
    if not years or years < 1:
        return True
    rec = recency_of(p)
    if not rec:
        return True
    return date.fromisoformat(rec) > js_edge(years, today)


def facets(pool, omitted=None):
    """The three controls that read the pool as a whole (showGender, the squad list, the juniors count):
    over everyone who is not marked inactive."""
    live = [p for p in pool if not p.get("is_inactive")]
    genders = {(p.get("gender") or "").lower() for p in live if p.get("gender")}
    squads = {s for p in live for s in (p.get("squads") or [])}
    juniors = {p["id"] for p in live if p.get("is_junior")}
    if omitted:
        genders |= {g.lower() for g in omitted.get("genders", [])}
        squads |= set(omitted.get("squads", []))
        juniors |= set(omitted.get("junior_ids", []))
    return genders, squads, juniors


async def call(db, club, fid, trim):
    """The shipped route body. Presence-safe: a commit before `trim_old` existed takes no such argument."""
    from app.routers.selection import get_selection
    try:
        return await get_selection(fid, db, club, trim_old=trim) if trim else await get_selection(fid, db, club)
    except TypeError:
        return await get_selection(fid, db, club)


async def main():
    await schema()
    today = date.today()
    org_id = uuid.uuid4()
    season_id = uuid.uuid4()
    G = {n: uuid.uuid4() for n in ("1st XI", "2nd XI", "3rd XI", "Old Boys", "Year 4")}
    T = {n: uuid.uuid4() for n in G}
    FX = {n: uuid.uuid4() for n in ("1st XI", "2nd XI", "3rd XI")}
    sat = today + timedelta(days=(5 - today.weekday()) % 7 or 7)

    edge3 = js_edge(3, today)
    P: dict[str, uuid.UUID] = {}
    last: dict[str, date | None] = {}
    meta: dict[str, dict] = {}

    def player(key, last_played, *, gender="male", squads=(), status="active", cleared=None):
        P[key] = uuid.uuid4()
        last[key] = last_played
        meta[key] = {"gender": gender, "squads": squads, "status": status, "cleared": cleared}

    for i in range(10):
        player(f"recent{i}", today - timedelta(days=10 + i), squads=("1st XI",) if i < 5 else ("2nd XI",),
               gender="female" if i == 9 else "male")
    player("mid", today - timedelta(days=int(365 * 2)), squads=("3rd XI",))
    player("never", None, squads=("3rd XI",))
    # The edge of a 3 year window and the days either side of it.
    player("edge_out", edge3, squads=("3rd XI",))                              # the browser hides them, the server keeps them (margin)
    player("edge_in", edge3 + timedelta(days=1), squads=("3rd XI",))           # visible
    player("edge_far", edge3 - timedelta(days=30), squads=("3rd XI",))         # hidden by both
    for i in range(25):
        player(f"old{i}", today - timedelta(days=365 * 5 + i * 30), gender="female" if i % 4 == 0 else "male",
               squads=("Old Boys",) if i % 2 == 0 else ())
    player("old_junior", today - timedelta(days=365 * 6), squads=("Year 4",))   # only squad is junior
    player("old_inactive", today - timedelta(days=365 * 7), status="inactive", gender="female", squads=("Old Boys",))
    player("old_cleared", today - timedelta(days=365 * 8), squads=("Old Boys",),
           cleared=today - timedelta(days=20))                                   # long gone, but the club cleared them lately
    player("old_lineup", today - timedelta(days=365 * 9))                        # in the 1st XI's confirmed XI
    player("old_draft", today - timedelta(days=365 * 9 + 5))                     # in the 2nd XI's draft
    player("old_draft_cap", today - timedelta(days=365 * 9 + 9))                 # the 2nd XI draft's captain
    player("old_callup", today - timedelta(days=365 * 9 + 13))                   # a call-up named in the 2nd XI draft's cascade
    player("old_other_xi", today - timedelta(days=365 * 9 + 17))                 # in the 3rd XI's confirmed XI

    async with Session() as db:
        db.add(Organisation(id=org_id, name="Trim CC", slug=f"trim-{org_id.hex[:8]}",
                            selection_rules_config={"played_years": {"selection": 3, "availability": 0}}))
        db.add(Season(id=season_id, organisation_id=org_id, name="S", year=today.year))
        await db.flush()
        for n, gid in G.items():
            db.add(Grade(id=gid, season_id=season_id, name=n))
        await db.flush()
        for n, tid in T.items():
            seq = {"1st XI": 1, "2nd XI": 2, "3rd XI": 3}.get(n, 0)
            db.add(Team(id=tid, organisation_id=org_id, name=n, sequence=seq, grade_id=G[n]))
        await db.flush()
        for k, pid in P.items():
            m = meta[k]
            db.add(Player(id=pid, organisation_id=org_id, name=k.replace("_", " ").title(), is_player=True,
                          status=m["status"], gender=m["gender"], dormancy_cleared_on=m["cleared"]))
        await db.flush()
        for k, pid in P.items():
            for sq in meta[k]["squads"]:
                db.add(TeamMember(team_id=T[sq], player_id=pid, organisation_id=org_id))
        for k, pid in P.items():
            if last[k] is None:
                continue
            gid = uuid.uuid4()
            db.add(Game(id=gid, grade_id=G["1st XI"], played_at=last[k]))
            await db.flush()
            db.add(GameAppearance(game_id=gid, player_id=pid, team_name="1st XI"))
        for n, fid in FX.items():
            db.add(Fixture(id=fid, organisation_id=org_id, played_on=sat, start_time="12:00", status="UPCOMING",
                           source="manual", team_id=T[n], grade_id=G[n], opponent_name=f"Opp {n}", label=n))
        await db.flush()
        db.add(FixtureLineup(fixture_id=FX["1st XI"], player_id=P["old_lineup"], organisation_id=org_id, batting_order=1))
        db.add(FixtureLineup(fixture_id=FX["3rd XI"], player_id=P["old_other_xi"], organisation_id=org_id, batting_order=1))
        await db.commit()
    draft = {
        "slots": [str(P["old_draft"]), None, str(P["old_draft_cap"])],
        "captain_id": str(P["old_draft_cap"]), "wicket_keeper_id": None,
        "demotions": [{"player_id": str(P["recent0"]), "fixture_id": str(FX["3rd XI"]), "batting_order": 2,
                       "callup_id": str(P["old_callup"])}],
    }
    async with engine.begin() as c:
        await c.execute(text(
            "INSERT INTO selection_drafts (fixture_id, organisation_id, draft, version) "
            "VALUES (:f, :o, CAST(:d AS jsonb), 1)"), {"f": FX["2nd XI"], "o": org_id, "d": json.dumps(draft)})

    async def set_years(db, club, years):
        club.selection_rules_config = {"played_years": {"selection": years, "availability": 0}}
        await db.commit()

    byid = {v: k for k, v in P.items()}
    names = lambda pool: {byid[uuid.UUID(p["id"])] for p in pool}

    async with Session() as db:
        club = await db.get(Organisation, org_id)

        print("\n# the parameter off: the whole pool, as before")
        whole = {n: await call(db, club, str(fid), False) for n, fid in FX.items()}
        check("every player is in the pool", len(whole["1st XI"]["pool"]), len(P))
        check("no pool_trimmed key", "pool_trimmed" in whole["1st XI"], False)
        from app.services.selection_pool import assemble_selection
        direct = await assemble_selection(db, club, await db.get(Fixture, FX["1st XI"]))
        check("BetterIQ's call (assemble_selection) reads the same whole pool",
              json.dumps(jsonable_encoder(direct), sort_keys=True), json.dumps(jsonable_encoder(whole["1st XI"]), sort_keys=True))

        print("\n# window of 3 years: what the browser shows is the same set")
        trimmed = {n: await call(db, club, str(fid), True) for n, fid in FX.items()}
        t1 = trimmed["1st XI"]
        was_trimmed = "pool_trimmed" in t1
        check("the pool is smaller when trimmed (control: fails on the previous commit)",
              was_trimmed and len(t1["pool"]) < len(whole["1st XI"]["pool"]))
        if was_trimmed:
            check("count left out is whole minus trimmed",
                  t1["pool_trimmed"]["count"], len(whole["1st XI"]["pool"]) - len(t1["pool"]))
        for n in FX:
            wp, tp = whole[n]["pool"], trimmed[n]["pool"]
            vis_w = [p["id"] for p in wp if browser_visible(p, 3, today)]
            vis_t = [p["id"] for p in tp if browser_visible(p, 3, today)]
            check(f"{n}: browser list is the same players, same order", vis_t, vis_w)
            wbyid = {p["id"]: p for p in wp}
            check(f"{n}: every kept player's record is untouched", all(wbyid.get(p["id"]) == p for p in tp))
            order_w = [p["id"] for p in wp if p["id"] in {q["id"] for q in tp}]
            check(f"{n}: pool order is kept", [p["id"] for p in tp], order_w)

        print("\n# nobody a side needs is trimmed")
        for who, sides in (
            ("old_lineup", ("1st XI", "2nd XI", "3rd XI")),      # in the 1st XI's XI: its own pool, and a drag to either other side
            ("old_other_xi", ("1st XI", "2nd XI", "3rd XI")),
            ("old_draft", ("1st XI", "2nd XI", "3rd XI")),       # in the 2nd XI's draft
            ("old_draft_cap", ("2nd XI",)),
            ("old_callup", ("2nd XI",)),
        ):
            for n in sides:
                check(f"{who} is in the {n} pool", who in names(trimmed[n]["pool"]))
        check("a long-gone player nobody has picked is left out", "old3" not in names(t1["pool"]))
        check("a player the club cleared as dormant lately stays", "old_cleared" in names(t1["pool"]))
        check("a player with no game on record stays", "never" in names(t1["pool"]))
        check("the edge-of-window player is sent (the browser hides them)", "edge_out" in names(t1["pool"]))
        check("a player a month outside the window is left out", "edge_far" not in names(t1["pool"]))

        print("\n# the controls that read the whole pool read the same")
        for n in FX:
            fw = facets(whole[n]["pool"])
            ft = facets(trimmed[n]["pool"], trimmed[n].get("pool_trimmed"))
            check(f"{n}: gender", ft[0], fw[0])
            check(f"{n}: squad names", ft[1], fw[1])
            check(f"{n}: juniors (the same people)", ft[2], fw[2])
            live_whole = {p["id"] for p in whole[n]["pool"] if not p.get("is_inactive")}
            live_trim = {p["id"] for p in trimmed[n]["pool"] if not p.get("is_inactive")} | set((trimmed[n].get("pool_trimmed") or {}).get("ids", []))
            check(f"{n}: the pool's 'N of M' total (same people)", live_trim, live_whole)

        print("\n# other windows")
        for years in (1, 2, 10):
            await set_years(db, club, years)
            for n, fid in FX.items():
                w = await call(db, club, str(fid), False)
                t = await call(db, club, str(fid), True)
                check(f"{years}y {n}: browser list is the same",
                      [p["id"] for p in t["pool"] if browser_visible(p, years, today)],
                      [p["id"] for p in w["pool"] if browser_visible(p, years, today)])
            t = await call(db, club, str(FX["1st XI"]), True)
            check(f"{years}y: the pool is trimmed", "pool_trimmed" in t and t["pool_trimmed"]["years"] == years)
        for years, label in ((0, "any time"), (-1, "this season")):
            await set_years(db, club, years)
            t = await call(db, club, str(FX["1st XI"]), True)
            w = await call(db, club, str(FX["1st XI"]), False)
            check(f"{label}: nothing trimmed, no pool_trimmed", "pool_trimmed" in t, False)
            check(f"{label}: the whole pool", [p["id"] for p in t["pool"]], [p["id"] for p in w["pool"]])
        await set_years(db, club, 3)

        print("\n# search still finds a hidden player (the board asks again without the parameter)")
        search = await call(db, club, str(FX["1st XI"]), False)
        check("old3 is in the whole pool", "old3" in names(search["pool"]))
        check("so is the inactive one", "old_inactive" in names(search["pool"]))

        print("\n# size on the wire")
        whole_b = len(json.dumps(jsonable_encoder(whole["1st XI"])))
        trim_b = len(json.dumps(jsonable_encoder(t1)))
        print(f"  whole {whole_b} bytes, trimmed {trim_b} bytes, pool {len(whole['1st XI']['pool'])} -> {len(t1['pool'])}")

    print(f"\n{PASS} passed, {FAIL} failed")
    for f in FAILURES:
        print("  FAIL:", f)
    sys.exit(1 if FAIL else 0)


asyncio.run(main())
