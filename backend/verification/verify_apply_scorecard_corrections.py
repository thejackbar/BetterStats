"""A club's own list of scorecard corrections is applied to its typed games, safely and undoably.

Hamilton Veterans (Dec 2026) sent a workbook of the figures their database shows against the correct
ones, game by game: about 100 lines across 22 games. `app.scripts.apply_scorecard_corrections` reads that
workbook and edits only the rows it names. This runs the SHIPPED script (its parser, its matching, its
run, its restore and its command line) against Hamilton-shaped games on a real Postgres, with a workbook
built in the club's own layout:

  * the dry run changes nothing and says what it would do;
  * a figure is changed only where the row holds what the club says it holds (compare and set), and a
    line already corrected is reported as done, so a run can be repeated;
  * no game on the date, two games that fit, an unknown player and a stale figure are each skipped and
    listed, never guessed at;
  * removing a line the club typed is held back until --allow-removals;
  * our own innings is worked out from its batters, so only a stored total is set, and a card that does
    not add up is reported;
  * one audit entry per game written (the shape the Audit tab undoes), tagged with the run id, and
    --restore puts every game back exactly;
  * another club's game on the same date is never touched;
  * the season totals follow (the view reads the corrected rows);
  * the guards: a wrong --expect, a missing --by.

THE CONTROL RUN is this file against the previous commit: the script does not exist there, so the first
import fails and nothing passes. There is no earlier behaviour to compare, which is the point: a club had
only the edit screen, one game at a time, with every row to retype.

Run:
  DATABASE_URL=postgresql+asyncpg://postgres:pw@127.0.0.1:5432/bstest \
  python verification/verify_apply_scorecard_corrections.py
"""
from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import tempfile
import uuid
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("SECRET_KEY", "verify-secret-key-for-tests-only")

import openpyxl
from sqlalchemy import text

import verify_records_timing as base
from app.models.db import async_session_maker
from app.scripts import apply_scorecard_corrections as sc
from app.services import premierships_ddl, superseded_ddl

PASS = FAIL = 0
FAILURES: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  ok   {label}")
    else:
        FAIL += 1
        FAILURES.append(label + (f" -- {detail}" if detail else ""))
        print(f"  FAIL {label}" + (f" -- {detail}" if detail else ""))


ORG = "c1000000-0000-0000-0000-000000000001"
OTHER = "c1000000-0000-0000-0000-000000000002"
SEASON, GRADE = "c2000000-0000-0000-0000-000000000001", "c3000000-0000-0000-0000-000000000001"
OSEASON, OGRADE = "c2000000-0000-0000-0000-000000000002", "c3000000-0000-0000-0000-000000000002"
NAMES = ["Gritzalis, J", "Thompson, Roger", "McAdam, Greg", "Barker, Geoffrey", "Crawford, John",
         "Hutchins, Christopher", "Payne, Les", "Forsyth, Phil", "Oakley, Lyndon", "Scott, Robert"]
P = {n: f"c4000000-0000-0000-0000-0000000000{i + 10}" for i, n in enumerate(NAMES)}
G = {k: f"c5000000-0000-0000-0000-00000000000{i}" for i, k in enumerate(
    ["geelong17", "savca17", "perth17", "benalla23", "geelong20", "vic20", "other"], start=1)}


async def ex(sess, sql, **kw):
    await sess.execute(text(sql), kw)


async def game(s, key, org, season, grade, d, home, away, opp):
    await ex(s, "INSERT INTO manual_games (id, organisation_id, season_id, grade_id, played_at, home_team, away_team, "
                "opposition, match_format) VALUES (:i, :o, :s, :g, :d, :h, :a, :p, 'One Day')",
             i=G[key], o=org, s=season, g=grade, d=d, h=home, a=away, p=opp)


async def inn(s, key, n, side, byes=None, lb=None, wides=None, nb=None, total=None, wkts=None, overs=None):
    await ex(s, "INSERT INTO manual_innings (manual_game_id, innings_number, batting_side, byes, leg_byes, wides, no_balls, "
                "total_runs, total_wickets, overs) VALUES (:g, :n, :s, :b, :l, :w, :nb, :t, :k, :ov)",
             g=G[key], n=n, s=side, b=byes, l=lb, w=wides, nb=nb, t=total, k=wkts, ov=overs)


async def bowl(s, key, name, n, overs, mdn, runs, wkts):
    await ex(s, "INSERT INTO manual_bowling_spells (manual_game_id, player_id, innings_number, overs, maidens, runs, wickets, "
                "wides, no_balls, economy) VALUES (:g, :p, :n, :o, :m, :r, :w, 0, 0, :e)",
             g=G[key], p=P[name], n=n, o=overs, m=mdn, r=runs, w=wkts, e=sc._economy(runs, overs))


async def bat(s, key, name, n, runs, balls, out=True):
    await ex(s, "INSERT INTO manual_batting_innings (manual_game_id, player_id, innings_number, runs, balls, fours, sixes, "
                "strike_rate, not_out, did_not_bat) VALUES (:g, :p, :n, :r, :b, 0, 0, :sr, :no, false)",
             g=G[key], p=P[name], n=n, r=runs, b=balls, sr=(round(runs * 100 / balls, 2) if balls else None), no=not out)


async def seed() -> None:
    await base.build_schema()
    async with base.engine.begin() as conn:
        # player_achievements is a lifespan table (main.py); the milestone rebuild after an apply reads it.
        await conn.execute(text(
            "CREATE TABLE IF NOT EXISTS player_achievements (id SERIAL PRIMARY KEY, org_id UUID NOT NULL, player_id UUID, "
            "player_name TEXT NOT NULL, season TEXT, category TEXT NOT NULL, subcategory TEXT, achievement TEXT NOT NULL, "
            "detail TEXT, created_at TIMESTAMPTZ DEFAULT NOW(), season_end TEXT)"))
        for stmt in (*superseded_ddl.STATEMENTS, *premierships_ddl.STATEMENTS):
            await conn.execute(text(stmt))
    async with base.Session() as s:
        for oid, nm, slug in ((ORG, "Hamilton Veterans Cricket Club", "hvcc"), (OTHER, "Other Veterans CC", "other")):
            await ex(s, "INSERT INTO organisations (id, name, slug, is_active) VALUES (:i, :n, :s, true)", i=oid, n=nm, s=slug)
        for sid, gid, oid in ((SEASON, GRADE, ORG), (OSEASON, OGRADE, OTHER)):
            await ex(s, "INSERT INTO seasons (id, organisation_id, name, year) VALUES (:i, :o, 'Summer 2016/17', 2016)", i=sid, o=oid)
            await ex(s, "INSERT INTO grades (id, season_id, name, grassroots_id, category, categories) "
                        "VALUES (:i, :s, 'Border Cup', :g, 'senior', ARRAY['senior'])", i=gid, s=sid, g=gid)
        for nm, pid in P.items():
            await ex(s, "INSERT INTO players (id, organisation_id, name, grassroots_id, status) VALUES (:i, :o, :n, :g, 'active')",
                     i=pid, o=ORG, n=nm, g=pid)

        # Geelong 7 Mar 2017: the club's card holds a wrong bowling line, a spell for a man who did not bowl,
        # two missing spells, and Hamilton's innings is a stored total (199/3) that belongs to another match.
        await game(s, "geelong17", ORG, SEASON, GRADE, date(2017, 3, 7), "Hamilton Over 60s", "Geelong Over 60s", "Geelong Over 60s")
        await inn(s, "geelong17", 1, "opposition", byes=1, lb=1, wides=2, nb=2, total=173, wkts=9, overs=40)
        await inn(s, "geelong17", 2, "us", byes=1, lb=3, wides=4, nb=4, total=199, wkts=3)
        for nm, o, m, r, w in (("Barker, Geoffrey", 6, 1, 18, 2), ("McAdam, Greg", 5, 2, 6, 0),
                               ("Payne, Les", 6, 1, 28, 2), ("Forsyth, Phil", 6, 2, 24, 1)):
            await bowl(s, "geelong17", nm, 1, o, m, r, w)
        await bat(s, "geelong17", "Hutchins, Christopher", 2, 40, 40)
        await bat(s, "geelong17", "Crawford, John", 2, 10, 20)
        # SAVCA Adelaide 6 Mar 2017, and a second game the same day that the sheet's name also half fits
        await game(s, "savca17", ORG, SEASON, GRADE, date(2017, 3, 6), "Hamilton Over 60s", "SAVCA Adelaide Over 60s", "SAVCA Adelaide Over 60s")
        await bowl(s, "savca17", "Gritzalis, J", 1, 3, 0, 5, 1)
        await bowl(s, "savca17", "Thompson, Roger", 1, 4, 0, 12, 4)
        await game(s, "perth17", ORG, SEASON, GRADE, date(2017, 3, 6), "Hamilton Over 60s", "SAVCA Perth Over 60s", "SAVCA Perth Over 60s")
        await bat(s, "perth17", "Barker, Geoffrey", 1, 5, 10)
        # Benalla 5 Feb 2023: a batting score the club says was 24, not 34
        await game(s, "benalla23", ORG, SEASON, GRADE, date(2023, 2, 5), "Hamilton Over 60s", "Benalla Bushrangers Over 60s", "Benalla Bushrangers Over 60s")
        await bat(s, "benalla23", "Scott, Robert", 1, 34, 30, out=False)
        # Geelong 15 Nov 2020: an innings the card never gave Oakley
        await game(s, "geelong20", ORG, SEASON, GRADE, date(2020, 11, 15), "Hamilton Over 60s", "Geelong Over 60s", "Geelong Over 60s")
        await inn(s, "geelong20", 1, "us")
        await bat(s, "geelong20", "Barker, Geoffrey", 1, 20, 30)
        # Vic Country 13 Dec 2020: our innings is worked out from its batters; theirs is a stored 13/0
        await game(s, "vic20", ORG, SEASON, GRADE, date(2020, 12, 13), "Hamilton Over 60s", "Vic Country Over 60s", "Vic Country Over 60s")
        await inn(s, "vic20", 1, "us", byes=2)
        await inn(s, "vic20", 2, "opposition", total=13, wkts=0, overs=40)
        await bat(s, "vic20", "Barker, Geoffrey", 1, 40, 50)
        await bat(s, "vic20", "Forsyth, Phil", 1, 30, 40, out=False)
        # ANOTHER club's game on the same date, with the same team names: never touched
        await game(s, "other", OTHER, OSEASON, OGRADE, date(2017, 3, 7), "Hamilton Over 60s", "Geelong Over 60s", "Geelong Over 60s")
        await ex(s, "INSERT INTO players (id, organisation_id, name, grassroots_id, status) VALUES (:i, :o, 'Barker, Geoffrey', :g, 'active')",
                 i="c4000000-0000-0000-0000-0000000000ff", o=OTHER, g="x-other-barker")
        await ex(s, "INSERT INTO manual_bowling_spells (manual_game_id, player_id, innings_number, overs, maidens, runs, wickets, wides, no_balls) "
                    "VALUES (:g, 'c4000000-0000-0000-0000-0000000000ff', 1, 6, 1, 18, 2, 0, 0)", g=G["other"])
        await s.commit()


# ─── a workbook in the club's own layout ─────────────────────────────────────

def write_book(path: str, players: list[dict], teams: list[dict]) -> None:
    wb = openpyxl.Workbook()
    ws1 = wb.active
    ws1.title = "Indivual Performace Updates"
    ws1["E1"], ws1["I1"], ws1["M1"], ws1["R1"] = ("Correct Batting Records", "Current Stats Data  Base Record",
                                                  "Correct Bowling Records", "Current Stats Database Record")
    for i, row in enumerate(players, start=3):
        for col, v in row.items():
            ws1[f"{col}{i}"] = v
    ws2 = wb.create_sheet("Team Total Updates")
    ws2["F1"], ws2["N1"] = "Correct Innings Score", "Current Database Record"
    for i, row in enumerate(teams, start=3):
        for col, v in row.items():
            ws2[f"{col}{i}"] = v
    wb.save(path)


def bowl_row(name, new, old, old_name=None, **ctx):
    r = dict(ctx)
    r.update({"M": name, "R": old_name or name})
    for col, v in zip("NOPQ", new):
        r[col] = v
    for col, v in zip("STUV", old):
        r[col] = v
    return r


def bat_row(name, new, old):
    r = {"E": name, "I": name, "F": new[0], "G": new[1], "H": new[2]}
    r.update({"J": old[0], "K": old[1], "L": old[2]})
    return r


def build_players() -> list[dict]:
    d = "-"
    rows = []
    rows.append(bowl_row("Barker, Geoffrey", (6, 2, 14, 0), (6, 1, 18, 2), A="2016/17", B="Border Cup",
                         C="Hamilton O60s v Geelong O60s", D=datetime(2017, 3, 7)))
    rows.append(bowl_row("McAdam, Greg", (d, d, d, d), (5, 2, 6, 0)))
    rows.append(bowl_row("Crawford, John", (6, 2, 24, 1), (d, d, d, d)))
    rows.append(bowl_row("Hutchins, Christopher", (3, 0, 5, 1), (d, d, d, d)))
    rows.append(bowl_row("Payne, Les", (6, 1, 31, 2), (6, 1, 30, 2)))                 # the club's "was" is wrong: DB has 28
    rows.append(bowl_row("Nobody, Nigel", (4, 0, 9, 1), (4, 0, 8, 1)))                # on no one's roster
    rows.append(bowl_row("Forsyth, Phil", (6, 2, 24, 1), (6, 2, 24, 0)))               # already right, club's "was" is stale
    rows.append(bowl_row("Cratzalis, John", (0, 0, 0, 0), (3, 0, 5, 1), old_name="Gritzalis, J",
                         C="Hamilton O60s v SAVCA Adelaide O60s", D=datetime(2017, 3, 6)))
    rows.append(bowl_row("Thompson, Roger", (3.5, 0, 12, 4), (4, 0, 12, 4)))
    rows.append({**bat_row("Scott, Robert", (24, 30, "N"), (34, 30, "N")),
                 "C": "Hamilton O60s v Benalla Bushrangers O60s", "D": datetime(2023, 2, 5)})
    rows.append({**bat_row("Oakley, Lyndon", (0, 2, "Y"), (d, d, None)),
                 "C": "Hamilton O60s v Geelong O60s", "D": datetime(2020, 11, 15)})
    rows.append(bowl_row("Barker, Geoffrey", (4, 0, 17, 1), (d, d, d, d),
                         C="Hamilton O60s v Warrandyte O60s", D=datetime(2019, 2, 5)))   # no game on that date
    rows.append(bowl_row("Barker, Geoffrey", (4, 0, 17, 1), (d, d, d, d),
                         C="Hamilton O60s v SAVCA O60s", D=datetime(2017, 3, 6)))        # fits two games equally
    return rows


def build_teams() -> list[dict]:
    return [
        {"A": "2016/17", "B": "Border Cup", "C": "Hamilton O60s v Geelong O60s", "D": datetime(2017, 3, 7),
         "E": "Hamilton O60s", "F": 152, "G": 0, "H": 0, "I": 1, "J": 2, "K": 155, "L": 5, "M": 40,
         "N": 187, "O": 4, "P": 4, "Q": 3, "R": 1, "S": 199, "T": 3, "U": 40},
        {"E": "Geelong O60s", "F": 123, "G": 2, "H": 2, "I": 1, "J": 1, "K": 129, "L": 9, "M": 40,
         "S": 173, "T": 9, "U": 40},
        {"A": "2020/21", "B": "Over 60s Mixed", "C": "Hamilton O60s v Vic Country O60s", "D": datetime(2020, 12, 13),
         "E": "Hamilton O60s", "K": 80, "L": 2, "S": 72, "T": 1},
        {"E": "Vic Country O60s", "F": 154, "G": 4, "H": 0, "I": 5, "J": 4, "K": 167, "L": 4, "M": 40,
         "N": 13, "O": 0, "P": 0, "Q": 0, "R": 0, "S": 13, "T": 0, "U": 40},
    ]


# ─── reading the database back ───────────────────────────────────────────────

async def fingerprint() -> dict:
    """Every row of every game, without ids: what a restore must put back."""
    async with async_session_maker() as s:
        out = {}
        for name, sql in (
            ("bowl", "SELECT g.played_at, p.name, b.innings_number, b.overs, b.maidens, b.runs, b.wickets, b.economy "
                     "FROM manual_bowling_spells b JOIN manual_games g ON g.id = b.manual_game_id JOIN players p ON p.id = b.player_id"),
            ("bat", "SELECT g.played_at, p.name, b.innings_number, b.runs, b.balls, b.strike_rate, b.not_out, b.fours "
                    "FROM manual_batting_innings b JOIN manual_games g ON g.id = b.manual_game_id JOIN players p ON p.id = b.player_id"),
            ("inn", "SELECT g.played_at, i.innings_number, i.batting_side, i.byes, i.leg_byes, i.wides, i.no_balls, "
                    "i.total_runs, i.total_wickets, i.overs FROM manual_innings i JOIN manual_games g ON g.id = i.manual_game_id"),
            ("game", "SELECT id::text, winning_team, result FROM manual_games"),
        ):
            rows = (await s.execute(text(sql))).all()
            out[name] = sorted(tuple(str(c) for c in r) for r in rows)
        return out


async def one(sql: str, **kw):
    async with async_session_maker() as s:
        return (await s.execute(text(sql), kw)).first()


async def spell(key: str, name: str):
    return await one("SELECT overs, maidens, runs, wickets, economy, innings_number FROM manual_bowling_spells "
                     "WHERE manual_game_id = CAST(:g AS UUID) AND player_id = CAST(:p AS UUID)", g=G[key], p=P[name])


async def innings(key: str, n: int):
    return await one("SELECT byes, leg_byes, wides, no_balls, total_runs, total_wickets, overs FROM manual_innings "
                     "WHERE manual_game_id = CAST(:g AS UUID) AND innings_number = :n", g=G[key], n=n)


async def season_wkts(name: str) -> int:
    r = await one("SELECT COALESCE(SUM(wickets), 0) FROM v_effective_player_season_stats "
                  "WHERE player_id = CAST(:p AS UUID) AND source = 'manual_game'", p=P[name])
    return int(r[0])


def by_status(out, status):
    return [r for r in out["results"] if r.status == status]


def about(out, text_):
    return [r for r in out["results"] if text_ in (r.detail or "") or text_ in (r.edit.name_old or "")]


async def main() -> None:
    await seed()
    book = os.path.join(tempfile.mkdtemp(), "errors.xlsx")
    write_book(book, build_players(), build_teams())
    edits = sc.parse_workbook(book)

    print("\n== the workbook is read the way the club laid it out")
    kinds = sorted({(e.kind, e.action) for e in edits})
    check("batting and bowling, change add and remove, and team lines are all read",
          kinds == [("bat", "add"), ("bat", "change"), ("bowl", "add"), ("bowl", "change"), ("bowl", "remove"), ("team", "change")],
          str(kinds))
    cr = next(e for e in edits if e.name_new == "Cratzalis, John")
    check("a spell the club corrects to 0-0-0-0 is read as 'never bowled'", cr.action == "remove" and cr.name_old == "Gritzalis, J")
    hut = next(e for e in edits if e.name_old == "Hutchins, Christopher")
    check("a '-' beside a correct spell is read as a spell the card lacks", hut.action == "add" and hut.new["wickets"] == 1.0)
    vc = next(e for e in edits if e.kind == "team" and e.name_old == "Vic Country O60s")
    check("a team line keeps only the figures that differ (overs and no balls were the same)", set(vc.new) == {"bat", "wides", "lb", "byes", "total", "wkts"}, str(vc.new))
    try:
        bad = os.path.join(tempfile.mkdtemp(), "bad.xlsx")
        openpyxl.Workbook().save(bad)
        sc.parse_workbook(bad)
        check("a workbook that is not that shape is refused", False)
    except SystemExit:
        check("a workbook that is not that shape is refused", True)

    print("\n== dry run: says what it would do, changes nothing")
    before = await fingerprint()
    other_before = await one("SELECT overs, maidens, runs, wickets FROM manual_bowling_spells WHERE manual_game_id = CAST(:g AS UUID)", g=G["other"])
    dry = await sc.run(ORG, edits, apply=False)
    check("the dry run leaves every row as it was", await fingerprint() == before)
    check("it plans changes, and writes no audit entry", dry["planned"] > 0 and (await one("SELECT count(*) FROM manual_edit_logs"))[0] == 0)
    check("it names the games it would write", len(dry["games"]) == 5, str(dry["games"]))

    print("\n== what is applied, skipped and held")
    check("a stale 'was' figure (the club says runs 30, the card holds 28) is skipped, not forced",
          any(r.status == "skip" and "not what the club says" in r.detail for r in about(dry, "Payne")))
    check("a player on no roster is skipped with a reason", any(r.status == "skip" and "no one is called" in r.detail for r in about(dry, "Nobody")))
    check("a date with no typed game skips its lines", any(r.status == "skip" and "no typed game on 2019-02-05" in r.detail for r in dry["results"]))
    check("two games that fit equally skip the line, not pick one",
          any(r.status == "skip" and "fit" in r.detail and "2017-03-06" in r.detail for r in dry["results"]))
    check("a correction already in place is reported done", any(r.status == "already" and "Forsyth" in (r.edit.name_old or "") for r in dry["results"]))
    held = {r.edit.name_old for r in by_status(dry, "held")}
    check("removing a line the club typed is held back by default", held == {"McAdam, Greg", "Gritzalis, J"}, str(held))
    check("the Cratzalis/Gritzalis spelling is listed for the club, not applied", any("Cratzalis" in n for n in dry["notes"]), str(dry["notes"]))
    stored = [r for r in dry["results"] if r.edit.name_old == "Hamilton O60s" and r.edit.when == date(2017, 3, 7)]
    check("a stored total on our innings is set", len(stored) == 1 and stored[0].status == "apply" and "total 199 -> 155" in stored[0].detail,
          str([(r.status, r.detail) for r in stored]))
    derived = [r for r in dry["results"] if r.edit.name_old == "Hamilton O60s" and r.edit.when == date(2020, 12, 13)]
    check("our innings with no stored total is NOT set; the card's own sum is reported",
          len(derived) == 1 and derived[0].status == "info" and "adds to 72" in derived[0].detail, str([(r.status, r.detail) for r in derived]))

    print("\n== the guards")
    for expect, by, label in ((dry["planned"] + 1, "Elton", "a wrong --expect is refused"), (dry["planned"], None, "a missing --by is refused")):
        try:
            await sc.run(ORG, edits, apply=True, expect=expect, by=by)
            check(label, False)
        except SystemExit:
            check(label, True)
    check("a refused apply changed nothing", await fingerprint() == before)

    print("\n== apply")
    out = await sc.run(ORG, edits, apply=True, expect=dry["planned"], by="Elton")
    check("apply makes exactly the planned changes", out["applied"] and out["planned"] == dry["planned"])
    check("a wrong bowling line is corrected (Barker 6-1-18-2 -> 6-2-14-0)", tuple(map(float, (await spell("geelong17", "Barker, Geoffrey"))[:4])) == (6, 2, 14, 0))
    check("economy follows the corrected figures", float((await spell("geelong17", "Barker, Geoffrey"))[4]) == 2.33)
    check("a missing spell is added in the opposition's batting innings (Crawford 6-2-24-1)",
          (lambda r: r is not None and tuple(map(float, r[:4])) == (6, 2, 24, 1) and r[5] == 1)(await spell("geelong17", "Crawford, John")))
    check("overs written as 3.5 stay 3.5", float((await spell("savca17", "Thompson, Roger"))[0]) == 3.5)
    check("a batting score is corrected and its strike rate recomputed (34 -> 24 off 30 = 80.0)",
          (lambda r: r[0] == 24 and float(r[1]) == 80.0)(await one(
              "SELECT runs, strike_rate FROM manual_batting_innings WHERE manual_game_id = CAST(:g AS UUID)", g=G["benalla23"])))
    oak = await one("SELECT runs, balls, not_out, fours, sixes, innings_number FROM manual_batting_innings "
                    "WHERE manual_game_id = CAST(:g AS UUID) AND player_id = CAST(:p AS UUID)", g=G["geelong20"], p=P["Oakley, Lyndon"])
    check("a missing innings is added (0 off 2, out, boundaries default 0, same innings as the others)",
          oak is not None and tuple(oak) == (0, 2, False, 0, 0, 1), str(oak))
    check("the opposition's total is corrected (173/9 -> 129/9)", tuple((await innings("geelong17", 1))[4:6]) == (129, 9))
    check("our stored total and its itemised extras are corrected (199/3 -> 155/5; wides 4 -> 0, byes 1 -> 2)",
          (lambda r: (r[0], r[2], r[4], r[5]) == (2, 0, 155, 5))(await innings("geelong17", 2)), str(await innings("geelong17", 2)))
    check("our innings with no stored total stays unstored", (await innings("vic20", 1))[4] is None)
    check("the opposition's stored 13/0 becomes 167/4", tuple((await innings("vic20", 2))[4:6]) == (167, 4))
    check("the held removals are still on the card", await spell("geelong17", "McAdam, Greg") is not None and await spell("savca17", "Gritzalis, J") is not None)
    check("a skipped line changed nothing (Payne 6-1-28-2)", tuple(map(float, (await spell("geelong17", "Payne, Les"))[:4])) == (6, 1, 28, 2))
    check("another club's game on the same date is untouched",
          tuple(await one("SELECT overs, maidens, runs, wickets FROM manual_bowling_spells WHERE manual_game_id = CAST(:g AS UUID)", g=G["other"])) == tuple(other_before))
    logs = (await one("SELECT count(*) FROM manual_edit_logs WHERE after_json->>'corrections_run' = :r", r=out["run_id"]))[0]
    check("one audit entry per game written, tagged with the run", logs == len(out["games"]) == 5, f"{logs} vs {len(out['games'])}")
    log = await one("SELECT action, target_table, before_json IS NOT NULL, summary FROM manual_edit_logs ORDER BY id DESC LIMIT 1")
    check("the entry is the edit screen's own kind, with a before snapshot and the run id in its summary",
          log[0] == "update" and log[1] == "manual_games" and log[2] and out["run_id"] in log[3], str(log))
    check("the season totals follow: Barker lost two wickets, Crawford gained one",
          await season_wkts("Barker, Geoffrey") == 0 and await season_wkts("Crawford, John") == 1,
          f"{await season_wkts('Barker, Geoffrey')} {await season_wkts('Crawford, John')}")

    print("\n== a second run is safe")
    mid = await fingerprint()
    again = await sc.run(ORG, edits, apply=False)
    check("a repeat plans nothing new (every correction reads as already done)", again["planned"] == 0, str(again["planned"]))
    check("the corrected lines now read as already done", len(by_status(again, "already")) >= 9, str(len(by_status(again, "already"))))

    print("\n== removals, when asked for")
    rem = await sc.run(ORG, edits, apply=True, allow_removals=True, expect=2, by="Elton")
    check("--allow-removals removes exactly the two lines the club says never happened", rem["planned"] == 2)
    check("McAdam's spell and the Gritzalis spell are gone, and nothing else was touched",
          await spell("geelong17", "McAdam, Greg") is None and await spell("savca17", "Gritzalis, J") is None
          and (await spell("savca17", "Thompson, Roger")) is not None)

    print("\n== restore")
    await sc.restore(rem["run_id"], ORG, "Elton")
    check("restoring the removal run puts the two spells back exactly", await fingerprint() == mid)
    await sc.restore(out["run_id"], ORG, "Elton")
    check("restoring the first run puts every game back exactly as it was", await fingerprint() == before)
    check("both runs' entries are marked undone",
          (await one("SELECT count(*) FROM manual_edit_logs WHERE after_json->>'corrections_run' IS NOT NULL AND undone_at IS NULL"))[0] == 0)
    try:
        await sc.restore(out["run_id"], ORG, "Elton")
        check("a run restores once", False)
    except SystemExit:
        check("a run restores once", True)

    print("\n== the command line")
    env = {**os.environ, "SECRET_KEY": "x"}
    cmd = [sys.executable, "-m", "app.scripts.apply_scorecard_corrections", ORG, "--xlsx", book]
    root = str(Path(__file__).resolve().parent.parent)
    res = subprocess.run(cmd, capture_output=True, text=True, env=env, cwd=root)
    check("the command line dry run prints the plan and writes nothing",
          res.returncode == 0 and "Dry run" in res.stdout and "APPLY" in res.stdout and await fingerprint() == before,
          (res.stdout + res.stderr)[-400:])
    res = subprocess.run(cmd + ["--apply", "--expect", "1", "--by", "Elton"], capture_output=True, text=True, env=env, cwd=root)
    check("the command line refuses a wrong --expect", res.returncode != 0 and "Refusing" in (res.stdout + res.stderr))

    print(f"\n{PASS} passed, {FAIL} failed")
    if FAILURES:
        print("FAILED:\n  " + "\n  ".join(FAILURES))
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
