"""Bowling figures that cannot be true, decided in one place.

Reported from Ask BetterIQ: "the most maidens in a One Day game" came back as
9 maidens off 7 overs, 9 off 5, 8 off 8 overs for 42 runs, and 20 and 16 over
spells in One Day games where a bowler may bowl 8. Each breaks a rule of the
game, so the figure is a data entry or import error, not a record. The stored
row is the club's and is never changed here (rule 1); readers label it and can
leave it out of a ranking, and say so.

A spell is flagged, in this order:

- ``maidens_over_overs``: more maidens than completed overs (7.3 overs holds 7).
- ``maidens_with_runs``: every ball of the spell sits in a maiden (whole overs,
  maidens equal to overs) yet runs are charged to the bowler. Wides and no-balls
  count against the bowler, so a maiden concedes none of them.
- ``over_limit``: more overs than one bowler may bowl in that grade's
  limited-overs games. This points at a wrong match type on the game as often
  as at wrong overs, so the label says both.

The over limit is never a constant. Competitions differ (a 40-over one-dayer
allows 8 overs a bowler, a 50-over one allows 10), and nothing stored says how
long a grade's innings are. So it is read off the games themselves
(`bowler_limits_sql`): in a limited-overs grade, every innings that ran its full
allotment ends on the same number of overs, so the most common innings length
among that grade's games of that format IS the allotment, and a bowler may bowl
a fifth of it, rounded up (the usual playing condition: 50 -> 10, 40 -> 8,
20 -> 4). One bad spell inflates one innings, never the most common length.
Where too few innings share a length to tell (`MIN_FULL_INNINGS`), there is no
limit and nothing is flagged for length: the data cannot answer, so say nothing.

Overs are in the usual notation (7.3 = 7 overs and 3 balls). A spell with no
overs or no maidens recorded is never flagged for maidens.
"""
from __future__ import annotations

import math

from app.services.grade_labels import format_sql_case

# Formats where a bowler's overs are capped. Two-day cricket has no cap.
LIMITED_FORMATS = ("one_day", "t20")

# How many innings must end on the same length before that length is taken as
# the grade's allotment. Three full-length innings is two or three games.
MIN_FULL_INNINGS = 3

# Innings shorter than this are never an allotment (rain-shortened, juniors'
# half games); they stay out of the count so they cannot win it.
MIN_INNINGS_OVERS = 10

FORMAT_WORDS = {"t20": "T20", "one_day": "One Day", "two_day": "Two Day"}

REASONS = {
    "maidens_over_overs": "more maidens than completed overs",
    "maidens_with_runs": "every over a maiden but runs were conceded",
    "over_limit": "more overs than a bowler may bowl in this grade's games (the overs or the game's match type are wrong)",
}


def bowler_limit_for(innings_overs) -> int | None:
    """A bowler's most overs for an innings of this many overs: a fifth, rounded up."""
    if innings_overs is None:
        return None
    return math.ceil(float(innings_overs) / 5)


def _balls_sql(overs: str) -> str:
    return f"(FLOOR({overs}) * 6 + ROUND(({overs} - FLOOR({overs})) * 10))"


def bowler_limits_sql(universe: str = "game_universe") -> str:
    """CTEs (leading comma-free, joinable) giving, per grade and limited format,
    the innings length the grade plays and the most overs a bowler may bowl:
    ``spell_innings_len``, ``spell_grade_lengths``, ``spell_bowler_limits``
    (grade_id, fmt, innings_overs, bowler_limit).

    Read over the games in ``universe`` (a CTE or table with game_id, grade_id
    and match_format), all bowlers of each innings, both sides."""
    fmt = format_sql_case("ug")
    return f"""
        spell_innings_len AS (
            SELECT ug.grade_id, ({fmt}) AS fmt, bsl.game_id, bsl.innings_number,
                   SUM({_balls_sql('bsl.overs')}) AS balls
            FROM (SELECT DISTINCT game_id, grade_id, match_format FROM {universe}) ug
            JOIN v_effective_bowling_spells bsl ON bsl.game_id = ug.game_id
            WHERE bsl.overs IS NOT NULL
              AND ({fmt}) IN ({", ".join(f"'{f}'" for f in LIMITED_FORMATS)})
            GROUP BY ug.grade_id, ({fmt}), bsl.game_id, bsl.innings_number
        ),
        spell_grade_lengths AS (
            SELECT grade_id, fmt, ROUND(balls / 6.0) AS innings_overs, COUNT(*) AS innings
            FROM spell_innings_len
            WHERE balls >= {MIN_INNINGS_OVERS * 6}
            GROUP BY grade_id, fmt, ROUND(balls / 6.0)
        ),
        spell_bowler_limits AS (
            SELECT DISTINCT ON (grade_id, fmt)
                   grade_id, fmt, innings_overs,
                   CEIL(innings_overs / 5.0)::int AS bowler_limit
            FROM spell_grade_lengths
            WHERE innings >= {MIN_FULL_INNINGS}
            ORDER BY grade_id, fmt, innings DESC, innings_overs DESC
        )"""


def spell_check_sql(*, overs: str, maidens: str, runs: str, limit: str) -> str:
    """A SQL CASE yielding the reason key, or NULL for a spell that adds up.
    ``limit`` is an SQL expression for the bowler's most overs (NULL: unknown)."""
    return (
        "CASE"
        f" WHEN {overs} IS NOT NULL AND {maidens} IS NOT NULL AND {maidens} > FLOOR({overs})"
        " THEN 'maidens_over_overs'"
        f" WHEN {overs} IS NOT NULL AND {maidens} IS NOT NULL AND {maidens} > 0"
        f" AND {overs} = FLOOR({overs}) AND {maidens} = FLOOR({overs})"
        f" AND COALESCE({runs}, 0) > 0 THEN 'maidens_with_runs'"
        f" WHEN {overs} IS NOT NULL AND {limit} IS NOT NULL AND {overs} > {limit}"
        " THEN 'over_limit'"
        " ELSE NULL END"
    )


def spell_check(overs, maidens, runs, limit) -> str | None:
    """The Python twin of `spell_check_sql`, for a spell already in hand.
    The verification suite asserts the two agree."""
    if overs is None:
        return None
    o = float(overs)
    whole = int(o)
    if maidens is not None:
        m = int(maidens)
        if m > whole:
            return "maidens_over_overs"
        if m > 0 and o == whole and m == whole and (runs or 0) > 0:
            return "maidens_with_runs"
    if limit is not None and o > float(limit):
        return "over_limit"
    return None


def describe(reason: str | None, *, overs=None, maidens=None, runs=None, fmt: str | None = None,
             limit=None, innings_overs=None) -> str | None:
    """Plain words for one flagged spell, e.g. '9 maidens off 7 overs for 17 runs:
    more maidens than completed overs'."""
    if not reason:
        return None
    o = (f"{float(overs):g}" if overs is not None else "?")
    if reason == "over_limit":
        where = FORMAT_WORDS.get(fmt or "", "limited-overs")
        length = f"{float(innings_overs):g}-over " if innings_overs is not None else ""
        return (f"{o} overs in a {length}{where} game, where a bowler may bowl {limit}: "
                "the overs or the game's match type are wrong")
    return f"{maidens} maidens off {o} overs for {runs} runs: {REASONS[reason]}"
