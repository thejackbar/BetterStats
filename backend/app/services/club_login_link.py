"""The ONE builder for an emailed link that takes a club's admin into the app.

A bare ``{base}/admin`` or ``{base}/login`` carries no club. Signed out it lands on the generic
BetterCricket sign-in; signed in as BetterCricket staff it opens the home organisation that is
itself called "BetterCricket". So every email to a club's own people links through
``/login?club=<slug>[&next=/admin/...]``: the login page (``Login.jsx``) names the club, carries
straight on when the reader is already signed in at it, and honours ``next`` (an ``/admin`` path
only, validated again on the client).

Used by the notification digest, the trial lifecycle nudges and the sales emails. A new email that
links a club admin into the app should call this, not build the URL by hand.
"""
from __future__ import annotations

import re
from typing import Optional
from urllib.parse import urlencode

from app.config.settings import settings


def _base(base: Optional[str]) -> str:
    return (base or settings.public_base_url).rstrip("/")


def club_login_url(slug: Optional[str], next_path: Optional[str] = None, *,
                   base: Optional[str] = None) -> str:
    """``/login?club=<slug>`` (plus ``next`` when it is a deeper ``/admin`` path).

    No slug, nothing to name: the old plain link, ``/admin...`` for an admin path and
    ``/login`` for no path at all. A ``next_path`` that is not under ``/admin`` is dropped
    rather than emitted, because the login page would refuse it anyway."""
    root = _base(base)
    slug = (slug or "").strip()
    path = (next_path or "").strip()
    deep = path.startswith("/admin") and path.rstrip("/") != "/admin"
    if not slug:
        return f"{root}{path}" if path.startswith("/admin") else f"{root}/login"
    query = {"club": slug}
    if deep:
        query["next"] = path
    return f"{root}/login?{urlencode(query, safe='/')}"


# An exact link to the plain sign-in page, with or without a trailing slash. Nothing with a query
# already on it: a link someone hand-built with its own parameters is left as written.
def _plain_login_re(base: Optional[str]) -> "re.Pattern[str]":
    return re.compile(r'(href=["\'])' + re.escape(_base(base)) + r'/login/?(["\'])', re.I)


def rewrite_plain_login_links(html: str, slug: Optional[str], *, base: Optional[str] = None) -> str:
    """Point every plain ``{base}/login`` link in ``html`` at this club's own login.

    For the sales email templates, which are rows a super admin edits in Comms, Templates (the
    stored copy still says ``{base}/login``) and which a rep edits again before sending. Doing it
    on the rendered HTML fixes every stored copy without rewriting anyone's edits. Idempotent, and
    a no-op with no slug (a prospect with no account has no club to name)."""
    if not (slug or "").strip() or not html:
        return html
    target = club_login_url(slug, base=base)
    return _plain_login_re(base).sub(lambda m: f"{m.group(1)}{target}{m.group(2)}", html)
