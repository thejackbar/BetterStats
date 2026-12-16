"""Substitute fielders: a reason of their own, a club setting for whether they count, a game found from its
scorecard link; and Teammates no longer counting a game a player was dropped from.

Reported off Applecross: Tristram Fletcher reads 318 games against Play Cricket's 315. He was a substitute
fielder once (a T20 in 2009/10, one catch); Play Cricket does not count that game, Cricket Australia's
scorecard has no sub marker, so BetterCricket did. Separately, the Teammates panel counted games where a
player was picked and then taken off the final team sheet.

Reuses the Piara Waters seed from verify_game_exclusions.py (the SUB player: three games played and a final
where their only line is a catch). Every figure is read through the shipped route bodies and services with
the production views, against a real Postgres. Run this same file against the previous commit as the
control: the new reason, the setting and the link lookup are reported absent, and the teammates checks fail
on exactly the reported behaviour.

Run:
  DATABASE_URL=postgresql+asyncpg://postgres@/betterstats_verify?host=/tmp&port=5439 \\
  python verification/verify_sub_fielder_and_teammates.py
"""
from __future__ import annotations

import asyncio
import uuid
from datetime import date

from sqlalchemy import text

import verify_game_exclusions as base
from verify_game_exclusions import (GAMES, ORG, P, Session, as_admin, check, engine, everywhere, finish,
                                    gx_routes, header, seed)
from verify_board_games_match_profile import build_schema
from app.services import fees as fees_svc
from app.services import iq_teammates
from app.services import superseded_ddl
from app.services.game_exclusion_ddl import STATEMENTS as GX_DDL
from app.routers import club_admin
from app.models.db import Organisation, User


async def setup() -> None:
    await build_schema()
    async with engine.begin() as conn:
        await conn.execute(text("ALTER TABLE games ADD COLUMN IF NOT EXISTS ca_called_off BOOLEAN"))
        await conn.execute(text("ALTER TABLE games ADD COLUMN IF NOT EXISTS round_name TEXT"))
        for stmt in superseded_ddl.STATEMENTS:
            await conn.execute(text(stmt))
        for stmt in GX_DDL:
            await conn.execute(text(stmt))
        from app.services.premierships_ddl import STATEMENTS as PREM_DDL
        await conn.execute(text("""CREATE TABLE IF NOT EXISTS player_achievements (
            id SERIAL PRIMARY KEY, org_id UUID NOT NULL, player_id UUID, player_name TEXT NOT NULL, season TEXT,
            category TEXT NOT NULL, subcategory TEXT, achievement TEXT NOT NULL, detail TEXT,
            created_at TIMESTAMPTZ DEFAULT NOW())"""))
        await conn.execute(text("ALTER TABLE player_achievements ADD COLUMN IF NOT EXISTS season_end TEXT"))
        # The settings route writes an audit row (main.py's lifespan DDL, column for column).
        await conn.execute(text("""CREATE TABLE IF NOT EXISTS audit_logs (
            id SERIAL PRIMARY KEY, created_at TIMESTAMPTZ DEFAULT NOW(), org_id UUID NOT NULL, user_id UUID,
            action TEXT NOT NULL, target_type TEXT, target_id TEXT, details JSONB DEFAULT '{}')"""))
        for stmt in PREM_DDL:
            await conn.execute(text(stmt))
    await seed()


async def catches(key) -> tuple:
    from app.routers.players import get_player_stats
    async with Session() as s:
        d = await get_player_stats(player_id=str(P[key]), db=s, season_id=None, grade_id=None, last_n_games=10,
                                   start_date=None, end_date=None, categories=None, formats=None, competitions=None,
                                   grades=None)
    f = d["career_fielding"] or {}
    return f.get("total_catches"), f.get("games")


async def career_catches(key) -> tuple:
    """The profile's whole-career fielding figure: (catches, fielding games)."""
    from app.routers.players import get_player_stats
    async with Session() as s:
        d = await get_player_stats(player_id=str(P[key]), db=s, season_id=None, grade_id=None, last_n_games=None,
                                   start_date=None, end_date=None, categories=None, formats=None, competitions=None,
                                   grades=None)
    f = d["career_fielding"] or {}
    return f.get("total_catches"), f.get("games")


async def fielding_board(key) -> tuple:
    """The fielding leaderboard's (games, catches) for the player, after a rebuild of the kept rows."""
    from app.routers.leaderboard import fielding_leaderboard
    from app.services import leaderboard_cache
    leaderboard_cache.schedule_rebuild(ORG)
    await leaderboard_cache.wait_idle(ORG)
    async with Session() as s:
        rows = await fielding_leaderboard(org_id=str(ORG), season_id=None, grade_id=None, grade_name=None,
                                          sort_by="total_dismissals", limit=50, finals_only=None, captain_only=None,
                                          gender=None, overseas=None, categories=None, formats=None,
                                          competitions=None, db=s, viewer=None)
    r = next((r for r in rows if str(r["player_id"]) == str(P[key])), {})
    return r.get("games"), r.get("total_catches")


async def fee_day(game, key) -> bool:
    async with Session() as s:
        rows = await fees_svc._stat_line_appearances(s, [game])
    return (str(game), str(P[key])) in {(str(r.game_id), str(r.player_id)) for r in rows}


async def sub_row() -> dict:
    team = (await as_admin(gx_routes.team_list, game_id=str(GAMES["sub_final"])))["players"]
    return next((r for r in team if r["player_id"] == str(P["SUB"])), {})


async def set_counting(on: bool):
    """The club's Settings screen saving the box, through the shipped route body."""
    async with Session() as s:
        user = await s.get(User, base.USER)
        club = await s.get(Organisation, ORG)
        return await club_admin.patch_settings(
            data=club_admin.SettingsPatch(count_sub_fielder_games=on), current_user=user, club=club, db=s)


async def mates(key) -> dict:
    async with Session() as s:
        out = await iq_teammates.teammates(s, str(ORG), str(P[key]))
    return {m["name"]: m["games"] for m in (out or {}).get("teammates", [])}


async def main() -> None:
    await setup()
    has_setting = "count_sub_fielder_games" in getattr(club_admin.SettingsPatch, "model_fields", {})
    reasons = {r["key"] for r in (await as_admin(gx_routes.team_list, game_id=str(GAMES["sub_final"])))["reasons"]}

    print("\n-- 1. A SUBSTITUTE FIELDER HAS A REASON OF THEIR OWN --")
    check("the team list offers the reason Substitute fielder", "sub_fielder" in reasons, sorted(reasons))
    before = (await header("SUB"), await catches("SUB"), await fee_day(GAMES["sub_final"], "SUB"))
    check("before: 4 games, 4 catches in 4 games, and the final is a fee match day", before == (4, (4, 4), True), before)
    board_before = await fielding_board("SUB")
    check("before: the fielding board reads 4 games", board_before[0] == 4, board_before)
    if "sub_fielder" in reasons:
        out = await as_admin(gx_routes.mark_not_played, game_id=str(GAMES["sub_final"]),
                             data=gx_routes.NotPlayedIn(player_id=str(P["SUB"]), reason="sub_fielder"))
        check("marked, and the summary names the reason", out["player"]["status"] == "marked"
              and out["player"]["reason_label"] == "Substitute fielder"
              and "substitute fielder" in out["summary"], out)
        h, t, g = await everywhere("SUB")
        check("off by default (Play Cricket's way): header, season table and grid read 3", (h, t, g) == (3, 3, 3), (h, t, g))
        check("but the catch stays theirs: 4 catches in 3 games (last 10 games)", await catches("SUB") == (4, 3),
              await catches("SUB"))
        check("and over the whole career: 4 catches in 3 games", await career_catches("SUB") == (4, 3),
              await career_catches("SUB"))
        check("the batting board reads 3 games", await base.board("SUB") == 3, await base.board("SUB"))
        # The board's catches come from CA's season totals where it has them, so compare with before the mark.
        check("the fielding board reads 3 games, its catches unchanged by the mark",
              await fielding_board("SUB") == (3, board_before[1]), (await fielding_board("SUB"), board_before))
        check("and fees do not charge the final", not await fee_day(GAMES["sub_final"], "SUB"))

    print("\n-- 2. THE CLUB SETTING: COUNT GAMES AS A SUBSTITUTE FIELDER --")
    if not has_setting or "sub_fielder" not in reasons:
        check("the club setting exists", False, "SettingsPatch has no count_sub_fielder_games on this commit")
    else:
        async with Session() as s:
            got = await club_admin.get_settings(current_user=await s.get(User, base.USER),
                                                club=await s.get(Organisation, ORG), db=s)
        check("Settings reads the box, off by default", got.get("count_sub_fielder_games") is False,
              got.get("count_sub_fielder_games"))
        await set_counting(True)
        row = await sub_row()
        check("on: the team list reads counted, with the mark kept as a label",
              row.get("status") == "sub_counted" and row.get("counts") is True and row.get("can_mark") is False
              and row.get("reason") == "sub_fielder", row)
        h, t, g = await everywhere("SUB")
        check("on: header, season table and grid read 4", (h, t, g) == (4, 4, 4), (h, t, g))
        check("on: 4 catches in 4 games", await catches("SUB") == (4, 4), await catches("SUB"))
        check("on: the fielding board reads 4 games, catches unchanged", await fielding_board("SUB") == (4, board_before[1]),
              await fielding_board("SUB"))
        check("on: fees charge the final", await fee_day(GAMES["sub_final"], "SUB"))
        # The boot heal and sync's reapply must not take it off again while the box is on.
        async with engine.begin() as conn:
            await conn.execute(text(GX_DDL[-1]))
        async with Session() as s:
            await base.gx.reapply(s, game_id=GAMES["sub_final"])
            await s.commit()
        check("on: a reboot and a re-sync leave it counted", await header("SUB") == 4, await header("SUB"))
        other = await as_admin(gx_routes.mark_not_played, game_id=str(GAMES["east_freo"]),
                               data=gx_routes.NotPlayedIn(player_id=str(P["ROY"]), reason="twelfth_man"))
        check("on: a 12th man mark still takes the game off (the box is for subs only)",
              other["player"]["status"] == "marked" and (await everywhere("ROY"))[0] == 18, other["player"])
        await as_admin(gx_routes.unmark_not_played, game_id=str(GAMES["east_freo"]), player_id=str(P["ROY"]))

        await set_counting(False)
        h, t, g = await everywhere("SUB")
        check("off again: back to 3 games everywhere, the catch still theirs", (h, t, g, await catches("SUB")) == (3, 3, 3, (4, 3)),
              (h, t, g, await catches("SUB")))

        await set_counting(True)
        await as_admin(gx_routes.unmark_not_played, game_id=str(GAMES["sub_final"]), player_id=str(P["SUB"]))
        check("a counted sub mark can be cleared, and leaves the player at 4",
              (await sub_row()).get("status") == "fielded" and await header("SUB") == 4, await sub_row())
        await set_counting(False)
    async with engine.connect() as conn:
        body = (await conn.execute(text("SELECT pg_get_viewdef('v_effective_fielding_stats'::regclass)"))).scalar()
    check("the fielding view in the database reads the club's setting", "count_sub_fielder_games" in (body or ""))

    print("\n-- 3. FIND THE GAME FROM ITS SCORECARD LINK --")
    find = getattr(gx_routes, "find_game", None)
    if find is None:
        check("the scorecard link lookup exists", False, "routers.game_exclusions.find_game is absent on this commit")
    else:
        gid = str(GAMES["sub_final"])
        for label, link in (("a play.cricket.com.au scorecard link", f"https://play.cricket.com.au/match/{gid}/scorecard"),
                            ("a BetterCricket match link", f"https://betterat.cricket/piara/games/{gid.upper()}")):
            out = await as_admin(find, link=link)
            names = {r["player_name"] for r in (out.get("game") or {}).get("players", [])}
            check(f"{label} finds the game and its team list", out.get("kind") == "game"
                  and out["game"]["game_id"] == gid and "Sub, Sam" in names
                  and any(r["key"] == "sub_fielder" for r in out["game"]["reasons"]), out.get("kind"))
        out = await as_admin(find, link=f"https://play.cricket.com.au/match/{uuid.uuid4()}")
        check("a match we do not hold says so", out.get("kind") == "unknown" and "don't hold" in out["message"], out)
        out = await as_admin(find, link="hello")
        check("text that is not a link says so", out.get("kind") == "unknown" and "match link" in out["message"], out)

    print("\n-- 4. TEAMMATES COUNT GAMES PLAYED TOGETHER, NOT NAMES ON A SHEET --")
    # One of Roy's One Day C games: two club players picked and then dropped from the final sheet
    # (`is_reserve` TRUE, no slot, as withdrawn_appearances writes it).
    async with Session() as s:
        roy_game = (await s.execute(text("""
            SELECT ga.game_id FROM game_appearances ga JOIN games g ON g.id = ga.game_id
             WHERE ga.player_id = :p AND ga.game_id <> :ef ORDER BY g.played_at LIMIT 1 OFFSET 3"""),
            {"p": P["ROY"], "ef": GAMES["east_freo"]})).scalar()
        for k in ("DROPPED", "PICKED"):
            P[k] = uuid.uuid4()
            await s.execute(text("INSERT INTO players (id, organisation_id, name, grassroots_id, status) "
                                 "VALUES (:i, :o, :n, :g, 'active')"),
                            {"i": P[k], "o": ORG, "n": f"{k.title()}, Dan", "g": str(P[k])})
        await s.execute(text("INSERT INTO game_appearances (game_id, player_id, is_reserve) VALUES (:g, :p, TRUE)"),
                        {"g": roy_game, "p": P["DROPPED"]})
        await s.execute(text("INSERT INTO game_appearances (game_id, player_id) VALUES (:g, :p)"),
                        {"g": roy_game, "p": P["PICKED"]})
        await s.commit()
    m = await mates("ROY")
    check("a teammate who played the game is listed (control for the check below)", m.get("Picked, Dan") == 1, m)
    check("a player dropped from the final sheet is not Roy's teammate", "Dropped, Dan" not in m, m)
    check("Roy and Ben: one game together, plus East Fremantle where Roy was named (still counted)",
          m.get("Batted, Ben") == 2, m.get("Batted, Ben"))
    await as_admin(gx_routes.mark_not_played, game_id=str(GAMES["east_freo"]),
                   data=gx_routes.NotPlayedIn(player_id=str(P["ROY"]), reason="twelfth_man"))
    m = await mates("ROY")
    check("marked 12th man at East Fremantle: Roy and Ben have one game together", m.get("Batted, Ben") == 1,
          m.get("Batted, Ben"))
    check("and the dropped player's own list does not have Roy", "Marsh, Roy" not in await mates("DROPPED"),
          await mates("DROPPED"))
    async with Session() as s:
        split = await iq_teammates.with_split(s, str(ORG), str(P["ROY"]), str(P["DROPPED"]))
        split_ok = await iq_teammates.with_split(s, str(ORG), str(P["ROY"]), str(P["PICKED"]))

    def with_games(sp):
        return (((sp or {}).get("with") or {}).get("record") or {}).get("games")
    check("the with/without split has the picked teammate in one of Roy's games", with_games(split_ok) == 1,
          with_games(split_ok))
    check("and the dropped player in none", with_games(split) == 0, with_games(split))

    await finish()


if __name__ == "__main__":
    asyncio.run(main())
