"""Verification: StatLab answers venue questions (v9.170.5).

The club asked for its all-time record at a ground, and for who performs there, to help
selection. BetterIQ's Ask said venue records were not tracked and StatLab had no venue
filter, although every game carries its ground. This checks, through the shipped code:

  * `record_by_venue` (derived): one row per ground with W/L/D, a game with no roster line
    counted as a match under `unknown` and never as a draw, a game with no ground kept as
    "Venue not recorded" (last), and every match filter (venue, result, player) narrowing it.
  * the `venue` match filter on `player_career`, `innings_list` and `match_list`, which
    takes part of a name, and leaves out a season total that has no games behind it.
  * the `venue` column on the match, innings and spell lists.
  * `/statlab/picker-values?kind=venue`: the club's grounds busiest first, no blank, none
    from a game the club did not play in.
  * `/statlab/derived/record_by_venue?venue=...` and `/statlab/query?venue=...` through the
    route (the query-string whitelist).
  * Ask IQ's `statlab_report` with `venue` and `derived=record_by_venue`: kept, previewed and
    carried on the Send to StatLab link.

Each "narrowed" check sits beside one showing the same rows are there without the filter, so
a pass is not an always-empty answer.

CONTROL: against the previous commit every venue check fails (the report is unknown, the
filter is ignored, the column and picker are missing) and is reported, not crashed on.

Run:  DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/bstest \\
      python verification/verify_statlab_venue.py
"""
from __future__ import annotations

import asyncio
import sys
import uuid
from datetime import date
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import verify_rate_coverage as base  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.services import statlab  # noqa: E402

def check(label, ok, detail=""):
    base.check(label, bool(ok), "" if ok else str(detail)[:300])

ORG = uuid.uuid4()
OTHER = uuid.uuid4()
SEASON = uuid.uuid4()
OTHER_SEASON = uuid.uuid4()
GRADE = uuid.uuid4()
OTHER_GRADE = uuid.uuid4()
ANNA = uuid.uuid4()     # plays every game
BEN = uuid.uuid4()      # plays only the two Ray Marshall games
CARL = uuid.uuid4()     # a season total only, no games
STRANGER = uuid.uuid4()  # the other club's player

US = "Our Club 1st XI"
HOME = "Wanneroo Oval"
RM1 = "Ray Marshall Park Oval 1"
RM2 = "Ray Marshall Park Oval 2"
NOT_RECORDED = getattr(statlab, "VENUE_NOT_RECORDED", "Venue not recorded")


async def seed(s) -> dict:
    async def ex(sql, **kw):
        await s.execute(text(sql), kw)

    await ex("INSERT INTO organisations (id, name, slug, is_active) VALUES (:i, 'Our Club', 'our-club', true)", i=ORG)
    await ex("INSERT INTO organisations (id, name, slug, is_active) VALUES (:i, 'Other Club', 'other-club', true)", i=OTHER)
    await ex("INSERT INTO seasons (id, organisation_id, name, year) VALUES (:i, :o, 'Summer 2025/26', 2025)", i=SEASON, o=ORG)
    await ex("INSERT INTO seasons (id, organisation_id, name, year) VALUES (:i, :o, 'Summer 2025/26', 2025)", i=OTHER_SEASON, o=OTHER)
    await ex("INSERT INTO grades (id, season_id, name, category) VALUES (:i, :s, '1st Grade', 'senior')", i=GRADE, s=SEASON)
    await ex("INSERT INTO grades (id, season_id, name, category) VALUES (:i, :s, '1st Grade', 'senior')", i=OTHER_GRADE, s=OTHER_SEASON)
    for pid, org, nm in ((ANNA, ORG, "Anna Allrounder"), (BEN, ORG, "Ben Batter"),
                         (CARL, ORG, "Carl Aggregate"), (STRANGER, OTHER, "Sam Stranger")):
        await ex("INSERT INTO players (id, organisation_id, name) VALUES (:i, :o, :n)", i=pid, o=org, n=nm)

    games: dict[str, uuid.UUID] = {}

    async def game(key, venue, winner, d, players, grade=GRADE, runs=None, opp="Rivals 1st XI"):
        g = uuid.uuid4()
        games[key] = g
        await ex("INSERT INTO games (id, grade_id, played_at, venue, home_team, away_team, winning_team, "
                 "result, match_format) VALUES (:i, :g, :d, :v, :h, :a, :w, 'X', 'One Day')",
                 i=g, g=grade, d=d, v=venue, h=US if grade == GRADE else "Other 1st XI", a=opp, w=winner)
        for p in players:
            if p is not None:
                await ex("INSERT INTO game_appearances (game_id, player_id, team_name) VALUES (:g, :p, :t)",
                         g=g, p=p, t=US if grade == GRADE else "Other 1st XI")
        for p, r in (runs or {}).items():
            await ex("INSERT INTO batting_innings (game_id, player_id, runs, balls, not_out, innings_number, "
                     "batting_position) VALUES (:g, :p, :r, :r, false, 1, 3)", g=g, p=p, r=r)
            await ex("INSERT INTO bowling_spells (game_id, player_id, overs, maidens, runs, wickets, innings_number) "
                     "VALUES (:g, :p, 4.0, 0, 20, 1, 2)", g=g, p=p)
        return g

    # Home ground: 2 wins, 1 loss, plus one game we hold with no roster line (unknown).
    await game("h1", HOME, US, date(2025, 10, 4), [ANNA], runs={ANNA: 10})
    await game("h2", HOME, US, date(2025, 10, 11), [ANNA], runs={ANNA: 12})
    await game("h3", "  " + HOME + " ", "Rivals 1st XI", date(2025, 10, 18), [ANNA], runs={ANNA: 14})
    await game("h4", HOME, None, date(2025, 10, 25), [])
    # Ray Marshall: a win on oval 1, a draw on oval 2. Ben plays both, and makes big runs.
    await game("r1", RM1, US, date(2025, 11, 1), [ANNA, BEN], runs={ANNA: 5, BEN: 80})
    await game("r2", RM2, None, date(2025, 11, 8), [ANNA, BEN], runs={ANNA: 6, BEN: 70})
    # No ground on the card.
    await game("n1", "", US, date(2025, 11, 15), [ANNA], runs={ANNA: 7})
    # The other club's game at a ground we never played: never in our picker or report.
    await game("o1", "Faraway Park", "Other 1st XI", date(2025, 11, 1), [STRANGER], grade=OTHER_GRADE,
               runs={STRANGER: 99})
    # Carl: a season total with no games behind it.
    await ex("INSERT INTO player_season_stats (player_id, season_id, matches, batting_innings, runs, "
             "not_outs, balls_faced, high_score, fifties, hundreds, ducks, fours, sixes) "
             "VALUES (:p, :s, 5, 5, 400, 0, 300, 120, 2, 1, 0, 0, 0)", p=CARL, s=SEASON)
    return games


async def attempt(s, label, coro_fn):
    try:
        return await coro_fn()
    except Exception as e:  # noqa: BLE001
        check(f"{label}: runs at all", False, f"{type(e).__name__}: {str(e)[:140]}")
        await s.rollback()
        return None


async def derived(s, ctx=None):
    return (await statlab.run_derived(s, name="record_by_venue", org_id=str(ORG), limit=100,
                                      context=dict(ctx or {})))["rows"]


async def query(s, target, sort_by, ctx=None):
    return (await statlab.run_query(s, org_id=str(ORG), target=target, sort_by=sort_by, sort_dir="desc",
                                    limit=100, page=1, metric_filters=None, filter_tree=None,
                                    context=dict(ctx or {})))["rows"]


def by_venue(rows):
    return {r.get("venue"): r for r in rows or []}


async def call_route(path, params):
    import httpx
    from fastapi import FastAPI
    from app.models.db import get_db
    from app.routers import statlab as statlab_router
    from app.routers.auth import get_optional_user

    app = FastAPI()
    app.include_router(statlab_router.router)

    async def _db():
        async with base.Session() as s:
            yield s

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_optional_user] = lambda: None
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        r = await c.get(path, params=params)
        try:
            return r.status_code, r.json()
        except Exception:  # noqa: BLE001
            return r.status_code, r.text


async def main() -> int:
    await base.build_schema()
    from app.services.kept_cache_ddl import STATEMENTS as KEPT_DDL
    async with base.engine.begin() as conn:
        for stmt in KEPT_DDL:
            await conn.execute(text(stmt))
    async with base.Session() as s:
        await seed(s)
        await s.commit()

    async with base.Session() as s:
        print("\n— Record by venue —")
        rows = await attempt(s, "record_by_venue", lambda: derived(s))
        v = by_venue(rows)
        home = v.get(HOME) or {}
        check("home ground: 4 matches (the padded spelling folds in)", home.get("matches") == 4, home)
        check("home ground: 2 won, 1 lost, 0 drawn", (home.get("wins"), home.get("losses"), home.get("draws")) == (2, 1, 0), home)
        check("home ground: the game with no roster line is unknown, not a draw", home.get("unknown") == 1, home)
        check("home ground: win % over the 3 known results (66.7)", str(home.get("win_pct")) == "66.7", home)
        check("Ray Marshall oval 1: 1 win", (v.get(RM1) or {}).get("wins") == 1, v.get(RM1))
        check("Ray Marshall oval 2: 1 draw", (v.get(RM2) or {}).get("draws") == 1, v.get(RM2))
        check("a game with no ground is counted as 'Venue not recorded'",
              (v.get(NOT_RECORDED) or {}).get("matches") == 1, v.get(NOT_RECORDED))
        check("'Venue not recorded' comes last", bool(rows) and rows[-1].get("venue") == NOT_RECORDED,
              [r.get("venue") for r in rows or []])
        check("busiest ground first", bool(rows) and rows[0].get("venue") == HOME, [r.get("venue") for r in rows or []])
        check("the other club's ground is not in our report", "Faraway Park" not in v, list(v))
        total = sum(r.get("matches") or 0 for r in rows or [])
        check("venues add up to the club's 7 matches", total == 7, total)

        rows = await attempt(s, "record_by_venue venue=ray marshall",
                             lambda: derived(s, {"venue": "ray marshall"}))
        check("venue filter 'ray marshall' keeps both ovals and nothing else",
              sorted(by_venue(rows)) == sorted([RM1, RM2]), list(by_venue(rows)))
        rows = await attempt(s, "record_by_venue results=won", lambda: derived(s, {"results": ["won"]}))
        hv = by_venue(rows).get(HOME) or {}
        check("result filter 'won': home ground reads 2 matches, 2 wins",
              (hv.get("matches"), hv.get("wins"), hv.get("losses")) == (2, 2, 0), hv)
        rows = await attempt(s, "record_by_venue player=Ben", lambda: derived(s, {"player_id": str(BEN)}))
        check("player filter (Ben): only the two Ray Marshall games",
              sorted(by_venue(rows)) == sorted([RM1, RM2]), list(by_venue(rows)))

        print("\n— The venue filter on player tables —")
        rows = await attempt(s, "player_career no venue", lambda: query(s, "player_career", "runs"))
        names = {r.get("player_name"): r for r in rows or []}
        # No match filter: the career table reads season totals (only Carl has one here).
        check("control: without a venue, Carl's season total (400) shows",
              (names.get("Carl Aggregate") or {}).get("runs") == 400,
              {k: x.get("runs") for k, x in names.items()})
        rows = await attempt(s, "player_career venue=Ray Marshall",
                             lambda: query(s, "player_career", "runs", {"venue": "Ray Marshall"}))
        names = {r.get("player_name"): r for r in rows or []}
        check("at Ray Marshall: Ben leads with 150", bool(rows) and rows[0].get("player_name") == "Ben Batter"
              and rows[0].get("runs") == 150, [(r.get("player_name"), r.get("runs")) for r in rows or []])
        check("at Ray Marshall: Anna has 11 (5 + 6)", (names.get("Anna Allrounder") or {}).get("runs") == 11,
              {k: x.get("runs") for k, x in names.items()})
        check("at Ray Marshall: a season total with no games (Carl) is left out", "Carl Aggregate" not in names,
              list(names))

        rows = await attempt(s, "innings_list venue", lambda: query(s, "innings_list", "runs", {"venue": HOME}))
        check("innings at the home ground: Anna's three (14, 12, 10)",
              [r.get("runs") for r in rows or []] == [14, 12, 10], [r.get("runs") for r in rows or []])
        check("each innings row names its ground", bool(rows) and all(r.get("venue") == HOME for r in rows),
              [r.get("venue") for r in rows or []])
        rows = await attempt(s, "spell_list", lambda: query(s, "spell_list", "wickets", {"venue": RM1}))
        check("spell rows at oval 1 carry the ground", bool(rows) and all(r.get("venue") == RM1 for r in rows),
              [r.get("venue") for r in rows or []])
        rows = await attempt(s, "match_list", lambda: query(s, "match_list", "played_at"))
        check("control: the match list holds all 7 games", len(rows or []) == 7, len(rows or []))
        check("match list rows carry the ground", bool(rows) and {r.get("venue") for r in rows} >= {HOME, RM1, RM2},
              sorted({str(r.get("venue")) for r in rows or []}))
        rows = await attempt(s, "match_list venue", lambda: query(s, "match_list", "played_at", {"venue": "oval 2"}))
        check("match list at 'oval 2': one game", [r.get("venue") for r in rows or []] == [RM2],
              [r.get("venue") for r in rows or []])

    print("\n— Routes —")
    status, body = await call_route("/statlab/picker-values", {"org_id": str(ORG), "kind": "venue"})
    values = [x.get("value") for x in body] if isinstance(body, list) else body
    check("picker: 200", status == 200, (status, body))
    check("picker: our three grounds, busiest first, no blank, not the other club's",
          values == [HOME, RM1, RM2], values)
    status, body = await call_route("/statlab/picker-values", {"org_id": str(ORG), "kind": "venue", "search": "oval 2"})
    check("picker: search narrows", isinstance(body, list) and [x.get("value") for x in body] == [RM2], body)
    status, body = await call_route("/statlab/derived/record_by_venue",
                                    {"org_id": str(ORG), "limit": "50", "venue": "Ray Marshall"})
    got = sorted(r.get("venue") for r in (body.get("rows") or [])) if isinstance(body, dict) else body
    check("route: /derived/record_by_venue reads ?venue=", status == 200 and got == sorted([RM1, RM2]), (status, got))
    status, body = await call_route("/statlab/query", {"org_id": str(ORG), "target": "player_career",
                                                       "sort_by": "runs", "venue": "Ray Marshall"})
    got = [(r.get("player_name"), r.get("runs")) for r in (body.get("rows") or [])] if isinstance(body, dict) else body
    check("route: /query reads ?venue= (Ben 150 first, no Carl)",
          status == 200 and got and got[0] == ("Ben Batter", 150) and all(n != "Carl Aggregate" for n, _ in got),
          (status, got))

    print("\n— Ask IQ statlab_report —")
    from app.services import iq_statlab
    from app.services.iq_ask import _resolve_pid
    async with base.Session() as s:
        out = await attempt(s, "iq build", lambda: iq_statlab.build(s, str(ORG), {
            "title": "Our record at Ray Marshall", "derived": "record_by_venue", "venue": "Ray Marshall",
            "player": str(BEN)}, resolve_player=_resolve_pid))
    out = out or {}
    url = (out.get("statlab") or {}).get("url") or ""
    q = dict(parse_qsl(urlsplit(url).query))
    check("IQ: the derived report is accepted", "error" not in out, out.get("error"))
    check("IQ: venue and player are kept (nothing dropped)",
          not any("venue" in n or "player" in n for n in out.get("notes") or []), out.get("notes"))
    check("IQ: link carries c_venue and derived", q.get("c_venue") == "Ray Marshall" and q.get("derived") == "record_by_venue", url)
    check("IQ: preview has the two ovals", sorted(r.get("venue") for r in out.get("top_rows") or []) == sorted([RM1, RM2]),
          out.get("top_rows"))
    check("IQ: the summary says the venue", any("Ray Marshall" in w for w in (out.get("report") or {}).get("filters") or []),
          (out.get("report") or {}).get("filters"))
    async with base.Session() as s:
        out = await attempt(s, "iq build career", lambda: iq_statlab.build(s, str(ORG), {
            "title": "Most runs at Ray Marshall", "target": "player_career", "sort_by": "runs",
            "venue": "Ray Marshall"}, resolve_player=_resolve_pid))
    top = ((out or {}).get("top_rows") or [{}])[0]
    check("IQ: most runs at Ray Marshall is Ben with 150",
          top.get("player_name") == "Ben Batter" and top.get("runs") == 150, top)

    print(f"\n{base.PASS} passed, {base.FAIL} failed")
    for f in base.FAILURES:
        print(f"  - {f}")
    return 1 if base.FAIL else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()) or 0)
