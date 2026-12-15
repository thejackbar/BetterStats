"""The Meta Ads HQ phone widget's feed: GET /api/hq-widget/meta-ads.

    createdb verify_hq_widget
    VERIFY_DATABASE_URL=postgresql+asyncpg://.../verify_hq_widget \\
        python -m verification.verify_hq_widget_feed

The ask: a phone widget for the Meta Ads HQ page, with its period and scope filters and the
last 3 registered clubs, refreshed hourly. The HQ page is cookie-only, so an hourly task reads
this feed with a dedicated read-only token instead.

Boots the real app (its lifespan builds every table), seeds clubs through the same tables the
registration flow writes, and calls the shipped route over ASGI. The club list is compared with
the HQ page's own `metaAdsClubs.mergeClubs`, run in Node on the same service results, so the
phone cannot drift from the page. A control run on the previous commit has no route: every
check must REPORT failing (404s), not crash.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import os
import subprocess
import sys
import time
import uuid

TOKEN = "t" * 40
DB_URL = os.environ.get("VERIFY_DATABASE_URL", "postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/verify_hq_widget")
os.environ["DATABASE_URL"] = DB_URL
os.environ["SYNC_DATABASE_URL"] = DB_URL.replace("+asyncpg", "")
os.environ["HQ_WIDGET_TOKEN"] = TOKEN
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import httpx  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import create_async_engine  # noqa: E402

NOW = dt.datetime.now(dt.timezone.utc)
H, D = dt.timedelta(hours=1), dt.timedelta(days=1)
CAMPAIGN = "BC_AU_Trial_CBO_Sep2026"
PASS: list[str] = []
FAIL: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    (PASS if ok else FAIL).append(name)
    print(f"  {'PASS' if ok else 'FAIL'}  {name}{'' if ok else f'  ({detail})'}")


META = {"utm_source": "meta", "utm_medium": "paid_social", "utm_campaign": CAMPAIGN, "utm_content": "history_video_4x5"}

# name, hours ago, attribution, flagged as test
COMPLETED = [
    ("Alpha CC", 2, META, False),
    ("Foxtrot CC", 4, {}, False),             # direct, not the campaign's
    ("Delta CC", 5, META, True),              # flagged as test: never shown
    ("Bravo CC", 24, META, False),
    ("Charlie CC", 72, {}, False),
    ("Echo CC", 240, META, False),            # outside 7 days, inside 14
]


# The raw-SQL tables the feed reads. Their DDL is taken from where the server takes it (the
# lifespan in app/main.py and the shared *_ddl modules), column for column with every later
# ALTER, so this harness cannot drift from production (CLAUDE.md rule 24). The full lifespan
# is not run: it expects tables only an old production database has.
RAW_TABLES = ("usage_events", "meta_ad_snapshots", "marketing_club_contacts", "email_events",
              "meta_lead_adjustments", "self_serve_acknowledgements", "platform_settings",
              "club_onboarding_requests", "marketing_clubs", "marketing_utm_aliases")


def lifespan_ddl() -> list[str]:
    import ast
    import re
    src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app/main.py")).read()
    # Each text(...) argument made only of plain string literals (adjacent ones concatenate).
    lit = r'(?:"""(?:.|\n)*?"""|"(?:[^"\\\n]|\\.)*")'
    out = []
    names = "|".join(RAW_TABLES)
    pat = re.compile(rf"(CREATE TABLE IF NOT EXISTS|ALTER TABLE|CREATE (UNIQUE )?INDEX IF NOT EXISTS \w+\s+ON)\s+({names})\b")
    for m in re.finditer(rf"text\(\s*((?:{lit}\s*)+)\)", src):
        sql = ast.literal_eval("(" + m.group(1) + ")")
        if pat.search(sql):
            out.append(sql)
    # The two column loops on these tables (`for _col ... in (...)` then an f-string ALTER).
    for m in re.finditer(r"for (_col(?:, _type)?) in \(([^:]*?)\):\s*await conn\.execute\(text\(\s*"
                         rf'f"ALTER TABLE ({names}) ADD COLUMN IF NOT EXISTS \{{_col\}} ([^"]*)"', src, re.S):
        body = re.sub(r"#[^\n]*", "", m.group(2))
        items = ast.literal_eval("(" + body.strip().rstrip(",") + ",)")
        for item in items:
            col, typ = (item, m.group(4)) if isinstance(item, str) else item
            out.append(f"ALTER TABLE {m.group(3)} ADD COLUMN IF NOT EXISTS {col} {typ.replace('{_type}', '')}".strip())
    return out


async def reset() -> None:
    from app.models.db import Base
    from app.services import club_teaser_ddl, webinar_ddl
    eng = create_async_engine(DB_URL)
    async with eng.begin() as c:
        await c.execute(text("DROP SCHEMA public CASCADE"))
        await c.execute(text("CREATE SCHEMA public"))
        await c.run_sync(Base.metadata.create_all)
    for sql in lifespan_ddl() + list(club_teaser_ddl.STATEMENTS) + list(webinar_ddl.STATEMENTS):
        async with eng.begin() as c:
            try:
                await c.execute(text(sql))
            except Exception as e:  # noqa: BLE001  a statement for a table this suite does not build
                if "does not exist" not in str(e):
                    raise
    await eng.dispose()


async def seed(db) -> None:
    from app.services import meta_ads, platform_settings
    for name, ago, attr, _test in COMPLETED:
        oid = uuid.uuid4()
        await db.execute(text("INSERT INTO organisations (id, name, slug, is_active, signup_source, signup_attribution) "
                              "VALUES (:i, :n, :s, true, :src, CAST(:a AS jsonb))"),
                         {"i": oid, "n": name, "s": name.lower().replace(" ", "-"),
                          "src": "self_serve_ad" if attr else "self_serve", "a": json.dumps(attr)})
        await db.execute(text("INSERT INTO self_serve_idempotency_keys (idempotency_key, email, status, created_at, org_id) "
                              "VALUES (:k, :e, 'completed', :at, :o)"),
                         {"k": str(uuid.uuid4()), "e": f"admin@{name[:5].lower().strip()}.example", "at": NOW - ago * H, "o": oid})
    # Newest of all, but only reached the Terms step: a lead, not a registration.
    await db.execute(text("INSERT INTO self_serve_acknowledgements (id, email, club_name, terms_version, privacy_version, accepted_at) "
                          "VALUES (:i, 'lead@terms.example', 'Terms Only CC', 'v1', 'v1', :at)"),
                     {"i": uuid.uuid4(), "at": NOW - 1 * H})
    await meta_ads.upsert_snapshot(db, NOW.date(), "campaign", {
        "spend": 412.5, "impressions": 30000, "link_clicks": 900, "link_ctr": 3.0, "landing_page_views": 700, "leads": 40})
    await platform_settings.hide_meta_selection(db, "Delta CC")
    await db.commit()


def page_merge(selected, searched, season) -> list[dict]:
    """The HQ page's own mergeClubs, run in Node on the same inputs."""
    js = ("const m = await import(process.argv[1]);"
          "const [a,b,c] = JSON.parse(require('fs').readFileSync(0,'utf8'));"
          "console.log(JSON.stringify(m.mergeClubs(a,b,c)))")
    path = os.path.join(ROOT, "frontend/src/pages/admin/metaAdsClubs.js")
    out = subprocess.run(["node", "--input-type=commonjs", "-e", f"(async()=>{{{js}}})()", path],
                         input=json.dumps([selected, searched, season], default=str), capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


async def main() -> int:
    from app.main import app
    await reset()
    from app.config.settings import settings
    from app.models.db import async_session_maker
    from app.services import meta_ads

    if True:
        async with async_session_maker() as db:
            await seed(db)

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as client:
            async def get(token):
                headers = {"X-Widget-Token": token} if token else {}
                return await client.get("/hq-widget/meta-ads", headers=headers)

            print("the token")
            r = await get(None)
            check("no token: 404", r.status_code == 404, str(r.status_code))
            r = await get("x" * 40)
            check("wrong token: 404", r.status_code == 404, str(r.status_code))
            ok = await get(TOKEN)
            check("right token: 200 (the route can answer at all)", ok.status_code == 200, f"{ok.status_code} {ok.text[:200]}")
            # Presence-safe: on a build with no such setting these two checks report failing.
            if "hq_widget_token" in type(settings).model_fields:
                saved = settings.hq_widget_token
                settings.hq_widget_token = "short"
                r = await get("short")
                short_ok = r.status_code == 404
                settings.hq_widget_token = ""
                r = await get("")
                empty_ok = r.status_code == 404
                settings.hq_widget_token = saved
            else:
                short_ok = empty_ok = False
            check("a configured token under 32 characters turns the feed off", short_ok, "no hq_widget_token setting")
            check("no configured token: 404 even for an empty header", empty_ok, "no hq_widget_token setting")
            r = await client.post("/hq-widget/meta-ads", headers={"X-Widget-Token": TOKEN})
            check("read only: a POST is refused", r.status_code == 405, str(r.status_code))

            feed = ok.json() if ok.status_code == 200 else {}
            views = feed.get("views") or {}

            def latest(key):
                return [c.get("name") for c in (views.get(key) or {}).get("latest") or []]

            print("the views")
            want = {p + s for p in ("h24", "d7", "d14", "d30", "whole") for s in ("Camp", "All")}
            check("every period and both scopes, as on the page", set(views) == want, str(sorted(views)))
            check("every key is letters and digits only (the widget's data file)",
                  bool(views) and all(k.isalnum() for k in list(views) + list(feed.get("headline") or {})), str(sorted(views)))
            check("7 days, all traffic: the 3 newest completed clubs, newest first",
                  latest("d7All") == ["Alpha CC", "Foxtrot CC", "Bravo CC"], str(latest("d7All")))
            check("a club flagged as test is never listed", bool(views) and all("Delta CC" not in latest(k) for k in views), "")
            check("a club that only reached Terms is not a registration", bool(views) and all("Terms Only CC" not in latest(k) for k in views), "")
            check("24 hours narrows it", latest("h24All") == ["Alpha CC", "Foxtrot CC"], str(latest("h24All")))
            check("this campaign leaves out direct registrations",
                  latest("d7Camp") == ["Alpha CC", "Bravo CC"], str(latest("d7Camp")))
            check("...and a longer period brings an older one back", "Echo CC" in latest("d14Camp"), str(latest("d14Camp")))
            v7 = views.get("d7All") or {}
            check("completed count leaves the test club out", v7.get("completed") == 4, str(v7.get("completed")))
            check("the Terms-only club is counted as Terms", v7.get("terms") == 1, str(v7.get("terms")))
            alpha = next((c for c in v7.get("latest") or [] if c.get("name") == "Alpha CC"), {})
            fox = next((c for c in v7.get("latest") or [] if c.get("name") == "Foxtrot CC"), {})
            check("where from: a Meta ad", alpha.get("origin") == "Meta ad", str(alpha))
            check("where from: direct", fox.get("origin") == "Direct", str(fox))

            print("same as the HQ page")
            for days, scope in ((7, "all"), (1, "all"), (7, "campaign"), (730, "campaign")):
                async with async_session_maker() as db:
                    a = await meta_ads.get_selected_clubs(db, days, scope)
                    b = await meta_ads.get_searched_clubs(db, days, scope)
                    c = await meta_ads.get_season_page_clubs(db, days, scope)
                rows = [x for x in page_merge(a, b, c) if not x["hidden"]]
                label = {1: "h24", 7: "d7", 730: "whole"}[days] + {"all": "All", "campaign": "Camp"}[scope]
                page_latest = [x["name"] for x in rows if x["stage"] == "completed"][:3]
                v = views.get(label) or {}
                check(f"{label} {scope}: the page's own merge lists the same 3 clubs", page_latest == latest(label),
                      f"page {page_latest} feed {latest(label)}")
                check(f"{label} {scope}: and the same club and Completed counts",
                      (len(rows), sum(1 for x in rows if x["stage"] == "completed")) == (v.get("clubs"), v.get("completed")),
                      f"page {(len(rows), sum(1 for x in rows if x['stage'] == 'completed'))} feed {(v.get('clubs'), v.get('completed'))}")

            print("the headline and privacy")
            with open(os.environ.get("HQ_FEED_SAMPLE", os.devnull), "w") as fh:
                fh.write(ok.text)
            head = feed.get("headline") or {}
            check("spend from the stored snapshot", head.get("spend") == 412.5, str(head))
            check("trial signups and paid clubs are numbers", isinstance(head.get("trials"), int) and isinstance(head.get("converted"), int), str(head))
            check("a figure that cannot be given is left out, never null (no cost per signup in this seed)",
                  ok.status_code == 200 and "null" not in ok.text and "costPerTrial" not in head and "spend" in head, str(head))
            check("no contact email anywhere in the feed", ok.status_code == 200 and "@" not in ok.text, "an @ is in the payload")
            check("small enough for the widget (under 16 KB)", ok.status_code == 200 and len(ok.content) < 16000, str(len(ok.content)))

            print("slow builds (nginx gives an API call 60 seconds)")
            from app.routers import hq_widget as hw
            cache = getattr(hw, "_cache", None)
            has_cache = isinstance(cache, dict) and hasattr(hw, "build_feed")
            # Presence-safe: on the old build there is no cache and these report failing.
            if has_cache:
                calls = []
                real_build = hw.build_feed

                async def counting(db):
                    calls.append(1)
                    return await real_build(db)

                hw.build_feed = counting
                again = await get(TOKEN)
                check("a fresh copy is served without building again",
                      again.status_code == 200 and not calls and again.json().get("at") == feed.get("at"), f"builds {len(calls)}")

                async def slow(db):
                    await asyncio.sleep(3)
                    return {"version": 1, "at": "new", "headline": {}, "views": {}}

                hw.build_feed, hw.WAIT_SECONDS = slow, 0.5
                cache["built"] = float("-inf")  # make the copy stale
                t0 = time.monotonic()
                stale = await get(TOKEN)
                waited = time.monotonic() - t0
                check("a slow build: the last good copy goes out at once, with its own age",
                      stale.status_code == 200 and stale.json().get("at") == feed.get("at") and waited < 2,
                      f"{stale.status_code} {waited:.1f}s")
                await hw._build_task
                check("...and the build carries on and replaces it", cache["body"].get("at") == "new", str(cache["body"].get("at")))
                cache["body"], cache["built"] = None, float("-inf")
                first = await get(TOKEN)
                check("no copy yet and the build is slow: our own 503 that says so, quickly",
                      first.status_code == 503 and "being built" in first.text, f"{first.status_code} {first.text[:80]}")
                await hw._build_task

                async def broken(db):
                    raise RuntimeError("boom")

                hw.build_feed = broken
                cache["built"] = float("-inf")
                kept = await get(TOKEN)
                check("a failed build keeps the last good copy", kept.status_code == 200 and kept.json().get("at") == "new",
                      f"{kept.status_code} {kept.text[:80]}")
                hw.build_feed = real_build
            else:
                for name in ("a fresh copy is served without building again",
                             "a slow build: the last good copy goes out at once, with its own age",
                             "...and the build carries on and replaces it",
                             "no copy yet and the build is slow: our own 503 that says so, quickly",
                             "a failed build keeps the last good copy"):
                    check(name, False, "no background build in this version")

    print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
