"""Verification: a pasted match link finds one game on the Captains and Venues screens (v9.170.11).

Checked through the shipped route body `admin.match_lookup` against a real Postgres:

  * A play.cricket.com.au link (`/match/<guid>/...`), a BetterCricket link (`/games/<guid>`) and a bare
    id each find the club's game, as a row of the screen asked for.
  * Captains: a game with no captain comes back with the club's players on its card and no card
    captain; a game whose card names our captain comes back saying so (`card_captain`), so the screen
    shows it rather than offering a save the set route refuses; a shared fixture the other club synced
    first is found, offering only our players; a typed captain shows on the found row.
  * Venues: a game with no ground on its card comes back with the typed ground (if any); a game whose
    card names a ground comes back with `card_venue`.
  * A game the club was not a side in, and an id we do not hold, are refused with different messages.
  * A PlayHQ game-centre link (a different id namespace) offers the club's games in that grade and
    season to pick from: the right grade, the right season year, newest first, never another club's
    own game. A grade slug matching nothing says so.
  * Junk in the box says it is not a match link.

CONTROL: against the previous commit `match_lookup` does not exist, and every check fails and is
reported, not crashed on.

Run:  DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/bstest \\
      python verification/verify_match_link_lookup.py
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
SEASON, OLD_SEASON, OTHER_SEASON = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
GRADE, GRADE2, OLD_GRADE, OTHER_GRADE = uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
ANNA, BEN, SAM = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
US = "Our Club 1st XI"
G_NOCAP, G_CAPPED, G_SHARED, G_THEIRS, G_OLD, G_SECOND = (uuid.uuid4() for _ in range(6))
NOT_HELD = uuid.uuid4()


async def seed(s) -> None:
    async def ex(sql, **kw):
        await s.execute(text(sql), kw)

    await ex("INSERT INTO organisations (id, name, slug, is_active) VALUES (:i, 'Our Club', 'our-club', true)", i=ORG)
    await ex("INSERT INTO organisations (id, name, slug, is_active) VALUES (:i, 'Other Club', 'other-club', true)", i=OTHER)
    for sid, org, nm, yr in ((SEASON, ORG, "Summer 2025/26", 2025), (OLD_SEASON, ORG, "Summer 2019/20", 2019),
                             (OTHER_SEASON, OTHER, "Summer 2025/26", 2025)):
        await ex("INSERT INTO seasons (id, organisation_id, name, year) VALUES (:i, :o, :n, :y)", i=sid, o=org, n=nm, y=yr)
    # Our A Grade is "1st Grade" on the card, renamed on our row; PlayHQ slugs the card name.
    await ex("INSERT INTO grades (id, season_id, name, display_name_override, category) "
             "VALUES (:i, :s, '1st Grade', 'A Grade', 'senior')", i=GRADE, s=SEASON)
    await ex("INSERT INTO grades (id, season_id, name, category) VALUES (:i, :s, '2nd Grade', 'senior')", i=GRADE2, s=SEASON)
    await ex("INSERT INTO grades (id, season_id, name, category) VALUES (:i, :s, '1st Grade', 'senior')", i=OLD_GRADE, s=OLD_SEASON)
    await ex("INSERT INTO grades (id, season_id, name, category) VALUES (:i, :s, '1st Grade', 'senior')", i=OTHER_GRADE, s=OTHER_SEASON)
    for pid, org, nm in ((ANNA, ORG, "Anna Allrounder"), (BEN, ORG, "Ben Batter"), (SAM, OTHER, "Sam Stranger")):
        await ex("INSERT INTO players (id, organisation_id, name) VALUES (:i, :o, :n)", i=pid, o=org, n=nm)

    async def game(gid, d, grade=GRADE, home=US, away="Rivals 1st XI", venue=None, home_org=None):
        await ex("INSERT INTO games (id, grade_id, played_at, venue, home_team, away_team, result, match_format, home_org_id) "
                 "VALUES (:i, :g, :d, :v, :h, :a, 'WIN', 'One Day', :ho)",
                 i=gid, g=grade, d=d, v=venue, h=home, a=away, ho=home_org)

    async def appear(gid, pid, team=US, cap=False):
        await ex("INSERT INTO game_appearances (game_id, player_id, team_name, is_captain) VALUES (:g, :p, :t, :c)",
                 g=gid, p=pid, t=team, c=cap)

    await game(G_NOCAP, date(2025, 11, 1))
    await appear(G_NOCAP, ANNA)
    await appear(G_NOCAP, BEN)
    await game(G_CAPPED, date(2025, 11, 8), venue="Main Oval")
    await appear(G_CAPPED, ANNA, cap=True)
    # The other club synced this one first: filed in their grade, we are the away side by org.
    await game(G_SHARED, date(2025, 11, 15), grade=OTHER_GRADE, home="Other 1st XI", away=US, home_org=OTHER)
    await ex("UPDATE games SET away_org_id = :o WHERE id = :g", o=ORG, g=G_SHARED)
    await appear(G_SHARED, BEN)
    await appear(G_SHARED, SAM, team="Other 1st XI", cap=True)
    # The other club's own game, same grade name and season: never ours.
    await game(G_THEIRS, date(2025, 11, 22), grade=OTHER_GRADE, home="Other 1st XI", away="Third 1st XI")
    await appear(G_THEIRS, SAM)
    await game(G_OLD, date(2020, 1, 11), grade=OLD_GRADE)
    await appear(G_OLD, ANNA)
    await game(G_SECOND, date(2025, 11, 29), grade=GRADE2, home="Our Club 2nd XI")
    await s.commit()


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

        async def look(link, purpose):
            fn = getattr(admin, "match_lookup", None)
            if fn is None:
                return {"kind": "missing route"}
            try:
                return await fn(link=link, purpose=purpose, db=s, _=user, club=club)
            except HTTPException as e:
                return {"kind": f"http {e.status_code}"}
            except Exception as e:  # noqa: BLE001
                await s.rollback()
                return {"kind": f"crash {type(e).__name__}: {str(e)[:200]}"}

        def game_of(r):
            return (r or {}).get("game") or {} if (r or {}).get("kind") == "game" else {}

        print("\n— Captains: a link with the match id —")
        pc = f"https://play.cricket.com.au/match/{G_NOCAP}/our-club-v-rivals"
        r = await look(pc, "captain")
        g = game_of(r)
        check("a play.cricket.com.au link finds the game", g.get("game_id") == str(G_NOCAP), r)
        check("...with our players on its card to pick from",
              sorted(p["id"] for p in g.get("players", [])) == sorted([str(ANNA), str(BEN)]), g.get("players"))
        check("...and no card captain", g.get("game_id") and g.get("card_captain") is None, g)
        r = await look(f"https://betterat.cricket/our-club/games/{G_NOCAP}", "captain")
        check("a BetterCricket link finds the same game", game_of(r).get("game_id") == str(G_NOCAP), r)
        r = await look(f"  {str(G_NOCAP).upper()}  ", "captain")
        check("a bare id (any case, spaces round it) finds it too", game_of(r).get("game_id") == str(G_NOCAP), r)

        r = await look(f"https://play.cricket.com.au/match/{G_CAPPED}", "captain")
        check("a game whose card names our captain is found and says who (no save offered)",
              game_of(r).get("card_captain") == "Anna Allrounder", r)
        r = await look(f"https://play.cricket.com.au/match/{G_SHARED}", "captain")
        g = game_of(r)
        check("a shared fixture the other club synced first is found", g.get("game_id") == str(G_SHARED), r)
        check("...offering only our player, and the other side's card captain is not ours",
              [p["id"] for p in g.get("players", [])] == [str(BEN)] and g.get("card_captain") is None, g)

        # Typed captain shows on the found row.
        await admin.set_game_captain(admin.SetCaptainRequest(game_id=str(G_NOCAP), player_id=str(BEN)),
                                     db=s, current_user=user, club=club) if hasattr(admin, "match_lookup") else None
        r = await look(pc, "captain")
        check("after a pick, the found row shows the typed captain",
              (game_of(r).get("captain") or {}).get("id") == str(BEN), r)

        print("\n— refused links —")
        r = await look(f"https://play.cricket.com.au/match/{G_THEIRS}", "captain")
        check("another club's own game is refused as not ours",
              r.get("kind") == "unknown" and "isn't one of your club's" in (r.get("message") or ""), r)
        r = await look(f"https://play.cricket.com.au/match/{NOT_HELD}", "venue")
        check("an id we do not hold says it is not here yet",
              r.get("kind") == "unknown" and "don't hold" in (r.get("message") or ""), r)
        r = await look("hello there", "captain")
        check("junk says it is not a match link",
              r.get("kind") == "unknown" and "doesn't look like a match link" in (r.get("message") or ""), r)

        print("\n— Venues —")
        r = await look(pc, "venue")
        g = game_of(r)
        check("a game with no ground on its card comes back with no card ground",
              g.get("game_id") == str(G_NOCAP) and g.get("card_venue") is None and g.get("venue") is None, r)
        r = await look(f"https://play.cricket.com.au/match/{G_CAPPED}", "venue")
        check("a game whose card names a ground says which", game_of(r).get("card_venue") == "Main Oval", r)
        if hasattr(admin, "match_lookup"):
            await admin.fill_venues(admin.FillVenuesRequest(game_ids=[str(G_NOCAP)], venue="Back Oval"),
                                    db=s, current_user=user, club=club)
        r = await look(pc, "venue")
        check("after typing a ground, the found row shows it", game_of(r).get("venue") == "Back Oval", r)
        r = await look(f"https://play.cricket.com.au/match/{G_SHARED}", "venue")
        check("a shared fixture is found for venues too", game_of(r).get("game_id") == str(G_SHARED), r)

        print("\n— a PlayHQ link —")
        ph = "https://www.playhq.com/cricket-australia/org/some-assoc/summer-2025-26/1st-grade/game-centre/abecedd5"
        r = await look(ph, "captain")
        ids = [m["game_id"] for m in (r.get("matches") or [])]
        check("a PlayHQ link offers games to pick, saying why", r.get("kind") == "choose" and "PlayHQ" in (r.get("message") or ""), r)
        check("...our 1st Grade games this season, newest first (the shared one, then ours)",
              ids == [str(G_SHARED), str(G_CAPPED), str(G_NOCAP)], ids)
        check("...not the other club's own game, the 2nd Grade game, or the 2019/20 game",
              r.get("kind") == "choose" and not {str(G_THEIRS), str(G_SECOND), str(G_OLD)} & set(ids), ids)
        r = await look(ph.replace("summer-2025-26", "summer-2019-20"), "venue")
        check("the season slug picks an old season", [m["game_id"] for m in (r.get("matches") or [])] == [str(G_OLD)], r)
        r = await look(ph.replace("1st-grade", "a-grade"), "captain")
        check("our renamed grade's name matches too",
              r.get("kind") == "choose" and str(G_NOCAP) in [m["game_id"] for m in r.get("matches") or []], r)
        r = await look(ph.replace("1st-grade", "under-12-girls"), "captain")
        check("a grade we have no games in says so",
              r.get("kind") == "unknown" and "play.cricket.com.au" in (r.get("message") or ""), r)
        choice = str(G_NOCAP)
        r = await look(choice, "captain")
        check("picking one (its id) finds that game", game_of(r).get("game_id") == choice, r)

    print(f"\n{base.PASS} passed, {base.FAIL} failed")
    if base.FAIL:
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
