"""Extras Cricket Australia leaves out are found and marked by the app, where CA's own grade total agrees.

Reported off Applecross: Tristram Fletcher reads 318 games against Play Cricket's 315. Read off CA's real
cards and CA's per-grade totals, the three games are:
  - a 2009/10 T20: 12th of 12, Did Not Bat at 12, one catch (a substitute fielder). CA: 0 games, 1 catch.
  - a 2012/13 3rd Grade game: 13th of 13, off a 12-name batting card, one catch. CA: 0 games.
  - a 2022/23 One Day Grade 4 game: 3rd of 13 on the team sheet (not in batting order), off a 12-name card,
    nothing recorded. CA: 0 games.
The automatic 12th-man rule missed all three (any fielding row reads as HAS_STATS; sheet slot 3 reads as
INSIDE_XI), and the "Games to check" list never offers a game whose only line is a catch. A fourth shape,
Did Not Bat at 12 in a 2016/17 10th Grade game, IS counted by CA, so it must be left alone.

This suite seeds those four shapes (and an ambiguous grade, a grade with a gap and no extra, and a grade CA
has no total for) with CA-shaped cards stubbed at the client, and reads every figure through the shipped
route bodies, services and production views against a real Postgres.

Control: run this file against the commit before the change. The "before" checks pass there (the header is
3 above CA; the old classifier reads the three games as HAS_STATS, HAS_STATS and INSIDE_XI; Games to check
misses both catch games) and every check of the new behaviour is reported failed, not crashed.

Run:
  DATABASE_URL=postgresql+asyncpg://postgres@/betterstats_verify?host=/tmp&port=5439 \\
  python verification/verify_ca_matched_extras.py
"""
from __future__ import annotations

import asyncio
import importlib
import os
import sys
import uuid
from argparse import Namespace
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("SECRET_KEY", "verify-secret-key-for-tests-only")

from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from verify_board_games_match_profile import build_schema
from app.routers.players import get_player_stats
from app.services import game_exclusions as gx
from app.services import reserve_players as rp
from app.services import superseded_ddl
from app.services.game_exclusion_ddl import STATEMENTS as GX_DDL


def _optional(name):
    try:
        return importlib.import_module(name)
    except ImportError:
        return None


cx = _optional("app.services.ca_matched_extras")
mark_script = _optional("app.scripts.mark_ca_matched_extras")

DB = os.environ["DATABASE_URL"]
engine = create_async_engine(DB, echo=False)
Session = async_sessionmaker(engine, expire_on_commit=False)
PASS = FAIL = 0


def check(label: str, ok: bool, detail="") -> None:
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  ok   {label}")
    else:
        FAIL += 1
        print(f"  FAIL {label}{('  -- ' + str(detail)) if detail else ''}")


def missing(label: str) -> None:
    check(label, False, "not in this build")


ORG, OPP, USER = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
SEASON = uuid.uuid4()
GRADES = ("T20", "THIRD", "TENTH", "OD4", "SEVENTH", "AMBIG", "NOCA")
G = {k: uuid.uuid4() for k in GRADES}
TF, FILL = uuid.uuid4(), uuid.uuid4()
TEAM, OPP_TEAM = str(uuid.uuid4()), str(uuid.uuid4())
GAMES: dict[str, uuid.UUID] = {}
CARDS: dict[str, dict] = {}
READS: list[str] = []
_day = 0


def others(n: int) -> list[str]:
    return [str(uuid.uuid4()) for _ in range(n)]


def card(sheet: list[str], batting: list[tuple[str, int, bool]], *, field: dict | None = None,
         bowl: list[str] = ()) -> dict:
    """A CA-shaped card: our side's sheet, one batting card of (participantId, batOrder, did_not_bat)."""
    return {
        "status": "COMPLETED",
        "teams": [{"id": TEAM, "players": [{"participantId": p, "name": p} for p in sheet]},
                  {"id": OPP_TEAM, "players": [{"participantId": p, "name": p} for p in others(11)]}],
        "innings": [
            {"battingTeamId": TEAM,
             "batting": [{"participantId": p, "batOrder": o,
                          "dismissalType": "Did Not Bat" if dnb else "Caught"} for p, o, dnb in batting],
             "bowling": [], "fielding": []},
            {"battingTeamId": OPP_TEAM, "batting": [{"participantId": others(1)[0], "batOrder": 1, "dismissalType": "Bowled"}],
             "bowling": [{"participantId": p, "overs": 4} for p in bowl],
             "fielding": [{"participantId": p, "totalCatches": n, "runOuts": 0, "stumpings": 0}
                          for p, n in (field or {}).items()]},
        ],
    }


async def fetch(gid: str):
    READS.append(gid)
    return CARDS.get(str(gid))


async def schema() -> None:
    await build_schema()
    async with engine.begin() as conn:
        await conn.execute(text("ALTER TABLE games ADD COLUMN IF NOT EXISTS ca_called_off BOOLEAN"))
        await conn.execute(text("ALTER TABLE games ADD COLUMN IF NOT EXISTS round_name TEXT"))
        for stmt in superseded_ddl.STATEMENTS:
            await conn.execute(text(stmt))
        for stmt in GX_DDL:
            await conn.execute(text(stmt))


async def seed() -> None:
    tf = str(TF)
    async with Session() as s:
        async def ex(sql, **kw):
            await s.execute(text(sql), kw)

        for oid, nm, slug in ((ORG, "Applecross", "applecross-x"), (OPP, "Opposition", "opp-x")):
            await ex("INSERT INTO organisations (id, name, slug, is_active) VALUES (:i, :n, :s, true)", i=oid, n=nm, s=slug)
        await ex("INSERT INTO users (id, email, username, password_hash, failed_login_count) VALUES (:i, 'a@x', 'a', 'x', 0)", i=USER)
        await ex("INSERT INTO seasons (id, organisation_id, name, year) VALUES (:i, :o, 'Summer 2012/13', 2012)", i=SEASON, o=ORG)
        for k in GRADES:
            await ex("INSERT INTO grades (id, season_id, name, grassroots_id, category, categories) "
                     "VALUES (:i, :s, :n, :g, 'senior', ARRAY['senior'])", i=G[k], s=SEASON, n=f"{k} Grade", g=str(G[k]))
        for pid, nm in ((TF, "Fletcher, Tristram"), (FILL, "Filler, Fred")):
            await ex("INSERT INTO players (id, organisation_id, name, grassroots_id, status) VALUES (:i, :o, :n, :g, 'active')",
                     i=pid, o=ORG, n=nm, g=str(pid))

        async def game(grade_key) -> uuid.UUID:
            global _day
            _day += 7
            gid = uuid.uuid4()
            await ex("INSERT INTO games (id, grade_id, played_at, result, home_org_id, away_org_id, match_format, status, "
                     " innings_totals, home_team, away_team) VALUES (:i, :g, :d, 'WIN', :o, :x, 'One Day', 'COMPLETED', "
                     " jsonb_build_array(jsonb_build_object('runs_scored', 150, 'wickets', 5)), 'Applecross', 'Opposition')",
                     i=gid, g=G[grade_key], d=date(2012, 10, 1) + timedelta(days=_day), o=ORG, x=OPP)
            await ex("INSERT INTO game_appearances (game_id, player_id) VALUES (:g, :p)", g=gid, p=FILL)
            await ex("INSERT INTO batting_innings (game_id, player_id, innings_number, runs, balls, fours, sixes, not_out, "
                     " dismissal_type, did_not_bat) VALUES (:g, :p, 1, 30, 40, 2, 0, false, 'caught', false)", g=gid, p=FILL)
            return gid

        async def played(grade_key):
            gid = await game(grade_key)
            await ex("INSERT INTO game_appearances (game_id, player_id) VALUES (:g, :p)", g=gid, p=TF)
            await ex("INSERT INTO bowling_spells (game_id, player_id, innings_number, overs, maidens, runs, wickets) "
                     "VALUES (:g, :p, 2, 6, 1, 20, 1)", g=gid, p=TF)
            await ex("INSERT INTO fielding_stats (game_id, player_id, catches, catches_wk, run_outs, stumpings) "
                     "VALUES (:g, :p, 1, 0, 0, 0)", g=gid, p=TF)
            return gid

        async def named(grade_key, key, the_card, catch=False):
            gid = await game(grade_key)
            await ex("INSERT INTO game_appearances (game_id, player_id) VALUES (:g, :p)", g=gid, p=TF)
            if catch:
                await ex("INSERT INTO fielding_stats (game_id, player_id, catches, catches_wk, run_outs, stumpings) "
                         "VALUES (:g, :p, 1, 0, 0, 0)", g=gid, p=TF)
            GAMES[key] = gid
            CARDS[str(gid)] = the_card
            return gid

        # Every grade: one game played (bowled, one catch), plus the shape under test.
        for k in GRADES:
            await played(k)
        o = others(11)
        # 2009/10 T20: 12th of 12, Did Not Bat at 12, one catch. CA: 1 game (the one played).
        await named("T20", "t20_sub", card(o + [tf], [(p, i + 1, i > 5) for i, p in enumerate(o)] + [(tf, 12, True)],
                                           field={tf: 1}), catch=True)
        # 2012/13 3rd Grade: 13th of 13, off a 12-name card, one catch.
        o = others(12)
        await named("THIRD", "third_sub", card(o + [tf], [(p, i + 1, i > 5) for i, p in enumerate(o)], field={tf: 1}),
                    catch=True)
        # 2016/17 10th Grade: Did Not Bat at 12. CA counts it (2 games).
        o = others(11)
        await named("TENTH", "tenth_dnb", card(o + [tf], [(p, i + 1, False) for i, p in enumerate(o)] + [(tf, 12, True)]))
        # 2022/23 One Day Grade 4: 3rd of 13 on the sheet, off a 12-name card, nothing recorded.
        o = others(12)
        await named("OD4", "od4_extra", card(o[:2] + [tf] + o[2:], [(p, i + 1, False) for i, p in enumerate(o)]))
        # A gap, and the only candidate is inside the XI (8th of 11, Did Not Bat at 8): left for a person.
        o = others(10)
        await named("SEVENTH", "seventh_inside", card(o[:7] + [tf] + o[7:],
                                                      [(p, i + 1, i > 4) for i, p in enumerate(o[:7])] + [(tf, 8, True)]
                                                      + [(p, i + 9, True) for i, p in enumerate(o[7:])]))
        # A gap of one and two extras (one a fielding-only sub): CA cannot say which, so a person picks.
        o = others(11)
        await named("AMBIG", "ambig_a", card(o + [tf], [(p, i + 1, False) for i, p in enumerate(o)]))
        o = others(11)
        await named("AMBIG", "ambig_b", card(o + [tf], [(p, i + 1, False) for i, p in enumerate(o)], field={tf: 1}),
                    catch=True)
        # A grade CA holds no total for: an extra by shape, never read, never marked.
        o = others(12)
        await named("NOCA", "noca_extra", card(o + [tf], [(p, i + 1, False) for i, p in enumerate(o)]))

        ca = {"T20": 1, "THIRD": 1, "TENTH": 2, "OD4": 1, "SEVENTH": 1, "AMBIG": 2}
        for k, n in ca.items():
            await ex("INSERT INTO player_season_grade_stats (player_id, season_id, grade_id, matches) VALUES (:p, :s, :g, :m)",
                     p=TF, s=SEASON, g=G[k], m=n)
        # CA's season total: its grade totals, plus 1 for the grade it has no per-grade row for (held 2 there).
        await ex("INSERT INTO player_season_stats (player_id, season_id, matches, batting_innings, runs, not_outs, wickets, "
                 " catches, source) VALUES (:p, :s, :m, 0, 0, 0, 7, 9, 'api')", p=TF, s=SEASON, m=sum(ca.values()) + 2)
        await s.commit()


async def header() -> int | None:
    async with Session() as s:
        d = await get_player_stats(player_id=str(TF), db=s, season_id=None, grade_id=None, last_n_games=None,
                                   start_date=None, end_date=None, categories=None, formats=None, competitions=None, grades=None)
    return (d["career_batting"] or {}).get("games")


async def career_catches() -> int | None:
    async with Session() as s:
        d = await get_player_stats(player_id=str(TF), db=s, season_id=None, grade_id=None, last_n_games=None,
                                   start_date=None, end_date=None, categories=None, formats=None, competitions=None, grades=None)
    return (d["career_fielding"] or {}).get("total_catches")


async def marks() -> dict:
    async with Session() as s:
        rows = (await s.execute(text(
            "SELECT game_id::text, reason, source, note FROM game_exclusions WHERE organisation_id = :o"), {"o": ORG})).all()
    inv = {str(v): k for k, v in GAMES.items()}
    return {inv.get(r[0], r[0]): (r[1], r[2], r[3]) for r in rows}


async def count(table: str) -> int:
    async with Session() as s:
        return (await s.execute(text(f"SELECT COUNT(*) FROM {table}"))).scalar()


async def suggestions() -> dict:
    async with Session() as s:
        out = await gx.suggestions(s, ORG)
    inv = {str(v): k for k, v in GAMES.items()}
    return {inv.get(r["game_id"], r["game_id"]): r for r in out["items"] if r["player_id"] == str(TF)}


async def main() -> None:
    print("schema and seed")
    await schema()
    await seed()
    tf = {str(TF).lower()}

    print("\nBEFORE: the reported behaviour")
    h0 = await header()
    check("the header counts all 15 named games, the three extras included (control figure)", h0 == 15, h0)
    c0 = await career_catches()
    check("the career catches count every catch, the sub catches included", c0 == 10, c0)
    old = {k: rp.classify(CARDS[str(GAMES[k])], tf)["code"] for k in ("t20_sub", "third_sub", "od4_extra")}
    check("the automatic 12th-man rule reads none of the three as a 12th man",
          old == {"t20_sub": "HAS_STATS", "third_sub": "HAS_STATS", "od4_extra": "INSIDE_XI"}, old)
    sg0 = await suggestions()
    if cx is None:
        check("Games to check does not offer either catch game (the reported gap)",
              "t20_sub" not in sg0 and "third_sub" not in sg0, sorted(sg0))
    else:
        check("Games to check now offers both catch games, with the grade totals",
              {"t20_sub", "third_sub"} <= set(sg0) and sg0["t20_sub"].get("ca_grade_total") == 1, sorted(sg0))

    print("\nextra_shape: the shapes off the card")
    if not hasattr(rp, "extra_shape"):
        missing("reserve_players.extra_shape")
    else:
        got = {k: (lambda r: (r["code"], r["position"]))(rp.extra_shape(CARDS[str(GAMES[k])], tf))
               for k in ("t20_sub", "third_sub", "tenth_dnb", "od4_extra", "seventh_inside")}
        check("sub fielder at 12 (Did Not Bat at 12, a catch)", got["t20_sub"] == ("SUB_FIELDER_EXTRA", 12), got["t20_sub"])
        check("sub fielder off a 12-name card reads as 13th", got["third_sub"] == ("SUB_FIELDER_EXTRA", 13), got["third_sub"])
        check("Did Not Bat at 12 with no catch", got["tenth_dnb"] == ("DNB_BEYOND_XI", 12), got["tenth_dnb"])
        check("off a 12-name card while 3rd on the team sheet", got["od4_extra"] == ("OFF_CARD_EXTRA", 13), got["od4_extra"])
        check("Did Not Bat at 8 of 11 is not an extra", got["seventh_inside"] == (None, None), got["seventh_inside"])
        o = others(11)
        bowled = card(o + [str(TF)], [(p, i + 1, False) for i, p in enumerate(o)] + [(str(TF), 12, True)], bowl=[str(TF)])
        check("a player who bowled is never an extra", rp.extra_shape(bowled, tf)["code"] is None)
        zero = card(o + [str(TF)], [(p, i + 1, False) for i, p in enumerate(o)] + [(str(TF), 12, True)], field={str(TF): 0})
        check("an all-zero fielding row is not a catch", rp.extra_shape(zero, tf)["code"] == "DNB_BEYOND_XI",
              rp.extra_shape(zero, tf))
        batted = card(o + [str(TF)], [(p, i + 1, False) for i, p in enumerate(o)] + [(str(TF), 12, False)])
        check("a player who batted at 12 is not an extra", rp.extra_shape(batted, tf)["code"] is None)
        never = dict(CARDS[str(GAMES["od4_extra"])])
        never["innings"] = [i for i in never["innings"] if i["battingTeamId"] != TEAM]
        check("a side that never batted says nothing", rp.extra_shape(never, tf)["code"] is None)
        check("no card says nothing", rp.extra_shape(None, tf)["code"] is None)
        # CA writes 99 for a Did Not Bat with no order. Read off Applecross's real cards: one side's second
        # innings lists eight names at 99. 99 is "no order", so the place in the list decides.
        low = card(o + [str(TF)], [(p, i + 1, False) for i, p in enumerate(o[:4])]
                   + [(p, 99, True) for p in o[4:7]] + [(str(TF), 99, True)] + [(p, 99, True) for p in o[7:]])
        check("Did Not Bat at 99 inside the first 11 names is not an extra",
              rp.extra_shape(low, tf)["code"] is None, rp.extra_shape(low, tf))
        last = card(o + [str(TF)], [(p, i + 1, False) for i, p in enumerate(o)] + [(str(TF), 99, True)])
        check("Did Not Bat at 99 as the 12th name reads as a 12th man, not a 99th",
              (rp.extra_shape(last, tf)["code"], rp.extra_shape(last, tf)["position"]) == ("DNB_BEYOND_XI", 12),
              rp.extra_shape(last, tf))

    if cx is None:
        for label in ("plan per grade", "marks", "catches kept", "audit rows", "idempotent", "kept as played",
                      "card allowance", "sync hook", "script dry run", "script undo", "Games to check per grade"):
            missing(f"ca_matched_extras: {label}")
        return await finish()

    print("\nplan: CA's grade total and the card must agree")
    async with Session() as s:
        planned = await cx.plan(s, ORG, fetch, max_cards=50, pace=0)
    by = {next(k for k, v in G.items() if str(v) == g["grade_key"]): g for g in planned["grades"]}
    outcome = {k: v["outcome"] for k, v in by.items()}
    check("each grade's outcome", outcome == {"T20": "CONFIRMED", "THIRD": "CONFIRMED", "OD4": "CONFIRMED",
                                              "SEVENTH": "UNEXPLAINED", "AMBIG": "AMBIGUOUS"}, outcome)
    check("a grade CA counts in full is not looked at (10th Grade: held 2, CA 2)", "TENTH" not in by)
    check("a grade CA holds no total for is not looked at", "NOCA" not in by)
    read = sorted({next(k for k, v in GAMES.items() if str(v) == g) for g in READS})
    check("cards read: only candidate games of grades with a gap",
          read == sorted(["t20_sub", "third_sub", "od4_extra", "seventh_inside", "ambig_a", "ambig_b"]), read)
    check("a game the player bowled in is never a candidate",
          all(len(g["candidates"]) <= 2 for g in planned["grades"]), [len(g["candidates"]) for g in planned["grades"]])

    print("\napply: the three games are marked, the catches stay")
    async with Session() as s:
        done = await cx.apply(s, ORG, planned)
        await s.commit()
    m = await marks()
    check("three marks, from CA's grade total", {k: (r, src) for k, (r, src, _) in m.items()} == {
        "t20_sub": ("sub_fielder", "ca_matched"), "third_sub": ("sub_fielder", "ca_matched"),
        "od4_extra": ("thirteenth_man", "ca_matched")}, m)
    check("each mark says what it was matched to",
          all("Cricket Australia counts 1 game" in (n or "") for _, _, n in m.values()), [n for _, _, n in m.values()])
    h1 = await header()
    check("the header comes down by exactly the three games", h1 == 12, h1)
    c1 = await career_catches()
    check("the two sub catches stay on the player's career catches", c1 == c0, (c0, c1))
    logs = await count("manual_edit_logs")
    check("one audit row per mark, for the Audit tab's undo", logs == 3 and len(done) == 3, (logs, len(done)))
    async with Session() as s:
        row = await gx.one(s, ORG, GAMES["od4_extra"], TF)
    check("the team list shows the mark with its source", row and row.get("status") == "marked"
          and row.get("source") == "ca_matched", row and (row.get("status"), row.get("source")))

    print("\nrun again: nothing more")
    READS.clear()
    async with Session() as s:
        again = await cx.plan(s, ORG, fetch, max_cards=50, pace=0)
        done2 = await cx.apply(s, ORG, again)
        await s.commit()
    check("a second run marks nothing", done2 == [], done2)
    check("and reads only the grades still open (the two left for a person)",
          sorted({next(k for k, v in GAMES.items() if str(v) == g) for g in READS})
          == sorted(["seventh_inside", "ambig_a", "ambig_b"]), READS)

    print("\na club takes an automatic mark off: it stays off")
    async with Session() as s:
        ex_id = await gx.find(s, ORG, GAMES["od4_extra"], TF)
        await gx.unmark(s, ORG, ex_id)
        await s.commit()
    async with Session() as s:
        again = await cx.plan(s, ORG, fetch, max_cards=50, pace=0)
        done3 = await cx.apply(s, ORG, again)
        await s.commit()
    check("the next run does not mark it again", "od4_extra" not in await marks() and done3 == [], done3)
    h2 = await header()
    check("the header counts that game again", h2 == 13, h2)
    sg = await suggestions()
    check("and it is not offered on Games to check (kept as played)", "od4_extra" not in sg, sorted(sg))

    print("\nGames to check: the grades a person has to settle")
    check("the ambiguous grade's two games are offered, the fielding-only one included",
          {"ambig_a", "ambig_b"} <= set(sg), sorted(sg))
    check("the grade with no extra on the card is offered", "seventh_inside" in sg, sorted(sg))
    a = sg.get("ambig_b") or {}
    check("each carries our and CA's grade totals", (a.get("our_grade_total"), a.get("ca_grade_total")) == (3, 2),
          (a.get("our_grade_total"), a.get("ca_grade_total")))
    check("a marked game is not offered", "t20_sub" not in sg and "third_sub" not in sg, sorted(sg))

    print("\nthe card allowance")
    READS.clear()
    async with Session() as s:
        capped = await cx.plan(s, ORG, fetch, max_cards=1, pace=0)
    outs = sorted(g["outcome"] for g in capped["grades"])
    check("with one card allowed, one card is read and the rest is NOT_READ, never guessed",
          len(READS) == 1 and "NOT_READ" in outs and all(not g["to_mark"] for g in capped["grades"]), (len(READS), outs))

    print("\nthe sync's call")
    async with Session() as s:
        await s.execute(text("DELETE FROM game_check_dismissals"))
        await s.commit()

    async def broken(gid):
        raise RuntimeError("CA down")
    async with Session() as s:
        got = await cx.run_for_seasons(s, ORG, [SEASON], broken)
    check("a card that cannot be read marks nothing and does not raise", got == [], got)
    async with Session() as s:
        got = await cx.run_for_seasons(s, ORG, [SEASON], fetch)
    check("with the card, the sync marks the game again (the dismissal was cleared)",
          [g["reason"] for g in got] == ["thirteenth_man"], got)
    async with Session() as s:
        got = await cx.run_for_seasons(s, ORG, [uuid.uuid4()], fetch)
    check("a season outside the run is not looked at", got == [], got)

    print("\nthe history script")
    if mark_script is None:
        missing("app.scripts.mark_ca_matched_extras")
    else:
        from app.services import grassroots_scores_client as gr
        gr.get_match_scorecard = lambda gid, force=False: fetch(gid)  # noqa: E731
        before = (await count("game_exclusions"), await count("manual_edit_logs"))
        await mark_script.main(Namespace(org=str(ORG), apply=False, max_cards=50, pace=0, year=None, undo=False))
        after = (await count("game_exclusions"), await count("manual_edit_logs"))
        check("a dry run writes nothing", before == after, (before, after))
        await mark_script.main(Namespace(org=str(ORG), apply=True, max_cards=50, pace=0, year=None, undo=True))
        left = await marks()
        check("--undo --apply takes every automatic mark off", left == {}, left)
        async with Session() as s:
            kept = (await s.execute(text("SELECT COUNT(*) FROM game_check_dismissals"))).scalar()
        check("and keeps none of those games as played, so a later run can mark them", kept == 0, kept)
        h3 = await header()
        check("the header is back to its first figure", h3 == h0, (h0, h3))

    await finish()


async def finish() -> None:
    await engine.dispose()
    print(f"\n{PASS} passed, {FAIL} failed")
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    asyncio.run(main())
