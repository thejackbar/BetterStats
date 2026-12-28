"""BetterAssociation player spotlight against a real Postgres.

Runs the SHIPPED route bodies in routers/association.py (clubs, a club's players,
one player) and the shipped services (association_players, performance_season,
ca_player_stats) with Cricket Australia stubbed at the HTTP layer, so the paging
and the URLs the services build are exercised too.

The association:
  1st Grade   ALPHA v BRAVO
  T20 Div 1   ALPHA v CHARLIE
DELTA has records on play.cricket.com.au but no side in the association.

ALPHA's record holds Sam Smith twice (S1 and "Samuel Smith" S2: one person with
two profiles) and Ben Jones. Sam also played a season for BRAVO (S3, a second
profile), and for CHARLIE under his own profile S1: Cricket Australia's
participant id is the person's, whichever club they play for. CHARLIE also has
"S Smith" (could be him) and "Steve Smith" (is not). BRAVO holds Cricket
Australia's redacted-participant id under the name "Sam Smith": never a match.
DELTA (outside the association) holds S1 too and is never read.

Run:  DATABASE_URL=postgresql+asyncpg://postgres@/assoc_verify?host=<sock>&port=5544 \\
      python verification/verify_association_players.py
A control run on the commit before this feature reports the new checks as FAIL
without crashing (no player routes, no full career record).
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import uuid
from pathlib import Path
from urllib.parse import urlparse, parse_qs

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("SECRET_KEY", "verify-secret-key-for-tests-only")

import httpx  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402

from app.models.db import Base, Organisation  # noqa: E402
from app.services import grassroots_scores_client as gr  # noqa: E402
from app.services import playhq_client as ph  # noqa: E402
from app.services import performance_season as pss  # noqa: E402
from app.services.performance_ddl import STATEMENTS as POD_DDL  # noqa: E402
from app.services.association_sources_ddl import STATEMENTS as SRC_DDL  # noqa: E402
from app.routers import association as assoc  # noqa: E402

try:
    from app.services import association_players as ap  # noqa: E402
except Exception:  # the control commit has none
    ap = None
try:
    from app.services import ca_player_stats as cps  # noqa: E402
except Exception:
    cps = None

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


async def call(label, make):
    """(status, body): 200 and the body, an HTTPException's code, or 'missing'
    when the route does not exist (the control run)."""
    global FAIL
    try:
        return 200, await make()
    except HTTPException as e:
        return e.status_code, None
    except Exception as exc:  # noqa: BLE001
        FAIL += 1
        print(f"  FAIL {label}: raised {type(exc).__name__}: {str(exc)[:200]}"); import os, traceback; os.environ.get("VERBOSE") and traceback.print_exc()
        return "raised", None


def route(name):
    fn = getattr(assoc, name, None)
    if fn is None:
        async def missing(*a, **k):
            raise RuntimeError(f"no route {name}")
        return missing
    return fn


# ── The stubbed association ───────────────────────────────────────────────────
ASSOC_ID = "93af5915-5c32-ec11-981f-501ac52e1666"
SEASON_NOW = str(uuid.uuid4())
G1, T20 = str(uuid.uuid4()), str(uuid.uuid4())
CLUB = {n: str(uuid.uuid4()) for n in ("Alpha", "Bravo", "Charlie", "Delta")}
S1, S2, S3, B1, C1 = (str(uuid.uuid4()) for _ in range(5))
C_S, C_STEVE = str(uuid.uuid4()), str(uuid.uuid4())
REDACTED = "00000000-0000-0000-0000-000000000001"
A_PREM, A_T20, A_OLD, B_PREM = (str(uuid.uuid4()) for _ in range(4))


def team(n, home, gid):
    return {"id": f"{gid[:8]}-{n}", "displayName": f"{n} {'1st XI' if gid == G1 else 'T20'}", "isHome": home,
            "owningOrganisation": {"id": CLUB[n], "name": f"{n} Cricket Club", "logoUrl": f"https://cdn.example/{n}.png"}}


MATCHES = {
    G1: [{"id": "m1", "statusId": 3, "round": {"id": "r1", "name": "Round 1"},
          "teams": [team("Alpha", True, G1), team("Bravo", False, G1)]}],
    T20: [{"id": "m2", "statusId": 3, "round": {"id": "r2", "name": "Round 1"},
           "teams": [team("Alpha", True, T20), team("Charlie", False, T20)]}],
}


async def fake_grade_matches(grade_id, *, force=False):
    return MATCHES.get(grade_id.lower(), [])


async def fake_seasons(org_id):
    if org_id == ASSOC_ID:
        return [{"id": SEASON_NOW, "name": "2025/26", "startDate": "2025-09-01T00:00:00", "isCurrentSeason": True}]
    if org_id == CLUB["Alpha"]:
        return [{"id": A_PREM, "name": "Premier 2025/26", "startDate": "2025-09-20T00:00:00"},
                {"id": A_T20, "name": "T20 Bash 2026", "startDate": "2026-01-10T00:00:00"},
                {"id": A_OLD, "name": "Premier 2024/25", "startDate": "2024-09-21T00:00:00"}]
    if org_id == CLUB["Bravo"]:
        return [{"id": B_PREM, "name": "Premier 2025/26", "startDate": "2025-09-20T00:00:00"}]
    return []


async def fake_grades(org_id, season_id):
    return [{"id": G1, "name": "1st Grade"}, {"id": T20, "name": "T20 Div 1"}] if org_id == ASSOC_ID else []


gr.get_grade_matches = fake_grade_matches
ph.get_seasons = fake_seasons
ph.get_grades = fake_grades
try:
    from app.services import association_crests as _crest_lib  # noqa: E402

    async def _no_fetch(url, *, client=None):
        return None
    _crest_lib.fetch_logo = _no_fetch
except Exception:  # noqa: BLE001
    pass


def bat(pid, name, club, m, inns, runs, no, bf, hs, hs_no=False, f50=0, h100=0, fours=None, sixes=None):
    return {"id": pid, "name": name, "organisation": {"id": CLUB[club], "name": f"{club} Cricket Club"},
            "statistics": {"matches": m, "battingInnings": inns, "battingAggregate": runs, "battingNotOuts": no,
                           "battingBallsFaced": bf, "battingHighScore": hs, "isBattingHSNotOut": hs_no,
                           "batting50s": f50, "batting100s": h100, "battingFours": fours, "battingSixes": sixes}}


def bowl(pid, name, club, m, balls, wk, runs, best, fivefors=0):
    return {"id": pid, "name": name, "organisation": {"id": CLUB[club], "name": f"{club} Cricket Club"},
            "statistics": {"matches": m, "bowlingInnings": m, "bowlingBalls": balls, "bowlingWickets": wk,
                           "bowlingRuns": runs, "bowlingBestInnings": best, "bowling5WIs": fivefors, "bowlingMaidens": 3}}


def fld(pid, name, club, m, ct):
    return {"id": pid, "name": name, "organisation": {"id": CLUB[club], "name": f"{club} Cricket Club"},
            "statistics": {"matches": m, "fieldingTotalCatches": ct, "fieldingStumpings": 0, "fieldingRunOuts": 1}}


# Club careers (no season id). 120 extra Alpha players make the list page twice.
FILLER = [bat(str(uuid.uuid4()), f"Filler, Player{i}", "Alpha", 1, 1, i, 0, 10, i) for i in range(120)]
CAREER = {
    "Alpha": {"batting": [bat(S1, "Smith, Sam", "Alpha", 50, 48, 1200, 5, 1500, 88, True, 6, 0, 100, 20),
                          bat(S2, "Smith, Samuel", "Alpha", 10, 10, 300, 1, 0, 102, False, 1, 1, 200, 0),
                          bat(B1, "Jones, Ben", "Alpha", 3, 2, 14, 2, 20, 9, True)] + FILLER,
              "bowling": [bowl(S1, "Smith, Sam", "Alpha", 50, 600, 30, 540, "4-22"),
                          bowl(S2, "Smith, Samuel", "Alpha", 10, 120, 8, 150, "5-20", 1)],
              "fielding": [fld(S1, "Smith, Sam", "Alpha", 50, 21), fld(S2, "Smith, Samuel", "Alpha", 10, 4)]},
    "Bravo": {"batting": [bat(S3, "Smith, Sam", "Bravo", 8, 8, 160, 0, 200, 61, False, 1),
                          bat(REDACTED, "Smith, Sam", "Bravo", 40, 40, 900, 0, 1000, 80)],
              "bowling": [], "fielding": [fld(S3, "Smith, Sam", "Bravo", 8, 2)]},
    "Charlie": {"batting": [bat(C1, "Chase, Cal", "Charlie", 5, 5, 99, 0, 120, 40),
                            bat(S1, "Smith, Sam", "Charlie", 4, 4, 70, 1, 80, 33),
                            bat(C_S, "Smith, S", "Charlie", 2, 2, 11, 0, 15, 8),
                            bat(C_STEVE, "Smith, Steve", "Charlie", 9, 9, 150, 0, 160, 45)],
                "bowling": [bowl(S1, "Smith, Sam", "Charlie", 4, 48, 3, 40, "2-10")], "fielding": []},
    "Delta": {"batting": [bat(S1, "Smith, Sam", "Delta", 30, 30, 700, 0, 800, 90)], "bowling": [], "fielding": []},
}
# Club seasons (with a season id).
SEASON_STATS = {
    A_PREM: {"batting": [bat(S1, "Smith, Sam", "Alpha", 8, 8, 300, 1, 350, 77)], "bowling": [], "fielding": []},
    A_T20: {"batting": [bat(S2, "Smith, Samuel", "Alpha", 4, 4, 50, 0, 40, 30)], "bowling": [], "fielding": []},
    A_OLD: {"batting": [bat(S1, "Smith, Sam", "Alpha", 9, 9, 250, 0, 300, 70)], "bowling": [], "fielding": []},
    B_PREM: {"batting": [bat(S3, "Smith, Sam", "Bravo", 6, 6, 80, 0, 100, 33)], "bowling": [], "fielding": []},
}
# This season in the grades.
GRADE_STATS = {
    G1: {"batting": [bat(S1, "Smith, Sam", "Alpha", 3, 3, 120, 0, 140, 60), bat(S3, "Smith, Sam", "Bravo", 2, 2, 40, 0, 50, 30)],
         "bowling": [], "fielding": []},
    T20: {"batting": [bat(B1, "Jones, Ben", "Alpha", 1, 1, 9, 1, 8, 9, True), bat(C1, "Chase, Cal", "Charlie", 1, 1, 22, 0, 20, 22)],
          "bowling": [], "fielding": []},
}
REQUESTS: list[str] = []


def handler(request: httpx.Request) -> httpx.Response:
    url = str(request.url)
    REQUESTS.append(url)
    path = urlparse(url).path
    q = parse_qs(urlparse(url).query)
    offset = int((q.get("offset") or ["1"])[0])
    kind = path.rsplit("/", 1)[-1].replace("-statistics", "")
    rows = []
    if "/participants/grades/" in path:
        gid = path.split("/participants/grades/")[1].split("/")[0]
        rows = GRADE_STATS.get(gid, {}).get(kind, [])
        page = rows[offset - 1: offset - 1 + 100]
        return httpx.Response(200, json=page)
    if "/participants/organisations/" in path:
        org = path.split("/participants/organisations/")[1].split("/")[0]
        club = next((n for n, i in CLUB.items() if i == org), None)
        sid = (q.get("seasonId") or [None])[0]
        rows = (SEASON_STATS.get(sid, {}) if sid else CAREER.get(club, {})).get(kind, [])
        page = rows[offset - 1: offset - 1 + 100]
        return httpx.Response(200, json={"participants": page})
    return httpx.Response(404)


_Real = httpx.AsyncClient


class _Stub(_Real):
    def __init__(self, *a, **k):
        k["transport"] = httpx.MockTransport(handler)
        super().__init__(*a, **k)


httpx.AsyncClient = _Stub
pss.CAREER_PAGE_PAUSE = 0


async def setup():
    async with engine.begin() as conn:
        await conn.execute(text("DROP SCHEMA public CASCADE"))
        await conn.execute(text("CREATE SCHEMA public"))
        await conn.run_sync(Base.metadata.create_all)
        await conn.execute(text("ALTER TABLE organisations ADD COLUMN IF NOT EXISTS workspace_kind TEXT"))
        for stmt in POD_DDL + SRC_DDL:
            await conn.execute(text(stmt))
        # main.py lifespan's merge_logs, column for column, so a merge written by
        # mistake would be counted.
        await conn.execute(text("""
            CREATE TABLE IF NOT EXISTS merge_logs (
                id SERIAL PRIMARY KEY, merged_at TIMESTAMPTZ DEFAULT NOW(), org_id UUID,
                keep_player_id UUID, keep_player_name TEXT, removed_player_id UUID, removed_player_name TEXT,
                removed_player_playhq_id TEXT, keep_original_playhq_id TEXT,
                moved_season_stat_ids JSONB DEFAULT '[]', batting_innings_ids JSONB DEFAULT '[]',
                bowling_spell_ids JSONB DEFAULT '[]', fielding_stat_ids JSONB DEFAULT '[]',
                fall_of_wicket_ids JSONB DEFAULT '[]', batter1_partnership_ids JSONB DEFAULT '[]',
                batter2_partnership_ids JSONB DEFAULT '[]', milestone_ids JSONB DEFAULT '[]',
                bowler_wicket_ids JSONB DEFAULT '[]', fielder_wicket_ids JSONB DEFAULT '[]',
                grade_stat_ids JSONB DEFAULT '[]', appearance_game_ids JSONB DEFAULT '[]',
                undone_at TIMESTAMPTZ, imported_stat_ids JSONB DEFAULT '[]')
        """))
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


async def wait_careers(db, club_ids, timeout=10.0):
    for _ in range(int(timeout * 20)):
        rows = (await db.execute(text(
            "SELECT status FROM ca_club_careers WHERE ca_org_id = ANY(CAST(:ids AS text[]))"),
            {"ids": club_ids})).scalars().all()
        if len(rows) == len(club_ids) and all(s in ("ready", "error", "stopped") for s in rows):
            return True
        await asyncio.sleep(0.05)
    return False


async def counts(db, keep):
    """Rows in the clubs' own player tables. A table this schema lacks reads
    None; the rollback that costs is undone for ``keep`` (session_safety)."""
    from app.services.session_safety import rollback_keeping
    out = {}
    for t in ("players", "merge_logs", "player_season_stats"):
        try:
            out[t] = (await db.execute(text(f"SELECT COUNT(*) FROM {t}"))).scalar()
        except Exception:  # noqa: BLE001
            await rollback_keeping(db, keep)
            out[t] = None
    return out


async def main():
    await setup()
    async with Session() as db:
        ws = await make_org(db, "Scorchers Socials", "association")
        await db.execute(text(
            "INSERT INTO association_sources (id, organisation_id, ca_org_id, name, url) "
            "VALUES (:id, :org, :ca, 'Scorchers League', 'x')"), {"id": uuid.uuid4(), "org": ws.id, "ca": ASSOC_ID})
        await db.commit()
        before = await counts(db, ws)
        A, B, C, D = CLUB["Alpha"], CLUB["Bravo"], CLUB["Charlie"], CLUB["Delta"]

        print("\n[clubs] every club with a side in the association")
        st, clubs = await call("clubs", lambda: route("association_clubs")(db, ws))
        names = [c["short"] for c in g(clubs, "clubs", default=[]) or []]
        check("the route answers", st, 200)
        check("Alpha, Bravo and Charlie, by name", names, ["Alpha", "Bravo", "Charlie"])
        check("Delta has no side in the association and is not listed", "Delta" in names, False)
        alpha = next((c for c in g(clubs, "clubs", default=[]) or [] if c["id"] == A), {})
        check("Alpha plays in both grades", sorted(x["name"] for x in alpha.get("grades") or []), ["1st Grade", "T20 Div 1"])
        check("each club carries a crest", bool(alpha.get("logo")), True)

        print("\n[club players] career from the club record, this season from the grades")
        st, first = await call("players", lambda: route("club_players")(A, db, ws))
        check("the route answers", st, 200)
        check("the first read starts the career read and says so", g(first, "career", "status"), "pending")
        pids = {p["pid"] for p in g(first, "players", default=[]) or []}
        check("while it reads, this season's players are already listed", {S1, B1} <= pids, True)
        check("a Bravo player is not on Alpha's list", S3 in pids, False)
        check("the career read finishes in the background", await wait_careers(db, [A]), True)
        st, ready = await call("players again", lambda: route("club_players")(A, db, ws))
        rows = {p["pid"]: p for p in g(ready, "players", default=[]) or []}
        check("the career read is ready", g(ready, "career", "status"), "ready")
        check("every player the club ever had (paged past 100)", len(rows), 123)
        check("Sam Smith's career matches", g(rows, S1, "career", "matches"), 50)
        check("this season's players come first", g(ready, "players", 0, "pid") in (S1, B1), True)
        check("Sam's 1st Grade season is on his row", g(rows, S1, "season", 0, "runs"), 120)
        sim = g(ready, "similar", default=[]) or []
        check("Sam and Samuel Smith are named as possibly one person", any(set(x["pids"]) == {S1, S2} for x in sim), True)
        check("Ben Jones is not flagged", any(B1 in x["pids"] for x in sim), False)
        st, _ = await call("outsider", lambda: route("club_players")(D, db, ws))
        check("a club outside the association is refused (404)", st, 404)
        check("and nothing is asked of Cricket Australia about it", any(D in u for u in REQUESTS), False)

        print("\n[player] one profile")
        st, one = await call("player", lambda: route("association_player")(f"{A}:{S1}", "", db, ws))
        check("the route answers", st, 200)
        check("named from the record", g(one, "name"), "Sam Smith")
        check("not merged", g(one, "merged"), False)
        check("career runs", g(one, "career", "total", "runs"), 1200)
        check("batting average worked out on read (1200 / 43)", g(one, "career", "total", "bat_avg"), 27.91)
        check("strike rate from balls faced", g(one, "career", "total", "bat_sr"), 80.0)
        check("high score keeps its not out", g(one, "career", "total", "hs_text"), "88*")
        check("economy from balls bowled (540 * 6 / 600)", g(one, "career", "total", "econ"), 5.4)
        check("overs as cricket overs", g(one, "career", "total", "overs"), "100")
        check("cricket years the club holds, newest first", g(one, "years"), ["2025-26", "2024-25"])
        check("the lens is named", "play.cricket.com.au" in (g(one, "career", "lens") or ""), True)

        print("\n[merge] two profiles read as one, nothing written")
        st, two = await call("merge", lambda: route("association_player")(f"{A}:{S1},{A}:{S2}", "2025-26", db, ws))
        check("merged", g(two, "merged"), True)
        check("matches added (50 + 10)", g(two, "career", "total", "matches"), 60)
        check("runs added (1200 + 300)", g(two, "career", "total", "runs"), 1500)
        check("the higher high score wins (102 over 88*)", g(two, "career", "total", "hs_text"), "102")
        check("the better best bowling wins (5/20 over 4/22)", g(two, "career", "total", "best_text"), "5/20")
        check("hundreds added", g(two, "career", "total", "hundreds"), 1)
        check("a strike rate is left out when one profile's runs have no balls faced",
              g(two, "career", "total", "bat_sr"), None)
        check("each profile is still shown on its own", [p["career"]["runs"] for p in g(two, "profiles", default=[])], [1200, 300])
        rows_ = g(two, "season", "rows", default=[]) or []
        check("the year reads both of the club's seasons in it", sorted(r["season"] for r in rows_), ["Premier 2025/26", "T20 Bash 2026"])
        check("the year's total (300 + 50)", g(two, "season", "total", "runs"), 350)
        check("an older season stays out of the year", any(r["season_id"] == A_OLD for r in rows_), False)
        check("the clubs' player tables exist here, so the next check can see a write",
              {k: v is not None for k, v in before.items()}, {"players": True, "merge_logs": True, "player_season_stats": True})
        check("the clubs' own records are not written to", await counts(db, ws), before)
        held = (await db.execute(text("SELECT data FROM ca_club_careers WHERE ca_org_id = :a"), {"a": A})).scalar()
        data = held if isinstance(held, dict) else json.loads(held or "{}")
        check("the career cache still holds both profiles apart", (S1 in data, S2 in data), (True, True))

        print("\n[merge across clubs] Sam at Alpha and at Bravo")
        st, x = await call("cross", lambda: route("association_player")(f"{A}:{S1},{B}:{S3}", "2025-26", db, ws))
        if g(x, "career", "status") == "pending":
            await wait_careers(db, [A, B])
            st, x = await call("cross again", lambda: route("association_player")(f"{A}:{S1},{B}:{S3}", "2025-26", db, ws))
        check("career across both clubs (1200 + 160)", g(x, "career", "total", "runs"), 1360)
        check("the year across both clubs (300 + 80)", g(x, "season", "total", "runs"), 380)
        check("each season row names its club", sorted(r["club"] for r in g(x, "season", "rows", default=[]) or []), ["Alpha", "Bravo"])

        print("\n[other clubs] the player at the association's other clubs")
        el = route("association_player_elsewhere")
        asked_c = lambda: sum(1 for u in REQUESTS if f"organisations/{C}/" in u and "seasonId" not in u)
        before_c = asked_c()
        st, e0 = await call("elsewhere", lambda: el(f"{A}:{S1}", False, db, ws))
        check("the route answers", st, 200)
        check("it covers the association's three clubs", g(e0, "clubs", "total"), 3)
        check("Alpha and Bravo are held, Charlie is not read yet", g(e0, "clubs", "checked"), 2)
        check("Charlie is named as waiting", g(e0, "clubs", "waiting"), ["Charlie"])
        check("looking reads nothing from Cricket Australia until asked", asked_c() - before_c, 0)
        sim0 = {r["key"]: r["reason"] for r in g(e0, "similar", default=[]) or []}
        check("Bravo's Sam Smith (another profile) is a same-name hint", sim0.get(f"{B}:{S3}"), "same name")
        check("Samuel Smith at Alpha is a similar-name hint", sim0.get(f"{A}:{S2}"), "similar name")
        check("Bravo's redacted participant is never offered, whatever its name", any(REDACTED in k for k in sim0), False)
        check("the profile being read is not offered back", f"{A}:{S1}" in sim0, False)

        st, e1 = await call("elsewhere read", lambda: el(f"{A}:{S1}", True, db, ws))
        check("asking starts a read of the clubs not held", g(e1, "clubs", "started"), ["Charlie"])
        check("Charlie's career read finishes in the background", await wait_careers(db, [C]), True)
        check("and it asked Cricket Australia for Charlie's record", asked_c() - before_c > 0, True)
        st, e2 = await call("elsewhere again", lambda: el(f"{A}:{S1}", False, db, ws))
        check("every club is checked now", (g(e2, "clubs", "checked"), g(e2, "clubs", "total")), (3, 3))
        same = g(e2, "same", default=[]) or []
        check("Sam's own profile at Charlie is found exactly", [(r["club"], r["pid"], r["reason"]) for r in same],
              [("Charlie", S1, "same profile")])
        check("with what he did there", (g(same, 0, "matches"), g(same, 0, "runs")), (4, 70))
        sim2 = {r["key"]: r for r in g(e2, "similar", default=[]) or []}
        check("S Smith at Charlie is offered as a similar name", g(sim2, f"{C}:{C_S}", "reason"), "similar name")
        check("Steve Smith is not offered (another first name), while the list has entries", (bool(sim2), f"{C}:{C_STEVE}" in sim2), (True, False))
        check("Delta, outside the association, is never offered", any(r["club_id"] == D for r in same + list(sim2.values())), False)
        check("and Delta's record is never asked for", any(f"organisations/{D}" in u for u in REQUESTS), False)

        st, e3 = await call("elsewhere merged", lambda: el(f"{A}:{S1},{C}:{S1}", False, db, ws))
        check("once added, the same profile is not offered again", g(e3, "same"), [])
        st, _ = await call("elsewhere outsider", lambda: el(f"{D}:{S1}", False, db, ws))
        check("a profile outside the association is refused (404)", st, 404)
        st, _ = await call("elsewhere none", lambda: el("", False, db, ws))
        check("no profile is refused (422)", st, 422)

        print("\n[association record] one player across three clubs, club by club")
        st, rec3 = await call("three clubs", lambda: route("association_player")(f"{A}:{S1},{B}:{S3},{C}:{S1}", "", db, ws))
        check("career across the three clubs (1200 + 160 + 70)", g(rec3, "career", "total", "runs"), 1430)
        check("the record counts its clubs", g(rec3, "career", "clubs"), 3)
        bc = g(rec3, "career", "by_club", default=[]) or []
        check("one row a club, most games first", [(r["club"], r["matches"]) for r in bc],
              [("Alpha", 50), ("Bravo", 8), ("Charlie", 4)])
        check("each club row carries its rates (Charlie avg 70 / 3)", g(bc, 2, "bat_avg"), 23.33)
        st, two_at_a = await call("two at alpha", lambda: route("association_player")(f"{A}:{S1},{A}:{S2},{C}:{S1}", "", db, ws))
        bca = {r["club"]: r for r in g(two_at_a, "career", "by_club", default=[]) or []}
        check("two profiles at one club read as one club row (50 + 10 games)", (g(bca, "Alpha", "matches"), g(bca, "Alpha", "profiles")), (60, 2))
        check("still nothing written to the clubs' own records", await counts(db, ws), before)

        print("\n[guards]")
        st, _ = await call("outsider profile", lambda: route("association_player")(f"{D}:{S1}", "", db, ws))
        check("a profile at a club outside the association is refused (404)", st, 404)
        st, _ = await call("none", lambda: route("association_player")("", "", db, ws))
        check("no profile is refused (422)", st, 422)
        many = ",".join(f"{A}:{uuid.uuid4()}" for _ in range(11))
        st, _ = await call("many", lambda: route("association_player")(many, "", db, ws))
        check("more than ten profiles is refused (422)", st, 422)
        ten = ",".join(f"{A}:{uuid.uuid4()}" for _ in range(10))
        st, _ = await call("ten", lambda: route("association_player")(ten, "", db, ws))
        check("ten profiles are read (an association record can span many clubs)", st, 200)
        st, y = await call("year none", lambda: route("association_player")(f"{A}:{S1}", "1999-00", db, ws))
        check("a year the club does not hold says so", g(y, "season", "error"), "no_seasons")
        st, b1 = await call("no outs", lambda: route("association_player")(f"{A}:{B1}", "", db, ws))
        check("an average that cannot be worked out is left out, not 0", g(b1, "career", "total", "bat_avg"), None)

        print("\n[career cache] an older shape is read again; the tracker still reads it")
        await db.execute(text(
            "INSERT INTO ca_club_careers (ca_org_id, name, data, players, status, fetched_at) "
            "VALUES (:c, 'Charlie Cricket Club', CAST(:d AS jsonb), 1, 'ready', NOW()) "
            "ON CONFLICT (ca_org_id) DO UPDATE SET data = EXCLUDED.data, status = 'ready', fetched_at = NOW()"),
            {"c": C, "d": json.dumps({C1: [5, 99, 0, 0, "Cal Chase"]})})
        await db.commit()
        st, cr = await call("charlie", lambda: route("club_players")(C, db, ws))
        check("a shape 1 row is not shown as a full career", g(cr, "career", "status"), "pending")
        check("and is read again in the background", await wait_careers(db, [C]), True)
        held = (await db.execute(text("SELECT data FROM ca_club_careers WHERE ca_org_id = :c"), {"c": C})).scalar()
        data = held if isinstance(held, dict) else json.loads(held or "{}")
        check("the row is now the full shape", g(data, "_shape"), 2)
        check("its first five items are what the tracker always read", g(data, C1, default=[None] * 5)[:5], [5, 99, 0, 0, "Cal Chase"])
        careers = {C: {"data": {C1: [6, 1005, 0, 0, "Cal Chase", None], "_shape": 2}}}
        season = {C1: {"name": "Cal Chase", "club": "Charlie", "club_id": C}}
        ms = pss.career_milestones(careers, season, {C1: {"matches": 1, "runs": 10, "wickets": 0, "catches": 0}})
        check("career milestones still read a full-shape row (1,000 runs)", [m["mark"] for m in ms if m["stat"] == "runs"], [1000])

        print("\n[stats] boundary counts the runs cannot hold")
        rec = cps.from_rows([bat(S1, "Smith, Sam", "Alpha", 1, 1, 8, 0, 0, 8, False, 0, 0, 1, 30)], [], [])[S1] if cps else {}
        check("thirty sixes in eight runs reads as not recorded", (g(rec, "fours"), g(rec, "sixes")), (1, None))
        if cps:
            m = cps.merge([{**cps.blank(), "fours": 3}, {**cps.blank(), "fours": None}])
        check("a merged boundary total is unknown when one profile lacks it", g(m, "fours") if cps else "missing", None)

    print(f"\n{PASS} passed, {FAIL} failed")
    await engine.dispose()
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    asyncio.run(main())
