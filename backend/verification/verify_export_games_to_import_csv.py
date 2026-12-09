"""Synced games written out as a manual-games CSV, and imported back as the club's own cards.

Payneham (Dec 2026): Amy Freeman played PlayHQ games under her father Peter's registration, and
the club wants those matches to read as Amy's without merging the two. `export_games_to_import_csv`
writes the named PlayHQ games in the importer's own layout; the club renames the rows and imports
with the overwrite setting, which supersedes the synced game and locks the pairing.

Runs the SHIPPED exporter and the shipped import route bodies (preview, resolve, commit) against a
real Postgres, over the app's own effective views. Checks:

  * the CSV has exactly the importer's columns and imports without an error;
  * UNCHANGED, it reproduces every player's batting, bowling and fielding for the match (so the
    export is faithful), pairs with the PlayHQ game and locks the pairing;
  * RENAMED (Peter to Amy on his rows), Amy holds the lines, Peter holds none, and every teammate's
    lines are exactly as before;
  * a card with only Amy's row WIPES the teammates' lines from the match, which is why the export
    writes the whole side (a negative control for the design, not for a bug);
  * named-only players, captain, keeper, fall of wickets and the innings totals come across, the
    12th man is left out, and a two-innings game pairs batting with the bowling that follows it;
  * the exporter is read only (row counts of every table are unchanged by running it).

Run:
  DATABASE_URL=postgresql+asyncpg://postgres@/betterstats_verify?host=/tmp&port=5439 \
  python verification/verify_export_games_to_import_csv.py

CONTROL: a run with the exporter missing reports "ABSENT" and fails every import check.
"""
from __future__ import annotations

import asyncio
import csv
import io
import os
import sys
import uuid
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("SECRET_KEY", "verify-secret-key-for-tests-only")

from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from _view_ddl import view_statements
from app.models.db import (
    Base, BattingInnings, BowlingSpell, FallOfWicket, FieldingStat, Game, GameAppearance, Grade,
    Organisation, Player, Season, User,
)
from app.routers.manual_entries import (
    GAME_CSV_COLUMNS, GameResolveRequest, commit_manual_games, preview_manual_games, resolve_manual_games,
)
from app.services.game_import_staging_ddl import STATEMENTS as STAGING_DDL
from app.services.manual_innings_ddl import STATEMENTS as INNINGS_DDL
from app.services.superseded_ddl import STATEMENTS as SUPERSEDED_DDL

try:
    from app.scripts import export_games_to_import_csv as exp
    ABSENT = None
except Exception as exc:  # noqa: BLE001 - the control run
    exp, ABSENT = None, f"{type(exc).__name__}: {exc}"

DB = os.environ["DATABASE_URL"]
engine = create_async_engine(DB, echo=False)
Session = async_sessionmaker(engine, expire_on_commit=False)

PASS = FAIL = 0
FAILURES: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  ok   {label}")
    else:
        FAIL += 1
        FAILURES.append(label)
        print(f"  FAIL {label}{('  -- ' + detail) if detail else ''}")


ORG, USER, OPP = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
SEASON, GRADE = uuid.uuid4(), uuid.uuid4()
G1, G2 = uuid.uuid4(), uuid.uuid4()
PETER, AMY, SAM, JO, TIM, KIM = (uuid.uuid4() for _ in range(6))
NAMES = {PETER: "Freeman, Peter", AMY: "Freeman, Amy", SAM: "Smith, Sam", JO: "Jones, Jo",
         TIM: "Twelfth, Tim", KIM: "Kaur, Kim"}


class FakeUpload:
    def __init__(self, text_: str):
        self._data = text_.encode("utf-8-sig")
        self.filename = "export.csv"

    async def read(self):
        return self._data


def rows_of(csv_text: str) -> list[dict]:
    return list(csv.DictReader(io.StringIO(csv_text.lstrip("﻿"))))


async def setup() -> None:
    async with engine.begin() as conn:
        await conn.execute(text("DROP SCHEMA public CASCADE"))
        await conn.execute(text("CREATE SCHEMA public"))
        await conn.run_sync(Base.metadata.create_all)
        await conn.execute(text("ALTER TABLE games ADD COLUMN IF NOT EXISTS innings_totals JSONB"))
        for tbl, col in (await conn.execute(text(
                "SELECT table_name, column_name FROM information_schema.columns "
                "WHERE table_schema = 'public' AND data_type = 'json'"))).all():
            await conn.execute(text(
                f'ALTER TABLE "{tbl}" ALTER COLUMN "{col}" TYPE jsonb USING "{col}"::text::jsonb'))
        for name, sql in view_statements():
            await conn.execute(text(f"DROP VIEW IF EXISTS {name} CASCADE"))
            await conn.execute(text(sql.replace("OR REPLACE ", "")))
        for stmt in list(SUPERSEDED_DDL) + list(INNINGS_DDL) + list(STAGING_DDL):
            await conn.execute(text(stmt))
        await conn.execute(text("""
            CREATE TABLE IF NOT EXISTS player_achievements (
                id SERIAL PRIMARY KEY, player_id UUID, organisation_id UUID, season TEXT)"""))
        await conn.execute(text("""
            CREATE TABLE IF NOT EXISTS grade_merge_logs (
                id SERIAL PRIMARY KEY, merged_at TIMESTAMPTZ DEFAULT NOW(),
                org_id UUID NOT NULL, canonical_name TEXT NOT NULL,
                alias_name TEXT NOT NULL, undone_at TIMESTAMPTZ)"""))
        await conn.execute(text("""
            CREATE TABLE IF NOT EXISTS season_aliases (
                id SERIAL PRIMARY KEY, merged_at TIMESTAMPTZ DEFAULT NOW(),
                org_id UUID NOT NULL,
                canonical_season_id UUID NOT NULL REFERENCES seasons(id) ON DELETE CASCADE,
                alias_season_id UUID NOT NULL REFERENCES seasons(id) ON DELETE CASCADE,
                undone_at TIMESTAMPTZ)"""))
    async with Session() as s:
        s.add_all([
            User(id=USER, username="admin", password_hash="x"),
            Organisation(id=ORG, name="Payneham Cricket Club", slug="pay-export"),
            Season(id=SEASON, organisation_id=ORG, name="Summer 2020/21", year=2020),
            Grade(id=GRADE, season_id=SEASON, name="Womens 1st Grade"),
        ])
        await s.flush()
        s.add_all([Player(id=p, organisation_id=ORG, name=n) for p, n in NAMES.items()])
        await s.flush()
        # G1: one-day. We batted first (innings 1), they batted second (innings 2). Peter is the stand-in.
        s.add(Game(id=G1, grade_id=GRADE, played_at=date(2020, 12, 6), home_team="Payneham", away_team="Reynella",
                   home_org_id=ORG, opp_club_name="Reynella", result="LOSS", winning_team="Reynella",
                   is_final=False, match_format="One Day", venue="Payneham Oval"))
        # G2: two-day. We bat 1 and 3, they bat 2 and 4.
        s.add(Game(id=G2, grade_id=GRADE, played_at=date(2020, 12, 20), home_team="Gepps Cross (2) Blue", away_team="Payneham",
                   away_org_id=ORG, opp_club_name="Gepps Cross (2) Blue", result="LOSS", winning_team="Gepps Cross (2) Blue",
                   is_final=False, match_format="Two Day", venue="Gepps Cross"))
        await s.flush()
        await s.execute(text("UPDATE games SET innings_totals = CAST(:t AS JSONB) WHERE id = :g"), {
            "g": G1, "t": '[{"innings_number":1,"runs_scored":80,"wickets":5,"extras":6},'
                          '{"innings_number":2,"runs_scored":75,"wickets":10,"extras":4}]'})
        await s.execute(text("UPDATE games SET innings_totals = CAST(:t AS JSONB) WHERE id = :g"), {
            "g": G2, "t": '[{"innings_number":1,"runs_scored":120,"wickets":10,"extras":8},'
                          '{"innings_number":2,"runs_scored":150,"wickets":6,"extras":9},'
                          '{"innings_number":3,"runs_scored":90,"wickets":10,"extras":5},'
                          '{"innings_number":4,"runs_scored":40,"wickets":2,"extras":1}]'})
        for gid in (G1, G2):
            for pid, team, reserve, cap, keep in ((PETER, "Payneham", None, False, False), (SAM, "Payneham", None, True, False),
                                                  (JO, "Payneham", None, False, True), (TIM, "Payneham", True, False, False),
                                                  (KIM, "Payneham", None, False, False)):
                s.add(GameAppearance(game_id=gid, player_id=pid, team_name=team, is_reserve=reserve,
                                     is_captain=cap, is_wicket_keeper=keep))
        # G1 batting: Peter 0 (3b) b at 1; Sam 35 not out at 2; Kim 12 c at 3. Jo and Tim named only.
        s.add_all([
            BattingInnings(game_id=G1, player_id=PETER, innings_number=1, batting_position=1, runs=0, balls=3,
                           dismissal_type="b", not_out=False, did_not_bat=False),
            BattingInnings(game_id=G1, player_id=SAM, innings_number=1, batting_position=2, runs=35, balls=40, fours=4,
                           sixes=1, dismissal_type="", not_out=True, did_not_bat=False),
            BattingInnings(game_id=G1, player_id=KIM, innings_number=1, batting_position=3, runs=12, balls=15,
                           dismissal_type="c", not_out=False, did_not_bat=False, caught_behind=True),
            BowlingSpell(game_id=G1, player_id=SAM, innings_number=2, overs=4.0, maidens=0, runs=20, wickets=2,
                         wides=1, no_balls=0),
            BowlingSpell(game_id=G1, player_id=PETER, innings_number=2, overs=2.0, maidens=0, runs=10, wickets=0),
            FieldingStat(game_id=G1, player_id=SAM, catches=1, catches_wk=0, run_outs=0, stumpings=0),
            FieldingStat(game_id=G1, player_id=JO, catches=0, catches_wk=2, run_outs=0, stumpings=1),
            FallOfWicket(game_id=G1, innings_number=1, wicket_number=1, score_at_fall=0, player_id=PETER),
            FallOfWicket(game_id=G1, innings_number=1, wicket_number=2, score_at_fall=30, player_id=KIM),
        ])
        # G2: Sam bats in 1 and 3, bowls in 2 and 4. Peter bats in 1 only and bowls in 2.
        s.add_all([
            BattingInnings(game_id=G2, player_id=SAM, innings_number=1, batting_position=2, runs=20, balls=30,
                           dismissal_type="lbw", not_out=False, did_not_bat=False),
            BattingInnings(game_id=G2, player_id=SAM, innings_number=3, batting_position=2, runs=11, balls=22,
                           dismissal_type="b", not_out=False, did_not_bat=False),
            BattingInnings(game_id=G2, player_id=PETER, innings_number=1, batting_position=1, runs=5, balls=9,
                           dismissal_type="c", not_out=False, did_not_bat=False),
            BowlingSpell(game_id=G2, player_id=SAM, innings_number=2, overs=10.0, maidens=2, runs=40, wickets=3),
            BowlingSpell(game_id=G2, player_id=SAM, innings_number=4, overs=5.0, maidens=1, runs=15, wickets=1),
            BowlingSpell(game_id=G2, player_id=PETER, innings_number=2, overs=6.0, maidens=0, runs=30, wickets=1),
        ])
        await s.commit()


async def effective(game_ids: list, pid) -> dict:
    """What the profile views read for one player in these matches, whichever card is shown.

    An imported card's rows come back under the IMPORTED game's own id, so the PlayHQ ids and every
    imported game of the club are asked for together and the ids are dropped from the answer: what
    is compared is the lines, not which row they live on.
    """
    async with Session() as s:
        ids = [str(g) for g in game_ids] + [str(r[0]) for r in (await s.execute(text(
            "SELECT id FROM manual_games WHERE organisation_id = :o"), {"o": ORG})).all()]
        bat = (await s.execute(text(
            "SELECT innings_number, runs, balls FROM v_effective_batting_innings "
            "WHERE player_id = :p AND game_id::text = ANY(:g) AND NOT COALESCE(did_not_bat, FALSE)"), {"p": pid, "g": ids})).all()
        bowl = (await s.execute(text(
            "SELECT innings_number, overs, runs, wickets FROM v_effective_bowling_spells "
            "WHERE player_id = :p AND game_id::text = ANY(:g)"), {"p": pid, "g": ids})).all()
        fld = (await s.execute(text(
            "SELECT SUM(catches), SUM(catches_wk), SUM(stumpings) FROM v_effective_fielding_stats "
            "WHERE player_id = :p AND game_id::text = ANY(:g) GROUP BY game_id"), {"p": pid, "g": ids})).all()
    norm = lambda rows: sorted(tuple(str(x) for x in r) for r in rows)  # noqa: E731
    return {"bat": norm(bat), "bowl": norm(bowl), "fld": norm(fld)}


async def season_matches() -> dict:
    """Matches per player in the season, from the profile's own view."""
    async with Session() as s:
        return {r[0]: int(r[1]) for r in (await s.execute(text(
            "SELECT player_id, COALESCE(SUM(matches), 0) FROM v_effective_player_season_stats "
            "WHERE season_id = :s GROUP BY player_id"), {"s": SEASON})).all()}


async def run_import(csv_text: str, mode: str = "overwrite"):
    async with Session() as s:
        c, u = await s.get(Organisation, ORG), await s.get(User, USER)
        prev = await preview_manual_games(file=FakeUpload(csv_text), current_user=u, club=c, db=s)
        req = GameResolveRequest(token=prev.get("token"), rows=prev.get("rows") or [], duplicate_mode=mode)
        res = await resolve_manual_games(req=req, current_user=u, club=c, db=s)
        try:
            return res, await commit_manual_games(req=req, current_user=u, club=c, db=s), None
        except Exception as e:  # noqa: BLE001 - reported, not raised
            return res, None, f"{type(e).__name__}: {getattr(e, 'detail', e)}"


async def wipe_manual() -> None:
    async with Session() as s:
        await s.execute(text("TRUNCATE manual_games CASCADE"))
        await s.execute(text("TRUNCATE manual_edit_logs"))
        await s.execute(text("UPDATE seasons SET import_authoritative = FALSE"))
        await s.commit()


async def table_counts() -> dict:
    async with Session() as s:
        names = [r[0] for r in (await s.execute(text(
            "SELECT table_name FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE'"))).all()]
        return {n: (await s.execute(text(f'SELECT COUNT(*) FROM "{n}"'))).scalar() for n in sorted(names)}


async def _raises_exit(fn, **kw) -> bool:
    try:
        await fn(**kw)
    except SystemExit as e:
        return "No club matches" in str(e)
    return False


async def main() -> int:
    await setup()
    if ABSENT:
        check("the exporter exists", False, f"ABSENT: {ABSENT}")
        print(f"\n{PASS} passed, {FAIL} failed")
        return 1

    print("\n-- the export itself")
    before = await table_counts()
    async with Session() as s:
        rows, summaries, warnings = await exp.export_rows(s, str(ORG), [str(G1), str(G2)])
    after = await table_counts()
    check("the exporter is read only (every table has the same row count afterwards)", before == after,
          str({k: (before[k], after[k]) for k in before if before[k] != after.get(k)}))
    text_csv = exp.to_csv(rows)
    header = text_csv.splitlines()[0].split(",")
    check("the header is exactly the importer's column list, in order", header == list(GAME_CSV_COLUMNS))
    out = rows_of(text_csv)
    g1 = [r for r in out if r["played_at"] == "2020-12-06"]
    names_g1 = {r["player_name"] for r in g1 if r["player_name"]}
    check("every club player with a line or a place on the sheet is written, the 12th man is not",
          names_g1 == {"Freeman, Peter", "Smith, Sam", "Jones, Jo", "Kaur, Kim"}, str(sorted(names_g1)))
    jo = [r for r in g1 if r["player_name"] == "Jones, Jo"][0]
    check("a player named with no batting or bowling is written did-not-bat (the match still counts for him)",
          jo["did_not_bat"] == "true" and jo["fielding_catches_wk"] == "2" and jo["fielding_stumpings"] == "1")
    check("captain and wicket keeper come from the team sheet",
          [r["player_name"] for r in g1 if r["is_captain"] == "true"] == ["Smith, Sam"]
          and [r["player_name"] for r in g1 if r["is_wicketkeeper"] == "true"] == ["Jones, Jo"])
    carrier = [r for r in g1 if r["innings_total"]]
    check("our innings total, wickets and sundries are on one row of our innings",
          len(carrier) == 1 and carrier[0]["innings_total"] == "80" and carrier[0]["innings_wickets"] == "5"
          and carrier[0]["innings_extras"] == "6")
    opp = [r for r in g1 if r["opp_total"]]
    check("the opposition's total, wickets and sundries are on one row of theirs",
          len(opp) == 1 and opp[0]["opp_total"] == "75" and opp[0]["opp_innings_number"] == "2"
          and opp[0]["opp_wickets"] == "10" and opp[0]["opp_extras"] == "4")
    peter = [r for r in g1 if r["player_name"] == "Freeman, Peter"][0]
    check("a batter's fall of wicket rides on his own row", peter["fow_wicket"] == "1" and peter["fow_score"] == "0")
    check("the keeper's and caught-behind flags are kept", [r for r in g1 if r["player_name"] == "Kaur, Kim"][0]["batting_caught_behind"] == "true")
    g2 = [r for r in out if r["played_at"] == "2020-12-20"]
    sam2 = sorted((r for r in g2 if r["player_name"] == "Smith, Sam"), key=lambda r: int(r["innings_number"]))
    check("a two-innings game pairs each batting innings with the bowling that follows it (1 with 2, 3 with 4)",
          [(r["innings_number"], r["opp_innings_number"]) for r in sam2] == [("1", "2"), ("3", "4")],
          str([(r["innings_number"], r["opp_innings_number"]) for r in sam2]))
    check("the opposition is read as the other side's name, so the importer's match finds the game",
          {r["opposition"] for r in g1} == {"Reynella"} and {r["opposition"] for r in g2} == {"Gepps Cross (2) Blue"})
    check("no warnings for a clean game", warnings == [], str(warnings))

    print("\n-- imported UNCHANGED over the PlayHQ games")
    base = {p: await effective([G1, G2], p) for p in NAMES}
    res, done, err = await run_import(text_csv)
    check("the importer accepts the file with the overwrite setting", err is None and done is not None, str(err))
    async with Session() as s:
        pairs = (await s.execute(text(
            "SELECT superseded_by_game_id::text, pair_prefers_import, pairing_locked FROM manual_games "
            "ORDER BY played_at"))).all()
    check("each synced game is superseded by its imported card, preferred and locked",
          [(p[0], p[1], p[2]) for p in pairs] == [(str(G1), True, True), (str(G2), True, True)], str(pairs))
    after_same = {p: await effective([G1, G2], p) for p in NAMES}
    for pid in (PETER, SAM, KIM):
        check(f"{NAMES[pid]}: batting, bowling and fielding read the same as on the PlayHQ card",
              after_same[pid]["bat"] == base[pid]["bat"] and after_same[pid]["bowl"] == base[pid]["bowl"]
              and after_same[pid]["fld"] == base[pid]["fld"],
              f"{base[pid]} -> {after_same[pid]}")
    check("the keeper's fielding comes across", after_same[JO]["fld"] == base[JO]["fld"], f"{base[JO]} -> {after_same[JO]}")
    got = await season_matches()
    # Played both games, or named in both with nothing recorded (still a match); the 12th man played neither.
    check("every player's Matches for the season is what the PlayHQ cards gave (2 each; the 12th man 0)",
          all(got.get(p, 0) == 2 for p in (PETER, SAM, JO, KIM)) and got.get(TIM, 0) == 0, str(got))

    print("\n-- the rows renamed from Peter to Amy")
    await wipe_manual()
    renamed = text_csv.replace("Freeman, Peter", "Freeman, Amy")
    res, done, err = await run_import(renamed)
    check("the renamed file imports", err is None and done is not None, str(err))
    amy, pet = await effective([G1, G2], AMY), await effective([G1, G2], PETER)
    check("Amy now holds the batting, bowling and fielding Peter held",
          amy["bat"] == base[PETER]["bat"] and amy["bowl"] == base[PETER]["bowl"], f"{amy} vs {base[PETER]}")
    check("Peter holds none of them", pet["bat"] == [] and pet["bowl"] == [] and pet["fld"] == [], str(pet))
    for pid in (SAM, KIM, JO):
        now = await effective([G1, G2], pid)
        check(f"{NAMES[pid]} is unchanged by the swap", now == base[pid], f"{base[pid]} -> {now}")
    async with Session() as s:
        peter_left = (await s.execute(text(
            "SELECT COUNT(*) FROM batting_innings WHERE player_id = :p AND game_id = ANY(CAST(:g AS uuid[]))"),
            {"p": PETER, "g": [str(G1), str(G2)]})).scalar()
    got = await season_matches()
    check("after the swap Amy has the two matches, Peter none, and the teammates keep theirs",
          got.get(AMY, 0) == 2 and got.get(PETER, 0) == 0 and all(got.get(p, 0) == 2 for p in (SAM, JO, KIM)), str(got))
    check("the PlayHQ rows are still stored (hidden, not deleted), so the import can be undone", peter_left == 2, str(peter_left))

    print("\n-- a sync that stores the PlayHQ game again, and undoing the import")
    async with Session() as s:
        # A Full Rebuild deletes a synced game's rows and stores them again under the same ids.
        await s.execute(text("DELETE FROM batting_innings WHERE player_id = :p AND game_id = :g"), {"p": PETER, "g": G1})
        await s.execute(text(
            "INSERT INTO batting_innings (game_id, player_id, innings_number, batting_position, runs, balls, "
            "dismissal_type, not_out, did_not_bat) VALUES (:g, :p, 1, 1, 0, 3, 'b', false, false)"), {"g": G1, "p": PETER})
        await s.commit()
    pet2, amy2 = await effective([G1, G2], PETER), await effective([G1, G2], AMY)
    check("after the PlayHQ game is stored again, Peter still holds none of it and Amy still holds hers",
          pet2["bat"] == [] and amy2["bat"] == base[PETER]["bat"], f"{pet2} / {amy2}")
    async with Session() as s:
        log = (await s.execute(text(
            "SELECT id FROM manual_edit_logs WHERE organisation_id = :o AND action = 'import' "
            "AND target_table = 'manual_games' ORDER BY id DESC LIMIT 1"), {"o": ORG})).scalar()
    from app.routers.manual_entries import undo_edit
    err = None
    try:
        async with Session() as s:
            await undo_edit(log_id=log, current_user=await s.get(User, USER), club=await s.get(Organisation, ORG), db=s)
    except Exception as e:  # noqa: BLE001
        err = f"{type(e).__name__}: {getattr(e, 'detail', e)}"
    pet3, amy3 = await effective([G1, G2], PETER), await effective([G1, G2], AMY)
    async with Session() as s:
        left = (await s.execute(text("SELECT COUNT(*) FROM manual_games WHERE organisation_id = :o"), {"o": ORG})).scalar()
        auth = (await s.execute(text("SELECT import_authoritative FROM seasons WHERE id = :s"), {"s": SEASON})).scalar()
    check("undoing the import removes the club cards and the PlayHQ games read again, Peter's included",
          err is None and left == 0 and pet3["bat"] == base[PETER]["bat"] and amy3["bat"] == [], f"{err} left={left} {pet3} {amy3}")
    check("and the season goes back to how it was before the import (not counted from scorecards)", auth is False, str(auth))

    print("\n-- finding the ids")
    async with Session() as s:
        found = await exp.find_players(s, str(ORG), "Freeman")
        listed = await exp.player_games(s, str(ORG), str(PETER))
        ranged = await exp.player_games(s, str(ORG), str(PETER), date(2020, 12, 10), date(2020, 12, 31))
    check("find lists both Freemans with their ids", {p["name"]: p["id"] for p in found} == {
        "Freeman, Amy": str(AMY), "Freeman, Peter": str(PETER)}, str(found))
    check("games lists Peter's games with ids, dates and the other side's name",
          [(g["game_id"], str(g["played_at"]), g["opposition"]) for g in listed] == [
              (str(G1), "2020-12-06", "Reynella"), (str(G2), "2020-12-20", "Gepps Cross (2) Blue")], str(listed))
    check("games honours a date range", [g["game_id"] for g in ranged] == [str(G2)], str(ranged))

    print("\n-- the command itself (the entry point the club runs), in all three modes")
    import argparse
    import contextlib
    import tempfile
    from datetime import date as _d

    async def cli(**kw) -> tuple[int, str]:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = await exp._main(argparse.Namespace(**kw))
        return code, buf.getvalue()

    code, out_find = await cli(mode="find", club="pay-export", name="Freeman")
    check("`find` runs from the club's slug and prints both ids",
          code == 0 and str(PETER) in out_find and str(AMY) in out_find, out_find[:200])
    code, out_games = await cli(mode="games", club=str(ORG), player=str(PETER), date_from=None, date_to=None)
    check("`games` runs from the club id and lists both games with their ids",
          code == 0 and str(G1) in out_games and str(G2) in out_games, out_games[:200])
    path = tempfile.mktemp(suffix=".csv")
    code, out_exp = await cli(mode="export", club="pay-export", games=[str(G1)], out=path)
    written = rows_of(open(path, encoding="utf-8-sig").read()) if os.path.exists(path) else []
    check("`export` writes the file, prints the summary and says nothing was changed",
          code == 0 and len(written) > 0 and "Nothing in the database was changed" in out_exp and "Reynella" in out_exp,
          out_exp[-300:])
    check("an unknown club stops with a message and no traceback",
          await _raises_exit(cli, mode="find", club="no-such-club", name="x"))
    if os.path.exists(path):
        os.remove(path)

    print("\n-- why the whole side is exported: a card with only Amy's row hides the teammates")
    await wipe_manual()
    only_amy = [r for r in rows_of(renamed) if r["player_name"] in ("Freeman, Amy", "") and r["played_at"] == "2020-12-06"]
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=list(GAME_CSV_COLUMNS), extrasaction="ignore", restval="")
    w.writeheader()
    w.writerows(only_amy)
    res, done, err = await run_import(buf.getvalue())
    sam_now = await effective([G1], SAM)
    check("with only Amy's row, Sam's batting for the match is gone (the swap replaces the whole card)",
          err is None and sam_now["bat"] == [] and base[SAM]["bat"] != [], f"{err} {sam_now}")

    print("\n-- a called-off game (nothing recorded) is warned about, because a club card for it would make it count")
    await wipe_manual()
    g3 = uuid.uuid4()
    async with Session() as s:
        s.add(Game(id=g3, grade_id=GRADE, played_at=date(2021, 10, 30), home_team="Adelaide Thunder", away_team="Payneham Gold",
                   away_org_id=ORG, opp_club_name="Adelaide Thunder", result=None, is_final=False, match_format="One Day"))
        await s.flush()
        for pid in (PETER, SAM):
            s.add(GameAppearance(game_id=g3, player_id=pid, team_name="Payneham Gold"))
        await s.commit()
    async with Session() as s:
        rows3, _summ, warn3 = await exp.export_rows(s, str(ORG), [str(g3)])
        rows1, _s1, warn1 = await exp.export_rows(s, str(ORG), [str(G1)])
    check("the export warns that a game with nothing recorded looks called off and should be left out",
          len(warn3) == 1 and "called off" in warn3[0] and "Leave it out" in warn3[0], str(warn3))
    check("and does not warn about a game that was played", warn1 == [], str(warn1))
    async with Session() as s:
        rows_played, _s2, _w2 = await exp.export_rows(s, str(ORG), [str(G1), str(G2)])
    await wipe_manual()
    res, done, err1 = await run_import(exp.to_csv(rows_played))
    with_played = await season_matches()
    res, done, err2 = await run_import(exp.to_csv(rows3))
    with_called_off = await season_matches()
    check("the hazard is real: adding a club card for the called-off game raises Sam's Matches by exactly one",
          err1 is None and err2 is None and with_called_off.get(SAM, 0) == with_played.get(SAM, 0) + 1,
          f"{with_played} -> {with_called_off} ({err1} {err2})")

    print("\n-- a played game with nobody's batting recorded: which innings was ours (Payneham 05/02/2022)")
    made = {}
    async with Session() as s:
        for tag, result, totals in (
                ("win", "WIN", '[{"innings_number":1,"runs_scored":94,"wickets":5,"extras":3},{"innings_number":2,"runs_scored":84,"wickets":8,"extras":2}]'),
                ("loss", "LOSS", '[{"innings_number":1,"runs_scored":94,"wickets":5,"extras":3},{"innings_number":2,"runs_scored":84,"wickets":8,"extras":2}]'),
                ("draw", "DRAW", '[{"innings_number":1,"runs_scored":94,"wickets":5,"extras":3},{"innings_number":2,"runs_scored":84,"wickets":8,"extras":2}]')):
            gid_ = uuid.uuid4()
            made[tag] = gid_
            s.add(Game(id=gid_, grade_id=GRADE, played_at=date(2022, 2, {"win": 5, "loss": 12, "draw": 19}[tag]),
                       home_team="Payneham Gold", away_team=f"Lions {tag}", home_org_id=ORG, opp_club_name=f"Lions {tag}",
                       result=result, is_final=False, match_format="One Day"))
            await s.flush()
            await s.execute(text("UPDATE games SET innings_totals = CAST(:t AS JSONB) WHERE id = :g"), {"g": gid_, "t": totals})
            for pid in (PETER, SAM):
                s.add(GameAppearance(game_id=gid_, player_id=pid, team_name="Payneham Gold"))
        await s.commit()
    async with Session() as s:
        out = {t: await exp.export_rows(s, str(ORG), [str(g)]) for t, g in made.items()}
    wsum = out["win"][1][str(made["win"])]
    check("a win with no lines: our innings is the higher score (1), the opposition's is 2, and the export says it inferred it",
          wsum["our_innings"] == [1] and wsum["opposition_innings"] == [2]
          and any("INFERRED" in w for w in out["win"][2]), str((wsum["our_innings"], wsum["opposition_innings"], out["win"][2])))
    lsum = out["loss"][1][str(made["loss"])]
    check("a loss with no lines: our innings is the lower score (2), the opposition's is 1",
          lsum["our_innings"] == [2] and lsum["opposition_innings"] == [1], str((lsum["our_innings"], lsum["opposition_innings"])))
    dsum = out["draw"][1][str(made["draw"])]
    drows = [r for r in out["draw"][0] if r.get("innings_total") or r.get("opp_total")]
    check("a draw with no lines: nothing is guessed, no totals are written, and the export says they were left out",
          drows == [] and dsum["opposition_innings"] == [] and any("left out" in w for w in out["draw"][2]),
          str((drows, dsum["opposition_innings"], out["draw"][2])))
    # And the imported card puts each total on the right side.
    await wipe_manual()
    res, done, err = await run_import(exp.to_csv(out["win"][0]))
    async with Session() as s:
        sides = (await s.execute(text(
            "SELECT i.innings_number, i.batting_side, i.total_runs, i.total_wickets FROM manual_innings i "
            "JOIN manual_games g ON g.id = i.manual_game_id WHERE g.organisation_id = :o ORDER BY i.innings_number"),
            {"o": ORG})).all()
    check("imported, the 94 for 5 is our innings and the 84 for 8 is theirs, each once",
          err is None and [(r[0], r[1], r[2], r[3]) for r in sides] == [(1, "us", 94, 5), (2, "opposition", 84, 8)], f"{err} {sides}")

    print("\n-- redacted players the club has labelled with a number (stored name ********, shown as 1 to 19)")
    await wipe_manual()
    num = {n: uuid.uuid4() for n in ("1", "3", "12", "13")}
    gnum = uuid.uuid4()
    async with Session() as s:
        for n, pid in num.items():
            s.add(Player(id=pid, organisation_id=ORG, name="********", display_name_override=n))
        await s.flush()
        s.add(Game(id=gnum, grade_id=GRADE, played_at=date(2022, 3, 5), home_team="Payneham Gold", away_team="Lions N",
                   home_org_id=ORG, opp_club_name="Lions N", result="WIN", is_final=False, match_format="One Day"))
        await s.flush()
        await s.execute(text("UPDATE games SET innings_totals = CAST(:t AS JSONB) WHERE id = :g"), {"g": gnum,
            "t": '[{"innings_number":1,"runs_scored":100,"wickets":4,"extras":0},{"innings_number":2,"runs_scored":50,"wickets":10,"extras":0}]'})
        for i, pid in enumerate(num.values(), start=1):
            s.add(GameAppearance(game_id=gnum, player_id=pid, team_name="Payneham Gold"))
            s.add(BattingInnings(game_id=gnum, player_id=pid, innings_number=1, batting_position=i, runs=10 * i,
                                 balls=5 * i, dismissal_type="b", not_out=False, did_not_bat=False))
        await s.commit()
    players_before = (await table_counts())["players"]
    async with Session() as s:
        rows_n, _sn, _wn = await exp.export_rows(s, str(ORG), [str(gnum)])
    res, done, err = await run_import(exp.to_csv(rows_n))
    got_n = {}
    for n, pid in num.items():
        got_n[n] = (await effective([gnum], pid))["bat"]
    check("numbered players (including 3 against 13 and 1 against 12) each keep their own batting, and none is created",
          err is None and (await table_counts())["players"] == players_before
          and all(got_n[n] == [("1", str(10 * i), str(5 * i))] for i, n in enumerate(num, start=1)), f"{err} {got_n}")

    print(f"\n{PASS} passed, {FAIL} failed")
    if FAIL:
        for f in FAILURES:
            print("  -", f)
    await engine.dispose()
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
