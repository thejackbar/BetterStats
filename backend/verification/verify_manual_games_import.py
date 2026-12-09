"""The manual games CSV import, with the historical-stats wizard's review step.

The strict endpoint refuses a row naming a season, grade or player the club
does not already hold — which, for a club importing a whole history out of an
old scoring program, is every row. This suite drives the SHIPPED route bodies
for the preview/resolve/commit wizard that creates them instead, and the undo
that takes them back.

The two things worth failing on:

  * a season or grade is created without ceremony (there is no identity
    question to get wrong), but a PLAYER is proposed and never auto-created —
    this codebase already carries the scars of a name matcher putting two
    people on one record;
  * an undo removes what the import created and NOTHING ELSE, so a player who
    has since been synced, or a season that now holds another club's own work,
    survives it.

Run:
  DATABASE_URL=postgresql+asyncpg://postgres@/betterstats_verify?host=/tmp&port=5439 \
  python verification/verify_manual_games_import.py
"""
from __future__ import annotations

import asyncio
import inspect
import io
import os
import re
import sys
import uuid
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("SECRET_KEY", "verify-secret-key-for-tests-only")

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from _view_ddl import view_statements
from app.services.superseded_ddl import STATEMENTS as SUPERSEDED_DDL
from app.models.db import (
    Base, BattingInnings, BowlingSpell, Game, Grade, ManualBattingInnings,
    ManualBowlingSpell, ManualEditLog, ManualFieldingStat, ManualGame,
    Organisation, Player, PlayerSeasonStats, Season, User,
)
from app.services import match_pairing

# Behind a guard so a CONTROL RUN against the previous commit reports the
# feature missing as failed checks rather than dying on an ImportError before
# a single one runs.
MISSING: list[str] = []
try:
    from app.routers.manual_entries import (
        GameResolveRequest, commit_manual_games, preview_manual_games,
        resolve_manual_games,
    )
    HAVE = True
except ImportError as exc:  # pragma: no cover - control run only
    HAVE = False
    MISSING.append(str(exc))

from fastapi import HTTPException

from app.routers.manual_entries import (
    GAME_CSV_COLUMNS, _MAX_GAME_UPLOAD_BYTES, import_manual_games, list_audit,
    undo_edit,
)

try:
    from app.scripts.repair_overwrite_pairs import repair_org
    HAVE_REPAIR = True
except ImportError as exc:  # pragma: no cover - control run only
    HAVE_REPAIR = False
    repair_org = None
    MISSING.append(str(exc))

try:
    from app.services import statlab
except ImportError as exc:  # pragma: no cover - control run only
    statlab = None
    MISSING.append(str(exc))

try:
    from app.services import game_import_staging
    from app.services.game_import_staging_ddl import STATEMENTS as STAGING_DDL
    HAVE_STAGING = True
except ImportError as exc:  # pragma: no cover - control run only
    HAVE_STAGING = False
    STAGING_DDL = []
    game_import_staging = None
    MISSING.append(str(exc))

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


ORG = uuid.uuid4()
OTHER = uuid.uuid4()
USER = uuid.uuid4()

S_HELD = uuid.uuid4()      # the one season the club already has
G_HELD = uuid.uuid4()      # and its one grade
P_HELD = uuid.uuid4()      # a player the sheet names exactly
P_FUZZY = uuid.uuid4()     # a player the sheet names with a middle initial
P_TWIN_A = uuid.uuid4()    # two people sharing one name — must never be
P_TWIN_B = uuid.uuid4()    # auto-matched
P_SYNCED = uuid.uuid4()    # carries a grassroots id, so never deletable
P_OTHER = uuid.uuid4()     # another club's player


class FakeUpload:
    """Enough of UploadFile for the preview route body."""

    def __init__(self, text_: str, filename: str = "scorecards.csv"):
        self._data = text_.encode("utf-8-sig")
        self.filename = filename

    async def read(self):
        return self._data


_PREVIEW_TAKES_DB = "db" in inspect.signature(preview_manual_games).parameters


async def preview(*, file, current_user, club, db):
    """`preview_manual_games`, with or without the session it now takes.

    The staging build passes the sheet a session to hold it in; the build
    before it had none. Reported rather than raised, or a control run dies on
    the first call and says nothing about everything below it.
    """
    if _PREVIEW_TAKES_DB:
        return await preview_manual_games(
            file=file, current_user=current_user, club=club, db=db)
    return await preview_manual_games(file=file, current_user=current_user, club=club)


def csv_text(rows: list[dict], headers: list[str] | None = None) -> str:
    import csv as _csv
    buf = io.StringIO()
    w = _csv.DictWriter(buf, fieldnames=headers or GAME_CSV_COLUMNS, extrasaction="ignore")
    w.writeheader()
    for r in rows:
        w.writerow(r)
    return buf.getvalue()


def game_row(**kw) -> dict:
    row = {c: "" for c in GAME_CSV_COLUMNS}
    row.update(kw)
    return row


# The sheet a club's converted history actually looks like. Dismissals are
# in BetterStats' OWN stored vocabulary — short and lowercase, per
# sync._GR_DISMISSAL_SHORT — because that is what the donut's CASE matches
# on, case-sensitively. A human-readable 'Caught' falls through to ELSE and
# draws its own slice beside the real one.
# The sheet a club's converted history actually looks like: a season, a grade
# and most of the people are new, one person is already on the roster, one is
# the same person under a slightly different spelling.
SHEET = [
    # 1992/93 Grade 2 — none of the season, grade or these players exist yet
    game_row(game_key="1992-001", played_at="1992-10-17", opposition="Mandurah",
             venue="Peelwood", season_name="1992/93", grade_name="Grade 2",
             winning_team="Shoalwater Bay", result="Won",
             player_name="Guest, Rob", innings_number="1", batting_position="1",
             batting_runs="19", batting_fours="2", batting_sixes="0",
             batting_not_out="false", did_not_bat="false", dismissal_type="b",
             bowling_overs="8.0", bowling_maidens="1", bowling_runs="30",
             bowling_wickets="2", fielding_catches="1"),
    game_row(game_key="1992-001", played_at="1992-10-17", opposition="Mandurah",
             venue="Peelwood", season_name="1992/93", grade_name="Grade 2",
             player_name="Appleby, Rick", innings_number="1", batting_position="2",
             batting_runs="57", batting_not_out="true", did_not_bat="false"),
    game_row(game_key="1992-001", played_at="1992-10-17", opposition="Mandurah",
             venue="Peelwood", season_name="1992/93", grade_name="Grade 2",
             player_name="Barlow, Craig R", innings_number="1", batting_position="3",
             batting_runs="12", did_not_bat="false", dismissal_type="c",
             batting_caught_behind="true"),
    # A PLAIN catch, so "the keeper's one is not swept in with the ordinary
    # ones" has something to be true about. An already-matched name, to leave
    # the unresolved count alone.
    game_row(game_key="1992-001", played_at="1992-10-17", opposition="Mandurah",
             venue="Peelwood", season_name="1992/93", grade_name="Grade 2",
             player_name="Held, Harry", innings_number="1", batting_position="4",
             batting_runs="8", did_not_bat="false", dismissal_type="c"),
    # second leg of the same two-day match, as its own innings
    game_row(game_key="1992-001", played_at="1992-10-17", opposition="Mandurah",
             venue="Peelwood", season_name="1992/93", grade_name="Grade 2",
             player_name="Guest, Rob", innings_number="2", batting_position="1",
             batting_runs="4", did_not_bat="false", dismissal_type="lbw"),
    # a second match, in a season the club DOES hold, under its existing grade
    game_row(game_key="2010-001", played_at="2010-11-13", opposition="Bayswater",
             venue="Hyde Park", season_name="Summer 2010/11", grade_name="1st Grade",
             player_name="Held, Harry", innings_number="1", batting_position="4",
             batting_runs="45", batting_balls="60", did_not_bat="false",
             dismissal_type="run out", bowling_overs="8.2", bowling_maidens="2",
             bowling_runs="25", bowling_wickets="3", bowling_wides="1",
             fielding_catches_wk="2", fielding_stumpings="1"),
]


async def reset(session) -> None:
    for tbl in ("manual_fielding_stats", "manual_bowling_spells", "manual_batting_innings",
                "manual_games", "manual_edit_logs", "games", "grades", "seasons", "players",
                "club_memberships", "organisations", "users"):
        await session.execute(text(f"TRUNCATE {tbl} CASCADE"))
    await session.commit()


async def seed(session) -> None:
    session.add_all([
        User(id=USER, username="admin", password_hash="x"),
        Organisation(id=ORG, name="Shoalwater Bay", slug="shoalwater"),
        Organisation(id=OTHER, name="Somebody Else", slug="other"),
        Season(id=S_HELD, organisation_id=ORG, name="Summer 2010/11", year=2010),
        Grade(id=G_HELD, season_id=S_HELD, name="1st Grade"),
        Player(id=P_HELD, organisation_id=ORG, name="Held, Harry"),
        Player(id=P_FUZZY, organisation_id=ORG, name="Craig Barlow"),
        Player(id=P_TWIN_A, organisation_id=ORG, name="Twin, Sam"),
        Player(id=P_TWIN_B, organisation_id=ORG, name="Twin, Sam"),
        Player(id=P_SYNCED, organisation_id=ORG, name="Synced, Sid",
               grassroots_id=str(uuid.uuid4())),
        Player(id=P_OTHER, organisation_id=OTHER, name="Guest, Rob"),
    ])
    await session.commit()


async def club(session) -> Organisation:
    return await session.get(Organisation, ORG)


async def user(session) -> User:
    return await session.get(User, USER)


def by_label(rows, key, value):
    return next((r for r in rows if r.get(key) == value), None)


async def main() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        # Lifespan DDL (v9.170.6): every venue read looks up merged spellings and typed grounds.
        from app.services.venue_alias_ddl import STATEMENTS as VENUE_ALIAS_DDL
        for stmt in VENUE_ALIAS_DDL:
            await conn.execute(text(stmt))
        # v9.170.8: every opponent read looks up the club's opposition merges.
        from app.services.opposition_merge_ddl import STATEMENTS as OPP_MERGE_DDL
        for stmt in OPP_MERGE_DDL:
            await conn.execute(text(stmt))
        # Lifespan DDL (main.py), not on the ORM model: the shared "not played" predicate reads it.
        await conn.execute(text("ALTER TABLE games ADD COLUMN IF NOT EXISTS innings_totals JSONB"))
        json_cols = (await conn.execute(text(
            "SELECT table_name, column_name FROM information_schema.columns "
            "WHERE table_schema = 'public' AND data_type = 'json'"))).all()
        for tbl, col in json_cols:
            await conn.execute(text(
                f'ALTER TABLE "{tbl}" ALTER COLUMN "{col}" TYPE jsonb '
                f'USING "{col}"::text::jsonb'))
        for name, sql in view_statements():
            await conn.execute(text(f"DROP VIEW IF EXISTS {name} CASCADE"))
            await conn.execute(text(sql.replace("OR REPLACE ", "")))
        # The two-source overwrite/lock columns and the effective views that
        # honour them (services/superseded_ddl) are what the app runs on top of
        # the migrations at boot. Base views alone carry neither pairing nor the
        # import_authoritative aggregate re-source, so a suite that stopped at
        # view_statements would be testing SQL the app does not run — the trap
        # migration 291 already caught. Idempotent, so a shared DB that already
        # has the columns is a no-op.
        for _stmt in SUPERSEDED_DDL:
            await conn.execute(text(_stmt))
        # A lifespan-only table this route body reaches through the undo's
        # player cleanup — create_all cannot see it.
        await conn.execute(text("""
            CREATE TABLE IF NOT EXISTS player_achievements (
                id SERIAL PRIMARY KEY,
                player_id UUID,
                organisation_id UUID,
                season TEXT
            )
        """))
        # StatLab's live path reads the grade-merge log, another lifespan-only
        # raw-SQL table; copied column for column from main.py.
        await conn.execute(text("""
            CREATE TABLE IF NOT EXISTS grade_merge_logs (
                id SERIAL PRIMARY KEY,
                merged_at TIMESTAMPTZ DEFAULT NOW(),
                org_id UUID NOT NULL,
                canonical_name TEXT NOT NULL,
                alias_name TEXT NOT NULL,
                undone_at TIMESTAMPTZ
            )
        """))
        # Migration 302's staging table, likewise invisible to create_all.
        # Pulled out of the SHIPPED DDL rather than retyped, so a table that
        # merely LOOKS right cannot pass.
        for _stmt in STAGING_DDL:
            await conn.execute(text(_stmt))

    async with Session() as session:
        await reset(session)
        await seed(session)

    if not HAVE:  # pragma: no cover - control run only
        check("the games import wizard is available", False, "; ".join(MISSING))
        print(f"\n{PASS} passed, {FAIL} failed")
        sys.exit(1)

    print("\n-- THE REPORTED CASE: a whole history, none of which the club holds --")
    async with Session() as session:
        c = await club(session)
        u = await user(session)
        prev = await preview(
            file=FakeUpload(csv_text(SHEET)), current_user=u, club=c, db=session)
        check("the preview reads every row", prev["row_count"] == len(SHEET),
              str(prev["row_count"]))
        check("and reports no unknown columns", prev["unknown_columns"] == [],
              str(prev["unknown_columns"]))

        req = GameResolveRequest(filename="scorecards.csv", rows=prev["rows"])
        res = await resolve_manual_games(req=req, current_user=u, club=c, db=session)

        check("it counts the two matches, not the five rows", res["games"] == 2,
              str(res["games"]))
        s_new = by_label(res["seasons"], "raw_label", "1992/93")
        s_old = by_label(res["seasons"], "raw_label", "Summer 2010/11")
        check("the season the club has no row for is proposed for creation",
              (s_new or {}).get("status") == "new" and (s_new or {}).get("will_create") is True,
              str(s_new))
        check("the season it already holds is matched, not created again",
              (s_old or {}).get("season_id") == str(S_HELD)
              and not (s_old or {}).get("will_create"), str(s_old))
        g_new = by_label(res["grades"], "raw_label", "Grade 2")
        g_old = by_label(res["grades"], "raw_label", "1st Grade")
        check("the grade the club has never run is proposed for creation",
              (g_new or {}).get("status") == "new" and (g_new or {}).get("grade_name") == "Grade 2",
              str(g_new))
        check("its own existing grade is matched by name",
              (g_old or {}).get("grade_name") == "1st Grade"
              and not (g_old or {}).get("will_create"), str(g_old))
        check("and each grade says which seasons it is used in",
              (g_new or {}).get("used_in_seasons") == ["1992/93"], str(g_new))

        print("\n-- PLAYERS: matched, proposed, never silently created --")
        p_held = by_label(res["players"], "raw_name", "Held, Harry")
        p_fuzzy = by_label(res["players"], "raw_name", "Barlow, Craig R")
        p_new = by_label(res["players"], "raw_name", "Guest, Rob")
        check("a name the club already holds is matched outright",
              (p_held or {}).get("player_id") == str(P_HELD)
              and (p_held or {}).get("status") == "exact", str(p_held))
        check("a middle initial the roster lacks still finds the same person",
              (p_fuzzy or {}).get("player_id") == str(P_FUZZY), str(p_fuzzy))
        check("a name nobody holds is NOT auto-created — it needs an answer",
              (p_new or {}).get("player_id") is None
              and (p_new or {}).get("status") not in ("new", "manual"), str(p_new))
        check("another club's player of that exact name is never offered",
              str(P_OTHER) not in str(res["players"]))
        check("the review says how many names are still unanswered",
              res["totals"]["players_unresolved"] == 2,
              str(res["totals"]))
        check("and warns in words, naming them",
              any("still need an answer" in w for w in res["warnings"]),
              str(res["warnings"]))
        check("the sheet's own figures ride along, so two people sharing a "
              "surname can be told apart without opening the file",
              (p_new or {}).get("sheet", {}).get("runs") == 23
              and (p_new or {}).get("sheet", {}).get("wickets") == 2,
              str((p_new or {}).get("sheet")))
        check("nothing is created by a resolve — it is read-only",
              (await session.execute(select(Season).where(Season.organisation_id == ORG))
               ).scalars().all().__len__() == 1)

        print("\n-- COMMIT REFUSES while a name is unanswered --")
        try:
            await commit_manual_games(req=req, current_user=u, club=c, db=session)
            check("an unanswered name blocks the commit", False, "it committed")
        except Exception as e:
            check("an unanswered name blocks the commit", "need an answer" in str(e), str(e)[:120])
        await session.rollback()
        check("and nothing was written by the attempt",
              len((await session.execute(select(ManualGame))).scalars().all()) == 0)

    print("\n-- THE ADMIN ANSWERS, AND THE IMPORT LANDS --")
    async with Session() as session:
        c = await club(session)
        u = await user(session)
        req = GameResolveRequest(
            filename="scorecards.csv", rows=csv_rows,
            player_overrides={"Guest, Rob": "__new__", "Appleby, Rick": "__new__"},
        )
        res = await resolve_manual_games(req=req, current_user=u, club=c, db=session)
        check("with both answered, nothing is left unresolved",
              res["totals"]["players_unresolved"] == 0, str(res["totals"]))
        check("the review names exactly what it will create: 1 season",
              res["will_create"]["seasons"] == 1, str(res["will_create"]))
        check("1 grade — one row per (season, grade) actually used",
              res["will_create"]["grades"] == 1, str(res["will_create"]))
        check("and 2 players", res["will_create"]["players"] == 2, str(res["will_create"]))

        out = await commit_manual_games(req=req, current_user=u, club=c, db=session)
        check("the commit reports what it did", out["games_created"] == 2, str(out))
        check("creating the season", out["seasons_created"] == 1, str(out))
        check("the grade", out["grades_created"] == 1, str(out))
        check("and the two players", out["players_created"] == 2, str(out))
        check("with no row errors", out["errors"] == 0, str(out.get("errors_detail")))

    async with Session() as session:
        seasons = (await session.execute(
            select(Season).where(Season.organisation_id == ORG))).scalars().all()
        made = next((s for s in seasons if s.name == "1992/93"), None)
        check("the created season carries the sheet's own label, not a renamed one",
              made is not None, str([s.name for s in seasons]))
        check("its year is read off that label", made and made.year == 1992,
              str(made and made.year))
        check("and grassroots_id stays NULL — the not-from-a-sync marker",
              made and made.grassroots_id is None)
        grades = (await session.execute(
            select(Grade).join(Season, Season.id == Grade.season_id)
            .where(Season.organisation_id == ORG))).scalars().all()
        check("the grade was created inside that season, not another",
              any(g.name == "Grade 2" and g.season_id == made.id for g in grades),
              str([(g.name, str(g.season_id)) for g in grades]))
        g2 = next(g for g in grades if g.name == "Grade 2")
        check("with its category and categories BOTH set, per the house rule",
              g2.category and g2.categories, f"{g2.category} / {g2.categories}")

        games = (await session.execute(
            select(ManualGame).where(ManualGame.organisation_id == ORG))).scalars().all()
        check("both matches landed", len(games) == 2, str(len(games)))
        old = next(g for g in games if str(g.season_id) == str(S_HELD))
        check("the one in an existing season reused it rather than making a second",
              old.grade_id == G_HELD, str(old.grade_id))
        check("with its date, opposition and venue", (
            old.played_at == date(2010, 11, 13) and old.opposition == "Bayswater"
            and old.venue == "Hyde Park"))

        bat = (await session.execute(select(ManualBattingInnings))).scalars().all()
        check("every batting row is written", len(bat) == 6, str(len(bat)))
        check("a not out is flagged", any(b.not_out for b in bat))
        check("the second leg is its own innings, not a duplicate of the first",
              sorted({b.innings_number for b in bat}) == [1, 2],
              str(sorted({b.innings_number for b in bat})))
        cb = [b for b in bat if b.caught_behind]
        check("a keeper's catch is stored as one — the sheet said so and the "
              "column now exists to hold it (migration 291)",
              len(cb) == 1 and cb[0].dismissal_type == "c",
              str([(b.dismissal_type, b.caught_behind) for b in bat]))
        check("and a plain catch stays NULL, not false — the card saying "
              "nothing is a different answer from the card saying not the keeper",
              all(b.caught_behind is None for b in bat if b not in cb),
              str([b.caught_behind for b in bat]))
        bowl = (await session.execute(select(ManualBowlingSpell))).scalars().all()
        check("bowling figures land, overs in cricket notation",
              sorted(round(float(b.overs), 1) for b in bowl) == [8.0, 8.2],
              str([str(b.overs) for b in bowl]))
        check("and wides come with them", any(b.wides == 1 for b in bowl))
        fld = (await session.execute(select(ManualFieldingStat))).scalars().all()
        check("keeper catches and stumpings are kept apart",
              any(f.catches_wk == 2 and f.stumpings == 1 for f in fld),
              str([(f.catches, f.catches_wk, f.stumpings) for f in fld]))

    print("\n-- AND IT REACHES THE DONUT, which is the whole point of storing it --")
    async with Session() as session:
        rows = (await session.execute(text("""
            SELECT CASE
                WHEN bi.not_out THEN 'not out'
                WHEN bi.dismissal_type IS NULL THEN 'unknown'
                WHEN bi.dismissal_type = 'b' OR bi.dismissal_type LIKE 'b %' THEN 'bowled'
                WHEN (bi.dismissal_type = 'c' OR bi.dismissal_type LIKE 'c %')
                     AND bi.caught_behind IS TRUE THEN 'caught behind'
                WHEN bi.dismissal_type = 'c' OR bi.dismissal_type LIKE 'c %' THEN 'caught'
                WHEN bi.dismissal_type = 'lbw' OR bi.dismissal_type LIKE 'lbw %' THEN 'lbw'
                WHEN bi.dismissal_type = 'st' OR bi.dismissal_type LIKE 'st %' THEN 'stumped'
                WHEN bi.dismissal_type LIKE 'run out%' THEN 'run out'
                ELSE bi.dismissal_type END AS kind,
                COUNT(*) AS n
            FROM v_effective_batting_innings bi
            WHERE bi.runs IS NOT NULL AND bi.did_not_bat IS NOT TRUE
            GROUP BY 1
        """))).mappings().all()
        kinds = {r["kind"]: r["n"] for r in rows}
        # The SHIPPED CASE, run over the SHIPPED view — this is what the
        # profile's How I Get Out donut actually asks.
        check("the view serves the flag through from the manual table rather "
              "than the hardcoded NULL it used to",
              kinds.get("caught behind") == 1, str(kinds))
        check("and a plain catch is still just a catch, not swept in with it",
              kinds.get("caught") == 1, str(kinds))
        check("the run out, the LBW and the bowled all classify too — none of "
              "them falls through to a slice named after itself",
              kinds.get("run out") == 1 and kinds.get("lbw") == 1
              and kinds.get("bowled") == 1, str(kinds))

    print("\n-- THE UNDO TAKES BACK WHAT IT CREATED, AND ONLY THAT --")
    async with Session() as session:
        u = await user(session)
        c = await club(session)
        logs = await list_audit(limit=10, current_user=u, club=c, db=session)
        entry = logs[0]
        after = entry.get("after_json") or entry.get("after") or {}
        check("the audit entry records the seasons it created",
              len(after.get("created_season_ids") or []) == 1, str(after.keys()))
        check("the grades", len(after.get("created_grade_ids") or []) == 1)
        check("and the players — without which an undo could not find them",
              len(after.get("created_player_ids") or []) == 2)

        res = await undo_edit(log_id=entry["id"], current_user=u, club=c, db=session)
        # Read through .get throughout: a CONTROL RUN with the cleanup removed
        # must REPORT every one of these, not die on the first missing key and
        # say nothing about the rest.
        rm = res.get("removed") or {}
        check("the undo reports what it removed", bool(rm), str(res))
        check("both created players are gone", rm.get("players") == 2, str(res))
        check("the created grade with them", rm.get("grades") == 1, str(res))
        check("and the created season", rm.get("seasons") == 1, str(res))

    async with Session() as session:
        left = (await session.execute(
            select(Player).where(Player.organisation_id == ORG))).scalars().all()
        check("the club is back to the players it started with", len(left) == 5,
              str([p.name for p in left]))
        check("the player it already held is untouched",
              any(p.id == P_HELD for p in left))
        seasons = (await session.execute(
            select(Season).where(Season.organisation_id == ORG))).scalars().all()
        check("its own season survives the undo", [s.name for s in seasons] == ["Summer 2010/11"],
              str([s.name for s in seasons]))
        grades = (await session.execute(
            select(Grade).join(Season, Season.id == Grade.season_id)
            .where(Season.organisation_id == ORG))).scalars().all()
        check("and its own grade", [g.name for g in grades] == ["1st Grade"],
              str([g.name for g in grades]))
        check("every game is gone",
              len((await session.execute(select(ManualGame))).scalars().all()) == 0)

    print("\n-- AN UNDO NEVER TAKES DOWN WHAT ARRIVED SOME OTHER WAY --")
    async with Session() as session:
        await reset(session)
        await seed(session)
    async with Session() as session:
        c, u = await club(session), await user(session)
        rows = [game_row(game_key="G1", played_at="1993-01-09", season_name="1993/94",
                         grade_name="Grade 3", opposition="Rockingham",
                         player_name="Newman, Ned", innings_number="1",
                         batting_runs="20", did_not_bat="false")]
        req = GameResolveRequest(rows=rows, player_overrides={"Newman, Ned": "__new__"})
        out = await commit_manual_games(req=req, current_user=u, club=c, db=session)
        check("a one-game import lands", out["games_created"] == 1, str(out))
        new_pid = (await session.execute(
            select(Player.id).where(Player.organisation_id == ORG,
                                    Player.name == "Newman, Ned"))).scalar_one()

    async with Session() as session:
        # the club syncs, and this person turns out to be a real registered
        # player — an undo must not now delete them
        p = await session.get(Player, new_pid)
        p.grassroots_id = str(uuid.uuid4())
        await session.commit()

    async with Session() as session:
        c, u = await club(session), await user(session)
        logs = await list_audit(limit=10, current_user=u, club=c, db=session)
        entry = logs[0]
        res = await undo_edit(log_id=entry["id"], current_user=u, club=c, db=session)
        rm = res.get("removed") or {}
        check("the game is still removed", res.get("undone") is True, str(res))
        check("but the player is KEPT, because a sync has since claimed them",
              rm.get("players") == 0 and rm.get("players_kept") == 1,
              str(res.get("removed")))
    async with Session() as session:
        check("and they are genuinely still there",
              (await session.get(Player, new_pid)) is not None)
        check("the season it created goes, since nothing else needs it",
              (await session.execute(
                  select(Season).where(Season.organisation_id == ORG,
                                       Season.name == "1993/94"))).scalar_one_or_none() is None)

    print("\n-- REFUSALS AND SCOPE --")
    async with Session() as session:
        await reset(session)
        await seed(session)
    async with Session() as session:
        c, u = await club(session), await user(session)
        # a season id belonging to somebody else
        stranger = uuid.uuid4()
        session.add(Season(id=stranger, organisation_id=OTHER, name="Theirs", year=2001))
        await session.commit()
        rows = [game_row(game_key="G1", season_name="Theirs", player_name="Held, Harry",
                         batting_runs="1", did_not_bat="false")]
        try:
            await commit_manual_games(
                req=GameResolveRequest(rows=rows,
                                       season_overrides={"Theirs": str(stranger)}),
                current_user=u, club=c, db=session)
            check("another club's season cannot be imported into", False, "it committed")
        except Exception as e:
            check("another club's season cannot be imported into",
                  "does not belong" in str(e), str(e)[:120])
        await session.rollback()

    async with Session() as session:
        c, u = await club(session), await user(session)
        rows = [game_row(game_key="G1", season_name="Theirs2", player_name="Somebody, New",
                         batting_runs="1", did_not_bat="false")]
        try:
            await commit_manual_games(
                req=GameResolveRequest(rows=rows,
                                       player_overrides={"Somebody, New": str(P_OTHER)}),
                current_user=u, club=c, db=session)
            check("another club's player cannot be picked", False, "it committed")
        except Exception as e:
            check("another club's player cannot be picked",
                  "does not belong" in str(e), str(e)[:120])
        await session.rollback()

    async with Session() as session:
        c, u = await club(session), await user(session)
        res = await resolve_manual_games(
            req=GameResolveRequest(rows=[game_row(
                game_key="G1", season_name="1994/95", player_name="Twin, Sam",
                batting_runs="1", did_not_bat="false")]),
            current_user=u, club=c, db=session)
        twin = by_label(res["players"], "raw_name", "Twin, Sam")
        check("a name two people share is reported as ambiguous, never guessed",
              (twin or {}).get("status") == "ambiguous" and not (twin or {}).get("player_id"),
              str(twin))
        check("and the review says to merge them first",
              any("merge" in w for w in res["warnings"]), str(res["warnings"]))

    print("\n-- SKIPPING A NAME LEAVES THEM OUT, IT DOES NOT DROP THE MATCH --")
    async with Session() as session:
        c, u = await club(session), await user(session)
        rows = [
            game_row(game_key="G9", played_at="1995-02-04", season_name="1995/96",
                     grade_name="Grade 1", player_name="Held, Harry",
                     batting_runs="30", did_not_bat="false"),
            game_row(game_key="G9", played_at="1995-02-04", season_name="1995/96",
                     grade_name="Grade 1", player_name="Nobody, Nigel",
                     batting_runs="7", did_not_bat="false"),
        ]
        out = await commit_manual_games(
            req=GameResolveRequest(rows=rows,
                                   player_overrides={"Nobody, Nigel": "__skip__"}),
            current_user=u, club=c, db=session)
        check("the match still imports", out["games_created"] == 1, str(out))
        check("with no error raised for the skipped name", out["errors"] == 0,
              str(out.get("errors_detail")))
        check("nobody was created for them", out["players_created"] == 0, str(out))
    async with Session() as session:
        bat = (await session.execute(select(ManualBattingInnings))).scalars().all()
        check("and the skipped person has no innings on the card", len(bat) == 1,
              str(len(bat)))

    print("\n-- A GRADE THE ADMIN SAYS IS NO GRADE AT ALL --")
    async with Session() as session:
        await reset(session)
        await seed(session)
    async with Session() as session:
        c, u = await club(session), await user(session)
        rows = [game_row(game_key="G1", played_at="1996-01-06", season_name="1996/97",
                         grade_name="Social", player_name="Held, Harry",
                         batting_runs="11", did_not_bat="false")]
        out = await commit_manual_games(
            req=GameResolveRequest(rows=rows, grade_overrides={"Social": "__none__"}),
            current_user=u, club=c, db=session)
        check("the match imports ungraded", out["games_created"] == 1, str(out))
        check("and no grade was invented", out["grades_created"] == 0, str(out))
    async with Session() as session:
        g = (await session.execute(select(ManualGame))).scalars().first()
        check("the game genuinely carries no grade", g.grade_id is None)

    print("\n-- HEADERS, AND THE SHEET THAT IS NOT ONE --")
    async with Session() as session:
        c, u = await club(session), await user(session)
        odd = csv_text([{"Game Key": "G1", "Season Name": "1997/98",
                         "Player Name": "Held, Harry", "Batting Runs": "5"}],
                       headers=["Game Key", "Season Name", "Player Name",
                                "Batting Runs", "Notes"])
        prev = await preview(file=FakeUpload(odd), current_user=u, club=c, db=session)
        check("a header reading 'Batting Runs' lands on batting_runs",
              prev["rows"][0].get("batting_runs") == "5", str(prev["rows"][0]))
        check("and a column nobody asked for is reported, not silently dropped",
              prev["unknown_columns"] == ["Notes"], str(prev["unknown_columns"]))
        try:
            await preview(
                file=FakeUpload(csv_text([{"player_name": "x"}],
                                         headers=["player_name"])),
                current_user=u, club=c, db=session)
            check("a sheet with no game_key column is refused", False, "it was accepted")
        except Exception as e:
            check("a sheet with no game_key column is refused",
                  "missing required column" in str(e).lower(), str(e)[:120])

    print("\n-- A MATCH NOBODY WAS NAMED FOR IS STILL A MATCH --")
    # Shoalwater Bay's own records carry 17 of these: a forfeit, a washout or a
    # no-play draw where the club recorded the result and never a single name.
    # Twelve name nobody at all, so the sheet's only way to say it is a row
    # with the match filled in and the player column empty. Nothing else in
    # this suite covers a player-less row, and a tidy-up of the blank-name skip
    # in `_write_games` would silently drop those twelve matches.
    async with Session() as session:
        await reset(session)
        await seed(session)
    async with Session() as session:
        c, u = await club(session), await user(session)
        rows = [
            game_row(game_key="FF1", played_at="2007-01-20", opposition="Waroona",
                     venue="Singleton", season_name="1996/97", grade_name="1st Grade",
                     result="WIN", winning_team="Shoalwater Bay", player_name=""),
            game_row(game_key="AB1", played_at="2007-02-11", opposition="Halls Head",
                     season_name="1996/97", grade_name="1st Grade", player_name=""),
        ]
        # Guarded: with the blank-name skip gone the commit refuses outright,
        # and a control run has to REPORT that rather than die on it.
        try:
            out = await commit_manual_games(req=GameResolveRequest(rows=rows),
                                            current_user=u, club=c, db=session)
        except Exception as e:
            out = {"games_created": 0, "errors": 1, "players_created": 0, "raised": str(e)[:160]}
        check("both matches import with nobody on the card",
              out["games_created"] == 2 and out["errors"] == 0, str(out))
        check("and no player was invented to carry them",
              out["players_created"] == 0, str(out))
    async with Session() as session:
        games = (await session.execute(select(ManualGame))).scalars().all()
        ff = [g for g in games if g.opposition == "Waroona"]
        check("the match itself is there, with its own date and opponent",
              len(ff) == 1 and str(ff[0].played_at) == "2007-01-20", str(games))
        ff = ff or [None]
        check("carrying the result the club recorded",
              bool(ff[0]) and ff[0].result == "WIN"
              and ff[0].winning_team == "Shoalwater Bay",
              str(ff[0].result if ff[0] else None))
        check("and the venue too", bool(ff[0]) and ff[0].venue == "Singleton")
        ab = [g for g in games if g.opposition == "Halls Head"]
        check("an abandoned match carries NO result rather than a made-up one",
              len(ab) == 1 and ab[0].result is None,
              str(ab[0].result if ab else "no game at all"))
        check("neither game has a scorecard under it",
              len((await session.execute(
                  select(ManualBattingInnings))).scalars().all()) == 0)
        check("nor a bowling spell",
              len((await session.execute(
                  select(ManualBowlingSpell))).scalars().all()) == 0)

    print("\n-- A NAMED SIDE WITH NO FIGURES COUNTS A GAME, NOT AN INNINGS --")
    # The other five name an eleven and record nothing else. They should read
    # as a match each of those players turned up to, and must not add a batting
    # innings — an average is runs over dismissals, and a did-not-bat row that
    # slipped into the denominator would quietly deflate eleven careers.
    async with Session() as session:
        await reset(session)
        await seed(session)
    async with Session() as session:
        c, u = await club(session), await user(session)
        rows = [game_row(game_key="TS1", played_at="2000-03-11", opposition="Pinjarra",
                         season_name="1996/97", grade_name="1st Grade", result="WIN",
                         player_name="Held, Harry", innings_number="1",
                         did_not_bat="true")]
        try:
            out = await commit_manual_games(req=GameResolveRequest(rows=rows),
                                            current_user=u, club=c, db=session)
        except Exception as e:
            out = {"games_created": 0, "errors": 1, "raised": str(e)[:160]}
        check("the match imports", out["games_created"] == 1 and out["errors"] == 0, str(out))
    async with Session() as session:
        rows = (await session.execute(select(ManualBattingInnings))).scalars().all()
        check("the named player is on the card", len(rows) == 1, str(len(rows)))
        check("marked as not having batted", bool(rows) and rows[0].did_not_bat is True,
              str(rows[0].did_not_bat if rows else "no row at all"))
        real = (await session.execute(text(
            "SELECT COUNT(*) FROM v_effective_batting_innings "
            "WHERE did_not_bat IS NOT TRUE"))).scalar()
        check("and it is NOT counted as an innings anywhere downstream",
              real == 0, f"{real} innings")

    print("\n-- THE STRICT ENDPOINT IS UNCHANGED --")
    async with Session() as session:
        await reset(session)
        await seed(session)
    async with Session() as session:
        c, u = await club(session), await user(session)
        out = await import_manual_games(
            file=FakeUpload(csv_text(SHEET)), current_user=u, club=c, db=session)
        check("it still refuses a season the club does not hold",
              out["games_created"] == 1, str(out))
        check("naming the one it could not find",
              any("Season not found" in e["error"] for e in out["errors_detail"]),
              str(out["errors_detail"])[:200])
    async with Session() as session:
        check("and creates nothing on the way",
              len((await session.execute(
                  select(Season).where(Season.organisation_id == ORG))).scalars().all()) == 1)

    # ── the staged sheet ────────────────────────────────────────────────
    #
    # A club's recovered history is 97 seasons and 184,661 rows, and the
    # binding limit was never the upload: the browser held the parsed rows and
    # posted every one of them back on BOTH later steps, with `resolve` firing
    # again on every override change. Those rows as a JSON body are ~4x the
    # CSV, because all 33 column names repeat on every row.
    print("\n-- THE SHEET IS STAGED SERVER-SIDE, NOT CARRIED BY THE BROWSER --")
    if not HAVE_STAGING:  # pragma: no cover - control run only
        check("the import staging service is available", False, "; ".join(MISSING))
    else:
        # Migration 302 and the lifespan mirror run the SAME list, and the
        # lifespan re-runs it on every boot — so every statement has to be
        # idempotent over a populated table.
        async with Session() as session:
            c, u = await club(session), await user(session)
            await game_import_staging.store(
                session, org_id=ORG, user_id=USER, rows=[{"game_key": "x"}],
                filename="pre-existing.csv", unknown_columns=[])
            await session.commit()
        async with engine.begin() as conn:
            for _ in range(3):
                for _stmt in STAGING_DDL:
                    await conn.execute(text(_stmt))
        async with Session() as session:
            kept = (await session.execute(text(
                "SELECT COUNT(*) FROM manual_game_import_staging"))).scalar()
            check("the DDL applies three times over a populated table", kept == 1, str(kept))
            await session.execute(text("TRUNCATE manual_game_import_staging"))
            await session.commit()

        # An archived or deleted club takes its half-finished imports with it,
        # rather than leaving a whole history staged against nothing.
        async with Session() as session:
            await game_import_staging.store(
                session, org_id=OTHER, user_id=USER, rows=[{"game_key": "x"}],
                filename="other.csv", unknown_columns=[])
            await session.commit()
            await session.execute(text("DELETE FROM organisations WHERE id = :o"), {"o": OTHER})
            await session.commit()
            left = (await session.execute(text(
                "SELECT COUNT(*) FROM manual_game_import_staging"))).scalar()
            check("a deleted club's staged rows go with it", left == 0, str(left))
        async with Session() as session:
            await reset(session)
            await seed(session)

        async with Session() as session:
            await reset(session)
            await seed(session)
        async with Session() as session:
            c, u = await club(session), await user(session)
            prev = await preview(
                file=FakeUpload(csv_text(SHEET)), current_user=u, club=c, db=session)

            token = prev.get("token")
            check("the preview hands back a token", bool(token), str(prev.get("token")))
            check("and still reports the row count beside it",
                  prev.get("row_count") == len(SHEET), str(prev.get("row_count")))

            staged = await game_import_staging.load(
                session, token=token, org_id=ORG, user_id=USER) if token else None
            check("the whole sheet is staged, every row of it",
                  bool(staged) and len(staged["rows"]) == len(SHEET),
                  str(staged and len(staged["rows"])))
            check("stored in the shape _resolve_games reads, so nothing re-parses it",
                  bool(staged) and staged["rows"][0].get("game_key") == "1992-001",
                  str(staged and staged["rows"][0])[:120])

        # THE CHECK THIS WHOLE CHANGE EXISTS FOR. Resolve fires again on every
        # override change; a suite that only asserted "the import worked" would
        # pass with the rows still going up the wire each time.
        async with Session() as session:
            c, u = await club(session), await user(session)
            first = await resolve_manual_games(
                req=GameResolveRequest(filename="scorecards.csv", token=token),
                current_user=u, club=c, db=session)
            check("a token with NO rows resolves the whole sheet",
                  first["games"] == 2 and first["rows"] == len(SHEET),
                  f"{first['games']} games, {first['rows']} rows")

            second = await resolve_manual_games(
                req=GameResolveRequest(filename="scorecards.csv", token=token,
                                       player_overrides={"Guest, Rob": "__new__"}),
                current_user=u, club=c, db=session)
            check("and again on the next override change, still carrying no rows",
                  second["games"] == 2 and second["rows"] == len(SHEET),
                  f"{second['games']} games, {second['rows']} rows")
            # `sheet` is summed from the rows themselves, so it is only there
            # when the staged sheet was really read. The status alone is not
            # enough: an override is applied to the match map whether or not
            # any row was found, so it reads "new" against an EMPTY sheet too.
            rob = by_label(second["players"], "raw_name", "Guest, Rob") or {}
            check("the override landed, on a sheet that was really read",
                  rob.get("status") == "new" and (rob.get("sheet") or {}).get("games") == 2,
                  str(rob)[:160])

        print("\n-- A TOKEN IS SCOPED, AND LAPSES --")
        async with Session() as session:
            other_org = await session.get(Organisation, OTHER)
            check("another club's token reads as one that never existed",
                  await game_import_staging.load(
                      session, token=token, org_id=OTHER, user_id=USER) is None)
            check("and so does another user's",
                  await game_import_staging.load(
                      session, token=token, org_id=ORG, user_id=uuid.uuid4()) is None)
            check("as does a token nobody ever minted",
                  await game_import_staging.load(
                      session, token="not-a-real-token", org_id=ORG, user_id=USER) is None)

            # A stale wizard gets a sentence telling it to upload again, never a
            # silently empty import.
            u = await user(session)
            detail = ""
            try:
                await resolve_manual_games(
                    req=GameResolveRequest(token=token),
                    current_user=u, club=other_org, db=session)
                check("resolving another club's token is refused", False, "it was accepted")
            except HTTPException as e:
                detail = str(e.detail or "")
                check("resolving another club's token is refused", e.status_code == 410,
                      str(e.status_code))
            # Refused with something a person can act on. Returning an empty
            # sheet would read as "this archive is empty" and import nothing.
            check("and says to upload the file again rather than reading as an empty sheet",
                  "upload the file again" in detail.lower(), detail[:120])

        async with Session() as session:
            await session.execute(text(
                "UPDATE manual_game_import_staging SET expires_at = NOW() - INTERVAL '1 hour'"))
            await session.commit()
            check("an expired token reads as absent BEFORE any sweep runs — the "
                  "sweep is a tidy-up, never the thing that enforces the deadline",
                  await game_import_staging.load(
                      session, token=token, org_id=ORG, user_id=USER) is None)

            c, u = await club(session), await user(session)
            swept = await game_import_staging.sweep_expired(session)
            await session.commit()
            check("and the sweep then drops it", swept == 1, str(swept))
            left = (await session.execute(text(
                "SELECT COUNT(*) FROM manual_game_import_staging"))).scalar()
            check("leaving nothing behind", left == 0, str(left))

        print("\n-- A STAGED SHEET COMMITS, AND ITS TOKEN IS SPENT --")
        async with Session() as session:
            await reset(session)
            await seed(session)
        async with Session() as session:
            c, u = await club(session), await user(session)
            prev = await preview(
                file=FakeUpload(csv_text(SHEET)), current_user=u, club=c, db=session)
            tok = prev["token"]
            overrides = {n: "__new__" for n in
                         ("Guest, Rob", "Appleby, Rick", "Barlow, Craig R")}
            # Reported rather than raised: a build that ignores the token
            # refuses this outright, and a control run must not die here and
            # say nothing about the sections below.
            out, refused = {}, ""
            try:
                out = await commit_manual_games(
                    req=GameResolveRequest(filename="scorecards.csv", token=tok,
                                           player_overrides=overrides),
                    current_user=u, club=c, db=session)
            except HTTPException as e:
                refused = f"{e.status_code}: {e.detail}"
                await session.rollback()
            check("a sheet named only by its token imports every match",
                  out.get("games_created") == 2, refused or str(out))
            check("creating the season it named",
                  out.get("seasons_created") == 1, refused or str(out))

        async with Session() as session:
            check("and the token is spent — the same archive cannot land twice",
                  await game_import_staging.load(
                      session, token=tok, org_id=ORG, user_id=USER) is None)
            u = await user(session)
            c = await club(session)
            try:
                await commit_manual_games(
                    req=GameResolveRequest(token=tok), current_user=u, club=c, db=session)
                check("pressing import again is refused", False, "it was accepted")
            except HTTPException as e:
                check("pressing import again is refused", e.status_code == 410,
                      f"{e.status_code}: {e.detail}")
                await session.rollback()
            games = (await session.execute(text(
                "SELECT COUNT(*) FROM manual_games"))).scalar()
            check("so the club holds its two matches, not four", games == 2, str(games))
            await session.rollback()

        print("\n-- A CALLER STILL POSTING ROWS IS UNAFFECTED --")
        # The rest of this suite drives the rows path throughout, so it passing
        # is the real proof. These two pin the two shapes against each other.
        async with Session() as session:
            await reset(session)
            await seed(session)
        async with Session() as session:
            c, u = await club(session), await user(session)
            prev = await preview(
                file=FakeUpload(csv_text(SHEET)), current_user=u, club=c, db=session)
            by_rows = await resolve_manual_games(
                req=GameResolveRequest(rows=prev["rows"]), current_user=u, club=c, db=session)
            by_token = await resolve_manual_games(
                req=GameResolveRequest(token=prev["token"]), current_user=u, club=c, db=session)
            check("the two shapes resolve to byte-for-byte the same review",
                  by_rows == by_token,
                  f"rows={by_rows.get('games')} token={by_token.get('games')}")
            check("a request carrying NEITHER resolves an empty sheet rather than raising",
                  (await resolve_manual_games(
                      req=GameResolveRequest(), current_user=u, club=c,
                      db=session))["games"] == 0)

        print("\n-- A MATCH ALREADY IN BETTERCRICKET: DISCARD, OR OVERWRITE --")
        # The reported ask: on the review, choose whether a sheet match that is
        # already in BetterCricket is discarded (never overwrite — the safe
        # default) or takes over the existing one. In overwrite mode a MANUAL
        # duplicate is replaced in place, and a SYNCED Cricket Australia match is
        # SUPERSEDED — the imported copy becomes the record for it, the synced
        # game steps aside on read, and the pairing is locked so a future sync
        # cannot flip the club's correction back. The counts (created,
        # overwritten, superseded, ignored) are reported after the run.
        DUP_SHEET = [
            # genuinely new — no existing game on this date
            game_row(game_key="NEW", played_at="2010-11-13", opposition="Bayswater",
                     season_name="Summer 2010/11", grade_name="1st Grade",
                     player_name="Held, Harry", innings_number="1",
                     batting_runs="45", did_not_bat="false"),
            # same date + opponent as an existing MANUAL game — its 99 makes an
            # overwrite observable against the existing 10
            game_row(game_key="DUP_MANUAL", played_at="2010-11-20", opposition="Rovers",
                     season_name="Summer 2010/11", grade_name="1st Grade",
                     player_name="Held, Harry", innings_number="1",
                     batting_runs="99", did_not_bat="false"),
            # same date + opponent as an existing SYNCED game
            game_row(game_key="DUP_SYNCED", played_at="2010-12-04", opposition="Hawks",
                     season_name="Summer 2010/11", grade_name="1st Grade",
                     player_name="Held, Harry", innings_number="1",
                     batting_runs="20", did_not_bat="false"),
        ]

        async def seed_existing(session):
            """One hand-entered manual match (vs Rovers) and one synced CA game
            (vs Hawks), both on the club's held season/grade."""
            m = ManualGame(id=uuid.uuid4(), organisation_id=ORG, season_id=S_HELD,
                           grade_id=G_HELD, played_at=date(2010, 11, 20),
                           opposition="Rovers")
            session.add(m)
            await session.flush()
            session.add(ManualBattingInnings(
                manual_game_id=m.id, player_id=P_HELD, innings_number=1, runs=10))
            session.add(Game(id=uuid.uuid4(), grade_id=G_HELD,
                             played_at=date(2010, 12, 4), opp_club_name="Hawks"))
            await session.commit()
            return m.id

        check("the request defaults to never overwriting",
              getattr(GameResolveRequest(), "duplicate_mode", None) == "skip",
              str(getattr(GameResolveRequest(), "duplicate_mode", None)))

        # ---- SKIP (never overwrite): duplicates are discarded ----
        async with Session() as session:
            await reset(session); await seed(session)
            manual_id = await seed_existing(session)
            c = await club(session); u = await user(session)
            prev = await preview(file=FakeUpload(csv_text(DUP_SHEET)),
                                 current_user=u, club=c, db=session)
            res = await resolve_manual_games(
                req=GameResolveRequest(token=prev["token"]),
                current_user=u, club=c, db=session)
            dups = res.get("duplicates") or {}
            check("the review counts the matches already in BetterCricket",
                  dups.get("total") == 2, str(dups))
            check("and splits them into the manual one and the synced one",
                  dups.get("manual") == 1 and dups.get("synced") == 1, str(dups))

            out = await commit_manual_games(
                req=GameResolveRequest(token=prev["token"], duplicate_mode="skip"),
                current_user=u, club=c, db=session)
            check("skip imports only the genuinely new match",
                  out.get("games_created") == 1, str(out))
            check("skip overwrites nothing",
                  out.get("games_overwritten") == 0, str(out))
            check("skip reports both duplicates as ignored",
                  out.get("games_ignored") == 2, str(out))
            check("and names the synced one among them",
                  out.get("games_ignored_synced") == 1, str(out))

        async with Session() as session:
            # the hand-entered match is untouched — still its own 10, not the 99
            runs = (await session.execute(text(
                "SELECT runs FROM manual_batting_innings "
                "WHERE manual_game_id = :g"), {"g": str(manual_id)})).scalar()
            check("the existing manual match is left exactly as it was",
                  runs == 10, str(runs))
            n_rovers = (await session.execute(text(
                "SELECT count(*) FROM manual_games "
                "WHERE organisation_id = :o AND opposition = 'Rovers'"),
                {"o": str(ORG)})).scalar()
            check("no second Rovers match was created beside it",
                  n_rovers == 1, str(n_rovers))
            n_manual = (await session.execute(text(
                "SELECT count(*) FROM manual_games WHERE organisation_id = :o"),
                {"o": str(ORG)})).scalar()
            check("exactly one new manual game landed (the Bayswater one)",
                  n_manual == 2, str(n_manual))  # Rovers (existing) + Bayswater (new)

        # ---- OVERWRITE: the manual dup is replaced, the synced dup is superseded ----
        async with Session() as session:
            await reset(session); await seed(session)
            manual_id = await seed_existing(session)
            c = await club(session); u = await user(session)
            prev = await preview(file=FakeUpload(csv_text(DUP_SHEET)),
                                 current_user=u, club=c, db=session)
            out = await commit_manual_games(
                req=GameResolveRequest(token=prev["token"], duplicate_mode="overwrite"),
                current_user=u, club=c, db=session)
            check("overwrite reports the manual match it replaced",
                  out.get("games_overwritten") == 1, str(out))
            check("overwrite still brings in the genuinely new match",
                  out.get("games_created") == 1, str(out))
            check("overwrite supersedes the synced match rather than ignoring it",
                  out.get("games_superseded") == 1
                  and out.get("games_ignored") == 0
                  and out.get("games_ignored_synced") == 0, str(out))
            check("and reports the season it has re-sourced from the import",
                  out.get("seasons_import_sourced") == 1, str(out))

        async with Session() as session:
            gone = await session.get(ManualGame, manual_id)
            check("the overwritten manual game's original row is gone",
                  gone is None)
            rovers = (await session.execute(text(
                "SELECT count(*), coalesce(max(bi.runs), -1) "
                "FROM manual_games mg "
                "LEFT JOIN manual_batting_innings bi ON bi.manual_game_id = mg.id "
                "WHERE mg.organisation_id = :o AND mg.opposition = 'Rovers'"),
                {"o": str(ORG)})).one()
            check("one Rovers match remains, carrying the sheet's figure",
                  rovers[0] == 1 and rovers[1] == 99, str(tuple(rovers)))
            # The synced Hawks game now has a manual stand-in that IS the record
            # for it: paired, preferred, and locked against the matcher.
            hawks = (await session.execute(text(
                "SELECT superseded_by_game_id IS NOT NULL AS paired, "
                "pair_prefers_import AS prefer, pairing_locked AS locked "
                "FROM manual_games "
                "WHERE organisation_id = :o AND opposition = 'Hawks'"),
                {"o": str(ORG)})).one_or_none()
            check("the synced Hawks match now has an imported stand-in",
                  hawks is not None, str(hawks))
            check("the stand-in is paired to the synced game, preferred and locked",
                  bool(hawks) and hawks[0] and hawks[1] and hawks[2], str(tuple(hawks) if hawks else None))
            synced_still = (await session.execute(text(
                "SELECT count(*) FROM games g JOIN grades gr ON gr.id = g.grade_id "
                "WHERE gr.season_id = :s AND g.opp_club_name = 'Hawks'"),
                {"s": str(S_HELD)})).scalar()
            check("and the synced game itself is untouched, never deleted",
                  synced_still == 1, str(synced_still))
            flagged = (await session.execute(text(
                "SELECT import_authoritative FROM seasons WHERE id = :s"),
                {"s": str(S_HELD)})).scalar()
            check("the re-sourced season is marked import-authoritative",
                  flagged is True, str(flagged))

        # undo the overwrite import -> the replacement and the stand-in go, the
        # original manual match comes back, and the season flag reverts
        async with Session() as session:
            c = await club(session); u = await user(session)
            log_id = (await session.execute(text(
                "SELECT id FROM manual_edit_logs WHERE organisation_id = :o "
                "AND action = 'import' ORDER BY id DESC LIMIT 1"),
                {"o": str(ORG)})).scalar()
            await undo_edit(log_id=log_id, current_user=u, club=c, db=session)

        async with Session() as session:
            restored = await session.get(ManualGame, manual_id)
            check("undo puts the overwritten manual game back, original id and all",
                  restored is not None and restored.opposition == "Rovers", str(restored))
            runs = (await session.execute(text(
                "SELECT runs FROM manual_batting_innings WHERE manual_game_id = :g"),
                {"g": str(manual_id)})).scalar()
            check("with its own hand-entered figure, not the sheet's",
                  runs == 10, str(runs))
            n_manual = (await session.execute(text(
                "SELECT count(*) FROM manual_games WHERE organisation_id = :o"),
                {"o": str(ORG)})).scalar()
            check("the import's new match and its two stand-ins are all gone",
                  n_manual == 1, str(n_manual))
            reverted = (await session.execute(text(
                "SELECT import_authoritative FROM seasons WHERE id = :s"),
                {"s": str(S_HELD)})).scalar()
            check("and the season is no longer import-authoritative",
                  reverted is False, str(reverted))

        # ---- a sheet that is ENTIRELY duplicates imports nothing, cleanly ----
        async with Session() as session:
            await reset(session); await seed(session)
            await seed_existing(session)
            c = await club(session); u = await user(session)
            only_dups = [r for r in DUP_SHEET if r["game_key"] != "NEW"]
            prev = await preview(file=FakeUpload(csv_text(only_dups)),
                                 current_user=u, club=c, db=session)
            out = await commit_manual_games(
                req=GameResolveRequest(token=prev["token"], duplicate_mode="skip"),
                current_user=u, club=c, db=session)
            check("an all-duplicate sheet is a clean no-op, not the every-row-failed error",
                  out.get("games_created") == 0 and out.get("games_ignored") == 2, str(out))

        print("\n-- THE SEASON'S TOTALS COUNT THE IMPORT, NOT PLAYHQ'S SUMMARY --")
        # Shoalwater Bay's real problem: PlayHQ is wrong for a whole season, so
        # its per-season summary (player_season_stats) is wrong too — and that
        # summary, not the scorecards, is what the career/season totals read.
        # Per-match superseding fixes what a scorecard SHOWS; it cannot subtract
        # one match from a season aggregate that has no per-match granularity.
        # So a re-sourced season steps CA's summary aside and counts the import's
        # own matches instead. The file holds the whole season, which is what
        # makes that correct.
        HAWKS_ONLY = [
            game_row(game_key="H", played_at="2010-12-04", opposition="Hawks",
                     season_name="Summer 2010/11", grade_name="1st Grade",
                     player_name="Held, Harry", innings_number="1",
                     batting_runs="20", did_not_bat="false"),
        ]

        async def seed_ca_summary_and_synced(session):
            """CA's WRONG season summary for Harry (5 matches, 200 runs) plus
            the one synced game the file will take over. No manual games, so the
            season's only aggregate row is CA's own."""
            session.add(PlayerSeasonStats(
                player_id=P_HELD, season_id=S_HELD, matches=5, runs=200))
            session.add(Game(id=uuid.uuid4(), grade_id=G_HELD,
                             played_at=date(2010, 12, 4), opp_club_name="Hawks"))
            await session.commit()

        async def season_totals(session):
            return (await session.execute(text(
                "SELECT COALESCE(SUM(matches), 0), COALESCE(SUM(runs), 0) "
                "FROM v_effective_player_season_stats "
                "WHERE player_id = :p AND season_id = :s"),
                {"p": str(P_HELD), "s": str(S_HELD)})).one()

        # WITHOUT re-sourcing (skip mode discards the dup): the season reads
        # CA's own summary, which is the state the club is complaining about.
        async with Session() as session:
            await reset(session); await seed(session)
            await seed_ca_summary_and_synced(session)
            c = await club(session); u = await user(session)
            prev = await preview(file=FakeUpload(csv_text(HAWKS_ONLY)),
                                 current_user=u, club=c, db=session)
            await commit_manual_games(
                req=GameResolveRequest(token=prev["token"], duplicate_mode="skip"),
                current_user=u, club=c, db=session)
        async with Session() as session:
            m, r = await season_totals(session)
            check("skip leaves CA's season summary in place (the wrong 5/200)",
                  m == 5 and r == 200, f"{m}/{r}")

        # WITH overwrite: the season is re-sourced, CA's summary steps aside, and
        # the totals count the import's own match (1 match, 20 runs).
        async with Session() as session:
            await reset(session); await seed(session)
            await seed_ca_summary_and_synced(session)
            c = await club(session); u = await user(session)
            prev = await preview(file=FakeUpload(csv_text(HAWKS_ONLY)),
                                 current_user=u, club=c, db=session)
            await commit_manual_games(
                req=GameResolveRequest(token=prev["token"], duplicate_mode="overwrite"),
                current_user=u, club=c, db=session)
        async with Session() as session:
            m, r = await season_totals(session)
            check("overwrite re-sources the season: the totals are the import's 1/20",
                  m == 1 and r == 20, f"{m}/{r}")

        print("\n-- A FUTURE SYNC CANNOT FLIP THE CLUB'S CORRECTION BACK --")
        # The automatic matcher (match_pairing.reconcile_org) re-derives every
        # pairing on every sync. A locked overwrite is off the table: the synced
        # game it took over cannot be handed to a CricketStatz import, and the
        # locked stand-in is never re-derived. So a later sync leaves the club's
        # own correction standing.
        async with Session() as session:
            await reset(session); await seed(session)
            await seed_ca_summary_and_synced(session)
            c = await club(session); u = await user(session)
            prev = await preview(file=FakeUpload(csv_text(HAWKS_ONLY)),
                                 current_user=u, club=c, db=session)
            await commit_manual_games(
                req=GameResolveRequest(token=prev["token"], duplicate_mode="overwrite"),
                current_user=u, club=c, db=session)
            # The synced Hawks game's id, and a COMPETING CricketStatz import of
            # the same fixture (unlocked) — exactly what a later sync would try
            # to pair the synced game to.
            hawks_gid = (await session.execute(text(
                "SELECT id FROM games WHERE grade_id = :g AND opp_club_name = 'Hawks'"),
                {"g": str(G_HELD)})).scalar()
            rival = ManualGame(
                id=uuid.uuid4(), organisation_id=ORG, season_id=S_HELD,
                grade_id=G_HELD, played_at=date(2010, 12, 4), opposition="Hawks",
                cricketstatz_import_id=uuid.uuid4())
            session.add(rival)
            await session.flush()
            session.add(ManualBattingInnings(
                manual_game_id=rival.id, player_id=P_HELD, innings_number=1, runs=20))
            await session.commit()

        async with Session() as session:
            res = await match_pairing.reconcile_org(session, ORG)
            check("reconcile runs cleanly over a locked overwrite", isinstance(res, dict), str(res))
        async with Session() as session:
            standin = (await session.execute(text(
                "SELECT superseded_by_game_id::text, pair_prefers_import, pairing_locked "
                "FROM manual_games "
                "WHERE organisation_id = :o AND opposition = 'Hawks' AND pairing_locked"),
                {"o": str(ORG)})).one_or_none()
            check("the locked stand-in still owns the synced game after a reconcile",
                  bool(standin) and standin[0] == str(hawks_gid)
                  and standin[1] and standin[2], str(tuple(standin) if standin else None))
            rival_pair = (await session.execute(text(
                "SELECT superseded_by_game_id FROM manual_games WHERE id = :r"),
                {"r": str(rival.id)})).scalar()
            check("the competing CricketStatz import is left unpaired to it",
                  rival_pair is None, str(rival_pair))

        print("\n-- A RE-SOURCED SEASON COUNTS PER MATCH: what the file left out still counts --")
        # Reported live, off an overwrite import of a club's whole archive: a
        # player's "All" read LOWER than their "Men's". Re-sourcing stepped the
        # WHOLE season's CA summary aside, so every synced match the file did
        # not hold (junior grades the archive never tracked, fixtures the other
        # club synced first) dropped out of the totals — while the per-innings
        # views, which every filtered read uses, kept them. Now a synced game
        # with no preferred imported twin is rolled up from its own scorecard,
        # so the season is the union of both sources, counted once, per match.
        HAWKS_ID = uuid.uuid4()
        EAGLES_ID = uuid.uuid4()
        S_OTHER = uuid.uuid4()
        G_OTHER = uuid.uuid4()
        SHARED_ID = uuid.uuid4()

        async def seed_partly_covered(session):
            """CA's summary (5/200), a Hawks game the file WILL hold (30), an
            Eagles game it will NOT (40 and a bowling spell), and a fixture the
            OTHER club synced first — under their season, ours by away_org_id —
            with our batter's 50 beside their batter's 99."""
            session.add(PlayerSeasonStats(
                player_id=P_HELD, season_id=S_HELD, matches=5, runs=200))
            session.add(Game(id=HAWKS_ID, grade_id=G_HELD,
                             played_at=date(2010, 12, 4), opp_club_name="Hawks"))
            session.add(Game(id=EAGLES_ID, grade_id=G_HELD,
                             played_at=date(2010, 12, 11), opp_club_name="Eagles"))
            session.add(Season(id=S_OTHER, organisation_id=OTHER,
                               name="Summer 2010/11", year=2010))
            session.add(Grade(id=G_OTHER, season_id=S_OTHER, name="1st Grade"))
            session.add(Game(id=SHARED_ID, grade_id=G_OTHER,
                             played_at=date(2011, 1, 15),
                             home_team="Somebody Else", away_team="Shoalwater Bay",
                             opp_club_name="Shoalwater Bay",
                             home_org_id=OTHER, away_org_id=ORG))
            await session.flush()
            session.add_all([
                BattingInnings(game_id=HAWKS_ID, player_id=P_HELD, innings_number=1, runs=30),
                BattingInnings(game_id=EAGLES_ID, player_id=P_HELD, innings_number=1, runs=40),
                BowlingSpell(game_id=EAGLES_ID, player_id=P_HELD, innings_number=1,
                             overs=4, runs=20, wickets=2),
                BattingInnings(game_id=SHARED_ID, player_id=P_HELD, innings_number=1, runs=50),
                BattingInnings(game_id=SHARED_ID, player_id=P_OTHER, innings_number=1, runs=99),
            ])
            await session.commit()

        async def totals_for(session, player_id):
            return (await session.execute(text(
                "SELECT COALESCE(SUM(matches), 0), COALESCE(SUM(runs), 0), "
                "       COALESCE(SUM(wickets), 0) "
                "FROM v_effective_player_season_stats "
                "WHERE player_id = :p AND season_id = :s"),
                {"p": str(player_id), "s": str(S_HELD)})).one()

        async def scorecard_runs(session, player_id):
            """What every FILTERED read counts: the per-innings views."""
            return (await session.execute(text(
                "SELECT COUNT(DISTINCT bi.game_id), COALESCE(SUM(bi.runs), 0) "
                "FROM v_effective_batting_innings bi "
                "JOIN v_effective_games g ON g.id = bi.game_id "
                "WHERE bi.player_id = :p "
                "  AND g.played_at BETWEEN DATE '2010-07-01' AND DATE '2011-06-30'"),
                {"p": str(player_id)})).one()

        async with Session() as session:
            await reset(session); await seed(session)
            await seed_partly_covered(session)
            c = await club(session); u = await user(session)
            prev = await preview(file=FakeUpload(csv_text(HAWKS_ONLY)),
                                 current_user=u, club=c, db=session)
            out = await commit_manual_games(
                req=GameResolveRequest(token=prev["token"], duplicate_mode="overwrite"),
                current_user=u, club=c, db=session)
            check("the Hawks match is superseded and the season re-sourced",
                  out.get("games_superseded") == 1 and out.get("seasons_import_sourced") == 1,
                  str(out))
            check("the result says the uncovered matches STILL count",
                  any("still count" in w for w in (out.get("warnings") or [])),
                  str(out.get("warnings")))
        async with Session() as session:
            m, r, w = await totals_for(session, P_HELD)
            check("the season totals are the import's Hawks match PLUS the two "
                  "synced games the file left out: 3 matches, 20+40+50 runs",
                  m == 3 and r == 110, f"{m}/{r}")
            check("and the bowling from the uncovered Eagles game counts too",
                  w == 2, str(w))
            gm, gr_ = await scorecard_runs(session, P_HELD)
            check("which is exactly what the per-innings views count — All equals Men's",
                  (gm, gr_) == (m, r), f"aggregate {m}/{r} vs scorecards {gm}/{gr_}")
            src = (await session.execute(text(
                "SELECT source, grade_id::text, runs FROM v_effective_player_season_stats "
                "WHERE player_id = :p AND season_id = :s ORDER BY source, runs"),
                {"p": str(P_HELD), "s": str(S_HELD)})).all()
            sources = {row[0] for row in src}
            check("CA's own 5/200 summary is stepped aside (no 'api' row)",
                  "api" not in sources, str(src))
            check("the uncovered games come from the new 'api_scorecard' branch",
                  "api_scorecard" in sources, str(src))
            check("the other club's fixture is filed under OUR season, on THEIR grade",
                  any(row[0] == "api_scorecard" and row[1] == str(G_OTHER) and row[2] == 50
                      for row in src), str(src))
            theirs = (await session.execute(text(
                "SELECT COALESCE(SUM(runs), 0) FROM v_effective_player_season_stats "
                "WHERE player_id = :p"), {"p": str(P_OTHER)})).scalar()
            check("their batter's 99 on the shared fixture never counts as ours",
                  theirs == 0, str(theirs))
            hidden = (await session.execute(text(
                "SELECT COUNT(*) FROM v_effective_games WHERE id = :g AND source = 'api'"),
                {"g": str(HAWKS_ID)})).scalar()
            check("the superseded Hawks game has stepped aside on read",
                  hidden == 0, str(hidden))
            live = (await session.execute(text(
                "SELECT COUNT(*) FROM v_effective_games "
                "WHERE id IN (:a, :b) AND source = 'api'"),
                {"a": str(EAGLES_ID), "b": str(SHARED_ID)})).scalar()
            check("and the two uncovered games are still live, never dropped",
                  live == 2, str(live))
        async with Session() as session:
            from app.services import superseded_ddl as sdl
            async with engine.begin() as conn:
                found = await sdl.verify(conn)
            check("the boot check still sees every effective view's source clause",
                  all(found.values()), str(found))

        print("\n-- THE SECOND LOOK: a match the date-and-opponent rule misses is paired on its scorecard --")
        # Measured on the live database after the reported import: 32 matches
        # counted twice, all three shapes below. Each pairs now through the
        # CricketStatz matcher's own rules rather than a second copy of them.
        ROCK_ID = uuid.uuid4()
        FALCONS_ID = uuid.uuid4()

        async def seed_second_look(session):
            session.add(Season(id=S_OTHER, organisation_id=OTHER,
                               name="Summer 2010/11", year=2010))
            session.add(Grade(id=G_OTHER, season_id=S_OTHER, name="1st Grade"))
            session.add_all([
                # (a) the OTHER club synced first: under their season, ours by away_org_id
                Game(id=SHARED_ID, grade_id=G_OTHER, played_at=date(2011, 1, 15),
                     home_team="Somebody Else", away_team="Shoalwater Bay",
                     opp_club_name="Shoalwater Bay", home_org_id=OTHER, away_org_id=ORG),
                # (b) a two-day match CA dates by its first day
                Game(id=HAWKS_ID, grade_id=G_HELD, played_at=date(2010, 12, 4),
                     opp_club_name="Hawks"),
                # (c) an opponent the two sources spell with no word in common
                Game(id=ROCK_ID, grade_id=G_HELD, played_at=date(2011, 1, 8),
                     opp_club_name="Rockingham Hornets Cricket Club"),
                # (d) a genuinely different match on a day the sheet also has one
                Game(id=FALCONS_ID, grade_id=G_HELD, played_at=date(2011, 1, 22),
                     opp_club_name="Falcons"),
            ])
            await session.flush()
            session.add_all([
                BattingInnings(game_id=SHARED_ID, player_id=P_HELD, innings_number=1, runs=33),
                BattingInnings(game_id=SHARED_ID, player_id=P_FUZZY, innings_number=1, runs=12),
                BattingInnings(game_id=SHARED_ID, player_id=P_SYNCED, innings_number=1, runs=7),
                BattingInnings(game_id=SHARED_ID, player_id=P_OTHER, innings_number=1, runs=99),
                BattingInnings(game_id=HAWKS_ID, player_id=P_HELD, innings_number=1, runs=30),
                BattingInnings(game_id=HAWKS_ID, player_id=P_FUZZY, innings_number=1, runs=15),
                BattingInnings(game_id=ROCK_ID, player_id=P_HELD, innings_number=1, runs=44),
                BattingInnings(game_id=ROCK_ID, player_id=P_FUZZY, innings_number=1, runs=9),
                BattingInnings(game_id=FALCONS_ID, player_id=P_HELD, innings_number=1, runs=60),
            ])
            await session.commit()

        def _sl(key, day, opp, *innings):
            rows = []
            for name, runs in innings:
                rows.append(game_row(game_key=key, played_at=day, opposition=opp,
                                     season_name="Summer 2010/11", grade_name="1st Grade",
                                     player_name=name, innings_number="1",
                                     batting_runs=str(runs), did_not_bat="false"))
            return rows
        SECOND_LOOK = (
            _sl("AWAY", "2011-01-15", "Rivals", ("Held, Harry", 33), ("Craig Barlow", 12), ("Synced, Sid", 7))
            + _sl("TWO_DAY", "2010-12-06", "Hawks", ("Held, Harry", 30), ("Craig Barlow", 15))
            + _sl("SPELLING", "2011-01-08", "Hillman", ("Held, Harry", 44), ("Craig Barlow", 9))
            + _sl("NOTOURS", "2011-01-22", "Bayswater", ("Held, Harry", 5))
        )

        async with Session() as session:
            await reset(session); await seed(session)
            await seed_second_look(session)
            c = await club(session); u = await user(session)
            prev = await preview(file=FakeUpload(csv_text(SECOND_LOOK)),
                                 current_user=u, club=c, db=session)
            res = await resolve_manual_games(
                req=GameResolveRequest(token=prev["token"]),
                current_user=u, club=c, db=session)
            dups = res.get("duplicates") or {}
            check("the review recognises all three as matches already synced",
                  dups.get("synced") == 3 and dups.get("manual") == 0, str(dups))
            check("and says they were matched on the scorecard, not the date",
                  dups.get("matched_on_scores") == 3, str(dups))
            out = await commit_manual_games(
                req=GameResolveRequest(token=prev["token"], duplicate_mode="overwrite"),
                current_user=u, club=c, db=session)
            check("overwrite supersedes the three and brings the fourth in as new",
                  out.get("games_superseded") == 3 and out.get("games_created") == 1, str(out))
        async with Session() as session:
            pairs = dict((await session.execute(text(
                "SELECT opposition, superseded_by_game_id::text FROM manual_games "
                "WHERE organisation_id = :o AND pair_prefers_import AND pairing_locked"),
                {"o": str(ORG)})).all())
            check("the fixture the OTHER club synced first is paired to its game",
                  pairs.get("Rivals") == str(SHARED_ID), str(pairs))
            check("the two-day match dated two days apart is paired to its game",
                  pairs.get("Hawks") == str(HAWKS_ID), str(pairs))
            check("the opponent spelt with no shared word is paired to its game",
                  pairs.get("Hillman") == str(ROCK_ID), str(pairs))
            unpaired = (await session.execute(text(
                "SELECT superseded_by_game_id FROM manual_games "
                "WHERE organisation_id = :o AND opposition = 'Bayswater'"),
                {"o": str(ORG)})).scalar()
            check("a different match on the same day, sharing no score, is NOT paired",
                  unpaired is None, str(unpaired))
            m, r, _w = await totals_for(session, P_HELD)
            check("the totals count each match once: 4 imported + the unpaired Falcons game",
                  m == 5 and r == 33 + 30 + 44 + 5 + 60, f"{m}/{r}")
            gm, gr_ = await scorecard_runs(session, P_HELD)
            check("and agree with the per-innings views to the run",
                  (gm, gr_) == (m, r), f"aggregate {m}/{r} vs scorecards {gm}/{gr_}")

        print("\n-- RE-IMPORTING THE SAME FILE KEEPS EVERY PAIR --")
        # A re-run of an overwrite import replaces each manual match in place.
        # The replacement used to be written with no pairing at all, so the
        # synced copy came straight back beside the sheet's version.
        async with Session() as session:
            c = await club(session); u = await user(session)
            prev = await preview(file=FakeUpload(csv_text(SECOND_LOOK)),
                                 current_user=u, club=c, db=session)
            res = await resolve_manual_games(
                req=GameResolveRequest(token=prev["token"]),
                current_user=u, club=c, db=session)
            dups = res.get("duplicates") or {}
            check("the second time round every match reads as a manual duplicate",
                  dups.get("manual") == 4 and dups.get("synced") == 0, str(dups))
            out = await commit_manual_games(
                req=GameResolveRequest(token=prev["token"], duplicate_mode="overwrite"),
                current_user=u, club=c, db=session)
            check("and overwrite replaces all four in place",
                  out.get("games_overwritten") == 4 and out.get("games_superseded") == 0, str(out))
        async with Session() as session:
            still = (await session.execute(text(
                "SELECT COUNT(*) FROM manual_games WHERE organisation_id = :o "
                "AND superseded_by_game_id IS NOT NULL AND pair_prefers_import AND pairing_locked"),
                {"o": str(ORG)})).scalar()
            check("the three replacements inherit their pairs, locked and preferred",
                  still == 3, str(still))
            back = (await session.execute(text(
                "SELECT COUNT(*) FROM v_effective_games WHERE source = 'api' "
                "AND id IN (:a, :b, :c)"),
                {"a": str(SHARED_ID), "b": str(HAWKS_ID), "c": str(ROCK_ID)})).scalar()
            check("so none of the synced copies comes back into the count",
                  back == 0, str(back))
            m, r, _w = await totals_for(session, P_HELD)
            check("and the totals are unchanged by the re-import",
                  m == 5 and r == 172, f"{m}/{r}")

        print("\n-- THE REPAIR SCRIPT: the sync lands AFTER the import, and the pair is caught up --")
        # The reported club's own state: an import that left a match unpaired
        # beside its synced twin. Built the realistic way — the twin is synced
        # after the import ran — and repaired through the shipped script.
        KESTRELS_ID = uuid.uuid4()
        LATE = (
            HAWKS_ONLY
            + _sl("LATE", "2011-02-05", "Kestrels", ("Held, Harry", 22), ("Craig Barlow", 8))
            # A senior match the archive holds and CA does not, with a junior
            # fixture against the same club's juniors synced eight days later
            # carrying no scorecard of ours: the reported Pinjarra shape.
            + _sl("PINJ", "2011-02-12", "Pinjarra", ("Craig Barlow", 17))
        )
        PINJ_JR_ID = uuid.uuid4()
        async with Session() as session:
            await reset(session); await seed(session)
            session.add(Game(id=HAWKS_ID, grade_id=G_HELD,
                             played_at=date(2010, 12, 4), opp_club_name="Hawks"))
            session.add(Game(id=EAGLES_ID, grade_id=G_HELD,
                             played_at=date(2010, 12, 11), opp_club_name="Eagles"))
            await session.flush()
            session.add(BattingInnings(game_id=HAWKS_ID, player_id=P_HELD, innings_number=1, runs=30))
            session.add(BattingInnings(game_id=EAGLES_ID, player_id=P_HELD, innings_number=1, runs=40))
            await session.commit()
            c = await club(session); u = await user(session)
            prev = await preview(file=FakeUpload(csv_text(LATE)),
                                 current_user=u, club=c, db=session)
            out = await commit_manual_games(
                req=GameResolveRequest(token=prev["token"], duplicate_mode="overwrite"),
                current_user=u, club=c, db=session)
            check("the import supersedes Hawks and brings Kestrels and Pinjarra in as new",
                  out.get("games_superseded") == 1 and out.get("games_created") == 2, str(out))
            # now the sync lands the Kestrels twin, dated two days later
            session.add(Game(id=KESTRELS_ID, grade_id=G_HELD,
                             played_at=date(2011, 2, 7), opp_club_name="Kestrels"))
            await session.flush()
            session.add(BattingInnings(game_id=KESTRELS_ID, player_id=P_HELD, innings_number=1, runs=22))
            session.add(BattingInnings(game_id=KESTRELS_ID, player_id=P_FUZZY, innings_number=1, runs=8))
            session.add(Game(id=PINJ_JR_ID, grade_id=G_HELD,
                             played_at=date(2011, 2, 20),
                             opp_club_name="Pinjarra Junior Cricket Club"))
            await session.commit()
        async with Session() as session:
            m, r, _w = await totals_for(session, P_HELD)
            check("until it is paired the club counts Kestrels twice (the reported state)",
                  m == 4 and r == 20 + 40 + 22 + 22, f"{m}/{r}")
        if HAVE_REPAIR:
            async with Session() as session:
                res = await repair_org(session, ORG, apply=False)
                check("the dry run finds the one unpaired imported match and its twin",
                      res["paired"] == 1 and res["pairs"][0]["game_id"] == str(KESTRELS_ID),
                      str(res))
                check("naming the two shared scores behind the pair",
                      res["pairs"][0]["shared_scores"] == 2, str(res))
                held = res.get("held") or []
                check("a cardless junior fixture of the same club days later is held back, "
                      "never paired (the reported Pinjarra Junior case)",
                      [h["game_id"] for h in held] == [str(PINJ_JR_ID)]
                      and all(p["game_id"] != str(PINJ_JR_ID) for p in res["pairs"]),
                      str(res))
            async with Session() as session:
                paired = (await session.execute(text(
                    "SELECT superseded_by_game_id FROM manual_games "
                    "WHERE organisation_id = :o AND opposition = 'Kestrels'"),
                    {"o": str(ORG)})).scalar()
                check("and writes nothing", paired is None, str(paired))
            async with Session() as session:
                res = await repair_org(session, ORG, apply=True)
            async with Session() as session:
                row = (await session.execute(text(
                    "SELECT superseded_by_game_id::text, pair_prefers_import, pairing_locked "
                    "FROM manual_games WHERE organisation_id = :o AND opposition = 'Kestrels'"),
                    {"o": str(ORG)})).one()
                check("apply pairs it exactly as the import would have: locked, import preferred",
                      row[0] == str(KESTRELS_ID) and row[1] and row[2], str(tuple(row)))
                m, r, _w = await totals_for(session, P_HELD)
                check("and the match is counted once again",
                      m == 3 and r == 20 + 40 + 22, f"{m}/{r}")
                pj = (await session.execute(text(
                    "SELECT superseded_by_game_id FROM manual_games "
                    "WHERE organisation_id = :o AND opposition = 'Pinjarra'"),
                    {"o": str(ORG)})).scalar()
                check("apply leaves the held-back Pinjarra match unpaired", pj is None, str(pj))
            async with Session() as session:
                res = await repair_org(session, ORG, apply=True)
                check("a second run pairs nothing more, and still holds Pinjarra back",
                      res["candidates"] == 1 and res["paired"] == 0
                      and len(res.get("held") or []) == 1, str(res))
        else:  # pragma: no cover - control run only
            check("the repair script is available", False, "; ".join(MISSING))

        print("\n-- THE ROLLUP COUNTS EACH INNINGS ONCE, AND A PLAYER'S READ STAYS CHEAP --")
        # Guest, Rob bats in both innings of the two-day Mandurah match and
        # bowls in one. Migration 037's rollup LEFT JOINed the three tables
        # side by side on (player, game), so his one spell rode on both
        # batting rows: 2 bowling innings, 4 wickets, 2 catches. Each table
        # is aggregated on its own now.
        async with Session() as session:
            await reset(session); await seed(session)
            c = await club(session); u = await user(session)
            prev = await preview(file=FakeUpload(csv_text(SHEET)),
                                 current_user=u, club=c, db=session)
            await commit_manual_games(
                req=GameResolveRequest(token=prev["token"],
                                       player_overrides={"Guest, Rob": "__new__",
                                                         "Appleby, Rick": "__new__"}),
                current_user=u, club=c, db=session)
        async with Session() as session:
            rob = (await session.execute(
                select(Player.id).where(Player.organisation_id == ORG,
                                        Player.name == "Guest, Rob"))).scalar()
            row = (await session.execute(text(
                "SELECT matches, batting_innings, runs, bowling_innings, wickets, catches "
                "FROM v_effective_player_season_stats WHERE player_id = :p"),
                {"p": str(rob)})).one() if rob else None
            check("a two-innings match is 1 match, 2 innings, 19+4 runs",
                  row is not None and tuple(row[:3]) == (1, 2, 23), str(row))
            check("and the ONE spell in it is 1 bowling innings and 2 wickets, not 2 and 4",
                  row is not None and (row[3], row[4]) == (1, 2), str(row))
            check("and the one catch is 1, not doubled", row is not None and row[5] == 1, str(row))
            plan = "\n".join((await session.execute(text(
                "EXPLAIN SELECT SUM(runs) FROM v_effective_player_season_stats "
                "WHERE player_id = :p"), {"p": str(rob or P_HELD)})).scalars().all())
            ctes = sorted({m.strip() for m in re.findall(r"^\s*CTE \w+", plan, re.M)})
            check("a single player's read materialises ONLY the player-independent "
                  "auth_games (the id reaches every other scan)",
                  ctes == ["CTE auth_games"], str(ctes) or plan[:400])
            lines = plan.split("\n")
            scans = [i for i, l in enumerate(lines)
                     if re.search(r"Scan on (batting_innings|bowling_spells|fielding_stats|"
                                  r"manual_batting_innings|manual_bowling_spells|manual_fielding_stats)", l)]
            unfiltered = [lines[i].strip() for i in scans
                          if not any("player_id" in lines[j] for j in range(i + 1, min(i + 3, len(lines))))]
            check("every per-innings scan in that plan carries the player's id",
                  bool(scans) and not unfiltered, "; ".join(unfiltered) or f"{len(scans)} scans")
            if statlab is not None:
                try:
                    rows = await statlab.query_player_career(
                        session, org_id=str(ORG), sort_by="runs", sort_dir="desc", limit=50,
                        metric_filters=None, filter_tree=None,
                        context={"grade_name": "Grade 2"})
                except Exception as exc:  # pragma: no cover - reported, never fatal
                    await session.rollback()
                    rows = []
                    check("StatLab's live path answers", False, repr(exc)[:300])
                got = {r.get("player_name"): r for r in rows}
                g = got.get("Guest, Rob") or {}
                check("StatLab with a grade picked counts the imported match as played: "
                      "1 match, 2 innings, not 0 matches",
                      g.get("matches") == 1 and g.get("batting_innings") == 2, str(g))
                a = got.get("Appleby, Rick") or {}
                check("and a batter who only batted in it is 1 match too",
                      a.get("matches") == 1, str(a))
            else:  # pragma: no cover - control run only
                check("StatLab is importable", False, "; ".join(MISSING))

        print("\n-- THE UPLOAD CAP IS THE ONE nginx CARRIES --")
        check("the app's cap is 64 MB, matching the client_max_body_size on "
              "the preview location in nginx.conf",
              _MAX_GAME_UPLOAD_BYTES == 64 * 1024 * 1024,
              str(_MAX_GAME_UPLOAD_BYTES))
        nginx = (Path(__file__).resolve().parent.parent.parent
                 / "frontend" / "nginx.conf")
        conf = nginx.read_text() if nginx.exists() else ""
        check("nginx gives the preview route its own location, or the raise is invisible",
              "location = /api/club-admin/manual-entries/games/import/preview" in conf)
        check("with the matching 64m cap",
              "client_max_body_size 64m;" in conf, "not found in nginx.conf")
        check("and the two other steps get one too, for the write's own timeout",
              "location = /api/club-admin/manual-entries/games/import/resolve" in conf
              and "location = /api/club-admin/manual-entries/games/import/commit" in conf)
        # An EXACT location, because a trailing-slash prefix one makes nginx
        # answer `POST /games/import` with a 301 — which drops the body of the
        # strict single-shot endpoint beside it. Measured; the prefix form was
        # written first and 301'd.
        check("as EXACT locations, so the strict /games/import beside them is "
              "not 301'd into losing its body",
              "location /api/club-admin/manual-entries/games/import/ {" not in conf)

        print("\n-- GRADE DECIDES WHICH GAME A SHEET MATCH IS, WHEN SEVERAL GRADES PLAY ONE CLUB ON ONE DAY --")
        # The reported fault (Shoalwater Bay, Payneham): the date-and-opponent rule took the FIRST game that
        # fitted, so on a day the club played two grades against one opposition the B grade card landed on
        # the A grade game and the real B grade game stayed unpaired and counted beside it.
        G_AA, G_BB = uuid.uuid4(), uuid.uuid4()
        GAME_B1, GAME_A1, GAME_A2 = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()

        async def seed_grades(session):
            session.add_all([Grade(id=G_AA, season_id=S_HELD, name="A Grade"),
                             Grade(id=G_BB, season_id=S_HELD, name="B Grade")])
            await session.flush()
            # the B grade game is inserted FIRST, so an index that takes the first fit takes it for the A card
            session.add(Game(id=GAME_B1, grade_id=G_BB, played_at=date(2011, 3, 5), opp_club_name="Rivals Cricket Club"))
            await session.flush()
            session.add(Game(id=GAME_A1, grade_id=G_AA, played_at=date(2011, 3, 5), opp_club_name="Rivals Cricket Club"))
            # a day on which only the A grade game exists
            session.add(Game(id=GAME_A2, grade_id=G_AA, played_at=date(2011, 3, 12), opp_club_name="Rivals Cricket Club"))
            await session.commit()

        def _gr(key, day, opp, grade, name):
            return [game_row(game_key=key, played_at=day, opposition=opp, season_name="Summer 2010/11",
                             grade_name=grade, player_name=name, innings_number="1", batting_runs="21", did_not_bat="false")]
        GRADES = (_gr("A_DAY1", "2011-03-05", "Rivals", "A Grade", "Held, Harry")
                  + _gr("B_DAY1", "2011-03-05", "Rivals", "B Grade", "Craig Barlow")
                  + _gr("B_DAY2", "2011-03-12", "Rivals", "B Grade", "Held, Harry"))
        async with Session() as session:
            await reset(session); await seed(session); await seed_grades(session)
            c = await club(session); u = await user(session)
            prev = await preview(file=FakeUpload(csv_text(GRADES)), current_user=u, club=c, db=session)
            res = await resolve_manual_games(req=GameResolveRequest(token=prev["token"]), current_user=u, club=c, db=session)
            dups = res.get("duplicates") or {}
            check("the review pairs the two matches whose grade has a game that day, and not the third",
                  dups.get("synced") == 2, str(dups))
            out = await commit_manual_games(req=GameResolveRequest(token=prev["token"], duplicate_mode="overwrite"),
                                            current_user=u, club=c, db=session)
            check("the commit supersedes those two and brings the B grade match with no B grade game in as new",
                  out.get("games_superseded") == 2 and out.get("games_created") == 1, str(out))
        async with Session() as session:
            got = dict((await session.execute(text(
                "SELECT gr.name || ':' || to_char(mg.played_at, 'MMDD'), mg.superseded_by_game_id::text FROM manual_games mg "
                "JOIN grades gr ON gr.id = mg.grade_id WHERE mg.organisation_id = :o AND mg.opposition = 'Rivals'"),
                {"o": str(ORG)})).all())
            check("the A grade card is paired to the A grade game even though the B grade game is listed first",
                  got.get("A Grade:0305") == str(GAME_A1), str(got))
            check("the B grade card is paired to the B grade game, not the A grade one",
                  got.get("B Grade:0305") == str(GAME_B1), str(got))
            check("a B grade card is NOT paired to an A grade game on a date and an opposition word alone",
                  got.get("B Grade:0312") is None, str(got))

    await engine.dispose()
    print(f"\n{PASS} passed, {FAIL} failed")
    for f in FAILURES:
        print("  FAILED:", f)
    sys.exit(1 if FAIL else 0)


csv_rows: list[dict] = []

if __name__ == "__main__":
    import csv as _csv
    csv_rows = [{k: (v or "") for k, v in r.items()}
                for r in _csv.DictReader(io.StringIO(csv_text(SHEET)))]
    asyncio.run(main())
