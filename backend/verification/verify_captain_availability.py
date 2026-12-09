"""Verification: the captain marks next week's availability after the game, against a real Postgres.

Asked for: when the team sits around after the match (a beer, the fines, whatever) the captain can
mark who is in for next week for the side that just played, so there is less paper.

Drives the SHIPPED route bodies (`routers/public_captain_availability.get_captain_sheet` and
`set_teammate`) and the shipped service (`services/captain_availability`), never a re-implementation.

Covers: who counts as the captain (confirmed side, scorecard, hand-entered game; a game outside the
window or not yet started does not), the PIN gate, the squad and date scope, MAYBE off, the audit
row naming the captain, the stamp on the answer, and that only a name, an id and an answer leave the
server about a teammate.

CONTROL MODE (`--control`): the write path stops re-deriving captaincy (it trusts the squad it is
handed). The non-captain write checks must then FAIL, reporting the behaviour (rule 21), not crash.

Run:  DATABASE_URL=postgresql+asyncpg://... python verification/verify_captain_availability.py [--control]
Needs its own database: suites share one and their stub tables collide (rule 24).
"""
from __future__ import annotations

import asyncio
import importlib
import os
import sys
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("SECRET_KEY", "verify-secret-key-for-tests-only")

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import verify_selection_same_day as base
from app.models.db import (
    Fixture, FixtureLineup, Game, GameAppearance, Grade, ManualGame, Organisation, Player, Season, Team,
)

CONTROL = "--control" in sys.argv
engine = create_async_engine(os.environ["DATABASE_URL"], echo=False)
Session = async_sessionmaker(engine, expire_on_commit=False)
check = base.check


def guarded(name):
    try:
        return importlib.import_module(name)
    except ImportError:
        return None


async def main():
    await base.build_schema()
    async with engine.begin() as conn:
        for mod in ("selection_lock_ddl", "team_sides_ddl", "fixture_side_ddl", "fixture_pin_ddl", "audit_ddl",
                    "availability_maybe_ddl", "manual_game_roles_ddl", "fines_ddl", "availability_window_ddl"):
            m = guarded(f"app.services.{mod}")
            for stmt in (m.STATEMENTS if m else []):
                await conn.execute(text(stmt))
    cap = guarded("app.services.captain_availability")
    rt = guarded("app.routers.public_captain_availability")
    if cap is None or rt is None:
        print("\n# CONTROL: the captain sheet does not exist in this commit")
        check("app.services.captain_availability exists", cap is not None)
        check("app.routers.public_captain_availability exists", rt is not None)
        print(f"\n{base.PASS} passed, {base.FAIL} failed")
        await engine.dispose()
        sys.exit(1)

    import app.routers.public_availability as pa
    from jose import jwt as jose_jwt
    from starlette.requests import Request
    from app.config.settings import settings


    today = date.today()
    org, other_org, season, grade = (uuid.uuid4() for _ in range(4))
    T1, T2 = uuid.uuid4(), uuid.uuid4()
    ids = {n: uuid.uuid4() for n in ("sam", "ann", "carl", "idle", "bob", "dan", "eve", "fay", "stranger")}
    names = {"sam": "Sam Sledge", "ann": "Ann Anchor", "carl": "Carl Cover", "idle": "Ian Idle", "bob": "Bob Rival",
             "dan": "Dan Old", "eve": "Eve Today", "fay": "Fay Scorecard"}
    token = "tok-" + uuid.uuid4().hex
    fx = {k: uuid.uuid4() for k in ("played", "n1", "n2", "n3", "n_t2", "old", "today_up", "today_live", "scored")}
    d_n1, d_n2, d_n3, d_t2 = (today + timedelta(days=n) for n in (6, 13, 20, 8))

    async with Session() as db:
        db.add(Organisation(id=org, name="Captain CC", slug=f"cap-{org.hex[:8]}", module_overrides=["select"],
                            availability_link_token=token, availability_self_service_enabled=True,
                            availability_require_pin=True))
        db.add(Organisation(id=other_org, name="Elsewhere CC", slug=f"els-{other_org.hex[:8]}", module_overrides=["select"]))
        db.add(Season(id=season, organisation_id=org, name="Summer 26/27", year=2026))
        await db.flush()
        db.add(Grade(id=grade, season_id=season, name="1st Grade", grassroots_id=str(grade)))
        await db.flush()
        db.add(Team(id=T1, organisation_id=org, name="1st XI", sequence=1, grade_id=grade))
        db.add(Team(id=T2, organisation_id=org, name="2nd XI", sequence=2))
        await db.flush()
        for i, (k, nm) in enumerate(names.items()):
            db.add(Player(id=ids[k], organisation_id=org, name=nm, gender="male", is_player=True,
                          status="inactive" if k == "idle" else "active", phone=f"0400000{i}{i}{i}{i}"[:10]))
        db.add(Player(id=ids["stranger"], organisation_id=other_org, name="Sid Elsewhere", gender="male", is_player=True, status="active"))
        await db.flush()
        for k in ("sam", "ann", "carl", "idle", "dan", "eve", "fay"):
            await db.execute(text("INSERT INTO team_members (team_id, player_id, organisation_id) VALUES (:t, :p, :o)"),
                             {"t": T1, "p": ids[k], "o": org})
        await db.execute(text("INSERT INTO team_members (team_id, player_id, organisation_id) VALUES (:t, :p, :o)"),
                         {"t": T2, "p": ids["bob"], "o": org})

        def fixture(key, team, on, status="UPCOMING", **kw):
            db.add(Fixture(id=fx[key], organisation_id=org, grade_id=grade if team == T1 else None, team_id=team,
                           source="manual", label=key, played_on=on, status=status, home_away="HOME",
                           opponent_name=f"Opp {key}", **kw))

        fixture("played", T1, today - timedelta(days=1), "FINAL")
        fixture("n1", T1, d_n1)
        fixture("n2", T1, d_n2)
        fixture("n3", T1, d_n3)
        fixture("n_t2", T2, d_t2)
        fixture("old", T1, today - timedelta(days=5), "FINAL")
        await db.flush()
        # Sam captained the side that played yesterday; Dan captained a game five days ago (out of the window);
        # Eve is named captain for a game today that has not started.
        db.add(FixtureLineup(fixture_id=fx["played"], player_id=ids["sam"], organisation_id=org, is_captain=True))
        db.add(FixtureLineup(fixture_id=fx["played"], player_id=ids["ann"], organisation_id=org))
        db.add(FixtureLineup(fixture_id=fx["old"], player_id=ids["dan"], organisation_id=org, is_captain=True))
        await db.commit()

    if CONTROL:
        from app.services import squad_sides

        async def _trusting(db, club, player, today_, now_local):
            # No re-check: hands back the squad of the side that played, captain or not.
            sides = await squad_sides.load(db, club.id)
            sq = sides.squads[str(T1)]
            return {"id": sq.id, "name": sq.short_name or sq.name, "played_on": today_ - timedelta(days=1),
                    "grade_ids": sides.grade_ids(sq.id)}
        rt.captain_or_403 = _trusting
        print("# CONTROL RUN: the captaincy re-check on the write path is switched off")

    class _Pid:  # a request with the PIN cookie of one player
        pass

    def req_for(pid, club=org):
        c = jose_jwt.encode({"club": str(club), "pid": str(pid), "typ": "avail",
                             "exp": datetime.now(timezone.utc) + timedelta(days=1)},
                            settings.secret_key, algorithm=settings.algorithm)
        return Request({"type": "http", "headers": [(b"cookie", f"{pa.COOKIE_NAME}={c}".encode())]})

    async def sheet(pid):
        async with Session() as db:
            try:
                return (await rt.get_captain_sheet(token, req_for(pid), None, db))["captain"], None
            except HTTPException as e:
                return None, e

    async def mark(captain, target, on, status, **kw):
        async with Session() as db:
            try:
                return await rt.set_teammate(token, rt.CaptainSet(date=on, player_id=str(target), status=status, **kw),
                                             req_for(captain), db), None
            except HTTPException as e:
                return None, e

    async def sql(q, **p):
        async with Session() as db:
            return (await db.execute(text(q), p)).fetchall()

    async def setorg(**cols):
        async with Session() as db:
            o = await db.get(Organisation, org)
            for k, v in cols.items():
                setattr(o, k, v)
            await db.commit()

    print("\n# A. The captain of the side that played yesterday sees the sheet")
    s, _ = await sheet(ids["sam"])
    check("the sheet is there", s is not None)
    s = s or {}
    check("it names the squad and the day just played", (s.get("squad", {}).get("name"), s.get("played_on")),
          ("1st XI", (today - timedelta(days=1)).isoformat()))
    check("two next dates only, this squad's own, in order (the third and the other squad's are left out)",
          [d["date"] for d in s.get("dates", [])], [d_n1.isoformat(), d_n2.isoformat()])
    check("the date label and opponent are carried", (s["dates"][0]["opponent"], bool(s["dates"][0]["label"])) if s.get("dates") else None,
          ("Opp n1", True))
    shown = sorted(p["name"] for p in s.get("players", []))
    check("the squad's active players, the captain included, nobody inactive or from another squad or club",
          shown, sorted(["Sam Sledge", "Ann Anchor", "Carl Cover", "Dan Old", "Eve Today", "Fay Scorecard"]))
    check("only a name, an id and the answers leave the server about a teammate",
          sorted({k for p in s.get("players", []) for k in p}), ["answers", "name", "player_id"])
    check("Maybe is offered while the club allows it", s.get("allow_maybe"), True)

    print("\n# B. Anyone else gets nothing, and cannot write")
    s_ann, _ = await sheet(ids["ann"])
    check("a player who did not captain gets no sheet", s_ann, None)
    _, err = await mark(ids["ann"], ids["carl"], d_n1, "AVAILABLE")
    check("a non-captain write is refused 403", err.status_code if err else None, 403)
    check("...and left no row", len(await sql("SELECT 1 FROM player_availability WHERE player_id = :p AND avail_date = :d",
                                              p=ids["carl"], d=d_n1)), 0)
    s_bob, _ = await sheet(ids["bob"])
    check("the other squad's player gets no sheet", s_bob, None)

    print("\n# C. What counts as 'just played'")
    s_dan, _ = await sheet(ids["dan"])
    check("a captain from five days ago is out of the window", s_dan, None)
    async with Session() as db:
        for key, status in (("today_up", "UPCOMING"), ("today_live", "IN_PROGRESS")):
            db.add(Fixture(id=fx[key], organisation_id=org, grade_id=grade, team_id=T1, source="manual", label=key,
                           played_on=today, status=status, home_away="HOME", opponent_name=f"Opp {key}"))
        await db.flush()
        db.add(FixtureLineup(fixture_id=fx["today_up"], player_id=ids["eve"], organisation_id=org, is_captain=True))
        await db.commit()
    s_eve, _ = await sheet(ids["eve"])
    check("a game today that has not started does not make a captain", s_eve, None)
    async with Session() as db:
        await db.execute(text("UPDATE fixture_lineups SET is_captain = false WHERE fixture_id = :f"), {"f": fx["today_up"]})
        db.add(FixtureLineup(fixture_id=fx["today_live"], player_id=ids["eve"], organisation_id=org, is_captain=True))
        await db.commit()
    s_eve, _ = await sheet(ids["eve"])
    check("a game under way today does", (s_eve or {}).get("squad", {}).get("name"), "1st XI")
    check("...and its next dates start after today", [d["date"] for d in (s_eve or {}).get("dates", [])][:1], [d_n1.isoformat()])
    async with Session() as db:
        db.add(Game(id=fx["scored"], grade_id=grade, played_at=today - timedelta(days=1), home_team="Captain CC", away_team="Opp"))
        await db.flush()
        db.add(GameAppearance(game_id=fx["scored"], player_id=ids["fay"], is_captain=True))
        db.add(Fixture(id=fx["scored"], organisation_id=org, grade_id=grade, team_id=T1, source="playhq", label="scored",
                       played_on=today - timedelta(days=1), status="FINAL", home_away="HOME", opponent_name="Opp"))
        await db.commit()
    s_fay, _ = await sheet(ids["fay"])
    check("the scorecard's captain counts too", (s_fay or {}).get("squad", {}).get("name"), "1st XI")
    async with Session() as db:
        mg = ManualGame(id=uuid.uuid4(), organisation_id=org, season_id=season, grade_id=grade, played_at=today - timedelta(days=1),
                        home_team="Captain CC", away_team="Opp")
        db.add(mg)
        await db.flush()
        await db.execute(text("INSERT INTO manual_game_roles (manual_game_id, player_id, is_captain) VALUES (:g, :p, true)"),
                         {"g": mg.id, "p": ids["carl"]})
        await db.commit()
    s_carl, _ = await sheet(ids["carl"])
    check("so does the captain of a hand-entered game in the squad's grade", (s_carl or {}).get("squad", {}).get("name"), "1st XI")

    async with Session() as db:   # the two games today were only for section C
        await db.execute(text("DELETE FROM fixtures WHERE id IN (:a, :b)"), {"a": fx["today_up"], "b": fx["today_live"]})
        await db.commit()

    print("\n# D. Marking a teammate")
    res, err = await mark(ids["sam"], ids["carl"], d_n1, "AVAILABLE")
    check("the captain's write is accepted", (err, (res or {}).get("status")), (None, "ok"))
    row = (await sql("SELECT status, source, recorded_by FROM player_availability WHERE player_id = :p AND avail_date = :d",
                     p=ids["carl"], d=d_n1))
    check("it is stamped as the captain's, with no user", [tuple(r) for r in row], [("AVAILABLE", "captain", None)])
    s, _ = await sheet(ids["sam"])
    carl = next(p for p in s["players"] if p["name"] == "Carl Cover")
    check("the sheet reads it back with who set it", carl["answers"].get(d_n1.isoformat()), {"status": "AVAILABLE", "source": "captain"})
    audit = [r[0] for r in await sql("SELECT summary FROM audit_events WHERE area = 'availability' AND player_id = :p", p=ids["carl"])]
    check("the audit trail names the player, the date and the captain",
          any("Carl Cover marked Available" in a and a.endswith("by captain Sam Sledge") for a in audit), True)
    a_row = (await sql("SELECT user_id, via, user_name FROM audit_events WHERE player_id = :p AND area = 'availability'", p=ids["carl"]))[0]
    check("...as the captain's own link, not a user", tuple(a_row), (None, "captain", "Sam Sledge"))

    # A player's own earlier answer is replaced and the trail says what it was.
    async with Session() as db:
        await db.execute(text("INSERT INTO player_availability (organisation_id, player_id, avail_date, status, source) "
                              "VALUES (:o, :p, :d, 'UNAVAILABLE', 'self')"), {"o": org, "p": ids["ann"], "d": d_n2})
        await db.commit()
    _, err = await mark(ids["sam"], ids["ann"], d_n2, "MAYBE")
    check("the captain can change a player's own answer", err, None)
    check("...and it now reads as the captain's",
          [tuple(r) for r in await sql("SELECT status, source FROM player_availability WHERE player_id = :p AND avail_date = :d", p=ids["ann"], d=d_n2)],
          [("MAYBE", "captain")])
    audit = [r[0] for r in await sql("SELECT summary FROM audit_events WHERE area = 'availability' AND player_id = :p", p=ids["ann"])]
    check("...with the old answer in the trail", any("(was Unavailable)" in a and "by captain Sam Sledge" in a for a in audit), True)
    _, err = await mark(ids["sam"], ids["ann"], d_n2, "NO_RESPONSE")
    check("a mis-tap can be taken back (No response)",
          (err, [r[0] for r in await sql("SELECT status FROM player_availability WHERE player_id = :p AND avail_date = :d", p=ids["ann"], d=d_n2)]),
          (None, ["NO_RESPONSE"]))
    res, err = await mark(ids["sam"], ids["sam"], d_n1, "UNAVAILABLE")
    check("the captain can mark themselves", err, None)

    print("\n# E. Scope: squad, date, status")
    _, err = await mark(ids["sam"], ids["bob"], d_n1, "AVAILABLE")
    check("a player in another squad is a 404", err.status_code if err else None, 404)
    _, err = await mark(ids["sam"], ids["stranger"], d_n1, "AVAILABLE")
    check("a player from another club is a 404", err.status_code if err else None, 404)
    _, err = await mark(ids["sam"], ids["idle"], d_n1, "AVAILABLE")
    check("an inactive player is not on the sheet, so a 404", err.status_code if err else None, 404)
    _, err = await mark(ids["sam"], uuid.uuid4(), d_n1, "AVAILABLE")
    check("an unknown player is a 404", err.status_code if err else None, 404)
    async with Session() as db:
        try:
            await rt.set_teammate(token, rt.CaptainSet(date=d_n1, player_id="not-a-uuid", status="AVAILABLE"), req_for(ids["sam"]), db)
            code = None
        except HTTPException as e:
            code = e.status_code
    check("a junk player id is a 400", code, 400)
    for label, d in (("the third game", d_n3), ("the other squad's game", d_t2), ("the day just played", today - timedelta(days=1)),
                     ("a day with no game", today + timedelta(days=2))):
        _, err = await mark(ids["sam"], ids["carl"], d, "AVAILABLE")
        check(f"{label} is not one of the next dates (400)", err.status_code if err else None, 400)
    _, err = await mark(ids["sam"], ids["carl"], d_n1, "PROBABLY")
    check("an invalid status is a 400", err.status_code if err else None, 400)
    check("none of the refused writes left a row",
          len(await sql("SELECT 1 FROM player_availability WHERE player_id IN (:a, :b, :c)", a=ids["bob"], b=ids["stranger"], c=ids["idle"])), 0)

    print("\n# F. Maybe switched off")
    await setorg(availability_allow_maybe=False)
    _, err = await mark(ids["sam"], ids["carl"], d_n2, "MAYBE")
    check("Maybe is refused with the club's sentence", (err.status_code, err.detail) if err else None,
          (400, "Maybe is switched off for this club. Record Available or Unavailable."))
    s, _ = await sheet(ids["sam"])
    check("the sheet stops offering it", (s or {}).get("allow_maybe"), False)
    await setorg(availability_allow_maybe=True)

    print("\n# G. The PIN gate (fail closed)")
    await setorg(availability_require_pin=False)
    s_off, _ = await sheet(ids["sam"])
    check("with the PIN off the captain is offered nothing", s_off, None)
    _, err = await mark(ids["sam"], ids["carl"], d_n2, "AVAILABLE")
    check("...and cannot write (403)", err.status_code if err else None, 403)
    await setorg(availability_require_pin=True)
    s_on, _ = await sheet(ids["sam"])
    check("with the PIN back on the sheet returns", s_on is not None)

    print("\n# H. A switched-off link offers nothing")
    await setorg(availability_self_service_enabled=False)
    _, err = await sheet(ids["sam"])
    check("the availability link off is a 404", err.status_code if err else None, 404)
    await setorg(availability_self_service_enabled=True)

    print(f"\n{base.PASS} passed, {base.FAIL} failed" + ("  (CONTROL RUN: failures are the point)" if CONTROL else ""))
    for f in base.FAILURES:
        print("  FAIL:", f)
    await engine.dispose()
    sys.exit(1 if base.FAIL else 0)


asyncio.run(main())
