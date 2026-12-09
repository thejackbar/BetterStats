"""Verification: the database copy of the kept lists (services/kept_store.py, table kept_stats_cache).

The milestone and board caches keep their lists in memory and, since this change, in this table, so a deploy
or a restart does not send every club back to a cold build. This suite runs the real store against a real
Postgres: the shared DDL (services/kept_cache_ddl.py, run twice as the lifespan does), the codec with the
row types the caches really hold, ordering of writes, version isolation, cascade delete with the club, and
the never-raises rule. The cache decisions (what is fresh, what is rebuilt) are in verify_milestone_cache.py
and verify_leaderboard_cache.py.

Needs its own scratch database, EMPTY, whose name contains 'kept' (it refuses to run elsewhere; it creates and
drops an organisations stub table and the two kept tables):

  createdb sv_kept
  DATABASE_URL=postgresql+asyncpg://root@/sv_kept?host=/var/run/postgresql \
      python verification/verify_kept_cache_store.py
"""
from __future__ import annotations

import asyncio
import datetime
import os
import sys
import uuid
from decimal import Decimal
from pathlib import Path

os.environ.setdefault("SECRET_KEY", "x")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.models.db import async_session_maker  # noqa: E402
from app.services import kept_store  # noqa: E402
from app.services.kept_cache_ddl import DOWNGRADE_405, STATEMENTS  # noqa: E402

FAIL = 0


def check(label, got, want=True):
    global FAIL
    ok = got == want
    if not ok:
        FAIL += 1
    print(f"  {'ok  ' if ok else 'FAIL'} {label}" + ("" if ok else f"   got {got!r}, want {want!r}"))


async def sql(stmt, **params):
    async with async_session_maker() as s:
        r = await s.execute(text(stmt), params)
        await s.commit()
        return r


async def scalar(stmt, **params):
    async with async_session_maker() as s:
        return (await s.execute(text(stmt), params)).scalar()


ORG_A, ORG_B = uuid.uuid4(), uuid.uuid4()


async def main():
    # This suite DROPS tables to test the DDL, so it only runs against a database made for it.
    name = await scalar("SELECT current_database()")
    if "kept" not in name:
        print(f"refusing to run against database {name!r}: it drops tables. Use a scratch database whose name contains 'kept'.")
        sys.exit(2)
    await sql("DROP TABLE IF EXISTS kept_player_pages")
    await sql("DROP TABLE IF EXISTS kept_stats_cache")
    await sql("DROP TABLE IF EXISTS organisations")
    await sql("CREATE TABLE organisations (id UUID PRIMARY KEY)")
    for o in (ORG_A, ORG_B):
        await sql("INSERT INTO organisations (id) VALUES (CAST(:o AS uuid))", o=str(o))

    print("DDL")
    for _ in range(2):  # the lifespan re-runs every statement on every boot
        for stmt in STATEMENTS:
            await sql(stmt)
    check("both tables exist after two runs of the shared DDL", await scalar(
        "SELECT to_regclass('kept_stats_cache') IS NOT NULL AND to_regclass('kept_player_pages') IS NOT NULL"))

    print("round trip with the row types the caches hold")
    rows = [{
        "player_id": uuid.uuid4(), "name": "A Player", "rate": Decimal("12.50"), "balls": 3,
        "debut": datetime.date(2019, 10, 5), "stamp": datetime.datetime(2026, 1, 2, 3, 4, 5, tzinfo=datetime.timezone.utc),
        "pair": (1, "x"), "nested": {"k": [Decimal("0.1"), None, True]}, "flag": False, "none": None,
        "inf": float("inf"), "f": 1.5,
    }]
    await kept_store.save("milestones", ORG_A, str(ORG_A), 1, 1000.0, rows, {"scheme": "s1"})
    got = await kept_store.load("milestones", str(ORG_A), 1)
    check("a stored list is found", got is not None)
    built, payload, meta = got
    check("built_epoch comes back", built, 1000.0)
    check("meta comes back", meta, {"scheme": "s1"})
    check("rows come back equal", payload, rows)
    check("types survive: UUID", type(payload[0]["player_id"]), uuid.UUID)
    check("types survive: Decimal", type(payload[0]["rate"]), Decimal)
    check("types survive: tuple", type(payload[0]["pair"]), tuple)
    check("types survive: datetime", type(payload[0]["stamp"]), datetime.datetime)
    check("types survive: date", type(payload[0]["debut"]), datetime.date)
    check("Decimal keeps its scale", str(payload[0]["rate"]), "12.50")
    check("an empty list is kept and read back as empty", (await kept_store.save("board", ORG_A, "k-empty", 1, 5.0, [], {}),
                                                         (await kept_store.load("board", "k-empty", 1))[1]), (True, []))

    print("ordering and versions")
    await kept_store.save("milestones", ORG_A, str(ORG_A), 1, 900.0, [{"old": True}], {"scheme": "old"})
    check("an older build does not replace a newer row", (await kept_store.load("milestones", str(ORG_A), 1))[1], rows)
    await kept_store.save("milestones", ORG_A, str(ORG_A), 1, 1000.0, [{"same": True}], {"scheme": "same"})
    check("a build at the same instant replaces it (a rewrite)", (await kept_store.load("milestones", str(ORG_A), 1))[1], [{"same": True}])
    await kept_store.save("milestones", ORG_A, str(ORG_A), 1, 1100.0, [{"new": True}], {"scheme": "new"})
    got = await kept_store.load("milestones", str(ORG_A), 1)
    check("a newer build replaces it", (got[0], got[1], got[2]), (1100.0, [{"new": True}], {"scheme": "new"}))
    check("another version is not read", await kept_store.load("milestones", str(ORG_A), 2), None)
    check("a key that was never written is not found", await kept_store.load("milestones", str(ORG_B), 1), None)
    check("one row per (cache, key)", await scalar("SELECT count(*) FROM kept_stats_cache WHERE cache='milestones'"), 1)

    print("load_meta lists a club's boards, newest first, own club only")
    await kept_store.save("board", ORG_A, "a1", 1, 10.0, [1], {"req": "one"})
    await kept_store.save("board", ORG_A, "a2", 1, 30.0, [2], {"req": "two"})
    await kept_store.save("board", ORG_A, "a3", 2, 40.0, [3], {"req": "three"})   # other version
    await kept_store.save("board", ORG_B, "b1", 1, 50.0, [4], {"req": "other club"})
    listed = await kept_store.load_meta("board", ORG_A, 1)
    check("newest first, version and club respected", [k for k, _ in listed], ["a2", "a1", "k-empty"])
    check("keys", [k for k, _ in listed if k != "k-empty"], ["a2", "a1"])
    check("meta of each", [m for k, m in listed if k != "k-empty"], [{"req": "two"}, {"req": "one"}])
    check("the other club's board is not listed", "b1" in [k for k, _ in listed], False)

    print("a key too long for the primary key index (v9.170.3.2)")
    # Applecross Junior's Records and StatLab keys are about 7 KB of JSON; a btree row over 2704 bytes is refused,
    # so every write for that club failed and it went cold on every deploy.
    # ids, not a repeated pattern: Postgres compresses an index row before it checks the size, so a repetitive key fits
    long_a = '["records",' + ",".join(f'"{uuid.uuid4()}"' for i in range(190)) + "]"
    long_b = long_a[:-1] + ',"x"]'                       # same first 7 KB, differs at the end
    check("the key is the size that failed in production", len(long_a) > 6000, True)
    MAXK = getattr(kept_store, "MAX_KEY_BYTES", 1000)
    check("a long key is written (the control raises ProgramLimitExceededError and returns False)",
          await kept_store.save("longboard", ORG_A, long_a, 1, 10.0, [{"n": 1}], {"req": "a"}), True)
    got = await kept_store.load("longboard", long_a, 1)
    check("and read back by the same long key", None if got is None else got[1], [{"n": 1}])
    await kept_store.save("longboard", ORG_A, long_b, 1, 20.0, [{"n": 2}], {"req": "b"})
    check("load returns the caller's meta without the store's own field", (await kept_store.load("longboard", long_a, 1))[2], {"req": "a"})
    check("a key that differs only at the end is its own row", (await kept_store.load("longboard", long_a, 1))[1], [{"n": 1}])
    check("and so is the other", (await kept_store.load("longboard", long_b, 1))[1], [{"n": 2}])
    await kept_store.save("longboard", ORG_A, long_a, 1, 30.0, [{"n": 3}], {"req": "a2"})
    check("writing the same long key again replaces it, not adds", (
        await scalar("SELECT count(*) FROM kept_stats_cache WHERE cache='longboard'"),
        (await kept_store.load("longboard", long_a, 1))[1]), (2, [{"n": 3}]))
    listed = await kept_store.load_meta("longboard", ORG_A, 1)
    check("load_meta gives back the ORIGINAL key (a restart rebuilds the board from it)",
          [k for k, _ in listed], [long_a, long_b])
    check("and the caller's meta, without the store's own bookkeeping", [m for _, m in listed], [{"req": "a2"}, {"req": "b"}])
    check("a short key is stored as written", (await kept_store.save("shortk", ORG_A, "plain", 1, 1.0, [1], {"r": 1}),
          await scalar("SELECT cache_key FROM kept_stats_cache WHERE cache='shortk'"),
          await scalar("SELECT meta::text FROM kept_stats_cache WHERE cache='shortk'")), (True, "plain", '{"r": 1}'))
    edge = "e" * MAXK
    await kept_store.save("edge", ORG_A, edge, 1, 1.0, [1], {})
    await kept_store.save("edge", ORG_A, edge + "e", 1, 1.0, [2], {})
    check("at the limit the key is stored as written; one byte over it is not",
          sorted(len(r) for r in [await scalar("SELECT cache_key FROM kept_stats_cache WHERE cache='edge' AND version=1 AND built_epoch=1.0 AND payload='[1]'::jsonb"),
                                  await scalar("SELECT cache_key FROM kept_stats_cache WHERE cache='edge' AND payload='[2]'::jsonb")]),
          sorted([MAXK, len(await scalar("SELECT cache_key FROM kept_stats_cache WHERE cache='edge' AND payload='[2]'::jsonb"))]))
    multi = "é" * 600                                       # 1200 bytes, 600 characters
    check("the limit counts bytes, not characters", (await kept_store.save("multi", ORG_A, multi, 1, 1.0, [9], {}),
          (await kept_store.load("multi", multi, 1))[1]), (True, [9]))
    check("1200 bytes of 600 characters is over the limit, so it is stored as a hash",
          (await scalar("SELECT cache_key FROM kept_stats_cache WHERE cache='multi'")).startswith("h:"), True)
    await kept_store.forget("longboard", long_a)
    check("forget takes a long key out", (await kept_store.load("longboard", long_a, 1),
                                          (await kept_store.load("longboard", long_b, 1))[1]), (None, [{"n": 2}]))
    check("a long key whose meta is not a dict is refused cleanly, not raised",
          await kept_store.save("longboard", ORG_A, long_a + "z", 1, 1.0, [1], ["not", "a", "dict"]), False)

    print("forget")
    await kept_store.forget("board", "a1")
    check("a forgotten row is gone", await kept_store.load("board", "a1", 1), None)
    check("a neighbour stays", (await kept_store.load("board", "a2", 1))[1], [2])
    await kept_store.forget("board", "never-there")  # must not raise
    check("forgetting a missing row is harmless", True)

    print("cascade with the club")
    await sql("DELETE FROM organisations WHERE id = CAST(:o AS uuid)", o=str(ORG_B))
    check("a deleted club's rows go with it", await scalar(
        "SELECT count(*) FROM kept_stats_cache WHERE organisation_id = CAST(:o AS uuid)", o=str(ORG_B)), 0)
    check("another club's rows stay", await scalar(
        "SELECT count(*) FROM kept_stats_cache WHERE organisation_id = CAST(:o AS uuid)", o=str(ORG_A)) > 0)
    check("writing for a club that no longer exists returns False (not raised)",
          await kept_store.save("board", ORG_B, "late", 1, 1.0, [1], {}), False)

    print("player pages")
    PA, PB = uuid.uuid4(), uuid.uuid4()
    body = b'{"runs": 1234, "name": "A Player"}' * 50
    import zlib
    check("a page is written", await kept_store.save_page("k1", ORG_A, PA, "/{player_id}/stats", "season_id=s1", "", 1, 500.0,
                                                          "application/json", zlib.compress(body)), True)
    got = await kept_store.load_page("k1", 1)
    check("and read back byte for byte", (got[0], got[1], zlib.decompress(got[2])), (500.0, "application/json", body))
    await kept_store.save_page("k1", ORG_A, PA, "/{player_id}/stats", "season_id=s1", "", 1, 400.0, "application/json", zlib.compress(b"old"))
    check("an older build does not replace a newer page", zlib.decompress((await kept_store.load_page("k1", 1))[2]), body)
    await kept_store.save_page("k1", ORG_A, PA, "/{player_id}/stats", "season_id=s1", "", 1, 600.0, "application/json", zlib.compress(b"new"))
    check("a newer build replaces it", zlib.decompress((await kept_store.load_page("k1", 1))[2]), b"new")
    check("another version is not read", await kept_store.load_page("k1", 2), None)
    check("a missing page is not found", await kept_store.load_page("nope", 1), None)
    await kept_store.save_page("k2", ORG_A, PB, "/{player_id}/seasons", "", "", 1, 600.0, "application/json", zlib.compress(b"b"))
    await kept_store.save_page("k3", ORG_A, PA, "/{player_id}/seasons", "", "", 1, 600.0, "application/json", zlib.compress(b"a2"))
    check("pruning keeps the named players and removes the rest", (await kept_store.prune_pages(ORG_A, [str(PA)]),
          await kept_store.load_page("k2", 1), (await kept_store.load_page("k3", 1)) is not None), (1, None, True))
    check("pruning with nobody named removes the club's pages", (await kept_store.prune_pages(ORG_A, []),
          await kept_store.load_page("k1", 1)), (2, None))
    await kept_store.save_page("k4", ORG_A, PA, "/{player_id}", "", "", 1, 1.0, "application/json", zlib.compress(b"x"))
    await sql("DELETE FROM organisations WHERE id = CAST(:o AS uuid)", o=str(ORG_A))
    check("a deleted club's pages go with it", await scalar("SELECT count(*) FROM kept_player_pages"), 0)
    check("writing a page for a club that no longer exists returns False",
          await kept_store.save_page("k5", ORG_A, PA, "/{player_id}", "", "", 1, 1.0, "application/json", b"x"), False)
    await sql("INSERT INTO organisations (id) VALUES (CAST(:o AS uuid))", o=str(ORG_A))   # for the sections below

    print("never raises")
    check("a value the codec cannot keep is skipped, returns False",
          await kept_store.save("board", ORG_A, "bad", 1, 1.0, [{"x": object()}], {}), False)
    check("and nothing was written for it", await kept_store.load("board", "bad", 1), None)
    check("a non-string key is refused", await kept_store.save("board", ORG_A, "bad2", 1, 1.0, [{1: 2}], {}), False)
    check("NaN is tagged, not refused", (await kept_store.save("board", ORG_A, "nan", 1, 1.0, [float("nan")], {}),
                                          (await kept_store.load("board", "nan", 1))[1][0] != (await kept_store.load("board", "nan", 1))[1][0]),
          (True, True))
    # A row whose stored JSON is damaged reads as "nothing there", never as an exception.
    await sql("""INSERT INTO kept_stats_cache (cache, cache_key, organisation_id, version, built_epoch, meta, payload)
                 VALUES ('board', 'damaged', CAST(:o AS uuid), 1, 1, '{}', CAST('[{"__t":"uuid","v":"not-a-uuid"}]' AS jsonb))""",
               o=str(ORG_A))
    check("a damaged row reads as nothing there", await kept_store.load("board", "damaged", 1), None)
    await sql("DROP TABLE kept_player_pages")
    check("with the pages table missing, load_page returns None and save_page / prune_pages do not raise",
          (await kept_store.load_page("k1", 1), await kept_store.save_page("k6", ORG_A, PA, "t", "", "", 1, 1.0, "m", b"x"),
           await kept_store.prune_pages(ORG_A, [])), (None, False, 0))
    await sql("DROP TABLE kept_stats_cache")
    check("with the table missing, load returns None", await kept_store.load("board", "a2", 1), None)
    check("with the table missing, save returns False", await kept_store.save("board", ORG_A, "x", 1, 1.0, [1], {}), False)
    check("with the table missing, load_meta returns []", await kept_store.load_meta("board", ORG_A, 1), [])
    await kept_store.forget("board", "x")
    check("with the table missing, forget does not raise", True)

    print("downgrade drops only this table")
    for stmt in STATEMENTS:
        await sql(stmt)
    for stmt in DOWNGRADE_405:
        await sql(stmt)
    check("both tables are gone", await scalar("SELECT to_regclass('kept_stats_cache') IS NULL AND to_regclass('kept_player_pages') IS NULL"))
    check("organisations (an earlier migration's table) is untouched", await scalar("SELECT to_regclass('organisations') IS NOT NULL"))
    await sql("DROP TABLE organisations")

    print()
    print("ALL OK" if not FAIL else f"{FAIL} FAILED")
    sys.exit(1 if FAIL else 0)


asyncio.run(main())
