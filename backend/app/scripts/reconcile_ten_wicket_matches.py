"""Write the automatic 10 wickets in a match honours for a club, or every club, now.

Sync does this at the end of every run and a hand-entered game does it on save
(`services/match_honours.py`), so this is for a club that should not wait for its next sync.
Dry run by default: prints what would be added, linked and removed. `--apply` writes.
Only ever removes rows the reconcile wrote itself (`auto_created` and source `ten_wicket_match`).

    python -m app.scripts.reconcile_ten_wicket_matches <org-id|all> [--apply]
"""
from __future__ import annotations

import argparse
import asyncio
import uuid

from sqlalchemy import text

from app.models.db import async_session_maker
from app.services import match_honours


async def main(target: str, apply: bool) -> None:
    async with async_session_maker() as db:
        if target == "all":
            orgs = [r[0] for r in (await db.execute(text(
                "SELECT id FROM organisations WHERE is_active IS TRUE ORDER BY name"))).all()]
        else:
            orgs = [uuid.UUID(target)]
    for org in orgs:
        async with async_session_maker() as db:
            report = await match_honours.reconcile(db, org, apply=apply)
        if target != "all" or any(report.get(k) for k in ("create", "delete", "supersede", "link")):
            print(org, {k: v for k, v in report.items() if k != "preview"})
            for c in (report.get("preview") or {}).get("create", [])[:50]:
                print("   would add:", c["player_name"], c["detail"])
    print("applied" if apply else "dry run: nothing written (pass --apply)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("org", help="an organisation id, or all")
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    asyncio.run(main(a.org, a.apply))
