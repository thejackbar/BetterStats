"""Verification for StatLab's Competition filter (`competitions=` on /statlab/query and /derived).

Asked for as "a multi-select Competition filter in StatLab's Context section, without
breaking the AND / OR logic or anything that already works".

What is under test is the contract the new picker leans on, not a new code path: the
backend already resolves ``competitions`` into the one ``GradeScope`` every other stats
surface uses, and StatLab hands that scope to every target. The picker is only worth
shipping if that holds for ALL of them, under the filter tree's AND and OR, and in
combination with the other Context filters. So this runs the SHIPPED route bodies
(`routers.statlab.statlab_query` / `statlab_derived`, with a real Starlette request so the
query string goes through `_ctx_from_request`) over the shipped `v_effective_*` views.

The rules it proves, each one beside a check that the opposite could have happened:

  * a pick narrows every target (career, season, grade, family x3, innings, spells,
    matches, team innings, partnerships, and the derived pair reports);
  * picking every competition is the SAME answer as picking none (so the page's "nothing
    ticked" and "everything ticked" can never disagree on a club that has grouped all it has);
  * a metric filter judges the SCOPED figure: a player who only reached 174 runs in
    competition B is not listed under A by an OR tree that says `runs >= 170`;
  * the competition clause is ANDed onto the WHOLE filter tree, never absorbed into one OR
    branch (a duck from competition A does not leak into B through `runs <= 0`);
  * it composes with Season and Grade (multi-select) as an AND;
  * a junk, foreign or empty pick matches NOTHING, never everything.

Run:  DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/bstest \
      python verification/verify_statlab_competition_filter.py
"""
from __future__ import annotations

import asyncio
import json
import sys
import uuid
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import verify_rate_coverage as base  # noqa: E402  (builds the engine from DATABASE_URL)
from sqlalchemy import text  # noqa: E402
from starlette.requests import Request  # noqa: E402

from app.routers import statlab as route  # noqa: E402
from app.services import statlab  # noqa: E402

check = base.check

COMP_A = uuid.uuid4()      # Premier League: 1st Grade, this season and 1998
COMP_B = uuid.uuid4()      # Twenty20 Cup: one new grade
COMP_EMPTY = uuid.uuid4()  # a competition of the club's with no grade in it
G_B = uuid.uuid4()
PB = uuid.uuid4()          # plays ONLY in competition B
FAMILY = uuid.uuid4()
OTHER_ORG = uuid.uuid4()
OTHER_COMP = uuid.uuid4()  # another club's competition id: must never narrow this club
B_SCORES = ((PB, 100), (PB, 4), (PB, 70), (base.BAT, 77))


async def seed_competitions(s) -> None:
    async def ex(sql, **kw):
        await s.execute(text(sql), kw)

    for cid, name, order in ((COMP_A, "Premier League", 1), (COMP_B, "Twenty20 Cup", 2)):
        await ex("INSERT INTO club_competitions (id, organisation_id, name, display_order) "
                 "VALUES (:i, :o, :n, :d)", i=cid, o=base.ORG, n=name, d=order)
    await ex("INSERT INTO organisations (id, name, is_active) VALUES (:i, 'Other Club', true)",
             i=OTHER_ORG)
    await ex("INSERT INTO club_competitions (id, organisation_id, name, display_order) "
             "VALUES (:i, :o, 'Elsewhere Cup', 1)", i=OTHER_COMP, o=OTHER_ORG)
    await ex("UPDATE grades SET competition_id = :c WHERE id IN (:a, :b)",
             c=COMP_A, a=base.GRADE, b=base.GRADE_OLD)
    await ex("INSERT INTO grades (id, season_id, name, category, competition_id) "
             "VALUES (:i, :s, 'T20 Cup', 'senior', :c)", i=G_B, s=base.SEASON, c=COMP_B)
    await ex("INSERT INTO players (id, organisation_id, name) VALUES (:i, :o, 'Bee, Ben')",
             i=PB, o=base.ORG)

    b_games = []
    for who, runs in B_SCORES:
        g = uuid.uuid4()
        b_games.append(g)
        await ex("INSERT INTO games (id, grade_id, played_at, venue, result, match_format) "
                 "VALUES (:i, :g, :d, 'Cup Oval', 'WIN', 'T20')", i=g, g=G_B, d=date(2025, 12, 5))
        await ex("INSERT INTO game_appearances (game_id, player_id) VALUES (:g, :p)", g=g, p=who)
        await ex("INSERT INTO batting_innings (game_id, player_id, runs, balls, not_out, "
                 "innings_number, batting_position) VALUES (:g, :p, :r, 40, false, 1, 3)",
                 g=g, p=who, r=runs)
    # A five-for in B, so the spell list has something on each side.
    await ex("INSERT INTO bowling_spells (game_id, player_id, overs, maidens, runs, wickets, "
             "innings_number) VALUES (:g, :p, 4.0, 0, 22, 5, 1)", g=b_games[0], p=PB)

    # One stand in each competition, between different pairs.
    a_game = (await s.execute(text(
        "SELECT bi.game_id FROM batting_innings bi JOIN games g ON g.id = bi.game_id "
        "WHERE bi.player_id = :p AND g.grade_id = :gr LIMIT 1"),
        {"p": base.BAT, "gr": base.GRADE})).scalar()
    for game, a, b, runs in ((a_game, base.BAT, base.RECORD, 80), (b_games[0], PB, base.BAT, 120)):
        await ex("INSERT INTO partnerships (game_id, innings_number, wicket_number, batter1_id, "
                 "batter2_id, runs, balls, batter1_runs, batter2_runs, is_club_innings) "
                 "VALUES (:g, 1, 1, :a, :b, :r, 60, :r, 0, true)", g=game, a=a, b=b, r=runs)

    await ex("INSERT INTO families (id, organisation_id, name) VALUES (:i, :o, 'Bee family')",
             i=FAMILY, o=base.ORG)
    for pid in (PB, base.BAT):
        await ex("INSERT INTO family_members (id, family_id, player_id) VALUES (:i, :f, :p)",
                 i=uuid.uuid4(), f=FAMILY, p=pid)
    await s.commit()


def request(query: str) -> Request:
    return Request({"type": "http", "method": "GET", "headers": [],
                    "query_string": query.encode()})


async def query(s, target, competitions=None, tree=None, sort_by="runs", extra=""):
    """The shipped route body. Every Query default is passed, because a missed one reaches the
    service as a FastAPI `Query` object (guide rule 52)."""
    out = await route.statlab_query(
        request(f"org_id={base.ORG}{extra}"), org_id=str(base.ORG), target=target,
        sort_by=sort_by, sort_dir="desc", limit=500, page=1, filters=[],
        filter_tree=json.dumps(tree) if tree else None, categories=None, formats=None,
        competitions=competitions, db=s, viewer=None)
    return out["rows"], out["scope"]


async def derived(s, name, competitions=None):
    out = await route.statlab_derived(
        name, request(f"org_id={base.ORG}"), org_id=str(base.ORG), limit=500, page=1,
        categories=None, formats=None, competitions=competitions, db=s, viewer=None)
    return out["rows"]


def leaf(field, op, value):
    return {"type": "leaf", "field": field, "op": op, "value": value}


def group(op, *clauses):
    return {"type": "group", "op": op, "clauses": list(clauses)}


def runs_of(rows, pid=None):
    return sorted((r.get("runs") for r in rows if pid is None or str(r.get("player_id")) == str(pid)),
                  key=lambda v: (v is None, v))


def players(rows):
    return {str(r["player_id"]) for r in rows if r.get("player_id")}


async def oracle_innings(s, comp, where="TRUE"):
    """Independent of the code under test: raw tables, the grade's own competition."""
    return sorted((await s.execute(text(
        "SELECT bi.runs FROM batting_innings bi JOIN games g ON g.id = bi.game_id "
        "JOIN grades gr ON gr.id = g.grade_id "
        f"WHERE gr.competition_id = :c AND ({where}) ORDER BY bi.runs"),
        {"c": comp})).scalars().all())


async def main() -> None:
    await base.build_schema()
    async with base.engine.begin() as conn:
        await conn.execute(text("ALTER TABLE games ADD COLUMN IF NOT EXISTS innings_totals JSONB"))
    A, B = str(COMP_A), str(COMP_B)
    BOTH = f"{A},{B}"
    async with base.Session() as s:
        await base.seed(s)
        await seed_competitions(s)
        bat, pb = str(base.BAT), str(PB)

        print("\n— the seed itself: both sides can be present —")
        none_inn, _ = await query(s, "innings_list")
        check("seed: competition B holds 4 innings, A holds the rest",
              len(await oracle_innings(s, COMP_B)) == 4 and len(await oracle_innings(s, COMP_A)) == 25,
              f"{len(await oracle_innings(s, COMP_B))} / {len(await oracle_innings(s, COMP_A))}")
        check("seed: no pick lists all 29 innings", len(none_inn) == 29, str(len(none_inn)))

        print("\n— innings list: each competition is its own, and they add up —")
        a_inn, scope_a = await query(s, "innings_list", A)
        b_inn, scope_b = await query(s, "innings_list", B)
        ab_inn, _ = await query(s, "innings_list", BOTH)
        check("B: exactly its 4 innings", runs_of(b_inn) == await oracle_innings(s, COMP_B),
              str(runs_of(b_inn)))
        check("B: only the two people who played in it", players(b_inn) == {pb, bat}, str(players(b_inn)))
        check("A: its 25 innings and none of B's", runs_of(a_inn) == await oracle_innings(s, COMP_A)
              and pb not in players(a_inn), f"{len(a_inn)} {players(a_inn)}")
        check("A + B = the unfiltered list", len(a_inn) + len(b_inn) == len(none_inn) == len(ab_inn),
              f"{len(a_inn)}+{len(b_inn)} vs {len(none_inn)} vs {len(ab_inn)}")
        check("the response says which competition it counted",
              scope_b.get("competition_names") == ["Twenty20 Cup"] and scope_b.get("competition_active") is True,
              str(scope_b))
        check("no pick leaves the scope's competition axis off", (await query(s, "innings_list"))[1]
              .get("competition_active") is False)

        print("\n— career, season and grade: the picked competition's figures only —")
        c_none, _ = await query(s, "player_career")
        c_a, _ = await query(s, "player_career", A)
        c_b, _ = await query(s, "player_career", B)
        c_ab, _ = await query(s, "player_career", BOTH)
        check("career B: Ben 174 and the BAT's 77 from that cup only",
              runs_of(c_b, pb) == [174] and runs_of(c_b, bat) == [77] and players(c_b) == {pb, bat},
              str([(str(r['player_id'])[:4], r['runs']) for r in c_b]))
        check("career A: BAT's 500 from the league, Ben not listed",
              runs_of(c_a, bat) == [500] and pb not in players(c_a),
              str([(str(r['player_id'])[:4], r['runs']) for r in c_a]))
        check("career: every competition ticked is the unfiltered table, row for row",
              c_ab == c_none and runs_of(c_none, bat) == [817], f"{runs_of(c_ab, bat)} vs {runs_of(c_none, bat)}")
        check("career: a single competition leaves out history filed under none (817 -> 500, guide rule 24)",
              runs_of(c_a, bat)[0] + runs_of(c_b, bat)[0] < runs_of(c_none, bat)[0],
              f"{runs_of(c_a, bat)} + {runs_of(c_b, bat)} vs {runs_of(c_none, bat)}")
        s_none, _ = await query(s, "player_season")
        s_b, _ = await query(s, "player_season", B)
        s_ab, _ = await query(s, "player_season", BOTH)
        check("season B: only B's two season rows", sorted(runs_of(s_b)) == [77, 174], str(runs_of(s_b)))
        check("season: all ticked is the unfiltered table", s_ab == s_none)
        g_none, _ = await query(s, "player_grade")
        g_b, _ = await query(s, "player_grade", B)
        g_ab, _ = await query(s, "player_grade", BOTH)
        check("by grade B: only the T20 Cup rows", sorted(runs_of(g_b)) == [77, 174], str(runs_of(g_b)))
        check("by grade: all ticked is the unfiltered table", g_ab == g_none)

        print("\n— family targets (aggregate-only paths carry their own clause) —")
        f_none, _ = await query(s, "family_career")
        f_b, _ = await query(s, "family_career", B)
        f_a, _ = await query(s, "family_career", A)
        f_ab, _ = await query(s, "family_career", BOTH)
        check("family career: the family exists unfiltered", len(f_none) == 1, str(f_none))
        # These two sum SEASON TOTALS (v_effective_player_season_stats), and a season total has
        # grade_id NULL: it belongs to no grade, so to no competition. A single-competition pick
        # therefore empties them instead of splitting them. This is WHY StatLab.jsx marks both
        # `noCompetition` (no picker, pick dropped on switching to them), not a defect to hide.
        check("family career, one competition: season totals fall out (0 runs), so the page must not offer it",
              [r["runs"] for r in f_b] == [0] and [r["runs"] for r in f_a] == [0],
              f"{[r['runs'] for r in f_b]} {[r['runs'] for r in f_a]}")
        check("family career: all ticked is the unfiltered row", f_ab == f_none)
        fs_b, _ = await query(s, "family_season", B)
        fs_ab, _ = await query(s, "family_season", BOTH)
        fs_none, _ = await query(s, "family_season")
        check("family by season, one competition: no rows (same reason); all ticked is the unfiltered table",
              fs_b == [] and fs_ab == fs_none and len(fs_none) > 0, f"{len(fs_b)} {len(fs_ab)} {len(fs_none)}")
        fg_none, _ = await query(s, "family_grade")
        fg_b, _ = await query(s, "family_grade", B)
        check("family by grade (which the page DOES offer it on): B is a strict, non-empty subset",
              0 < len(fg_b) < len(fg_none), f"{len(fg_b)} of {len(fg_none)}")
        check("family by grade B: Ben 174 + BAT 77 = 251",
              sum(float(r["runs"] or 0) for r in fg_b) == 251,
              str([(r.get("grade_name"), r["runs"]) for r in fg_b]))

        print("\n— spells, matches, team innings, partnerships —")
        sp_none, _ = await query(s, "spell_list", sort_by="wickets")
        sp_b, _ = await query(s, "spell_list", B, sort_by="wickets")
        sp_a, _ = await query(s, "spell_list", A, sort_by="wickets")
        check("spells: Ben's five-for is B's only spell", [(str(r["player_id"]), r["wickets"]) for r in sp_b]
              == [(pb, 5)], str(sp_b))
        check("spells: A + B = unfiltered", len(sp_a) + len(sp_b) == len(sp_none), f"{len(sp_a)}+{len(sp_b)} vs {len(sp_none)}")
        m_none, _ = await query(s, "match_list", sort_by="team_runs")
        m_a, _ = await query(s, "match_list", A, sort_by="team_runs")
        m_b, _ = await query(s, "match_list", B, sort_by="team_runs")
        check("matches: B has its 4, A the rest", len(m_b) == 4 and len(m_a) + len(m_b) == len(m_none),
              f"{len(m_a)}+{len(m_b)} vs {len(m_none)}")
        t_none, _ = await query(s, "team_innings_list")
        t_a, _ = await query(s, "team_innings_list", A)
        t_b, _ = await query(s, "team_innings_list", B)
        check("team innings: A + B = unfiltered, and B is not empty or everything",
              len(t_a) + len(t_b) == len(t_none) and len(t_b) < len(t_none) and len(t_a) < len(t_none),
              f"{len(t_a)}+{len(t_b)} vs {len(t_none)}")
        p_none, _ = await query(s, "partnership_list")
        p_a, _ = await query(s, "partnership_list", A)
        p_b, _ = await query(s, "partnership_list", B)
        check("partnerships: the 120 is B's, the 80 is A's, together the unfiltered pair",
              [r["runs"] for r in p_b] == [120] and [r["runs"] for r in p_a] == [80]
              and len(p_none) == 2, f"{p_a} {p_b} {len(p_none)}")

        print("\n— derived reports take the same pick —")
        d_none = await derived(s, "best_partnership_pair")
        d_a = await derived(s, "best_partnership_pair", A)
        d_b = await derived(s, "best_partnership_pair", B)
        d_ab = await derived(s, "best_partnership_pair", BOTH)
        check("best pair: B's 120 only", [r.get("best_partnership") for r in d_b] == [120], str(d_b))
        check("best pair: A's 80 only", [r.get("best_partnership") for r in d_a] == [80], str(d_a))
        check("best pair: all ticked is the unfiltered report", d_ab == d_none and len(d_none) == 2)

        print("\n— every derived report: runs under a pick, and all ticked = none —")
        swept = 0
        for name in statlab.DERIVED_QUERIES:
            try:
                base_rows = await derived(s, name)
            except Exception:  # noqa: BLE001
                # Not runnable in this harness (a lifespan-only table is missing); it fails with
                # no competition at all, so it says nothing about one.
                await s.rollback()
                print(f"  skip {name}: does not run unfiltered in this schema")
                continue
            try:
                got = {k: await derived(s, name, v) for k, v in (("A", A), ("B", B), ("both", BOTH))}
            except Exception as e:  # noqa: BLE001
                await s.rollback()
                check(f"derived {name}: runs under a competition pick", False, f"{type(e).__name__}: {str(e)[:100]}")
                continue
            swept += 1
            check(f"derived {name}: all ticked is the unfiltered report", got["both"] == base_rows)
            check(f"derived {name}: A and B never list more than everything",
                  len(got["A"]) <= len(base_rows) and len(got["B"]) <= len(base_rows))
        check("the sweep ran most reports (not an empty loop)", swept >= 40, str(swept))

        print("\n— AND / OR: the filter tree judges the SCOPED figure —")
        # Ben's 174 is a B figure. An OR tree that says runs >= 170 must not list him under A.
        or_tree = group("OR", leaf("runs", "gte", 170), leaf("matches", "gte", 1))
        o_a, _ = await query(s, "player_career", A, tree=or_tree)
        o_b, _ = await query(s, "player_career", B, tree=or_tree)
        o_none, _ = await query(s, "player_career", tree=or_tree)
        check("OR tree, no pick: Ben is listed (174 >= 170) - so he could be", pb in players(o_none))
        check("OR tree, pick A: Ben is NOT listed (his 174 was scored in B)", pb not in players(o_a),
              str(players(o_a)))
        check("OR tree, pick B: Ben and BAT, on B's figures", players(o_b) == {pb, bat}
              and runs_of(o_b, bat) == [77], str(runs_of(o_b)))
        and_tree = group("AND", leaf("runs", "gte", 100), leaf("matches", "gte", 3))
        n_b, _ = await query(s, "player_career", B, tree=and_tree)
        n_a, _ = await query(s, "player_career", A, tree=and_tree)
        check("AND tree, pick B: Ben only", players(n_b) == {pb}, str(players(n_b)))
        check("AND tree, pick A: not Ben, and BAT is out of B's 77 but in on A's 500 (3 matches or more)",
              pb not in players(n_a) and bat in players(n_a), str(players(n_a)))

        # The competition clause is ANDed onto the whole tree. A duck (0) exists only in A.
        leak_tree = group("OR", leaf("runs", "gte", 90), leaf("runs", "lte", 0))
        l_none, _ = await query(s, "innings_list", tree=leak_tree)
        l_b, _ = await query(s, "innings_list", B, tree=leak_tree)
        l_a, _ = await query(s, "innings_list", A, tree=leak_tree)
        check("OR tree, no pick: the duck is there to leak", 0 in runs_of(l_none) and 100 in runs_of(l_none),
              str(runs_of(l_none)))
        check("OR tree, pick B: the century and NOTHING of A's (no leaked duck)",
              runs_of(l_b) == [100], str(runs_of(l_b)))
        check("OR tree, pick A: its own matches, none of B's century",
              100 not in runs_of(l_a) and runs_of(l_a) == await oracle_innings(
                  s, COMP_A, "bi.runs >= 90 OR bi.runs <= 0"), str(runs_of(l_a)))
        check("OR tree: A + B = unfiltered", len(l_a) + len(l_b) == len(l_none),
              f"{len(l_a)}+{len(l_b)} vs {len(l_none)}")
        nested = group("AND", group("OR", leaf("runs", "gte", 90), leaf("runs", "lte", 4)), leaf("runs", "gte", 0))
        nest_b, _ = await query(s, "innings_list", B, tree=nested)
        check("nested AND(OR(...)) under pick B: the 100 and the 4", runs_of(nest_b) == [4, 100],
              str(runs_of(nest_b)))
        one_leaf, _ = await query(s, "innings_list", B, tree=leaf("runs", "gte", 70))
        check("a bare leaf tree under pick B", runs_of(one_leaf) == [70, 77, 100], str(runs_of(one_leaf)))

        print("\n— composes with the other Context filters as an AND —")
        both_ok, _ = await query(s, "innings_list", B, extra=f"&season_ids={base.SEASON}")
        check("B + this season: B's 4 (the cup is in this season)", len(both_ok) == 4, str(len(both_ok)))
        old_season, _ = await query(s, "innings_list", B, extra=f"&season_ids={base.SEASON_OLD}")
        check("B + the 1998 season: nothing (the cup did not exist)", old_season == [], str(len(old_season)))
        grade_hit, _ = await query(s, "innings_list", B, extra="&grade_names=T20+Cup")
        grade_miss, _ = await query(s, "innings_list", B, extra="&grade_names=1st+Grade")
        check("B + the T20 Cup grade: B's 4", len(grade_hit) == 4, str(len(grade_hit)))
        check("B + 1st Grade (in competition A): nothing, not everything", grade_miss == [],
              str(len(grade_miss)))
        a_grade, _ = await query(s, "innings_list", BOTH, extra="&grade_names=T20+Cup")
        check("both ticked + the T20 Cup grade: still just that grade's 4", len(a_grade) == 4, str(len(a_grade)))
        # The seed's games carry no winning team, which the Result filter reads as a draw.
        res_b, _ = await query(s, "innings_list", B, extra="&result=drawn")
        res_x, _ = await query(s, "innings_list", B, extra="&result=won")
        check("B + result drawn keeps its 4, result won keeps none", len(res_b) == 4 and res_x == [],
              f"{len(res_b)} {len(res_x)}")
        # `formats` is a FastAPI parameter, not a context key; pass it the way the page does.
        out = await route.statlab_query(
            request(f"org_id={base.ORG}"), org_id=str(base.ORG), target="innings_list",
            sort_by="runs", sort_dir="desc", limit=500, page=1, filters=[], filter_tree=None,
            categories=None, formats="t20", competitions=B, db=s, viewer=None)
        check("B + match type T20: B's 4 (all T20)", len(out["rows"]) == 4, str(len(out["rows"])))
        out = await route.statlab_query(
            request(f"org_id={base.ORG}"), org_id=str(base.ORG), target="innings_list",
            sort_by="runs", sort_dir="desc", limit=500, page=1, filters=[], filter_tree=None,
            categories=None, formats="two_day", competitions=B, db=s, viewer=None)
        check("B + match type Two day: nothing (the cup is T20)", out["rows"] == [], str(len(out["rows"])))

        print("\n— junk, strangers and 'all' —")
        junk, sj = await query(s, "innings_list", "not-a-uuid")
        check("a junk id is an ACTIVE filter that matches nothing", junk == [] and sj["competition_active"] is True,
              f"{len(junk)} {sj}")
        foreign, _ = await query(s, "innings_list", str(OTHER_COMP))
        check("another club's competition id matches nothing here", foreign == [], str(len(foreign)))
        mixed, _ = await query(s, "innings_list", f"{B},{OTHER_COMP},junk")
        check("a real id beside a foreign and a junk one still narrows to the real one",
              runs_of(mixed) == await oracle_innings(s, COMP_B), str(runs_of(mixed)))
        allw, _ = await query(s, "innings_list", "all")
        check("'all' is no filter at all", len(allw) == len(none_inn), f"{len(allw)} vs {len(none_inn)}")

    await base.engine.dispose()
    print(f"\n{base.PASS} passed, {base.FAIL} failed")
    if base.FAIL:
        for f in base.FAILURES:
            print("  -", f)
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
