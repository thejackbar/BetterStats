"""What a club does not count towards its senior tally (services/senior_tally.py).

Asked for by a club president (Dec 2026): "is it possible to separate T20 games, as we
don't recognise [them] as contributing to the Senior game tally".

Real Postgres, real `v_effective_*` views, the shipped routes over HTTP. One player with a
grade that plays both one-day and T20, a T20-only grade, a Sunday grade, a grade in a cup
competition, juniors, a season Cricket Australia only gives as a total, and a season whose
only scorecards are T20s. A second club with the same shape and no setting is the check that
nobody else moves.

    VERIFY_DATABASE_URL=postgresql+asyncpg://... python -m verification.verify_senior_tally

Control: on the commit before the change the "left out" checks fail as wrong figures and the
"nobody else moves" checks pass.
"""
from __future__ import annotations

import asyncio
import sys
import uuid
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from verification import verify_import_held_scorecards as base  # noqa: E402  (schema, engine, check)
import httpx  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from sqlalchemy import text  # noqa: E402
from app.routers import auth as auth_deps  # noqa: E402
from app.models.db import (  # noqa: E402
    BattingInnings, BowlingSpell, Game, Grade, Milestone, Organisation, Player, PlayerSeasonStats, Season, User,
)
from app.services import milestone_scan, milestone_totals, notification_scan, public_cache  # noqa: E402
import verify_merge_carry as mc  # noqa: E402
import verify_org_merge_shared_players as om  # noqa: E402

public_cache.ENABLED = False
check, Session = base.check, base.Session

# The DDL written out rather than imported, so the control run has the columns and reports
# wrong figures instead of crashing on a missing module.
DDL = ("ALTER TABLE organisations ADD COLUMN IF NOT EXISTS senior_excluded_formats JSONB",
       "ALTER TABLE grades ADD COLUMN IF NOT EXISTS counts_senior BOOLEAN",
       "ALTER TABLE club_competitions ADD COLUMN IF NOT EXISTS counts_senior BOOLEAN")

CLUBS = {"a": uuid.uuid4(), "b": uuid.uuid4()}
PLAYER = {"a": uuid.uuid4(), "b": uuid.uuid4()}
TEEN = uuid.uuid4()             # club a: juniors only
STEADY = uuid.uuid4()           # club a: never played a T20; CA's total runs past the scorecards
UID = uuid.uuid4()
COMP = {"a": uuid.uuid4(), "b": uuid.uuid4()}
TODAY = date.today()

# (grade, year, match type on the game, games). Every game is 10 runs and 2 wickets.
GAMES = (
    ("1st XI", 2015, "One Day", 10), ("1st XI", 2015, "T20", 4), ("1st XI", 2015, None, 2),
    ("T20 Shield", 2016, "T20", 3), ("T20 Shield", 2016, None, 1),
    ("Sunday XI", 2017, "One Day", 5),
    ("Cup Side", 2018, "One Day", 6),
    ("Under 14 A", 2009, "One Day", 7),
    ("1st XI", 2019, "T20", 2),            # the only scorecards that season; CA says 9 games
)


async def seed() -> None:
    async with Session() as db:
        db.add(User(id=UID, email="p@example.com", password_hash="x"))
        for k, oid in CLUBS.items():
            db.add(Organisation(id=oid, name=f"Club {k}", slug=f"club-{k}"))
        await db.flush()
        db.add(Player(id=TEEN, organisation_id=CLUBS["a"], name="Teen, Tim"))
        db.add(Player(id=STEADY, organisation_id=CLUBS["a"], name="Steady, Sam"))
        for k, oid in CLUBS.items():
            db.add(Player(id=PLAYER[k], organisation_id=oid, name=f"Allround, Al {k}"))
            await db.execute(text("INSERT INTO club_competitions (id, organisation_id, name) VALUES (:i, :o, 'Border Cup')"),
                             {"i": COMP[k], "o": oid})
            # A second one with nothing in it for him: picking every competition a club offers is "All".
            await db.execute(text("INSERT INTO club_competitions (id, organisation_id, name) VALUES (gen_random_uuid(), :o, 'District')"),
                             {"o": oid})
            await db.flush()
            seasons, grades, day = {}, {}, date(2009, 1, 1)
            for gname, year, mf, n in GAMES:
                if year not in seasons:
                    seasons[year] = uuid.uuid4()
                    db.add(Season(id=seasons[year], organisation_id=oid, name=f"Summer {year}", year=year))
                    await db.flush()
                if (gname, year) not in grades:
                    grades[gname, year] = uuid.uuid4()
                    db.add(Grade(id=grades[gname, year], season_id=seasons[year], name=gname,
                                 competition_id=COMP[k] if gname == "Cup Side" else None))
                    await db.flush()
                for i in range(n):
                    day = max(day, date(year, 1, 1)) + timedelta(days=1)
                    await game(db, grades[gname, year], day, mf, oid, PLAYER[k])
                    if k == "a" and gname == "Under 14 A" and i < 3:
                        await game(db, grades[gname, year], day, mf, oid, TEEN)
                    if k == "a" and gname == "1st XI" and mf == "One Day":
                        await game(db, grades[gname, year], day, mf, oid, STEADY)
            db.add(Grade(id=uuid.uuid4(), season_id=seasons[2018], name="District 2nds"))
            await db.flush()
            await db.execute(text("""UPDATE grades SET competition_id = (SELECT id FROM club_competitions
                                     WHERE organisation_id = :o AND name = 'District') WHERE name = 'District 2nds'
                                     AND season_id = :s"""), {"o": oid, "s": seasons[2018]})
            # A season held only as CA's total, and one whose scorecards are all T20s.
            seasons[2020] = uuid.uuid4()
            db.add(Season(id=seasons[2020], organisation_id=oid, name="Summer 2020", year=2020))
            await db.flush()
            db.add(PlayerSeasonStats(player_id=PLAYER[k], season_id=seasons[2020], matches=8, runs=80, wickets=16))
            db.add(PlayerSeasonStats(player_id=PLAYER[k], season_id=seasons[2019], matches=9, runs=90, wickets=18))
            if k == "a":
                db.add(PlayerSeasonStats(player_id=STEADY, season_id=seasons[2015], matches=12, runs=140, wickets=22))
            await db.flush()
            # CA's by-grade claim for the mixed grade counts the T20s and one match we hold no card for.
            await db.execute(text("""INSERT INTO player_season_grade_stats (player_id, season_id, grade_id, matches)
                                     VALUES (:p, :s, :g, 17)"""),
                             {"p": PLAYER[k], "s": seasons[2015], "g": grades["1st XI", 2015]})
        await db.commit()


async def game(db, grade, day, mf, org, player) -> uuid.UUID:
    g = uuid.uuid4()
    db.add(Game(id=g, grade_id=grade, played_at=day, status="COMPLETED", match_format=mf,
                home_team="Us", away_team="Them", home_org_id=org))
    await db.flush()
    db.add(BattingInnings(game_id=g, player_id=player, innings_number=1, runs=10, batting_position=5,
                          not_out=False, did_not_bat=False))
    db.add(BowlingSpell(game_id=g, player_id=player, innings_number=2, overs=5, maidens=0, runs=20, wickets=2))
    return g


def app() -> FastAPI:
    from app.models.db import get_db
    from app.routers import admin, club_admin, games, leaderboard, organisations, players, records, statlab
    a = FastAPI()
    for r in (admin, club_admin, games, leaderboard, organisations, players, records, statlab):
        a.include_router(r.router)

    async def _db():
        async with Session() as s:
            yield s

    async def _user():
        async with Session() as s:
            return await s.get(User, UID)

    a.dependency_overrides[get_db] = _db
    a.dependency_overrides[auth_deps.get_current_user] = _user
    return a


CLIENT: httpx.AsyncClient


async def get(path, **params) -> object:
    from app.services import aggregations
    aggregations.forget_grid_cache()
    r = await CLIENT.get(path, params=params)
    if r.status_code != 200:
        print("    ", path, params, r.status_code, r.text[:300])
        return {}
    return r.json()


async def profile(k="a", pid=None, **params) -> tuple:
    d = await get(f"/players/{pid or PLAYER[k]}/stats", **params)
    b, w = d.get("career_batting") or {}, d.get("career_bowling") or {}
    return (b.get("games"), b.get("total_runs"), w.get("total_wickets")), d


async def board(k="a", **params) -> tuple:
    async def one(kind, key, sort):
        rows = await get(f"/leaderboard/{kind}", org_id=str(CLUBS[k]), sort_by=sort, limit=50, **params)
        return next(((r.get("games"), r.get(key)) for r in rows if r["player_id"] == str(PLAYER[k])), (None, None))
    bat, bowl = await one("batting", "total_runs", "total_runs"), await one("bowling", "total_wickets", "total_wickets")
    return bat[0], bat[1], bowl[1]


async def setting(formats=None, grade=None, comp=None) -> None:
    """Written straight to the columns: the routes that write them have their own section."""
    from app.services import aggregations
    async with Session() as db:
        await db.execute(text("UPDATE organisations SET senior_excluded_formats = CAST(:f AS jsonb) WHERE id = :o"),
                         {"f": None if not formats else '["%s"]' % '","'.join(formats), "o": CLUBS["a"]})
        await db.execute(text("""UPDATE grades SET counts_senior = NULL FROM seasons s
                                 WHERE s.id = season_id AND s.organisation_id = :o"""), {"o": CLUBS["a"]})
        if grade:
            await db.execute(text("""UPDATE grades SET counts_senior = FALSE FROM seasons s
                                     WHERE s.id = season_id AND s.organisation_id = :o AND grades.name = :g"""),
                             {"o": CLUBS["a"], "g": grade})
        await db.execute(text("UPDATE club_competitions SET counts_senior = :v WHERE id = :c"),
                         {"v": False if comp else None, "c": COMP["a"]})
        await db.commit()
    aggregations.forget_grid_cache()


async def default_categories(cats) -> None:
    import json
    async with Session() as db:
        await db.execute(text("UPDATE organisations SET stats_grade_categories = CAST(:c AS jsonb) WHERE id = :o"),
                         {"c": json.dumps(cats) if cats else None, "o": CLUBS["a"]})
        await db.commit()


async def split(pid) -> dict:
    async with Session() as db:
        return (await milestone_totals.profile_totals(db, str(CLUBS["a"]), [str(pid)]))[str(pid)]


async def main() -> int:
    global CLIENT
    await base.build_schema()
    async with base.engine.begin() as conn:
        from app.services.game_exclusion_ddl import STATEMENTS as GX
        from app.services.kept_cache_ddl import STATEMENTS as KEPT
        from app.services.milestone_grade_scheme_ddl import STATEMENTS as SCHEMES
        from app.services.venue_alias_ddl import STATEMENTS as VENUE
        for ddl in (*mc.EXTRA_DDL, om.ORG_MERGE_LOGS, *om.CS_DDL, *GX, *KEPT, *VENUE, *SCHEMES, *DDL):
            await conn.execute(text(ddl))
    await seed()
    CLIENT = httpx.AsyncClient(transport=httpx.ASGITransport(app=app()), base_url="http://t")

    print("-- nothing set")
    # Senior: 17 (1st XI, one CA claims with no card) + 4 + 5 + 6 + 2 (2019) + 8 (2020) = 42. Runs: 33 innings
    # (16+4+5+6+2) and the 80 of 2020 = 410.
    before, d = await profile()
    print("    ", before)
    check("senior figures count everything but juniors", before[1:] == (410, 82), str(before))
    check("the board agrees", await board() == before, f"{await board()} {before}")
    check("no left-out lines and no setting on the page", not d.get("left_out")
          and not (d.get("grade_scope") or {}).get("not_senior"))
    everything, _ = await profile(categories="all")
    t20, _ = await profile(formats="t20")
    # Its MATCHES also carries CA's totals for the seasons with no other cards (a rule of the
    # by-grade grid that predates this), so only the runs and wickets are pinned here.
    check("nine T20s and the unlabelled one in the T20-only grade are there to find", t20[1:] == (100, 20), str(t20))
    other, _ = await profile("b")
    check("the second club reads the same", other == before, str(other))

    print("\n-- T20 does not count")
    await setting(formats=["t20"])
    f, d = await profile()
    print("    ", f)
    # 4 + 2 T20s out of the 1st XI, all 4 of the T20 Shield: 33-10 = 23 innings, 230 + 80.
    check("runs and wickets lose the ten T20s and nothing else", f[1:] == (310, 62), str(f))
    # The ten, and the seven of 2019 CA counted that nobody holds a card for: its nine cannot be divided.
    check("matches lose the ten, and what CA alone claims for the T20-only season", f[0] == before[0] - 17, str(f))
    check("the board agrees with the profile", await board() == f, f"{await board()} {f}")
    seasons = await get(f"/players/{PLAYER['a']}/seasons")
    by_year = {s.get("year"): s for s in seasons}
    check("the 2015 row is 13 games (12 cards and the one CA claims)", (by_year.get(2015) or {}).get("matches") == 13,
          str((by_year.get(2015) or {}).get("matches")))
    check("a season whose only cards are T20s does not bring CA's whole total back",
          not (by_year.get(2019) or {}).get("matches"), str(by_year.get(2019)))
    check("a season CA only gives as a total still counts", (by_year.get(2020) or {}).get("matches") == 8)
    check("the season rows add up to the header", sum(s.get("matches") or 0 for s in seasons) == f[0]
          and sum(s.get("total_runs") or 0 for s in seasons) == f[1])
    lines = {x["label"]: (x["matches"], x["runs"], x["wickets"]) for x in d.get("left_out") or []}
    check("the T20s are on their own line", lines == {"T20 matches": (10, 100, 20)}, str(lines))
    check("the page can say what is left out",
          ((d.get("grade_scope") or {}).get("not_senior") or {}).get("formats") == ["t20"])
    mens = (await profile(categories="senior"))[0]
    check("Men's picked is the senior figure", mens == f, f"{mens} {f}")
    check("every grade type picked is the full career", (await profile(categories="all"))[0] == everything)
    check("T20 picked shows the T20s", (await profile(formats="t20"))[0] == t20)
    check("the grade picked shows its T20s", (await profile(grades="T20 Shield"))[0][1:] == (40, 8),
          str((await profile(grades="T20 Shield"))[0]))
    check("the second club has not moved", (await profile("b"))[0] == before and await board("b") == before)
    rec = await get(f"/records/{CLUBS['a']}")
    rec_b = await get(f"/records/{CLUBS['b']}")
    pick = lambda r: next((x.get("total_runs") or x.get("runs") for x in (r.get("batting") or {}).get("top_career_runs", [])  # noqa: E731
                           if "Allround" in str(x.get("player_name") or x.get("name"))), None)
    if pick(rec_b) is None:
        print("     records keys", {k: (list(v)[:12] if isinstance(v, dict) else type(v).__name__) for k, v in rec_b.items()})
    check("Records: most career runs", (pick(rec), pick(rec_b)) == (310, 410), f"{pick(rec)} {pick(rec_b)}")
    async def lab(k, **params):
        rows = (await get("/statlab/query", org_id=str(CLUBS[k]), target="player_career", sort_by="runs", **params)).get("rows", [])
        return next((r.get("runs") for r in rows if r.get("player_id") == str(PLAYER[k])), None)
    # StatLab does not count a season CA only gives as a total, so it starts 80 lower.
    check("StatLab leaves the same ten games out", (await lab("a"), await lab("b")) == (230, 330), str(await lab("a")))
    check("... and shows a named grade whole", await lab("a", grade_names="T20 Shield") == 40, str(await lab("a", grade_names="T20 Shield")))

    async def listed(k):
        got = await get("/games", org_id=str(CLUBS[k]), limit=100)
        return len(got if isinstance(got, list) else got.get("games", []))
    n, m = await listed("a"), await listed("b")
    # Club a's list also has the ten games of STEADY's.
    check("the match list still has every T20 the club played", n == m + 10 and m > 30, f"{n} {m}")

    print("\n-- a grade, and a competition")
    await setting(grade="Sunday XI")
    f, d = await profile()
    check("the flagged grade's five games are out", f == (before[0] - 5, 360, 72), str(f))
    check("... on their own line", [(x["label"], x["matches"]) for x in d.get("left_out") or []] == [("Sunday XI matches", 5)],
          str(d.get("left_out")))
    check("picking the grade shows it", (await profile(grades="Sunday XI"))[0][1:] == (50, 10))
    async with Session() as db:      # next season's row arrives from the sync with nothing on it
        sid = uuid.uuid4()
        db.add(Season(id=sid, organisation_id=CLUBS["a"], name="Summer 2021", year=2021))
        await db.flush()
        new = uuid.uuid4()
        db.add(Grade(id=new, season_id=sid, name="Sunday XI"))
        await db.flush()
        g = await game(db, new, date(2021, 1, 9), "One Day", CLUBS["a"], PLAYER["a"])
        await db.commit()
    check("a new season of the grade is out too", (await profile())[0] == f, str((await profile())[0]))
    async with Session() as db:
        for t in ("batting_innings", "bowling_spells"):
            await db.execute(text(f"DELETE FROM {t} WHERE game_id = :g"), {"g": g})
        await db.execute(text("DELETE FROM games WHERE id = :g"), {"g": g})
        await db.commit()
    await setting(comp=True)
    f, d = await profile()
    check("the flagged competition's six games are out", f == (before[0] - 6, 350, 70), str(f))
    named = (await profile(competitions=str(COMP["a"])))[0]
    check("picking the competition shows it", named[1:] == (60, 12), str(named))
    await setting(formats=["t20"], grade="Sunday XI", comp=True)
    f, d = await profile()
    check("all three together", f == (before[0] - 28, 200, 40), str(f))
    check("... with one line for T20s and one for the grades",
          [(x["label"], x["matches"]) for x in d.get("left_out") or []]
          == [("T20 matches", 10), ("Border Cup and Sunday XI matches", 11)], str(d.get("left_out")))

    print("\n-- milestones")
    await setting(formats=["t20"])
    s = await split(PLAYER["a"])
    sp = s.get("split") or {}
    check("the senior half leaves the T20s out", (sp.get("without_junior") or {}).get("runs") == 310, str(s))
    check("... and says so", sp.get("leaves_out") == "junior and T20", str(sp.get("leaves_out")))
    check("the headline is the profile's", s["totals"]["runs"] == 310 and s["counts"] == "without_junior", str(s))
    check("a player with nothing left out is not told about T20s, though CA's total runs past his cards",
          (await split(STEADY))["split"] is None, str(await split(STEADY)))
    check("a junior-only player still opens on his junior games", (await profile(pid=TEEN))[0][0] == 3)
    await default_categories(["senior", "junior", "womens", "masters", "mixed"])
    f, d = await profile()
    check("a club that counts juniors by default opens on the full career, T20s in", f == everything, f"{f} {everything}")
    mens = (await profile(categories="senior"))[0]
    check("... with Men's the senior figure", mens[1:] == (310, 62), str(mens))
    s = await split(PLAYER["a"])
    check("... and the milestone split under it", s["counts"] == "with_junior"
          and s["split"]["without_junior"]["runs"] == 310, str(s))
    await default_categories(None)
    text_ = notification_scan.milestone_split_body({"current": 310, "junior_split": {
        "with_junior": 480, "without_junior": 310, "leaves_out": "junior and T20"}})
    check("the email wording", text_ == "Currently on 310. 480 including junior and T20 matches, 310 excluding them.", text_)

    print("\n-- the reached email")
    async with Session() as db:
        sid, gid = uuid.uuid4(), uuid.uuid4()
        db.add(Season(id=sid, organisation_id=CLUBS["a"], name="Summer now", year=TODAY.year))
        await db.flush()
        db.add(Grade(id=gid, season_id=sid, name="1st XI"))
        db.add(PlayerSeasonStats(player_id=PLAYER["a"], season_id=sid, matches=0, runs=0, wickets=0))
        db.add(PlayerSeasonStats(player_id=STEADY, season_id=sid, matches=0, runs=0, wickets=0))
        await db.flush()
        # 62 senior wickets + 19 before the window + 20 inside it: 101, so the senior 100 falls now. The career
        # passed 100 a while ago; a stored 100 matches is dated now that the profile does not show.
        for days, wkts in ((60, 19), (3, 20)):
            g = await game(db, gid, TODAY - timedelta(days=days), "One Day", CLUBS["a"], PLAYER["a"])
            await db.flush()
            await db.execute(text("UPDATE bowling_spells SET wickets = :w WHERE game_id = :g"), {"w": wkts, "g": g})
        db.add(Milestone(player_id=PLAYER["a"], milestone_type="matches", milestone_value=50, detail="x",
                         achieved_at=TODAY - timedelta(days=2)))
        await db.commit()
    async with Session() as db:
        sent = [x["title"] for x in await notification_scan._src_milestone_achieved(db, CLUBS["a"], {})]
    print("    ", sent)
    check("reaching 100 on the senior figure is announced, and says what it leaves out",
          any("reached 100 career wickets (excluding junior and T20 matches)" in t for t in sent), str(sent))
    check("a 50 matches the profile does not show is not announced", not any("50 career matches" in t for t in sent), str(sent))
    await setting()
    async with Session() as db:
        sent = [x["title"] for x in await notification_scan._src_milestone_achieved(db, CLUBS["a"], {})]
    check("with nothing set the stored milestone is announced as it always was",
          sent == ["Allround, Al a reached 50 career matches"], str(sent))

    print("\n-- the routes that save it")
    await routes()

    print(f"\n{base.PASS} passed, {base.FAIL} failed")
    for x in base.FAILURES:
        print("  -", x)
    await base.engine.dispose()
    return 1 if base.FAIL else 0


async def routes() -> None:
    from fastapi import HTTPException
    from app.routers import admin, club_admin
    user = SimpleNamespace(id=UID, role="club_admin", is_superadmin=False)
    calls = []
    real, public_cache.schedule = public_cache.schedule, lambda org, reason="data", **kw: calls.append((str(org), reason, kw))
    try:
        async def patch(**body):
            async with Session() as db:
                club = await db.get(Organisation, CLUBS["a"])
                try:
                    await club_admin.patch_settings(club_admin.SettingsPatch(**body), db=db, current_user=user, club=club)
                    return 200
                except HTTPException as e:
                    return e.status_code

        async def stored():
            async with Session() as db:
                return (await db.execute(text("SELECT senior_excluded_formats FROM organisations WHERE id = :o"),
                                         {"o": CLUBS["a"]})).scalar()
        if not hasattr(club_admin, "SettingsPatch"):
            names = [n for n in dir(club_admin) if "ettings" in n]
            check("settings model found", False, str(names))
            return
        await patch(senior_excluded_formats=["t20", "junk"])
        check("Club Settings saves the match types and drops junk", await stored() == ["t20"], str(await stored()))
        check("... and asks for the kept pages to be made again, from scratch",
              calls and calls[-1] == (str(CLUBS["a"]), "senior_tally", {"reset": True}), str(calls))
        n = len(calls)
        await patch(select_show_age=True)
        check("another setting leaves it alone and rebuilds nothing", await stored() == ["t20"] and len(calls) == n)
        check("leaving out every match type is refused", await patch(senior_excluded_formats=["t20", "one_day", "two_day"]) == 422
              and await stored() == ["t20"])
        await patch(senior_excluded_formats=[])
        check("an empty list means they all count", await stored() is None)

        async def flag(value):
            async with Session() as db:
                club = await db.get(Organisation, CLUBS["a"])
                await admin.classify_grade(admin.GradeClassifyRequest(grade_name="Sunday XI", counts_senior=value),
                                           db=db, current_user=user, club=club)
            async with Session() as db:
                rows = await admin.list_grades_with_stats(str(CLUBS["a"]), db, user)
            return {r["grade_name"]: r.get("counts_senior") for r in rows}
        got = await flag(False)
        check("the grade switch saves and reads back", got.get("Sunday XI") is False and got.get("1st XI") is True, str(got))
        check("... and every season's row goes back on", (await flag(True)).get("Sunday XI") is True)
        setter = getattr(admin, "set_competition_counts_senior", None)
        if setter is None:
            check("the competition switch exists", False)
            return

        async def comp(cid, value):
            async with Session() as db:
                club = await db.get(Organisation, CLUBS["a"])
                try:
                    await setter(str(cid), admin.CompetitionCountsSenior(counts_senior=value), db=db, current_user=user, club=club)
                except HTTPException as e:
                    return e.status_code
                return [c["counts_senior"] for c in (await admin.list_club_competitions(db, user, club))["competitions"]]
        check("the competition switch saves and reads back", sorted(await comp(COMP["a"], False)) == [False, True])
        check("another club's competition is refused", await comp(COMP["b"], False) == 404)
    finally:
        public_cache.schedule = real


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
