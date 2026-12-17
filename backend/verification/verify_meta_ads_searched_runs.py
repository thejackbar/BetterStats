"""The Meta Ads club list reads a search the way the person meant it, not as the top result.

    createdb verify_searched_runs
    VERIFY_DATABASE_URL=postgresql+asyncpg://.../verify_searched_runs \\
        python -m verification.verify_meta_ads_searched_runs

The report (17 Dec 2026): someone typed "Towns" on /trial, scrolled down and picked Towns
Cricket Club. The club list showed Towns Cricket Club as "Selected a club" and, beside it,
"Qld Woolworths Community Program – Townsville Cowboys House." as "Searched only". Nobody
searched for that program: it was the top result while "tow" was typed. The `club_searched`
beacon records the top result, and get_searched_clubs grouped on it.

Measured against a real Postgres through the shipped services (get_searched_clubs, the HQ
widget's merge_clubs, and the Wizard Clubs page's resolved_searched_clubs, which shares the
resolver). Every "this row is absent" check is paired with one showing the same kind of row
can be present. A control run on the previous commit must REPORT the phantom rows, not crash.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import os
import sys
import uuid

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.models.db as mdb
from app.models.db import Base
from app.services import meta_ads as m
from app.services import platform_settings
from app.services import wizard_club_lists as w

DB_URL = os.environ.get("VERIFY_DATABASE_URL", "postgresql+asyncpg://postgres@127.0.0.1:5432/verify_searched_runs")
NEW = "120251284365570121"
NOW = dt.datetime.now(dt.timezone.utc)
MIN, D = dt.timedelta(minutes=1), dt.timedelta(days=1)
PASS: list[str] = []
FAIL: list[str] = []

WOOLIES = "Qld Woolworths Community Program – Townsville Cowboys House."
TOWNS = "Towns Cricket Club"


def check(name: str, ok: bool, detail: str = "") -> None:
    (PASS if ok else FAIL).append(name if ok else f"{name} — {detail}")
    print(f"  {'PASS' if ok else 'FAIL'}  {name}{'' if ok else f'  ({detail})'}")


# Copied from the lifespan's usage_events, column for column, with its later ALTERs.
USAGE_DDL = """CREATE TABLE IF NOT EXISTS usage_events (
    id BIGSERIAL PRIMARY KEY, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), event_type TEXT NOT NULL DEFAULT 'api',
    method TEXT NOT NULL DEFAULT 'GET', path TEXT NOT NULL DEFAULT '/', route TEXT, status INTEGER NOT NULL DEFAULT 0,
    duration_ms INTEGER, user_id UUID, org_id UUID, ip_hash TEXT, user_agent TEXT, referer TEXT, metadata JSONB DEFAULT '{}',
    visitor_id UUID, utm_source TEXT, utm_medium TEXT, utm_campaign TEXT, utm_content TEXT, utm_id TEXT, click_id TEXT,
    traffic_source TEXT, landing_path TEXT, country TEXT, time_on_page_ms INTEGER)"""

META_VIEW = {"utm_source": "meta", "utm_medium": "paid_social", "utm_campaign": "BC_AU_Trial_CBO_Sep2026",
             "traffic_source": "facebook"}


async def main() -> int:
    engine = create_async_engine(DB_URL)
    async with engine.begin() as conn:
        await conn.execute(text("DROP SCHEMA public CASCADE"))
        await conn.execute(text("CREATE SCHEMA public"))
        await conn.run_sync(Base.metadata.create_all)
        await conn.execute(text("DROP TABLE IF EXISTS usage_events"))
        await conn.execute(text(USAGE_DDL))
        await conn.execute(text("""CREATE TABLE IF NOT EXISTS platform_settings (
            id INTEGER PRIMARY KEY DEFAULT 1 CHECK (id = 1), settings JSONB NOT NULL DEFAULT '{}',
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW())"""))
        await conn.execute(text("INSERT INTO platform_settings (id, settings) VALUES (1, CAST(:s AS jsonb))"),
                           {"s": json.dumps({"meta_campaign_id": NEW})})
    Session = async_sessionmaker(engine, expire_on_commit=False)
    mdb.async_session_maker = Session
    m.CAMPAIGN_COUNTS_FROM[NEW] = NOW - 5 * D

    async def visitor(page_view: dict | None) -> uuid.UUID:
        v = uuid.uuid4()
        if page_view is not None:
            async with Session() as db:
                await db.execute(text("""INSERT INTO usage_events (created_at, event_type, path, visitor_id, utm_source,
                    utm_medium, utm_campaign, traffic_source) VALUES (:at, 'page_view', '/trial', :v, :us, :um, :uc, :ts)"""),
                    {"at": NOW - 60 * MIN, "v": v, "us": page_view.get("utm_source"), "um": page_view.get("utm_medium"),
                     "uc": page_view.get("utm_campaign"), "ts": page_view.get("traffic_source")})
                await db.commit()
        return v

    async def search(v, ago, query, top, result_count=None):
        meta = {"club_name": top, "club_org_id": f"org-{top[:12]}", "search_query": query}
        if result_count is not None:
            meta["result_count"] = result_count
        async with Session() as db:
            await db.execute(text("""INSERT INTO usage_events (created_at, event_type, route, path, visitor_id, metadata)
                VALUES (:at, 'self_serve_step', 'club_searched', '/trial', :v, CAST(:m AS jsonb))"""),
                {"at": NOW - ago, "v": v, "m": json.dumps(meta)})
            await db.commit()

    async def pick(v, ago, club):
        async with Session() as db:
            await db.execute(text("""INSERT INTO usage_events (created_at, event_type, route, path, visitor_id, metadata)
                VALUES (:at, 'self_serve_step', 'club_prepared', '/trial', :v, CAST(:m AS jsonb))"""),
                {"at": NOW - ago, "v": v, "m": json.dumps({"club_name": club, "club_org_id": "org-towns"})})
            await db.commit()

    # A. The report. The beacon fires when the top result changes, so "towns" sent nothing new.
    a = await visitor(META_VIEW)
    await search(a, 30 * MIN, "to", "Toowong Cricket Club", 40)
    await search(a, 29 * MIN, "tow", WOOLIES, 25)
    await pick(a, 28 * MIN, TOWNS)
    # B. The Warnbro case the Wizard Clubs page was built on: typed out in full, never picked.
    b = await visitor(META_VIEW)
    await search(b, 50 * MIN, "warn", "CNSW WWCF Program - Warners Bay")
    await search(b, 49 * MIN, "warnbro", "WA Cricket Programs - Warnbro Community High School")
    await search(b, 48 * MIN, "warnbro swa", "Warnbro Swans Cricket Club")
    # C. A search that named one club, never picked: a real "Searched only" lead.
    c = await visitor(META_VIEW)
    await search(c, 40 * MIN, "southern cross", "Southern Cross CC", 1)
    # D. A search too short to name anyone, never picked.
    d = await visitor(META_VIEW)
    await search(d, 35 * MIN, "bay", "Bayswater CC", 6)
    # E. Organic traffic, one club named: listed under all traffic, not under the campaign.
    e = await visitor({"traffic_source": None})
    await search(e, 20 * MIN, "applecross cricket", "Applecross Cricket Club", 1)
    # F. A club found by a word in the middle of its name and then picked.
    f = await visitor(META_VIEW)
    await search(f, 15 * MIN, "cowboys", "Northern Cowboys CC", 3)
    await pick(f, 14 * MIN, "Townsville Cowboys CC")

    async def searched(scope="campaign"):
        async with Session() as db:
            return await m.get_searched_clubs(db, 365, scope)

    def rows_by_name(res):
        return {(r.get("name") or ""): r for r in (res or {}).get("clubs") or []}

    print("the reported search")
    res = await searched()
    by = rows_by_name(res)
    names = sorted(by)
    check("the Woolworths program is not listed: nobody searched for it", WOOLIES not in by, str(names))
    check("nor is the first top result, Toowong", "Toowong Cricket Club" not in by, str(names))
    t = by.get(TOWNS) or {}
    check("the search is listed as the club the visitor picked", bool(t), str(names))
    check("and it is marked selected, so the panel says 'Selected a club'", t.get("selected") is True, str(t.get("selected")))
    check("confirmed by the pick, not guessed", t.get("confidence") == "confirmed", str(t.get("confidence")))
    check("its Where from is the Meta ad the visitor arrived on", ((t.get("origin") or {}).get("channel")) == "meta",
          str(t.get("origin")))
    check("both things typed are kept as evidence", sorted(t.get("queries") or []) == ["to", "tow"], str(t.get("queries")))

    print("the typing-run rules the Wizard Clubs page already used")
    check("Warnbro typed out in full is one club", "Warnbro Swans Cricket Club" in by, str(names))
    check("Warners Bay and the high school program are not listed",
          "CNSW WWCF Program - Warners Bay" not in by
          and "WA Cricket Programs - Warnbro Community High School" not in by, str(names))
    check("Warnbro Swans was never picked, so it stays Searched only",
          (by.get("Warnbro Swans Cricket Club") or {}).get("selected") is False)
    check("a search that returned one club is still a Searched only lead (the list can hold them)",
          (by.get("Southern Cross CC") or {}).get("selected") is False, str(names))
    check("a club found by a word inside its name and then picked is that club, confirmed",
          (by.get("Townsville Cowboys CC") or {}).get("confidence") == "confirmed"
          and "Northern Cowboys CC" not in by, str(names))

    print("a search that names nobody")
    check("'bay' is not listed as Bayswater CC", "Bayswater CC" not in by, str(names))
    q = next((r for r in (res or {}).get("clubs") or [] if r.get("key") == "search:bay"), None)
    check("it is listed as what was typed, flagged as a query", bool(q) and q.get("is_query_row") is True, str(q))
    check("with the top result carried only as a guess", (q or {}).get("guess_name") == "Bayswater CC", str(q))
    check("and never counted as selected", (q or {}).get("selected") is False, str(q))

    print("campaign scope and counts")
    check("organic search is left out of the campaign list", "Applecross Cricket Club" not in by, str(names))
    every = rows_by_name(await searched("all"))
    check("and shown under all traffic", "Applecross Cricket Club" in every, str(sorted(every)))
    check("the phantom is gone under all traffic too", WOOLIES not in every, str(sorted(every)))
    check("searched-only count matches the rows",
          res.get("searched_only_count") == sum(1 for r in res.get("clubs") or [] if not r.get("selected")),
          str(res.get("searched_only_count")))

    print("flag as test")
    async with Session() as db:
        await platform_settings.hide_meta_selection(db, "Southern Cross CC")
    res2 = await searched()
    check("a flagged club moves to hidden", "Southern Cross CC" not in rows_by_name(res2)
          and any(r.get("name") == "Southern Cross CC" for r in res2.get("hidden_clubs") or []))
    async with Session() as db:
        await platform_settings.hide_meta_selection(db, "search:bay")
    res3 = await searched()
    check("a query row can be flagged by its key too",
          any(r.get("key") == "search:bay" for r in res3.get("hidden_clubs") or []))

    print("the HQ widget and the Wizard Clubs page")
    from app.routers.hq_widget import merge_clubs
    merged = {r["name"]: r for r in merge_clubs({"clubs": []}, res, {"clubs": []})}
    check("the HQ widget's merged list has no Woolworths row", WOOLIES not in merged, str(sorted(merged)))
    check("and has Towns Cricket Club at Selected", (merged.get(TOWNS) or {}).get("stage") == "selected",
          str(merged.get(TOWNS)))
    async with Session() as db:
        wiz = {r["name"]: r for r in await w.resolved_searched_clubs(db, 365)}
    check("the Wizard Clubs page now confirms the reported search too",
          (wiz.get(TOWNS) or {}).get("confidence") == "confirmed" and WOOLIES not in wiz, str(sorted(wiz)))
    check("the Wizard Clubs page still resolves Warnbro", "Warnbro Swans Cricket Club" in wiz, str(sorted(wiz)))

    await engine.dispose()
    print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
    for msg in FAIL:
        print("  FAILED:", msg)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
