"""Verification: a side that never batted keeps its players off the other side's innings.

Reported off Applecross v Bentley, 8th Grade, 18 Feb 2017 (game 8a5f61d3): a two-day game drawn
after Bentley's only innings (130 all out). Applecross never batted, so it had no innings for its
did-not-bat rows, and `get_scorecard` put all 13 of them in innings 1, which was Bentley's: the
match page listed Applecross's whole side as did-not-bat on Bentley's batting card.

Now a side with no innings of its own gets an innings entry after the real ones, flagged
`did_not_bat`, carrying its name, crest and club page and no figures, and its did-not-bat rows go
there.

Covers:
  A. The club fields only (the reported shape): its did-not-bat rows are NOT in the other side's
     innings; they sit in innings 2, flagged did_not_bat, named for the club, with no figures.
  B. The other side's innings is untouched (its batters, total and extras).
  C. The mirror: the club bats only, the other side never does. The other side's roster gets its
     own did_not_bat innings and none of its rows land in the club's innings.
  D. Both sides batted: a did-not-bat player stays in their own side's innings and no did_not_bat
     innings is made (the ordinary card is unchanged).

Drives the SHIPPED route body with the Grassroots fetch stubbed. CONTROL MODE: against the commit
before this change, A and C fail (the rows sit in the other side's innings and no innings carries
`did_not_bat`); checks read through .get so they fail, not crash (rule 21). B and D pass on both.

Run:  DATABASE_URL=postgresql+asyncpg://root@/dnbcard?host=/var/run/postgresql \
      python verification/verify_scorecard_side_did_not_bat.py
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

from sqlalchemy import text

_np_src = (Path(__file__).resolve().parent / "verify_north_perth_report.py").read_text()
_ns: dict = {"__file__": str(Path(__file__).resolve().parent / "verify_north_perth_report.py")}
exec(compile(_np_src.split("class Recorder")[0], "verify_north_perth_report_preamble", "exec"), _ns)
build_schema, engine, Session = _ns["build_schema"], _ns["engine"], _ns["Session"]

from app.models.db import Organisation, Player, Grade, Season, Game  # noqa: E402

PASS = FAIL = 0
FAILURES: list[str] = []


def check(label, got, want=True):
    global PASS, FAIL
    if got == want:
        PASS += 1
        print(f"  ok   {label}")
    else:
        FAIL += 1
        FAILURES.append(f"{label}: got {got!r}, want {want!r}")
        print(f"  FAIL {label}: got {got!r}, want {want!r}")


def _bat(pid, name, runs, order, out=True):
    return {"participantId": pid, "playerShortName": name, "batOrder": order, "runsScored": runs,
            "ballsFaced": 0, "foursScored": 0, "sixesScored": 0, "dismissalTypeId": 3 if out else 1,
            "dismissalType": "LBW" if out else "Not Out", "dismissalText": "lbw: R Fletcher" if out else "not out"}


def _bowl(pid, name, wkts):
    return {"participantId": pid, "playerShortName": name, "oversBowled": 10, "maidensBowled": 2,
            "runsConceded": 20, "wicketsTaken": wkts, "wideBalls": 0, "noBalls": 0}


def _main_py_table(name: str) -> str:
    import re
    src = (Path(__file__).resolve().parent.parent / "app/main.py").read_text()
    m = re.search(r"(CREATE TABLE IF NOT EXISTS " + name + r" \([\s\S]*?\n\s*\))", src)
    return m.group(1)


async def main():
    await build_schema()
    async with engine.begin() as conn:
        await conn.execute(text(_main_py_table("merge_logs")))
        await conn.execute(text("ALTER TABLE merge_logs ADD COLUMN IF NOT EXISTS undone_at TIMESTAMPTZ"))
    import app.routers.games as games
    from app.services import grassroots_scores_client

    CLUB, OTHER = uuid.uuid4(), uuid.uuid4()          # Applecross (ours), Bentley (not a club we hold)
    season, grade = uuid.uuid4(), uuid.uuid4()
    g_field, g_bat, g_both = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    TC, TO = "team-club-" + CLUB.hex[:6], "team-other-" + OTHER.hex[:6]
    ours = {n: str(uuid.uuid4()) for n in ("Ramon Fletcher", "Jack Barendse", "Ryan Carmody")}
    theirs = {n: str(uuid.uuid4()) for n in ("Steven Paice", "Blair Chapman", "Darren Leng")}
    slug = f"applecross-{CLUB.hex[:6]}"

    async with Session() as db:
        db.add(Organisation(id=CLUB, name="Applecross Cricket Club", slug=slug, is_active=True))
        db.add(Season(id=season, organisation_id=CLUB, name="Summer 2016/17", year=2016))
        await db.flush()
        db.add(Grade(id=grade, season_id=season, name="8th Grade"))
        await db.flush()
        for name, guid in ours.items():
            db.add(Player(id=uuid.UUID(guid), organisation_id=CLUB, name=name, grassroots_id=guid,
                          gender="male", is_player=True, status="active"))
        await db.flush()
        for gid, d in ((g_field, 3), (g_bat, 4), (g_both, 5)):
            db.add(Game(id=gid, grade_id=grade, played_at=date.today() - timedelta(days=d),
                        home_team="Bentley", away_team="Applecross", winning_team=None, result="DRAW"))
        await db.commit()

    def teams():
        return [
            {"id": TC, "displayName": "Applecross", "isHome": False,
             "owningOrganisation": {"id": str(CLUB)},
             "players": [{"participantId": p, "playerShortName": n} for n, p in ours.items()]},
            {"id": TO, "displayName": "Bentley", "isHome": True,
             "owningOrganisation": {"id": str(OTHER)},
             "players": [{"participantId": p, "playerShortName": n} for n, p in theirs.items()]},
        ]

    summary = {"teams": [{"displayName": "Applecross", "isHome": False}, {"displayName": "Bentley", "isHome": True}]}
    their_innings = {"inningsOrder": 1, "battingTeamId": TO, "numberOfWicketsFallen": 2, "totalExtras": 5,
                     "oversBowled": 71.5,
                     "batting": [_bat(theirs["Steven Paice"], "S Paice", 1, 1),
                                 _bat(theirs["Blair Chapman"], "B Chapman", 33, 2),
                                 _bat(theirs["Darren Leng"], "D Leng", 14, 3, out=False)],
                     "bowling": [_bowl(ours["Ramon Fletcher"], "R Fletcher", 2)]}
    our_innings = {"inningsOrder": 1, "battingTeamId": TC, "numberOfWicketsFallen": 1, "totalExtras": 3,
                   "batting": [_bat(ours["Ramon Fletcher"], "R Fletcher", 40, 1),
                               _bat(ours["Jack Barendse"], "J Barendse", 12, 2, out=False)],
                   "bowling": [_bowl(theirs["Steven Paice"], "S Paice", 1)]}
    cards = {
        str(g_field): {"teams": teams(), "matchSummary": summary, "innings": [their_innings]},
        str(g_bat): {"teams": teams(), "matchSummary": summary, "innings": [our_innings]},
        str(g_both): {"teams": teams(), "matchSummary": summary,
                      "innings": [our_innings, {**their_innings, "inningsOrder": 2}]},
    }

    async def fake_scorecard(match_id, *a, **k):
        return cards[str(match_id)]
    grassroots_scores_client.get_match_scorecard = fake_scorecard

    async def card(gid):
        async with Session() as db:
            return await games.get_scorecard(str(gid), db=db, viewer=None, org_param=str(CLUB))

    def dnb_innings(c):
        return sorted(int(k) for k, t in (c.get("innings_totals") or {}).items() if (t or {}).get("did_not_bat"))

    # ── A, B ──────────────────────────────────────────────────────────────────
    print("\n[A] The club fields only (Applecross v Bentley, 18 Feb 2017)")
    c = await card(g_field)
    club_dnb = [r for r in c["batting"] if r.get("did_not_bat")]
    check("the club's three players are listed as did not bat", len(club_dnb), 3)
    check("none of them is in innings 1 (Bentley's innings)",
          [r.get("player_name") for r in club_dnb if r.get("innings_number") == 1], [])
    check("they sit in innings 2", sorted({r.get("innings_number") for r in club_dnb}), [2])
    t2 = (c.get("innings_totals") or {}).get(2) or {}
    check("innings 2 is flagged did_not_bat", t2.get("did_not_bat"), True)
    check("...named for the club's side", t2.get("batting_team"), "Applecross")
    check("...linking to the club's page", t2.get("club_slug"), slug)
    check("...with no figures claimed", [t2.get(k) for k in ("runs", "wickets", "extras", "overs")],
          [None, None, None, None])
    check("only one did_not_bat innings", dnb_innings(c), [2])

    print("\n[B] The other side's innings is untouched")
    t1 = (c.get("innings_totals") or {}).get(1) or {}
    check("innings 1 is Bentley's", t1.get("batting_team"), "Bentley")
    check("innings 1 is not flagged", bool(t1.get("did_not_bat")), False)
    check("innings 1 bat-only runs", t1.get("runs"), 48)
    check("innings 1 extras", t1.get("extras"), 5)
    check("innings 1 holds Bentley's three batters and nobody else",
          sorted(r.get("player_name") for r in c["batting"] + c["opp_batting"] if r.get("innings_number") == 1),
          ["B Chapman", "D Leng", "S Paice"])
    check("the club's bowler still bowls in innings 1",
          [(r.get("player_name"), r.get("innings_number")) for r in c["bowling"]], [("Ramon Fletcher", 1)])

    # ── C ─────────────────────────────────────────────────────────────────────
    print("\n[C] The club bats only; the other side never does")
    c = await card(g_bat)
    opp_dnb = [r for r in c["opp_batting"] if r.get("did_not_bat")]
    check("the other side's three players are listed as did not bat", len(opp_dnb), 3)
    check("none of them is in the club's innings 1",
          [r.get("player_name") for r in opp_dnb if r.get("innings_number") == 1], [])
    check("their innings is flagged did_not_bat and named Bentley",
          [((c.get("innings_totals") or {}).get(n) or {}).get("batting_team") for n in dnb_innings(c)], ["Bentley"])
    club_dnb = [r for r in c["batting"] if r.get("did_not_bat")]
    check("the club's own did-not-bat player stays in the club's innings 1",
          [(r.get("player_name"), r.get("innings_number")) for r in club_dnb], [("Ryan Carmody", 1)])

    # ── D ─────────────────────────────────────────────────────────────────────
    print("\n[D] Both sides batted: the ordinary card is unchanged")
    c = await card(g_both)
    check("no did_not_bat innings", dnb_innings(c), [])
    check("innings keys are the two real innings", sorted(int(k) for k in c["innings_totals"]), [1, 2])
    check("the club's did-not-bat player is in the club's innings",
          [(r.get("player_name"), r.get("innings_number")) for r in c["batting"] if r.get("did_not_bat")],
          [("Ryan Carmody", 1)])
    check("...and could have been elsewhere: the other side batted in innings 2",
          sorted({r.get("innings_number") for r in c["opp_batting"]}), [2])

    print(f"\n{PASS} passed, {FAIL} failed")
    for f in FAILURES:
        print("  FAIL:", f)
    await engine.dispose()
    sys.exit(1 if FAIL else 0)


asyncio.run(main())
