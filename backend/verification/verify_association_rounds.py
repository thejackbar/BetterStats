"""BetterAssociation: saved association links, grades, weekends, and every round
reader taking a weekend, against a real Postgres.

Runs the SHIPPED route bodies in routers/association.py and the shipped services
(social_competition, performance_round, performance_season) with only Cricket
Australia stubbed, on a hand-built association:

  1st Grade (two-day)   W1 Sat 7 Nov + W2 Sat 14 Nov: ALPHA v BRAVO (round 1, finished on W2)
                        W3 Sat 21 Nov: CHARLIE v DELTA (round 2, upcoming)
  T20 Div 1             W1 Sat 7 Nov: ALPHA v CHARLIE (Round 1), BRAVO v DELTA (Round 2)  both finished
                        W2 Sat 14 Nov: ALPHA v DELTA (Round 2, the rest of it)          finished
                        W3 Sat 21 Nov: BRAVO v CHARLIE (Round 3)                       upcoming

So one Saturday holds two T20 rounds, one T20 round spans two weekends, and a
two-day game is a fixture on its first weekend and a result on its last.

Run:  DATABASE_URL=postgresql+asyncpg://postgres@/assoc_verify?host=/var/tmp/pgassoc/sock&port=5544 \\
      python verification/verify_association_rounds.py
A control run on the commit before this feature reports the new checks as FAIL
without crashing (no association router, no weekend reference).
"""
from __future__ import annotations

import asyncio
import os
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("SECRET_KEY", "verify-secret-key-for-tests-only")

from fastapi import HTTPException  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402

from app.models.db import Base, Organisation  # noqa: E402
from app.services import grassroots_scores_client as gr  # noqa: E402
from app.services import playhq_client as ph  # noqa: E402
from app.services import social_competition as sc  # noqa: E402

try:
    from app.routers import association as assoc  # noqa: E402
    from app.services.association_sources_ddl import STATEMENTS as SRC_DDL  # noqa: E402
except Exception:  # the control commit has neither
    assoc, SRC_DDL = None, []
from app.services.performance_ddl import STATEMENTS as POD_DDL  # noqa: E402
from app.services import performance_round as pr  # noqa: E402
from app.services import performance_season as pss  # noqa: E402

engine = create_async_engine(os.environ["DATABASE_URL"], echo=False)
Session = async_sessionmaker(engine, expire_on_commit=False)
PASS = FAIL = 0


def check(label, got, want=True):
    global PASS, FAIL
    if got == want:
        PASS += 1
        print(f"  ok   {label}")
    else:
        FAIL += 1
        print(f"  FAIL {label}: got {got!r}, want {want!r}")


def g(d, *path, default=None):
    for k in path:
        try:
            d = d[k]
        except (KeyError, IndexError, TypeError):
            return default
    return d


async def attempt(label, make):
    global FAIL
    try:
        return await make()
    except Exception as exc:  # noqa: BLE001
        FAIL += 1
        print(f"  FAIL {label}: raised {type(exc).__name__}: {str(exc)[:200]}")
        return None


async def status_of(make):
    try:
        await make()
    except HTTPException as e:
        return e.status_code
    except Exception as e:  # noqa: BLE001
        return f"raised {type(e).__name__}"
    return 200


# ── The stubbed association ───────────────────────────────────────────────────
ASSOC_ID = "93af5915-5c32-ec11-981f-501ac52e1666"
OTHER_ID = "11111111-2222-3333-4444-555555555555"  # Cricket Australia has no seasons for it
SEASON_NOW, SEASON_OLD = str(uuid.uuid4()), str(uuid.uuid4())
G1, T20 = str(uuid.uuid4()), str(uuid.uuid4())
R1, R2, TR1, TR2, TR3 = (str(uuid.uuid4()) for _ in range(5))
NAMES = ["Alpha", "Bravo", "Charlie", "Delta"]
TEAM = {(gid, n): (str(uuid.uuid4()), str(uuid.uuid4())) for gid in (G1, T20) for n in NAMES}
CLUB = {n: str(uuid.uuid4()) for n in NAMES}
PIDS: dict[str, str] = {}


def pid(name):
    return PIDS.setdefault(name, str(uuid.uuid4()))


def team(gid, n, home, players=None):
    tid, _ = TEAM[(gid, n)]
    t = {"id": tid, "displayName": f"{n} {'1st XI' if gid == G1 else 'T20'}", "isHome": home,
         "owningOrganisation": {"id": CLUB[n], "name": f"{n} Cricket Club", "logoUrl": f"https://res.cloudinary.com/playhq/{n.lower()}.png"}}
    if players is not None:
        t["players"] = [{"participantId": pid(p), "displayName": p} for p in players]
    return t


def item(gid, mid, rnd, rname, days, h, a, status, sid, result=""):
    return {"id": mid, "status": status, "statusId": sid, "resultText": result,
            "round": {"id": rnd, "name": rname},
            # Two-day games list their days in no reliable order: last day first here.
            "matchSchedule": [{"matchDay": i + 1, "startDateTime": f"{d}T12:30:00+08:00"} for i, d in enumerate(days)],
            "venue": {"name": f"{h} Oval"}, "teams": [team(gid, h, True), team(gid, a, False)]}


M_AB, F_CD = str(uuid.uuid4()), str(uuid.uuid4())
T_AC, T_BD, T_AD, F_BC = (str(uuid.uuid4()) for _ in range(4))
MATCHES = {
    G1: [
        item(G1, M_AB, R1, "Round 1", ["2026-11-14", "2026-11-07"], "Alpha", "Bravo", "COMPLETED", 3, "Alpha 1st XI won by 20 runs"),
        item(G1, F_CD, R2, "Round 2", ["2026-11-21"], "Charlie", "Delta", "UPCOMING", 0),
    ],
    T20: [
        item(T20, T_AC, TR1, "Round 1", ["2026-11-07"], "Alpha", "Charlie", "COMPLETED", 3, "Alpha T20 won by 5 runs"),
        item(T20, T_BD, TR2, "Round 2", ["2026-11-07"], "Bravo", "Delta", "COMPLETED", 3, "Delta T20 won by 4 wickets"),
        item(T20, T_AD, TR2, "Round 2", ["2026-11-14"], "Alpha", "Delta", "COMPLETED", 3, "Alpha T20 won by 9 runs"),
        item(T20, F_BC, TR3, "Round 3", ["2026-11-21"], "Bravo", "Charlie", "UPCOMING", 0),
    ],
}
GRADE_NAME = {G1: "1st Grade", T20: "Twenty20 Div 1"}


def bat(name, r, b):
    return {"participantId": pid(name), "playerShortName": name, "runsScored": r, "ballsFaced": b,
            "foursScored": 0, "sixesScored": 0, "dismissalType": "Bowled", "dismissalTypeId": 4, "dismissalText": "b: X"}


def bowl(name, o, r, w):
    return {"participantId": pid(name), "playerShortName": name, "oversBowled": o, "maidensBowled": 0,
            "runsConceded": r, "wicketsTaken": w}


def card(gid, mid, h, a, home_won, result, hb, ab):
    ht, at = TEAM[(gid, h)][0], TEAM[(gid, a)][0]
    m = next(x for x in MATCHES[gid] if x["id"] == mid)
    return {
        "id": mid, "grade": {"id": gid, "name": GRADE_NAME[gid]}, "round": m["round"], "matchSchedule": m["matchSchedule"],
        "matchSummary": {"resultText": result, "teams": [
            {"id": ht, "isHome": True, "isWinner": home_won, "resultType": "WON" if home_won else "LOST"},
            {"id": at, "isHome": False, "isWinner": not home_won, "resultType": "LOST" if home_won else "WON"}]},
        "teams": [team(gid, h, True, [hb, f"{h} Bowler {gid[:4]}"]), team(gid, a, False, [ab, f"{a} Bowler {gid[:4]}"])],
        "innings": [
            {"battingTeamId": ht, "runsScored": 150, "numberOfWicketsFallen": 6, "batting": [bat(hb, 70, 60)],
             "bowling": [bowl(f"{a} Bowler {gid[:4]}", 10, 40, 3)], "fielding": []},
            {"battingTeamId": at, "runsScored": 130, "numberOfWicketsFallen": 10, "batting": [bat(ab, 40, 50)],
             "bowling": [bowl(f"{h} Bowler {gid[:4]}", 10, 30, 4)], "fielding": []},
        ],
    }


CARDS = {
    M_AB: card(G1, M_AB, "Alpha", "Bravo", True, "Alpha 1st XI won by 20 runs", "Ann Alpha", "Bob Bravo"),
    T_AC: card(T20, T_AC, "Alpha", "Charlie", True, "Alpha T20 won by 5 runs", "Tia Alpha", "Cal Charlie"),
    T_BD: card(T20, T_BD, "Bravo", "Delta", False, "Delta T20 won by 4 wickets", "Ben Bravo", "Dee Delta"),
    T_AD: card(T20, T_AD, "Alpha", "Delta", True, "Alpha T20 won by 9 runs", "Tia Alpha", "Dan Delta"),
}
READS: list[str] = []


async def fake_grade_matches(grade_id, force=False):
    READS.append(grade_id)
    return [dict(m) for m in MATCHES.get(grade_id, [])]


async def fake_detail(match_id):
    for gid, ms in MATCHES.items():
        for m in ms:
            if m["id"] == match_id:
                return {**m, "grade": {"id": gid, "name": GRADE_NAME[gid]}}
    return None


async def fake_scorecard(match_id, *, force=False):
    return CARDS.get(match_id)


async def fake_ladder(grade_id):
    return {"ladders": []}


async def fake_seasons(org_id):
    if org_id != ASSOC_ID:
        return []
    return [{"id": SEASON_OLD, "name": "Summer 2025/26", "startDate": "2025-07-01T00:00:00", "isCurrentSeason": False},
            {"id": SEASON_NOW, "name": "Summer 2026/27", "startDate": "2026-07-01T00:00:00", "isCurrentSeason": True}]


async def fake_grades(org_id, season_id):
    if org_id != ASSOC_ID:
        return []
    if season_id == SEASON_OLD:
        return [{"id": str(uuid.UUID(int=7)), "name": "Old Grade"}]
    return [{"id": G1.upper(), "name": "1st Grade"}, {"id": T20, "name": "Twenty20 Div 1"}, {"id": T20, "name": "dup"}]


gr.get_grade_matches = fake_grade_matches
gr.get_match_detail = fake_detail
gr.get_match_scorecard = fake_scorecard
gr.get_grade_ladder = fake_ladder
ph.get_seasons = fake_seasons
ph.get_grades = fake_grades
try:
    from app.services import association_crests as _crest_lib  # noqa: E402

    async def _no_fetch(url, *, client=None):
        return None
    _crest_lib.fetch_logo = _no_fetch
except Exception:  # noqa: BLE001
    pass


def week_ref(gid, monday):
    # Written out, not built with the new helper, so the control run can send it too.
    return f"https://play.cricket.com.au/grade/{gid}?week={monday}"


W1, W2, W3 = "2026-11-02", "2026-11-09", "2026-11-16"
PAGE = f"https://play.cricket.com.au/club/perth-scorchers-women-s-league/{ASSOC_ID}?tab=grades"


class User:
    id = uuid.uuid4()


async def setup():
    async with engine.begin() as conn:
        await conn.execute(text("DROP SCHEMA public CASCADE"))
        await conn.execute(text("CREATE SCHEMA public"))
        await conn.run_sync(Base.metadata.create_all)
        await conn.execute(text("ALTER TABLE organisations ADD COLUMN IF NOT EXISTS workspace_kind TEXT"))
        for stmt in POD_DDL + SRC_DDL + SRC_DDL:  # the lifespan re-runs it on every boot: idempotent
            await conn.execute(text(stmt))
        await conn.execute(text("""
            CREATE TABLE IF NOT EXISTS association_crests (
                workspace_id UUID NOT NULL, ca_org_id TEXT NOT NULL, name TEXT, src_url TEXT,
                original_png BYTEA, cleaned_png BYTEA, uploaded_png BYTEA,
                use_cleaned BOOLEAN NOT NULL DEFAULT TRUE, colour TEXT, colour2 TEXT,
                colour_by_hand BOOLEAN NOT NULL DEFAULT FALSE, version TEXT, uploaded_by UUID,
                uploaded_at TIMESTAMPTZ, created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                cut_style TEXT NOT NULL DEFAULT 'auto', clean_version INTEGER NOT NULL DEFAULT 1,
                PRIMARY KEY (workspace_id, ca_org_id))
        """))


async def make_org(db, name, kind):
    oid = uuid.uuid4()
    await db.execute(text(
        "INSERT INTO organisations (id, name, short_name, is_active, workspace_kind, module_overrides, tier, "
        "subscription_status) VALUES (:id, :n, :n, false, :k, '[\"socials\"]', 'good', 'active')"),
        {"id": oid, "n": name, "k": kind})
    await db.commit()
    return await db.get(Organisation, oid)


async def main():
    await setup()
    async with Session() as db:
        ws = await make_org(db, "Scorchers Socials", "association")
        ws2 = await make_org(db, "Coast Socials", "association")
        club = await make_org(db, "Alpha Cricket Club", None)
        user = User()

        print("\n[gate] association workspaces only")
        from app.routers.performance import require_association
        check("a club is refused BetterAssociation (404)", await status_of(lambda: require_association(club)), 404)
        deps = [getattr(d.dependency, "__name__", "") for d in getattr(getattr(assoc, "router", None), "dependencies", [])]
        check("every association route sits behind the workspace gate", "require_association" in deps)

        print("\n[sources] save an association page once")
        SourceIn = getattr(assoc, "SourceIn", None)
        row = await attempt("save", lambda: assoc.add_source(SourceIn(url=PAGE), db, ws, user)) if assoc else None
        check("saved with its Cricket Australia id", g(row, "ca_org_id"), ASSOC_ID)
        check("named from the page's address", g(row, "name"), "Perth Scorchers Women's League")
        again = await attempt("save again", lambda: assoc.add_source(SourceIn(url=PAGE.upper().replace("HTTPS://PLAY.CRICKET.COM.AU", "https://play.cricket.com.au")), db, ws, user)) if assoc else None
        check("the same association again returns the saved row", (g(again, "id"), g(again, "existing")), (g(row, "id"), True))
        check("a match link is refused as an association page",
              await status_of(lambda: assoc.add_source(SourceIn(url=f"https://play.cricket.com.au/match/{ASSOC_ID}"), db, ws, user)) if assoc else None, 422)
        check("an id with no seasons is refused, not saved",
              await status_of(lambda: assoc.add_source(SourceIn(url=f"https://play.cricket.com.au/club/x/{OTHER_ID}"), db, ws, user)) if assoc else None, 422)
        listed = await attempt("list", lambda: assoc.list_sources(db, ws)) if assoc else None
        check("one saved association", len(g(listed, "sources", default=[])), 1)
        other = await attempt("other workspace list", lambda: assoc.list_sources(db, ws2)) if assoc else None
        check("another workspace cannot see it", g(other, "sources"), [])
        sid = g(row, "id", default=str(uuid.uuid4()))
        check("another workspace cannot read its grades",
              await status_of(lambda: assoc.source_grades(sid, "", db, ws2)) if assoc else None, 404)

        Patch = getattr(assoc, "SourcePatch", None)
        p1 = await attempt("rename", lambda: assoc.update_source(sid, Patch(name="PSWL"), db, ws)) if assoc else None
        check("renamed", g(p1, "name"), "PSWL")
        p2 = await attempt("tick grades", lambda: assoc.update_source(sid, Patch(grade_picks=[T20.upper()]), db, ws)) if assoc else None
        check("ticked grades kept, lower case", g(p2, "grade_picks"), [T20])
        check("an absent name is left alone", g(p2, "name"), "PSWL")
        p3 = await attempt("clear ticks", lambda: assoc.update_source(sid, Patch(grade_picks=[]), db, ws)) if assoc else None
        check("an empty list clears the ticks (every grade)", g(p3, "grade_picks"), [])
        check("a blank name is refused", await status_of(lambda: assoc.update_source(sid, Patch(name="  "), db, ws)) if assoc else None, 422)

        print("\n[grades] the association's grades for a season")
        gd = await attempt("grades", lambda: assoc.source_grades(sid, "", db, ws)) if assoc else None
        check("current season picked by default", g(gd, "season_id"), SEASON_NOW)
        check("seasons newest first", [s["id"] for s in g(gd, "seasons", default=[])], [SEASON_NOW, SEASON_OLD])
        check("grades lower-cased and de-duplicated", [x["id"] for x in g(gd, "grades", default=[])], [G1, T20])
        old = await attempt("old season", lambda: assoc.source_grades(sid, SEASON_OLD, db, ws)) if assoc else None
        check("a named season reads that season", [x["name"] for x in g(old, "grades", default=[])], ["Old Grade"])

        print("\n[weeks] the weekends the ticked grades play")
        READS.clear()
        wk = await attempt("weeks", lambda: assoc.grade_weeks(f"{G1},{T20}", "2026-11-13")) if assoc else None
        weeks = {w["week"]: w for w in g(wk, "weeks", default=[])}
        check("three weekends, Monday keyed", sorted(weeks), [W1, W2, W3])
        check("known by the Saturday", g(weeks, W1, "label"), "Sat 7 Nov")
        check("two-day game is a fixture on its first weekend",
              (g(weeks, W1, "grades", G1, "fixtures"), g(weeks, W2, "grades", G1, "fixtures")), (1, 0))
        check("and a result on its last", (g(weeks, W1, "grades", G1, "results"), g(weeks, W2, "grades", G1, "results")), (0, 1))
        check("one T20 Saturday holds two rounds", g(weeks, W1, "grades", T20, "round"), "Rounds 1 & 2")
        check("on a Friday the results default is last weekend", g(wk, "last_week"), W1)
        check("and the fixtures default is the coming one", g(wk, "next_week"), W3)
        wk_sat = await attempt("weeks on Saturday", lambda: assoc.grade_weeks(f"{G1},{T20}", "2026-11-14")) if assoc else None
        check("from Saturday the results move on", g(wk_sat, "last_week"), W2)
        check("each grade read once a call", sorted(READS[:2]), sorted([G1, T20]))
        bad = await attempt("weeks with junk", lambda: assoc.grade_weeks(f"nope,{G1}", "2026-11-13")) if assoc else None
        check("a non-id is ignored, not sent to Cricket Australia", "nope" in READS, False)
        check("and the rest still answers", len(g(bad, "weeks", default=[])), 3)
        check("too many grades are refused",
              await status_of(lambda: assoc.grade_weeks(",".join(str(uuid.uuid4()) for _ in range(41)), "")) if assoc else None, 422)

        print("\n[resolve] every reader takes a weekend")
        err, ctx = await sc.resolve_round(week_ref(T20, W1), want="done")
        check("T20 weekend 1: both rounds' matches", sorted(m["id"] for m in (ctx or {}).get("matches", [])), sorted([T_AC, T_BD]))
        check("named for both rounds", g(ctx, "round_name"), "Rounds 1 & 2")
        err, ctx = await sc.resolve_round(week_ref(T20, W2), want="done")
        check("T20 weekend 2: the rest of round 2 only", [m["id"] for m in (ctx or {}).get("matches", [])], [T_AD])
        err, ctx = await sc.resolve_round(week_ref(G1, W1), want="ahead")
        check("fixtures place the two-day game on its first weekend", [m["id"] for m in (ctx or {}).get("matches", [])], [M_AB])
        err, ctx = await sc.resolve_round(week_ref(G1, W1), want="done")
        check("results do not (it had not finished)", g(err, "kind"), "no_results")
        err, ctx = await sc.resolve_round(week_ref(G1, "2026-11-11"), want="done")
        check("results place it on its last weekend (any day of the week names it)", [m["id"] for m in (ctx or {}).get("matches", [])], [M_AB])
        err, ctx = await sc.resolve_round(f"https://play.cricket.com.au/grade/{T20}?roundId={TR2}", want="done")
        check("a round id still reads the whole round across weekends", sorted(m["id"] for m in (ctx or {}).get("matches", [])), sorted([T_BD, T_AD]))

        fx = await attempt("fixtures", lambda: sc.competition_fixtures(db, ws, week_ref(T20, W3)))
        check("fixtures from a weekend reference", [r.get("grade") for r in g(fx, "dates", 0, "fixtures", default=[])], ["BRAVO"])
        rs = await attempt("results", lambda: sc.competition_results(db, ws, week_ref(T20, W1)))
        check("results from a weekend reference", len(g(rs, "dates", 0, "results", default=[])), 2)

        print("\n[team of the week] several grades pool into one team")
        one = await attempt("totw one grade", lambda: sc.competition_totw(db, ws, week_ref(T20, W1)))
        check("one grade is as before: named for its grade", (g(one, "grade"), g(one, "comp")), ("Twenty20 Div 1", "TWENTY20 DIV 1"))
        both = await attempt("totw two grades", lambda: sc.competition_totw(db, ws, f"{week_ref(T20, W1)} {week_ref(G1, '2026-11-11')}"))
        names = {p.get("first", "") + " " + p.get("last", "") for p in g(both, "players", default=[])} | {p.get("short", "") for p in g(both, "players", default=[])}
        check("both grades' players in the pool", any("Ann" in n for n in names) and any("Cal" in n for n in names))
        check("pooled: names no one grade", (g(both, "grade"), g(both, "comp")), ("Twenty20 Div 1, 1st Grade", ""))
        check("three matches counted", g(both, "matches"), 3)
        part = await attempt("totw one grade idle", lambda: sc.competition_totw(db, ws, f"{week_ref(T20, W1)} {week_ref(G1, W1)}"))
        check("a grade with nothing that weekend is skipped, not fatal", g(part, "kind"), "round")

        print("\n[tracker] a weekend pull")
        pull = await attempt("tracker pull T20 W1", lambda: pr.pull_competition(db, ws, week_ref(T20, W1)))
        check("two results", len(g(pull, "results", default=[])), 2)
        check("carries its week and match ids", (g(pull, "week"), sorted(g(pull, "match_ids", default=[]))), (W1, sorted([T_AC, T_BD])))
        nxt = g(pull, "next_round", default={})
        check("next round is the next weekend's matches, whatever round", [f.get("match_id") for f in nxt.get("fixtures") or []], [T_AD])
        check("named for that weekend", nxt.get("round"), "Round 2")
        all_t20 = MATCHES[T20]

        def latest(*a):
            try:
                return pss._latest(*a)
            except Exception as exc:  # the previous signature takes no match ids
                return f"error: {type(exc).__name__}"

        check("W1 is not the latest: W2 finished after it",
              latest(all_t20, g(pull, "round_id"), "2026-11-07", g(pull, "match_ids")), False)
        check("W2 is the latest, though its round also played on W1",
              latest(all_t20, TR2, "2026-11-14", [T_AD]), True)

        print("\n[archive] taken off the list, never deleted")
        ok = await attempt("archive", lambda: assoc.archive_source(sid, db, ws)) if assoc else None
        check("archived", g(ok, "ok"), True)
        listed = await attempt("list after", lambda: assoc.list_sources(db, ws)) if assoc else None
        check("off the list", g(listed, "sources"), [])
        kept = (await db.execute(text("SELECT COUNT(*) FROM association_sources WHERE id = CAST(:i AS uuid)"), {"i": sid})).scalar() if SRC_DDL else 0
        check("the row is kept", kept, 1)
        again2 = await attempt("save after archive", lambda: assoc.add_source(SourceIn(url=PAGE), db, ws, user)) if assoc else None
        check("saving it again makes a fresh row", bool(g(again2, "id")) and g(again2, "id") != sid)

    print(f"\n{PASS} passed, {FAIL} failed")
    await engine.dispose()
    sys.exit(1 if FAIL else 0)


asyncio.run(main())
