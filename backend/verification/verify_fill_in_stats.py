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
ANNA, BEN, CARL, DORA, OPPO, EMILY, FAYE = (uuid.uuid4() for _ in range(7))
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
             "batting": [{"participantId": G_OPP, "batOrder": 1, "runsScored": 50, "dismissalTypeId": 3, "dismissalType": "Caught"},
                         # The OTHER side's hidden junior: never ours, whatever a link says.
                         {"participantId": HIDDEN, "batOrder": 2, "runsScored": 99, "ballsFaced": 80, "dismissalTypeId": 2, "dismissalType": "Bowled"}],
             "bowling": [
                 {"participantId": G_ANNA, "oversBowled": 6, "maidensBowled": 1, "runsConceded": 20, "wicketsTaken": 1},
                 {"participantId": HIDDEN, "oversBowled": 3, "maidensBowled": 0, "runsConceded": 11, "wicketsTaken": 2},
                 {"participantId": G_FRED, "oversBowled": 7.2, "maidensBowled": 2, "runsConceded": 18, "wicketsTaken": 4, "wideBalls": 1, "noBalls": 0, "economy": "2.45"},
             ],
             "fielding": [{"participantId": G_FRED, "playerShortName": "F Fillin", "totalCatches": 2, "wicketKeeperCatches": 0, "runOuts": 1, "stumpings": 0},
                          {"participantId": HIDDEN, "playerShortName": "********", "totalCatches": 1, "wicketKeeperCatches": 0, "runOuts": 0, "stumpings": 0}]},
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
                              (EMILY, ORG, "Emily Ballantyne", None), (FAYE, ORG, "Faye Keeper", None),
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
        removed_cricketstatz_player_id TEXT, removed_player_grassroots_id TEXT, undone_at TIMESTAMPTZ)""",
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
        from app.services import fill_in_link_ddl
        for st in (getattr(fill_in_link_ddl, "STATEMENTS", []) + getattr(fill_in_link_ddl, "RECORD_STATEMENTS", [])
                   + getattr(fill_in_link_ddl, "NAME_STATEMENTS", []) + getattr(fill_in_link_ddl, "EXTRA_STATEMENTS", [])):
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
        await s.execute(text("INSERT INTO users (id, username, failed_login_count) VALUES (:i, 'verifier', 0)"), {"i": user.id})
        await s.commit()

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
        hid = sheet.get("hidden:1:7", {})
        check("the hidden junior is listed by batting spot (1:7), not by the shared id",
              hid.get("status") == "hidden" and hid.get("slot") == "1:7" and hid.get("name") == "********"
              and HIDDEN not in sheet, hid)
        check("...with their batting, and (only hidden player) the hidden bowling and catch, not the opposition's 99",
              [b.get("runs") for b in hid.get("batting") or []] == [1]
              and [w.get("wickets") for w in hid.get("bowling") or []] == [2]
              and (hid.get("fielding") or {}).get("catches") == 1, hid)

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

        print("\n— Link a hidden (********) player to Emily —")
        from app.services import fill_in_stats as _fis

        class fis:  # presence-safe: against the previous commit these do not exist and are reported
            @staticmethod
            async def reapply_in_sync(*a):
                fn = getattr(_fis, "reapply_in_sync", None)
                return await fn(*a) if fn else -1

            @staticmethod
            def _plan(*a):
                fn = getattr(_fis, "_plan", None)
                return fn(*a) if fn else "missing"

        async def link(**body):
            fn, req = getattr(admin, "fill_ins_link_hidden", None), getattr(admin, "FillInLinkRequest", None)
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

        async def emily_rows():
            return {
                "bat": await q("SELECT innings_number, runs, batting_position FROM batting_innings WHERE game_id = :g AND player_id = :p", g=GAME, p=EMILY),
                "bowl": await q("SELECT innings_number, wickets, runs FROM bowling_spells WHERE game_id = :g AND player_id = :p", g=GAME, p=EMILY),
                "field": await q("SELECT catches FROM fielding_stats WHERE game_id = :g AND player_id = :p", g=GAME, p=EMILY),
                "app": await q("SELECT 1 FROM game_appearances WHERE game_id = :g AND player_id = :p", g=GAME, p=EMILY),
            }

        r = await link(game_id=str(GAME), slot="1:3", player_id=str(EMILY))
        check("a spot where no hidden player batted is refused", r.get("error") == 404, r)
        r = await link(game_id=str(GAME), slot="1:7", player_id=str(ANNA))
        check("linking to a player already on the card is refused", r.get("error") == 409, r)
        before_all = await q("SELECT COUNT(*) FROM batting_innings")
        r = await link(game_id=str(GAME), slot="1:7", player_id=str(EMILY))
        check("Link succeeds", r.get("player_name") == "Emily Ballantyne" and r.get("link_id"), r)
        link_id = r.get("link_id")
        er = await emily_rows()
        check("Emily gets the 1 at seven", er["bat"] == [(1, 1, 7)], er)
        check("...the hidden 2/11 in their innings, and the catch", er["bowl"] == [(2, 2, 11)] and er["field"] == [(1,)], er)
        check("...and an appearance", bool(er["app"]), er)
        check("the opposition's hidden 99 is nobody's", not await q("SELECT 1 FROM batting_innings WHERE game_id = :g AND runs = 99", g=GAME))
        check("only Emily's one batting row was added", (await q("SELECT COUNT(*) FROM batting_innings"))[0][0] == before_all[0][0] + 1)
        lk = await q("SELECT player_id, innings_number, bat_order, row_ids->'batting', removed_at FROM fill_in_hidden_links WHERE id = :i", i=link_id)
        check("the link is kept with the ids it wrote", lk and lk[0][0] == EMILY and lk[0][1:3] == (1, 7)
              and len(lk[0][3]) == 1 and lk[0][4] is None, lk)
        check("an audit row is written", await q("SELECT 1 FROM audit_logs WHERE action = 'fill_in_hidden_linked'"))
        r = await look(str(GAME))
        hid = rows_of(r).get("hidden:1:7", {})
        check("the lookup reads the spot as linked to Emily", hid.get("status") == "linked" and hid.get("player_name") == "Emily Ballantyne", hid)
        r = await link(game_id=str(GAME), slot="1:7", player_id=str(CARL))
        check("a second link on the same spot is refused", r.get("error") == 409, r)
        _fl = getattr(admin, "fill_ins_links", None)
        lst = await _fl(db=s, _=user, club=club) if _fl else {"links": []}
        check("the links list shows it", [x["player_name"] for x in lst["links"]] == ["Emily Ballantyne"], lst)

        print("\n— A Full Rebuild puts the link back —")
        await s.execute(text("DELETE FROM batting_innings WHERE game_id = :g AND player_id = :p"), {"g": GAME, "p": EMILY})
        await s.execute(text("DELETE FROM bowling_spells WHERE game_id = :g AND player_id = :p"), {"g": GAME, "p": EMILY})
        await s.execute(text("DELETE FROM fielding_stats WHERE game_id = :g AND player_id = :p"), {"g": GAME, "p": EMILY})
        await s.execute(text("DELETE FROM game_appearances WHERE game_id = :g AND player_id = :p"), {"g": GAME, "p": EMILY})
        n = await fis.reapply_in_sync(s, ORG, GAME, card(GAME))
        await s.commit()
        er = await emily_rows()
        check("sync's re-apply stores Emily's rows again", n == 1 and er["bat"] == [(1, 1, 7)] and er["bowl"] == [(2, 2, 11)], (n, er))
        _ni = await q("SELECT row_ids->'batting' FROM fill_in_hidden_links WHERE id = :i", i=link_id or 0)
        new_ids = _ni[0][0] if _ni else None
        now_ids = [x[0] for x in await q("SELECT id FROM batting_innings WHERE game_id = :g AND player_id = :p", g=GAME, p=EMILY)]
        check("...and the link holds the new row ids", new_ids == now_ids, (new_ids, now_ids))
        n = await fis.reapply_in_sync(s, ORG, GAME, card(GAME))
        check("a second re-apply adds nothing", n == 0 and len((await emily_rows())["bat"]) == 1)
        named = card(GAME)
        named["innings"][0]["batting"][6] = {**named["innings"][0]["batting"][6], "participantId": str(uuid.uuid4()), "playerShortName": "E Ballantyne"}
        named["teams"][0]["players"][6] = {"participantId": named["innings"][0]["batting"][6]["participantId"], "displayName": "Emily Ballantyne"}
        plan = fis._plan(named, named["teams"][0], 1, 7)
        check("once the card names whoever batted at seven, the link takes nothing", plan is None, plan)
        plan_hidden = fis._plan(card(GAME), card(GAME)["teams"][0], 1, 7)
        check("...while the hidden card still gives that spot a plan", isinstance(plan_hidden, dict), plan_hidden)

        print("\n— Two hidden players: only the batting is anyone's —")
        two = card(GAME)
        two["teams"][0]["players"].append({"participantId": HIDDEN, "displayName": "********"})
        two["innings"][0]["batting"].append({"participantId": HIDDEN, "batOrder": 8, "runsScored": 4, "dismissalTypeId": 2, "dismissalType": "Bowled"})
        plan = fis._plan(two, two["teams"][0], 1, 8)
        took = ({n: (len(t["batting"]), len(t["bowling"]), len(t["fielding"])) for n, t in plan.get("take", {}).items()}
                if isinstance(plan, dict) else {})
        check("the spot at eight takes its batting row and no hidden bowling or catch", isinstance(plan, dict) and not plan["only_hidden"]
              and sum(v[0] for v in took.values()) == 1 and sum(v[1] + v[2] for v in took.values()) == 0, took)

        print("\n— A merge carries the link —")
        from app.routers.admin import _merge_players_core
        await _merge_players_core(s, FAYE, EMILY, ORG, user)
        lk = await q("SELECT player_id FROM fill_in_hidden_links WHERE id = :i", i=link_id)
        check("merging Emily into another record moves the link with her", lk == [(FAYE,)], lk)
        from app.routers.admin import undo_merge, UndoMergeRequest
        mids = await q("SELECT id FROM merge_logs WHERE keep_player_id = :k AND undone_at IS NULL", k=FAYE)
        if mids:
            await undo_merge(UndoMergeRequest(merge_log_id=mids[0][0], org_id=str(ORG)), db=s, current_user=user)
        lk = await q("SELECT player_id FROM fill_in_hidden_links WHERE id = :i", i=link_id)
        check("...and undoing the merge moves it back", lk == [(EMILY,)], lk)

        print("\n— The match page: ******** until an admin shows the name —")
        from app.routers import games as games_router
        # Sync kept the hidden player's catch under ******** with no id.
        await s.execute(text("INSERT INTO fielding_stats (game_id, player_id, player_name, catches, catches_wk, run_outs, stumpings) "
                             "VALUES (:g, NULL, '********', 1, 0, 0, 0)"), {"g": GAME})
        await s.commit()

        async def page(viewer=None):
            try:
                return await games_router.get_scorecard(game_id=str(GAME), db=s, viewer=viewer, org_param=None)
            except Exception as e:  # noqa: BLE001
                await s.rollback()
                return {"error": f"{type(e).__name__}: {str(e)[:300]}"}

        def seven(pg):
            return next((r for r in pg.get("batting") or [] if r.get("innings_number") == 1 and r.get("batting_position") == 7), {})

        def hid_bowl(pg):
            return next((r for r in pg.get("bowling") or [] if r.get("wickets") == 2 and r.get("runs") == 11), {})

        def field_names(pg):
            return sorted((r.get("player_name") or "") for r in pg.get("fielding") or [] if (r.get("catches") or 0) == 1)

        async def show(on):
            fn, req = getattr(admin, "fill_ins_link_show_name", None), getattr(admin, "FillInShowNameRequest", None)
            if fn is None or req is None:
                return {"error": "missing route"}
            try:
                return await fn(link_id=link_id, body=req(show=on), db=s, current_user=user, club=club)
            except HTTPException as e:
                await s.rollback()
                return {"error": e.status_code, "detail": e.detail}

        async def game_links():
            fn = getattr(admin, "fill_ins_game_links", None)
            return (await fn(game_id=str(GAME), db=s, _=user, club=club))["links"] if fn else []

        pg = await page()
        check("the page builds", "error" not in pg, pg)
        check("default: the spot at seven reads ********, unlinked", seven(pg).get("player_name") == "********"
              and not seven(pg).get("player_id"), seven(pg))
        check("default: the hidden 2/11 reads ********", hid_bowl(pg).get("player_name") == "********", hid_bowl(pg))
        check("default: the catch reads ******** once, never Emily's name", field_names(pg) == ["********"], field_names(pg))
        gl = await game_links()
        check("the admin panel lists the link with the name off", [(x.get("player_name"), x.get("show_name")) for x in gl]
              == [("Emily Ballantyne", False)], gl)

        r = await show(True)
        check("Show name is saved", r.get("show_name") is True, r)
        check("...and audited", await q("SELECT 1 FROM audit_logs WHERE action = 'fill_in_hidden_name_shown'"))
        _fr = getattr(admin, "fill_ins_records", None)
        _recs = (await _fr(db=s, _=user, club=club))["records"] if _fr else []
        _hid = next((x for x in _recs if x.get("source") == "hidden"), {})
        _add = next((x for x in _recs if x.get("source") == "add"), {})
        check("Manual Entries' record carries the switch: on, and can be shown",
              _hid.get("show_name") is True and _hid.get("privacy_hidden") is False, _hid)
        check("...and an add carries none", "show_name" in _add and _add.get("show_name") is None, _add)
        pg = await page()
        check("shown: seven reads Emily, linked to her profile", seven(pg).get("player_name") == "Emily Ballantyne"
              and seven(pg).get("player_id") == str(EMILY) and not seven(pg).get("is_redacted"), seven(pg))
        check("shown: the hidden 2/11 is hers", hid_bowl(pg).get("player_name") == "Emily Ballantyne", hid_bowl(pg))
        check("shown: the catch is hers, once", field_names(pg) == ["Emily Ballantyne"], field_names(pg))
        opp99 = next((x for x in [*(pg.get("opp_batting") or []), *(pg.get("batting") or [])] if x.get("runs") == 99), {})
        check("the other side's hidden 99 stays hidden", opp99.get("player_name") == "********" and not opp99.get("player_id"), opp99)
        alt = card(GAME)
        alt["innings"][0]["bowling"].append({"participantId": HIDDEN, "oversBowled": 5, "maidensBowled": 0, "runsConceded": 40, "wicketsTaken": 0})
        saved_card, cards[str(GAME)] = cards[str(GAME)], alt
        pg2 = await page()
        cards[str(GAME)] = saved_card
        their_bowler = next((x for x in [*(pg2.get("bowling") or []), *(pg2.get("opp_bowling") or [])] if x.get("runs") == 40), {})
        check("...and so does a hidden bowler of theirs (0/40 while we batted)", their_bowler.get("player_name") == "********"
              and seven(pg2).get("player_name") == "Emily Ballantyne", their_bowler)
        check("the other named players are unchanged", next((x for x in pg.get("batting") or [] if x.get("batting_position") == 1), {})
              .get("player_name") == "Anna Allrounder")

        await s.execute(text("UPDATE players SET is_public = false WHERE id = :p"), {"p": EMILY})
        await s.commit()
        pg = await page()
        check("a visitor who may not see a private player still reads ********", seven(pg).get("player_name") == "********", seven(pg))
        await s.execute(text("UPDATE players SET is_public = true WHERE id = :p"), {"p": EMILY})
        await s.execute(text("UPDATE players SET privacy_hidden_at = NOW() WHERE id = :p"), {"p": EMILY})
        await s.commit()
        pg = await page()
        check("a person who asked to be hidden is never named, switch on or not",
              seven(pg).get("player_name") == "********" and "Emily Ballantyne" not in str(pg), seven(pg))
        gl = await game_links()
        check("...the admin panel says so and does not send the name",
              gl and gl[0].get("privacy_hidden") is True and gl[0].get("player_name") is None, gl)
        try:  # the column is new: against the previous commit this is reported, not crashed on
            await s.execute(text("UPDATE fill_in_hidden_links SET show_name = false WHERE id = :i"), {"i": link_id or 0})
            await s.commit()
        except Exception:  # noqa: BLE001
            await s.rollback()
        r = await show(True)
        check("...and Show name is refused for them", r.get("error") == 409 and (r.get("detail") or {}).get("code") == "privacy_hidden", r)
        await s.execute(text("UPDATE players SET privacy_hidden_at = NULL WHERE id = :p"), {"p": EMILY})
        await s.commit()

        r = await show(True)
        saved = cards[str(GAME)]
        cards[str(GAME)] = None  # Cricket Australia down: the page falls back to the stored rows
        pg = await page()
        check("card unavailable, shown: Emily's stored batting reads her name", seven(pg).get("player_name") == "Emily Ballantyne", seven(pg))
        r = await show(False)
        pg = await page()
        check("card unavailable, hidden: her stored rows read ********",
              seven(pg).get("player_name") == "********" and hid_bowl(pg).get("player_name") == "********"
              and "Emily Ballantyne" not in str(pg), (seven(pg), hid_bowl(pg)))
        cards[str(GAME)] = saved
        pg = await page()
        check("Hide name puts ******** back", seven(pg).get("player_name") == "********" and "Emily Ballantyne" not in str(pg), seven(pg))
        await s.execute(text("DELETE FROM fielding_stats WHERE game_id = :g AND player_id IS NULL AND player_name = '********'"), {"g": GAME})
        await s.commit()

        print("\n— Remove the link (she registered) —")
        others = await others_snapshot()
        fred_before = await q("SELECT COUNT(*) FROM batting_innings WHERE player_id = :p", p=uuid.UUID(G_FRED))
        fn = getattr(admin, "fill_ins_link_remove", None)
        try:
            r = await fn(link_id=link_id, db=s, current_user=user, club=club) if fn and link_id else {"error": "missing route or link"}
        except Exception as e:  # noqa: BLE001
            await s.rollback()
            r = {"error": f"{type(e).__name__}: {str(e)[:200]}"}
        check("Remove succeeds", (r.get("removed") or {}).get("batting") == 1, r)
        er = await emily_rows()
        check("Emily's rows from the link are gone, appearance too", not er["bat"] and not er["bowl"] and not er["field"] and not er["app"], er)
        lk = await q("SELECT removed_at IS NOT NULL FROM fill_in_hidden_links WHERE id = :i", i=link_id)
        check("the link is kept, marked removed", lk == [(True,)], lk)
        check("nobody else's rows moved", await others_snapshot() == others
              and await q("SELECT COUNT(*) FROM batting_innings WHERE player_id = :p", p=uuid.UUID(G_FRED)) == fred_before)
        n = await fis.reapply_in_sync(s, ORG, GAME, card(GAME))
        check("a removed link is not re-applied by sync", n == 0 and not (await emily_rows())["bat"])
        r = await look(str(GAME))
        check("the spot reads hidden again", rows_of(r).get("hidden:1:7", {}).get("status") == "hidden")

        print("\n— The record Manual Entries lists —")
        fr = getattr(admin, "fill_ins_records", None)
        recs = (await fr(db=s, _=user, club=club))["records"] if fr else []
        by = {(x["source"], x["sheet_name"]): x for x in recs}
        check("every add and the hidden link is recorded (Fred, Ben, Gus, Holly, Ivy, hidden)", len(recs) == 6,
              [(x["source"], x["sheet_name"], x["kind"]) for x in recs])
        fred_r = by.get(("add", "Fred Fillin"), {})
        check("Fred: a new player, with his rows counted", fred_r.get("kind") == "new" and fred_r.get("player_id") == G_FRED
              and (fred_r.get("added") or {}).get("batting") == 1 and fred_r.get("by") == "verifier", fred_r)
        check("Ben: a held player's missing rows", by.get(("add", "Ben Batter"), {}).get("kind") == "attached", by.get(("add", "Ben Batter")))
        gus_r = by.get(("add", "Gus Guest"), {})
        check("Gus: added to Carl, the record follows the merge", gus_r.get("kind") == "linked"
              and gus_r.get("player_id") == str(CARL) and gus_r.get("player_name") == "Carl Regular", gus_r)
        check("Ivy (Claim on the match page) is recorded", by.get(("add", "Ivy Ink"), {}).get("kind") == "new", by.get(("add", "Ivy Ink")))
        hid_r = by.get(("hidden", "********"), {})
        check("the hidden link is listed, marked removed, with its spot", hid_r.get("removed_at") and hid_r.get("bat_order") == 7
              and hid_r.get("player_name") == "Emily Ballantyne", hid_r)
        check("each record carries its game", all(x.get("home_team") == US and x.get("played_at") == DAY.isoformat() for x in recs),
              [(x.get("home_team"), x.get("played_at")) for x in recs])

        print("\n— Adds made before the record existed come in once from the activity log —")
        from app.services import fill_in_link_ddl as fld
        old_guid = str(uuid.uuid4())
        await s.execute(text("""INSERT INTO audit_logs (org_id, user_id, action, target_type, target_id, details)
            VALUES (:o, :u, 'fill_in_stats_added', 'game', :g, CAST(:d AS JSONB))"""),
            {"o": ORG, "u": user.id, "g": str(GAME),
             "d": '{"participant_id": "%s", "sheet_name": "Old Add", "player_id": "%s", "linked_to": null, "added": {"batting": 1}}' % (old_guid, BEN)})
        await s.commit()
        for _ in range(2):
            for st in getattr(fld, "RECORD_STATEMENTS", []):
                await s.execute(text(st))
            await s.commit()
        old_rows = await q("SELECT kind, player_id FROM fill_in_additions WHERE participant_id = :p", p=old_guid)
        check("the logged add is filled in once, even run twice", old_rows == [("new", BEN)], old_rows)
        n_after = (await q("SELECT COUNT(*) FROM fill_in_additions"))[0][0] if old_rows else -1
        check("...and the adds already recorded are not doubled", n_after == 6, n_after)

        print("\n— A hidden player who did not bat: fielded, bowled, or only played —")
        HANNA, IAN, JO = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        G_ONE, G_TWO = uuid.uuid4(), uuid.uuid4()
        for pid, nm in ((HANNA, "Hanna Field"), (IAN, "Ian Bowl"), (JO, "Jo Bat")):
            await s.execute(text("INSERT INTO players (id, organisation_id, name) VALUES (:i, :o, :n)"), {"i": pid, "o": ORG, "n": nm})
        for gid in (G_ONE, G_TWO):
            await s.execute(text("INSERT INTO games (id, grade_id, played_at, home_team, away_team, result, match_format) "
                                 "VALUES (:i, :g, :d, :h, :a, 'WIN', 'One Day')"), {"i": gid, "g": GRADE, "d": date(2026, 12, 5), "h": US, "a": THEM})
            await s.execute(text("INSERT INTO game_appearances (game_id, player_id, team_name) VALUES (:g, :p, :t)"), {"g": gid, "p": ANNA, "t": US})
            await s.execute(text("INSERT INTO batting_innings (game_id, player_id, innings_number, batting_position, runs, balls, not_out, did_not_bat) "
                                 "VALUES (:g, :p, 1, 1, 30, 40, false, false)"), {"g": gid, "p": ANNA})
        await s.commit()

        def mini(gid, hidden_on_sheet, hidden_bat, hidden_bowl, hidden_field):
            return {"id": str(gid), "teams": [
                {"id": "t1", "displayName": US, "owningOrganisation": {"id": str(ORG)},
                 "players": [{"participantId": G_ANNA, "displayName": "Anna Allrounder"}]
                            + [{"participantId": HIDDEN, "displayName": "********"} for _ in range(hidden_on_sheet)]},
                {"id": "t2", "displayName": THEM, "owningOrganisation": {"id": str(OTHER)},
                 "players": [{"participantId": G_OPP, "displayName": "Otto Opp"}]}],
                "innings": [
                    {"inningsOrder": 1, "batting": [{"participantId": G_ANNA, "batOrder": 1, "runsScored": 30, "ballsFaced": 40, "dismissalTypeId": 2, "dismissalType": "Bowled"}]
                        + [{"participantId": HIDDEN, "batOrder": o, "runsScored": r, "ballsFaced": r + 2, "dismissalTypeId": 2, "dismissalType": "Bowled"} for o, r in hidden_bat],
                     "bowling": [{"participantId": G_OPP, "oversBowled": 10, "maidensBowled": 0, "runsConceded": 40, "wicketsTaken": 2}], "fielding": []},
                    {"inningsOrder": 2, "batting": [{"participantId": G_OPP, "batOrder": 1, "runsScored": 20, "dismissalTypeId": 3, "dismissalType": "Caught"}],
                     "bowling": [{"participantId": G_ANNA, "oversBowled": 6, "maidensBowled": 0, "runsConceded": 25, "wicketsTaken": 1}]
                        + [{"participantId": HIDDEN, "oversBowled": o, "maidensBowled": m, "runsConceded": r, "wicketsTaken": w} for o, m, r, w in hidden_bowl],
                     "fielding": [{"participantId": HIDDEN, "playerShortName": "********", "totalCatches": c, "wicketKeeperCatches": 0, "runOuts": 0, "stumpings": 0}
                                  for c in hidden_field]},
                ]}

        # ONE hidden player, who did not bat: bowled 4-1-9-3 and took 2 catches.
        cards[str(G_ONE)] = mini(G_ONE, 1, [], [(4, 1, 9, 3)], [2])
        r = await look(str(G_ONE))
        hid = rows_of(r).get("hidden:0:1", {})
        check("the lookup lists a hidden player who did not bat, linkable", hid.get("slot") == "0:1" and hid.get("did_not_bat") is True
              and hid.get("status") == "hidden", rows_of(r))
        check("...with their bowling and catches", hid.get("only_hidden") is True and hid.get("bowling") and
              (hid.get("fielding") or {}).get("catches") == 2, hid)
        r = await link(game_id=str(G_ONE), slot="0:1", player_id=str(HANNA))
        check("Link succeeds for the non-batter", r.get("player_name") == "Hanna Field", r)
        one_link = r.get("link_id")
        hr = {"bat": await q("SELECT 1 FROM batting_innings WHERE game_id = :g AND player_id = :p", g=G_ONE, p=HANNA),
              "bowl": await q("SELECT innings_number, overs, runs, wickets FROM bowling_spells WHERE game_id = :g AND player_id = :p", g=G_ONE, p=HANNA),
              "field": await q("SELECT catches FROM fielding_stats WHERE game_id = :g AND player_id = :p", g=G_ONE, p=HANNA),
              "app": await q("SELECT 1 FROM game_appearances WHERE game_id = :g AND player_id = :p", g=G_ONE, p=HANNA)}
        check("Hanna gets the game played, the 3/9 and the 2 catches, and no batting",
              hr["app"] and not hr["bat"] and [(x[0], float(x[1]), x[2], x[3]) for x in hr["bowl"]] == [(2, 4.0, 9, 3)]
              and hr["field"] == [(2,)], hr)
        r = await link(game_id=str(G_ONE), slot="0:2", player_id=str(JO))
        check("a second non-batter the card does not have is refused", r.get("error") == 404, r)
        await s.execute(text("UPDATE fill_in_hidden_links SET show_name = true WHERE id = :i"), {"i": one_link or 0})
        await s.commit()
        pg1 = await games_router.get_scorecard(game_id=str(G_ONE), db=s, viewer=None, org_param=None)
        hb = next((x for x in pg1.get("bowling") or [] if x.get("wickets") == 3), {})
        check("shown: the hidden 3/9 reads Hanna", hb.get("player_name") == "Hanna Field" and hb.get("player_id") == str(HANNA), hb)
        dnb = next((x for x in pg1.get("batting") or [] if x.get("did_not_bat")), {})
        check("shown: the ******** did-not-bat line reads Hanna", dnb.get("player_name") == "Hanna Field", pg1.get("batting"))
        n = await fis.reapply_in_sync(s, ORG, G_ONE, cards[str(G_ONE)])
        check("a re-apply after the rows exist adds nothing", n == 0)

        # TWO hidden players: one batted at 7, one did not. Two hidden bowling lines and a hidden catch.
        cards[str(G_TWO)] = mini(G_TWO, 2, [(7, 11)], [(2, 0, 15, 1), (5, 1, 12, 3)], [1])
        r = await look(str(G_TWO))
        rows2 = rows_of(r)
        bat7, nob = rows2.get("hidden:1:7", {}), rows2.get("hidden:0:1", {})
        check("two hidden players: the batter at seven and the one who did not bat are both listed",
              bat7.get("slot") == "1:7" and nob.get("slot") == "0:1" and not nob.get("only_hidden"), list(rows2))
        ch = [c.get("key") for c in nob.get("extra_choices") or []]
        check("...with the hidden bowling and fielding lines to pick from", ch == ["bowling:2:1", "bowling:2:2", "fielding:2:1"], ch)
        check("...labelled by their figures", [c.get("label") for c in nob.get("extra_choices") or []]
              == ["Bowling 2-0-15-1", "Bowling 5-1-12-3", "Fielding 1 catch"], nob.get("extra_choices"))

        async def link_x(**body):
            req = getattr(admin, "FillInLinkRequest", None)
            if req is None or "extras" not in getattr(req, "model_fields", {}):
                return {"error": "no extras on the request"}
            return await link(**body)

        r = await link_x(game_id=str(G_TWO), slot="0:1", player_id=str(IAN), extras=["bowling:2:9"])
        check("a line that is not on the card is refused", r.get("error") == 404, r)
        r = await link_x(game_id=str(G_TWO), slot="0:1", player_id=str(IAN), extras=["bowling:2:2", "fielding:2:1"])
        check("Ian (did not bat) linked with the 3/12 and the catch", r.get("player_name") == "Ian Bowl", r)
        ib = await q("SELECT overs, runs, wickets FROM bowling_spells WHERE game_id = :g AND player_id = :p", g=G_TWO, p=IAN)
        check("...Ian gets exactly the 5-1-12-3, the catch and the game, no batting",
              [(float(a), b, c) for a, b, c in ib] == [(5.0, 12, 3)]
              and await q("SELECT catches FROM fielding_stats WHERE game_id = :g AND player_id = :p", g=G_TWO, p=IAN) == [(1,)]
              and await q("SELECT 1 FROM game_appearances WHERE game_id = :g AND player_id = :p", g=G_TWO, p=IAN)
              and not await q("SELECT 1 FROM batting_innings WHERE game_id = :g AND player_id = :p", g=G_TWO, p=IAN), ib)
        r = await link_x(game_id=str(G_TWO), slot="1:7", player_id=str(JO), extras=["bowling:2:2"])
        check("a line another link holds is refused", r.get("error") == 409, r)
        r = await link_x(game_id=str(G_TWO), slot="1:7", player_id=str(JO), extras=["bowling:2:1"])
        check("Jo (batted seven) linked with the 1/15", r.get("player_name") == "Jo Bat", r)
        jb = await q("SELECT runs FROM batting_innings WHERE game_id = :g AND player_id = :p", g=G_TWO, p=JO)
        jw = await q("SELECT runs, wickets FROM bowling_spells WHERE game_id = :g AND player_id = :p", g=G_TWO, p=JO)
        check("...Jo gets the 11 and the 1/15 only", jb == [(11,)] and jw == [(15, 1)], (jb, jw))
        lk2 = rows_of(await look(str(G_TWO))).get("hidden:1:7", {})
        check("the lookup shows each link's own lines and marks the others taken",
              lk2.get("extras") == ["bowling:2:1"] and [c["taken"] for c in lk2.get("extra_choices") or []] == [False, True, True], lk2)
        await s.execute(text("UPDATE fill_in_hidden_links SET show_name = true WHERE game_id = :g"), {"g": G_TWO})
        await s.commit()
        pg2 = await games_router.get_scorecard(game_id=str(G_TWO), db=s, viewer=None, org_param=None)
        by_w = {x.get("wickets"): x.get("player_name") for x in pg2.get("bowling") or [] if x.get("runs") in (12, 15)}
        check("shown: each hidden bowling line reads the right player", by_w == {3: "Ian Bowl", 1: "Jo Bat"}, by_w)
        b7 = next((x for x in pg2.get("batting") or [] if x.get("batting_position") == 7), {})
        check("shown: seven reads Jo", b7.get("player_name") == "Jo Bat", b7)
        await s.execute(text("DELETE FROM batting_innings WHERE game_id = :g AND player_id IN (:a, :b)"), {"g": G_TWO, "a": IAN, "b": JO})
        await s.execute(text("DELETE FROM bowling_spells WHERE game_id = :g AND player_id IN (:a, :b)"), {"g": G_TWO, "a": IAN, "b": JO})
        await s.execute(text("DELETE FROM fielding_stats WHERE game_id = :g AND player_id IN (:a, :b)"), {"g": G_TWO, "a": IAN, "b": JO})
        await s.execute(text("DELETE FROM game_appearances WHERE game_id = :g AND player_id IN (:a, :b)"), {"g": G_TWO, "a": IAN, "b": JO})
        n = await fis.reapply_in_sync(s, ORG, G_TWO, cards[str(G_TWO)])
        await s.commit()
        ib = await q("SELECT runs, wickets FROM bowling_spells WHERE game_id = :g AND player_id = :p", g=G_TWO, p=IAN)
        jw = await q("SELECT runs, wickets FROM bowling_spells WHERE game_id = :g AND player_id = :p", g=G_TWO, p=JO)
        check("a Full Rebuild puts each player's picked lines back on them", n == 2 and ib == [(12, 3)] and jw == [(15, 1)], (n, ib, jw))
        fn = getattr(admin, "fill_ins_link_remove", None)
        ian_link = (await q("SELECT id FROM fill_in_hidden_links WHERE game_id = :g AND player_id = :p", g=G_TWO, p=IAN))
        if fn and ian_link:
            await fn(link_id=ian_link[0][0], db=s, current_user=user, club=club)
        check("Remove takes Ian's lines and game off, Jo's stay",
              not await q("SELECT 1 FROM bowling_spells WHERE game_id = :g AND player_id = :p", g=G_TWO, p=IAN)
              and not await q("SELECT 1 FROM game_appearances WHERE game_id = :g AND player_id = :p", g=G_TWO, p=IAN)
              and await q("SELECT runs FROM bowling_spells WHERE game_id = :g AND player_id = :p", g=G_TWO, p=JO) == [(15,)])

        print("\n— A hidden line already counted on a held player is not a second hidden player —")
        # Reported (Applecross 3rd XI, 4 Nov 2023): the sheet had two ********. One was Glenn Coppin,
        # whose 16 (55) at three and 1/23 the stored game already held; the other, Ieuan, did not
        # bat and bowled 1-0-1-1. The screen read two unknown hidden players, so linking Ieuan took
        # only his batting spot and his bowling waited for a tick nobody knew to make.
        GLENN, IEUAN, PAT = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        G_AX = uuid.uuid4()
        for pid, nm in ((GLENN, "Coppin, Glenn"), (IEUAN, "O'Donohue, Ieuan"), (PAT, "Paterson, William")):
            await s.execute(text("INSERT INTO players (id, organisation_id, name) VALUES (:i, :o, :n)"), {"i": pid, "o": ORG, "n": nm})
        G_PAT = str(uuid.uuid4())
        await s.execute(text("UPDATE players SET grassroots_id = :g WHERE id = :i"), {"g": G_PAT, "i": PAT})
        await s.execute(text("INSERT INTO games (id, grade_id, played_at, home_team, away_team, result, match_format) "
                             "VALUES (:i, :g, :d, :h, :a, 'WIN', 'Two Day')"), {"i": G_AX, "g": GRADE, "d": date(2023, 11, 4), "h": THEM, "a": US})
        # What sync already stored: Paterson (named on the sheet) and Glenn (CA now hides him).
        for pid in (PAT, GLENN):
            await s.execute(text("INSERT INTO game_appearances (game_id, player_id, team_name) VALUES (:g, :p, :t)"), {"g": G_AX, "p": pid, "t": US})
        await s.execute(text("INSERT INTO batting_innings (game_id, player_id, innings_number, batting_position, runs, balls, not_out, did_not_bat) "
                             "VALUES (:g, :p, 2, 6, 18, 106, true, false)"), {"g": G_AX, "p": PAT})
        await s.execute(text("INSERT INTO batting_innings (game_id, player_id, innings_number, batting_position, runs, balls, not_out, did_not_bat) "
                             "VALUES (:g, :p, 2, 3, 16, 55, false, false)"), {"g": G_AX, "p": GLENN})
        await s.execute(text("INSERT INTO bowling_spells (game_id, player_id, innings_number, overs, maidens, runs, wickets) "
                             "VALUES (:g, :p, 1, 4, 0, 23, 1)"), {"g": G_AX, "p": GLENN})
        await s.commit()

        def ax_card(glenn_named_row=True):
            return {"id": str(G_AX), "teams": [
                {"id": "t2", "displayName": THEM, "owningOrganisation": {"id": str(OTHER)},
                 "players": [{"participantId": G_OPP, "displayName": "Otto Opp"}]},
                {"id": "t1", "displayName": US, "owningOrganisation": {"id": str(ORG)},
                 "players": [{"participantId": G_PAT, "displayName": "William Paterson"},
                             {"participantId": HIDDEN, "displayName": "********"},
                             {"participantId": HIDDEN, "displayName": "********"}]}],
                "innings": [
                    {"inningsOrder": 1, "battingTeamId": "t2",
                     "batting": [{"participantId": G_OPP, "batOrder": 1, "runsScored": 118, "ballsFaced": 300, "dismissalTypeId": 2, "dismissalType": "Bowled"}],
                     "bowling": [{"participantId": HIDDEN, "playerShortName": "G Coppin" if glenn_named_row else "********",
                                  "oversBowled": 4, "maidensBowled": 0, "runsConceded": 23, "wicketsTaken": 1},
                                 {"participantId": HIDDEN, "playerShortName": "********", "oversBowled": 1, "maidensBowled": 0, "runsConceded": 1, "wicketsTaken": 1}],
                     "fielding": []},
                    {"inningsOrder": 2, "battingTeamId": "t1",
                     "batting": [{"participantId": HIDDEN, "playerShortName": "G Coppin" if glenn_named_row else "********",
                                  "batOrder": 3, "runsScored": 16, "ballsFaced": 55, "dismissalTypeId": 3, "dismissalType": "Caught"},
                                 {"participantId": G_PAT, "batOrder": 6, "runsScored": 18, "ballsFaced": 106, "dismissalTypeId": 1, "dismissalType": "Not Out"},
                                 {"participantId": HIDDEN, "playerShortName": "********", "batOrder": 10, "dismissalTypeId": 0, "dismissalType": ""}],
                     "bowling": [{"participantId": G_OPP, "oversBowled": 20, "maidensBowled": 5, "runsConceded": 40, "wicketsTaken": 6}],
                     "fielding": []},
                ]}

        for variant, named_row in (("CA names Glenn's row", True), ("CA hides Glenn's row too", False)):
            cards[str(G_AX)] = ax_card(named_row)
            ax = rows_of(await look(str(G_AX)))
            h10, h3 = ax.get("hidden:2:10", {}), ax.get("hidden:2:3")
            check(f"{variant}: Glenn's counted spot at three is not offered as a hidden player", h3 is None, list(ax))
            check(f"{variant}: the spot at ten is the side's only hidden player, nothing to tick",
                  h10.get("only_hidden") is True and not h10.get("extra_choices"), h10)
            check(f"{variant}: ...and it shows the 1-0-1-1 it will take, not Glenn's 4-0-23-1",
                  [(b.get("overs"), b.get("runs"), b.get("wickets")) for b in h10.get("bowling") or []] == [(1, 1, 1)], h10.get("bowling"))

        glenn_before = await q("SELECT 'bat', innings_number, runs FROM batting_innings WHERE game_id = :g AND player_id = :p "
                               "UNION ALL SELECT 'bowl', innings_number, runs FROM bowling_spells WHERE game_id = :g AND player_id = :p "
                               "ORDER BY 1", g=G_AX, p=GLENN)
        r = await link(game_id=str(G_AX), slot="2:10", player_id=str(IEUAN))
        check("Link Ieuan at ten with nothing ticked", r.get("player_name") == "O'Donohue, Ieuan", r)

        async def ieuan_rows():
            return {"app": bool(await q("SELECT 1 FROM game_appearances WHERE game_id = :g AND player_id = :p", g=G_AX, p=IEUAN)),
                    "bat": [(a, bool(b)) for a, b in await q("SELECT batting_position, did_not_bat FROM batting_innings WHERE game_id = :g AND player_id = :p", g=G_AX, p=IEUAN)],
                    "bowl": [(a, float(b), c, d) for a, b, c, d in await q(
                        "SELECT innings_number, overs, runs, wickets FROM bowling_spells WHERE game_id = :g AND player_id = :p", g=G_AX, p=IEUAN)]}
        ir = await ieuan_rows()
        # A did-not-bat line stores no batting row (`attach` skips dismissalTypeId 0): the game counts.
        check("...Ieuan gets the game AND the 1-0-1-1",
              ir == {"app": True, "bat": [], "bowl": [(1, 1.0, 1, 1)]}, ir)
        glenn_after = await q("SELECT 'bat', innings_number, runs FROM batting_innings WHERE game_id = :g AND player_id = :p "
                              "UNION ALL SELECT 'bowl', innings_number, runs FROM bowling_spells WHERE game_id = :g AND player_id = :p "
                              "ORDER BY 1", g=G_AX, p=GLENN)
        check("...Glenn's rows are untouched and nothing of his moved to Ieuan", glenn_after == glenn_before and len(glenn_before) == 2, glenn_after)
        ax = rows_of(await look(str(G_AX)))
        check("the lookup then reads ten as linked to Ieuan, still the only hidden player",
              ax.get("hidden:2:10", {}).get("status") == "linked" and ax["hidden:2:10"].get("only_hidden") is True
              and "hidden:2:3" not in ax, ax.get("hidden:2:10"))
        for t in ("batting_innings", "bowling_spells", "fielding_stats", "game_appearances"):
            await s.execute(text(f"DELETE FROM {t} WHERE game_id = :g AND player_id = :p"), {"g": G_AX, "p": IEUAN})
        await s.commit()
        n = await fis.reapply_in_sync(s, ORG, G_AX, cards[str(G_AX)])
        await s.commit()
        check("a Full Rebuild puts Ieuan's bowling back with his spot", n == 1 and ir["bowl"] and await ieuan_rows() == ir, (n, await ieuan_rows()))

        # Glenn's stored rows gone (nothing explains the spot at three): back to two unknown hidden
        # players, and the bowling is the club's to pick, never guessed.
        G_AX2 = uuid.uuid4()
        await s.execute(text("INSERT INTO games (id, grade_id, played_at, home_team, away_team, result, match_format) "
                             "VALUES (:i, :g, :d, :h, :a, 'WIN', 'Two Day')"), {"i": G_AX2, "g": GRADE, "d": date(2023, 11, 11), "h": THEM, "a": US})
        await s.execute(text("INSERT INTO game_appearances (game_id, player_id, team_name) VALUES (:g, :p, :t)"), {"g": G_AX2, "p": PAT, "t": US})
        await s.commit()
        c2 = ax_card(False)
        c2["id"] = str(G_AX2)
        cards[str(G_AX2)] = c2
        ax2 = rows_of(await look(str(G_AX2)))
        check("with nothing stored for the spot at three, both hidden spots are listed and the bowling waits for a tick",
              set(k for k in ax2 if k.startswith("hidden:")) == {"hidden:2:3", "hidden:2:10"}
              and ax2["hidden:2:10"].get("only_hidden") is False and len(ax2["hidden:2:10"].get("extra_choices") or []) == 2, ax2.get("hidden:2:10"))

    print(f"\n{base.PASS} passed, {base.FAIL} failed")
    for f in base.FAILURES:
        print("  FAILED:", f)
    await base.engine.dispose()
    sys.exit(1 if base.FAIL else 0)


if __name__ == "__main__":
    asyncio.run(main())
