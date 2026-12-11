"""A stand the club types keeps the player sync stored by full name. Real Postgres.

Reported by a club typing old scorebooks into the fall of wickets editor: on about a third of its
cards the Partnerships panel showed the runs of every stand and no batters. On those cards Cricket
Australia's participant id for a player is not the one the club holds (older seasons carry other
registration ids). Sync still stores the player's batting, because it attaches a team-sheet name
that exactly one of the club's players holds (`participant_names.resolve_roster_by_name`). The
editor's resolver skipped that step, so every stand came out with the card's short name and no
player, and the scorecard blanks a name with no player when the club leaves fill-ins out of its
stats (the batters' scores went with it).

Drives the SHIPPED `routers/game_fow.save_fow` and the shipped `aggregations.get_game_partnerships`:

  * Bivens's id on the card is not the one the club holds; his full name is held once. Every stand
    he is in is stored against his player, and reads back with his name;
  * Cox's id is not held either, and two of the club's players are called Chris Cox. His stands keep
    the card's name and no player (a name held twice must never pick one);
  * players whose id the club holds are linked as before.

Run:  DATABASE_URL=postgresql+asyncpg://root@/fowname?host=/var/run/postgresql \
      python verification/verify_fow_name_attached.py
"""
from __future__ import annotations

import asyncio
import os
import sys
import uuid
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("SECRET_KEY", "verify-secret-key-for-tests-only")
os.environ.setdefault("BETTERSTATS_RECORDS_CACHE_TTL", "0")

from sqlalchemy import text

import verify_fow_overrides as fx   # its card, rows and route caller; main() is guarded
from app.models.db import Organisation
from app.routers import game_fow
from app.services import grassroots_scores_client as gr
from app.services.aggregations import get_game_partnerships

base = fx.base
Session, engine, check = base.Session, base.engine, base.check
OURS, THEIRS = base.OURS, base.THEIRS
GAME, USER, NAMES, PIDS, GUIDS = fx.GAME, fx.USER, fx.NAMES, fx.PIDS, fx.GUIDS

FIRST = {"Payne": "Paul", "Hall": "Harry", "Bivens": "Ben", "Sweet": "Sam", "Cox": "Chris",
         "Menezes": "Matt", "Ito": "Ian", "Lee": "Luke"}
FULL = {n: f"{FIRST[n]} {n}" for n in NAMES}
NOT_HELD = {"Bivens", "Cox"}          # the card's id for these two is not the one the club holds
COX_TWIN = uuid.uuid4()               # a second Chris Cox at the club


def name_card() -> dict:
    """fx's card, with full names on the club's team sheet as Cricket Australia gives them."""
    c = fx.card(fx.CA_FOW)
    by_guid = {str(GUIDS[n]): FULL[n] for n in NAMES}
    for p in c["teams"][0]["players"]:
        p["displayName"] = by_guid[p["participantId"]]
    return c


async def seed() -> None:
    async with Session() as s:
        async def ex(sql, **kw):
            await s.execute(text(sql), kw)
        S, G = uuid.uuid4(), uuid.uuid4()
        await ex("INSERT INTO organisations (id, name, is_active, slug) VALUES (:i, 'Our Club', true, 'our-club')", i=OURS)
        await ex("INSERT INTO organisations (id, name, is_active) VALUES (:i, 'Their Club', true)", i=THEIRS)
        await ex("INSERT INTO users (id, username, display_name, failed_login_count) VALUES (:i, 'scorer', 'The Scorer', 0)", i=USER)
        await ex("INSERT INTO seasons (id, organisation_id, name, year) VALUES (:i, :o, 'Summer 2008/09', 2008)", i=S, o=OURS)
        await ex("INSERT INTO grades (id, season_id, name, category) VALUES (:i, :s, 'Grade A', 'senior')", i=G, s=S)
        for n in NAMES:
            held = str(uuid.uuid4()) if n in NOT_HELD else str(GUIDS[n])
            await ex("INSERT INTO players (id, organisation_id, name, grassroots_id) VALUES (:i, :o, :n, :g)",
                     i=PIDS[n], o=OURS, n=FULL[n], g=held)
        await ex("INSERT INTO players (id, organisation_id, name, grassroots_id) VALUES (:i, :o, 'Chris Cox', :g)",
                 i=COX_TWIN, o=OURS, g=str(uuid.uuid4()))
        await ex(
            "INSERT INTO games (id, grade_id, played_at, home_team, away_team, home_club, away_club, "
            " opp_club_name, result, home_org_id, away_org_id, venue, match_format, is_final) "
            "VALUES (:i, :g, :d, 'Our Club', 'Opp', 'Our Club', 'Opp', 'Opp', 'WIN', :ho, NULL, 'Oval', "
            " 'One Day', false)", i=GAME, g=G, d=date(2008, 12, 13), ho=OURS)
        await s.commit()


async def stored() -> dict:
    rows = await fx.rows(
        "SELECT wicket_number, batter1_id, batter2_id, batter1_name, batter2_name, batter1_runs, batter2_runs "
        "FROM partnerships WHERE game_id = :g AND innings_number = 1 ORDER BY wicket_number", g=GAME)
    return {r[0]: r for r in rows}


async def main() -> None:
    await base.build_schema()
    async with engine.begin() as conn:
        for stmt in fx.FOW_DDL:
            await conn.execute(text(stmt))
        from app.services.audit_ddl import STATEMENTS as AUDIT
        for stmt in AUDIT:
            await conn.execute(text(stmt))
        await conn.execute(text("""CREATE TABLE IF NOT EXISTS merge_logs (
            id SERIAL PRIMARY KEY, org_id UUID, keep_player_id UUID, removed_player_id UUID, undone_at TIMESTAMPTZ)"""))
    await seed()
    gr.get_match_scorecard = fx.fake_fetch({str(GAME): name_card()})
    kw = dict(current_user=await fx.as_scorer(), club=Organisation(id=OURS))

    print("The club types all six wickets")
    res, err = await fx.call(game_fow.save_fow, game_id=str(GAME), innings_number=1, data=fx.body(fx.ROWS6), **kw)
    check("saves", err is None, getattr(err, "detail", ""))
    st = await stored()
    check("six stands are stored", sorted(st) == [1, 2, 3, 4, 5, 6], str(sorted(st)))

    # Batting order Payne, Hall, Bivens, Sweet, Cox, Menezes; out in that order but Cox after Menezes.
    # Stand 2 is Hall + Bivens, stand 3 Bivens + Sweet. Cox comes in at 4 and is in stands 5 and 6.
    def seat(row, pid):
        return 1 if row[1] == pid else 2 if row[2] == pid else None

    print("Bivens: card id not held, full name held once")
    for w in (2, 3):
        r = st.get(w)
        check(f"stand {w} is stored against Bivens's player", r is not None and seat(r, PIDS["Bivens"]) is not None,
              str(r))
        check(f"stand {w} keeps Bivens's score", r is not None and 160 in (r[5], r[6]), str(r))
    r = st.get(2)
    check("the other batter of stand 2 (Hall, id held) is linked as before", r is not None and seat(r, PIDS["Hall"]) is not None,
          str(r))

    print("Cox: card id not held, full name held twice")
    for w in (5, 6):
        r = st.get(w)
        cox_seat = None
        if r is not None:
            cox_seat = 1 if r[3] == "C Cox" else 2 if r[4] == "C Cox" else None
        check(f"stand {w} keeps the card's name for Cox", cox_seat is not None, str(r))
        check(f"stand {w} names neither Chris Cox", r is not None and not ({r[1], r[2]} & {PIDS["Cox"], COX_TWIN}), str(r))

    print("What the scorecard reads")
    async with Session() as s:
        parts = {p["wicket_number"]: p for p in await get_game_partnerships(s, GAME, str(OURS))}
    p2 = parts.get(2) or {}
    names2 = {p2.get("batter1_name"), p2.get("batter2_name")}
    check("stand 2 reads with Bivens's name and a player link",
          FULL["Bivens"] in names2 and str(PIDS["Bivens"]) in {p2.get("batter1_id"), p2.get("batter2_id")}, str(p2))

    print()
    print(f"{base.PASS} passed, {base.FAIL} failed")
    await engine.dispose()
    sys.exit(1 if base.FAIL else 0)


if __name__ == "__main__":
    asyncio.run(main())
