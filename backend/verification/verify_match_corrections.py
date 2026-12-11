"""Three scorecard corrections a club makes from the match page. Real Postgres.

Asked for by a club typing 2006/07 to 2013/14 scorebooks into its synced matches:

  1. EXTRAS. The book says 125, Cricket Australia's card says 96: the 29 extras are missing. The club types
     them for that innings (`routers/match_corrections.save_extras`). Its scorecard then reads 125 with the
     club's split, its team records count 125, and another club reading the same fixture still sees the
     card as Cricket Australia has it. Reset puts the card's figure back. A split that disagrees with the
     typed total, a hand-entered card and a match of another club are refused, and nothing is stored.
  2. HAT-TRICK TICK. A bowler of the club with three wickets in an innings can be ticked
     (`set_hat_trick`). The tick writes one Hat Trick honour linked to the match, in the club's own season;
     the scorecard tags the bowler; unticking deletes it. A hat-trick the club already typed that season is
     linked, not doubled, and unticking only unlinks it. A bowler without three wickets is refused.
  3. 10 WICKETS IN A MATCH. Worked out from the club's bowling (`match_honours.reconcile`): 6/40 and 4/47
     in one match earns the honour, 9 wickets does not, a player who asked to be hidden gets nothing, a
     typed honour that season is linked instead of doubled, a deleted automatic honour is not written back,
     a corrected card takes ours back, and a second run changes nothing.

Drives the shipped route bodies, `games.get_scorecard` and `club_records.per_game`, with the Cricket
Australia fetch stubbed. Control: on the commit before, the modules are absent and every check fails.

Run:  DATABASE_URL=postgresql+asyncpg://root@/matchfix?host=/var/run/postgresql \
      python verification/verify_match_corrections.py
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import uuid
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("SECRET_KEY", "verify-secret-key-for-tests-only")
os.environ.setdefault("BETTERSTATS_RECORDS_CACHE_TTL", "0")

from fastapi import HTTPException
from sqlalchemy import text

_np_src = (Path(__file__).resolve().parent / "verify_north_perth_report.py").read_text()
_ns: dict = {"__file__": str(Path(__file__).resolve().parent / "verify_north_perth_report.py")}
exec(compile(_np_src.split("class Recorder")[0], "verify_north_perth_report_preamble", "exec"), _ns)
build_schema, engine, Session = _ns["build_schema"], _ns["engine"], _ns["Session"]

from app.models.db import BattingInnings, BowlingSpell, Game, Grade, Organisation, Player, Season, User  # noqa: E402

MISSING: list[str] = []
try:
    from app.routers import match_corrections as mc
    from app.services import match_honours as mh
    from app.services.match_corrections_ddl import STATEMENTS as MC_DDL
except Exception as exc:   # a control run on the commit before
    MISSING.append(str(exc))

PASS = FAIL = 0


def check(label, ok, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  ok   {label}")
    else:
        FAIL += 1
        print(f"  FAIL {label}" + (f"  — {detail}" if detail else ""))


def _main_py_table(name: str) -> str:
    import re
    src = (Path(__file__).resolve().parent.parent / "app/main.py").read_text()
    return re.search(r"(CREATE TABLE IF NOT EXISTS " + name + r" \([\s\S]*?\n\s*\))", src).group(1)


A, B = uuid.uuid4(), uuid.uuid4()
SEASON_A, SEASON_B, GRADE_A, GRADE_B = uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
G1, G2, G3, MANUAL, OTHER = (uuid.uuid4() for _ in range(5))
TA, TB = "team-a", "team-b"
USER = uuid.uuid4()
P = {k: uuid.uuid4() for k in ("ten", "nine", "typed", "hidden", "fades", "low", "b1", "b2", "b3", "b4", "opp")}
NAMES = {"ten": "Tom Tenner", "nine": "Nick Niner", "typed": "Ted Typed", "hidden": "Hal Hidden",
         "fades": "Fred Fades", "low": "Larry Low", "b1": "Bob One", "b2": "Bill Two", "b3": "Ben Three",
         "b4": "Barry Four", "opp": "Oscar Opp"}


def _bat(pid, name, runs, order, out=True):
    return {"participantId": str(pid), "playerShortName": name, "batOrder": order, "runsScored": runs,
            "ballsFaced": runs + 5, "foursScored": 0, "sixesScored": 0,
            "dismissalTypeId": 2 if out else 1, "dismissalType": "Bowled" if out else "Not Out",
            "dismissalText": "b X" if out else "not out"}


def card() -> dict:
    """G1: our innings 1 is 96 from the batters and Cricket Australia records no extras (the book says 125)."""
    return {
        "status": "COMPLETED",
        "teams": [
            {"id": TA, "displayName": "Our 1sts", "isHome": True, "owningOrganisation": {"id": str(A)},
             "players": [{"participantId": str(P[k]), "playerShortName": NAMES[k]}
                         for k in ("b1", "b2", "b3", "b4", "ten", "nine")]},
            {"id": TB, "displayName": "Their 1sts", "isHome": False, "owningOrganisation": {"id": str(B)},
             "players": [{"participantId": str(P["opp"]), "playerShortName": NAMES["opp"]}]},
        ],
        "matchSummary": {"teams": [{"displayName": "Our 1sts", "isHome": True},
                                   {"displayName": "Their 1sts", "isHome": False}]},
        "innings": [
            {"inningsOrder": 1, "battingTeamId": TA, "numberOfWicketsFallen": 4, "totalExtras": 0, "runsScored": 96,
             "batting": [_bat(P["b1"], NAMES["b1"], 40, 1), _bat(P["b2"], NAMES["b2"], 30, 2),
                         _bat(P["b3"], NAMES["b3"], 16, 3), _bat(P["b4"], NAMES["b4"], 10, 4)],
             "bowling": []},
            {"inningsOrder": 2, "battingTeamId": TB, "numberOfWicketsFallen": 10, "totalExtras": 5, "runsScored": 90,
             "batting": [_bat(P["opp"], NAMES["opp"], 85, 1)],
             "bowling": [{"participantId": str(P["ten"]), "playerShortName": NAMES["ten"], "oversBowled": 10,
                          "maidensBowled": 1, "runsConceded": 40, "wicketsTaken": 6, "wideBalls": 0, "noBalls": 0},
                         {"participantId": str(P["nine"]), "playerShortName": NAMES["nine"], "oversBowled": 10,
                          "maidensBowled": 1, "runsConceded": 45, "wicketsTaken": 4, "wideBalls": 0, "noBalls": 0}]},
        ],
    }


async def seed() -> None:
    async with Session() as db:
        db.add(Organisation(id=A, name="Our Club", slug=f"our-{A.hex[:6]}", is_active=True))
        db.add(Organisation(id=B, name="Their Club", slug=f"their-{B.hex[:6]}", is_active=True))
        db.add(User(id=USER, username=f"scorer-{USER.hex[:6]}", display_name="The Scorer", failed_login_count=0))
        db.add(Season(id=SEASON_A, organisation_id=A, name="Summer 2008/09", year=2008))
        db.add(Season(id=SEASON_B, organisation_id=B, name="Summer 2008/09", year=2008))
        await db.flush()
        db.add(Grade(id=GRADE_A, season_id=SEASON_A, name="One Day B"))
        db.add(Grade(id=GRADE_B, season_id=SEASON_B, name="One Day 'B'"))
        await db.flush()
        for k, name in NAMES.items():
            org = B if k == "opp" else A
            db.add(Player(id=P[k], organisation_id=org, name=name, grassroots_id=str(P[k]),
                          gender="male", is_player=True, status="active"))
        await db.flush()
        for gid, d, away_org in ((G1, date(2008, 11, 1), B), (G2, date(2008, 12, 6), None),
                                 (G3, date(2009, 1, 10), None)):
            db.add(Game(id=gid, grade_id=GRADE_A, played_at=d, home_team="Our 1sts", away_team="Their 1sts",
                        winning_team="Our 1sts", result="WIN", home_org_id=A, away_org_id=away_org,
                        opp_club_name="Their Club", home_club="Our Club", away_club="Their Club"))
        db.add(Game(id=OTHER, grade_id=GRADE_B, played_at=date(2008, 11, 8), home_team="X", away_team="Y",
                    result="WIN", home_org_id=B, away_org_id=None))
        await db.flush()

        def spell(gid, k, inn, w, r):
            db.add(BowlingSpell(game_id=gid, player_id=P[k], innings_number=inn, overs=10, maidens=1,
                                runs=r, wickets=w, wides=0, no_balls=0))
        spell(G1, "ten", 2, 6, 40); spell(G1, "ten", 4, 4, 47)       # 10 in the match
        spell(G1, "nine", 2, 4, 45); spell(G1, "nine", 4, 5, 30)     # 9
        spell(G2, "typed", 2, 7, 30); spell(G2, "typed", 4, 4, 22)   # 11, and a typed honour that season
        spell(G2, "hidden", 2, 5, 20); spell(G2, "hidden", 4, 5, 25) # 10, asked to be hidden
        spell(G3, "fades", 2, 6, 33); spell(G3, "fades", 4, 4, 30)   # 10, then the card is corrected
        spell(G1, "low", 2, 2, 50)
        for pos, (k, r) in enumerate((("b1", 40), ("b2", 30), ("b3", 16), ("b4", 10)), 1):
            db.add(BattingInnings(game_id=G1, player_id=P[k], innings_number=1, runs=r, balls=r + 5,
                                  dismissal_type="b", not_out=False, batting_position=pos, did_not_bat=False))
        await db.commit()
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE players SET privacy_hidden_at = NOW() WHERE id = :p"), {"p": P["hidden"]})
        await conn.execute(text("UPDATE games SET innings_totals = CAST(:t AS JSONB) WHERE id = :g"),
                           {"g": G1, "t": json.dumps([
                               {"innings_number": 1, "runs_scored": 96, "wickets": 4, "extras": 0},
                               {"innings_number": 2, "runs_scored": 90, "wickets": 10, "extras": 5}])})
        await conn.execute(text("""
            INSERT INTO player_achievements (org_id, player_id, player_name, season, category, subcategory, achievement)
            VALUES (:o, :p, 'Ted Typed', :s, 'Milestone', 'Bowling', '10 Wickets in a Match')"""),
            {"o": A, "p": P["typed"], "s": str(SEASON_A)})


async def call(fn, **kw):
    async with Session() as db:
        try:
            return await fn(db=db, **kw), None
        except HTTPException as e:
            await db.rollback()
            return None, e


async def rows(sql, **kw):
    async with Session() as db:
        return [dict(r) for r in (await db.execute(text(sql), kw)).mappings().all()]


async def scorecard(org):
    import app.routers.games as games
    async with Session() as db:
        return await games.get_scorecard(str(G1), db=db, viewer=None, org_param=str(org))


async def records_innings(org):
    from app.services import club_records
    async with Session() as db:
        games = await club_records.per_game(db, str(org))
    g = next((x for x in games if x["game_id"] == str(G1)), None)
    return {i["innings_number"]: i for i in (g or {}).get("our_innings", [])}


async def ten_rows():
    return await rows("""SELECT player_id, linked_game_id, auto_created, source, detail, season FROM player_achievements
                         WHERE org_id = :o AND achievement = '10 Wickets in a Match' ORDER BY player_name""", o=A)


async def main() -> None:
    if MISSING:
        check("the match corrections exist", False, MISSING[0])
        print(f"\n{PASS} passed, {FAIL} failed")
        sys.exit(1)
    await build_schema()
    async with engine.begin() as conn:
        await conn.execute(text(_main_py_table("merge_logs")))
        await conn.execute(text("ALTER TABLE merge_logs ADD COLUMN IF NOT EXISTS undone_at TIMESTAMPTZ"))
        await conn.execute(text(_main_py_table("player_achievements")))
        for stmt in ("ALTER TABLE player_achievements ADD COLUMN IF NOT EXISTS season_end TEXT",
                     "ALTER TABLE player_achievements ADD COLUMN IF NOT EXISTS import_batch_id UUID",
                     "ALTER TABLE player_achievements ADD COLUMN IF NOT EXISTS club_role_id UUID"):
            await conn.execute(text(stmt))
        from app.services.premierships_ddl import STATEMENTS as PREM
        from app.services.audit_ddl import STATEMENTS as AUDIT
        for stmt in list(PREM) + list(AUDIT) + list(MC_DDL):
            await conn.execute(text(stmt))
    await seed()
    from app.services import grassroots_scores_client as gr

    async def fake(match_id, *a, **k):
        return card() if match_id == str(G1) else None
    gr.get_match_scorecard = fake

    async with Session() as db:
        user = await db.get(User, USER)
    club = Organisation(id=A)
    kw = dict(current_user=user, club=club)

    # ── 1. Extras ──────────────────────────────────────────────────────────────
    print("\n1. Extras")
    before = await scorecard(A)
    t1 = (before.get("innings_totals") or {}).get(1, {})
    check("before: the card reads 96 (96 from the batters, no extras)",
          (t1.get("runs") or 0) + (t1.get("extras") or 0) == 96, str(t1))
    res, err = await call(mc.extras_editor, game_id=str(G1), **kw)
    inn1 = next((i for i in (res or {}).get("innings", []) if i["innings_number"] == 1), {})
    check("the editor shows the batters' 96 and Cricket Australia's 0 extras",
          inn1.get("bat_runs") == 96 and inn1.get("card_extras") == 0 and inn1.get("typed") is None, str(res or err))

    res, err = await call(mc.save_extras, game_id=str(G1), innings_number=1,
                          data=mc.ExtrasIn(extras_total=30, byes=10, wides=19), **kw)
    check("a split that adds to 29 with a typed total of 30 is refused", err is not None and err.status_code == 422,
          getattr(err, "detail", res))
    check("and nothing is stored", not await rows("SELECT 1 FROM innings_extras_overrides WHERE game_id = :g", g=G1))

    res, err = await call(mc.save_extras, game_id=str(G1), innings_number=1,
                          data=mc.ExtrasIn(byes=10, wides=19), **kw)
    check("10 byes and 19 wides save", err is None, getattr(err, "detail", ""))
    stored = await rows("SELECT extras_total, bat_runs, total_runs FROM innings_extras_overrides WHERE game_id = :g", g=G1)
    check("stored: 29 extras, 96 from the batters, 125 in all",
          stored == [{"extras_total": 29, "bat_runs": 96, "total_runs": 125}], str(stored))
    after = await scorecard(A)
    t1 = (after.get("innings_totals") or {}).get(1, {})
    check("our scorecard reads 125", (t1.get("runs") or 0) + (t1.get("extras") or 0) == 125, str(t1))
    check("with the club's split and marked as the club's figure",
          (t1.get("extras_breakdown") or {}).get("byes") == 10 and (t1.get("extras_breakdown") or {}).get("wides") == 19
          and t1.get("extras_corrected") is True, str(t1))
    t2 = (after.get("innings_totals") or {}).get(2, {})
    check("the other innings keeps Cricket Australia's 5 extras", t2.get("extras") == 5 and not t2.get("extras_corrected"),
          str(t2))
    theirs = await scorecard(B)
    tb = (theirs.get("innings_totals") or {}).get(1, {})
    check("the other club reading the same fixture still sees the card's 96",
          (tb.get("runs") or 0) + (tb.get("extras") or 0) == 96 and not tb.get("extras_corrected"), str(tb))
    rec = await records_innings(A)
    check("our team records count the innings as 125", (rec.get(1) or {}).get("runs") == 125, str(rec))
    check("and the extras board reads 29", (rec.get(1) or {}).get("extras") == 29, str(rec.get(1)))
    audits = await rows("SELECT action FROM audit_events WHERE fixture_id = :g ORDER BY id", g=G1)
    check("the save is on the audit trail", [a["action"] for a in audits] == ["extras_edit"], str(audits))

    res, err = await call(mc.save_extras, game_id=str(MANUAL), innings_number=1, data=mc.ExtrasIn(extras_total=3), **kw)
    check("a match that is not the club's is refused (404)", err is not None and err.status_code == 404,
          getattr(err, "detail", res))
    res, err = await call(mc.save_extras, game_id=str(OTHER), innings_number=1, data=mc.ExtrasIn(extras_total=3), **kw)
    check("another club's match is refused (404)", err is not None and err.status_code == 404, getattr(err, "detail", res))

    res, err = await call(mc.reset_extras, game_id=str(G1), innings_number=1, **kw)
    check("reset", err is None, getattr(err, "detail", ""))
    back = await scorecard(A)
    t1 = (back.get("innings_totals") or {}).get(1, {})
    check("the card's 96 is back", (t1.get("runs") or 0) + (t1.get("extras") or 0) == 96 and not t1.get("extras_corrected"),
          str(t1))
    rec = await records_innings(A)
    check("and the records count 96 again", (rec.get(1) or {}).get("runs") == 96, str(rec))
    res, err = await call(mc.reset_extras, game_id=str(G1), innings_number=1, **kw)
    check("a second reset says there is nothing to reset (409)", err is not None and err.status_code == 409)

    # ── 2. Hat-tricks ──────────────────────────────────────────────────────────
    print("\n2. Hat-trick tick")
    res, err = await call(mc.hat_tricks, game_id=str(G1), **kw)
    listed = {b["player_id"] for b in (res or {}).get("bowlers", [])}
    check("the bowlers with three wickets in an innings are listed", {str(P["ten"]), str(P["nine"])} <= listed, str(res))
    check("a bowler with two is not", str(P["low"]) not in listed)
    res, err = await call(mc.set_hat_trick, game_id=str(G1), player_id=str(P["ten"]), data=mc.HatTrickIn(hat_trick=True), **kw)
    check("ticking Tom saves", err is None and (res or {}).get("action") == "created", str(res or err.detail))
    ht = await rows("SELECT player_id, linked_game_id, source, season, achievement, subcategory FROM player_achievements "
                    "WHERE org_id = :o AND achievement = 'Hat Trick'", o=A)
    check("one Hat Trick honour, linked to the match, in the club's season",
          len(ht) == 1 and ht[0]["linked_game_id"] == G1 and ht[0]["source"] == "hat_trick_tick"
          and ht[0]["season"] == str(SEASON_A) and ht[0]["subcategory"] == "Hat Tricks", str(ht))
    sc = await scorecard(A)
    check("the scorecard tags Tom", sc.get("hat_trick_player_ids") == [str(P["ten"])], str(sc.get("hat_trick_player_ids")))
    # Piara Waters' third match: a fixture against another club on BetterCricket, read from THAT club's
    # side (it synced first, and the admin's link named no club). Tom is on the card as their opposition,
    # linked to our player, and must still be tagged.
    sc_b = await scorecard(B)
    tom_rows = [r for r in (sc_b.get("bowling") or []) + (sc_b.get("opp_bowling") or [])
                if r.get("player_id") == str(P["ten"])]
    check("read from the other club's side, Tom is on the card linked to our player", bool(tom_rows),
          str([(r.get("player_name"), r.get("player_id")) for r in (sc_b.get("opp_bowling") or [])]))
    check("and is tagged there too", str(P["ten"]) in (sc_b.get("hat_trick_player_ids") or []),
          str(sc_b.get("hat_trick_player_ids")))
    # StatLab's hat-trick board (services/statlab.derived_hat_tricks).
    from app.services import statlab as sl, statlab_cache as slc
    async with Session() as db:
        board = await sl.derived_hat_tricks(db, org_id=str(A), limit=50, context={})
    tom_b = next((r for r in board if r.get("player_id") == str(P["ten"])), {})
    check("StatLab lists Tom's hat-trick", tom_b.get("hat_tricks") == 1, str(board))
    check("its season reads as the season's name, not its id",
          tom_b.get("seasons") == "Summer 2008/09", str(tom_b.get("seasons")))
    check("and it links to the match's scorecard",
          [m.get("game_id") for m in tom_b.get("match_links") or []] == [str(G1)]
          and tom_b.get("matches") == "1 Nov 2008", str({k: tom_b.get(k) for k in ("matches", "match_links")}))
    check("the board is never answered from StatLab's kept copy (a tick shows at once)",
          not slc.cacheable("derived", name="hat_tricks", limit=50, page=1, ctx={})
          and slc.cacheable("derived", name="golden_ducks", limit=50, page=1, ctx={}))
    res, err = await call(mc.set_hat_trick, game_id=str(G1), player_id=str(P["ten"]), data=mc.HatTrickIn(hat_trick=True), **kw)
    check("ticking again changes nothing", (res or {}).get("action") == "unchanged" and
          len(await rows("SELECT 1 FROM player_achievements WHERE achievement = 'Hat Trick'")) == 1)
    res, err = await call(mc.set_hat_trick, game_id=str(G1), player_id=str(P["low"]), data=mc.HatTrickIn(hat_trick=True), **kw)
    check("a bowler without three wickets in an innings is refused (422)", err is not None and err.status_code == 422,
          getattr(err, "detail", res))
    res, err = await call(mc.set_hat_trick, game_id=str(OTHER), player_id=str(P["ten"]), data=mc.HatTrickIn(hat_trick=True), **kw)
    check("another club's match is refused", err is not None and err.status_code == 422, getattr(err, "detail", res))
    res, err = await call(mc.set_hat_trick, game_id=str(G1), player_id=str(P["ten"]), data=mc.HatTrickIn(hat_trick=False), **kw)
    check("unticking deletes the honour the tick wrote", (res or {}).get("action") == "deleted"
          and not await rows("SELECT 1 FROM player_achievements WHERE achievement = 'Hat Trick'"), str(res))

    async with engine.begin() as conn:
        await conn.execute(text("""
            INSERT INTO player_achievements (org_id, player_id, player_name, season, category, subcategory, achievement, detail)
            VALUES (:o, :p, 'Nick Niner', :s, 'Milestone', 'Hat Tricks', 'Hat Trick', 'typed from the annual report')"""),
            {"o": A, "p": P["nine"], "s": str(SEASON_A)})
    res, err = await call(mc.set_hat_trick, game_id=str(G1), player_id=str(P["nine"]), data=mc.HatTrickIn(hat_trick=True), **kw)
    nick = await rows("SELECT linked_game_id, source, detail FROM player_achievements WHERE achievement = 'Hat Trick'")
    check("a hat-trick the club typed that season is linked, not doubled",
          (res or {}).get("action") == "linked" and len(nick) == 1 and nick[0]["linked_game_id"] == G1, str(nick))
    res, err = await call(mc.set_hat_trick, game_id=str(G1), player_id=str(P["nine"]), data=mc.HatTrickIn(hat_trick=False), **kw)
    nick = await rows("SELECT linked_game_id, detail FROM player_achievements WHERE achievement = 'Hat Trick'")
    check("unticking it only unlinks: the typed honour stays",
          len(nick) == 1 and nick[0]["linked_game_id"] is None and nick[0]["detail"] == "typed from the annual report", str(nick))

    # ── 3. 10 wickets in a match ───────────────────────────────────────────────
    print("\n3. 10 wickets in a match")
    async with Session() as db:
        rep = await mh.reconcile(db, A, apply=True)
    tr = await ten_rows()
    by_p = {r["player_id"]: r for r in tr}
    tom = by_p.get(P["ten"])
    check("6/40 and 4/47 in one match earns Tom the honour", tom is not None and tom["auto_created"]
          and tom["source"] == "ten_wicket_match" and tom["linked_game_id"] == G1, str(tr))
    check("its detail reads the figures", (tom or {}).get("detail") == "10/87 (6/40 & 4/47) v Their Club", str(tom))
    check("in the club's own season", (tom or {}).get("season") == str(SEASON_A), str(tom))
    check("9 wickets earns Nick nothing", P["nine"] not in by_p)
    check("a player who asked to be hidden gets nothing", P["hidden"] not in by_p)
    ted = by_p.get(P["typed"])
    check("Ted's typed honour that season is linked to the match, not doubled",
          ted is not None and not ted["auto_created"] and ted["linked_game_id"] == G2
          and sum(1 for r in tr if r["player_id"] == P["typed"]) == 1, str(tr))
    check("Fred's 10 in another match earns his", (by_p.get(P["fades"]) or {}).get("linked_game_id") == G3)
    async with Session() as db:
        rep2 = await mh.reconcile(db, A, apply=True)
    check("a second run changes nothing", await ten_rows() == tr and not rep2.get("create") and not rep2.get("delete"),
          str(rep2))

    tom_id = (await rows("SELECT id FROM player_achievements WHERE player_id = :p AND achievement = '10 Wickets in a Match'",
                         p=P["ten"]))[0]["id"]
    from app.routers import achievements
    async with Session() as db:
        await achievements.delete_achievement(tom_id, org_id=str(A), db=db)
    async with Session() as db:
        await mh.reconcile(db, A, apply=True)
    check("an automatic honour a person deleted is not written back",
          not await rows("SELECT 1 FROM player_achievements WHERE player_id = :p AND achievement = '10 Wickets in a Match'",
                         p=P["ten"]))
    excl = await rows("SELECT 1 FROM premiership_auto_exclusions WHERE player_id = :p", p=P["ten"])
    check("and it is not mistaken for a premiership the club removed", not excl)

    async with engine.begin() as conn:
        await conn.execute(text("UPDATE bowling_spells SET wickets = 1 WHERE game_id = :g AND player_id = :p AND innings_number = 4"),
                           {"g": G3, "p": P["fades"]})
    async with Session() as db:
        await mh.reconcile(db, A, apply=True)
    by_p = {r["player_id"]: r for r in await ten_rows()}
    check("Fred's card corrected to 7 wickets: our honour for it goes", P["fades"] not in by_p)
    check("Ted's typed honour is untouched", (by_p.get(P["typed"]) or {}).get("linked_game_id") == G2)

    print(f"\n{PASS} passed, {FAIL} failed")
    await engine.dispose()
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    asyncio.run(main())
