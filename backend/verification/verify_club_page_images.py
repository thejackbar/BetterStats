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
        if isinstance(node, ast.FunctionDef) and node.name == "_merge":
            keep.append(node)
        elif isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "_OPTIONAL_BLOCK_RE" for t in node.targets):
            keep.append(node)
    ns = {"re": re}
    exec(compile(ast.Module(body=keep, type_ignores=[]), "comms_merge", "exec"), ns)
    return ns["_merge"], ("_OPTIONAL_BLOCK_RE" in ns)

merge, has_blocks = load_merge()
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

print(f"\n{'CONTROL RUN' if CONTROL else 'RUN'}: {fails} failure(s)")
sys.exit(1 if fails else 0)
