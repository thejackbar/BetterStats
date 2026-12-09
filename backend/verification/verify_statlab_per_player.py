"""Verification for StatLab's per-player cap and date sort.

Asked for as "1st Grade 1st 100+ innings": each player's FIRST hundred, which
StatLab could not list. Two additions answer it together:

  * the innings and spell lists sort by date (`sort_extra`), oldest first,
    a two-day game's innings in innings order;
  * `context.per_player` keeps each player's first N rows under the report's
    own sort, AFTER the metric filters, so runs >= 100 / date ascending / 1 is
    each player's maiden hundred and not their first innings.

Reuses verify_rate_coverage's schema and seed (the SHIPPED views) and adds
players whose hundreds arrive out of date order, a two-day game with a hundred
in each innings, and five-fors, then runs the shipped `statlab.run_query`.

Control: run this file against the previous commit's `app/` (date sort snaps
back to runs, the cap is ignored). It must fail the cap and date checks and
must not crash.

Run:  DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/bstest \\
      python verification/verify_statlab_per_player.py
"""
from __future__ import annotations

import asyncio
import sys
import uuid
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import verify_rate_coverage as base  # noqa: E402  (builds the engine from DATABASE_URL)
from sqlalchemy import text  # noqa: E402

from app.services import statlab  # noqa: E402

check = base.check

LATE = uuid.uuid4()     # hundreds arrive out of date order, after an early 30
TWODAY = uuid.uuid4()   # a hundred in each innings of one two-day game, then 200
FIVER = uuid.uuid4()    # five-fors, the first one not the best one


async def run(session, target, context, sort_by="runs", sort_dir="desc", limit=200,
              page=1, filters=None):
    return (await statlab.run_query(
        session, org_id=str(base.ORG), target=target, sort_by=sort_by,
        sort_dir=sort_dir, limit=limit, page=page, metric_filters=filters,
        filter_tree=None, context=context))["rows"]


def of(rows, pid):
    return [r for r in rows if str(r.get("player_id")) == str(pid)]


def d(v):
    return v.isoformat() if hasattr(v, "isoformat") else (str(v) if v is not None else None)


async def seed_more(session) -> None:
    async def ex(sql, **kw):
        await session.execute(text(sql), kw)

    for pid, nm in ((LATE, "Late, Bloomer"), (TWODAY, "Two, Day"), (FIVER, "Five, Fer")):
        await ex("INSERT INTO players (id, organisation_id, name) VALUES (:i, :o, :n)",
                 i=pid, o=base.ORG, n=nm)

    async def game(day, fmt="One Day", grade=None):
        g = uuid.uuid4()
        await ex("INSERT INTO games (id, grade_id, played_at, venue, result, match_format) "
                 "VALUES (:i, :g, :d, 'Home Oval', 'WIN', :f)", i=g, g=grade or base.GRADE, d=day, f=fmt)
        return g

    async def bat(g, pid, runs, inn=1):
        await ex("INSERT INTO game_appearances (game_id, player_id) VALUES (:g, :p) "
                 "ON CONFLICT DO NOTHING", g=g, p=pid)
        await ex("INSERT INTO batting_innings "
                 "(game_id, player_id, runs, balls, not_out, innings_number, batting_position) "
                 "VALUES (:g, :p, :r, :r, false, :n, 3)", g=g, p=pid, r=runs, n=inn)

    async def bowl(g, pid, wkts, runs):
        await ex("INSERT INTO game_appearances (game_id, player_id) VALUES (:g, :p) "
                 "ON CONFLICT DO NOTHING", g=g, p=pid)
        await ex("INSERT INTO bowling_spells "
                 "(game_id, player_id, overs, maidens, runs, wickets, innings_number) "
                 "VALUES (:g, :p, 8.0, 0, :r, :w, 1)", g=g, p=pid, r=runs, w=wkts)

    # Inserted out of date order on purpose: the row order on disk is not the answer.
    await bat(await game(date(2024, 10, 5)), LATE, 120)
    await bat(await game(date(2025, 1, 10)), LATE, 105)
    await bat(await game(date(2023, 11, 1)), LATE, 150)   # the maiden hundred
    # Earlier, but not a hundred. In another season, so LATE has two season rows
    # on the live per-innings season path as well.
    await bat(await game(date(2022, 10, 1), grade=base.GRADE_OLD), LATE, 30)

    g2 = await game(date(2024, 12, 7), fmt="Two Day")
    await bat(g2, TWODAY, 110, inn=2)
    await bat(g2, TWODAY, 101, inn=1)                     # same day, first innings: the maiden
    await bat(await game(date(2025, 2, 15)), TWODAY, 200)

    await bowl(await game(date(2025, 2, 1)), FIVER, 6, 20)
    await bowl(await game(date(2024, 11, 2)), FIVER, 5, 30)   # the first five-for
    await bowl(await game(date(2024, 9, 1)), FIVER, 3, 10)
    await session.commit()


async def main() -> None:
    await base.build_schema()
    async with base.engine.begin() as conn:
        await conn.execute(text("ALTER TABLE games ADD COLUMN IF NOT EXISTS innings_totals JSONB"))
    async with base.Session() as session:
        await base.seed(session)
        await seed_more(session)
        hundreds = ["runs:gte:100"]

        print("\n— control: without a cap a player fills several rows —")
        plain = await run(session, "innings_list", {}, filters=hundreds)
        check("LATE has three hundreds uncapped", len(of(plain, LATE)) == 3, str(len(of(plain, LATE))))
        check("TWODAY has three hundreds uncapped", len(of(plain, TWODAY)) == 3, str(len(of(plain, TWODAY))))

        print("\n— the innings list sorts by date —")
        by_date = await run(session, "innings_list", {}, sort_by="played_at", sort_dir="asc",
                            filters=hundreds)
        dates = [d(r.get("played_at")) for r in by_date]
        check("rows come oldest first", dates == sorted(dates) and bool(dates), str(dates[:4]))
        check("the first row is the oldest hundred (LATE's 150, 2023-11-01)",
              bool(by_date) and str(by_date[0].get("player_id")) == str(LATE)
              and by_date[0].get("runs") == 150, str(by_date[:1]))
        tw = of(by_date, TWODAY)
        check("a two-day game's hundreds come in innings order on a date sort",
              [r.get("innings_number") for r in tw[:2]] == [1, 2], str([(r.get("runs"), r.get("innings_number")) for r in tw]))
        newest = await run(session, "innings_list", {}, sort_by="played_at", sort_dir="desc",
                           filters=hundreds)
        check("newest first reverses it",
              [d(r.get("played_at")) for r in newest] == sorted(dates, reverse=True),
              str([d(r.get("played_at")) for r in newest][:4]))

        print("\n— first hundred for each player —")
        first = await run(session, "innings_list", {"per_player": "1"}, sort_by="played_at",
                          sort_dir="asc", filters=hundreds)
        pids = [str(r.get("player_id")) for r in first]
        check("one row per player", len(pids) == len(set(pids)) and len(pids) >= 2, str(pids))
        late = of(first, LATE)
        check("LATE's row is the 150 on 2023-11-01, not the earlier 30 or a later hundred",
              len(late) == 1 and late[0].get("runs") == 150 and d(late[0].get("played_at")) == "2023-11-01",
              str(late))
        two = of(first, TWODAY)
        check("TWODAY's row is the first-innings 101, not the 110 the same day or the 200",
              len(two) == 1 and two[0].get("runs") == 101 and two[0].get("innings_number") == 1, str(two))
        check("no helper column leaks into the rows",
              all("per_player_rank" not in r for r in first), str(list(first[0].keys()) if first else []))

        print("\n— the cap takes N, in the sort order —")
        two_each = await run(session, "innings_list", {"per_player": "2"}, sort_by="played_at",
                             sort_dir="asc", filters=hundreds)
        check("LATE keeps their first two hundreds",
              [d(r.get("played_at")) for r in of(two_each, LATE)] == ["2023-11-01", "2024-10-05"],
              str([d(r.get("played_at")) for r in of(two_each, LATE)]))
        best = await run(session, "innings_list", {"per_player": "1"}, filters=hundreds)
        check("sorted by runs, one each is each player's highest score",
              [r.get("runs") for r in of(best, TWODAY)] == [200] and [r.get("runs") for r in of(best, LATE)] == [150],
              str([(r.get("player_name"), r.get("runs")) for r in best]))

        print("\n— paging runs over the capped rows —")
        p1 = await run(session, "innings_list", {"per_player": "1"}, sort_by="played_at",
                       sort_dir="asc", filters=hundreds, limit=1, page=1)
        p2 = await run(session, "innings_list", {"per_player": "1"}, sort_by="played_at",
                       sort_dir="asc", filters=hundreds, limit=1, page=2)
        check("page 1 and page 2 are the first two capped rows",
              len(p1) == 1 and len(p2) == 1 and [p1[0].get("innings_row_id"), p2[0].get("innings_row_id")]
              == [first[0].get("innings_row_id"), first[1].get("innings_row_id")] if len(first) > 1 else False,
              f"{p1} / {p2}")

        print("\n— a bad cap is no cap —")
        for bad in ("0", "abc", "999", ""):
            got = await run(session, "innings_list", {"per_player": bad}, filters=hundreds)
            check(f"per_player={bad!r} lists the same rows as no cap",
                  [r.get("innings_row_id") for r in got] == [r.get("innings_row_id") for r in plain],
                  str(len(got)))

        print("\n— first five-for for each player —")
        fivers = await run(session, "spell_list", {"per_player": "1"}, sort_by="played_at",
                           sort_dir="asc", filters=["wickets:gte:5"])
        f = of(fivers, FIVER)
        check("FIVER's row is the 5/30 on 2024-11-02, not the earlier 3-for or the better 6-for",
              len(f) == 1 and f[0].get("wickets") == 5 and d(f[0].get("played_at")) == "2024-11-02", str(f))
        all_spells = await run(session, "spell_list", {}, filters=["wickets:gte:5"])
        check("control: FIVER has two five-fors uncapped", len(of(all_spells, FIVER)) == 2,
              str(len(of(all_spells, FIVER))))

        print("\n— the season table takes the cap too —")
        seasons = await run(session, "player_season", {})
        check("control: BAT has more than one season uncapped", len(of(seasons, base.BAT)) > 1,
              str(len(of(seasons, base.BAT))))
        best_season = await run(session, "player_season", {"per_player": "1"})
        b = of(best_season, base.BAT)
        top = max((r.get("runs") or 0) for r in of(seasons, base.BAT)) if of(seasons, base.BAT) else None
        check("one season per player, and it is BAT's best", len(b) == 1 and b[0].get("runs") == top,
              f"{[r.get('runs') for r in b]} vs best {top}")
        sp = [str(r.get("player_id")) for r in best_season]
        check("no player twice on the season table", len(sp) == len(set(sp)), str(sp))
        # The live per-innings path (any context filter tips it there) is a
        # separate SQL block with its own closing SELECT.
        live_ctx = {"position_min": 1}
        live_all = await run(session, "player_season", live_ctx)
        check("control: LATE has two seasons on the live path uncapped", len(of(live_all, LATE)) == 2,
              str(len(of(live_all, LATE))))
        live = await run(session, "player_season", {**live_ctx, "per_player": "1"})
        lp = [str(r.get("player_id")) for r in live]
        check("the live season path caps too", len(lp) == len(set(lp)) and len(lp) > 0, str(len(lp)))

        print("\n— the grade table runs with a cap —")
        grades = await run(session, "player_grade", {"per_player": "1"})
        gp = [str(r.get("player_id")) for r in grades]
        check("one grade row per player", len(gp) == len(set(gp)) and len(gp) > 0, str(len(gp)))

        print("\n— the schema says what Sort by may offer —")
        sch = statlab.schema()["targets"]
        il = sch["innings_list"]
        check("innings list can sort by date", "played_at" in (il.get("sorts") or []), str(il.get("sorts")))
        check("but the date is not a filter field", "played_at" not in il["metrics"], str(il["metrics"]))
        check("the spell list can sort by date too", "played_at" in (sch["spell_list"].get("sorts") or []),
              str(sch["spell_list"].get("sorts")))
        check("the cap is offered on the four tables and not on careers",
              [t for t, v in sch.items() if v.get("per_player")]
              == ["player_season", "player_grade", "innings_list", "spell_list"],
              str([t for t, v in sch.items() if v.get("per_player")]))
        career = await run(session, "player_career", {"per_player": "1"}, sort_by="played_at")
        check("a date sort on a table that has none falls back to its default and runs", len(career) > 0,
              str(len(career)))

    print(f"\n{base.PASS} passed, {base.FAIL} failed")
    await base.engine.dispose()
    sys.exit(1 if base.FAIL else 0)


if __name__ == "__main__":
    asyncio.run(main())
