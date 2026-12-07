"""Verification: add a fill-in player's figures from one synced game (Fill-in Players screen).

Reported: a club had a fill-in for one game and wanted their figures in the club's stats. The match
page shows the fill-in's line from the live card, but sync stores rows only for players the club
holds, and the Claim button on the match page made a record without storing that game's figures.

Checked through the SHIPPED route bodies `admin.fill_ins_lookup`, `admin.fill_ins_add` and
`players.claim_fill_in` against a real Postgres, with Cricket Australia's scorecard stubbed:

  * A play.cricket.com.au link, a BetterCricket link and a bare id find the game and list the club's
    side only: a counted player (`stored`), a held player whose rows the game lacks (`missing`), a
    fill-in (`fill_in`) with their batting, bowling and catches, and a hidden junior (`hidden`).
  * Add on a fill-in makes a player with sync's identity (id and grassroots_id = the raw CA id) and
    stores the appearance, batting, bowling and fielding exactly as the card has them; an audit row
    is written; the lookup then reads `stored`; a second Add is refused.
  * Add on a `missing` player attaches their rows to the record the club already holds.
  * Add with an existing player links the fill-in to them: the rows end on that player, the merge
    log redirects the CA id to them (sync's resolver agrees), and nothing else is touched.
  * Linking to a player who has another game that day is refused with `same_day_clash` until confirmed.
  * Linking to a player already on this card, a hidden junior, an opposition participant, a typed-in
    game and a game whose side sync has not stored yet are each refused, with nothing written.
  * The match page's Claim, given the game, now stores that game's figures too.
  * Every other player's rows are unchanged throughout.

CONTROL: against the previous commit the routes do not exist; every check is reported, not crashed on.

Run:  DATABASE_URL=postgresql+asyncpg://root@/fillin?host=/var/run/postgresql \\
      python verification/verify_fill_in_stats.py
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
    base.check(label, bool(ok), "" if ok else str(detail)[:500])


ORG, OTHER = uuid.uuid4(), uuid.uuid4()
SEASON, GRADE = uuid.uuid4(), uuid.uuid4()
US, THEM = "Our Club 3rd XI", "Rivals 3rd XI"
# Players the club holds. ANNA is counted in the game; BEN is on the sheet but his rows are missing;
# CARL and DORA are held, not on this card (link targets); DORA has another game the same day.
ANNA, BEN, CARL, DORA, OPPO = (uuid.uuid4() for _ in range(5))
G_ANNA, G_BEN, G_FRED, G_GUS, G_HOLLY, G_OPP, G_IVY = (str(uuid.uuid4()) for _ in range(7))
HIDDEN = "00000000-0000-0000-0000-000000000001"
GAME, MANUAL, UNSTORED, DORA_OTHER = (uuid.uuid4() for _ in range(4))
DAY = date(2026, 11, 28)


def card(gid) -> dict:
    return {
        "id": str(gid),
        "teams": [
            {"id": "t1", "displayName": US, "owningOrganisation": {"id": str(ORG)},
             "players": [{"participantId": G_ANNA, "displayName": "Anna Allrounder", "roles": ["Captain"]},
                         {"participantId": G_BEN, "displayName": "Ben Batter"},
                         {"participantId": G_FRED, "displayName": "Fred Fillin"},
                         {"participantId": G_GUS, "displayName": "Gus Guest"},
                         {"participantId": G_HOLLY, "displayName": "Holly Helper"},
                         {"participantId": G_IVY, "displayName": "Ivy Ink"},
                         {"participantId": HIDDEN, "displayName": "********"}]},
            {"id": "t2", "displayName": THEM, "owningOrganisation": {"id": str(OTHER)},
             "players": [{"participantId": G_OPP, "displayName": "Otto Opp"}]},
        ],
        "innings": [
            {"inningsOrder": 1,
             "batting": [
                 {"participantId": G_ANNA, "batOrder": 1, "runsScored": 40, "ballsFaced": 50, "dismissalTypeId": 2, "dismissalType": "Bowled"},
                 {"participantId": G_BEN, "batOrder": 2, "runsScored": 12, "ballsFaced": 20, "dismissalTypeId": 3, "dismissalType": "Caught", "dismissalText": "c Opp b Opp"},
                 {"participantId": G_FRED, "batOrder": 3, "runsScored": 33, "ballsFaced": 41, "foursScored": 4, "sixesScored": 1, "dismissalTypeId": 1, "dismissalType": "Not Out"},
                 {"participantId": G_GUS, "batOrder": 4, "runsScored": 7, "ballsFaced": 9, "dismissalTypeId": 2, "dismissalType": "Bowled"},
                 {"participantId": G_HOLLY, "batOrder": 5, "runsScored": 2, "ballsFaced": 3, "dismissalTypeId": 2, "dismissalType": "Bowled"},
                 {"participantId": G_IVY, "batOrder": 6, "runsScored": 5, "ballsFaced": 6, "dismissalTypeId": 2, "dismissalType": "Bowled"},
                 {"participantId": HIDDEN, "batOrder": 7, "runsScored": 1, "ballsFaced": 2, "dismissalTypeId": 2, "dismissalType": "Bowled"},
             ],
             "bowling": [{"participantId": G_OPP, "oversBowled": 8, "maidensBowled": 0, "runsConceded": 30, "wicketsTaken": 3}],
             "fielding": []},
            {"inningsOrder": 2,
             "batting": [{"participantId": G_OPP, "batOrder": 1, "runsScored": 50, "dismissalTypeId": 3, "dismissalType": "Caught"}],
             "bowling": [
                 {"participantId": G_ANNA, "oversBowled": 6, "maidensBowled": 1, "runsConceded": 20, "wicketsTaken": 1},
                 {"participantId": G_FRED, "oversBowled": 7.2, "maidensBowled": 2, "runsConceded": 18, "wicketsTaken": 4, "wideBalls": 1, "noBalls": 0, "economy": "2.45"},
             ],
             "fielding": [{"participantId": G_FRED, "playerShortName": "F Fillin", "totalCatches": 2, "wicketKeeperCatches": 0, "runOuts": 1, "stumpings": 0}]},
        ],
    }


async def seed(s) -> None:
    async def ex(sql, **kw):
        await s.execute(text(sql), kw)

    await ex("INSERT INTO organisations (id, name, slug, is_active) VALUES (:i, 'Our Club', 'our-club', true)", i=ORG)
    await ex("INSERT INTO organisations (id, name, slug, is_active) VALUES (:i, 'Rivals', 'rivals', true)", i=OTHER)
    await ex("INSERT INTO seasons (id, organisation_id, name, year) VALUES (:i, :o, 'Summer 2026/27', 2026)", i=SEASON, o=ORG)
    await ex("INSERT INTO grades (id, season_id, name, category) VALUES (:i, :s, '3rd Grade', 'senior')", i=GRADE, s=SEASON)
    for pid, org, nm, gid in ((ANNA, ORG, "Anna Allrounder", G_ANNA), (BEN, ORG, "Ben Batter", G_BEN),
                              (CARL, ORG, "Carl Regular", None), (DORA, ORG, "Dora Double", None),
                              (OPPO, OTHER, "Otto Opp", G_OPP)):
        await ex("INSERT INTO players (id, organisation_id, name, grassroots_id) VALUES (:i, :o, :n, :g)",
                 i=pid, o=org, n=nm, g=gid)
    for gid in (GAME, UNSTORED, DORA_OTHER):
        await ex("INSERT INTO games (id, grade_id, played_at, home_team, away_team, result, match_format) "
                 "VALUES (:i, :g, :d, :h, :a, 'WIN', 'One Day')", i=gid, g=GRADE, d=DAY, h=US, a=THEM)
    await ex("INSERT INTO manual_games (id, organisation_id, season_id, grade_id, played_at, home_team, away_team, result) "
             "VALUES (:i, :o, :s, :g, :d, :h, :a, 'WIN')", i=MANUAL, o=ORG, s=SEASON, g=GRADE, d=DAY, h=US, a=THEM)
    await ex("INSERT INTO game_appearances (game_id, player_id, team_name, is_captain) VALUES (:g, :p, :t, true)",
             g=GAME, p=ANNA, t=US)
    await ex("INSERT INTO game_appearances (game_id, player_id, team_name) VALUES (:g, :p, :t)", g=GAME, p=OPPO, t=THEM)
    await ex("INSERT INTO batting_innings (game_id, player_id, innings_number, batting_position, runs, balls, not_out, did_not_bat) "
             "VALUES (:g, :p, 1, 1, 40, 50, false, false)", g=GAME, p=ANNA)
    await ex("INSERT INTO bowling_spells (game_id, player_id, innings_number, overs, maidens, runs, wickets) "
             "VALUES (:g, :p, 2, 6, 1, 20, 1)", g=GAME, p=ANNA)
    # The sync kept Fred's catches under his name with no id.
    await ex("INSERT INTO fielding_stats (game_id, player_id, player_name, catches, catches_wk, run_outs, stumpings) "
             "VALUES (:g, NULL, 'F Fillin', 2, 0, 1, 0)", g=GAME)
    await ex("INSERT INTO game_appearances (game_id, player_id, team_name) VALUES (:g, :p, :t)", g=DORA_OTHER, p=DORA, t=US)
    await s.commit()


EXTRA_DDL = (
    """CREATE TABLE IF NOT EXISTS merge_logs (
        id SERIAL PRIMARY KEY, merged_at TIMESTAMPTZ DEFAULT NOW(), org_id UUID,
        keep_player_id UUID, keep_player_name TEXT, removed_player_id UUID, removed_player_name TEXT,
        removed_player_playhq_id TEXT, keep_original_playhq_id TEXT,
        moved_season_stat_ids JSONB DEFAULT '[]', batting_innings_ids JSONB DEFAULT '[]',
        bowling_spell_ids JSONB DEFAULT '[]', fielding_stat_ids JSONB DEFAULT '[]',
        fall_of_wicket_ids JSONB DEFAULT '[]', batter1_partnership_ids JSONB DEFAULT '[]',
        batter2_partnership_ids JSONB DEFAULT '[]', milestone_ids JSONB DEFAULT '[]',
        bowler_wicket_ids JSONB DEFAULT '[]', fielder_wicket_ids JSONB DEFAULT '[]',
        grade_stat_ids JSONB DEFAULT '[]', appearance_game_ids JSONB DEFAULT '[]',
        imported_stat_ids JSONB DEFAULT '[]', carried_row_ids JSONB DEFAULT '{}',
        removed_cricketstatz_player_id TEXT, undone_at TIMESTAMPTZ)""",
    """CREATE TABLE IF NOT EXISTS audit_logs (
        id SERIAL PRIMARY KEY, created_at TIMESTAMPTZ DEFAULT NOW(), org_id UUID NOT NULL,
        user_id UUID, action TEXT NOT NULL, target_type TEXT, target_id TEXT, details JSONB DEFAULT '{}')""",
    """CREATE TABLE IF NOT EXISTS player_achievements (
        id SERIAL PRIMARY KEY, org_id UUID NOT NULL, player_id UUID, player_name TEXT NOT NULL,
        season TEXT, season_end TEXT, category TEXT NOT NULL, subcategory TEXT, achievement TEXT NOT NULL,
        detail TEXT, import_batch_id UUID, created_at TIMESTAMPTZ DEFAULT NOW())""",
)


async def main() -> None:
    await base.build_schema()
    async with base.engine.begin() as conn:
        from app.services.manual_game_roles_ddl import VIEW_STATEMENTS
        for st in VIEW_STATEMENTS:
            await conn.execute(text(st))
        for st in EXTRA_DDL:
            await conn.execute(text(st))
        from app.services.game_exclusion_ddl import STATEMENTS as EXCL_DDL
        for st in EXCL_DDL:
            await conn.execute(text(st))
    from fastapi import HTTPException
    from app.routers import admin, players

    cards = {str(GAME): card(GAME), str(UNSTORED): card(UNSTORED), str(MANUAL): card(MANUAL)}

    async def fake_scorecard(mid, force=False):
        return cards.get(str(mid))
    admin.get_match_scorecard = fake_scorecard
    from app.services import grassroots_scores_client
    grassroots_scores_client.get_match_scorecard = fake_scorecard  # the Claim route imports it per call

    club = SimpleNamespace(id=ORG)
    user = SimpleNamespace(id=uuid.uuid4(), username="verifier")

    async with base.Session() as s:
        await seed(s)

        async def look(link):
            fn = getattr(admin, "fill_ins_lookup", None)
            if fn is None:
                return {"kind": "missing route"}
            try:
                return await fn(link=link, db=s, _=user, club=club)
            except Exception as e:  # noqa: BLE001
                await s.rollback()
                return {"kind": f"crash {type(e).__name__}: {str(e)[:300]}"}

        async def add(**body):
            fn = getattr(admin, "fill_ins_add", None)
            req = getattr(admin, "FillInAddRequest", None)
            if fn is None or req is None:
                return {"error": "missing route"}
            try:
                return await fn(body=req(**body), db=s, current_user=user, club=club)
            except HTTPException as e:
                await s.rollback()
                return {"error": e.status_code, "detail": e.detail}
            except Exception as e:  # noqa: BLE001
                await s.rollback()
                return {"error": f"crash {type(e).__name__}: {str(e)[:300]}"}

        async def q(sql, **kw):
            return (await s.execute(text(sql), kw)).all()

        def rows_of(r):
            return {p["participant_id"]: p for p in ((r or {}).get("game") or {}).get("players") or []}

        async def others_snapshot():
            return await q("SELECT player_id, innings_number, runs FROM batting_innings WHERE player_id IN (:a, :o) "
                           "ORDER BY player_id, innings_number", a=ANNA, o=OPPO)

        before = await others_snapshot()

        print("\n— Find the game from a pasted link —")
        for link in (f"https://play.cricket.com.au/match/{GAME}/our-club-v-rivals",
                     f"https://betterat.cricket/games/{GAME}", str(GAME)):
            r = await look(link)
            check(f"finds the game from {link[:40]}…", r.get("kind") == "game" and r["game"]["game_id"] == str(GAME), r)
        r = await look(str(GAME))
        sheet = rows_of(r)
        check("lists our side only (7 on the sheet, no opposition)", len(sheet) == 7 and G_OPP not in sheet, list(sheet))
        check("Anna is counted", sheet.get(G_ANNA, {}).get("status") == "stored", sheet.get(G_ANNA))
        check("Ben is held but missing from the game", sheet.get(G_BEN, {}).get("status") == "missing"
              and sheet[G_BEN].get("player_id") == str(BEN), sheet.get(G_BEN))
        fred = sheet.get(G_FRED, {})
        check("Fred is a fill-in", fred.get("status") == "fill_in" and fred.get("player_id") is None, fred)
        check("...with his batting from the card", (fred.get("batting") or [{}])[0].get("runs") == 33
              and fred["batting"][0].get("how_out") == "Not Out", fred.get("batting"))
        check("...his bowling", (fred.get("bowling") or [{}])[0].get("wickets") == 4, fred.get("bowling"))
        check("...and his catches and run out", (fred.get("fielding") or {}).get("catches") == 2
              and fred["fielding"].get("run_outs") == 1, fred.get("fielding"))
        check("the hidden junior is listed as hidden", sheet.get(HIDDEN, {}).get("status") == "hidden"
              and sheet[HIDDEN].get("name") == "********", sheet.get(HIDDEN))

        print("\n— Refusals that write nothing —")
        n_players = (await q("SELECT COUNT(*) FROM players"))[0][0]
        r = await add(game_id=str(GAME), participant_id=HIDDEN)
        check("a hidden junior is refused", r.get("error") == 409, r)
        r = await add(game_id=str(GAME), participant_id=G_OPP)
        check("an opposition player is refused", r.get("error") == 404, r)
        r = await add(game_id=str(GAME), participant_id=G_ANNA)
        check("a player already counted is refused", r.get("error") == 409, r)
        r = await add(game_id=str(MANUAL), participant_id=G_FRED)
        check("a typed-in game is refused", r.get("error") == 409, r)
        r = await look(str(MANUAL))
        check("...and the lookup says why", r.get("kind") == "unknown" and "typed in" in (r.get("message") or ""), r)
        r = await add(game_id=str(UNSTORED), participant_id=G_FRED)
        check("a game whose side sync has not stored is refused", r.get("error") == 409
              and "next sync" in str(r.get("detail")), r)
        r = await add(game_id=str(GAME), participant_id=G_HOLLY, existing_player_id=str(ANNA))
        check("linking to a player already on this card is refused", r.get("error") == 409, r)
        check("...and none of those wrote a player", (await q("SELECT COUNT(*) FROM players"))[0][0] == n_players)

        print("\n— Add a fill-in as a new player —")
        r = await add(game_id=str(GAME), participant_id=G_FRED, name="Fred Fillin")
        check("Add succeeds", r.get("player_id") == G_FRED and not r.get("merged"), r)
        p = await q("SELECT id::text, name, grassroots_id, organisation_id FROM players WHERE grassroots_id = :g", g=G_FRED)
        check("one player with sync's identity (id = grassroots_id = CA id)", len(p) == 1 and p[0][0] == G_FRED
              and p[0][2] == G_FRED and p[0][3] == ORG, p)
        fid = uuid.UUID(G_FRED)
        check("appearance stored", await q("SELECT 1 FROM game_appearances WHERE game_id = :g AND player_id = :p", g=GAME, p=fid))
        bi = await q("SELECT runs, balls, fours, sixes, not_out, batting_position FROM batting_innings WHERE game_id = :g AND player_id = :p", g=GAME, p=fid)
        check("batting stored as the card has it (33* off 41, 4x4 1x6, at 3)", bi == [(33, 41, 4, 1, True, 3)], bi)
        bo = await q("SELECT innings_number, overs, maidens, runs, wickets FROM bowling_spells WHERE game_id = :g AND player_id = :p", g=GAME, p=fid)
        check("bowling stored (7.2-2-18-4 in innings 2)", len(bo) == 1 and bo[0][0] == 2 and float(bo[0][1]) == 7.2
              and bo[0][2:] == (2, 18, 4), bo)
        fs = await q("SELECT player_id, player_name, catches, run_outs FROM fielding_stats WHERE game_id = :g", g=GAME)
        check("the name-only catches row now belongs to Fred (no second row)", fs == [(fid, None, 2, 1)], fs)
        au = await q("SELECT action, target_id FROM audit_logs WHERE action = 'fill_in_stats_added'")
        check("an audit row is written", au == [("fill_in_stats_added", str(GAME))], au)
        r = await look(str(GAME))
        check("the lookup now reads Fred as counted", rows_of(r).get(G_FRED, {}).get("status") == "stored", rows_of(r).get(G_FRED))
        r = await add(game_id=str(GAME), participant_id=G_FRED, name="Fred Fillin")
        check("a second Add is refused", r.get("error") == 409, r)

        print("\n— Add a held player whose rows were missing —")
        r = await add(game_id=str(GAME), participant_id=G_BEN)
        check("Add succeeds onto Ben's own record", r.get("player_id") == str(BEN), r)
        bi = await q("SELECT runs, dismissal_type FROM batting_innings WHERE game_id = :g AND player_id = :p", g=GAME, p=BEN)
        check("Ben's batting stored (sync's short dismissal form)", bi == [(12, "c")], bi)
        check("no second Ben made", (await q("SELECT COUNT(*) FROM players WHERE grassroots_id = :g", g=G_BEN))[0][0] == 1)

        print("\n— Link a fill-in to a player the club holds —")
        r = await add(game_id=str(GAME), participant_id=G_GUS, existing_player_id=str(CARL))
        check("Add succeeds, merged into Carl", r.get("player_id") == str(CARL) and r.get("merged"), r)
        bi = await q("SELECT runs FROM batting_innings WHERE game_id = :g AND player_id = :p", g=GAME, p=CARL)
        check("Gus's 7 is on Carl's record", bi == [(7,)], bi)
        check("no Gus record is left", not await q("SELECT 1 FROM players WHERE grassroots_id = :g", g=G_GUS))
        ml = await q("SELECT keep_player_id, removed_player_id FROM merge_logs WHERE keep_player_id = :k AND undone_at IS NULL", k=CARL)
        check("the merge log redirects Gus's CA id to Carl", ml == [(CARL, uuid.UUID(G_GUS))], ml)
        from app.services.participant_relink import _known, _org_maps
        by_guid, merged, _ = await _org_maps(s, ORG)
        check("sync's resolver now sends Gus's id to Carl", _known(G_GUS, by_guid, merged) == CARL,
              _known(G_GUS, by_guid, merged))

        print("\n— Same-day clash —")
        r = await add(game_id=str(GAME), participant_id=G_HOLLY, existing_player_id=str(DORA))
        det = r.get("detail") if isinstance(r.get("detail"), dict) else {}
        check("linking to a player with another game that day is refused with same_day_clash",
              r.get("error") == 409 and det.get("code") == "same_day_clash", r)
        check("...and nothing was written", not await q("SELECT 1 FROM players WHERE grassroots_id = :g", g=G_HOLLY))
        r = await add(game_id=str(GAME), participant_id=G_HOLLY, existing_player_id=str(DORA), confirm_same_day_clash=True)
        check("confirmed, it goes through", r.get("player_id") == str(DORA) and r.get("merged"), r)

        print("\n— The match page's Claim stores the game's figures —")
        req_cls = getattr(players, "ClaimFillInRequest")
        try:
            body = req_cls(grassroots_participant_id=G_IVY, name="Ivy Ink", game_id=str(GAME))
            r = await players.claim_fill_in(body=body, db=s, current_user=user, club=club)
        except Exception as e:  # noqa: BLE001
            await s.rollback()
            r = {"error": f"{type(e).__name__}: {str(e)[:300]}"}
        check("Claim with the game succeeds", r.get("player_id") == G_IVY, r)
        bi = await q("SELECT runs FROM batting_innings WHERE game_id = :g AND player_id = :p", g=GAME, p=uuid.UUID(G_IVY))
        check("...and Ivy's 5 is stored", bi == [(5,)], bi)

        print("\n— Nobody else touched —")
        check("Anna's and the opposition's rows are unchanged", await others_snapshot() == before)
        ap = await q("SELECT COUNT(*) FROM game_appearances WHERE game_id = :g", g=GAME)
        check("appearances: Anna, Otto, Fred, Ben, Carl, Dora, Ivy", ap[0][0] == 7, ap)

    print(f"\n{base.PASS} passed, {base.FAIL} failed")
    for f in base.FAILURES:
        print("  FAILED:", f)
    await base.engine.dispose()
    sys.exit(1 if base.FAIL else 0)


if __name__ == "__main__":
    asyncio.run(main())
