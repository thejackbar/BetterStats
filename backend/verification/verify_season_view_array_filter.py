"""Verification: a player filter given as an ARRAY reaches the season view's per-innings rollups.

Reported Dec 2026 (Payneham, Shoalwater Bay, Applecross): the club home page took ~30s, "Milestones in
reach" ran for a very long time and every player page was slow. Milestones, Records, the leaderboards and
StatLab all read `v_effective_player_season_stats` with `pss.player_id = ANY(CAST(:ids AS uuid[]))` (stats
guide rule 11). The `api_scorecard` and `manual_game` branches rolled up `keys`, `bat`, `bowl` and `field`
as four CTEs LEFT JOINed on (player, season, grade). Postgres pushes a constant player id across that join
(an equivalence class) but NOT an array: it reached `keys` only, so `bat`, `bowl` and `field` aggregated
every re-sourced game and every typed game on the platform on each read, and the join then threw all but
the asked-for players away. One player cost 0.7s on 6,000 games and 4.3s on 30,000, linearly, and a
profile or the Milestones panel makes a dozen such reads.

The rollups are now one relation grouped once (a row per match, innings, spell and fielding line), so the
qual goes through GROUP BY and UNION ALL into every arm. This builds a platform with several clubs, two of
them with re-sourced seasons AND typed games, and checks:

  * the rows for a player read through an array equal the rows read through a constant, every column and
    every source, for players with two innings, did-not-bat lines, ties at the top, wicketless spells and
    fielding lines;
  * the plan of the array read touches the per-innings tables only for the asked-for player (the property
    that was lost), for one player and for three players of two clubs;
  * `game_status.looks_unplayed_sql` (now a CASE, cheapest probe first) agrees with the plain AND it
    replaced on every combination of status, innings totals, batting line and bowling spell.

Run:  DATABASE_URL=postgresql+asyncpg://root@/sa_verify?host=/var/run/postgresql \
      python verification/verify_season_view_array_filter.py       (owns the database: it drops the schema)

CONTROL: against the commit before this change (`git stash` the two files, or check out their previous
text) the plan checks FAIL (every per-innings table is read whole) and the equality and truth-table checks
still pass, which is the point: the answer was always right, it was only found the slow way.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("SECRET_KEY", "verify-secret-key-for-tests-only")

from sqlalchemy import text

PASS = FAIL = 0

CLUBS, SEASONS, GRADES, GAMES, PLAYERS = 4, 10, 6, 16, 100

INNINGS_TABLES = ("batting_innings", "bowling_spells", "fielding_stats",
                  "manual_batting_innings", "manual_bowling_spells", "manual_fielding_stats")


def check(label, got, want=True):
    global PASS, FAIL
    if got == want:
        PASS += 1
        print(f"  ok   {label}")
    else:
        FAIL += 1
        print(f"  FAIL {label}: got {got!r}, want {want!r}")


# Awkward data: a second innings, did-not-bat lines, null runs, ties at the top with different not-out flags,
# wicketless and five-wicket spells, fielding, reserves, called-off and empty games, a shared fixture.
MESSY = [
    """INSERT INTO batting_innings (game_id, player_id, innings_number, batting_position, runs, balls, fours, sixes,
                                   dismissal_type, not_out, did_not_bat)
       SELECT game_id, player_id, 2, batting_position, (hashtext(player_id::text||game_id::text||'x')&127), 30, 2, 1,
              'caught', (hashtext(game_id::text||player_id::text||'n')&3)=0, FALSE
       FROM batting_innings WHERE hashtext(game_id::text||player_id::text)%5=0""",
    "UPDATE batting_innings SET did_not_bat = TRUE, runs = NULL WHERE hashtext(game_id::text||player_id::text||'d')%10=0 AND innings_number=1",
    "UPDATE batting_innings SET runs = 100, not_out = (innings_number = 2) WHERE hashtext(game_id::text||player_id::text||'t')%40=0",
    """UPDATE bowling_spells SET wickets = (hashtext(game_id::text||player_id::text||'w')&7) % 7,
              runs = 10 + (hashtext(game_id::text||player_id::text||'r')&31),
              overs = 1 + (hashtext(player_id::text||game_id::text)&7) + ((hashtext(game_id::text||player_id::text)&7)%6)/10.0,
              maidens = hashtext(game_id::text||'m')&3, wides = hashtext(game_id::text||'wd')&3, no_balls = hashtext(game_id::text||'nb')&1""",
    "UPDATE bowling_spells SET wickets = 5, runs = 20 + (hashtext(game_id::text||player_id::text||'z')&7) WHERE hashtext(game_id::text||player_id::text||'f')%25=0",
    """INSERT INTO fielding_stats (game_id, player_id, catches, catches_wk, run_outs, stumpings)
       SELECT game_id, player_id, hashtext(game_id::text||player_id::text||'c')&3, (hashtext(game_id::text||player_id::text||'k')&1),
              hashtext(game_id::text||'ro')&1, hashtext(game_id::text||'st')&1
       FROM game_appearances WHERE hashtext(game_id::text||player_id::text||'fld')%3=0""",
    "UPDATE game_appearances SET is_reserve = TRUE WHERE hashtext(game_id::text||player_id::text||'rs')%30=0",
    "UPDATE games SET ca_called_off = TRUE WHERE hashtext(id::text||'co')%80=0",
    "UPDATE games SET status = 'ABANDONED' WHERE hashtext(id::text||'ab')%60=0",
    "UPDATE games SET status = 'UPCOMING' WHERE hashtext(id::text||'up')%90=0",
    "CREATE TEMP TABLE emp AS SELECT id FROM games WHERE hashtext(id::text||'em')%12=0",
    "UPDATE games SET innings_totals = NULL, status = CASE WHEN hashtext(id::text)%2=0 THEN NULL ELSE 'COMPLETED' END WHERE id IN (SELECT id FROM emp)",
    "DELETE FROM batting_innings WHERE game_id IN (SELECT id FROM emp)",
    "DELETE FROM bowling_spells WHERE game_id IN (SELECT id FROM emp)",
    "DELETE FROM fielding_stats WHERE game_id IN (SELECT id FROM emp)",
    # a shared fixture: filed under club-2's season, also club-1's by home/away, club-1's players named on it
    """CREATE TEMP TABLE sh AS
       SELECT g.id, s.organisation_id AS owner FROM games g JOIN grades gr ON gr.id=g.grade_id JOIN seasons s ON s.id=gr.season_id
       JOIN organisations o ON o.id = s.organisation_id WHERE o.slug='club-2' AND hashtext(g.id::text||'sh')%10=0""",
    "UPDATE games g SET home_org_id = sh.owner, away_org_id = (SELECT id FROM organisations WHERE slug='club-1') FROM sh WHERE sh.id=g.id",
    """INSERT INTO game_appearances (game_id, player_id, team_name)
       SELECT sh.id, pl.id, 'T' FROM sh JOIN LATERAL (SELECT p.id FROM players p JOIN organisations o ON o.id=p.organisation_id
              WHERE o.slug='club-1' ORDER BY hashtext(p.id::text||sh.id::text) LIMIT 11) pl ON TRUE""",
    """INSERT INTO batting_innings (game_id, player_id, innings_number, batting_position, runs, balls, fours, sixes, dismissal_type, not_out, did_not_bat)
       SELECT ga.game_id, ga.player_id, 1, 3, (hashtext(ga.player_id::text||ga.game_id::text)&63), 20, 1, 0, 'bowled', FALSE, FALSE
       FROM game_appearances ga JOIN sh ON sh.id=ga.game_id JOIN players p ON p.id=ga.player_id
       JOIN organisations o ON o.id=p.organisation_id AND o.slug='club-1'""",
]

# Typed games: unpaired manual games in seasons that are not re-sourced, so the `manual_game` branch rolls them up.
MANUAL = [
    """INSERT INTO seasons (id, organisation_id, name, year, import_authoritative)
       SELECT gen_random_uuid(), o.id, 'Summer '||(2012-y)||'/'||(2013-y), 2012-y, FALSE
       FROM organisations o, generate_series(1,4) y""",
    "INSERT INTO grades (id, season_id, name) SELECT gen_random_uuid(), s.id, 'Grade '||g FROM seasons s, generate_series(1,3) g WHERE s.import_authoritative = FALSE",
    """INSERT INTO manual_games (id, organisation_id, season_id, grade_id, played_at, pair_prefers_import)
       SELECT gen_random_uuid(), s.organisation_id, s.id, gr.id, DATE '2008-01-01' + (random()*1500)::int, FALSE
       FROM seasons s JOIN grades gr ON gr.season_id = s.id, generate_series(1,10) k WHERE s.import_authoritative = FALSE""",
    "CREATE TEMP TABLE mg AS SELECT id, organisation_id FROM manual_games",
    """INSERT INTO manual_batting_innings (manual_game_id, player_id, runs, balls, fours, sixes, not_out, did_not_bat)
       SELECT mg.id, pl.id, (hashtext(pl.id::text||mg.id::text)&127), 25, 2, 0, (hashtext(mg.id::text||pl.id::text)&3)=0,
              (hashtext(mg.id::text||pl.id::text||'d')%12)=0
       FROM mg JOIN LATERAL (SELECT p.id FROM players p WHERE p.organisation_id = mg.organisation_id
                             ORDER BY hashtext(p.id::text||mg.id::text) LIMIT 12) pl ON TRUE""",
    """INSERT INTO manual_bowling_spells (manual_game_id, player_id, overs, maidens, runs, wickets, wides, no_balls)
       SELECT mg.id, pl.id, 1+(hashtext(pl.id::text||mg.id::text)&7)+((hashtext(mg.id::text||pl.id::text)&7)%6)/10.0, hashtext(mg.id::text)&3,
              10+(hashtext(pl.id::text||mg.id::text||'r')&31), (hashtext(pl.id::text||mg.id::text||'w')&7)%7, hashtext(mg.id::text||'wd')&3, hashtext(mg.id::text||'nb')&1
       FROM mg JOIN LATERAL (SELECT p.id FROM players p WHERE p.organisation_id = mg.organisation_id
                             ORDER BY hashtext(mg.id::text||p.id::text) LIMIT 6) pl ON TRUE""",
    """INSERT INTO manual_fielding_stats (manual_game_id, player_id, catches, catches_wk, run_outs, stumpings)
       SELECT mg.id, pl.id, hashtext(pl.id::text||mg.id::text||'c')&3, hashtext(pl.id::text||mg.id::text||'k')&1, hashtext(mg.id::text||'ro')&1, hashtext(mg.id::text||'st')&1
       FROM mg JOIN LATERAL (SELECT p.id FROM players p WHERE p.organisation_id = mg.organisation_id
                             ORDER BY hashtext(mg.id::text||p.id::text||'f') LIMIT 5) pl ON TRUE""",
]

PROD_INDEXES = [
    "CREATE INDEX IF NOT EXISTS ix_batting_innings_player ON batting_innings (player_id)",
    "CREATE INDEX IF NOT EXISTS ix_batting_innings_game ON batting_innings (game_id)",
    "CREATE INDEX IF NOT EXISTS ix_bowling_spells_player ON bowling_spells (player_id)",
    "CREATE INDEX IF NOT EXISTS ix_bowling_spells_game ON bowling_spells (game_id)",
    "CREATE INDEX IF NOT EXISTS ix_fielding_stats_player ON fielding_stats (player_id)",
    "CREATE INDEX IF NOT EXISTS ix_fielding_stats_game ON fielding_stats (game_id)",
    "CREATE INDEX IF NOT EXISTS ix_games_grade ON games (grade_id)",
    "CREATE INDEX IF NOT EXISTS ix_game_appearances_player ON game_appearances (player_id)",
    "CREATE INDEX IF NOT EXISTS ix_game_appearances_game ON game_appearances (game_id)",
    # migration 037: the typed-game tables are found by player in production
    "CREATE INDEX IF NOT EXISTS ix_manual_batting_player ON manual_batting_innings (player_id)",
    "CREATE INDEX IF NOT EXISTS ix_manual_bowling_player ON manual_bowling_spells (player_id)",
    "CREATE INDEX IF NOT EXISTS ix_manual_fielding_player ON manual_fielding_stats (player_id)",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_grade_season_grassroots ON grades (season_id, grassroots_id)",
    "CREATE INDEX IF NOT EXISTS idx_games_home_org_id ON games (home_org_id) WHERE home_org_id IS NOT NULL",
    "CREATE INDEX IF NOT EXISTS idx_games_away_org_id ON games (away_org_id) WHERE away_org_id IS NOT NULL",
]


async def build(engine):
    from app.models.db import Base
    from app.services.competition_ddl import STATEMENTS as COMP_DDL
    from app.services.superseded_ddl import STATEMENTS as SUPERSEDED_DDL
    from _view_ddl import view_statements
    from verify_merge_carry import EXTRA_DDL

    async with engine.begin() as conn:
        await conn.execute(text("DROP SCHEMA public CASCADE"))
        await conn.execute(text("CREATE SCHEMA public"))
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS pgcrypto"))
        await conn.run_sync(Base.metadata.create_all)
        await conn.execute(text("ALTER TABLE games ADD COLUMN IF NOT EXISTS innings_totals JSONB"))
        for stmt in COMP_DDL:
            await conn.execute(text(stmt))
        for stmt in EXTRA_DDL:
            await conn.execute(text(stmt))
        await conn.execute(text("""
            CREATE TABLE IF NOT EXISTS grade_merge_logs (
                id SERIAL PRIMARY KEY, merged_at TIMESTAMPTZ DEFAULT NOW(),
                org_id UUID NOT NULL, canonical_name TEXT NOT NULL,
                alias_name TEXT NOT NULL, undone_at TIMESTAMPTZ)"""))
        await conn.execute(text("""
            CREATE TABLE IF NOT EXISTS season_aliases (
                id SERIAL PRIMARY KEY, merged_at TIMESTAMPTZ DEFAULT NOW(), org_id UUID NOT NULL,
                canonical_season_id UUID NOT NULL REFERENCES seasons(id) ON DELETE CASCADE,
                alias_season_id UUID NOT NULL REFERENCES seasons(id) ON DELETE CASCADE,
                undone_at TIMESTAMPTZ)"""))
        for tbl, col in (await conn.execute(text(
                "SELECT table_name, column_name FROM information_schema.columns "
                "WHERE table_schema = 'public' AND data_type = 'json'"))).all():
            await conn.execute(text(f'ALTER TABLE "{tbl}" ALTER COLUMN "{col}" TYPE jsonb USING "{col}"::text::jsonb'))
        for name, sql in view_statements():
            await conn.execute(text(f"DROP VIEW IF EXISTS {name} CASCADE"))
            await conn.execute(text(sql.replace("OR REPLACE ", "")))
        for stmt in SUPERSEDED_DDL:
            await conn.execute(text(stmt))
        for ix in PROD_INDEXES:
            await conn.execute(text(ix))

        await conn.execute(text("SELECT setseed(0.42)"))  # the same data, so the same plans, every run
        await conn.execute(text(f"""
            INSERT INTO organisations (id, name, slug, is_active)
            SELECT gen_random_uuid(), 'Club '||c, 'club-'||c, true FROM generate_series(1,{CLUBS}) c"""))
        await conn.execute(text("CREATE TEMP TABLE o AS SELECT id, row_number() OVER (ORDER BY slug) AS n FROM organisations"))
        # club-1 and club-2 are re-sourced; club-3 is not
        await conn.execute(text(f"""
            INSERT INTO seasons (id, organisation_id, name, year, import_authoritative)
            SELECT gen_random_uuid(), o.id, 'Summer '||(2026-y)||'/'||(2027-y), 2026-y, o.n <= 2
            FROM o, generate_series(1,{SEASONS}) y"""))
        await conn.execute(text(f"INSERT INTO grades (id, season_id, name) SELECT gen_random_uuid(), s.id, 'Grade '||g FROM seasons s, generate_series(1,{GRADES}) g"))
        await conn.execute(text(f"""
            INSERT INTO players (id, organisation_id, name, grassroots_id, is_player)
            SELECT gen_random_uuid(), o.id, 'Player '||o.n||'-'||p, gen_random_uuid()::text, TRUE FROM o, generate_series(1,{PLAYERS}) p"""))
        await conn.execute(text(f"""
            INSERT INTO games (id, grade_id, played_at, status, innings_totals)
            SELECT gen_random_uuid(), gr.id, DATE '2015-01-01' + (random()*3000)::int,
                   CASE WHEN random() < 0.02 THEN NULL ELSE 'COMPLETED' END,
                   CASE WHEN random() < 0.03 THEN NULL
                        ELSE jsonb_build_array(jsonb_build_object('innings_number',1,'runs_scored',150,'wickets',6),
                                               jsonb_build_object('innings_number',2,'runs_scored',120,'wickets',10)) END
            FROM grades gr, generate_series(1,{GAMES}) k"""))
        await conn.execute(text("CREATE TEMP TABLE gm AS SELECT g.id gid, s.organisation_id oid FROM games g JOIN grades gr ON gr.id=g.grade_id JOIN seasons s ON s.id=gr.season_id"))
        await conn.execute(text("""
            INSERT INTO game_appearances (game_id, player_id, team_name)
            SELECT gm.gid, pl.id, 'T' FROM gm
            JOIN LATERAL (SELECT p.id FROM players p WHERE p.organisation_id = gm.oid ORDER BY hashtext(p.id::text||gm.gid::text) LIMIT 22) pl ON TRUE"""))
        await conn.execute(text("""
            INSERT INTO batting_innings (game_id, player_id, innings_number, batting_position, runs, balls, fours, sixes, dismissal_type, not_out, did_not_bat)
            SELECT ga.game_id, ga.player_id, 1, 1+(hashtext(ga.player_id::text||ga.game_id::text)&7), (hashtext(ga.player_id::text||ga.game_id::text)&63), 20, 1, 0, 'bowled', FALSE, FALSE
            FROM (SELECT *, row_number() OVER (PARTITION BY game_id ORDER BY player_id) rn FROM game_appearances) ga WHERE ga.rn <= 11"""))
        await conn.execute(text("""
            INSERT INTO bowling_spells (game_id, player_id, innings_number, overs, runs, wickets)
            SELECT ga.game_id, ga.player_id, 1, 4, 20, 1
            FROM (SELECT *, row_number() OVER (PARTITION BY game_id ORDER BY player_id DESC) rn FROM game_appearances) ga WHERE ga.rn <= 6"""))
        for st in MESSY + MANUAL:
            await conn.execute(text(st))
        await conn.execute(text("ANALYZE"))


def aggregate_inputs(node, acc=None):
    """Rows fed into every aggregate keyed by a player, from an EXPLAIN (ANALYZE, FORMAT JSON) tree.

    This is the property that was lost. A table scan is no measure of it: on a small table the planner
    may fairly read the whole thing and hash-join it to a handful of rows. What matters is how many rows
    reach the per-(player, season, grade) aggregation, which was every re-sourced and typed game on the
    platform whenever the player filter was an array.
    """
    acc = [] if acc is None else acc
    kids = node.get("Plans", []) or []
    if "Aggregate" in node.get("Node Type", "") and "player_id" in " ".join(node.get("Group Key", []) or []):
        fed = sum(k.get("Actual Rows", 0) * k.get("Actual Loops", 1) for k in kids)
        acc.append((fed, node.get("Group Key")))
    for k in kids:
        aggregate_inputs(k, acc)
    return acc


async def main():
    from app.models.db import engine, async_session_maker
    from app.services import game_status as gs

    await build(engine)

    async with async_session_maker() as s:
        await s.execute(text("SET jit = off"))
        pids = [str(r[0]) for r in (await s.execute(text(
            "SELECT p.id FROM players p JOIN organisations o ON o.id = p.organisation_id "
            "WHERE o.slug IN ('club-1','club-2','club-3') ORDER BY p.name LIMIT 600"))).all()]
        by_club = {}
        for r in (await s.execute(text(
                "SELECT o.slug, p.id::text FROM players p JOIN organisations o ON o.id = p.organisation_id ORDER BY p.name"))).all():
            by_club.setdefault(r[0], []).append(r[1])
        totals = {t: (await s.execute(text(f"SELECT count(*) FROM {t}"))).scalar() for t in INNINGS_TABLES}

        print("\n# The data is awkward enough to mean something")
        srcs = {r[0]: r[1] for r in (await s.execute(text(
            "SELECT source, count(*) FROM v_effective_player_season_stats GROUP BY source"))).all()}
        check("the view has api_scorecard rows", srcs.get("api_scorecard", 0) > 1000)
        check("the view has manual_game rows", srcs.get("manual_game", 0) > 100)
        two_inn = (await s.execute(text("SELECT count(*) FROM (SELECT 1 FROM batting_innings GROUP BY game_id, player_id HAVING count(*) > 1) x"))).scalar()
        check("some players batted twice in a match", two_inn > 50)

        print("\n# An array read returns exactly the rows a constant read does")
        sample = [by_club["club-1"][0], by_club["club-1"][7], by_club["club-2"][3], by_club["club-3"][5]]
        for pid in sample:
            via_const = (await s.execute(text(
                "SELECT * FROM v_effective_player_season_stats pss WHERE pss.player_id = CAST(:p AS uuid) "
                "ORDER BY source, season_id, grade_id NULLS FIRST"), {"p": pid})).all()
            via_array = (await s.execute(text(
                "SELECT * FROM v_effective_player_season_stats pss WHERE pss.player_id = ANY(CAST(:p AS uuid[])) "
                "ORDER BY source, season_id, grade_id NULLS FIRST"), {"p": [pid]})).all()
            check(f"player {pid[:8]}: {len(via_const)} rows, array = constant", via_array == via_const)
            check(f"player {pid[:8]}: has rows to compare", len(via_const) > 0)
        many = by_club["club-1"][:20] + by_club["club-2"][:20]
        solo = {}
        for pid in many:
            for r in (await s.execute(text(
                    "SELECT * FROM v_effective_player_season_stats pss WHERE pss.player_id = CAST(:p AS uuid)"), {"p": pid})).all():
                solo[tuple(map(str, r))] = 1
        batch = {tuple(map(str, r)): 1 for r in (await s.execute(text(
            "SELECT * FROM v_effective_player_season_stats pss WHERE pss.player_id = ANY(CAST(:p AS uuid[]))"), {"p": many})).all()}
        check("forty players in one array read = forty single reads", set(batch) == set(solo))

        print("\n# The array read touches the per-innings tables only for the asked-for players (the lost property)")

        async def biggest_aggregate_input(ids):
            plan = (await s.execute(text(
                "EXPLAIN (ANALYZE, FORMAT JSON) SELECT * FROM v_effective_player_season_stats pss "
                "WHERE pss.player_id = ANY(CAST(:p AS uuid[]))"), {"p": ids})).scalar()
            plan = plan if isinstance(plan, list) else json.loads(plan)
            return max(aggregate_inputs(plan[0]["Plan"]), key=lambda x: x[0])

        async def players_rows(ids):
            n = 0
            for t in (*INNINGS_TABLES, "game_appearances"):
                n += (await s.execute(text(f"SELECT count(*) FROM {t} WHERE player_id = ANY(CAST(:p AS uuid[]))"),
                                      {"p": ids})).scalar()
            return n

        platform = sum(totals.values())
        for label, ids in (("one player", [by_club["club-1"][0]]),
                           ("three players of two clubs", [by_club["club-1"][0], by_club["club-2"][1], by_club["club-3"][2]])):
            fed, key = await biggest_aggregate_input(ids), None
            fed, key = fed
            own = await players_rows(ids)
            print(f"      {label}: the biggest player-keyed aggregate was fed {fed} rows; the players hold {own}; "
                  f"the platform holds {platform}")
            check(f"{label}: no per-player aggregate is fed more than a few times the players' own rows", fed <= 8 * own + 100)
            check(f"{label}: ...and far fewer than the platform's ({fed} of {platform})", fed * 10 < platform)

        print("\n# looks_unplayed_sql: the CASE agrees with the plain AND it replaced, on every combination")
        await s.execute(text("""
            CREATE TEMP TABLE tt_games (id uuid PRIMARY KEY, status text, innings_totals jsonb, bat int, bowl int)"""))
        statuses = [None, "COMPLETED", "UPCOMING", "ABANDONED", "LIVE", "CANCELLED"]
        totals_opts = {"none": None, "scored": [{"runs_scored": 120, "wickets": 4}], "unscored": [{"runs_scored": 0, "wickets": 0}],
                       "junk": [{"runs_scored": "abc", "wickets": None}], "notarray": {"x": 1}}
        i = 0
        for st in statuses:
            for tk, tv in totals_opts.items():
                for bat in (0, 1, 2):          # none, a real line, did-not-bat only
                    for bowl in (0, 1):
                        i += 1
                        await s.execute(text("INSERT INTO tt_games (id, status, innings_totals, bat, bowl) VALUES (gen_random_uuid(), :s, CAST(:t AS jsonb), :b, :w)"),
                                        {"s": st, "t": json.dumps(tv) if tv is not None else None, "b": bat, "w": bowl})
        # real rows behind the flags, in a throwaway club
        await s.execute(text("INSERT INTO organisations (id, name, slug, is_active) VALUES (gen_random_uuid(), 'TT', 'tt', true)"))
        # the predicate reads `games`, `batting_innings` and `bowling_spells`: build real games for each row
        await s.execute(text("""
            INSERT INTO seasons (id, organisation_id, name, year) SELECT gen_random_uuid(), id, 'TT', 2020 FROM organisations WHERE slug = 'tt'"""))
        await s.execute(text("""
            INSERT INTO grades (id, season_id, name) SELECT gen_random_uuid(), s.id, 'TT' FROM seasons s WHERE s.name = 'TT'"""))
        await s.execute(text("""
            INSERT INTO games (id, grade_id, played_at, status, innings_totals)
            SELECT t.id, (SELECT gr.id FROM grades gr WHERE gr.name = 'TT' LIMIT 1), DATE '2020-01-01', t.status, t.innings_totals FROM tt_games t"""))
        await s.execute(text("INSERT INTO players (id, organisation_id, name, grassroots_id, is_player) SELECT gen_random_uuid(), id, 'TT P', gen_random_uuid()::text, TRUE FROM organisations WHERE slug = 'tt'"))
        await s.execute(text("""
            INSERT INTO batting_innings (game_id, player_id, innings_number, batting_position, runs, balls, fours, sixes, dismissal_type, not_out, did_not_bat)
            SELECT t.id, (SELECT id FROM players WHERE name = 'TT P'), 1, 1, CASE WHEN t.bat = 1 THEN 10 ELSE NULL END, 5, 0, 0, 'bowled', FALSE, t.bat = 2
            FROM tt_games t WHERE t.bat > 0"""))
        await s.execute(text("""
            INSERT INTO bowling_spells (game_id, player_id, innings_number, overs, runs, wickets)
            SELECT t.id, (SELECT id FROM players WHERE name = 'TT P'), 1, 2, 10, 0 FROM tt_games t WHERE t.bowl = 1"""))
        old = (f"(({{g}}.status IS NULL OR {{g}}.status IN ({gs.INFERABLE_STATUS_SQL})) AND {gs._scored_innings_sql('{g}')} = 0 "
               f"AND NOT EXISTS (SELECT 1 FROM batting_innings _rb WHERE _rb.game_id = {{g}}.id AND NOT COALESCE(_rb.did_not_bat, FALSE)) "
               f"AND NOT EXISTS (SELECT 1 FROM bowling_spells _rw WHERE _rw.game_id = {{g}}.id))").replace("{g}", "g")
        row = (await s.execute(text(
            f"SELECT count(*), count(*) FILTER (WHERE {old} IS DISTINCT FROM {gs.looks_unplayed_sql('g')}), "
            f"count(*) FILTER (WHERE {gs.looks_unplayed_sql('g')}) FROM games g WHERE g.id IN (SELECT id FROM tt_games)"))).one()
        check(f"{row[0]} combinations of status, totals, batting line and spell", row[0], len(statuses) * len(totals_opts) * 3 * 2)
        check("the CASE and the plain AND disagree on none of them", row[1], 0)
        check("some combinations read as unplayed and some as played (the test can fail)", 0 < row[2] < row[0])

    print(f"\n{PASS} passed, {FAIL} failed")
    sys.exit(1 if FAIL else 0)


asyncio.run(main())
