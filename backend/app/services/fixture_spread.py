"""Which clubs play often enough mid-week to need more than the weekend syncs.

The scheduled sync runs early Sunday and early Monday, Perth time, which suits a club that plays Saturday and
Sunday: every result is in, and its public pages rebuilt, within a day or two. A game on Monday to Thursday waits
until the next Sunday. This reads the days a club has actually played on and flags the ones for which that is a
habit and not a one-off (a public holiday, a rearranged game).

Derived on read, never stored: the answer moves with every sync. FRIDAY IS NOT MID-WEEK here, because Friday night
cricket (juniors mostly) is picked up by Sunday's run.

A game counts for a club by the fixture's own sides or by the season it sits in (services/club_grades), so a match
two synced clubs played counts for both. Hand-entered games are left out: no sync will ever bring one.
"""
from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

WINDOW_DAYS = 42            # six weeks: long enough to show a habit, short enough to follow the season
MIN_MIDWEEK_GAMES = 4       # Monday to Thursday games in the window
MIN_MIDWEEK_WEEKS = 3       # spread over at least this many different weeks


async def by_club(db: AsyncSession, org_ids) -> dict:
    """`{org id (str): {midweek, midweek_weeks, friday, weekend, window_days, needs_midweek_sync}}` for the clubs
    that played in the window. A club with no game in it is absent: nothing can be said about its week."""
    ids = [str(i) for i in org_ids]
    if not ids:
        return {}
    rows = (await db.execute(text("""
        WITH recent AS (
            SELECT g.id, g.played_at, g.home_org_id, g.away_org_id, s.organisation_id AS season_org,
                   EXTRACT(ISODOW FROM g.played_at)::int AS dow
              FROM games g
              LEFT JOIN grades gr ON gr.id = g.grade_id
              LEFT JOIN seasons s ON s.id = gr.season_id
             WHERE g.played_at > CURRENT_DATE - CAST(:days AS integer) AND g.played_at <= CURRENT_DATE
               AND COALESCE(g.status, '') NOT IN ('ABANDONED', 'CANCELLED')
        ), ours AS (
            SELECT DISTINCT o.org, r.id, r.played_at, r.dow
              FROM recent r
             CROSS JOIN LATERAL (VALUES (r.home_org_id), (r.away_org_id), (r.season_org)) AS o(org)
             WHERE o.org = ANY(CAST(:ids AS uuid[]))
        )
        SELECT org::text AS org,
               COUNT(*) FILTER (WHERE dow <= 4) AS midweek,
               COUNT(DISTINCT date_trunc('week', played_at)) FILTER (WHERE dow <= 4) AS midweek_weeks,
               COUNT(*) FILTER (WHERE dow = 5) AS friday,
               COUNT(*) FILTER (WHERE dow >= 6) AS weekend
          FROM ours GROUP BY org
    """), {"ids": ids, "days": WINDOW_DAYS})).mappings().all()
    return {r["org"]: {
        "midweek": r["midweek"], "midweek_weeks": r["midweek_weeks"], "friday": r["friday"], "weekend": r["weekend"],
        "window_days": WINDOW_DAYS,
        "needs_midweek_sync": r["midweek"] >= MIN_MIDWEEK_GAMES and r["midweek_weeks"] >= MIN_MIDWEEK_WEEKS,
    } for r in rows}


async def midweek_clubs(db: AsyncSession, org_ids) -> set:
    """The ids (str) of the clubs flagged for a mid-week sync."""
    return {org for org, s in (await by_club(db, org_ids)).items() if s["needs_midweek_sync"]}
