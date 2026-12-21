"""A finished game whose result CA changed or recorded after the run that read it is put right. Real Postgres.

Reported off Applecross's Mid Season Review (December 2026): One Day Grade 6 Black showed two wins, and
CA's ladder has the 10th XI on four. Two games were wrong in the database:

* v NBCCC OD6, 28 Nov: stored from a card read mid-chase, NBCCC named winner, totals 7/135 v 7/104 after
  30.3 overs. CA's final card says Applecross won by 3 wickets. The match list moved its status to
  COMPLETED, so `recent_unfinished_games` never asked again, and it fell out of every incremental window.
* v NBCCC OD6, 31 Oct: won by forfeit, and never stored at all.

Drives `sync_grassroots_game_level_data` itself with Cricket Australia stubbed, as an incremental run
(`since` = yesterday). The match list carries each team's `isWinner` and `isHome`, as CA's does.

  G_STALE    19 days, held: THEM winner, LOSS, stale totals, Don on 10   -> read again, US, WIN, totals, Don 45
             (the row spells the other side "NBCCC OD5", the card "NBCCC OD6": compared by side, not name)
  G_FORFEIT  47 days, not held, list: US won                              -> read and stored, US winner
  G_FLIP     25 days, held: US winner, WIN; CA now says THEM              -> THEM, LOSS
  G_AGREES   30 days, held: US winner, list agrees                         -> NOT read
  G_ANCIENT  250 days, held wrong winner                                   -> NOT read (past RESULT_DRIFT_DAYS)
  G_NOWIN    20 days, list COMPLETED with no winner flagged                -> NOT read
  G_OTHERS   20 days, two other clubs' match in the same grade list        -> NOT read

CONTROL MODE. Against the commit before this change nothing outside the window is read, so the drift checks
fail and the guard checks (not read) pass. Nothing crashes.

Run:
  DATABASE_URL=postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/drift_verify python verification/verify_result_drift.py
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import uuid
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("SECRET_KEY", "verify-secret-key-for-tests-only")

from sqlalchemy import text

import verify_reread_incomplete_game as h   # its engine, schema and helpers; main() is guarded
from app.services import grassroots_scores_client as gr
from app.services.sync import sync_grassroots_game_level_data

check = h.check
Session = h.Session

US, THEM_CARD, THEM_ROW = "Applecross 10th XI", "NBCCC OD6", "NBCCC OD5"
OTHER_A, OTHER_B = uuid.uuid4(), uuid.uuid4()
G_STALE, G_FORFEIT, G_FLIP, G_AGREES, G_ANCIENT, G_NOWIN, G_OTHERS = (uuid.uuid4() for _ in range(7))
DAYS = {G_STALE: 19, G_FORFEIT: 47, G_FLIP: 25, G_AGREES: 30, G_ANCIENT: 250, G_NOWIN: 20, G_OTHERS: 20}
# Who CA says won, now. None: no winner flagged.
CA_WINNER = {G_STALE: "home", G_FORFEIT: "home", G_FLIP: "away", G_AGREES: "home", G_ANCIENT: "home",
             G_NOWIN: None, G_OTHERS: "home"}
US_TID, THEM_TID = str(uuid.uuid4()), str(uuid.uuid4())


def iso(gid):
    return (h.TODAY - timedelta(days=DAYS[gid])).isoformat() + "T10:00:00Z"


def listing(gid):
    win = CA_WINNER[gid]
    if gid == G_OTHERS:
        teams = [{"id": str(uuid.uuid4()), "isHome": True, "isWinner": True, "owningOrganisation": {"id": str(OTHER_A)}},
                 {"id": str(uuid.uuid4()), "isHome": False, "isWinner": False, "owningOrganisation": {"id": str(OTHER_B)}}]
    else:
        teams = [{"id": US_TID, "displayName": US, "isHome": True, "isWinner": win == "home",
                  "owningOrganisation": {"id": str(h.ORG)}},
                 {"id": THEM_TID, "displayName": THEM_CARD, "isHome": False, "isWinner": win == "away",
                  "owningOrganisation": {"id": str(h.OPP_ORG), "name": "North Beach"}}]
    return {"id": str(gid), "matchSchedule": [{"startDateTime": iso(gid)}], "status": "COMPLETED",
            "matchType": "One Day", "round": {"name": "Round 3"}, "teams": teams}


def card(gid):
    """The card as CA has it NOW."""
    win = CA_WINNER[gid]
    forfeit = gid == G_FORFEIT
    summary = [{"id": US_TID, "displayName": US, "isHome": True, "isWinner": win == "home",
                "resultType": ("WON_BY_FORFEIT" if forfeit else "WON") if win == "home" else "LOST"},
               {"id": THEM_TID, "displayName": THEM_CARD, "isHome": False, "isWinner": win == "away",
                "resultType": "WON" if win == "away" else ("LOST_BY_FORFEIT" if forfeit else "LOST")}]
    innings = [] if forfeit else [
        {"inningsOrder": 1, "battingTeamId": THEM_TID, "runsScored": 163, "numberOfWicketsFallen": 7, "overs": 40,
         "fielding": [], "bowling": [], "batting": []},
        {"inningsOrder": 2, "battingTeamId": US_TID, "runsScored": 167, "numberOfWicketsFallen": 7, "overs": 38.2,
         "fielding": [], "bowling": [],
         "batting": [{"participantId": str(h.DON), "batOrder": 1, "dismissalTypeId": 2, "dismissalType": "Bowled",
                      "runsScored": 45, "ballsFaced": 50, "playerShortName": "Don"}]}]
    return {
        "id": str(gid), "matchSchedule": [{"startDateTime": iso(gid)}], "venue": {"name": "Charles Riley"},
        "status": "COMPLETED", "grade": {"id": h.GRADE_GUID, "name": "One Day Grade 6 Black"},
        "teams": [{"id": US_TID, "displayName": US, "owningOrganisation": {"id": str(h.ORG)},
                   "players": [] if forfeit else [{"participantId": str(h.DON), "roles": []}]},
                  {"id": THEM_TID, "displayName": THEM_CARD, "owningOrganisation": {"id": str(h.OPP_ORG)}, "players": []}],
        "matchSummary": {"resultText": "", "teams": summary},
        "innings": innings,
    }


async def seed() -> None:
    async with Session() as s:
        async def ex(sql, **kw):
            await s.execute(text(sql), kw)
        for oid, nm, slug in ((h.ORG, "Applecross", "ax"), (h.OPP_ORG, "North Beach", "nb"),
                              (OTHER_A, "Other A", "oa"), (OTHER_B, "Other B", "ob")):
            await ex("INSERT INTO organisations (id, name, slug, is_active) VALUES (:i, :n, :s, true)", i=oid, n=nm, s=slug)
        await ex("INSERT INTO seasons (id, organisation_id, name, year, grassroots_id) "
                 "VALUES (:i, :o, 'Summer 2026/27', 2026, :g)", i=h.SEASON, o=h.ORG, g=str(h.SEASON))
        await ex("INSERT INTO grades (id, season_id, name, grassroots_id, category, categories) "
                 "VALUES (:i, :s, 'One Day Grade 6 Black', :g, 'senior', ARRAY['senior'])",
                 i=h.GRADE, s=h.SEASON, g=h.GRADE_GUID)
        await ex("INSERT INTO players (id, organisation_id, name, grassroots_id, status) "
                 "VALUES (:i, :o, 'Stewart, Don', :g, 'active')", i=h.DON, o=h.ORG, g=str(h.DON))
        stale_totals = json.dumps({"1": {"runs": 135, "wickets": 7, "overs": 40, "batting_team": THEM_ROW},
                                   "2": {"runs": 104, "wickets": 7, "overs": 30.3, "batting_team": US}})
        held = ((G_STALE, "LOSS", THEM_ROW, stale_totals), (G_FLIP, "WIN", US, None),
                (G_AGREES, "WIN", US, None), (G_ANCIENT, "LOSS", THEM_ROW, None), (G_NOWIN, "LOSS", THEM_ROW, None))
        for gid, result, winner, totals in held:
            await ex("INSERT INTO games (id, grade_id, played_at, home_team, away_team, result, winning_team, status, "
                     " venue, match_format, home_org_id, away_org_id, innings_totals) "
                     "VALUES (:i, :g, :d, :h, :a, :r, :w, 'COMPLETED', 'Charles Riley', 'One Day', :ho, :ao, "
                     " CAST(:t AS JSONB))",
                     i=gid, g=h.GRADE, d=h.TODAY - timedelta(days=DAYS[gid]), h=US, a=THEM_ROW, r=result, w=winner,
                     ho=h.ORG, ao=h.OPP_ORG, t=totals)
            await ex("INSERT INTO game_appearances (game_id, player_id) VALUES (:g, :p)", g=gid, p=h.DON)
        # Don's innings as the mid-chase card had it.
        await ex("INSERT INTO batting_innings (game_id, player_id, innings_number, runs, balls, batting_position, "
                 " dismissal_type, not_out) VALUES (:g, :p, 2, 10, 14, 1, NULL, true)",
                 g=G_STALE, p=h.DON)
        await s.commit()


async def row(gid):
    async with Session() as s:
        return (await s.execute(text(
            "SELECT winning_team, result, innings_totals FROM games WHERE id = :g"), {"g": gid})).first()


async def don_runs(gid):
    async with Session() as s:
        return (await s.execute(text(
            "SELECT runs FROM batting_innings WHERE game_id = :g AND player_id = :p"), {"g": gid, "p": h.DON})).scalar()


async def main() -> None:
    await h.build_schema()
    await seed()

    games = (G_STALE, G_FORFEIT, G_FLIP, G_AGREES, G_ANCIENT, G_NOWIN, G_OTHERS)
    cards = {str(g): card(g) for g in games}
    lst = [listing(g) for g in games]
    fetched: list[str] = []

    async def fake_matches(grade_guid, *a, **k):
        return lst

    async def fake_card(match_id, *a, **k):
        fetched.append(str(match_id))
        return cards.get(str(match_id))

    gr.get_grade_matches = fake_matches
    gr.get_match_scorecard = fake_card

    print("\n-- BEFORE: the reported shape --")
    r = await row(G_STALE)
    check("the 28 Nov game holds NBCCC as winner and a LOSS", r is not None and r[0] == THEM_ROW and r[1] == "LOSS", str(r))
    check("the forfeit win is not held", await row(G_FORFEIT) is None)

    print("\n-- AN INCREMENTAL RUN, since = yesterday --")
    await sync_grassroots_game_level_data(str(h.ORG), since=h.TODAY - timedelta(days=1))

    r = await row(G_STALE)
    check("the stale game was read again", str(G_STALE) in fetched, f"fetched={fetched}")
    check("its winner is now our side, by the row's own spelling", r is not None and r[0] == US, str(r and r[0]))
    check("its result flipped to WIN", r is not None and r[1] == "WIN", str(r and r[1]))
    tot = (r[2] if r is not None else None) or {}
    tot = json.loads(tot) if isinstance(tot, str) else tot
    seq = tot.values() if isinstance(tot, dict) else (tot or [])
    runs = sorted(((v or {}).get("runs_scored") if "runs_scored" in (v or {}) else (v or {}).get("runs")) or 0
                  for v in seq)
    check("its totals are the final card's (163 and 167)", runs == [163, 167], str(tot))
    check("Don's innings is the final figure (45, not the 10 he was stored on)", await don_runs(G_STALE) == 45,
          str(await don_runs(G_STALE)))

    f = await row(G_FORFEIT)
    check("the forfeit win was read", str(G_FORFEIT) in fetched, str(fetched))
    check("and stored with our side as winner", f is not None and f[0] == US, str(f))

    f = await row(G_FLIP)
    check("a win CA turned into a loss is read again", str(G_FLIP) in fetched)
    check("and names the other side, LOSS", f is not None and f[0] == THEM_ROW and f[1] == "LOSS", str(f))

    check("a game whose winner agrees with the list is not read", str(G_AGREES) not in fetched)
    check("a game older than the comparison window is not read", str(G_ANCIENT) not in fetched)
    check("and keeps what it had", (await row(G_ANCIENT))[0] == THEM_ROW)
    check("a match with no winner flagged is not read", str(G_NOWIN) not in fetched)
    check("two other clubs' match in the grade is not read", str(G_OTHERS) not in fetched)
    check("nor stored", await row(G_OTHERS) is None)

    print("\n-- A SECOND RUN READS NOTHING AGAIN --")
    fetched.clear()
    await sync_grassroots_game_level_data(str(h.ORG), since=h.TODAY - timedelta(days=1))
    check("nothing outside the window is read now that it agrees", fetched == [], str(fetched))
    check("and the corrected game stays corrected", (await row(G_STALE))[:2] == (US, "WIN"))

    print(f"\n{h.PASS} passed, {h.FAIL} failed")
    await h.engine.dispose()
    if h.FAIL:
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
