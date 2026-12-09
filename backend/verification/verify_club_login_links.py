"""Emailed sign-in links name the club (services/club_login_link.py).

Pure, no database: the helper only builds strings. It loads the module by path with a stub
``app.config.settings`` so it runs without the app's dependencies. The DB-backed suites
(verify_notifications.py) cover the digest end to end.

    python verification/verify_club_login_links.py            # the shipped helper
    VERIFY_CONTROL=1 python verification/verify_club_login_links.py   # the old plain links: must FAIL
"""
import importlib.util
import os
import sys
import types
from pathlib import Path

BASE = "https://betterat.cricket"
ROOT = Path(__file__).resolve().parents[1] / "app" / "services" / "club_login_link.py"

# Stub only what the helper imports.
for name in ("app", "app.config", "app.config.settings"):
    sys.modules.setdefault(name, types.ModuleType(name))
sys.modules["app.config.settings"].settings = types.SimpleNamespace(public_base_url=BASE + "/")
spec = importlib.util.spec_from_file_location("club_login_link", ROOT)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

CONTROL = bool(os.environ.get("VERIFY_CONTROL"))
if CONTROL:  # the previous behaviour: no club on any link
    m.club_login_url = lambda slug, next_path=None, base=None: (
        f"{BASE}{next_path}" if (next_path or "").startswith("/admin") else f"{BASE}/login")
    m.rewrite_plain_login_links = lambda html, slug, base=None: html

fails = 0
def check(label, ok, detail=""):
    global fails
    print(("PASS " if ok else "FAIL ") + label + ("" if ok else f"  [{detail}]"))
    fails += 0 if ok else 1

u = m.club_login_url
check("button link names the club", u("essendon", "/admin") == f"{BASE}/login?club=essendon", u("essendon", "/admin"))
check("no path at all is the club's login too", u("essendon") == f"{BASE}/login?club=essendon")
check("a deeper admin page rides in next, slashes readable",
      u("essendon", "/admin/notifications") == f"{BASE}/login?club=essendon&next=/admin/notifications",
      u("essendon", "/admin/notifications"))
check("a module route rides in next", "next=/admin/betterselect" in u("essendon", "/admin/betterselect"))
check("no slug: plain /admin for an admin path", u(None, "/admin/import") == f"{BASE}/admin/import")
check("no slug and no path: plain /login", u("", None) == f"{BASE}/login")
check("a path outside /admin is never put in next", "next=" not in u("essendon", "/pricing"), u("essendon", "/pricing"))
check("a hostile slug is encoded, not injected", "club=a%26b%3Dc" in u("a&b=c", "/admin"), u("a&b=c", "/admin"))

r = m.rewrite_plain_login_links
tpl = f'<p><a href="{BASE}/login" style="x">Log in</a></p>'
out = r(tpl, "essendon")
check("a stored template's plain /login link is pointed at the club",
      f'href="{BASE}/login?club=essendon"' in out, out)
check("a trailing slash is the same link", f'href="{BASE}/login?club=essendon"' in r(tpl.replace("/login", "/login/"), "essendon"))
check("idempotent", r(out, "essendon") == out)
check("no slug leaves the plain link (a prospect with no account)", r(tpl, None) == tpl and r(tpl, "") == tpl)
other = f'<a href="{BASE}/trial">Start</a><a href="{BASE}/login?invite=abc">x</a><a href="https://other.test/login">y</a>'
check("only the plain sign-in link changes", r(other, "essendon") == other, r(other, "essendon"))
check("single-quoted href is handled too", "club=essendon" in r(f"<a href='{BASE}/login'>x</a>", "essendon"))

print(f"\n{'CONTROL (expected to fail)' if CONTROL else 'RESULT'}: {fails} failing")
sys.exit(1 if fails else 0)
