"""Verification: a club merges two names of one opposition club (v9.170.8).

Reported: the player profile's table against each opponent lists "Curtin Victoria Park" and
"Curtin Victoria Park CC 5th XI (OD3 Red)" as two clubs (one from a synced fixture, one from a
game whose source gave a team name), and BetterIQ does the same. This checks, through the shipped
admin route bodies and the readers:

  * `admin.list_opposition`: one row per opponent key, our own club left out, games counted.
  * `admin.merge_opposition`: the club kept is the one with a Cricket Australia club id, even when
    another is ticked first; a single row is a rename; rows merged into a club follow it when that
    club is merged on; an unknown key is refused; BetterIQ dossiers are expired.
  * the player profile (`aggregations.get_player_by_opposition`): one row, games, wins and runs
    summed, under the kept name.
  * BetterIQ: `list_opponents` lists the club once under its club id, `_resolve_opp_key` names it,
    `iq_selection._vs_opponent` sums a player's runs across both names.
  * undo: a merged row splits back alone; undoing the kept club splits the whole merge. Rows are
    marked undone, never deleted. Another club's merges never reach ours. Every change is in the
    activity log.

Each "after" check sits beside a "before" check that shows the two names apart, so a pass is not
an answer that was always one row.

CONTROL: against the previous commit the routes are missing and every merge check fails and is
reported, not crashed on.

Run:  DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/bstest \\
      python verification/verify_opposition_merge.py
"""
from __future__ import annotations

import asyncio
import sys
import uuid
from datetime import date
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import verify_rate_coverage as base  # noqa: E402
from sqlalchemy import text  # noqa: E402

PASS = FAIL = 0


def check(label, ok, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  ok   {label}")
    else:
        FAIL += 1
        print(f"  FAIL {label}  — {detail}")


ORG = uuid.uuid4()
OTHER = uuid.uuid4()
CURTIN = uuid.uuid4()        # a synced club Cricket Australia knows
SEASON = uuid.uuid4()
GRADE = uuid.uuid4()
BEN = uuid.uuid4()
US = "Our Club 5th XI"
CVP = "Curtin Victoria Park"
CVP_TEAM = "Curtin Victoria Park CC 5th XI (OD3 Red)"


async def seed(s) -> None:
    async def ex(sql, **kw):
        await s.execute(text(sql), kw)

    for oid, nm, slug in ((ORG, "Our Club", "our-club"), (OTHER, "Other Club", "other-club"),
                          (CURTIN, CVP, "curtin")):
        await ex("INSERT INTO organisations (id, name, slug, is_active) VALUES (:i, :n, :s, true)", i=oid, n=nm, s=slug)
    await ex("INSERT INTO seasons (id, organisation_id, name, year) VALUES (:i, :o, 'Summer 2025/26', 2025)", i=SEASON, o=ORG)
    await ex("INSERT INTO grades (id, season_id, name, category) VALUES (:i, :s, '5th Grade', 'senior')", i=GRADE, s=SEASON)
    await ex("INSERT INTO players (id, organisation_id, name) VALUES (:i, :o, 'Ben Batter')", i=BEN, o=ORG)

    async def game(d, away, winner, runs, *, synced_org=None, opp_org=None, opp_name=None):
        g = uuid.uuid4()
        await ex("INSERT INTO games (id, grade_id, played_at, home_team, away_team, winning_team, result, "
                 "match_format, home_club, away_club, home_org_id, away_org_id, opp_org_id, opp_club_name) "
                 "VALUES (:i, :g, :d, :h, :a, :w, NULL, 'One Day', 'Our Club', :ac, :ho, :ao, :oo, :on)",
                 i=g, g=GRADE, d=d, h=US, a=away, w=winner, ac=opp_name,
                 ho=ORG if synced_org else None, ao=synced_org, oo=str(opp_org) if opp_org else None, on=opp_name)
        await ex("INSERT INTO game_appearances (game_id, player_id, team_name) VALUES (:g, :p, :t)", g=g, p=BEN, t=US)
        await ex("INSERT INTO batting_innings (game_id, player_id, runs, balls, not_out, innings_number, "
                 "batting_position) VALUES (:g, :p, :r, :r, false, 1, 3)", g=g, p=BEN, r=runs)
        return g

    # Two synced games against Curtin (a win and a loss) and one from a source that gave the team
    # name and no club id (a win).
    await game(date(2025, 10, 4), "Curtin VP 5th XI", US, 30, synced_org=CURTIN, opp_org=CURTIN, opp_name=CVP)
    await game(date(2025, 10, 11), "Curtin VP 5th XI", "Curtin VP 5th XI", 20, synced_org=CURTIN, opp_org=CURTIN, opp_name=CVP)
    await game(date(2019, 11, 2), CVP_TEAM, US, 50, opp_name=CVP_TEAM)
    # SMCC under three names, by club name only: 2, 1 and 3 games.
    for i, (nm, n) in enumerate((("SMCC", 2), ("SMCC One Day 3s", 1), ("Sorrento", 3))):
        for j in range(n):
            await game(date(2024, 10, 1 + i * 7 + j), nm + " XI", US, 10, opp_name=nm)
    # A game whose stamped opponent is our own club (the other side synced first): never an opponent.
    await game(date(2025, 12, 1), "Ours again", US, 5, opp_org=ORG, opp_name="Our Club")


def prof_rows(rows):
    return {r.get("opposition"): r for r in rows or []}


async def main() -> int:
    await base.build_schema()
    from app.services.kept_cache_ddl import STATEMENTS as KEPT_DDL
    async with base.engine.begin() as conn:
        for stmt in KEPT_DDL:
            await conn.execute(text(stmt))
        try:
            from app.services.opposition_merge_ddl import STATEMENTS as OPP_DDL
        except ImportError:  # the control commit has no opposition merges; its checks report that
            OPP_DDL = []
        for stmt in OPP_DDL:
            await conn.execute(text(stmt))
        await conn.execute(text("""
            CREATE TABLE IF NOT EXISTS audit_logs (
                id SERIAL PRIMARY KEY, created_at TIMESTAMPTZ DEFAULT NOW(),
                org_id UUID NOT NULL, user_id UUID, action TEXT NOT NULL,
                target_type TEXT, target_id TEXT, details JSONB DEFAULT '{}')"""))
        await conn.execute(text("""
            CREATE TABLE IF NOT EXISTS opponent_aliases (
                id SERIAL PRIMARY KEY, organisation_id UUID NOT NULL, alias_name TEXT NOT NULL,
                opp_key TEXT NOT NULL, display_name TEXT, created_at TIMESTAMPTZ DEFAULT NOW())"""))
    async with base.Session() as s:
        await seed(s)
        await s.execute(text(
            "INSERT INTO opposition_dossiers (organisation_id, opp_key, status, built_at) "
            "VALUES (:o, :k, 'ready', NOW())"), {"o": ORG, "k": str(CURTIN)})
        await s.commit()

    from app.routers import admin
    from app.services import aggregations, iq, iq_selection

    club = SimpleNamespace(id=ORG)
    user = SimpleNamespace(id=uuid.uuid4())

    async def attempt(s, label, fn):
        try:
            return await fn()
        except Exception as e:  # noqa: BLE001  report, never crash
            await s.rollback()
            check(f"{label}: runs", False, f"{type(e).__name__}: {str(e)[:300]}")
            return None

    async def route(s, label, name, *args, **kw):
        fn = getattr(admin, name, None)
        if fn is None:
            check(f"{label}: the route exists", False, f"admin.{name} missing")
            return None
        return await attempt(s, label, lambda: fn(*args, db=s, club=club, **kw))

    def body(cls, **kw):
        c = getattr(admin, cls, None)
        return c(**kw) if c else SimpleNamespace(**kw)

    async def profile(s):
        return prof_rows(await attempt(s, "profile by opposition",
                                       lambda: aggregations.get_player_by_opposition(s, str(BEN))))

    from app.services import statlab

    async def statlab_vs(s, typed):
        """Games StatLab's match list returns with the opposition filter set to `typed`."""
        out = await attempt(s, f"statlab vs {typed}", lambda: statlab.run_query(
            s, org_id=str(ORG), target="match_list", sort_by="team_runs", sort_dir="desc", limit=100,
            page=1, metric_filters=None, filter_tree=None, context={"opposition": typed}))
        return len((out or {}).get("rows") or []) if out is not None else None

    async def iq_opps(s):
        out = await attempt(s, "iq list_opponents", lambda: iq.list_opponents(s, str(ORG)))
        return (out or {}).get("opponents") or []

    async with base.Session() as s:
        print("\n— Before any merge —")
        p = await profile(s)
        check("profile lists Curtin under two names", (p.get(CVP) or {}).get("games") == 2
              and (p.get(CVP_TEAM) or {}).get("games") == 1, {k: v.get("games") for k, v in p.items()})
        curt = [o for o in await iq_opps(s) if "curtin" in (o.get("name") or "").lower()]
        check("BetterIQ lists Curtin twice", len(curt) == 2, curt)
        n = await statlab_vs(s, CVP)
        check("StatLab vs 'Curtin Victoria Park' finds only the team-named game (1)", n == 1, n)
        n = await statlab_vs(s, "One Day 3s")
        check("StatLab vs 'One Day 3s' finds its one game", n == 1, n)

        rows = await route(s, "list", "list_opposition", _=None) or []
        by_name = {r["name"]: r for r in rows}
        check("the list has one row per opponent name, games counted",
              (by_name.get(CVP) or {}).get("games") == 2 and (by_name.get(CVP_TEAM) or {}).get("games") == 1
              and (by_name.get("Sorrento") or {}).get("games") == 3, {k: v["games"] for k, v in by_name.items()})
        check("the synced club is keyed by its club id", (by_name.get(CVP) or {}).get("key") == str(CURTIN), by_name.get(CVP))
        check("our own club is never listed as an opponent",
              str(ORG) not in {r["key"] for r in rows} and "Our Club" not in by_name, sorted(by_name))

        print("\n— Merge the two Curtin names —")
        res = await route(s, "merge curtin", "merge_opposition",
                          body("MergeOppositionRequest", keys=[CVP_TEAM, str(CURTIN)], name=CVP),
                          current_user=user)
        check("the club kept is the one with a club id, though ticked second",
              (res or {}).get("kept") == str(CURTIN), res)
        p = await profile(s)
        c = p.get(CVP) or {}
        check("profile: one Curtin row, 3 games, 2 won, 1 lost",
              (c.get("games"), c.get("wins"), c.get("losses")) == (3, 2, 1), c)
        check("profile: runs summed across both names (100)", c.get("total_runs") == 100, c)
        check("profile: the team name is gone", CVP_TEAM not in p, sorted(p))
        curt = [o for o in await iq_opps(s) if "curtin" in (o.get("name") or "").lower()]
        check("BetterIQ lists Curtin once, 3 meetings, under its club id",
              len(curt) == 1 and curt[0].get("meetings") == 3 and curt[0].get("opp_key") == str(CURTIN), curt)
        resolved = await attempt(s, "iq resolve", lambda: iq._resolve_opp_key(s, str(ORG), opponent=str(CURTIN), fixture_id=None))
        n = await statlab_vs(s, CVP)
        check("StatLab vs 'Curtin Victoria Park' takes in all 3 Curtin games", n == 3, n)
        n = await statlab_vs(s, "OD3 Red")
        check("StatLab vs a merged name finds the whole group (3)", n == 3, n)
        n = await statlab_vs(s, "Sorrento")
        check("StatLab: an unmerged club still reads by its card name (3)", n == 3, n)
        check("BetterIQ names the kept club", (resolved or (None, None))[1] == CVP, resolved)
        vs = await attempt(s, "iq vs opponent", lambda: iq_selection._vs_opponent(s, str(ORG), str(CURTIN)))
        check("selection: Ben's runs vs Curtin take in both names (100)",
              ((vs or {}).get(str(BEN)) or {}).get("bat", {}).get("runs") == 100, vs)
        built = (await s.execute(text("SELECT built_at FROM opposition_dossiers WHERE organisation_id = :o"),
                                 {"o": ORG})).scalar()
        check("the club's BetterIQ dossiers are expired so they rebuild", built is None, built)
        rows = await route(s, "list after", "list_opposition", _=None) or []
        tr = next((r for r in rows if r["name"] == CVP_TEAM), {})
        kr = next((r for r in rows if r["name"] == CVP), {})
        check("the list shows the team name as merged into Curtin",
              tr.get("shows_as") == CVP and tr.get("merged_into") == str(CURTIN) and not tr.get("kept"), tr)
        check("...and the kept club as kept", kr.get("kept") is True, kr)

        print("\n— Rename, follow, refuse —")
        res = await route(s, "merge smcc", "merge_opposition",
                          body("MergeOppositionRequest", keys=["SMCC One Day 3s", "SMCC"], name="SMCC"),
                          current_user=user)
        check("SMCC kept (most games, neither has a club id)", (res or {}).get("kept") == "SMCC", res)
        p = await profile(s)
        check("profile: SMCC 3 games", (p.get("SMCC") or {}).get("games") == 3, {k: v.get("games") for k, v in p.items()})
        res = await route(s, "merge into sorrento", "merge_opposition",
                          body("MergeOppositionRequest", keys=["SMCC", "Sorrento"], name="Sorrento Mullaloo"),
                          current_user=user)
        check("a name merged into SMCC follows it on (1 follower)", (res or {}).get("followed") == 1, res)
        p = await profile(s)
        check("profile: Sorrento Mullaloo holds all six games, kept under Sorrento",
              (p.get("Sorrento Mullaloo") or {}).get("games") == 6 and "SMCC" not in p and "SMCC One Day 3s" not in p,
              {k: v.get("games") for k, v in p.items()})
        n = await statlab_vs(s, "One Day 3s")
        check("StatLab vs a name merged in two steps finds all six games", n == 6, n)
        n = await statlab_vs(s, "Mullaloo")
        check("StatLab vs the name the group shows as (6)", n == 6, n)
        res = await route(s, "rename", "merge_opposition",
                          body("MergeOppositionRequest", keys=[str(CURTIN)], name="Curtin VP"), current_user=user)
        p = await profile(s)
        check("renaming the kept club renames the merged club (Curtin VP, all 3 games)",
              (p.get("Curtin VP") or {}).get("games") == 3 and CVP not in p and CVP_TEAM not in p,
              {k: v.get("games") for k, v in p.items()})
        await route(s, "re-merge", "merge_opposition",
                    body("MergeOppositionRequest", keys=[CVP_TEAM, str(CURTIN)], name=CVP), current_user=user)
        try:
            await admin.merge_opposition(body("MergeOppositionRequest", keys=["Nobody CC"], name="X"),
                                         db=s, club=club, current_user=user)
            check("an opponent not in our games is refused", False, "accepted")
        except Exception as e:  # noqa: BLE001
            check("an opponent not in our games is refused (404)", getattr(e, "status_code", None) == 404, repr(e))
            await s.rollback()

        print("\n— Another club's merges —")
        try:
            await s.execute(text(
                "INSERT INTO opposition_merges (org_id, row_key, alias_key, alias_name, canonical_key, canonical_name) "
                "VALUES (:o, :k, :k, :k, 'zzz', 'Somebody Else')"), {"o": OTHER, "k": str(CURTIN)})
            await s.commit()
        except Exception as e:  # noqa: BLE001  the control commit has no table; report, not crash
            await s.rollback()
            check("another club's merge can be stored", False, type(e).__name__)
        p = await profile(s)
        check("another club's merge never reaches ours", (p.get(CVP) or {}).get("games") == 3
              and "Somebody Else" not in p, {k: v.get("games") for k, v in p.items()})

        print("\n— History and undo —")
        hist = await route(s, "history", "opposition_merge_history", _=None) or []
        check("history lists each merged row with what it shows as",
              any(h["name"] == CVP_TEAM and h["shows_as"] == CVP and not h["undone"] for h in hist), hist[:4])
        async def merge_rows():
            try:
                return (await s.execute(text("SELECT COUNT(*) FROM opposition_merges"))).scalar()
            except Exception:  # noqa: BLE001
                await s.rollback()
                return None
        before = await merge_rows()
        res = await route(s, "undo team", "undo_opposition_merge",
                          body("UndoOppositionMergeRequest", key=CVP_TEAM), current_user=user)
        p = await profile(s)
        check("undo on a merged row splits it back alone",
              (res or {}).get("whole_merge") is False and (p.get(CVP) or {}).get("games") == 2
              and (p.get(CVP_TEAM) or {}).get("games") == 1, {k: v.get("games") for k, v in p.items()})
        res = await route(s, "undo kept", "undo_opposition_merge",
                          body("UndoOppositionMergeRequest", key="Sorrento"), current_user=user)
        p = await profile(s)
        check("undo on the kept club splits the whole merge",
              (res or {}).get("whole_merge") is True and (p.get("SMCC") or {}).get("games") == 2
              and (p.get("SMCC One Day 3s") or {}).get("games") == 1 and (p.get("Sorrento") or {}).get("games") == 3,
              {k: v.get("games") for k, v in p.items()})
        n = await statlab_vs(s, "Mullaloo")
        check("StatLab: after undo the group's name finds nothing", n == 0, n)
        after = await merge_rows()
        check("undo keeps the rows (nothing deleted)", before and after == before, (before, after))
        acts = set((await s.execute(text("SELECT action FROM audit_logs WHERE org_id = :o"), {"o": ORG})).scalars().all())
        check("every merge and undo is in the activity log",
              {"merge_opposition", "undo_merge_opposition"} <= acts, acts)

    print(f"\n{PASS} passed, {FAIL} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
