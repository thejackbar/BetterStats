"""A match held as a linked pair counts once in the by-grade grid, whatever each source calls its grade.

Reported off Payneham: a junior's profile read 148 matches where his scorecards hold 76. His club (CSFW)
cards and the Cricket Australia games are the same matches, linked, with the club card shown. The grid
counts Cricket Australia's per-grade claim ("NEJCA - U/14 Division 3": 15 in 2025/26) AND the games we
hold, and it reconciles them with `max(held, claimed)` per (season, grade NAME). The shown copy was the
club card, filed under the club's own grade name ("U14 Knights": 14), so the two never met in one cell and
the season read 29. Every season where the sources name a grade differently doubled the same way.

The fix files a linked card under its Cricket Australia twin's grade, so a linked pair is one match in
one cell. A card with no twin keeps the grade it was typed under.

Reads every figure through the shipped route bodies with the production views, against a real Postgres.
The same file run against the previous commit is the control.

Run:
  DATABASE_URL=postgresql+asyncpg://root@/pl_g?host=/var/run/postgresql python verification/verify_grid_linked_card_grade.py
"""
from __future__ import annotations

import asyncio
import os
import sys
import uuid
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("SECRET_KEY", "verify-secret-key-for-tests-only")

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from verify_board_games_match_profile import build_schema
from app.routers.players import get_player_stats
from app.services import superseded_ddl
from app.services.aggregations import get_player_team_breakdown, grid_matches_for_players

DB = os.environ["DATABASE_URL"]
engine = create_async_engine(DB, echo=False)
Session = async_sessionmaker(engine, expire_on_commit=False)
PASS = FAIL = 0


def check(label: str, ok: bool, detail: str = "") -> None:
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  ok   {label}")
    else:
        FAIL += 1
        print(f"  FAIL {label}{('  -- ' + detail) if detail else ''}")


ORG, OPP = uuid.uuid4(), uuid.uuid4()
SEASON = uuid.uuid4()
CA_GRADE, CLUB_GRADE = uuid.uuid4(), uuid.uuid4()
P = {k: uuid.uuid4() for k in ("LINKED", "CARDONLY", "UNLINKED", "MIXED", "SHADOW", "WRONG", "OTHER", "STRANGER", "NEAREST", "HIDER", "EDGE", "FAR", "RESERVE", "FOREIGN",
                                                  "NEAR_LO", "NEAR_HI", "PAIR_A", "PAIR_B")}
WOMEN_GRADE = uuid.uuid4()
NAMES = {"LINKED": "Linked, Lee", "CARDONLY": "Cardonly, Cam", "UNLINKED": "Unlinked, Uma", "MIXED": "Mixed, Max",
         "SHADOW": "Shadow, Sam", "WRONG": "Wrong, Wes", "OTHER": "Other, Ola", "STRANGER": "Stranger, Stu",
         "NEAREST": "Nearest, Nic", "HIDER": "Hider, Hal", "EDGE": "Edge, Eve", "FAR": "Far, Fay",
         "RESERVE": "Reserve, Rex", "FOREIGN": "Foreign, Fox", "NEAR_LO": "Nearlo, Lou", "NEAR_HI": "Nearhi, Hugh",
         "PAIR_A": "Paira, Ann", "PAIR_B": "Pairb, Bea"}
FOREIGN_SEASON, FOREIGN_GRADE = uuid.uuid4(), uuid.uuid4()
CA_NAME, CLUB_NAME = "NEJCA - U/14 Division 3", "U14 Knights"
_day = 0


async def seed() -> None:
    global _day
    async with Session() as s:
        async def ex(sql, **kw):
            await s.execute(text(sql), kw)

        for oid, nm, slug in ((ORG, "Linked Club", "linked"), (OPP, "Opposition CC", "opp")):
            await ex("INSERT INTO organisations (id, name, slug, is_active) VALUES (:i, :n, :s, true)", i=oid, n=nm, s=slug)
        await ex("INSERT INTO seasons (id, organisation_id, name, year) VALUES (:i, :o, 'Summer 2025/26', 2025)", i=SEASON, o=ORG)
        for gid, nm in ((CA_GRADE, CA_NAME), (CLUB_GRADE, CLUB_NAME), (WOMEN_GRADE, "Women 1st Grade")):
            await ex("INSERT INTO grades (id, season_id, name, grassroots_id, category, categories) "
                     "VALUES (:i, :s, :n, :g, 'junior', ARRAY['junior'])", i=gid, s=SEASON, n=nm, g=str(gid))
        await ex("INSERT INTO seasons (id, organisation_id, name, year) VALUES (:i, :o, 'Summer 2025/26', 2025)",
                 i=FOREIGN_SEASON, o=OPP)
        await ex("INSERT INTO grades (id, season_id, name, grassroots_id, category, categories) "
                 "VALUES (:i, :s, 'Opposition 1st', :g, 'senior', ARRAY['senior'])", i=FOREIGN_GRADE, s=FOREIGN_SEASON, g=str(FOREIGN_GRADE))
        for k, pid in P.items():
            await ex("INSERT INTO players (id, organisation_id, name, grassroots_id, status) VALUES (:i, :o, :n, :g, 'active')",
                     i=pid, o=ORG, n=NAMES[k], g=str(pid))

        async def synced_game(grade=CA_GRADE, day=None, gid=None) -> uuid.UUID:
            global _day
            _day += 7
            gid = gid or uuid.uuid4()
            day = _day if day is None else day
            await ex("INSERT INTO games (id, grade_id, played_at, result, home_org_id, away_org_id, match_format, status) "
                     "VALUES (:i, :g, :d, 'WIN', :o, :x, 'One Day', 'COMPLETED')",
                     i=gid, g=grade, d=date(2025, 10, 4) + timedelta(days=day), o=ORG, x=OPP)
            return gid

        async def card(key, link=None, played_at=None) -> uuid.UUID:
            global _day
            mid = uuid.uuid4()
            if played_at is None:
                _day += 7
                played_at = date(2025, 10, 4) + timedelta(days=_day)
            await ex("INSERT INTO manual_games (id, organisation_id, season_id, grade_id, played_at, opposition, result, match_format, "
                     " superseded_by_game_id, pair_prefers_import, pairing_locked) "
                     "VALUES (:m, :o, :s, :g, :d, 'Opposition', 'WIN', 'One Day', CAST(:lk AS UUID), :pf, :pf)",
                     m=mid, o=ORG, s=SEASON, g=CLUB_GRADE, d=played_at, lk=str(link) if link else None, pf=link is not None)
            await ex("INSERT INTO manual_batting_innings (manual_game_id, player_id, innings_number, batting_position, runs, balls, "
                     " dismissal_type, not_out, did_not_bat) VALUES (:m, :p, 1, 3, 20, NULL, 'bowled', false, false)", m=mid, p=P[key])
            return mid

        async def ca_claim(key, n):
            await ex("INSERT INTO player_season_stats (player_id, season_id, matches, batting_innings, runs, not_outs, wickets, "
                     " catches, source) VALUES (:p, :s, :m, 0, 0, 0, 0, 0, 'api')", p=P[key], s=SEASON, m=n)
            await ex("INSERT INTO player_season_grade_stats (player_id, season_id, grade_id, matches) VALUES (:p, :s, :g, :m)",
                     p=P[key], s=SEASON, g=CA_GRADE, m=n)

        async def named(key, gid):
            await ex("INSERT INTO game_appearances (game_id, player_id) VALUES (:g, :p)", g=gid, p=P[key])

        # LINKED: 3 matches, each a Cricket Australia game (no scorecard of its own, the player only named) linked to
        # the club's card, which is the copy shown. CA claims the 3 under its own grade name.
        for _ in range(3):
            g = await synced_game()
            await named("LINKED", g)
            await card("LINKED", link=g)
        await ca_claim("LINKED", 3)
        # CARDONLY: 2 matches only the club's book holds. No twin, no claim: filed under the club's own grade.
        for _ in range(2):
            await card("CARDONLY")
        # UNLINKED: a card and a Cricket Australia game for the same match that nothing has linked yet. Two copies
        # are held and both are counted, which is what Card review's Possible doubles is for.
        g = await synced_game()
        await named("UNLINKED", g)
        await card("UNLINKED", played_at=date(2025, 10, 4) + timedelta(days=_day))
        await ca_claim("UNLINKED", 1)
        # MIXED: 2 linked matches and 1 match only the book holds.
        for _ in range(2):
            g = await synced_game()
            await named("MIXED", g)
            await card("MIXED", link=g)
        await card("MIXED")
        await ca_claim("MIXED", 2)

        # A fixture between two sides of the same club: ONE synced game, the club holds a card for each side. Only one
        # card can link to it, so the other side's player has no game to link to.
        async def same_club_fixture(key, d_link_to=None):
            g = await synced_game()
            day = _day
            await named("OTHER", g)
            await named(key, g)
            await card("OTHER", link=g, played_at=date(2025, 10, 4) + timedelta(days=day))
            return await card(key, link=d_link_to, played_at=date(2025, 10, 4) + timedelta(days=day + 1))

        # SHADOW: 2 ordinary linked matches and the player's side of a same-club fixture, left with no link.
        for _ in range(2):
            g = await synced_game()
            await named("SHADOW", g)
            await card("SHADOW", link=g)
        await same_club_fixture("SHADOW")
        await ca_claim("SHADOW", 3)
        # WRONG: the same, but the side's card was linked to an unrelated Women's game.
        for _ in range(2):
            g = await synced_game()
            await named("WRONG", g)
            await card("WRONG", link=g)
        wrong = await synced_game(grade=WOMEN_GRADE)
        await named("WRONG", wrong)
        await same_club_fixture("WRONG", d_link_to=wrong)
        await ca_claim("WRONG", 3)
        # STRANGER: an unlinked card on the same day, but not named in the hidden game. Nothing ties it to it.
        await card("STRANGER", played_at=date(2025, 10, 4) + timedelta(days=_day))
        # NEAREST: one unlinked card with two displaced games inside three days of it, in different grades. The
        # nearer one (1 day, the Women's game) names the grade, not the earlier one (2 days, the CA grade).
        async def hidden_game(grade, day):
            g = await synced_game(grade=grade, day=day)
            await named("HIDER", g)
            await named("NEAREST", g)
            await card("HIDER", link=g, played_at=date(2025, 10, 4) + timedelta(days=day))
        base = _day + 30
        await hidden_game(CA_GRADE, base)
        await hidden_game(WOMEN_GRADE, base + 3)
        await card("NEAREST", played_at=date(2025, 10, 4) + timedelta(days=base + 2))
        # The edges of the rule, each on one unlinked card of the player's with one displaced game near it:
        #   EDGE: exactly three days after the displaced game, so it IS that game (CA grade).
        #   FAR: four days after, so it is not (keeps the club's own grade).
        #   RESERVE: named in the displaced game only as a reserve, so there is nothing to follow.
        #   FOREIGN: the displaced game sits in another club's season, which the rule never follows.
        async def hidden_near(key, grade, day, reserve=False, gid=None):
            g = await synced_game(grade=grade, day=day, gid=gid)
            await named("HIDER", g)
            if reserve:
                await ex("INSERT INTO game_appearances (game_id, player_id, is_reserve) VALUES (:g, :p, true)", g=g, p=P[key])
            else:
                await named(key, g)
            await card("HIDER", link=g, played_at=date(2025, 10, 4) + timedelta(days=day))
        for i, (key, grade, delta, reserve) in enumerate((("EDGE", CA_GRADE, 3, False), ("FAR", CA_GRADE, 4, False),
                                                          ("RESERVE", CA_GRADE, 1, True), ("FOREIGN", FOREIGN_GRADE, 1, False))):
            day = base + 40 + i * 20
            await hidden_near(key, grade, day, reserve)
            await card(key, played_at=date(2025, 10, 4) + timedelta(days=day + delta))
        # NEAR_LO / NEAR_HI: the nearest displaced game wins whatever the games' ids are. In one the nearer game has
        # the lower id and in the other the higher, so a tie-break on the id alone is wrong for one of them.
        for i, key in enumerate(("NEAR_LO", "NEAR_HI")):
            lo, hi = sorted((uuid.uuid4(), uuid.uuid4()))
            near_id, far_id = (lo, hi) if key == "NEAR_LO" else (hi, lo)
            day = base + 140 + i * 30
            await hidden_near(key, CA_GRADE, day, gid=far_id)              # 2 days from the card
            await hidden_near(key, WOMEN_GRADE, day + 3, gid=near_id)      # 1 day from the card
            await card(key, played_at=date(2025, 10, 4) + timedelta(days=day + 2))
        # PAIR_A / PAIR_B: ONE card that two players batted on, each with a displaced game of their own in a different
        # grade. Each player's cell takes only their own game's grade.
        day = base + 220
        await hidden_near("PAIR_A", CA_GRADE, day)
        await hidden_near("PAIR_B", WOMEN_GRADE, day + 2)
        shared = await card("PAIR_A", played_at=date(2025, 10, 4) + timedelta(days=day + 1))
        await ex("INSERT INTO manual_batting_innings (manual_game_id, player_id, innings_number, batting_position, runs, balls, "
                 " dismissal_type, not_out, did_not_bat) VALUES (:m, :p, 1, 4, 11, NULL, 'bowled', false, false)",
                 m=shared, p=P["PAIR_B"])
        await s.commit()


async def header(key) -> int | None:
    async with Session() as s:
        d = await get_player_stats(player_id=str(P[key]), db=s, season_id=None, grade_id=None, last_n_games=None,
                                   start_date=None, end_date=None, categories=None, formats=None, competitions=None, grades=None)
    return (d["career_batting"] or {}).get("games")


async def grid(key) -> dict:
    async with Session() as s:
        return await get_player_team_breakdown(s, str(P[key]), str(ORG), None)


async def board(key) -> int | None:
    """The M a leaderboard row reads: the same call the boards make for the players they return.
    (The batting board itself only lists players with a batting row, and LINKED has none.)"""
    async with Session() as s:
        got = await grid_matches_for_players(s, str(ORG), [str(P[key])])
    return got.get(str(P[key]))


async def main() -> None:
    await build_schema()
    async with engine.begin() as conn:
        for stmt in superseded_ddl.STATEMENTS:
            await conn.execute(text(stmt))
    await seed()

    print("\n-- A LINKED PAIR IS ONE MATCH IN ONE CELL --")
    g = await grid("LINKED")
    check("3 linked matches read 3 in the grid, not 6 (the club card under its own grade plus CA's claim)",
          g["grid_matches"] == 3, str(g["grid_matches"]))
    check("they sit under Cricket Australia's grade name, the one CA's claim is filed under",
          g["season_rows"][0]["grades"] == {CA_NAME: 3}, str(g["season_rows"][0]["grades"]))
    check("the by-grade table names one grade, not the club's name beside the competition's",
          [r["grade_name"] for r in g["rows"]] == [CA_NAME], str([(r["grade_name"], r["matches"]) for r in g["rows"]]))
    check("the profile header reads 3", await header("LINKED") == 3, str(await header("LINKED")))
    check("the batting board agrees", await board("LINKED") == 3, str(await board("LINKED")))

    print("\n-- A CARD NO ONE ELSE HOLDS KEEPS THE GRADE IT WAS TYPED UNDER --")
    g = await grid("CARDONLY")
    check("2 card-only matches read 2 under the club's grade name", g["grid_matches"] == 2
          and g["season_rows"][0]["grades"] == {CLUB_NAME: 2}, str(g["season_rows"][0]["grades"]))
    check("the header reads 2", await header("CARDONLY") == 2, str(await header("CARDONLY")))

    print("\n-- LINKED AND CARD-ONLY MATCHES SIT SIDE BY SIDE --")
    g = await grid("MIXED")
    check("2 linked and 1 card-only read 3: the linked pair under CA's grade, the book's own match under the club's",
          g["grid_matches"] == 3 and g["season_rows"][0]["grades"] == {CA_NAME: 2, CLUB_NAME: 1}, str(g["season_rows"][0]["grades"]))

    print("\n-- AN UNLINKED PAIR IS STILL TWO COPIES, until a person links it --")
    g = await grid("UNLINKED")
    check("a card and a CA game nothing links count twice (Card review's Possible doubles finds them)", g["grid_matches"] == 2, str(g["grid_matches"]))

    print("\n-- A SAME-CLUB FIXTURE: THE SIDE WITHOUT A LINK IS THE GAME THE OTHER SIDE'S CARD HIDES --")
    for key, what in (("SHADOW", "no link"), ("WRONG", "a link to an unrelated Women's game")):
        g = await grid(key)
        check(f"{key} ({what}): 3 matches in one CA cell, not 4", g["grid_matches"] == 3
              and g["season_rows"][0]["grades"] == {CA_NAME: 3}, f"{g['grid_matches']} {g['season_rows'][0]['grades']}")
        # The profile header's own base also adds a card nothing links onto the season total CA gave (the view's
        # `manual_game` branch), which is a separate rule this suite leaves alone, so only the linked-to-wrong
        # case is read through the header here.
        check(f"{key}: the board reads the same 3", await board(key) == 3, str(await board(key)))
        if key == "WRONG":
            check("WRONG: the profile header reads 3", await header(key) == 3, str(await header(key)))
    g = await grid("OTHER")
    check("the other side's player (the card that hides the game holds them) reads 2 (one per fixture) under CA's grade",
          g["grid_matches"] == 2 and g["season_rows"][0]["grades"] == {CA_NAME: 2}, str(g["season_rows"][0]["grades"]))
    g = await grid("STRANGER")
    check("a card on that day for a player the hidden game does not name keeps its own grade",
          g["grid_matches"] == 1 and g["season_rows"][0]["grades"] == {CLUB_NAME: 1}, str(g["season_rows"][0]["grades"]))

    g = await grid("NEAREST")
    check("a card with two displaced games within three days is filed under the nearer one's grade",
          g["grid_matches"] == 1 and g["season_rows"][0]["grades"] == {"Women 1st Grade": 1},
          f"{g['grid_matches']} {g['season_rows'][0]['grades']}")
    check("and the board reads the same 1", await board("NEAREST") == 1, str(await board("NEAREST")))

    print("\n-- THE EDGES OF THE RULE, ON THE PROFILE'S READ AND ON THE BOARDS' --")
    from app.services.aggregations import _grid_clauses, _grid_inputs
    async with Session() as s_:
        gc = await _grid_clauses(s_, str(ORG), None, None)
        batch = await _grid_inputs(s_, [str(v) for v in P.values()], str(ORG), gc)

    def cells(key):
        by_season = batch[str(P[key])]["season_grade_games"]
        return next(iter(by_season.values()), {})
    for key, want, why in (
            ("EDGE", {CA_NAME: 1}, "exactly three days from the displaced game: filed under its grade"),
            ("FAR", {CLUB_NAME: 1}, "four days from it: keeps its own grade"),
            ("RESERVE", {CLUB_NAME: 1}, "named in the displaced game only as a reserve: keeps its own grade"),
            ("FOREIGN", {CLUB_NAME: 1}, "the displaced game is in another club's season: keeps its own grade"),
            ("NEAREST", {"Women 1st Grade": 1}, "two displaced games in range: the nearer one's grade"),
            ("STRANGER", {CLUB_NAME: 1}, "another player's displaced game on the same day: keeps its own grade"),
            ("NEAR_LO", {"Women 1st Grade": 1}, "the nearer game has the lower id: still the nearer one"),
            ("NEAR_HI", {"Women 1st Grade": 1}, "the nearer game has the higher id: still the nearer one"),
            ("PAIR_A", {CA_NAME: 1}, "a card shared with another player: their own displaced game's grade"),
            ("PAIR_B", {"Women 1st Grade": 1}, "a card shared with another player: their own displaced game's grade")):
        g = await grid(key)
        check(f"{key} on the profile ({why})", g["season_rows"][0]["grades"] == want, str(g["season_rows"][0]["grades"]))
        check(f"{key} on the boards' read, all players at once (same cell)", cells(key) == want, str(cells(key)))

    print("\n-- THE DISPLACED-GAME LOOKUP RUNS ONCE, NOT ONCE PER APPEARANCE --")
    # Reported off Shoalwater Bay: the Records page failed for want of a 258 s read. `shadow` was read once, from a
    # correlated LATERAL, so Postgres folded it into that subquery and ran the whole of it (a scan of `games`, joins
    # to `manual_games` and `game_appearances`, an anti-join against `appearances`) for every appearance row. Look
    # at the plan the grid's own statement gets: `shadow` and the pick made from it are CTEs, and nothing under
    # them is run more than once. Presence-safe, so the previous code reports a failure and not a crash.
    seen = []

    @event.listens_for(engine.sync_engine, "before_cursor_execute")
    def _grab(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().startswith("WITH appearances") and "shadow" in statement:
            seen.append((statement, parameters))
    async with Session() as s:
        await grid_matches_for_players(s, str(ORG), [str(P[k]) for k in P])
    event.remove(engine.sync_engine, "before_cursor_execute", _grab)
    check("the grid's statement was captured", len(seen) >= 1, str(len(seen)))

    def walk(node, out=None):
        out = [] if out is None else out
        out.append((node.get("Subplan Name") or "", node.get("Node Type"), node.get("Actual Loops")))
        for ch in node.get("Plans", []) or []:
            walk(ch, out)
        return out
    nodes = []
    if seen:
        stmt, params = seen[0]
        async with engine.connect() as c:
            res = await c.exec_driver_sql("EXPLAIN (ANALYZE, FORMAT JSON) " + stmt, params)
            plan = res.scalar()
            plan = plan[0]["Plan"] if isinstance(plan, list) else __import__("json").loads(plan)[0]["Plan"]
            nodes = walk(plan)
    roots = {n[0]: n[2] for n in nodes if n[0].startswith("CTE ")}
    check("`shadow` is its own CTE in the plan (materialised, not folded into the lateral)", "CTE shadow" in roots, str(sorted(roots)))
    check("so is the pick made from it", "CTE shadow_pick" in roots, str(sorted(roots)))
    check("each is evaluated exactly once", roots.get("CTE shadow") == 1 and roots.get("CTE shadow_pick") == 1, str(roots))

    await engine.dispose()
    print(f"\n{PASS} passed, {FAIL} failed" + ("  ALL OK" if not FAIL else ""))
    sys.exit(1 if FAIL else 0)


asyncio.run(main())
