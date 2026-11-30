"""Ask BetterIQ hands a stats question to StatLab ("Send to StatLab").

Asked for as: "what is the most maidens bowled by a player in a One Day game"
should come back with the answer AND a button that opens StatLab already
filtered. Under test, on a real Postgres with the SHIPPED views:

1. `iq_statlab.build` turns the model's pick (spell_list, sort maidens, match
   type one_day) into a report whose preview leads with the One Day spell, not
   the bigger T20 spell that the unfiltered table leads with.
2. The link it returns, decoded the way StatLab.jsx decodes its URL and sent
   the way api.js sends it, makes the SHIPPED `/statlab/query` route return the
   same rows the preview quoted. So the button opens the report IQ described.
3. Bad picks are refused or pruned, never widened: an unknown metric or grade
   is an error, a filter the table cannot read is dropped and said.
4. The SHIPPED `iq_ask.answer` loop (model scripted) lifts the link onto the
   route response as `statlab`, which is what the page draws the button from.

Run:
    DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/bs_iqstatlab \
    SECRET_KEY=x python verification/verify_iq_statlab.py

Control run: the previous commit has no `iq_statlab` module and no
`statlab_report` tool. The script reports that (it does not crash) and fails
every check that needs them.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import uuid
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qsl, urlsplit

os.environ.setdefault("SECRET_KEY", "verify-secret-key-for-tests-only")
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import verify_rate_coverage as base  # noqa: E402  (engine from DATABASE_URL, shipped views)
from sqlalchemy import text  # noqa: E402

try:
    from app.services import iq_statlab  # noqa: E402
except ImportError as e:  # the control run: report, do not crash
    iq_statlab = None
    print(f"  (no iq_statlab module: {e})")

check = base.check

T20_GAME = uuid.uuid4()
ONE_DAY_GAME = uuid.uuid4()
IMPOSSIBLE: list = []
GRADE_50 = uuid.uuid4()
GENUINE_50: list = []


async def seed_extra(session) -> None:
    async def ex(sql, **kw):
        await session.execute(text(sql), kw)

    await ex("UPDATE organisations SET slug = 'our-club' WHERE id = :o", o=base.ORG)
    # Migration 023's server default; the shared seed inserts players by raw SQL without it.
    await ex("UPDATE players SET is_player = TRUE WHERE organisation_id = :o", o=base.ORG)
    # BOWL bowls 4 maidens in a T20, all four overs (the biggest genuine spell on the
    # unfiltered table), RECORD bowls 3 in a One Day game. "Most maidens in a One Day
    # game" is RECORD's 3 once the reported impossible spells are left out.
    await ex("INSERT INTO games (id, grade_id, played_at, venue, result, match_format) "
             "VALUES (:i, :g, :d, 'Away Oval', 'WIN', 'T20')", i=T20_GAME, g=base.GRADE, d=date(2025, 12, 6))
    await ex("INSERT INTO game_appearances (game_id, player_id) VALUES (:g, :p)", g=T20_GAME, p=base.BOWL)
    await ex("INSERT INTO bowling_spells (game_id, player_id, overs, maidens, runs, wickets, innings_number) "
             "VALUES (:g, :p, 4.0, 4, 0, 2, 1)", g=T20_GAME, p=base.BOWL)
    await ex("INSERT INTO games (id, grade_id, played_at, venue, result, match_format) "
             "VALUES (:i, :g, :d, 'Home Oval', 'WIN', 'One Day')", i=ONE_DAY_GAME, g=base.GRADE, d=date(2025, 12, 13))
    await ex("INSERT INTO game_appearances (game_id, player_id) VALUES (:g, :p)", g=ONE_DAY_GAME, p=base.RECORD)
    await ex("INSERT INTO bowling_spells (game_id, player_id, overs, maidens, runs, wickets, innings_number) "
             "VALUES (:g, :p, 8.0, 3, 21, 1, 1)", g=ONE_DAY_GAME, p=base.RECORD)
    async def full_innings(grade, d, spells):
        """One game whose first innings is these spells (player, overs, maidens, runs)."""
        g = uuid.uuid4()
        await ex("INSERT INTO games (id, grade_id, played_at, venue, result, match_format) "
                 "VALUES (:i, :gr, :d, 'Home Oval', 'WIN', 'One Day')", i=g, gr=grade, d=d)
        for pid in {s[0] for s in spells}:
            await ex("INSERT INTO game_appearances (game_id, player_id) VALUES (:g, :p)", g=g, p=pid)
        for pid, overs, mdns, runs in spells:
            await ex("INSERT INTO bowling_spells (game_id, player_id, overs, maidens, runs, wickets, innings_number) "
                     "VALUES (:g, :p, :o, :m, :r, 1, 1)", g=g, p=pid, o=overs, m=mdns, r=runs)
        return g

    fillers = (base.BAT, base.BOWL, base.ZERO, base.RECORD, base.BOWL)

    # GRADE_OLD plays 40-over one-dayers: four innings run their full 40 (5 x 8), so a
    # bowler may bowl 8. Nothing stored says so; the games do.
    for k in range(4):
        await full_innings(base.GRADE_OLD, date(1998, 11, 7 + k), [(p, 8.0, 0, 30) for p in fillers])
    # The reported rows, in that grade's One Day games: 9 maidens off 7 overs,
    # 8 off 8 overs for 42 runs, and a 20-over spell.
    for pid, overs, mdns, runs in ((base.BAT, 7.0, 9, 17), (base.BAT, 8.0, 8, 42), (base.ZERO, 20.0, 8, 58)):
        IMPOSSIBLE.append(await full_innings(base.GRADE_OLD, date(1998, 12, 5), [(pid, overs, mdns, runs)]))

    # GRADE_50 plays 50-over one-dayers: four full innings of 5 x 10, so 10 overs is
    # allowed. A genuine 10-over spell of 5 maidens stands and leads the One Day table;
    # a 12-over spell there is over the limit.
    await ex("INSERT INTO grades (id, season_id, name, category) VALUES (:i, :s, 'Premier One Day', 'senior')",
             i=GRADE_50, s=base.SEASON)
    GENUINE_50.append(await full_innings(GRADE_50, date(2025, 10, 4),
                                         [(base.RECORD, 10.0, 5, 30)] + [(p, 10.0, 0, 40) for p in fillers[:4]]))
    for k in range(3):
        await full_innings(GRADE_50, date(2025, 10, 11 + k), [(p, 10.0, 0, 40) for p in fillers])
    IMPOSSIBLE.append(await full_innings(GRADE_50, date(2025, 11, 22), [(base.ZERO, 12.0, 6, 40)]))
    await session.commit()


def link_to_api_params(url: str) -> tuple[str, list[tuple[str, str]]]:
    """What the StatLab page does with the link: decodeParamsToQuery reads
    target/sort/dir/ft and every c_<key>; api.statlabQuery / statlabDerived send
    the context keys bare and the tree as filter_tree."""
    parts = urlsplit(url)
    pairs = parse_qsl(parts.query, keep_blank_values=False)
    q = dict(pairs)
    derived = q.get("derived")
    params: list[tuple[str, str]] = [("org_id", str(base.ORG)), ("limit", "5"), ("page", "1")]
    if not derived:
        params += [("target", q["target"]), ("sort_by", q["sort"]), ("sort_dir", q["dir"])]
        if q.get("ft"):
            params.append(("filter_tree", q["ft"]))
    for k, v in pairs:
        if k.startswith("c_") and k not in ("c_player_name",):
            params.append((k[2:], "true" if v == "1" and k[2:] in (
                "finals_only", "captain_only", "keeper_only", "on_this_day") else v))
    return (f"/statlab/derived/{derived}" if derived else "/statlab/query"), params


async def call_route(path: str, params) -> dict:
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
        return {"status": r.status_code, "body": r.json()}


async def build(args):
    if iq_statlab is None:
        return {"error": "no iq_statlab module"}
    from app.services.iq_ask import _resolve_pid
    async with base.Session() as s:
        return await iq_statlab.build(s, str(base.ORG), args, resolve_player=_resolve_pid)


def top(out) -> dict:
    rows = out.get("top_rows") or []
    return rows[0] if rows else {}


async def main() -> int:
    await base.build_schema()
    async with base.Session() as session:
        await base.seed(session)
        await seed_extra(session)

    print("\n-- the reported question: most maidens in a One Day game --")
    asked = {"title": "Most maidens in a One Day game", "target": "spell_list", "sort_by": "maidens",
             "sort_dir": "desc", "match_types": ["one_day"]}
    out = await build(asked)
    plain = await build({**asked, "match_types": [], "title": "Most maidens in a game"})
    check("without a match type the genuine T20 spell of 4 maidens is on the table (it could be present)",
          any(r.get("maidens") == 4 for r in plain.get("top_rows") or []), json.dumps(plain.get("top_rows"), default=str))
    check("with match type One Day the genuine 10-over, 5-maiden spell from the 50-over grade leads",
          top(out).get("maidens") == 5 and top(out).get("overs") == 10, json.dumps(top(out), default=str))
    check("its grade's limit is read off its games: 50-over innings, 10 overs a bowler",
          top(out).get("bowler_limit") == 10 and top(out).get("innings_overs") == 50, json.dumps(top(out), default=str))
    check("and the T20 spell is absent from the One Day report",
          all(r.get("maidens") != 4 for r in out.get("top_rows") or []), json.dumps(out.get("top_rows"), default=str))
    check("no spell that breaks a rule of the game is in the answer's rows",
          all(not r.get("figures_check") and str(r.get("game_id")) not in map(str, IMPOSSIBLE)
              for r in out.get("top_rows") or []), json.dumps(out.get("top_rows"), default=str))
    left = out.get("left_out_figures_that_do_not_add_up") or []
    whys = " | ".join(x.get("why") or "" for x in left)
    check("the three reported spells and the 12-over one are named as left out, each with its reason", len(left) == 4, whys)
    check("9 maidens off 7 overs: more maidens than overs", "9 maidens off 7 overs" in whys and "more maidens than completed overs" in whys, whys)
    check("8 maidens off 8 overs for 42: all maidens with runs", "8 maidens off 8 overs for 42 runs" in whys, whys)
    check("a 20-over spell in the 40-over grade: more than the 8 a bowler may bowl",
          "20 overs in a 40-over One Day game, where a bowler may bowl 8" in whys, whys)
    check("a 12-over spell in the 50-over grade: more than the 10 a bowler may bowl",
          "12 overs in a 50-over One Day game, where a bowler may bowl 10" in whys, whys)
    check("the model is told never to present them as records",
          any("Never present one of them" in n for n in out.get("notes") or []), str(out.get("notes")))
    check("the leader is named", "Covered" in json.dumps(top(out)), json.dumps(top(out), default=str))
    link = (out.get("statlab") or {}).get("url") or ""
    q = dict(parse_qsl(urlsplit(link).query))
    check("a StatLab link comes back on the club's address", link.startswith("/our-club/statlab?"), link)
    check("the link carries the table, sort, match type, run and title",
          q.get("target") == "spell_list" and q.get("sort") == "maidens" and q.get("dir") == "desc"
          and q.get("c_formats") == "one_day" and q.get("run") == "1"
          and q.get("title") == "Most maidens in a One Day game" and q.get("c_plausible_only") == "1", str(q))
    check("the filters are described in plain words",
          "match type: One Day" in ((out.get("statlab") or {}).get("summary") or []), str(out.get("statlab")))

    print("\n-- the link, opened, is the report IQ quoted --")
    if link:
        path, params = link_to_api_params(link)
        got = await call_route(path, params)
        rows = (got["body"] or {}).get("rows") or []
        check("the shipped /statlab/query answers the link's params", got["status"] == 200, str(got)[:300])
        check("its top row is the same genuine 10-over spell",
              bool(rows) and rows[0].get("maidens") == 5 and str(rows[0].get("game_id")) == str(GENUINE_50[0]),
              json.dumps(rows[:2], default=str))
        check("and its rows match the preview's maidens, in order",
              [r.get("maidens") for r in rows] == [r.get("maidens") for r in out.get("top_rows") or []],
              f"{[r.get('maidens') for r in rows]} vs {[r.get('maidens') for r in out.get('top_rows') or []]}")
        # The same table without the switch still lists them, labelled (rule 1: shown, not removed).
        raw_params = [(k, v) for k, v in params if k != "plausible_only"]
        got = await call_route(path, raw_params)
        rows = (got["body"] or {}).get("rows") or []
        check("without 'figures that add up only' the 9-maiden spell is still listed (it could be present)",
              bool(rows) and rows[0].get("maidens") == 9, json.dumps(rows[:1], default=str))
        check("and labelled with what is wrong", bool(rows) and rows[0].get("figures_check") == "maidens_over_overs",
              json.dumps(rows[:1], default=str))
        try:
            from app.services import spell_check
        except ImportError:  # the control run: report, do not crash
            spell_check = None
        full = await call_route(path, [(k, "200" if k == "limit" else v) for k, v in raw_params])
        allrows = (full["body"] or {}).get("rows") or []
        agree = spell_check is not None and all(
            spell_check.spell_check(r.get("overs"), r.get("maidens"), r.get("runs"), r.get("bowler_limit"))
            == r.get("figures_check") for r in allrows)
        check("the SQL check and its Python twin agree on every row", agree and len(allrows) >= 20,
              json.dumps([(r.get("overs"), r.get("maidens"), r.get("runs"), r.get("bowler_limit"), r.get("figures_check")) for r in allrows][:12], default=str))
        old = [r for r in allrows if r.get("grade_name") == "1st Grade" and r.get("season_year") == 1998 and float(r.get("overs") or 0) == 8 and r.get("maidens") == 0]
        check("the 40-over grade's full spells of 8 stand, with a limit of 8",
              bool(old) and all(r.get("bowler_limit") == 8 and not r.get("figures_check") for r in old),
              json.dumps(old[:1], default=str))
        thin = [r for r in allrows if str(r.get("player_id")) == str(base.BOWL) and float(r.get("overs") or 0) == 10 and r.get("grade_name") == "1st Grade" and r.get("season_year") == 2025]
        check("a grade whose games cannot tell its innings length has no limit, so a 10-over spell there is not flagged",
              bool(thin) and all(r.get("bowler_limit") is None and not r.get("figures_check") for r in thin),
              json.dumps(thin[:1], default=str))
    else:
        check("the shipped /statlab/query answers the link's params", False, "no link")

    print("\n-- filters and minimums --")
    out = await build({"title": "Best career bowling average, 20+ wickets", "target": "player_career",
                       "sort_by": "bowling_average", "sort_dir": "asc",
                       "filters": [{"field": "wickets", "op": "gte", "value": 20}], "seasons": ["2025/26"]})
    q = dict(parse_qsl(urlsplit((out.get("statlab") or {}).get("url") or "").query))
    ft = json.loads(q.get("ft") or "{}")
    check("a minimum rides in the link as StatLab's filter tree",
          ft.get("clauses") == [{"type": "leaf", "field": "wickets", "op": "gte", "value": "20"}], str(ft))
    check("a season label resolves to the club's season row", q.get("c_season_ids") == str(base.SEASON), str(q))
    check("every preview row clears the minimum",
          bool(out.get("top_rows")) and all((r.get("wickets") or 0) >= 20 for r in out["top_rows"]),
          json.dumps(out.get("top_rows"), default=str))
    if q:
        path, params = link_to_api_params((out.get("statlab") or {}).get("url"))
        got = await call_route(path, params)
        check("the route agrees with the preview on who leads",
              [r.get("player_id") for r in (got["body"] or {}).get("rows") or []][:1]
              == [str(base.RECORD)], str(got)[:300])

    print("\n-- refused, never widened --")
    bad = await build({"title": "x", "target": "spell_list", "sort_by": "hundreds"})
    check("a metric the table does not have is an error, with no link", bool(bad.get("error")) and not bad.get("statlab"), str(bad))
    bad = await build({"title": "x", "target": "spell_list", "sort_by": "maidens", "grades": ["9th Grade"]})
    check("an unknown grade is an error that lists the real grades",
          bool(bad.get("error")) and "1st Grade" in (bad.get("grades") or []), str(bad))
    bad = await build({"title": "x", "target": "spell_list", "sort_by": "maidens", "seasons": ["1950/51"]})
    check("an unknown season is an error", bool(bad.get("error")) and not bad.get("statlab"), str(bad))
    ok = await build({"title": "x", "target": "spell_list", "sort_by": "maidens", "grades": ["1st grade"]})
    q = dict(parse_qsl(urlsplit((ok.get("statlab") or {}).get("url") or "").query))
    check("a known grade, any case, goes in as the picker's name", q.get("c_grade_names") == "1st Grade", str(q))
    pruned = await build({"title": "x", "target": "team_innings_list", "sort_by": "runs", "player": "Covered, Fully",
                          "dismissals": ["bowled"]})
    q = dict(parse_qsl(urlsplit((pruned.get("statlab") or {}).get("url") or "").query))
    check("a filter the table cannot read is dropped from the link",
          "c_player_id" not in q and "c_dismissals" not in q, str(q))
    check("and the answer is told so", any("cannot filter by" in n for n in pruned.get("notes") or []), str(pruned.get("notes")))
    kept = await build({"title": "x", "target": "spell_list", "sort_by": "maidens", "player": "Covered, Fully"})
    q = dict(parse_qsl(urlsplit((kept.get("statlab") or {}).get("url") or "").query))
    check("the same player filter stays on a table that reads it (it could be present)",
          q.get("c_player_id") == str(base.RECORD) and q.get("c_player_name") == "Covered, Fully", str(q))

    print("\n-- a derived report --")
    der = await build({"title": "Most wickets in a One Day match", "derived": "most_wickets_in_match",
                       "match_types": ["one_day"]})
    q = dict(parse_qsl(urlsplit((der.get("statlab") or {}).get("url") or "").query))
    check("the link names the derived report and its match type",
          q.get("derived") == "most_wickets_in_match" and q.get("c_formats") == "one_day", str(q))
    if q:
        path, params = link_to_api_params((der.get("statlab") or {}).get("url"))
        got = await call_route(path, params)
        check("the shipped derived route answers it", got["status"] == 200, str(got)[:300])
        check("with the same leader as the preview",
              [r.get("wickets") for r in (got["body"] or {}).get("rows") or []][:1]
              == [r.get("wickets") for r in der.get("top_rows") or []][:1], str(got)[:300])

    print("\n-- the Ask IQ loop puts the link on the answer --")
    await check_loop()
    print(f"\n{base.PASS} passed, {base.FAIL} failed")
    return 1 if base.FAIL else 0


async def check_loop() -> None:
    import anthropic
    from app.config.settings import settings
    from app.services import iq_ask

    def tool_use(name, args, id_="tu1"):
        return SimpleNamespace(type="tool_use", name=name, input=args, id=id_)

    script = [
        SimpleNamespace(stop_reason="tool_use", content=[tool_use("statlab_report", {
            "title": "Most maidens in a One Day game", "target": "spell_list", "sort_by": "maidens",
            "sort_dir": "desc", "match_types": ["one_day"]})]),
        SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(
            type="text", text="Fully Covered holds it with 3 maidens. The button opens the full table.")]),
    ]
    calls = []

    class Fake:
        def __init__(self, *_a, **_k):
            self.messages = SimpleNamespace(create=self._create)

        async def _create(self, **kw):
            calls.append(kw)
            return script.pop(0)

    settings.anthropic_api_key = "test-key"
    anthropic.AsyncAnthropic = Fake
    out = await iq_ask.answer(None, str(base.ORG), "Our Club", "What is the most maidens bowled in a One Day game?")
    offered = {t["name"] for t in (calls[0].get("tools") or [])} if calls else set()
    check("statlab_report is offered to the model", "statlab_report" in offered, str(sorted(offered)))
    sl = out.get("statlab") or {}
    check("the answer carries the StatLab link for the button",
          str(sl.get("url", "")).startswith("/our-club/statlab?") and "c_formats=one_day" in sl.get("url", ""), str(out)[:400])
    check("the answer text is the model's", "3 maidens" in (out.get("answer") or ""), str(out.get("answer")))
    fed = json.loads(calls[1]["messages"][-1]["content"][0]["content"]) if len(calls) > 1 else {}
    check("the model was fed the preview rows to answer from",
          (fed.get("top_rows") or [{}])[0].get("maidens") == 5, json.dumps(fed, default=str)[:300])


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
