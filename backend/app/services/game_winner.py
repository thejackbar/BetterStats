"""A decisive result with no winner named on the row.

`games.result` is WIN / LOSS from the point of view of whichever club's sync wrote it, so a fixture
between two synced clubs reads backwards to the other club. `games.winning_team` is the winning
side's NAME and is neutral: every page works out WIN or LOSS for its own club from it. A row that
holds a WIN or LOSS and no winner leaves every reader with only the one club's verdict and no way
to tell whose. Reported off Shoalwater Bay's Ladies B Grade Grand Final (2025/26): Secret Harbour's
sync stored LOSS and no winner, Shoalwater is recorded as the home side, and both the Games list
and the scorecard showed Shoalwater's premiership as a loss.

The sync only fills a missing winner on a game it reads, and an incremental run reads only the
fixtures newer than its window, so such a row was never visited again. ``games_missing_winner``
lists the club's finished games in that state, whatever their age, so the run reads them again and
the existing backfill in ``sync`` (``existing_winner is None``) names the winner from the card.
"""
from __future__ import annotations

from sqlalchemy import text

# Most games one run reads again for this. The state is rare (31 games platform-wide when it was
# found) and each read is one scorecard request.
MAX_REREAD = 50


async def games_missing_winner(db, org_id, cap: int = MAX_REREAD) -> set:
    """Match ids of the club's COMPLETED games that hold a WIN or LOSS and no winning team.

    Games the club played (a recorded side, or its own season), newest first, no age limit.
    A game CA has since marked something other than COMPLETED is left to the other re-read rules.
    """
    res = await db.execute(text("""
        SELECT g.id::text
          FROM games g
          LEFT JOIN grades gr ON gr.id = g.grade_id
          LEFT JOIN seasons s ON s.id = gr.season_id
         WHERE g.result IN ('WIN', 'LOSS')
           AND g.status = 'COMPLETED'
           AND nullif(btrim(g.winning_team), '') IS NULL
           AND (g.home_org_id = CAST(:org AS UUID) OR g.away_org_id = CAST(:org AS UUID)
                OR s.organisation_id = CAST(:org AS UUID))
         ORDER BY g.played_at DESC NULLS LAST
         LIMIT :cap
    """), {"org": str(org_id), "cap": cap})
    return {r[0] for r in res.all()}


# ── A result CA changed, or recorded, after the run that read the game ──────────────────────────
#
# Reported off Applecross's One Day Grade 6 Black (December 2026): CA's ladder had the 10th XI on
# four wins and the Mid Season Review on two. One game (v NBCCC OD6, 28 Nov) was stored from a card
# read mid-chase, with NBCCC named winner, and CA's final card says Applecross won by 3 wickets. Its
# status moved to COMPLETED from the match list, so `recent_unfinished_games` never asked again, and
# by the next weekend it was outside every incremental window. Another (31 Oct, won by forfeit) was
# never stored at all. Both are visible for free in the match list an incremental run already reads
# for every grade: each team carries `isWinner` and `isHome`. So a finished match outside the window
# is read again when the list names a winner and we hold no row for it, or hold the other side as
# winner. The re-read puts the winner, the result and the totals right (`sync`) and refreshes the
# club's figures from the final card (`card_figures_refresh`).

# How far back the list is compared with what we hold. A season is about six months.
RESULT_DRIFT_DAYS = 200
# Most games one run reads again for this. Each read is one scorecard request; a match CA lists that
# the sync cannot store (a 204) would otherwise be asked for on every run.
MAX_RESULT_DRIFT = 30


def _side_of_flags(teams, winner_key: str, home_key: str) -> "str | None":
    won = [t for t in (teams or []) if t.get(winner_key)]
    if len(won) != 1 or won[0].get(home_key) is None:
        return None
    return "home" if won[0].get(home_key) else "away"


def list_winner_side(match: dict) -> "str | None":
    """'home' or 'away': the side CA's match list flags as winner of a COMPLETED match, else None."""
    if str(match.get("status") or "").upper() != "COMPLETED":
        return None
    return _side_of_flags(match.get("teams"), "isWinner", "isHome")


def card_winner_side(scorecard: dict) -> "str | None":
    """'home' or 'away': the winning side on a scorecard's match summary, else None."""
    summary = ((scorecard or {}).get("matchSummary") or {}).get("teams") or []
    side = _side_of_flags(summary, "isWinner", "isHome")
    if side:
        return side
    won = [t for t in summary if str(t.get("resultType") or "").upper().startswith("WON")]
    if len(won) == 1 and won[0].get("isHome") is not None:
        return "home" if won[0].get("isHome") else "away"
    return None


def held_winner_side(winning_team, home_team, away_team) -> "str | None":
    """The side a stored winner names, by the row's own team names; None when it names neither."""
    w = (winning_team or "").strip().lower()
    if not w:
        return None
    if w == (home_team or "").strip().lower():
        return "home"
    if w == (away_team or "").strip().lower():
        return "away"
    return None


async def held_results(db, org_id, days: int = RESULT_DRIFT_DAYS) -> dict:
    """``{match id: (winning_team, home_team, away_team)}`` for the club's games of the last ``days``."""
    res = await db.execute(text("""
        SELECT g.id::text, g.winning_team, g.home_team, g.away_team
          FROM games g
          LEFT JOIN grades gr ON gr.id = g.grade_id
          LEFT JOIN seasons s ON s.id = gr.season_id
         WHERE g.played_at >= CURRENT_DATE - CAST(:days AS INTEGER)
           AND (g.home_org_id = CAST(:org AS UUID) OR g.away_org_id = CAST(:org AS UUID)
                OR s.organisation_id = CAST(:org AS UUID))
    """), {"org": str(org_id), "days": days})
    return {r[0].lower(): (r[1], r[2], r[3]) for r in res.all()}


def result_drift(match: dict, held: dict, day: str, cutoff: str) -> "str | None":
    """Why a finished match outside the run's window should be read again, or None.

    'not_held' when the list names a winner and we hold no row; 'winner' when we hold the other side
    as winner. A stored winner that names neither side, or none at all, is left to the other rules
    (``games_missing_winner``), and so is any match the list does not call COMPLETED with one winner.
    """
    if not day or day < cutoff:
        return None
    side = list_winner_side(match)
    if side is None:
        return None
    row = held.get(str(match.get("id") or "").lower())
    if row is None:
        return "not_held"
    have = held_winner_side(*row)
    if have is not None and have != side:
        return "winner"
    return None
