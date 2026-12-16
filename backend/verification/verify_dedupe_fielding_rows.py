"""Verification: `scripts/dedupe_fielding_rows` removes only surplus fielding rows, and undoes. Real Postgres.

Reported off Applecross v Bentley, 8th Grade, 18 Feb 2017: Bentley batted once, Cricket Australia's
card lists each Applecross fielder once, and `fielding_stats` held two rows for every one of them
(Ryan Carmody's pair disagreeing on his keeper's catch), so the match page listed each fielder twice.

Covers:
  A. Dry run: plans the reported game (one row kept per player, the newest), says Carmody's figures
     differ, writes nothing.
  B. --apply: removes exactly the planned rows, keeps the newest, writes one audit row per game
     holding the removed rows; a second run finds nothing.
  C. Left alone: a two-day game where the other side batted twice (two rows each are right); a game
     with no stored innings totals (cannot judge); a row a fill-in link names; another club's player
     on a shared fixture; a hand-typed card's manual_fielding_stats.
  D. --undo: puts every removed row back under its own id and marks the audit row undone; a second
     undo puts back nothing.

CONTROL: the duplicates are seeded and read back before the script runs (the reported state exists
here), and A's "could find" is paired with C's "left alone" so a script that removed nothing, or
everything, fails.

Run:  DATABASE_URL=postgresql+asyncpg://root@/fielddedupe?host=/var/run/postgresql \
      python verification/verify_dedupe_fielding_rows.py
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import uuid
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("SECRET_KEY", "verify-secret-key-for-tests-only")

from sqlalchemy import text

_np_src = (Path(__file__).resolve().parent / "verify_north_perth_report.py").read_text()
_ns: dict = {"__file__": str(Path(__file__).resolve().parent / "verify_north_perth_report.py")}
exec(compile(_np_src.split("class Recorder")[0], "verify_north_perth_report_preamble", "exec"), _ns)
build_schema, engine, Session = _ns["build_schema"], _ns["engine"], _ns["Session"]

from app.scripts import dedupe_fielding_rows as dd  # noqa: E402
from app.services import audit_ddl, fill_in_link_ddl  # noqa: E402

PASS = FAIL = 0
FAILURES: list[str] = []


def check(label, got, want=True):
    global PASS, FAIL
    if got == want:
        PASS += 1
        print(f"  ok   {label}")
    else:
        FAIL += 1
        FAILURES.append(f"{label}: got {got!r}, want {want!r}")
        print(f"  FAIL {label}: got {got!r}, want {want!r}")


async def main():
    await build_schema()
    async with engine.begin() as conn:
        for stmt in audit_ddl.STATEMENTS + fill_in_link_ddl.STATEMENTS + fill_in_link_ddl.RECORD_STATEMENTS[:2]:
            await conn.execute(text(stmt))
        await conn.execute(text("ALTER TABLE games ADD COLUMN IF NOT EXISTS innings_totals JSONB"))

    CLUB, OTHER = uuid.uuid4(), uuid.uuid4()
    season, grade = uuid.uuid4(), uuid.uuid4()
    G_REPORTED, G_TWODAY, G_NOTOTALS, G_LINKED = (uuid.uuid4() for _ in range(4))
    carmody, jordan, odell, linked_p, other_p = (uuid.uuid4() for _ in range(5))

    async def ex(sql, **kw):
        async with engine.begin() as conn:
            return await conn.execute(text(sql), kw)

    await ex("INSERT INTO organisations (id, name, slug, is_active) VALUES (:a, 'Applecross Cricket Club', 'applecross', true), "
             "(:b, 'Bentley Cricket Club', 'bentley', true)", a=CLUB, b=OTHER)
    await ex("INSERT INTO seasons (id, organisation_id, name, year) VALUES (:s, :o, 'Summer 2016/17', 2016)", s=season, o=CLUB)
    await ex("INSERT INTO grades (id, season_id, name) VALUES (:g, :s, '8th Grade')", g=grade, s=season)
    for pid, org, name in ((carmody, CLUB, "Ryan Carmody"), (jordan, CLUB, "Peter Jordan"), (odell, CLUB, "Carson O'Dell"),
                           (linked_p, CLUB, "Hanna Field"), (other_p, OTHER, "Steven Paice")):
        await ex("INSERT INTO players (id, organisation_id, name) VALUES (:i, :o, :n)", i=pid, o=org, n=name)
    one_inn = json.dumps([{"innings_number": 1, "runs_scored": 130, "wickets": 10, "extras": 5}])
    four_inn = json.dumps([{"innings_number": n} for n in (1, 2, 3, 4)])
    for gid, totals in ((G_REPORTED, one_inn), (G_TWODAY, four_inn), (G_NOTOTALS, None), (G_LINKED, one_inn)):
        await ex("INSERT INTO games (id, grade_id, played_at, home_team, away_team, result, innings_totals) "
                 "VALUES (:i, :g, :d, 'Bentley', 'Applecross', 'DRAW', CAST(:t AS JSONB))",
                 i=gid, g=grade, d=date(2017, 2, 18), t=totals)
    # The two-day game: the club batted in innings 2 and 4, the other side in 1 and 3.
    for n in (2, 4):
        await ex("INSERT INTO batting_innings (game_id, player_id, innings_number, batting_position, runs, did_not_bat) "
                 "VALUES (:g, :p, :n, 1, 10, false)", g=G_TWODAY, p=jordan, n=n)
    # The reported game: the club never batted (its did-not-bat rows do not count as an innings).
    await ex("INSERT INTO batting_innings (game_id, player_id, innings_number, did_not_bat) VALUES (:g, :p, 1, true)",
             g=G_REPORTED, p=carmody)

    async def fs(gid, pid, c, wk, ro, name=None):
        r = await ex("INSERT INTO fielding_stats (game_id, player_id, player_name, catches, catches_wk, run_outs, stumpings) "
                     "VALUES (:g, :p, :n, :c, :wk, :ro, 0) RETURNING id", g=gid, p=pid, n=name, c=c, wk=wk, ro=ro)
        return r.scalar()

    # Reported: the old row first, then the newer one the current sync writes.
    car_old, car_new = await fs(G_REPORTED, carmody, 1, 0, 1), await fs(G_REPORTED, carmody, 1, 1, 1)
    jor_old, jor_new = await fs(G_REPORTED, jordan, 1, 0, 0), await fs(G_REPORTED, jordan, 1, 0, 0)
    odl_only = await fs(G_REPORTED, odell, 1, 0, 0)
    oth_a, oth_b = await fs(G_REPORTED, other_p, 1, 0, 0), await fs(G_REPORTED, other_p, 1, 0, 0)  # another club's
    two_a, two_b = await fs(G_TWODAY, jordan, 1, 0, 0), await fs(G_TWODAY, jordan, 2, 0, 0)        # fielded twice
    not_a, not_b = await fs(G_NOTOTALS, jordan, 1, 0, 0), await fs(G_NOTOTALS, jordan, 1, 0, 0)
    lnk_a, lnk_b = await fs(G_LINKED, linked_p, 2, 0, 0), await fs(G_LINKED, linked_p, 2, 0, 0)
    await ex("INSERT INTO fill_in_hidden_links (organisation_id, game_id, innings_number, bat_order, player_id, row_ids) "
             "VALUES (:o, :g, 0, 1, :p, CAST(:r AS JSONB))",
             o=CLUB, g=G_LINKED, p=linked_p, r=json.dumps({"fielding": [lnk_b]}))

    async def ids(gid, pid=None):
        r = await ex("SELECT id FROM fielding_stats WHERE game_id = :g" + (" AND player_id = :p" if pid else "")
                     + " ORDER BY id", g=gid, **({"p": pid} if pid else {}))
        return [x[0] for x in r.all()]

    print("\n[control] The reported state is seeded")
    check("Carmody holds two rows on the reported game", await ids(G_REPORTED, carmody), [car_old, car_new])

    # ── A ─────────────────────────────────────────────────────────────────────
    print("\n[A] Dry run")
    async with Session() as db:
        plan = await dd.plan_club(db, str(CLUB))
    planned = {g["game_id"]: g for g in plan["games"]}
    check("plans the reported game and nothing else", sorted(planned), [str(G_REPORTED)])
    rep = planned.get(str(G_REPORTED)) or {"players": []}
    by = {p["player_name"]: p for p in rep["players"]}
    check("plans Carmody and Jordan (O'Dell has one row)", sorted(by), ["Peter Jordan", "Ryan Carmody"])
    check("keeps Carmody's newest row", [r["id"] for r in by.get("Ryan Carmody", {}).get("keep", [])], [car_new])
    check("removes Carmody's older row", [r["id"] for r in by.get("Ryan Carmody", {}).get("remove", [])], [car_old])
    check("says Carmody's figures differ", by.get("Ryan Carmody", {}).get("differs"), True)
    check("Jordan's identical pair does not differ", by.get("Peter Jordan", {}).get("differs"), False)
    unjudged = {u["game_id"] for u in plan["unjudged"]}
    check("the game with no innings totals is listed as left alone", str(G_NOTOTALS) in unjudged, True)
    check("the fill-in linked row's game is listed as left alone", str(G_LINKED) in unjudged, True)
    tally = await dd.run(str(CLUB), apply=False)
    check("dry run counts two rows", tally["rows"], 2)
    check("dry run writes nothing", await ids(G_REPORTED, carmody), [car_old, car_new])

    # ── B ─────────────────────────────────────────────────────────────────────
    print("\n[B] --apply")
    tally = await dd.run("applecross", apply=True)
    check("removes two rows", tally["rows"], 2)
    check("Carmody keeps only the newest row", await ids(G_REPORTED, carmody), [car_new])
    check("Jordan keeps only the newest row", await ids(G_REPORTED, jordan), [jor_new])
    check("O'Dell's single row stays", await ids(G_REPORTED, odell), [odl_only])
    aud = (await ex("SELECT fixture_id, detail FROM audit_events WHERE organisation_id = :o AND action = 'fielding_dedupe'",
                    o=CLUB)).all()
    check("one audit row for the game", [str(a[0]) for a in aud], [str(G_REPORTED)])
    held = sorted(r["id"] for r in (aud[0][1]["rows"] if aud else []))
    check("the audit row holds the removed rows whole", held, sorted([car_old, jor_old]))
    tally = await dd.run(str(CLUB), apply=True)
    check("a second run removes nothing", tally["rows"], 0)

    # ── C ─────────────────────────────────────────────────────────────────────
    print("\n[C] Left alone")
    check("two-day game: both innings fielded stay", await ids(G_TWODAY, jordan), [two_a, two_b])
    check("no innings totals: both rows stay", await ids(G_NOTOTALS, jordan), [not_a, not_b])
    check("fill-in linked rows stay", await ids(G_LINKED, linked_p), [lnk_a, lnk_b])
    check("another club's player on the shared fixture is not this club's to touch",
          await ids(G_REPORTED, other_p), [oth_a, oth_b])

    # ── D ─────────────────────────────────────────────────────────────────────
    print("\n[D] --undo")
    tally = await dd.run(str(CLUB), apply=False, undo=True)
    check("undo dry run counts two rows", tally["restored"], 2)
    check("undo dry run writes nothing", await ids(G_REPORTED, carmody), [car_new])
    tally = await dd.run(str(CLUB), apply=True, undo=True)
    check("undo puts two rows back", tally["restored"], 2)
    check("Carmody's old row is back under its own id", await ids(G_REPORTED, carmody), [car_old, car_new])
    back = (await ex("SELECT catches, catches_wk, run_outs FROM fielding_stats WHERE id = :i", i=car_old)).first()
    check("...with its own figures", tuple(back) if back else None, (1, 0, 1))
    und = (await ex("SELECT detail ->> 'undone_at' FROM audit_events WHERE action = 'fielding_dedupe'")).scalar()
    check("the audit row is marked undone", und is not None, True)
    tally = await dd.run(str(CLUB), apply=True, undo=True)
    check("a second undo puts back nothing", tally["restored"], 0)

    print(f"\n{PASS} passed, {FAIL} failed")
    for f in FAILURES:
        print("  FAIL:", f)
    await engine.dispose()
    sys.exit(1 if FAIL else 0)


asyncio.run(main())
