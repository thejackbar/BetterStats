"""Every typed scorecard is checked for the sums that did not add up on Hamilton Veterans' cards.

Hamilton Veterans (Dec 2026): while their error sheet was worked through, the wrong cards all failed the same
few sums and each was found by hand. `app.scripts.audit_manual_game_totals` runs those sums over every typed
game a club holds. This runs the SHIPPED script (its loader, its checks, its report and its command line) on a
real Postgres against games built to fail one sum each, plus games that must pass:

  * a clean game says nothing, including overs written 12.3 + 7.3 = 20 and a did-not-bat row that is not "out for 0";
  * a game between two club sides (both innings "us", our total worked out from its batters) says nothing;
  * a total typed in the wickets box, bowlers short of the innings' overs and runs (the Geelong 2017 shape),
    an unknown bowler (the Portland 2013 shape), batters and extras against a stored total, dismissals against
    wickets, bowlers' wickets above the innings lost, out for 0 with no balls, and a player on the list twice
    are each reported once, as the kind they are, with the figures in the sentence;
  * out for 0 is only reported where other batters on the innings have balls faced (an old scorebook card is not flagged);
  * a check is skipped where the card does not hold what it needs (no overs, one sundries figure);
  * another club's games are never read, and the audit writes nothing (a before and after fingerprint);
  * the command line prints the report, resolves a slug, writes the CSV, and refuses an unknown club.

THE CONTROL RUN is this file against the previous commit: the script does not exist there, so the first import
fails and nothing passes. There was no earlier check to compare: a club found these one game at a time.

Run:
  DATABASE_URL=postgresql+asyncpg://postgres:pw@127.0.0.1:5432/bstest \
  python verification/verify_audit_manual_game_totals.py
"""
from __future__ import annotations

import asyncio
import csv
import os
import subprocess
import sys
import tempfile
from datetime import date
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("SECRET_KEY", "verify-secret-key-for-tests-only")

from sqlalchemy import text

import verify_records_timing as base
from app.scripts import audit_manual_game_totals as audit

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


ORG = "d1000000-0000-0000-0000-000000000001"
OTHER = "d1000000-0000-0000-0000-000000000002"
SEASON, GRADE = "d2000000-0000-0000-0000-000000000001", "d3000000-0000-0000-0000-000000000001"
OSEASON, OGRADE = "d2000000-0000-0000-0000-000000000002", "d3000000-0000-0000-0000-000000000002"
NAMES = ["Alpha, A", "Bravo, B", "Charlie, C", "Delta, D", "Echo, E", "Foxtrot, F", "Golf, G", "Hotel, H"]
P = {n: f"d4000000-0000-0000-0000-0000000000{i + 10}" for i, n in enumerate(NAMES)}
OP = "d4000000-0000-0000-0000-0000000000ff"
DUP = "d4000000-0000-0000-0000-0000000000fe"
KEYS = ["clean", "twosides", "wrongbox", "geelong", "portland", "zero", "scorebook", "mismatch", "wickets", "twice", "sparse", "other"]
G = {k: f"d5000000-0000-0000-0000-0000000000{i + 10}" for i, k in enumerate(KEYS)}


async def ex(sess, sql, **kw):
    await sess.execute(text(sql), kw)


async def game(s, key, org, season, grade, d, away):
    await ex(s, "INSERT INTO manual_games (id, organisation_id, season_id, grade_id, played_at, home_team, away_team, "
                "opposition, match_format) VALUES (:i, :o, :s, :g, :d, 'Hamilton Over 60s', :a, :a, 'One Day')",
             i=G[key], o=org, s=season, g=grade, d=d, a=away)


async def inn(s, key, n, side, byes=None, lb=None, wides=None, nb=None, extras=None, total=None, wkts=None, overs=None):
    await ex(s, "INSERT INTO manual_innings (manual_game_id, innings_number, batting_side, byes, leg_byes, wides, no_balls, "
                "extras_total, total_runs, total_wickets, overs) VALUES (:g, :n, :s, :b, :l, :w, :nb, :e, :t, :k, :ov)",
             g=G[key], n=n, s=side, b=byes, l=lb, w=wides, nb=nb, e=extras, t=total, k=wkts,
             ov=None if overs is None else Decimal(str(overs)))


async def bowl(s, key, name, n, overs, runs, wkts, pid=None):
    await ex(s, "INSERT INTO manual_bowling_spells (manual_game_id, player_id, innings_number, overs, maidens, runs, wickets, "
                "wides, no_balls) VALUES (:g, :p, :n, :o, 0, :r, :w, 0, 0)",
             g=G[key], p=pid or P[name], n=n, o=Decimal(str(overs)), r=runs, w=wkts)


async def bat(s, key, name, n, runs, balls, out=True, dnb=False):
    await ex(s, "INSERT INTO manual_batting_innings (manual_game_id, player_id, innings_number, runs, balls, fours, sixes, "
                "strike_rate, not_out, did_not_bat) VALUES (:g, :p, :n, :r, :b, 0, 0, NULL, :no, :d)",
             g=G[key], p=P[name], n=n, r=runs, b=balls, no=not out, d=dnb)


async def seed() -> None:
    await base.build_schema()
    async with base.Session() as s:
        for oid, nm, slug in ((ORG, "Audit Veterans CC", "avcc"), (OTHER, "Other Veterans CC", "other-vcc")):
            await ex(s, "INSERT INTO organisations (id, name, slug, is_active) VALUES (:i, :n, :s, true)", i=oid, n=nm, s=slug)
        for sid, gid, oid in ((SEASON, GRADE, ORG), (OSEASON, OGRADE, OTHER)):
            await ex(s, "INSERT INTO seasons (id, organisation_id, name, year) VALUES (:i, :o, 'Summer 2016/17', 2016)", i=sid, o=oid)
            await ex(s, "INSERT INTO grades (id, season_id, name, grassroots_id, category, categories) "
                        "VALUES (:i, :s, 'Border Cup', :g, 'senior', ARRAY['senior'])", i=gid, s=sid, g=gid)
        for nm, pid in P.items():
            await ex(s, "INSERT INTO players (id, organisation_id, name, grassroots_id, status) VALUES (:i, :o, :n, :g, 'active')",
                     i=pid, o=ORG, n=nm, g=pid)
        await ex(s, "INSERT INTO players (id, organisation_id, name, grassroots_id, status) VALUES (:i, :o, 'Other, O', 'x', 'active')",
                 i=OP, o=OTHER)

        # 1. CLEAN. Ours: 115 off the bat + 5 extras = 120, four out, four wickets stored. A did-not-bat row (out flag,
        #    0 runs, no balls) must not read as "out for 0". Theirs: 98 off the bowlers + 2 byes and leg byes = 100,
        #    overs written 12.3 + 7.3 = 20, three wickets taken against three lost.
        await game(s, "clean", ORG, SEASON, GRADE, date(2017, 3, 1), "Clean Over 60s")
        await inn(s, "clean", 1, "us", byes=2, lb=1, wides=2, nb=0, total=120, wkts=4, overs=30)
        for nm, r, b, o in (("Alpha, A", 50, 60, True), ("Bravo, B", 30, 40, True), ("Charlie, C", 20, 30, True),
                            ("Delta, D", 10, 20, True), ("Echo, E", 5, 10, False)):
            await bat(s, "clean", nm, 1, r, b, out=o)
        await bat(s, "clean", "Foxtrot, F", 1, 0, None, out=True, dnb=True)
        await inn(s, "clean", 2, "opposition", byes=1, lb=1, wides=3, nb=0, total=100, wkts=3, overs=20)
        await bowl(s, "clean", "Golf, G", 2, "12.3", 62, 2)
        await bowl(s, "clean", "Hotel, H", 2, "7.3", 36, 1)

        # 2. TWO CLUB SIDES (both innings "us"): total worked out from batters, byes 3, wides 7, no stored total or wickets.
        await game(s, "twosides", ORG, SEASON, GRADE, date(2017, 3, 2), "Hamilton Over 70s")
        await inn(s, "twosides", 1, "us", byes=3, lb=0, wides=7, nb=0, overs=20)
        await bat(s, "twosides", "Alpha, A", 1, 60, 70)
        await bat(s, "twosides", "Bravo, B", 1, 40, 50, out=False)
        await bowl(s, "twosides", "Golf, G", 1, 20, 107, 4)
        await inn(s, "twosides", 2, "us", byes=0, lb=0, wides=0, nb=0, overs=15)
        await bat(s, "twosides", "Golf, G", 2, 70, 80, out=False)
        await bowl(s, "twosides", "Alpha, A", 2, 15, 70, 1)

        # 3. WRONG BOX: the opposition total typed into the wickets box, total left blank.
        await game(s, "wrongbox", ORG, SEASON, GRADE, date(2017, 3, 3), "Warrandyte Over 60s")
        await inn(s, "wrongbox", 2, "opposition", wkts=180, overs=32)

        # 4. GEELONG: opposition 129/9 in 40, bowlers add to 37 overs and 116 runs, byes 1 and leg byes 1.
        await game(s, "geelong", ORG, SEASON, GRADE, date(2017, 3, 7), "Geelong Over 60s")
        await inn(s, "geelong", 1, "opposition", byes=1, lb=1, wides=2, nb=0, total=129, wkts=9, overs=40)
        await bowl(s, "geelong", "Alpha, A", 1, 10, 30, 3)
        await bowl(s, "geelong", "Bravo, B", 1, 10, 30, 2)
        await bowl(s, "geelong", "Charlie, C", 1, 10, 30, 2)
        await bowl(s, "geelong", "Delta, D", 1, 7, 26, 2)

        # 5. PORTLAND: ours 156/8 in 34 overs; the bowlers named add to 31 overs and 140 runs (one bowler missing), byes 2 and leg byes 2.
        await game(s, "portland", ORG, SEASON, GRADE, date(2013, 11, 17), "Portland Over 60s")
        await inn(s, "portland", 1, "us", byes=2, lb=2, wides=0, nb=0, total=156, wkts=8, overs=34)
        await bowl(s, "portland", "Alpha, A", 1, 16, 70, 4)
        await bowl(s, "portland", "Bravo, B", 1, 15, 70, 4)

        # 6. ZERO: out for 0 with no balls faced, otherwise adds up (30 + 0 + 20 = 50, two out, two wickets).
        await game(s, "zero", ORG, SEASON, GRADE, date(2020, 2, 5), "Zero Over 60s")
        await inn(s, "zero", 1, "us", byes=0, lb=0, wides=0, nb=0, total=50, wkts=2)
        await bat(s, "zero", "Alpha, A", 1, 30, 40)
        await bat(s, "zero", "Bravo, B", 1, 0, None, out=True)
        await bat(s, "zero", "Charlie, C", 1, 20, 25, out=False)

        # 6b. SCOREBOOK: an old card with no balls faced for anyone: a duck is a duck, nothing to flag. 40 + 0 + 10 = 50, two out.
        await game(s, "scorebook", ORG, SEASON, GRADE, date(2012, 2, 5), "Scorebook Over 60s")
        await inn(s, "scorebook", 1, "us", byes=0, lb=0, wides=0, nb=0, total=50, wkts=2)
        await bat(s, "scorebook", "Alpha, A", 1, 40, None)
        await bat(s, "scorebook", "Bravo, B", 1, 0, None, out=True)
        await bat(s, "scorebook", "Charlie, C", 1, 10, None, out=False)

        # 7. MISMATCH: batters 60 + 30 + extras 5 = 95 against a stored 100, and two out against five wickets.
        await game(s, "mismatch", ORG, SEASON, GRADE, date(2020, 3, 1), "Mismatch Over 60s")
        await inn(s, "mismatch", 1, "us", byes=5, lb=0, wides=0, nb=0, total=100, wkts=5)
        await bat(s, "mismatch", "Alpha, A", 1, 60, 70)
        await bat(s, "mismatch", "Bravo, B", 1, 30, 40)

        # 8. WICKETS: theirs 60 off 10 overs for 2, the bowler took 3. Overs and runs match, so only wickets fail.
        await game(s, "wickets", ORG, SEASON, GRADE, date(2020, 4, 1), "Wickets Over 60s")
        await inn(s, "wickets", 1, "opposition", byes=0, lb=0, wides=0, nb=0, total=60, wkts=2, overs=10)
        await bowl(s, "wickets", "Golf, G", 1, 10, 60, 3)

        # 9. TWICE: the same name on one innings' list under two player records (a duplicate player; the table
        #    itself refuses one player twice). No innings row, so nothing else can fire.
        await game(s, "twice", ORG, SEASON, GRADE, date(2020, 5, 1), "Twice Over 60s")
        await ex(s, "INSERT INTO players (id, organisation_id, name, grassroots_id, status) VALUES (:i, :o, 'Alpha, A', 'dup-alpha', 'active')",
                 i=DUP, o=ORG)
        await bat(s, "twice", "Alpha, A", 1, 12, 20)
        await ex(s, "INSERT INTO manual_batting_innings (manual_game_id, player_id, innings_number, runs, balls, fours, sixes, strike_rate, "
                    "not_out, did_not_bat) VALUES (:g, :p, 1, 15, 22, 0, 0, NULL, false, false)", g=G["twice"], p=DUP)

        # 10. SPARSE: nothing to compare against. One sundries figure, no overs, no wickets: every check is skipped.
        await game(s, "sparse", ORG, SEASON, GRADE, date(2020, 6, 1), "Sparse Over 60s")
        await inn(s, "sparse", 1, "opposition", extras=9, total=120)
        await bowl(s, "sparse", "Golf, G", 1, 10, 80, 2)

        # 11. ANOTHER CLUB's game, with the same sort of defects: never read for ORG.
        await game(s, "other", OTHER, OSEASON, OGRADE, date(2017, 3, 7), "Geelong Over 60s")
        await inn(s, "other", 1, "opposition", wkts=167, overs=40)
        await ex(s, "INSERT INTO manual_bowling_spells (manual_game_id, player_id, innings_number, overs, maidens, runs, wickets, wides, no_balls) "
                    "VALUES (:g, :p, 1, 6, 1, 18, 2, 0, 0)", g=G["other"], p=OP)
        await s.commit()


async def fingerprint() -> str:
    async with base.Session() as s:
        parts = []
        for t in ("manual_games", "manual_innings", "manual_batting_innings", "manual_bowling_spells", "players", "organisations"):
            parts.append((await s.execute(text(
                f"SELECT COUNT(*)::text || ':' || COALESCE(md5(string_agg(x::text, '|' ORDER BY x::text)), '') FROM {t} x"))).scalar())
        for t in ("manual_edit_logs", "manual_fielding_stats", "manual_game_roles"):
            try:
                parts.append((await s.execute(text(
                    f"SELECT COUNT(*)::text || ':' || COALESCE(md5(string_agg(x::text, '|' ORDER BY x::text)), '') FROM {t} x"))).scalar())
            except Exception:
                await s.rollback()
        return "|".join(parts)


def by_game(rows):
    out = {}
    for r in rows:
        out.setdefault(r["date"], []).append((r["check"], r["detail"]))
    return out


async def main() -> None:
    await seed()
    before = await fingerprint()
    res = await audit.run(ORG)
    found = by_game(res["rows"])
    kinds = lambda d: sorted(k for k, _ in found.get(d, []))
    text_of = lambda d: " || ".join(t for _, t in found.get(d, []))

    print("\n== games that must pass")
    check("the audit read every typed game of the club and none of the other club's", res["games"] == 11, str(res["games"]))
    check("a clean game, with overs written 12.3 + 7.3 and a did-not-bat row, reports nothing", "2017-03-01" not in found, text_of("2017-03-01"))
    check("a game between two club sides (our totals worked out from batters) reports nothing", "2017-03-02" not in found, text_of("2017-03-02"))
    check("an old card with no balls faced for anyone does not flag its duck as NOT BATTED", "2012-02-05" not in found, text_of("2012-02-05"))
    check("a card with one sundries figure and no overs or wickets has every check skipped", "2020-06-01" not in found, text_of("2020-06-01"))

    print("\n== games that must be flagged, as exactly the kind they are")
    check("a total typed in the wickets box is WRONG BOX and nothing else", kinds("2017-03-03") == ["WRONG BOX"], str(kinds("2017-03-03")))
    check("... it names the 180 and says the total is blank", "180" in text_of("2017-03-03") and "blank" in text_of("2017-03-03"))
    check("bowlers short of overs and runs (Geelong) is OVERS and RUNS only", kinds("2017-03-07") == ["OVERS", "RUNS"], str(kinds("2017-03-07")))
    check("... 37 overs against 40, and 116 + 2 = 118 against 129",
          "37 overs, the innings is 40" in text_of("2017-03-07") and "116 runs + byes and leg byes 2 = 118" in text_of("2017-03-07")
          and "innings is 129" in text_of("2017-03-07"), text_of("2017-03-07"))
    check("an unknown bowler (Portland) is OVERS and RUNS only", kinds("2013-11-17") == ["OVERS", "RUNS"], str(kinds("2013-11-17")))
    check("... 31 overs against 34, and 140 + 4 = 144 against 156",
          "31 overs, the innings is 34" in text_of("2013-11-17") and "= 144" in text_of("2013-11-17") and "innings is 156" in text_of("2013-11-17"),
          text_of("2013-11-17"))
    check("out for 0 with no balls is NOT BATTED only, and names the batter", kinds("2020-02-05") == ["NOT BATTED"]
          and "Bravo, B" in text_of("2020-02-05"), text_of("2020-02-05"))
    check("batters + extras against a stored total, and outs against wickets, are BATTERS and DISMISSALS",
          kinds("2020-03-01") == ["BATTERS", "DISMISSALS"], str(kinds("2020-03-01")))
    check("... 60 + 30 + 5 = 95 against 100, and 2 out against 5", "= 95, stored total 100" in text_of("2020-03-01")
          and "2 batters out on the card, 5 wickets stored" in text_of("2020-03-01"), text_of("2020-03-01"))
    check("bowlers taking more wickets than the innings lost is WICKETS only", kinds("2020-04-01") == ["WICKETS"], str(kinds("2020-04-01")))
    check("one name on the batting list twice (a duplicate player record) is TWICE only", kinds("2020-05-01") == ["TWICE"], str(kinds("2020-05-01")))
    check("exactly seven games are flagged, and the summary counts agree", res["flagged"] == 7
          and res["kinds"] == {"WRONG BOX": 1, "OVERS": 2, "RUNS": 2, "NOT BATTED": 1, "BATTERS": 1, "DISMISSALS": 1, "WICKETS": 1, "TWICE": 1},
          f"{res['flagged']} {res['kinds']}")

    print("\n== the pure checks, where the database would refuse the shape")
    g = {"id": "x"}
    inn_ = {"side": "us", "byes": 0, "leg_byes": 0, "wides": 0, "no_balls": 0, "penalty": None, "extras_total": None,
            "total": 40, "wickets": 1, "overs": None}
    twice = audit.check_game(g, {1: inn_}, [dict(innings=1, player="A", runs=20, balls=10, not_out=False, dnb=False),
                                            dict(innings=1, player="A", runs=20, balls=10, not_out=True, dnb=False)], [])
    check("two rows for one player in an innings is TWICE", [k for k, _ in twice] == ["TWICE"], str(twice))
    over_ten = audit.check_game(g, {1: {**inn_, "total": 167, "wickets": 167}}, [], [])
    check("wickets above ten with a total beside them is WRONG BOX and names the total",
          [k for k, _ in over_ten] == ["WRONG BOX"] and "total of 167" in over_ten[0][1], str(over_ten))
    check("overs arithmetic works in balls, not decimals (5.3 + 4.3 = 10)",
          audit.check_game(g, {1: {**inn_, "total": None, "wickets": None, "overs": 10}}, [],
                           [dict(innings=1, player="B", overs=5.3, runs=0, wickets=0), dict(innings=1, player="C", overs=4.3, runs=0, wickets=0)]) == [])
    check("a card with no innings rows and no batters has nothing to check", audit.check_game(g, {}, [], []) == [])

    print("\n== read only, and scoped to the club")
    check("the audit wrote nothing (every table fingerprint is unchanged)", await fingerprint() == before)
    other = await audit.run(OTHER)
    check("the other club's own audit reads only its own game and flags it", other["games"] == 1 and other["flagged"] == 1
          and sorted(r["check"] for r in other["rows"]) == ["OVERS", "WRONG BOX"], str(other["rows"]))
    async with base.Session() as s:
        await ex(s, "INSERT INTO organisations (id, name, slug, is_active) VALUES ('d1000000-0000-0000-0000-000000000003', 'Empty CC', 'empty-cc', true)")
        await s.commit()
    before = await fingerprint()        # the empty club is a fixture of this check, not a write by the audit
    nogames = await audit.run("d1000000-0000-0000-0000-000000000003")
    check("a club with no typed games reports zero and does not fail", nogames["games"] == 0 and nogames["flagged"] == 0)

    print("\n== the command line")
    env = {**os.environ, "SECRET_KEY": "x"}
    root = str(Path(__file__).resolve().parent.parent)
    out = os.path.join(tempfile.mkdtemp(), "audit.csv")
    cmd = [sys.executable, "-m", "app.scripts.audit_manual_game_totals", "avcc", "--csv", out]
    r = subprocess.run(cmd, capture_output=True, text=True, env=env, cwd=root)
    combined = r.stdout + r.stderr
    check("the command line resolves a slug, prints the games and the summary", r.returncode == 0
          and "11 typed game(s)" in combined and "7 of 11 game(s) have something that does not add up" in combined, combined[-500:])
    rows = list(csv.DictReader(open(out, encoding="utf-8-sig")))
    check("the CSV has one row per finding with date, match, check and detail", len(rows) == 10
          and set(rows[0]) == {"date", "match", "check", "detail"} and {r_["check"] for r_ in rows} >= {"WRONG BOX", "TWICE"}, str(rows[:1]))
    bad = subprocess.run([sys.executable, "-m", "app.scripts.audit_manual_game_totals", "no-such-club"],
                         capture_output=True, text=True, env=env, cwd=root)
    check("an unknown club is refused with a plain message", bad.returncode != 0 and "No club with slug" in (bad.stdout + bad.stderr))
    check("the command line also wrote nothing", await fingerprint() == before)

    print(f"\n{PASS} passed, {FAIL} failed")
    await base.engine.dispose()
    if FAILURES:
        print("FAILED:\n  " + "\n  ".join(FAILURES))
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
