"""The picture of a club's live home page in the welcome email (services/club_page_images.py).

No database and no browser: the shipped module is loaded by path with stubs for its imports,
``comms._merge`` is lifted out of routers/comms.py by AST (so the real function runs without the
router's dependencies), and the real email 01 template is rendered through it.

    python verification/verify_club_page_images.py                  # the shipped code
    VERIFY_CONTROL=1 python verification/verify_club_page_images.py # no optional blocks, no hold: must FAIL

The DB-backed behaviour (candidates() SQL, the campaign hold inside run_sequence) and the real
Chromium shot are not covered here. The first needs Postgres, the second the running app.
"""
import ast
import asyncio
import importlib.util
import os
import re
import sys
import tempfile
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

BASE = "https://betterat.cricket"
BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent
CONTROL = bool(os.environ.get("VERIFY_CONTROL"))
TMP = Path(tempfile.mkdtemp(prefix="club-pages-"))

# ── stubs for what club_page_images imports ────────────────────────────────
def _mod(name, **attrs):
    m = types.ModuleType(name)
    m.__dict__.update(attrs)
    sys.modules[name] = m
    return m

class _Renderer:
    def __init__(self): self._pages = None; self._browser = None
    async def __aenter__(self): return self
    async def __aexit__(self, *a): return False

for n in ("app", "app.config", "app.services"):
    _mod(n)
sys.modules["app"].__path__ = []
sys.modules["app.services"].__path__ = []
_mod("app.config.settings", settings=types.SimpleNamespace(
    public_base_url=BASE + "/", teaser_image_dir=str(TMP)))
_teaser = _mod("app.services.club_teaser_images", ChromiumRenderer=_Renderer,
               image_root=lambda: TMP, render_base_url=lambda: BASE)
sys.modules["app.services"].club_teaser_images = _teaser
_mod("app.services.club_teaser_link", LIVE_CUSTOMER_SQL="(TRUE)")
_mod("sqlalchemy", text=lambda s: s)
_mod("sqlalchemy.ext")
_mod("sqlalchemy.ext.asyncio", AsyncSession=object)

spec = importlib.util.spec_from_file_location(
    "club_page_images", BACKEND / "app" / "services" / "club_page_images.py")
cpi = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cpi)

# ── the real _merge, lifted from routers/comms.py ──────────────────────────
def load_merge():
    src = (BACKEND / "app" / "routers" / "comms.py").read_text()
    tree = ast.parse(src)
    keep = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name in ("_merge", "_body_to_html"):
            keep.append(node)
        elif isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "_OPTIONAL_BLOCK_RE" for t in node.targets):
            keep.append(node)
    import html as _html_mod
    ns = {"re": re, "html_lib": _html_mod}
    exec(compile(ast.Module(body=keep, type_ignores=[]), "comms_merge", "exec"), ns)
    return ns["_merge"], ("_OPTIONAL_BLOCK_RE" in ns), ns["_body_to_html"], src

merge, has_blocks, body_to_html, COMMS_SRC = load_merge()
if CONTROL:  # the old behaviour: only token substitution, and nothing ever waits
    def merge(text, ctx):  # noqa: F811
        out = text or ""
        for k, v in ctx.items():
            out = re.sub(r"\{\{\s*" + re.escape(k) + r"\s*\}\}", str(v), out)
        return out
    cpi.should_hold = lambda v, first_due, now: False

fails = 0
def check(label, ok, detail=""):
    global fails
    print(("PASS " if ok else "FAIL ") + label + ("" if ok else f"  [{str(detail)[:160]}]"))
    fails += 0 if ok else 1

# ── slugs and paths ────────────────────────────────────────────────────────
check("a real slug is valid", cpi.valid_slug("essendon-cc"))
for bad in ("", "../etc", "a/b", "A", "-x", "x" * 81, None, "a b", "a.png"):
    check(f"slug {bad!r} is refused", not cpi.valid_slug(bad))
try:
    cpi.image_path("../x"); check("a path cannot be walked out of the folder", False)
except ValueError:
    check("a path cannot be walked out of the folder", True)
check("picture lives under club-pages/", cpi.image_path("essendon-cc") == TMP / "club-pages" / "essendon-cc.png")
check("page url", cpi.public_page_url("essendon-cc") == f"{BASE}/essendon-cc", cpi.public_page_url("essendon-cc"))
check("image url carries a version",
      cpi.public_image_url("essendon-cc", 123) == f"{BASE}/api/public/club-page/essendon-cc/image.png?v=123")
check("no picture on disk reads as no version", cpi.picture_version("essendon-cc") is None)

# ── holding a step ─────────────────────────────────────────────────────────
now = datetime(2026, 12, 9, 10, 0, tzinfo=timezone.utc)
due = now - timedelta(hours=1)
has_page = {"club_page_url": f"{BASE}/x", "club_page_image_url": ""}
has_pic = {"club_page_url": f"{BASE}/x", "club_page_image_url": f"{BASE}/p.png"}
check("a public page with no picture yet holds the step", cpi.should_hold(has_page, due, now))
check("a picture ends the hold", not cpi.should_hold(has_pic, due, now))
check("a club with no public page is never held (it will never have one)",
      not cpi.should_hold({"club_page_url": "", "club_page_image_url": ""}, due, now))
check("no vars at all is not held", not cpi.should_hold(None, due, now))
check("after the cutoff the step goes without the picture",
      not cpi.should_hold(has_page, now - timedelta(hours=cpi.WAIT_HOURS + 1), now))
check("still held just inside the cutoff",
      cpi.should_hold(has_page, now - timedelta(hours=cpi.WAIT_HOURS - 1), now))
check("naive due time is read as UTC, not a crash",
      cpi.should_hold(has_page, (now - timedelta(hours=1)).replace(tzinfo=None), now))
check("template detection sees padded tokens", cpi.template_needs_picture("<img src=\"{{ club_page_image_url }}\">"))
check("template detection ignores templates without it", not cpi.template_needs_picture("<p>{{club}}</p>"))
check("hold reason is plain and has no dashes", "—" not in cpi.HOLD_REASON and "–" not in cpi.HOLD_REASON)

# ── vars per club (fake session) ───────────────────────────────────────────
class _Rows:
    def __init__(self, rows): self._r = rows
    def mappings(self): return self
    def all(self): return self._r

class _Session:
    def __init__(self, rows): self.rows = rows
    async def execute(self, q, params=None): return _Rows(self.rows)

async def vars_case():
    (TMP / "club-pages").mkdir(parents=True, exist_ok=True)
    (TMP / "club-pages" / "has-pic.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 20)
    (TMP / "club-pages" / "empty.png").write_bytes(b"")
    rows = [{"id": "c1", "slug": "has-pic"}, {"id": "c2", "slug": "no-pic"},
            {"id": "c3", "slug": "empty"}, {"id": "c4", "slug": "../bad"}]
    out = await cpi.vars_by_club_ids(_Session(rows), ["c1", "c2", "c3", "c4", "c5"])
    check("a drawn club gets both variables", out["c1"]["club_page_url"].endswith("/has-pic")
          and "/club-page/has-pic/image.png?v=" in out["c1"]["club_page_image_url"], out["c1"])
    check("an undrawn club gets the link and a blank picture",
          out["c2"]["club_page_url"].endswith("/no-pic") and out["c2"]["club_page_image_url"] == "", out["c2"])
    check("a zero-byte file is not a picture", out["c3"]["club_page_image_url"] == "", out["c3"])
    check("a bad slug yields blanks, never a path", out["c4"] == cpi.BLANK_VARS, out["c4"])
    check("a club the query did not return still gets blanks (no raw token can leak)",
          out["c5"] == cpi.BLANK_VARS, out["c5"])
    check("an empty id list is fine", await cpi.vars_by_club_ids(_Session([]), []) == {})
asyncio.run(vars_case())

# ── drawing: one failure must not stop the batch ───────────────────────────
PNG = b"\x89PNG\r\n\x1a\n" + b"1" * 50

class _FakeRenderer:
    async def __aenter__(self): return self
    async def __aexit__(self, *a): return False
    async def shoot_home(self, url):
        slug = url.rsplit("/", 1)[-1]
        if slug == "new-club": raise cpi.NotReady("the home page has no games or players to show yet")
        if slug == "boom": raise RuntimeError("chromium fell over")
        if slug == "junk": return b"not a png"
        return PNG

class _SM:
    def __call__(self): return self
    async def __aenter__(self): return object()
    async def __aexit__(self, *a): return False

async def draw_case():
    async def fake_candidates(session, limit, club_slug=None):
        return [{"slug": s, "name": s} for s in ("good", "new-club", "boom", "junk", "good2")]
    cpi.candidates = fake_candidates
    out = await cpi.draw_pending(_SM(), limit=10, renderer_factory=_FakeRenderer)
    check("two clubs drawn", out["drawn"] == 2, out)
    check("a club with no data yet is 'waiting', not failed",
          [w["slug"] for w in out["waiting"]] == ["new-club"], out)
    check("real failures are listed and the batch carried on",
          sorted(f["slug"] for f in out["failed"]) == ["boom", "junk"], out)
    check("a non-PNG answer is never written", not (TMP / "club-pages" / "junk.png").exists())
    check("a good picture is on disk and is a PNG",
          (TMP / "club-pages" / "good.png").read_bytes()[:8] == b"\x89PNG\r\n\x1a\n")
    check("no half-written temp files are left behind",
          not [p for p in (TMP / "club-pages").iterdir() if p.name.endswith(".tmp")])
    dry = await cpi.draw_pending(_SM(), limit=10, apply=False, renderer_factory=_FakeRenderer)
    check("dry run reports what is due and draws nothing", dry["due"] == 5 and dry["drawn"] == 0, dry)
asyncio.run(draw_case())

# ── the email ──────────────────────────────────────────────────────────────
tpl = (REPO / "docs/email-templates/trial-nurture/01-welcome-and-demo.html").read_text()
ctx = {"first_name": "Sam", "club": "Essendon Cricket Club", "utm_code": "essendon",
       "club_page_url": f"{BASE}/essendon", "club_page_image_url": f"{BASE}/api/public/club-page/essendon/image.png?v=9"}
with_pic = merge(tpl, ctx)
img = re.search(r'<img src="([^"]+club-page[^"]+)"', with_pic)
check("with a picture: the PNG is embedded", bool(img) and img.group(1) == ctx["club_page_image_url"],
      img and img.group(1))
link = re.search(r'<a href="([^"]+)"[^>]*>\s*<img src="[^"]*club-page', with_pic)
check("with a picture: the PNG is wrapped in a link to the live home page",
      bool(link) and link.group(1).startswith(f"{BASE}/essendon?"), link and link.group(1))
check("with a picture: the link is tagged for tracking",
      bool(link) and "utm_campaign=trial_nurture_1_welcome" in link.group(1)
      and "utm_content=club_page_image" in link.group(1) and "utm_source=essendon" in link.group(1))
check("with a picture: the 'here it is, it's live' sentence is there",
      "Here it is." in with_pic and "is live on BetterCricket" in with_pic)
check("with a picture: no template tokens or block markers are left",
      "{{" not in with_pic and "<!--if:" not in with_pic and "<!--/if" not in with_pic,
      re.findall(r"\{\{[^}]*\}\}|<!--/?if[^>]*>", with_pic)[:3])

no_pic = merge(tpl, {**ctx, "club_page_image_url": ""})
check("without a picture: the whole section is gone",
      "club-page" not in no_pic and "Here it is." not in no_pic and "Open your club" not in no_pic)
check("without a picture: no empty image tag is left behind", '<img src=""' not in no_pic)
check("without a picture: nothing else was lost (booking cards, headline)",
      "Book with Jack" in no_pic and "Book with Elton" in no_pic and "Thanks for trying BetterCricket." in no_pic)
check("without a picture: no template tokens or block markers are left",
      "{{" not in no_pic and "<!--if:" not in no_pic and "<!--/if" not in no_pic,
      re.findall(r"\{\{[^}]*\}\}|<!--/?if[^>]*>", no_pic)[:3])
absent = merge(tpl, {k: v for k, v in ctx.items() if k != "club_page_image_url"})
check("a key missing from the context drops the section too, never leaks it",
      "club-page" not in absent and "Here it is." not in absent)
check("blank-only context (club has no public page) is also clean",
      "club-page" not in merge(tpl, {**ctx, "club_page_url": "", "club_page_image_url": ""}))
check("two optional blocks in one email are independent",
      merge("<!--if:a-->A<!--/if-->|<!--if:b-->B<!--/if-->", {"a": "1", "b": ""}) == "A|")
check("the shipped template has no em or en dashes in the new section",
      "—" not in tpl[tpl.index("<!--if:club_page_image_url-->"):tpl.index("<!--/if-->")]
      and "–" not in tpl[tpl.index("<!--if:club_page_image_url-->"):tpl.index("<!--/if-->")])


# ── choosing clubs by hand: resolve_clubs, draw_clubs, the background list, the script ──
if CONTROL:  # the feature did not exist: every entry point is absent
    for _n in ("resolve_clubs", "draw_clubs", "start_bulk", "bulk_status", "cancel_bulk", "why_not_public",
               "embed_bare_picture", "link_bare_page_url", "embed_club_page"):
        if hasattr(cpi, _n):
            delattr(cpi, _n)

ORGS = [
    {"id": "11111111-1111-1111-1111-111111111111", "slug": "good-cc", "name": "Good CC", "archived_at": None,
     "is_active": True, "password_protected": False, "is_marketing_outreach": False},
    {"id": "22222222-2222-2222-2222-222222222222", "slug": "old-cc", "name": "Old CC", "archived_at": "2025-01-01",
     "is_active": True, "password_protected": False, "is_marketing_outreach": False},
    {"id": "33333333-3333-3333-3333-333333333333", "slug": "pin-cc", "name": "Pin CC", "archived_at": None,
     "is_active": True, "password_protected": True, "is_marketing_outreach": False},
    {"id": "44444444-4444-4444-4444-444444444444", "slug": "off-cc", "name": "Off CC", "archived_at": None,
     "is_active": False, "password_protected": False, "is_marketing_outreach": False},
    {"id": "55555555-5555-5555-5555-555555555555", "slug": "bettercricket", "name": "BetterCricket", "archived_at": None,
     "is_active": True, "password_protected": False, "is_marketing_outreach": True},
    {"id": "66666666-6666-6666-6666-666666666666", "slug": "new-club", "name": "New Club", "archived_at": None,
     "is_active": True, "password_protected": False, "is_marketing_outreach": False},
    {"id": "77777777-7777-7777-7777-777777777777", "slug": "boom", "name": "Boom CC", "archived_at": None,
     "is_active": True, "password_protected": False, "is_marketing_outreach": False},
    {"id": "88888888-8888-8888-8888-888888888888", "slug": "Bad Slug!", "name": "Bad Slug", "archived_at": None,
     "is_active": True, "password_protected": False, "is_marketing_outreach": False},
]

class _OrgSession:
    async def execute(self, q, params=None):
        params = params or {}
        if "ids" in params:
            return _Rows([o for o in ORGS if o["id"] in params["ids"]])
        if "sl" in params:
            return _Rows([o for o in ORGS if o["slug"] in params["sl"]])
        return _Rows(list(ORGS))

class _OrgSM:
    def __call__(self): return self
    async def __aenter__(self): return _OrgSession()
    async def __aexit__(self, *a): return False

async def guarded(label, coro):
    try:
        await coro
    except Exception as e:  # noqa: BLE001 - a missing feature must report, not crash the run
        check(label, False, repr(e))

async def resolve_case():
    t, sk = await cpi.resolve_clubs(_OrgSession(), org_ids=[o["id"] for o in ORGS] + ["99999999-9999-9999-9999-999999999999"])
    slugs = [x["slug"] for x in t]
    check("a public club is a target", "good-cc" in slugs, slugs)
    check("targets come back in name order", slugs == sorted(slugs, key=lambda x: x), slugs)
    why = {s["name"] or s["ref"]: s["why"] for s in sk}
    check("an archived club is skipped with its reason", "archived" in why.get("Old CC", ""), why)
    check("a Draft PIN club is skipped with its reason", "Draft PIN" in why.get("Pin CC", ""), why)
    check("an inactive club is skipped with its reason", "inactive" in why.get("Off CC", ""), why)
    check("the outreach club is skipped", "outreach" in why.get("BetterCricket", ""), why)
    check("a club with an unusable slug is skipped, never turned into a path", "web address" in why.get("Bad Slug", ""), why)
    check("an id that matches nothing is named, not dropped",
          why.get("99999999-9999-9999-9999-999999999999") == "no such club", why)
    check("none of the skipped clubs is also a target",
          not ({"old-cc", "pin-cc", "off-cc", "bettercricket", "Bad Slug!"} & set(slugs)), slugs)
    t2, sk2 = await cpi.resolve_clubs(_OrgSession(), slugs=["Good-CC", "nope"])
    check("a slug is matched without regard to case", [x["slug"] for x in t2] == ["good-cc"], t2)
    check("an unknown slug is named", [s["why"] for s in sk2] == ["no such club"], sk2)
    t3, sk3 = await cpi.resolve_clubs(_OrgSession(), everyone=True)
    check("'all' is every public club and reports nobody as skipped",
          sorted(x["slug"] for x in t3) == ["boom", "good-cc", "new-club"] and sk3 == [], (t3, sk3))
    t4, _ = await cpi.resolve_clubs(_OrgSession(), org_ids=[ORGS[0]["id"], ORGS[0]["id"]], slugs=["good-cc"])
    check("the same club asked for twice is drawn once", len(t4) == 1, t4)
asyncio.run(guarded("resolve_clubs exists and runs", resolve_case()))

class _ManualRenderer(_FakeRenderer):
    pass

async def draw_case2():
    targets = [{"org_id": "1", "slug": s, "name": s} for s in ("good-cc", "new-club", "boom", "z")]
    stop_after = {"n": 0}
    seen = []
    async def on_result(r):
        seen.append(r["slug"])
        stop_after["n"] += 1
    r = await cpi.draw_clubs(_FakeRenderer(), targets, pause=0, on_result=on_result)
    check("each club gets one result in order", [x["slug"] for x in r] == ["good-cc", "new-club", "boom", "z"], r)
    check("statuses: drawn, waiting, failed, drawn",
          [x["status"] for x in r] == ["drawn", "waiting", "failed", "drawn"], [x["status"] for x in r])
    check("the callback saw every club", seen == ["good-cc", "new-club", "boom", "z"], seen)
    r2 = await cpi.draw_clubs(_FakeRenderer(), targets, pause=0, should_stop=lambda: stop_after["n"] >= 6)
    check("a stop request ends the list between clubs", len(r2) == 4, len(r2))
    flag = {"stop": False}
    async def stopper(res):
        flag["stop"] = True
    r3 = await cpi.draw_clubs(_FakeRenderer(), targets, pause=0, should_stop=lambda: flag["stop"], on_result=stopper)
    check("stopping after the first club draws only the first", len(r3) == 1, len(r3))
    async def bad_cb(res): raise RuntimeError("callback bug")
    r4 = await cpi.draw_clubs(_FakeRenderer(), targets[:2], pause=0, on_result=bad_cb)
    check("a broken callback does not stop the list", len(r4) == 2, len(r4))
asyncio.run(guarded("draw_clubs exists and runs", draw_case2()))

async def bulk_case():
    st0 = cpi.bulk_status()
    check("idle before anything is started", st0["running"] is False and st0["total"] == 0, st0)
    gate = asyncio.Event()
    in_flight = asyncio.Event()
    class _SlowRenderer(_FakeRenderer):
        async def shoot_home(self, url):
            in_flight.set()
            await gate.wait()
            return await super().shoot_home(url)
    ids = [o["id"] for o in ORGS]
    out = await cpi.start_bulk(_OrgSM(), ids, renderer_factory=_SlowRenderer, pause=0)
    check("a list starts and counts only the clubs that can be drawn", out["started"] and out["queued"] == 3, out)
    check("the clubs that cannot be drawn are listed with reasons", len(out["skipped"]) == 5
          and all(s["why"] for s in out["skipped"]), out["skipped"])
    again = await cpi.start_bulk(_OrgSM(), ids, renderer_factory=_SlowRenderer, pause=0)
    check("a second list while one runs is refused, with the reason",
          again["started"] is False and "already" in (again["reason"] or ""), again)
    check("the status shows it running with a total", cpi.bulk_status()["running"] and cpi.bulk_status()["total"] == 3,
          cpi.bulk_status())
    await asyncio.wait_for(in_flight.wait(), 5)
    check("cancel reports a list was running", cpi.cancel_bulk() is True)
    gate.set()
    for _ in range(200):
        if not cpi.bulk_status()["running"]:
            break
        await asyncio.sleep(0.01)
    st = cpi.bulk_status()
    check("cancelled: it stopped after the club in flight", st["running"] is False and st["done"] == 1, st)
    check("the finished list says how it went", st["drawn"] + st["waiting"] + st["failed"] == st["done"], st)
    check("cancel with nothing running is a no-op", cpi.cancel_bulk() is False)

    # a full run to the end, no cancel
    class _Fast(_FakeRenderer):
        pass
    out2 = await cpi.start_bulk(_OrgSM(), ids, renderer_factory=_Fast, pause=0)
    for _ in range(300):
        if not cpi.bulk_status()["running"]:
            break
        await asyncio.sleep(0.01)
    st2 = cpi.bulk_status()
    check("a whole list runs to the end", out2["started"] and st2["done"] == 3 and not st2["running"], st2)
    check("counts match what happened: 1 drawn, 1 waiting, 1 failed",
          (st2["drawn"], st2["waiting"], st2["failed"]) == (1, 1, 1), st2)
    check("results name each club and status",
          sorted((r["slug"], r["status"]) for r in st2["results"])
          == [("boom", "failed"), ("good-cc", "drawn"), ("new-club", "waiting")], st2["results"])
    check("nothing chosen is refused", (await cpi.start_bulk(_OrgSM(), []))["started"] is False)
    none = await cpi.start_bulk(_OrgSM(), [ORGS[1]["id"], ORGS[2]["id"]])
    check("a list with nothing drawable is refused with a reason",
          none["started"] is False and "None of those" in (none["reason"] or "") and len(none["skipped"]) == 2, none)
    big = await cpi.start_bulk(_OrgSM(), [f"{i:08d}-0000-0000-0000-000000000000" for i in range(cpi.MAX_MANUAL + 1)])
    check("a list over the cap is refused", big["started"] is False and "At most" in (big["reason"] or ""), big)
    class _NoChromium:
        async def __aenter__(self): raise RuntimeError("no chromium here")
        async def __aexit__(self, *a): return False
    await cpi.start_bulk(_OrgSM(), ids, renderer_factory=_NoChromium, pause=0)
    for _ in range(300):
        if not cpi.bulk_status()["running"]:
            break
        await asyncio.sleep(0.01)
    check("a browser that will not start ends the list with the error shown, not a crash",
          cpi.bulk_status()["running"] is False and "no chromium" in (cpi.bulk_status()["error"] or ""), cpi.bulk_status())
asyncio.run(guarded("start_bulk exists and runs", bulk_case()))

# the script
def load_script():
    sys.modules["app.services.club_page_images"] = cpi
    sys.modules["app.services"].club_page_images = cpi
    sp = importlib.util.spec_from_file_location("build_club_page_image",
                                                BACKEND / "app" / "scripts" / "build_club_page_image.py")
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m

async def script_case():
    scr = load_script()
    lines = []
    before = {p.name: p.stat().st_mtime_ns for p in (TMP / "club-pages").iterdir()}
    dry = await scr.run(_OrgSM(), clubs=["good-cc", "pin-cc"], out=lines.append)
    check("script dry run draws nothing and writes nothing",
          dry["targets"] == 1 and dry["drawn"] == 0
          and before == {p.name: p.stat().st_mtime_ns for p in (TMP / "club-pages").iterdir()}, (dry, lines))
    check("script dry run says why a club is skipped", any("Draft PIN" in l for l in lines), lines)
    check("script dry run tells you how to apply", any("--apply" in l for l in lines), lines)
    lines.clear()
    res = await scr.run(_OrgSM(), clubs=["good-cc", "new-club", "boom"], apply=True, pause=0,
                        renderer_factory=_FakeRenderer, out=lines.append)
    check("script --apply draws, reports waiting and failed separately",
          (res["drawn"], res["waiting"], res["failed"]) == (1, 1, 1), res)
    check("script --apply replaced the picture", (TMP / "club-pages" / "good-cc.png").read_bytes()[:8] == b"\x89PNG\r\n\x1a\n")
    allr = await scr.run(_OrgSM(), clubs=["all"], limit=2, out=lambda l: None)
    check("script 'all' honours --limit", allr["targets"] == 2, allr)
    none = await scr.run(_OrgSM(), clubs=["nope"], apply=True, out=lines.append)
    check("script with an unknown club draws nothing and says so", none["targets"] == 0 and none["skipped"] == 1, none)
asyncio.run(guarded("script runs", script_case()))


# ── a bare {{club_page_image_url}} is embedded as the linked picture ───────
async def bare_case():
    emb = cpi.embed_bare_picture
    ctx2 = {"first_name": "Mark", "club": "Hamilton Veterans Cricket Club",
            "club_page_url": f"{BASE}/hamilton", "club_page_image_url": f"{BASE}/api/public/club-page/hamilton/image.png?v=1"}
    # the body as it was typed in the editor: the address on a line of its own
    typed = "<p>{{club}}'s public page is now live at {{club_page_url}}</p>\n<p>{{club_page_image_url}}</p>\n<p>Next</p>"
    out = merge(emb(typed), ctx2)
    check("a bare token becomes an <img> with the picture address",
          f'<img src="{ctx2["club_page_image_url"]}"' in out, out)
    check("the picture is wrapped in a link to the club's home page",
          f'<a href="{ctx2["club_page_url"]}"' in out and out.index("<a href") < out.index("<img"), out)
    check("the picture address is no longer printed as text", ">" + ctx2["club_page_image_url"] + "<" not in out
          and "<p>" + ctx2["club_page_image_url"] not in out, out)
    check("picture-only rewrite leaves the page address text alone", f"is now live at {ctx2['club_page_url']}</p>" in out, out)
    check("no tokens or block markers are left", "{{" not in out and "<!--if" not in out and "<!--/if" not in out, out)
    # plain text body (no markup): escaped first, then the picture is embedded after
    plain = "Hi {{first_name}}\n\n{{club_page_image_url}}\n\nCheers"
    pout = merge(emb(body_to_html(plain)), ctx2)
    check("a plain-text body gets the picture too, and the rest is still escaped text",
          f'<img src="{ctx2["club_page_image_url"]}"' in pout and "Hi Mark<br>" in pout, pout)
    # no picture yet: nothing at all, not a broken image or a bare token
    blank = merge(emb(typed), {**ctx2, "club_page_image_url": ""})
    check("with no picture yet the line disappears whole", "<img" not in blank and "club-page" not in blank
          and "{{" not in blank, blank)
    check("the rest of the email is intact when there is no picture", "<p>Next</p>" in blank, blank)
    # the hand-built section in email 01 must not be rewritten
    hand = (REPO / "docs/email-templates/trial-nurture/01-welcome-and-demo.html").read_text()
    check("email 01's hand-built section is left exactly as written", emb(hand) == hand)
    check("a token inside src= is left alone", emb('<img src="{{club_page_image_url}}">') == '<img src="{{club_page_image_url}}">')
    check("a token inside single quotes or a style url() is left alone",
          emb("<img src='{{ club_page_image_url }}'>") == "<img src='{{ club_page_image_url }}'>"
          and emb("<div style=\"background:url({{club_page_image_url}})\">") ==
          "<div style=\"background:url({{club_page_image_url}})\">")
    check("running it twice changes nothing more", emb(emb(typed)) == emb(typed))
    check("padded tokens are found", "<img" in emb("<p>{{  club_page_image_url  }}</p>"))
    check("two bare tokens give two pictures", emb("<p>{{club_page_image_url}}</p><p>{{club_page_image_url}}</p>").count("<img") == 2)
    check("a body with no token is returned unchanged", emb("<p>Hello</p>") == "<p>Hello</p>" and emb(None) == "")
    # the render path really calls it, for the body only
    rp = COMMS_SRC[COMMS_SRC.index("def _render_parts"):COMMS_SRC.index("def _ses_config_set")]
    check("both body branches of _render_parts embed the page link and picture",
          rp.count("club_page_images.embed_club_page(") == 2, rp.count("club_page_images.embed_club_page("))
    check("the subject is merged without it (it must stay plain text)",
          "subject = _merge(subject or \"\", ctx)" in rp)
asyncio.run(guarded("embed_bare_picture exists and runs", bare_case()))


# ── a bare {{club_page_url}} becomes a live link ───────────────────────────
async def link_case():
    ln, full = cpi.link_bare_page_url, cpi.embed_club_page
    ctx3 = {"club": "Hamilton Veterans Cricket Club", "club_page_url": f"{BASE}/hamilton",
            "club_page_image_url": f"{BASE}/api/public/club-page/hamilton/image.png?v=1"}
    typed = "<p>{{club}}'s public page is now live at {{club_page_url}}</p>\n<p>{{club_page_image_url}}</p>"
    out = merge(full(typed), ctx3)
    check("the typed address becomes a live link to the club's page",
          f'<a href="{ctx3["club_page_url"]}"' in out and f'>{ctx3["club_page_url"]}</a>' in out, out)
    check("the link wraps the words that were the address, not the sentence",
          "is now live at <a" in out and "</a></p>" in out, out)
    check("the picture is still embedded and linked in the same email",
          f'<img src="{ctx3["club_page_image_url"]}"' in out, out)
    check("no tokens or block markers are left", "{{" not in out and "<!--" not in out, out)
    blank = merge(full(typed), {**ctx3, "club_page_url": "", "club_page_image_url": ""})
    check("a club with no public page gets neither an empty link nor a broken image",
          "<a" not in blank and "<img" not in blank and "{{" not in blank, blank)
    check("the sentence still reads when there is no page", "is now live at </p>" in blank, blank)
    nested = '<p><a href="https://x.test/y">see {{club_page_url}} now</a></p>'
    check("a token inside an existing link's text is not wrapped in a second link", ln(nested) == nested, ln(nested))
    check("a token after an earlier closed link is still linked",
          ln('<a href="x">a</a> then {{club_page_url}}').count("<a ") == 2)
    check("a token inside href= is left alone", ln('<a href="{{club_page_url}}">Open</a>') == '<a href="{{club_page_url}}">Open</a>')
    check("a token inside single quotes is left alone", ln("<a href='{{club_page_url}}'>Open</a>") == "<a href='{{club_page_url}}'>Open</a>")
    hand = (REPO / "docs/email-templates/trial-nurture/01-welcome-and-demo.html").read_text()
    check("email 01 is unchanged by the full rewrite", full(hand) == hand)
    check("running the link rewrite twice changes nothing more", ln(ln(typed)) == ln(typed))
    check("padded tokens are found", "<a " in ln("<p>{{ club_page_url }}</p>"))
    check("the subject path is not rewritten (no call there)",
          "subject = _merge(subject or \"\", ctx)" in COMMS_SRC[COMMS_SRC.index("def _render_parts"):COMMS_SRC.index("def _ses_config_set")])
    plain = merge(full(body_to_html("Visit {{club_page_url}} today\n\n{{club_page_image_url}}")), ctx3)
    check("a plain-text body gets the live link and the picture too",
          f'<a href="{ctx3["club_page_url"]}"' in plain and "<img" in plain and "Visit <a" in plain, plain)
asyncio.run(guarded("link_bare_page_url exists and runs", link_case()))

print(f"\n{'CONTROL RUN' if CONTROL else 'RUN'}: {fails} failure(s)")
sys.exit(1 if fails else 0)
