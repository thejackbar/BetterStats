"""A player's collectable card reads the figures their profile header reads.

Reported (Applecross, Dec 2026): Emily Ballantyne's card read 43 matches and 456 runs
while her profile read 45 matches, with the note "Includes 1 batting innings (19 runs),
40 bowling spells (0 wickets), 1 fielding dismissal from scorecards we hold that
Cricket Australia's season totals have not counted yet."

Two faults, one report:

1. The card snapshot (`player_cards._FIGURES_SQL`) summed CA's season totals and
   nothing else. The profile header raises those to the scorecards we hold
   (`held_topup`) and raises matches to the Analysis grid. So the two disagreed
   for every player whose held scorecards run ahead of CA.
2. CA's season aggregate often has no spell count (`bowlingInnings` absent, stored
   0). `held_topup` read that as "CA counted no spells", so every held spell
   looked uncounted even when wickets and runs agreed exactly: "40 bowling spells
   (0 wickets)".

Checks, through the shipped `get_player_stats` route body and `club_snapshot`:
  - REPORTED (CA: 2 games, 2 innings 60 runs, no spell count, 3 wkts/40 runs,
    1 catch; held: 3 games, 3 innings 79 runs, 3 spells 3 wkts/40 runs, 2 catches):
    card == profile for matches, runs, wickets and dismissals; no bowling top-up.
  - KNOWN (CA sends a spell count of 1 with 1 wkt/10 runs; held 2 spells 2 wkts/25):
    the bowling block IS raised, spells included (the raise can still happen).
  - UNKNOWN_MORE (CA: no spell count, 1 wkt/10; held 2 spells 2 wkts/25): wickets
    and runs raised, spells not added.

CONTROL: run against the previous commit. Keys are read with `.get`, and the
batched top-up is looked up with getattr, so the control reports failures.

Run on its own database:
  DATABASE_URL=postgresql+asyncpg://postgres@/v_cardprof?host=/tmp&port=5439 \\
  python verification/verify_card_figures_match_profile.py
"""
from __future__ import annotations

import asyncio
import os
import sys
import uuid
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("SECRET_KEY", "verify-secret-key-for-tests-only")

from sqlalchemy import text

import verify_player_cards as base  # its schema builder copies the lifespan DDL the cards need
from app.models.db import Organisation
from app.routers.players import get_player_stats
from app.services import player_cards as cards

try:
    from app.services.competition_ddl import STATEMENTS as COMP_STATEMENTS
except ImportError:  # pragma: no cover
    COMP_STATEMENTS = []

Session = base.Session
engine = base.engine
PASS = FAIL = 0


def check(label: str, ok: bool, detail: str = "") -> None:
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  ok   {label}")
    else:
        FAIL += 1
        print(f"  FAIL {label}{('  -- ' + detail) if detail else ''}")


ORG, OPP = uuid.uuid4(), uuid.uuid4()
SEASON, GRADE = uuid.uuid4(), uuid.uuid4()
REPORTED, KNOWN, UNKNOWN_MORE = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
YEAR = date.today().year if date.today().month >= 7 else date.today().year - 1


async def seed() -> None:
    async with Session() as s:
        async def ex(sql, **kw):
            await s.execute(text(sql), kw)

        await ex("INSERT INTO organisations (id, name, slug, is_active, module_overrides) "
                 "VALUES (:i, 'Profile CC', 'profile-cc', true, CAST('[]' AS JSONB))", i=ORG)
        await ex("INSERT INTO seasons (id, organisation_id, name, year) VALUES (:i, :o, :n, :y)",
                 i=SEASON, o=ORG, n=f"Summer {YEAR}/{str(YEAR + 1)[2:]}", y=YEAR)
        await ex("INSERT INTO grades (id, season_id, name, grassroots_id, category, categories) "
                 "VALUES (:i, :s, 'A Grade', :g, 'senior', ARRAY['senior'])", i=GRADE, s=SEASON, g=str(GRADE))
        for pid, nm in ((REPORTED, "Reported, Emma"), (KNOWN, "Known, Kim"), (UNKNOWN_MORE, "More, Mel")):
            await ex("INSERT INTO players (id, organisation_id, name, grassroots_id, is_player, status, is_public) "
                     "VALUES (:i, :o, :n, :g, true, 'active', true)", i=pid, o=ORG, n=nm, g=str(pid))

        async def game(days_ago):
            gid = uuid.uuid4()
            await ex("INSERT INTO games (id, grade_id, played_at, result, home_org_id, away_org_id, "
                     " match_format, status) VALUES (:i, :g, :d, 'WIN', :h, :x, 'One Day', 'COMPLETED')",
                     i=gid, g=GRADE, d=date.today() - timedelta(days=days_ago), h=ORG, x=OPP)
            return gid

        async def bat(gid, pid, runs):
            await ex("INSERT INTO batting_innings (game_id, player_id, innings_number, runs, balls, fours, sixes, "
                     " not_out, dismissal_type, did_not_bat) VALUES (:g, :p, 1, :r, 20, 0, 0, false, 'caught', false)",
                     g=gid, p=pid, r=runs)
            await ex("INSERT INTO game_appearances (game_id, player_id) VALUES (:g, :p) ON CONFLICT DO NOTHING",
                     g=gid, p=pid)

        async def bowl(gid, pid, wkts, runs):
            await ex("INSERT INTO bowling_spells (game_id, player_id, innings_number, overs, maidens, runs, wickets) "
                     "VALUES (:g, :p, 2, 4.0, 0, :r, :w)", g=gid, p=pid, r=runs, w=wkts)

        async def field(gid, pid, catches):
            await ex("INSERT INTO fielding_stats (game_id, player_id, catches, catches_wk, run_outs, stumpings) "
                     "VALUES (:g, :p, :c, 0, 0, 0)", g=gid, p=pid, c=catches)

        async def pss(pid, **kw):
            cols = {"matches": 0, "batting_innings": 0, "runs": 0, "not_outs": 0, "bowling_innings": 0,
                    "wickets": 0, "runs_conceded": 0, "catches": 0, "catches_wk": 0, "run_outs": 0,
                    "stumpings": 0}
            cols.update(kw)
            await ex(f"INSERT INTO player_season_stats (player_id, season_id, {', '.join(cols)}, source) "
                     f"VALUES (:p, :s, {', '.join(':' + k for k in cols)}, 'api')", p=pid, s=SEASON, **cols)

        # REPORTED: three held games; CA has counted two of them for batting and fielding,
        # and every wicket and run conceded, but sent no spell count.
        g1, g2, g3 = await game(30), await game(20), await game(6)
        for g, r in ((g1, 30), (g2, 30), (g3, 19)):
            await bat(g, REPORTED, r)
        for g, w, r in ((g1, 1, 10), (g2, 2, 15), (g3, 0, 15)):
            await bowl(g, REPORTED, w, r)
        await field(g1, REPORTED, 1)
        await field(g3, REPORTED, 1)
        await pss(REPORTED, matches=2, batting_innings=2, runs=60, bowling_innings=0, wickets=3,
                  runs_conceded=40, catches=1)

        # KNOWN: CA sends a spell count, and is a spell behind.
        k1, k2 = await game(25), await game(5)
        await bat(k1, KNOWN, 10)
        await bowl(k1, KNOWN, 1, 10)
        await bowl(k2, KNOWN, 1, 15)
        await pss(KNOWN, matches=2, batting_innings=1, runs=10, bowling_innings=1, wickets=1, runs_conceded=10)

        # UNKNOWN_MORE: no spell count, but held wickets and runs run ahead.
        u1, u2 = await game(24), await game(4)
        await bat(u1, UNKNOWN_MORE, 10)
        await bowl(u1, UNKNOWN_MORE, 1, 10)
        await bowl(u2, UNKNOWN_MORE, 1, 15)
        await pss(UNKNOWN_MORE, matches=2, batting_innings=1, runs=10, bowling_innings=0, wickets=1,
                  runs_conceded=10)
        await s.commit()


async def profile(s, pid):
    return await get_player_stats(player_id=str(pid), db=s, season_id=None, grade_id=None, last_n_games=None,
                                  start_date=None, end_date=None, categories=None, formats=None,
                                  competitions=None, grades=None)


def _num(v):
    return None if v is None else round(float(v), 2)


def g(d, *keys):
    for k in keys:
        d = (d or {}).get(k) if isinstance(d, dict) else None
    return d


async def main() -> None:
    await base.build_schema()
    async with engine.begin() as conn:
        for stmt in COMP_STATEMENTS:
            await conn.execute(text(stmt))
    await seed()

    async with Session() as s:
        club = await s.get(Organisation, ORG)
        cards.forget(ORG)
        snap = await cards.club_snapshot(s, club, fresh=True)
        figs = snap["figs"]

    for pid, label in ((REPORTED, "REPORTED"), (KNOWN, "KNOWN"), (UNKNOWN_MORE, "UNKNOWN_MORE")):
        async with Session() as s:
            st = await profile(s, pid)
        bat, bowl, fld = st.get("career_batting") or {}, st.get("career_bowling") or {}, st.get("career_fielding") or {}
        f = figs.get(str(pid)) or {}
        print(f"\n{label}: profile games {bat.get('games')} runs {bat.get('total_runs')} wkts "
              f"{bowl.get('total_wickets')} dism {fld.get('total_dismissals')} | card {f}")
        check(f"{label}: card matches == profile matches ({f.get('matches')} vs {bat.get('games')})",
              f.get("matches") == bat.get("games"))
        check(f"{label}: card runs == profile runs ({f.get('runs')} vs {bat.get('total_runs')})",
              f.get("runs") == bat.get("total_runs"))
        check(f"{label}: card wickets == profile wickets ({f.get('wickets')} vs {bowl.get('total_wickets')})",
              f.get("wickets") == bowl.get("total_wickets"))
        check(f"{label}: card bowling average == profile ({f.get('bowl_avg')} vs {bowl.get('average')})",
              _num(f.get("bowl_avg")) == _num(bowl.get("average")))
        if fld.get("total_dismissals") is not None:
            check(f"{label}: card dismissals == profile ({f.get('dismissals')} vs {fld.get('total_dismissals')})",
                  f.get("dismissals") == fld.get("total_dismissals"))
        if label == "REPORTED":
            check("REPORTED: profile reads the held 79 runs (the top-up applies)", bat.get("total_runs") == 79,
                  str(bat.get("total_runs")))
            check("REPORTED: profile reads 3 matches (the held games)", bat.get("games") == 3, str(bat.get("games")))
            check("REPORTED: card reads 2 catches (the held one CA missed)", f.get("dismissals") == 2,
                  str(f.get("dismissals")))
            check("REPORTED: no bowling top-up when wickets and runs agree and CA sent no spell count",
                  not g(bowl, "topped_up"), str(g(bowl, "topped_up")))
            check("REPORTED: the batting top-up is still reported (1 innings, 19 runs)",
                  g(bat, "topped_up", "innings") == 1 and g(bat, "topped_up", "runs") == 19,
                  str(g(bat, "topped_up")))
        if label == "KNOWN":
            check("KNOWN: bowling raised with the spell CA has not counted (1 spell, 1 wicket)",
                  g(bowl, "topped_up", "spells") == 1 and g(bowl, "topped_up", "wickets") == 1,
                  str(g(bowl, "topped_up")))
            check("KNOWN: profile wickets 2", bowl.get("total_wickets") == 2, str(bowl.get("total_wickets")))
        if label == "UNKNOWN_MORE":
            check("UNKNOWN_MORE: wickets raised to the held 2", bowl.get("total_wickets") == 2,
                  str(bowl.get("total_wickets")))
            check("UNKNOWN_MORE: no spells claimed as uncounted when CA sent no spell count",
                  g(bowl, "topped_up", "spells") == 0 and g(bowl, "topped_up", "wickets") == 1,
                  str(g(bowl, "topped_up")))

    print(f"\n{PASS} passed, {FAIL} failed")
    await engine.dispose()
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    asyncio.run(main())
