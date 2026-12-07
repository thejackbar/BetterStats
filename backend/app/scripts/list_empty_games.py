"""List the games a club holds with nothing recorded, so "why did my matches drop?" has an answer.

A synced game with no status (or UPCOMING, or COMPLETED) and an empty scorecard (no innings scored, no real
batting line, no bowling spell) is not a match played. Since v9.167.4 it stays out of a player's season total
in a season the club loaded itself, as it already did in every other figure (`game_status.looks_unplayed_sql`).
A player named in one of these games lost a match from that season. This prints each game, how many of the
club's players are named in it, and whether it sat in a season the club loaded itself (where the total used to
count it). Past fixtures only, and only games that show on the site: a game the club's own card replaces is not listed.

Read only. Usage, from the server:

  cd /srv/docker && export COMPOSE_PROJECT_NAME=bltbox_docker_app
  docker compose exec -T betterstats-backend python -m app.scripts.list_empty_games <org-id-or-slug> [--report PATH]

`--report PATH` also writes the list as a CSV.
"""
from __future__ import annotations

import asyncio
import csv
import sys
import uuid
from collections import Counter

from sqlalchemy import text

from app.models.db import async_session_maker
from app.services.club_grades import club_game_sql
from app.services.game_status import looks_unplayed_sql

_SQL = f"""
    SELECT g.id::text AS game_id, g.played_at::text AS played_at,
           COALESCE(gr.display_name_override, gr.name) AS grade, se.name AS season,
           g.home_team, g.away_team, g.status, g.result,
           (SELECT COUNT(*) FROM game_appearances ga
              JOIN players p ON p.id = ga.player_id AND p.organisation_id = CAST(:org AS UUID)
             WHERE ga.game_id = g.id AND ga.is_reserve IS NOT TRUE) AS named,
           EXISTS (SELECT 1 FROM seasons s2 JOIN v_club_sourced_seasons cs ON cs.season_id = s2.id
                    WHERE s2.organisation_id = CAST(:org AS UUID) AND s2.year = se.year) AS own_season
      FROM v_effective_games vg
      JOIN games g ON g.id = vg.id
      JOIN grades gr ON gr.id = g.grade_id
      JOIN seasons se ON se.id = gr.season_id
     WHERE {club_game_sql('vg', 'org')}
       AND {looks_unplayed_sql('g')}
       AND g.played_at < CURRENT_DATE
       AND EXISTS (SELECT 1 FROM game_appearances ga
                     JOIN players p ON p.id = ga.player_id AND p.organisation_id = CAST(:org AS UUID)
                    WHERE ga.game_id = g.id AND ga.is_reserve IS NOT TRUE)
     ORDER BY g.played_at DESC, g.id
"""


async def _resolve_org(db, ref: str) -> tuple[str, str]:
    try:
        row = (await db.execute(text("SELECT id::text, name FROM organisations WHERE id = CAST(:o AS UUID)"),
                                {"o": str(uuid.UUID(ref))})).first()
    except ValueError:
        row = (await db.execute(text("SELECT id::text, name FROM organisations WHERE slug = :s"), {"s": ref})).first()
    if not row:
        raise SystemExit(f"No club matching {ref!r}")
    return row[0], row[1]


async def find(db, org: str) -> list[dict]:
    """The club's past games with nothing recorded and at least one of its players named."""
    return [dict(r) for r in (await db.execute(text(_SQL), {"org": org})).mappings().all()]


async def run(target: str, report: str | None = None) -> int:
    async with async_session_maker() as db:
        org, name = await _resolve_org(db, target)
        rows = await find(db, org)
    print(f"{name}: {len(rows)} past game(s) with nothing recorded and a player of the club named")
    own = [r for r in rows if r["own_season"]]
    print(f"  {len(own)} sit in a season the club loaded itself (the season total used to count them)")
    by = Counter(r["season"] for r in own)
    for season, n in sorted(by.items()):
        print(f"    {season:<28} {n}")
    for r in rows:
        print(f"  {r['played_at']}  {str(r['grade']):<24} {r['home_team']} v {r['away_team']}"
              f"  status={r['status']!s:<10} named={r['named']}  {'own season' if r['own_season'] else ''}")
    if report:
        with open(report, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["Date", "Grade", "Season", "Home", "Away", "Status", "Our players named",
                        "In a season the club loaded itself"])
            for r in rows:
                w.writerow([r["played_at"], r["grade"], r["season"], r["home_team"], r["away_team"],
                            r["status"] or "", r["named"], "yes" if r["own_season"] else "no"])
        print(f"\nWrote {report}")
    return 0


if __name__ == "__main__":
    argv = sys.argv[1:]
    if not argv or argv[0].startswith("--"):
        raise SystemExit(__doc__)
    rep = argv[argv.index("--report") + 1] if "--report" in argv and argv.index("--report") + 1 < len(argv) else None
    sys.exit(asyncio.run(run(argv[0], rep)))
