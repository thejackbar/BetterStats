"""Player Spotlight reads a club that is ON BetterCricket from its own records.

Real Postgres, the shipped route bodies (routers/association.py) and services,
the effective views built from the shipped DDL, Cricket Australia stubbed at
the HTTP layer (the stubs and the association are verify_association_players'
own: ALPHA, BRAVO and CHARLIE in the Scorchers League).

BRAVO subscribes. Its own records say more than Cricket Australia's:
  - Sam Smith (player P_SAM, CA id S3) holds two profiles Bravo merged into
    him: S1 (the same person's CA id at Alpha) and an old id S_OLD;
  - his 2025/26 season, and a 1998/99 season Bravo imported by hand that
    Cricket Australia does not have. CA's record for S3 is 8 games, 160 runs;
    Bravo's is 25 games, 700 runs.
  - Hidden Hal (is_public false) and Removed Rex (asked to be removed) are
    Bravo players the public cannot see.
CHARLIE does not subscribe: it reads as before, from Cricket Australia. A
person who asked BetterCricket to be removed (Steve Smith's CA id) is never
shown from Cricket Australia either.

Run:  DATABASE_URL=postgresql+asyncpg://postgres@/assoc_verify?host=<sock>&port=5544 \\
      python verification/verify_association_club_data.py
On the commit before this change every club read comes from Cricket Australia:
the club checks FAIL without crashing.
"""
from __future__ import annotations

import asyncio
import json
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import verify_association_players as vap  # noqa: E402  (stubs CA and httpx on import)
import verify_records_timing as base  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.services import superseded_ddl  # noqa: E402
from app.services.association_sources_ddl import STATEMENTS as SRC_DDL  # noqa: E402
from app.services.performance_ddl import STATEMENTS as POD_DDL  # noqa: E402

check, g, call, route = vap.check, vap.g, vap.call, vap.route
A, B, C = vap.CLUB["Alpha"], vap.CLUB["Bravo"], vap.CLUB["Charlie"]
S1, S3, C_STEVE = vap.S1, vap.S3, vap.C_STEVE
U = lambda n: str(uuid.UUID(int=0xB000 + n))
P_SAM, P_HAL, P_REX, P_JO = U(1), U(2), U(3), U(4)
S_OLD = U(9)
SEASON_NOW, SEASON_OLD = U(11), U(12)


async def schema() -> None:
    await base.build_schema()
    async with base.engine.begin() as conn:
        for stmt in superseded_ddl.STATEMENTS:
            await conn.execute(text(stmt))
        await conn.execute(text("ALTER TABLE organisations ADD COLUMN IF NOT EXISTS workspace_kind TEXT"))
        for stmt in POD_DDL + SRC_DDL:
            await conn.execute(text(stmt))
        try:
            from app.services.player_privacy_ddl import STATEMENTS as PRIV
        except ImportError:
            PRIV = []
        for stmt in PRIV:
            try:
                await conn.execute(text(stmt))
            except Exception:  # noqa: BLE001 - triggers this harness does not need
                raise
        # main.py lifespan's merge_logs, column for column.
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


async def seed(db):
    ex = lambda q, **kw: db.execute(text(q), kw)
    # Bravo, on BetterCricket: its organisation row is keyed by its CA id.
    await ex("INSERT INTO organisations (id, name, short_name, slug, is_active) VALUES (:i, 'Bravo Cricket Club', 'Bravo', 'bravo', true)", i=B)
    await ex("INSERT INTO seasons (id, organisation_id, name, year, grassroots_id) VALUES (:i, :o, 'Premier 2025/26', 2025, :g)",
             i=SEASON_NOW, o=B, g=vap.B_PREM)
    await ex("INSERT INTO seasons (id, organisation_id, name, year) VALUES (:i, :o, 'Summer 1998/99', 1998)", i=SEASON_OLD, o=B)
    for pid, nm, ca, pub in ((P_SAM, "Smith, Sam", S3, True), (P_HAL, "Smith, Hal", U(21), False),
                             (P_REX, "Smith, Samuel", U(22), True), (P_JO, "Jones, Jo", U(23), True)):
        await ex("INSERT INTO players (id, name, organisation_id, grassroots_id, is_public) VALUES (:i, :n, :o, :g, :p)",
                 i=pid, n=nm, o=B, g=ca, p=pub)
    await ex("UPDATE players SET privacy_hidden_at = NOW(), is_public = false WHERE id = :i", i=P_REX)
    # Bravo merged two profiles into Sam: his Alpha CA id and an old one.
    for removed, ca in ((U(31), S1), (U(32), S_OLD)):
        await ex("INSERT INTO merge_logs (org_id, keep_player_id, keep_player_name, removed_player_id, removed_player_name, "
                 "removed_player_playhq_id) VALUES (:o, :k, 'Sam Smith', :r, 'Sam Smith', :h)", o=B, k=P_SAM, r=removed, h=ca)

    async def season(pid, sid, m, inns, runs, no, bf, hs, wk=0, conceded=0, balls=0, ct=0, best=None):
        await ex("INSERT INTO player_season_stats (player_id, season_id, matches, batting_innings, runs, not_outs, balls_faced, "
                 "high_score, is_hs_not_out, wickets, runs_conceded, bowling_balls, overs, catches, best_bowling_wickets, "
                 "best_bowling_figures, source) VALUES (:p, :s, :m, :i, :r, :no, :bf, :hs, false, :w, :c, :b, :o, :ct, :bw, :bb, 'api')",
                 p=pid, s=sid, m=m, i=inns, r=runs, no=no, bf=bf, hs=hs, w=wk, c=conceded, b=balls,
                 o=round(balls // 6 + (balls % 6) / 10, 1), ct=ct, bw=int(best.split("-")[0]) if best else None, bb=best)
    await season(P_SAM, SEASON_NOW, 10, 10, 400, 1, 420, 95, wk=6, conceded=120, balls=180, ct=4, best="3-20")
    await season(P_SAM, SEASON_OLD, 15, 14, 300, 2, 0, 71, ct=3)
    await season(P_HAL, SEASON_NOW, 9, 9, 999, 0, 900, 150)
    await season(P_REX, SEASON_NOW, 9, 9, 888, 0, 800, 140)
    await season(P_JO, SEASON_NOW, 3, 3, 30, 0, 40, 20)
    # A person who asked BetterCricket to remove them: Steve Smith's CA id.
    await ex("INSERT INTO player_privacy_suppressions (grassroots_id, reason) VALUES (:g, 'asked')", g=C_STEVE)
    await db.commit()


async def main():
    await schema()
    async with base.Session() as db:
        ws = await vap.make_org(db, "Scorchers Socials", "association")
        await db.execute(text(
            "INSERT INTO association_sources (id, organisation_id, ca_org_id, name, url) "
            "VALUES (:id, :org, :ca, 'Scorchers League', 'x')"), {"id": uuid.uuid4(), "org": ws.id, "ca": vap.ASSOC_ID})
        await db.commit()
        await seed(db)
        before_rows = (await db.execute(text("SELECT COUNT(*) FROM player_season_stats"))).scalar()

        print("\n[clubs] which association clubs are on BetterCricket")
        st, clubs = await call("clubs", lambda: route("association_clubs")(db, ws))
        on = {c["short"]: c.get("on_bettercricket") for c in g(clubs, "clubs", default=[]) or []}
        check("Bravo is marked as on BetterCricket", on.get("Bravo"), True)
        check("Alpha and Charlie are not", (on.get("Alpha"), on.get("Charlie")), (False, False))

        print("\n[club players] Bravo's list is Bravo's own")
        st, bp = await call("bravo players", lambda: route("club_players")(B, db, ws))
        rows = {p["pid"]: p for p in g(bp, "players", default=[]) or []}
        check("the list says where it comes from", g(bp, "source"), "club")
        check("Sam is listed under Bravo's own player id", P_SAM in rows, True)
        check("with Bravo's record (25 games), not play.cricket's 8", g(rows, P_SAM, "career", "matches"), 25)
        check("his CA-only profile id is not listed beside him", S3 in rows, False)
        check("this season's grade figures land on Bravo's player", g(rows, P_SAM, "season", 0, "runs"), 40)
        check("a hidden player is not listed, while Jo Jones is", (P_HAL in rows, P_JO in rows), (False, True))
        check("a person who asked to be removed is not listed", P_REX in rows, False)
        st, cp = await call("charlie players", lambda: route("club_players")(C, db, ws))
        cpids = {p["pid"] for p in g(cp, "players", default=[]) or []}
        if g(cp, "career", "status") == "pending":
            await vap.wait_careers(db, [C])
            st, cp = await call("charlie again", lambda: route("club_players")(C, db, ws))
            cpids = {p["pid"] for p in g(cp, "players", default=[]) or []}
        check("Charlie still reads from play.cricket", g(cp, "source"), "ca")
        check("Charlie's list is there (Cal Chase), without the person who asked to be removed",
              (vap.C1 in cpids, C_STEVE in cpids), (True, False))

        print("\n[player] Sam at Bravo, by any id")
        st, sam = await call("sam", lambda: route("association_player")(f"{B}:{P_SAM}", "", db, ws))
        check("the route answers", st, 200)
        check("the profile is Bravo's own", g(sam, "profiles", 0, "source"), "club")
        check("career runs are Bravo's (400 + 300), not play.cricket's 160", g(sam, "career", "total", "runs"), 700)
        check("games are Bravo's (10 + 15)", g(sam, "career", "total", "matches"), 25)
        check("the history Bravo added counts (an old high score stands beside this season's 95)",
              g(sam, "career", "total", "hs"), 95)
        check("named the way the club names him", g(sam, "name"), "Sam Smith")
        check("the lens says it is the club's own records", "club's own records" in (g(sam, "career", "lens") or ""), True)
        st, by_ca = await call("by ca id", lambda: route("association_player")(f"{B}:{S3}", "", db, ws))
        check("his Cricket Australia id at Bravo opens the same record", g(by_ca, "career", "total", "runs"), 700)
        st, by_old = await call("by merged id", lambda: route("association_player")(f"{B}:{S_OLD}", "", db, ws))
        check("a profile Bravo merged away opens the player it lives in now", g(by_old, "career", "total", "runs"), 700)
        st, twice = await call("twice", lambda: route("association_player")(f"{B}:{P_SAM},{B}:{S3}", "", db, ws))
        check("two keys for one Bravo player count once", g(twice, "career", "total", "runs"), 700)
        check("and the second says which it is", g(twice, "profiles", 1, "same_as"), f"{B}:{P_SAM}")
        st, _ = await call("hidden", lambda: route("association_player")(f"{B}:{P_HAL}", "", db, ws))
        check("a hidden Bravo player reads as not found (404)", st, 404)
        st, _ = await call("removed", lambda: route("association_player")(f"{B}:{P_REX}", "", db, ws))
        check("a removed Bravo player reads as not found (404)", st, 404)
        st, _ = await call("suppressed", lambda: route("association_player")(f"{C}:{C_STEVE}", "", db, ws))
        check("a removed person's play.cricket record reads as not found too (404)", st, 404)

        print("\n[season] Bravo's seasons, by cricket year")
        check("the years are the seasons Bravo holds him in, its imported one included", g(sam, "years"), ["2025-26", "1998-99"])
        st, s25 = await call("season", lambda: route("association_player")(f"{B}:{P_SAM}", "2025-26", db, ws))
        check("the season row is Bravo's season, named by Bravo", [r["season"] for r in g(s25, "season", "rows", default=[]) or []],
              ["Premier 2025/26"])
        check("with Bravo's figures (400), not play.cricket's (80)", g(s25, "season", "total", "runs"), 400)
        st, s98 = await call("old season", lambda: route("association_player")(f"{B}:{P_SAM}", "1998-99", db, ws))
        check("the imported 1998/99 season reads (300 runs)", g(s98, "season", "total", "runs"), 300)

        print("\n[association record] Bravo's own record merges with Alpha's play.cricket one")
        if g(await call("alpha warm", lambda: route("club_players")(A, db, ws)), 1, "career", "status") == "pending":
            await vap.wait_careers(db, [A])
        st, both = await call("both", lambda: route("association_player")(f"{A}:{S1},{B}:{P_SAM}", "", db, ws))
        check("career across the two (Alpha 1200 + Bravo 700)", g(both, "career", "total", "runs"), 1900)
        bc = {r["club"]: r for r in g(both, "career", "by_club", default=[]) or []}
        check("each club row names its source", (g(bc, "Alpha", "source"), g(bc, "Bravo", "source")), ("ca", "club"))
        check("the lens names both sources", all(w in (g(both, "career", "lens") or "") for w in ("club's own records", "play.cricket")), True)

        print("\n[other clubs] Bravo is searched in its own records")
        el = route("association_player_elsewhere")
        st, e = await call("elsewhere", lambda: el(f"{A}:{S1}", False, db, ws))
        same = g(e, "same", default=[]) or []
        check("Bravo's Sam is the same profile: Bravo merged Alpha's id into him",
              [(r["club"], r["pid"], r["source"]) for r in same if r["club"] == "Bravo"], [("Bravo", P_SAM, "club")])
        check("with Bravo's totals (25 games)", next((r["matches"] for r in same if r["club"] == "Bravo"), None), 25)
        sim = g(e, "similar", default=[]) or []
        check("Bravo's hidden and removed players are never offered",
              any(r["pid"] in (P_HAL, P_REX) for r in same + sim), False)
        check("Bravo counts as checked without reading play.cricket", "Bravo" in (g(e, "clubs", "on_bettercricket") or []), True)
        st, e2 = await call("elsewhere from bravo", lambda: el(f"{B}:{P_SAM}", False, db, ws))
        if g(e2, "clubs", "waiting"):
            await call("read", lambda: el(f"{B}:{P_SAM}", True, db, ws))
            await vap.wait_careers(db, [C])
            st, e2 = await call("elsewhere from bravo again", lambda: el(f"{B}:{P_SAM}", False, db, ws))
        keys2 = [(r["club"], r["pid"]) for r in g(e2, "same", default=[]) or []]
        check("from Bravo, his merged ids find him at Alpha and Charlie", sorted(keys2), sorted([("Alpha", S1), ("Charlie", S1)]))
        check("Steve Smith, who asked to be removed, is never offered from Charlie",
              any(r["pid"] == C_STEVE for r in (g(e2, "similar", default=[]) or []) + (g(e2, "same", default=[]) or [])), False)
        check("while Charlie's S Smith is (the list can hold Charlie's players)",
              any(r["pid"] == vap.C_S for r in g(e2, "similar", default=[]) or []), True)

        print("\n[nothing written]")
        check("Bravo's season rows are untouched", (await db.execute(text("SELECT COUNT(*) FROM player_season_stats"))).scalar(), before_rows)
        check("no merge was written", (await db.execute(text("SELECT COUNT(*) FROM merge_logs"))).scalar(), 2)

    print(f"\n{vap.PASS} passed, {vap.FAIL} failed")
    await base.engine.dispose()
    sys.exit(1 if vap.FAIL else 0)


if __name__ == "__main__":
    asyncio.run(main())
