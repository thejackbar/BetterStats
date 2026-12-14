"""Draw (or redraw) the picture of a club's live home page, the one trial email 01 embeds as
``{{club_page_image_url}}``.

    python -m app.scripts.build_club_page_image --club SLUG [--club SLUG ...] [--apply]
    python -m app.scripts.build_club_page_image --club all [--limit N] [--apply]

``--club`` takes a club's web address (the slug, as in betterat.cricket/<slug>) as many times
as you like, or ``all`` for every club with a public page. Dry run by default: lists the clubs
it would draw and the ones it would skip, each with the reason, and opens no browser. ``--apply``
draws each one in turn with headless Chromium, pausing ``--pause`` seconds between clubs.

A picture is always redrawn when asked for here (the scheduled job only draws a missing or old
one). A club whose page has no games or players yet is reported as ``waiting`` and left alone:
the page is not drawn empty. Nothing but the picture file is written, so there is nothing to
undo; the previous picture is replaced only when the new one is a good PNG.

``--base URL`` draws from another address than the usual one (for a staging site). Exit code 1
when any club failed outright, 0 otherwise (a club still waiting for data is not a failure).
"""
from __future__ import annotations

import argparse
import asyncio
import sys

from app.services import club_page_images as cpi


def _say(message: str) -> None:
    print(message, flush=True)


async def run(session_maker, *, clubs, limit=0, apply=False, base=None, pause=cpi.PAUSE_SECONDS,
              renderer_factory=None, out=_say) -> dict:
    everyone = any(c.lower() == "all" for c in clubs)
    slugs = [] if everyone else [c for c in clubs if c.strip()]
    async with session_maker() as s:
        targets, skipped = await cpi.resolve_clubs(s, slugs=slugs, everyone=everyone)
    if limit:
        targets = targets[:limit]
    summary = {"targets": len(targets), "skipped": len(skipped), "drawn": 0, "waiting": 0, "failed": 0}
    for sk in skipped:
        out(f"  skip  {sk['name'] or sk['ref']}: {sk['why']}")
    if not apply:
        out(f"{len(targets)} club(s) would be drawn. Dry run: nothing drawn. Add --apply to draw them.")
        for t in targets[:25]:
            out(f"  {t['slug']}  ({t['name']})")
        if len(targets) > 25:
            out(f"  ... and {len(targets) - 25} more")
        return summary
    if not targets:
        out("Nothing to draw.")
        return summary

    async def show(r: dict) -> None:
        summary[r["status"]] += 1
        extra = f"  {r['bytes']} bytes" if r["status"] == "drawn" else f"  {r.get('detail', '')}"
        out(f"  {r['status']:7} {r['slug']}{extra}")

    async with (renderer_factory or cpi.HomeRenderer)() as renderer:
        await cpi.draw_clubs(renderer, targets, base=base, pause=pause, on_result=show)
    out(f"Done: {summary['drawn']} drawn, {summary['waiting']} waiting for data, {summary['failed']} failed.")
    return summary


async def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--club", action="append", required=True, metavar="SLUG|all",
                    help="a club's slug (repeat for several), or 'all' for every public club")
    ap.add_argument("--limit", type=int, default=0, help="draw at most this many (0 = no limit)")
    ap.add_argument("--base", default=None, metavar="URL")
    ap.add_argument("--pause", type=float, default=cpi.PAUSE_SECONDS, metavar="SECONDS")
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args(argv)
    from app.models.db import async_session_maker
    res = await run(async_session_maker, clubs=a.club, limit=a.limit, apply=a.apply, base=a.base,
                    pause=max(0.0, a.pause))
    return 1 if res["failed"] else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
