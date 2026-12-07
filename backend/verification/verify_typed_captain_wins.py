"""Verification: a captain or ground the club types wins over a wrong scorecard (v9.170.12).

The card can be wrong (it names the wrong captain, or the wrong ground). Checked against a real
Postgres through the shipped route bodies, view and read helpers:

  * `set_game_captain` takes a pick on a game whose card names a different captain of ours (it used
    to refuse with 409), and `v_game_roles` then names the pick, not the card's captain. The card row
    is untouched. Clearing the pick puts the card's captain back.
  * A player who keeps wicket on the card and is picked as captain is ONE row in `v_game_roles`
    (captain and keeper), so StatLab's per-player join does not count them twice.
  * On a shared fixture, our pick replaces only OUR card captain; the other club's card captain stays.
  * A hand-entered game whose roles name a captain takes a new pick, keeping its keeper.
  * BetterIQ's captaincy table and BetterSelect votes' captain flag follow the pick.
  * `fill_venues` with `override` sets a game whose card names a ground; without it (the list's bulk
    fill) such a game is still skipped. `venue_sql` reads the typed ground ahead of the card, and the
    card's ground again once it is cleared.

CONTROL: against the previous commit the pick on a captained game is refused (409), the view keeps
the card's captain, `override` is ignored and the card's ground wins; each is reported, not crashed on.

Run:  DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/bstest \\
      python verification/verify_typed_captain_wins.py
"""
from __future__ import annotations

import asyncio
import sys
import uuid
from datetime import date
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import verify_rate_coverage as base  # noqa: E402
from sqlalchemy import text  # noqa: E402


def check(label, ok, detail=""):
    base.check(label, bool(ok), "" if ok else str(detail)[:400])


ORG, OTHER = uuid.uuid4(), uuid.uuid4()
SEASON, OTHER_SEASON = uuid.uuid4(), uuid.uuid4()
GRADE, OTHER_GRADE = uuid.uuid4(), uuid.uuid4()
LEN, ANNA, KEEP, SAM = uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
US = "Our Club 8th XI"
G_WRONG, G_KEEPER, G_SHARED = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
G_X1, G_X2 = uuid.uuid4(), uuid.uuid4()
M_GAME = uuid.uuid4()


async def seed(s) -> None:
    async def ex(sql, **kw):
        await s.execute(text(sql), kw)

    await ex("INSERT INTO organisations (id, name, slug, is_active) VALUES (:i, 'Our Club', 'our-club', true)", i=ORG)
    await ex("INSERT INTO organisations (id, name, slug, is_active) VALUES (:i, 'Other Club', 'other-club', true)", i=OTHER)
    await ex("INSERT INTO seasons (id, organisation_id, name, year) VALUES (:i, :o, 'Summer 2018/19', 2018)", i=SEASON, o=ORG)
    await ex("INSERT INTO seasons (id, organisation_id, name, year) VALUES (:i, :o, 'Summer 2018/19', 2018)", i=OTHER_SEASON, o=OTHER)
    await ex("INSERT INTO grades (id, season_id, name, category) VALUES (:i, :s, '8th Grade', 'senior')", i=GRADE, s=SEASON)
    await ex("INSERT INTO grades (id, season_id, name, category) VALUES (:i, :s, '8th Grade', 'senior')", i=OTHER_GRADE, s=OTHER_SEASON)
    for pid, org, nm in ((LEN, ORG, "Len Blakey"), (ANNA, ORG, "Anna Allrounder"), (KEEP, ORG, "Kim Keeper"),
                         (SAM, OTHER, "Sam Stranger")):
        await ex("INSERT INTO players (id, organisation_id, name) VALUES (:i, :o, :n)", i=pid, o=org, n=nm)

    async def game(gid, d, grade=GRADE, home=US, away="Rivals 8th XI", venue="Wrong Oval", home_org=None):
        await ex("INSERT INTO games (id, grade_id, played_at, venue, home_team, away_team, winning_team, result, "
                 "match_format, home_org_id) VALUES (:i, :g, :d, :v, :h, :a, :h, 'WIN', 'One Day', :ho)",
                 i=gid, g=grade, d=d, v=venue, h=home, a=away, ho=home_org)

    async def appear(gid, pid, team=US, cap=False, wk=False):
        await ex("INSERT INTO game_appearances (game_id, player_id, team_name, is_captain, is_wicket_keeper) "
                 "VALUES (:g, :p, :t, :c, :w)", g=gid, p=pid, t=team, c=cap, w=wk)

    # The card names Len captain; Anna really led.
    await game(G_WRONG, date(2019, 2, 16))
    await appear(G_WRONG, LEN, cap=True)
    await appear(G_WRONG, ANNA)
    # The card names Len captain and Kim keeper; Kim really led (and kept).
    await game(G_KEEPER, date(2019, 2, 23))
    await appear(G_KEEPER, LEN, cap=True)
    await appear(G_KEEPER, KEEP, wk=True)
    # The other club synced it first; both sides' captains flagged.
    await game(G_SHARED, date(2019, 3, 2), grade=OTHER_GRADE, home_org=ORG, away="Other 8th XI")
    await appear(G_SHARED, LEN, cap=True)
    await appear(G_SHARED, SAM, team="Other 8th XI", cap=True)
    await appear(G_SHARED, KEEP)
    # Two more games Anna led on the card, so BetterIQ's three decided games floor is reachable.
    for gid, d in ((G_X1, date(2019, 1, 5)), (G_X2, date(2019, 1, 12))):
        await game(gid, d)
        await appear(gid, ANNA, cap=True)
    # A hand-entered game: Len captain, Kim keeper.
    await ex("INSERT INTO manual_games (id, organisation_id, season_id, grade_id, played_at, home_team, away_team, "
             "opposition, result) VALUES (:i, :o, :s, :g, '2019-03-09', :us, 'Hand XI', 'Hand XI', 'WIN')",
             i=M_GAME, o=ORG, s=SEASON, g=GRADE, us=US)
    await ex("INSERT INTO manual_batting_innings (manual_game_id, player_id, innings_number, runs, not_out) "
             "VALUES (:m, :p, 1, 20, false), (:m, :a, 1, 30, false)", m=M_GAME, p=LEN, a=ANNA)
    await ex("INSERT INTO manual_game_roles (manual_game_id, player_id, is_captain, is_wicket_keeper) "
             "VALUES (:m, :l, true, false), (:m, :k, false, true)", m=M_GAME, l=LEN, k=KEEP)
    await s.commit()


async def roles(s, gid) -> list[tuple]:
    return sorted((str(p), bool(c), bool(w)) for p, c, w in (await s.execute(text(
        "SELECT player_id, is_captain, is_wicket_keeper FROM v_game_roles WHERE game_id = :g"), {"g": gid})).all())


def caps(rows) -> set:
    return {p for p, c, _ in rows if c}


async def main() -> None:
    await base.build_schema()
    async with base.engine.begin() as conn:
        from app.services.manual_game_roles_ddl import VIEW_STATEMENTS
        for st in VIEW_STATEMENTS:
            await conn.execute(text(st))
        await conn.execute(text("""
            CREATE TABLE IF NOT EXISTS audit_logs (
                id SERIAL PRIMARY KEY, created_at TIMESTAMPTZ DEFAULT NOW(), org_id UUID NOT NULL,
                user_id UUID, action TEXT NOT NULL, target_type TEXT, target_id TEXT,
                details JSONB DEFAULT '{}')"""))
    from fastapi import HTTPException
    from app.routers import admin

    club = SimpleNamespace(id=ORG)
    user = SimpleNamespace(id=uuid.uuid4())

    async with base.Session() as s:
        await seed(s)

        async def pick(gid, pid):
            try:
                return await admin.set_game_captain(admin.SetCaptainRequest(game_id=str(gid), player_id=str(pid)),
                                                    db=s, current_user=user, club=club)
            except HTTPException as e:
                return e
            except Exception as e:  # noqa: BLE001
                await s.rollback()
                return f"{type(e).__name__}: {e}"

        print("\n— a card that names the wrong captain —")
        check("control: the view names the card's captain, Len", caps(await roles(s, G_WRONG)) == {str(LEN)})
        r = await pick(G_WRONG, ANNA)
        check("picking Anna on a game whose card names Len is saved, not refused", isinstance(r, dict) and r.get("status") == "saved", r)
        check("the view now names Anna, not Len", caps(await roles(s, G_WRONG)) == {str(ANNA)}, await roles(s, G_WRONG))
        card = (await s.execute(text("SELECT is_captain FROM game_appearances WHERE game_id = :g AND player_id = :p"),
                                {"g": G_WRONG, "p": LEN})).scalar()
        check("the card row is untouched (Len still flagged on it)", card is True, card)
        audit = (await s.execute(text("SELECT details->>'card_captain' FROM audit_logs WHERE action = 'set_game_captain' "
                                      "AND target_id = :g ORDER BY id DESC LIMIT 1"), {"g": str(G_WRONG)})).scalar()
        check("the audit entry names the card captain it replaced", audit == "Len Blakey", audit)

        print("\n— a keeper picked as captain —")
        r = await pick(G_KEEPER, KEEP)
        rows = await roles(s, G_KEEPER)
        check("Kim is one row, captain and keeper; Len is no longer captain",
              isinstance(r, dict) and rows == [(str(KEEP), True, True)], rows)

        print("\n— a shared fixture —")
        r = await pick(G_SHARED, KEEP)
        check("our pick replaces our card captain only: Kim and the other club's Sam",
              isinstance(r, dict) and caps(await roles(s, G_SHARED)) == {str(KEEP), str(SAM)}, (r, await roles(s, G_SHARED)))

        print("\n— a hand-entered game —")
        r = await pick(M_GAME, ANNA)
        mr = (await s.execute(text("SELECT player_id, is_captain, is_wicket_keeper FROM manual_game_roles "
                                   "WHERE manual_game_id = :m"), {"m": M_GAME})).all()
        check("a hand-entered game naming Len takes Anna, keeper kept",
              isinstance(r, dict) and {(a, b, c) for a, b, c in mr} == {(ANNA, True, False), (KEEP, False, True)}, (r, mr))

        print("\n— captain figures follow the pick —")
        from app.services import iq_team
        try:
            cap = await iq_team._captaincy(s, str(ORG), None)
            led = {c.get("player_id"): int(c["led"]) for c in cap}
            check("BetterIQ: Anna led 4 (two on the card, the corrected one, the hand-entered one)", led.get(str(ANNA)) == 4, led)
            check("BetterIQ: Len drops off (every game he was flagged in now has another captain)", str(LEN) not in led, led)
        except Exception as e:  # noqa: BLE001
            check("BetterIQ captaincy runs", False, f"{type(e).__name__}: {e}")
            await s.rollback()
        from app.services import votes
        el = {p["id"]: p["is_captain"] for p in await votes.eligible_players(s, ORG, G_WRONG)}
        check("votes: Anna is the captain for captain-only voting, Len is not",
              el.get(str(ANNA)) is True and el.get(str(LEN)) is False, el)

        print("\n— clearing puts the card back —")
        try:
            await admin.clear_game_captain(admin.ClearCaptainRequest(game_id=str(G_WRONG)), db=s, current_user=user, club=club)
        except HTTPException as e:
            check("Clear runs", False, e.detail)
        check("after Clear, the view names the card's captain again", caps(await roles(s, G_WRONG)) == {str(LEN)}, await roles(s, G_WRONG))

        print("\n— a card that names the wrong ground —")
        from app.services.venue_names import venue_sql
        q = text(f"SELECT {venue_sql('g.venue', 'CAST(:org_id AS UUID)', 'g.id')} FROM games g WHERE g.id = :g")

        async def ground(gid):
            return (await s.execute(q, {"org_id": str(ORG), "g": gid})).scalar()

        check("control: the card's ground reads", await ground(G_WRONG) == "Wrong Oval")
        r = await admin.fill_venues(admin.FillVenuesRequest(game_ids=[str(G_WRONG)], venue="Right Oval"),
                                    db=s, current_user=user, club=club)
        check("the list's bulk fill (no override) still skips a game whose card names a ground",
              r.get("saved") == 0 and r.get("skipped_card_has_venue") == [str(G_WRONG)], r)
        try:
            req = admin.FillVenuesRequest(game_ids=[str(G_WRONG)], venue="Right Oval", override=True)
        except Exception:  # noqa: BLE001
            req = admin.FillVenuesRequest(game_ids=[str(G_WRONG)], venue="Right Oval")
        r = await admin.fill_venues(req, db=s, current_user=user, club=club)
        check("with override, it is saved", r.get("saved") == 1, r)
        check("and the typed ground reads ahead of the card", await ground(G_WRONG) == "Right Oval", await ground(G_WRONG))
        card_v = (await s.execute(text("SELECT venue FROM games WHERE id = :g"), {"g": G_WRONG})).scalar()
        check("the card's own ground is untouched", card_v == "Wrong Oval", card_v)
        try:
            await admin.clear_venue_fill(admin.ClearVenueFillRequest(game_id=str(G_WRONG)), db=s, current_user=user, club=club)
        except HTTPException as e:
            check("Clear (ground) runs", False, e.detail)
        check("after Clear, the card's ground reads again", await ground(G_WRONG) == "Wrong Oval", await ground(G_WRONG))

    print(f"\n{base.PASS} passed, {base.FAIL} failed")
    if base.FAIL:
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
