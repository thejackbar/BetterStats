"""Verification: a club picks the captain of a game whose card names none (v9.170.7, corrections v9.170.12).

Captain records, StatLab's captain filter, a player's captain record and BetterIQ's captaincy table
all read `v_game_roles`, and older cards carry no captain flag, so those games dropped out of every
captain figure. This checks, through the shipped admin route bodies and services:

  * `games_missing_captain` lists the club's games with no captain for ITS side: a synced game with
    no flag, a shared fixture where only the other club's captain is flagged, a hand-entered game
    with no role. Not a game whose card names our captain. A game with none of our players on the
    card is counted in `no_players`, not listed. Each row offers only our players on that card, and
    the BetterSelect team sheet's captain as a suggestion.
  * `set_game_captain` writes a synced game's pick to `game_captain_fills` (not the game), and a
    manual game's to `manual_game_roles`, keeping its wicket keeper. Refuses a player not on the
    card, another club's player, a game whose card names our captain (409), and a game the club was
    not a side in (404).
  * `v_game_roles` (so every captain lens) counts the pick; the other side's card captain on a shared
    fixture is still there; once the card names our captain, the card wins and the pick drops out.
  * `clear_game_captain` marks the row and keeps it.
  * The pick survives a resync that rewrites `game_appearances`.
  * a player's captain record (`players` captain summary) and BetterIQ's `_captaincy` count it.
  * `merge_carry.CARRIED` carries `game_captain_fills`.

CONTROL: against the previous commit the routes and table are missing, and every check fails and is
reported, not crashed on.

Run:  DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/bstest \\
      python verification/verify_captain_fills.py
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
    base.check(label, bool(ok), "" if ok else str(detail)[:300])


ORG, OTHER = uuid.uuid4(), uuid.uuid4()
SEASON, OTHER_SEASON = uuid.uuid4(), uuid.uuid4()
GRADE, OTHER_GRADE = uuid.uuid4(), uuid.uuid4()
ANNA, BEN, CARL, STRANGER = uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
US = "Our Club 1st XI"
G_NOFLAG, G_FLAGGED, G_SHARED, G_WASHOUT, G_THEIRS = (uuid.uuid4() for _ in range(5))
G_EXTRA1, G_EXTRA2 = uuid.uuid4(), uuid.uuid4()
M_GAME = uuid.uuid4()
FIXTURE = uuid.uuid4()


async def seed(s) -> None:
    async def ex(sql, **kw):
        await s.execute(text(sql), kw)

    await ex("INSERT INTO organisations (id, name, slug, is_active) VALUES (:i, 'Our Club', 'our-club', true)", i=ORG)
    await ex("INSERT INTO organisations (id, name, slug, is_active) VALUES (:i, 'Other Club', 'other-club', true)", i=OTHER)
    await ex("INSERT INTO seasons (id, organisation_id, name, year) VALUES (:i, :o, 'Summer 2025/26', 2025)", i=SEASON, o=ORG)
    await ex("INSERT INTO seasons (id, organisation_id, name, year) VALUES (:i, :o, 'Summer 2025/26', 2025)", i=OTHER_SEASON, o=OTHER)
    await ex("INSERT INTO grades (id, season_id, name, category) VALUES (:i, :s, '1st Grade', 'senior')", i=GRADE, s=SEASON)
    await ex("INSERT INTO grades (id, season_id, name, category) VALUES (:i, :s, '1st Grade', 'senior')", i=OTHER_GRADE, s=OTHER_SEASON)
    for pid, org, nm in ((ANNA, ORG, "Anna Allrounder"), (BEN, ORG, "Ben Batter"), (CARL, ORG, "Carl Keeper"),
                         (STRANGER, OTHER, "Sam Stranger")):
        await ex("INSERT INTO players (id, organisation_id, name) VALUES (:i, :o, :n)", i=pid, o=org, n=nm)

    async def game(gid, d, grade=GRADE, home=US, away="Rivals 1st XI", home_org=None, winner=US):
        await ex("INSERT INTO games (id, grade_id, played_at, venue, home_team, away_team, winning_team, result, "
                 "match_format, home_org_id) VALUES (:i, :g, :d, 'Oval', :h, :a, :w, 'WIN', 'One Day', :ho)",
                 i=gid, g=grade, d=d, h=home, a=away, w=winner, ho=home_org)

    async def appear(gid, pid, team=US, cap=False):
        await ex("INSERT INTO game_appearances (game_id, player_id, team_name, is_captain) VALUES (:g, :p, :t, :c)",
                 g=gid, p=pid, t=team, c=cap)

    await game(G_NOFLAG, date(2025, 11, 1))
    await appear(G_NOFLAG, ANNA)
    await appear(G_NOFLAG, BEN)
    await game(G_FLAGGED, date(2025, 11, 8))
    await appear(G_FLAGGED, ANNA, cap=True)
    # A fixture the other club synced first (its grade), with us as home: only THEIR captain flagged.
    await game(G_SHARED, date(2025, 11, 15), grade=OTHER_GRADE, home_org=ORG, away="Other 1st XI")
    await appear(G_SHARED, BEN)
    await appear(G_SHARED, STRANGER, team="Other 1st XI", cap=True)
    # Our grade, none of our players on the card.
    await game(G_WASHOUT, date(2025, 11, 22))
    # The other club's own game we were not in.
    await game(G_THEIRS, date(2025, 11, 22), grade=OTHER_GRADE, home="Other 1st XI", away="Third 1st XI")
    await appear(G_THEIRS, STRANGER)
    # Two more decided games Anna captains on the card, so BetterIQ's three-game floor is reachable.
    for gid, d in ((G_EXTRA1, date(2025, 10, 4)), (G_EXTRA2, date(2025, 10, 11))):
        await game(gid, d)
        await appear(gid, ANNA, cap=True)
    # A hand-entered game: Anna batted, Carl kept wicket (role row), no captain.
    await ex("INSERT INTO manual_games (id, organisation_id, season_id, grade_id, played_at, home_team, away_team, "
             "opposition, result) VALUES (:i, :o, :s, :g, '2025-12-06', :us, 'Hand XI', 'Hand XI', 'WIN')",
             i=M_GAME, o=ORG, s=SEASON, g=GRADE, us=US)
    await ex("INSERT INTO manual_batting_innings (manual_game_id, player_id, innings_number, runs, not_out) "
             "VALUES (:m, :p, 1, 20, false)", m=M_GAME, p=ANNA)
    await ex("INSERT INTO manual_game_roles (manual_game_id, player_id, is_captain, is_wicket_keeper) "
             "VALUES (:m, :p, false, true)", m=M_GAME, p=CARL)
    # BetterSelect team sheet for the no-flag game names Ben captain.
    await ex("INSERT INTO fixtures (id, organisation_id, grade_id, source, playhq_id, played_on) "
             "VALUES (:i, :o, :g, 'playhq', :ph, '2025-11-01')", i=FIXTURE, o=ORG, g=GRADE, ph=str(G_NOFLAG))
    await ex("INSERT INTO fixture_lineups (fixture_id, player_id, organisation_id, is_captain) VALUES (:f, :p, :o, true)",
             f=FIXTURE, p=BEN, o=ORG)
    await s.commit()


async def roles(s, gid) -> set:
    rows = (await s.execute(text(
        "SELECT player_id FROM v_game_roles WHERE game_id = :g AND is_captain"), {"g": gid})).scalars().all()
    return set(rows)


async def main() -> None:
    await base.build_schema()
    async with base.engine.begin() as conn:
        # Lifespan DDL (main.py): the audit log every save writes to.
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

        async def call(label, name, *args, **kw):
            fn = getattr(admin, name, None)
            if fn is None:
                check(f"{label}: admin.{name} exists", False, "missing")
                return None
            try:
                return await fn(*args, db=s, club=club, **kw)
            except HTTPException as e:
                return e
            except Exception as e:  # noqa: BLE001
                check(f"{label}: runs at all", False, f"{type(e).__name__}: {str(e)[:200]}")
                await s.rollback()
                return None

        def req(cls, **kw):
            c = getattr(admin, cls, None)
            return c(**kw) if c else SimpleNamespace(**kw)

        print("\n— Games with no captain —")
        out = await call("list", "games_missing_captain", limit=2000, _=user)
        rows = {g["game_id"]: g for g in (out or {}).get("games", [])} if isinstance(out, dict) else {}
        check("a synced game with no captain flag is listed", str(G_NOFLAG) in rows, list(rows))
        check("a shared fixture with only the other side's captain flagged is listed", str(G_SHARED) in rows, list(rows))
        check("a hand-entered game with no captain is listed", str(M_GAME) in rows, list(rows))
        check("control: a game whose card names our captain exists and is NOT listed",
              str(G_FLAGGED) not in rows and len(rows) >= 1, list(rows))
        check("a game the club was not a side in is not listed", str(G_THEIRS) not in rows)
        check("a game with none of our players is not listed, but counted",
              str(G_WASHOUT) not in rows and (out or {}).get("no_players") == 1, (out or {}).get("no_players") if isinstance(out, dict) else out)
        shared = rows.get(str(G_SHARED)) or {}
        check("the shared fixture offers only our player, never the other side's",
              [p["id"] for p in shared.get("players", [])] == [str(BEN)], shared.get("players"))
        noflag = rows.get(str(G_NOFLAG)) or {}
        check("the team sheet's captain is suggested", (noflag.get("suggested") or {}).get("id") == str(BEN), noflag.get("suggested"))
        check("home and away come back separately",
              noflag.get("home_team") == US and noflag.get("away_team") == "Rivals 1st XI", noflag)

        print("\n— Picking a captain —")
        before = await roles(s, G_NOFLAG)
        check("control: before a pick, the view has no captain for the game", before == set(), before)
        r = await call("pick stranger", "set_game_captain", req("SetCaptainRequest", game_id=str(G_NOFLAG), player_id=str(STRANGER)), current_user=user)
        check("another club's player is refused", isinstance(r, HTTPException) and r.status_code == 400, r)
        r = await call("pick off-card", "set_game_captain", req("SetCaptainRequest", game_id=str(G_NOFLAG), player_id=str(CARL)), current_user=user)
        check("our player who is not on that card is refused", isinstance(r, HTTPException) and r.status_code == 400, r)
        r = await call("flagged", "set_game_captain", req("SetCaptainRequest", game_id=str(G_FLAGGED), player_id=str(ANNA)), current_user=user)
        check("picking the captain the card already names, with nothing to undo, is a 409",
              isinstance(r, HTTPException) and r.status_code == 409, r)
        r = await call("theirs", "set_game_captain", req("SetCaptainRequest", game_id=str(G_THEIRS), player_id=str(ANNA)), current_user=user)
        check("a game the club was not a side in is refused (404)", isinstance(r, HTTPException) and r.status_code == 404, r)

        r = await call("pick anna", "set_game_captain", req("SetCaptainRequest", game_id=str(G_NOFLAG), player_id=str(ANNA)), current_user=user)
        check("picking Anna saves", isinstance(r, dict) and r.get("status") == "saved", r)
        check("the view now names Anna captain of that game", await roles(s, G_NOFLAG) == {ANNA})
        on_game = (await s.execute(text("SELECT COUNT(*) FROM game_appearances WHERE game_id = :g AND is_captain"),
                                   {"g": G_NOFLAG})).scalar()
        check("the game's own appearances are untouched", on_game == 0, on_game)
        r = await call("change", "set_game_captain", req("SetCaptainRequest", game_id=str(G_NOFLAG), player_id=str(BEN)), current_user=user)
        live = (await s.execute(text("SELECT player_id FROM game_captain_fills WHERE game_id = :g AND cleared_at IS NULL"),
                                {"g": G_NOFLAG})).scalars().all() if isinstance(r, dict) else []
        kept = (await s.execute(text("SELECT COUNT(*) FROM game_captain_fills WHERE game_id = :g"),
                                {"g": G_NOFLAG})).scalar() if isinstance(r, dict) else 0
        check("changing it leaves one live pick (Ben) and keeps the old row", live == [BEN] and kept == 2, (live, kept))
        out = await call("list again", "games_missing_captain", limit=2000, _=user)
        g = next((x for x in (out or {}).get("games", []) if x["game_id"] == str(G_NOFLAG)), None) if isinstance(out, dict) else None
        check("the list shows the typed captain", g and (g.get("captain") or {}).get("id") == str(BEN), g)

        r = await call("shared", "set_game_captain", req("SetCaptainRequest", game_id=str(G_SHARED), player_id=str(BEN)), current_user=user)
        check("a shared fixture takes our pick, and the other side's card captain stays",
              isinstance(r, dict) and await roles(s, G_SHARED) == {BEN, STRANGER}, await roles(s, G_SHARED))

        r = await call("manual", "set_game_captain", req("SetCaptainRequest", game_id=str(M_GAME), player_id=str(ANNA)), current_user=user)
        mr = (await s.execute(text("SELECT player_id, is_captain, is_wicket_keeper FROM manual_game_roles WHERE manual_game_id = :m "
                                   "ORDER BY is_captain DESC"), {"m": M_GAME})).all()
        check("a hand-entered game's pick goes on its own roles, keeper kept",
              isinstance(r, dict) and {(a, b, c) for a, b, c in mr} == {(ANNA, True, False), (CARL, False, True)}, mr)
        fills_m = (await s.execute(text("SELECT COUNT(*) FROM game_captain_fills WHERE game_id = :m"), {"m": M_GAME})).scalar() \
            if isinstance(r, dict) else None
        check("and writes no typed-captain row for it", fills_m == 0, fills_m)

        print("\n— Captain figures count the pick —")
        # Anna captains three games on the card and the hand-entered one (picked above). Picking her
        # for the no-flag game (Ben holds it now) moves that game to her: her count goes up by one.
        from app.services import iq_team

        async def led(pid):
            cap = await iq_team._captaincy(s, str(ORG), None)
            row = next((c for c in cap if c.get("player_id") == str(pid)), None)
            return int(row["led"]) if row else 0

        try:
            before_led = await led(ANNA)
            await call("anna again", "set_game_captain", req("SetCaptainRequest", game_id=str(G_NOFLAG), player_id=str(ANNA)), current_user=user)
            after_led = await led(ANNA)
            check("control: BetterIQ already counts Anna's card and hand-entered games (4)", before_led == 4, before_led)
            check("BetterIQ's captaincy table counts the typed game (5)", after_led == 5, after_led)
        except Exception as e:  # noqa: BLE001
            check("BetterIQ captaincy runs", False, f"{type(e).__name__}: {e}")
            await s.rollback()

        print("\n— Resync and the card winning —")
        # A resync rewrites game_appearances: the pick survives.
        await s.execute(text("DELETE FROM game_appearances WHERE game_id = :g"), {"g": G_NOFLAG})
        await s.execute(text("INSERT INTO game_appearances (game_id, player_id, team_name) VALUES (:g, :a, :t), (:g, :b, :t)"),
                        {"g": G_NOFLAG, "a": ANNA, "b": BEN, "t": US})
        await s.commit()
        check("the pick survives a resync of the card", await roles(s, G_NOFLAG) == {ANNA})
        await s.execute(text("UPDATE game_appearances SET is_captain = true WHERE game_id = :g AND player_id = :b"),
                        {"g": G_NOFLAG, "b": BEN})
        await s.commit()
        check("once the card names a captain, the card wins and the pick drops out", await roles(s, G_NOFLAG) == {BEN})
        out = await call("list after card", "games_missing_captain", limit=2000, _=user)
        ids = {x["game_id"] for x in (out or {}).get("games", [])} if isinstance(out, dict) else set()
        check("and the game leaves the list", isinstance(out, dict) and str(G_NOFLAG) not in ids, ids)

        print("\n— Correcting a captain the card names wrongly (v9.170.12) —")
        # G_FLAGGED: the card names Anna, but Ben was captain. Ben must be on the card to be picked.
        await s.execute(text("INSERT INTO game_appearances (game_id, player_id, team_name, is_wicket_keeper) "
                             "VALUES (:g, :b, :t, false), (:g, :c, :t, true)"),
                        {"g": G_FLAGGED, "b": BEN, "c": CARL, "t": US})
        await s.execute(text("UPDATE game_appearances SET is_wicket_keeper = true WHERE game_id = :g AND player_id = :a"),
                        {"g": G_FLAGGED, "a": ANNA})
        await s.commit()
        check("control: the card's captain (Anna) is the view's captain before a correction",
              await roles(s, G_FLAGGED) == {ANNA}, await roles(s, G_FLAGGED))
        r = await call("correct", "set_game_captain", req("SetCaptainRequest", game_id=str(G_FLAGGED), player_id=str(BEN)), current_user=user)
        check("picking Ben on a game whose card names Anna saves, as a correction",
              isinstance(r, dict) and r.get("status") == "saved" and r.get("replaces_card") is True, r)
        check("the view now names Ben, and Anna no longer counts as captain", await roles(s, G_FLAGGED) == {BEN},
              await roles(s, G_FLAGGED))
        keep = (await s.execute(text("SELECT player_id FROM v_game_roles WHERE game_id = :g AND is_wicket_keeper"),
                                {"g": G_FLAGGED})).scalars().all()
        check("Anna's wicket keeping on the card still counts", ANNA in keep, keep)
        on_card = (await s.execute(text("SELECT player_id FROM game_appearances WHERE game_id = :g AND is_captain"),
                                   {"g": G_FLAGGED})).scalars().all()
        check("the card itself is untouched", on_card == [ANNA], on_card)
        out = await call("list corrected", "games_missing_captain", limit=2000, _=user)
        row = next((x for x in (out or {}).get("games", []) if x["game_id"] == str(G_FLAGGED)), None) if isinstance(out, dict) else None
        check("the corrected game is listed with the card's captain beside the pick",
              row and row.get("replaces_card") is True and (row.get("captain") or {}).get("id") == str(BEN)
              and row.get("card_captain") == "Anna Allrounder", row)
        check("the list counts it as corrected, not as missing",
              isinstance(out, dict) and out.get("corrected") == 1 and str(G_FLAGGED) in {x["game_id"] for x in out["games"]}
              and out.get("missing") == sum(1 for x in out["games"] if not x.get("card_captain")), out and {k: out.get(k) for k in ("missing", "corrected")})
        # A resync rewrites the card with Anna still flagged: the correction stands.
        await s.execute(text("DELETE FROM game_appearances WHERE game_id = :g"), {"g": G_FLAGGED})
        await s.execute(text("INSERT INTO game_appearances (game_id, player_id, team_name, is_captain) "
                             "VALUES (:g, :a, :t, true), (:g, :b, :t, false)"), {"g": G_FLAGGED, "a": ANNA, "b": BEN, "t": US})
        await s.commit()
        check("the correction survives a resync that still flags Anna", await roles(s, G_FLAGGED) == {BEN}, await roles(s, G_FLAGGED))
        try:
            from app.services import iq_team
            cap = await iq_team._captaincy(s, str(ORG), None)
            anna = next((c for c in cap if c.get("player_id") == str(ANNA)), None)
            # Before: the two extra games, G_FLAGGED and the hand-entered one (4; G_NOFLAG went to Ben's card).
            check("BetterIQ no longer credits Anna with the corrected game (3, down from 4)",
                  anna is not None and int(anna["led"]) == 3, anna)
        except Exception as e:  # noqa: BLE001
            check("BetterIQ captaincy runs after a correction", False, f"{type(e).__name__}: {e}")
            await s.rollback()
        # Undo by picking the card's own captain: the pick is cleared and kept.
        r = await call("back to card", "set_game_captain", req("SetCaptainRequest", game_id=str(G_FLAGGED), player_id=str(ANNA)), current_user=user)
        kept = (await s.execute(text("SELECT COUNT(*) FROM game_captain_fills WHERE game_id = :g AND cleared_at IS NOT NULL"),
                                {"g": G_FLAGGED})).scalar()
        check("picking the card's own captain undoes the correction and keeps the row",
              isinstance(r, dict) and r.get("status") == "card" and await roles(s, G_FLAGGED) == {ANNA} and kept == 1, (r, kept))
        # Undo with Clear works too.
        await call("correct again", "set_game_captain", req("SetCaptainRequest", game_id=str(G_FLAGGED), player_id=str(BEN)), current_user=user)
        r = await call("clear correction", "clear_game_captain", req("ClearCaptainRequest", game_id=str(G_FLAGGED)), current_user=user)
        check("clearing a correction puts the card's captain back", isinstance(r, dict) and await roles(s, G_FLAGGED) == {ANNA},
              await roles(s, G_FLAGGED))
        # Shared fixture: correcting our side never touches the other club's card captain.
        await s.execute(text("UPDATE game_appearances SET is_captain = true WHERE game_id = :g AND player_id = :b"),
                        {"g": G_SHARED, "b": BEN})
        await s.execute(text("INSERT INTO game_appearances (game_id, player_id, team_name) VALUES (:g, :a, :t)"),
                        {"g": G_SHARED, "a": ANNA, "t": US})
        await s.commit()
        await call("clear shared gap pick", "clear_game_captain", req("ClearCaptainRequest", game_id=str(G_SHARED)), current_user=user)
        r = await call("correct shared", "set_game_captain", req("SetCaptainRequest", game_id=str(G_SHARED), player_id=str(ANNA)), current_user=user)
        check("a correction on a shared fixture swaps our captain and leaves the other side's",
              isinstance(r, dict) and await roles(s, G_SHARED) == {ANNA, STRANGER}, await roles(s, G_SHARED))
        await call("undo shared", "clear_game_captain", req("ClearCaptainRequest", game_id=str(G_SHARED)), current_user=user)
        await s.execute(text("UPDATE game_appearances SET is_captain = false WHERE game_id = :g AND player_id = :b"),
                        {"g": G_SHARED, "b": BEN})
        await s.execute(text("DELETE FROM game_appearances WHERE game_id = :g AND player_id = :a"), {"g": G_SHARED, "a": ANNA})
        await s.execute(text("UPDATE game_captain_fills SET cleared_at = NULL WHERE id = (SELECT MIN(id) FROM game_captain_fills "
                             "WHERE game_id = :g)"), {"g": G_SHARED})
        await s.commit()
        # A hand-entered game whose captain is wrong (Anna) is replaced on the game itself (Ben).
        await s.execute(text("INSERT INTO manual_batting_innings (manual_game_id, player_id, innings_number, runs, not_out) "
                             "VALUES (:m, :p, 1, 5, false)"), {"m": M_GAME, "p": BEN})
        await s.commit()
        r = await call("manual correct", "set_game_captain", req("SetCaptainRequest", game_id=str(M_GAME), player_id=str(BEN)), current_user=user)
        mr = (await s.execute(text("SELECT player_id, is_captain, is_wicket_keeper FROM manual_game_roles WHERE manual_game_id = :m"),
                              {"m": M_GAME})).all()
        check("a hand-entered game's wrong captain is replaced on its roles, keeper kept",
              isinstance(r, dict) and {(a, b, c) for a, b, c in mr} == {(BEN, True, False), (CARL, False, True)}, mr)

        print("\n— Clearing —")
        kept_before = (await s.execute(text("SELECT COUNT(*) FROM game_captain_fills WHERE game_id = :g AND cleared_at IS NOT NULL"),
                                       {"g": G_SHARED})).scalar()
        r = await call("clear", "clear_game_captain", req("ClearCaptainRequest", game_id=str(G_SHARED)), current_user=user)
        kept = (await s.execute(text("SELECT COUNT(*) FROM game_captain_fills WHERE game_id = :g AND cleared_at IS NOT NULL"),
                                {"g": G_SHARED})).scalar() if isinstance(r, dict) else 0
        check("clearing takes the pick out of the view and keeps the row",
              isinstance(r, dict) and await roles(s, G_SHARED) == {STRANGER} and kept == kept_before + 1, (r, kept, kept_before))
        r = await call("clear again", "clear_game_captain", req("ClearCaptainRequest", game_id=str(G_SHARED)), current_user=user)
        check("clearing a game with no typed captain is a 404", isinstance(r, HTTPException) and r.status_code == 404, r)
        audits = (await s.execute(text("SELECT action FROM audit_logs WHERE org_id = :o"), {"o": ORG})).scalars().all()
        check("every save and clear is in the audit log",
              audits.count("set_game_captain") >= 4 and audits.count("clear_game_captain") >= 1, audits)

    print("\n— Merge carry —")
    from app.services import merge_carry
    check("merge_carry.CARRIED carries game_captain_fills",
          any(t[0] == "game_captain_fills" and t[1] == "player_id" for t in merge_carry.CARRIED))

    print(f"\n{base.PASS} passed, {base.FAIL} failed")
    if base.FAIL:
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
