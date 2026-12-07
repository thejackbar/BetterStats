"""A new club's starter brand: crest from Cricket Australia, background off, white edge, colours.

Covers the crest clean-up and colour rules on synthetic logos (pure), giving a club its starter
brand on a real Postgres (what is written, what is never overwritten: an upload, saved colours,
the New Club form's colours), where the crest address comes from (the directory row first, then
one confirmed search), the wizard's Branding detection, the settings payload, the served logo,
and that onboarding queues the step ahead of the first sync.

Run:
  DATABASE_URL=postgresql+asyncpg://postgres@/betterstats_verify?host=/tmp&port=5439 \\
  python verification/verify_starter_brand.py

Control: against the commit before this change, the onboarding checks fail (no task queued, no
logo) and every service check reports FAIL, not a crash (the service import is presence-safe).
"""
from __future__ import annotations

import asyncio
import io
import os
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("SECRET_KEY", "verify-secret-key-for-tests-only")

from PIL import Image, ImageDraw
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models.db import Base, MarketingClub, Organisation, User

try:
    from app.services import starter_brand as sb
except ImportError:  # the control commit has no such module
    sb = None

DB = os.environ["DATABASE_URL"]
if "verify" not in (make_url(DB).database or "").lower():
    print("REFUSING to run: not a verification database. These checks delete rows.")
    sys.exit(2)
engine = create_async_engine(DB, echo=False)
Session = async_sessionmaker(engine, expire_on_commit=False)
PASS = FAIL = 0


def check(label, ok, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  ok   {label}")
    else:
        FAIL += 1
        print(f"  FAIL {label}{('  -- ' + detail) if detail else ''}")


def png(im) -> bytes:
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


NAVY, GOLD, MAROON = (20, 40, 110), (235, 180, 30), (110, 20, 35)


def crest_on_white() -> bytes:
    """A navy shield with a gold band and a maroon outline on a plain white square."""
    im = Image.new("RGB", (300, 300), (255, 255, 255))
    d = ImageDraw.Draw(im)
    d.polygon([(60, 40), (240, 40), (240, 170), (150, 260), (60, 170)], fill=NAVY, outline=MAROON, width=3)
    d.rectangle([68, 110, 232, 140], fill=GOLD)
    return png(im)


def crest_cut_out() -> bytes:
    im = Image.new("RGBA", (300, 300), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.ellipse([40, 40, 260, 260], fill=(*NAVY, 255))
    d.rectangle([60, 135, 240, 165], fill=(*GOLD, 255))
    return png(im)


def full_bleed() -> bytes:
    """Artwork to every edge, like a photo badge: a smooth two-way colour blend, no plain background."""
    im = Image.new("RGB", (300, 300))
    px = im.load()
    for y in range(300):
        for x in range(300):
            px[x, y] = (int(20 + 215 * x / 299), int(40 + 140 * y / 299), int(110 - 80 * x / 299))
    return png(im)


def corners_clear(data: bytes) -> bool:
    im = Image.open(io.BytesIO(data)).convert("RGBA")
    w, h = im.size
    return all(im.getpixel(c)[3] == 0 for c in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)))


def has_white_rim(data: bytes) -> bool:
    """Walking in from the left edge on the middle row, the first opaque pixel is white."""
    im = Image.open(io.BytesIO(data)).convert("RGBA")
    y = im.height // 2
    for x in range(im.width):
        p = im.getpixel((x, y))
        if p[3] >= 200:
            return p[0] > 230 and p[1] > 230 and p[2] > 230
    return False


def near(hex_, rgb, tol=60):
    h = hex_.lstrip("#")
    c = (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    return sum(abs(a - b) for a, b in zip(c, rgb)) <= tol


async def reset():
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: Base.metadata.create_all(
            c, tables=[User.__table__, Organisation.__table__, MarketingClub.__table__]))
        try:
            from app.services.starter_brand_ddl import STATEMENTS
        except ImportError:  # control commit
            STATEMENTS = []
        for s in STATEMENTS:
            await conn.execute(text(s))
        await conn.execute(text("DELETE FROM marketing_clubs"))
        await conn.execute(text("DELETE FROM organisations"))


async def new_org(**kw) -> uuid.UUID:
    oid = uuid.uuid4()
    async with Session() as s:
        s.add(Organisation(id=oid, name=kw.pop("name", f"Club {oid.hex[:6]}"), short_name="", **kw))
        await s.commit()
    return oid


async def load(oid) -> Organisation:
    async with Session() as s:
        return await s.get(Organisation, oid)


class Calls:
    def __init__(self, logo=None, results=None):
        self.search_calls, self.fetch_calls = [], []
        self.logo, self.results = logo, results

    async def search(self, q):
        self.search_calls.append(q)
        return self.results or []

    async def fetch(self, url):
        self.fetch_calls.append(url)
        return self.logo


def ca_result(guid, url="https://cdn.example.org/crest.png"):
    return [{"name": "Wrong Club", "organisationGuid": str(uuid.uuid4()), "logoURL": "https://cdn.example.org/wrong.png"},
            {"name": "Right Club", "organisationGuid": guid, "logoURL": url}]


async def pure_checks():
    print("\nCrest clean-up and colours (pure)")
    if sb is None:
        check("starter_brand service exists", False, "no app.services.starter_brand")
        return
    m = sb.make_brand(crest_on_white())
    check("a crest on white is cut out and edged", m and m["cut"] == "edge", str(m and m["cut"]))
    check("its corners are see-through", m and corners_clear(m["png"]))
    check("it has a white rim (die-cut edge)", m and has_white_rim(m["png"]))
    check("primary colour is the navy (nudged, still blue)",
          m and m["accent"] and (lambda h: int(h[5:7], 16) > int(h[1:3], 16))(m["accent"]), str(m and m["accent"]))
    check("secondary colour is the gold", m and m["accent2"] and near(m["accent2"], GOLD), str(m and m["accent2"]))
    check("the white background is not read as a colour",
          m and all(not near(c, (255, 255, 255), 30) for c in (m["accent"], m["accent2"]) if c))

    m2 = sb.make_brand(crest_cut_out())
    check("an already see-through crest only gets the edge", m2 and m2["cut"] == "edge_only", str(m2 and m2["cut"]))
    check("and has a white rim", m2 and has_white_rim(m2["png"]))
    m3 = sb.make_brand(full_bleed())
    check("artwork to the edge is kept as it is", m3 and m3["cut"] == "as_is", str(m3 and m3["cut"]))
    check("and has no white rim added", m3 and not has_white_rim(m3["png"]))
    check("bytes that are not an image give nothing", sb.make_brand(b"<svg onload=alert(1)>") is None)
    grey = png(Image.new("RGB", (100, 100), (255, 255, 255)).copy())
    im = Image.open(io.BytesIO(grey)); ImageDraw.Draw(im).ellipse([20, 20, 80, 80], fill=(30, 30, 30))
    mg = sb.make_brand(png(im))
    check("a black and white crest gives no colours", mg and mg["accent"] is None and mg["accent2"] is None)

    from app.services import club_teaser_theme as tt
    mid = "#e0457b"
    check("a colour that reads on both pages is left alone", sb.readable_both(mid) == mid, sb.readable_both(mid))
    navy = sb.readable_both("#142870")
    c = tuple(int(navy[i:i + 2], 16) for i in (1, 3, 5))
    check("navy is lifted toward 3:1 on the dark page", tt._contrast(c, tt.PAGE_BG["dark"]) > tt._contrast((20, 40, 112), tt.PAGE_BG["dark"]), navy)
    check("but keeps at least 2:1 on the light page", tt._contrast(c, tt.PAGE_BG["light"]) >= 2.0, navy)
    yel = sb.readable_both("#ffe600")
    cy = tuple(int(yel[i:i + 2], 16) for i in (1, 3, 5))
    check("yellow is darkened for the light page", tt._contrast(cy, tt.PAGE_BG["light"]) > tt._contrast((255, 230, 0), tt.PAGE_BG["light"]), yel)
    check("and keeps 2:1 on the dark page", tt._contrast(cy, tt.PAGE_BG["dark"]) >= 2.0, yel)


async def db_checks():
    print("\nGiving a club its starter brand (real Postgres)")
    if sb is None:
        check("starter_brand service exists", False)
        return
    guid = str(uuid.uuid4())

    # 1. A fresh club.
    oid = await new_org()
    calls = Calls(logo=crest_on_white(), results=ca_result(guid))
    done = await sb.apply_starter_brand(oid, guid, "Right Club", session_maker=Session,
                                        search=calls.search, fetch=calls.fetch)
    o = await load(oid)
    check("fresh club: crest and colours written", done == {"logo": True, "colours": True}, str(done))
    check("one search, by name", calls.search_calls == ["Right Club"], str(calls.search_calls))
    check("the crest fetched is the one on the club's own id, not the first result",
          calls.fetch_calls == ["https://cdn.example.org/crest.png"], str(calls.fetch_calls))
    check("logo stored as a PNG we made", o.logo_mime == "image/png" and o.logo_data and bytes(o.logo_data)[:4] == b"\x89PNG")
    check("stored crest is the cut-out with corners clear", o.logo_data and corners_clear(bytes(o.logo_data)))
    check("logo_url points at our own logo route",
          (o.logo_url or "").startswith(f"/api/images/organisations/{oid}/logo?v="), o.logo_url)
    check("the crest shows on the club dashboard by default", o.public_header_logo is True)
    tc = o.theme_config or {}
    check("theme_config carries the accent and accent2", tc.get("accent") and tc.get("accent2") and near(tc["accent2"], GOLD), str(tc))
    check("legacy accent_color mirrors the accent (as Settings does)", o.accent_color == tc.get("accent"))
    rec = o.starter_brand or {}
    check("what was written is recorded", rec.get("logo_url") == o.logo_url and rec.get("accent") == tc.get("accent")
          and rec.get("source") == "https://cdn.example.org/crest.png" and rec.get("cut") == "edge", str(rec))
    st = sb.still_starter(o)
    check("still_starter: applied, logo and colours", st["applied"] and st["logo"] and st["colours"], str(st))

    from app.routers.onboarding_wizard import _starter_untouched
    check("wizard: an untouched starter crest keeps Branding open", _starter_untouched(o) is True)
    o.logo_url = f"/api/images/organisations/{oid}/logo?v=upload1"
    check("wizard: a replaced crest counts as the club's own", _starter_untouched(o) is False)
    o.logo_url = rec["logo_url"]
    o.theme_config = {**tc, "accent": "#123456"}
    check("wizard: changed colours count as the club's own", _starter_untouched(o) is False)
    check("still_starter sees the colour change", sb.still_starter(o)["colours"] is False and sb.still_starter(o)["logo"] is True)

    # The served logo.
    from app.routers.images import get_org_logo
    async with Session() as s:
        resp = await get_org_logo(str(oid), None, s)
    check("the logo route serves the stored crest", getattr(resp, "body", b"")[:4] == b"\x89PNG"
          and resp.media_type == "image/png", str(getattr(resp, "media_type", None)))

    # 2. Running again changes nothing and fetches nothing.
    again = Calls(logo=crest_cut_out(), results=ca_result(guid))
    r2 = await sb.apply_starter_brand(oid, guid, "Right Club", session_maker=Session, search=again.search, fetch=again.fetch)
    o2 = await load(oid)
    check("a branded club is left alone with no calls", r2 is None and not again.search_calls and not again.fetch_calls)
    check("its crest is unchanged", bytes(o2.logo_data) == bytes(o.logo_data))

    # 3. An uploaded logo is never replaced; empty colours are still filled.
    up = await new_org(logo_url="/api/images/organisations/x/logo?v=mine", logo_data=b"MINE", logo_mime="image/jpeg")
    c3 = Calls(logo=crest_on_white(), results=ca_result(guid))
    r3 = await sb.apply_starter_brand(up, guid, "Right Club", session_maker=Session, search=c3.search, fetch=c3.fetch)
    o3 = await load(up)
    check("uploaded logo kept byte for byte", bytes(o3.logo_data) == b"MINE" and o3.logo_mime == "image/jpeg"
          and o3.logo_url.endswith("v=mine"))
    check("header switch not turned on for a crest we did not write", o3.public_header_logo is False)
    check("colours still filled for that club", r3 == {"logo": False, "colours": True} and (o3.theme_config or {}).get("accent"), str(r3))
    check("record says no logo was written", (o3.starter_brand or {}).get("logo_url") is None)

    # 4. Saved colours are never replaced.
    sc = await new_org(theme_config={"accent": "#ff0000"})
    c4 = Calls(logo=crest_on_white(), results=ca_result(guid))
    r4 = await sb.apply_starter_brand(sc, guid, "Right Club", session_maker=Session, search=c4.search, fetch=c4.fetch)
    o4 = await load(sc)
    check("saved accent kept", o4.theme_config == {"accent": "#ff0000"}, str(o4.theme_config))
    check("crest still written for that club", r4 == {"logo": True, "colours": False} and o4.logo_data, str(r4))

    # 5. The New Club form's colours (legacy columns, non-default) are respected.
    fc = await new_org(primary_color="#aa0000", accent_color="#002200")
    c5 = Calls(logo=crest_on_white(), results=ca_result(guid))
    r5 = await sb.apply_starter_brand(fc, guid, "Right Club", session_maker=Session, search=c5.search, fetch=c5.fetch)
    o5 = await load(fc)
    check("form colours kept, no theme_config written", o5.theme_config is None and o5.accent_color == "#002200", str(o5.theme_config))
    check("crest written for that club", r5 and r5["logo"] is True, str(r5))

    # 6. The directory row's crest address saves the search.
    dc = await new_org(name="Directory Club")
    async with Session() as s:
        await s.execute(text(
            "INSERT INTO marketing_clubs (id, name, existing_org_id, logo_url, grassroots_guid) "
            "VALUES (CAST(:i AS uuid), 'Directory Club', CAST(:o AS uuid), 'https://cdn.example.org/dir.png', :g)"),
            {"i": str(uuid.uuid4()), "o": str(dc), "g": guid})
        await s.commit()
    c6 = Calls(logo=crest_on_white(), results=ca_result(guid))
    await sb.apply_starter_brand(dc, guid, "Directory Club", session_maker=Session, search=c6.search, fetch=c6.fetch)
    check("directory crest used, no search", not c6.search_calls and c6.fetch_calls == ["https://cdn.example.org/dir.png"],
          f"{c6.search_calls} {c6.fetch_calls}")

    # 7. No crest on Cricket Australia: nothing changes.
    nc = await new_org()
    c7 = Calls(logo=crest_on_white(), results=[{"name": "Other", "organisationGuid": str(uuid.uuid4()), "logoURL": "https://x/y.png"}])
    r7 = await sb.apply_starter_brand(nc, guid, "Nobody", session_maker=Session, search=c7.search, fetch=c7.fetch)
    o7 = await load(nc)
    check("a name match on another id is not trusted: no fetch", not c7.fetch_calls and r7 is None)
    check("that club keeps the default look", o7.logo_data is None and o7.theme_config is None and o7.starter_brand is None)

    # 8. A crest that will not decode: nothing changes, nothing raises.
    bc = await new_org()
    c8 = Calls(logo=b"not an image", results=ca_result(guid))
    r8 = await sb.apply_starter_brand(bc, guid, "Right Club", session_maker=Session, search=c8.search, fetch=c8.fetch)
    o8 = await load(bc)
    check("undecodable crest: no change, no error", r8 is None and o8.logo_data is None and o8.starter_brand is None)

    # 9. A search that blows up: never raises.
    async def boom(q):
        raise RuntimeError("CA down")
    ec = await new_org()
    r9 = await sb.apply_starter_brand(ec, guid, "Right Club", session_maker=Session, search=boom, fetch=c8.fetch)
    check("a failing search never raises", r9 is None)


async def onboarding_checks():
    print("\nOnboarding queues the starter brand ahead of the first sync")
    from fastapi import BackgroundTasks
    from app.routers import organisations as orgs
    from app.services import playhq_client, sync as sync_mod

    guid = str(uuid.uuid4())

    async def fake_get(org_id):
        return {"id": org_id, "name": "", "shortName": ""}

    async def fake_run(org_id, kind, *a, **k):
        return uuid.uuid4()

    old_get, old_run = playhq_client.get_organisation, sync_mod.start_sync_run
    playhq_client.get_organisation, sync_mod.start_sync_run = fake_get, fake_run
    try:
        bt = BackgroundTasks()
        async with Session() as s:
            org, _run, name = await orgs._onboard_club_core(s, bt, guid, "Onboard Club")
        names = [t.func.__name__ for t in bt.tasks]
    finally:
        playhq_client.get_organisation, sync_mod.start_sync_run = old_get, old_run
        orgs._org_sync_running.discard(guid)
    check("a starter brand task is queued", "_starter_brand_safe" in names, str(names))
    check("the first sync is still queued", "_sync_safe" in names, str(names))
    check("the brand runs before the sync",
          "_starter_brand_safe" in names and names.index("_starter_brand_safe") < names.index("_sync_safe"), str(names))
    brand = next((t for t in bt.tasks if t.func.__name__ == "_starter_brand_safe"), None)
    org_id = getattr(org, "id", None)
    check("it is given the club's id, the CA guid and the name",
          brand is not None and list(brand.args) == [org_id, guid, "Onboard Club"], str(brand and brand.args))

    if brand is not None and sb is not None:
        calls = Calls(logo=crest_on_white(), results=ca_result(guid))
        real = sb.apply_starter_brand

        async def wired(o, g, n):
            return await real(o, g, n, session_maker=Session, search=calls.search, fetch=calls.fetch)
        sb.apply_starter_brand = wired
        try:
            await brand.func(*brand.args)
        finally:
            sb.apply_starter_brand = real
        o = await load(org.id)
        check("running the queued task gives the onboarded club its crest", o.logo_data is not None and o.public_header_logo)

        async def slow(o, g, n):
            await asyncio.sleep(5)
        old_t = orgs.STARTER_BRAND_TIMEOUT
        orgs.STARTER_BRAND_TIMEOUT, sb.apply_starter_brand = 0.2, slow
        try:
            await brand.func(*brand.args)
            check("a slow crest host is cut off and never raises", True)
        except Exception as e:  # noqa: BLE001
            check("a slow crest host is cut off and never raises", False, repr(e))
        finally:
            orgs.STARTER_BRAND_TIMEOUT, sb.apply_starter_brand = old_t, real


async def main():
    await reset()
    await pure_checks()
    await db_checks()
    await onboarding_checks()
    await engine.dispose()
    print(f"\n{PASS} passed, {FAIL} failed")
    sys.exit(1 if FAIL else 0)


asyncio.run(main())
