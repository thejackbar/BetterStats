"""Bowling figures that cannot be true, decided in one place.

Reported from Ask BetterIQ: "the most maidens in a One Day game" came back as
9 maidens off 7 overs, 9 off 5, 8 off 8 overs for 42 runs, and 20 and 16 over
spells in One Day games capped at 8 overs. Each breaks a rule of the game, so
the figure is a data entry or import error, not a record. The stored row is the
club's and is never changed here (rule 1); readers label it and can leave it
out of a ranking, and say so.

A spell is flagged, in this order:

- ``maidens_over_overs``: more maidens than completed overs (7.3 overs holds 7).
- ``maidens_with_runs``: every ball of the spell sits in a maiden (whole overs,
  maidens equal to overs) yet runs are charged to the bowler. Wides and no-balls
  count against the bowler, so a maiden concedes none of them.
- ``over_limit``: more overs than a bowler may bowl in the game's format
  (``FORMAT_OVER_LIMITS``). This points at a wrong match type on the game as
  often as at wrong overs, so the label says both.

Overs are in the usual notation (7.3 = 7 overs and 3 balls). A spell with no
overs or no maidens recorded is never flagged: there is nothing to check.
"""
from __future__ import annotations

from app.services.grade_labels import format_sql_case

# Most overs one bowler may bowl, by match format. T20 is 4 everywhere. One Day
# is the club's stated limit (8 overs a bowler); a competition that allows more
# would need this to come from the grade instead. Two-day cricket has no limit.
FORMAT_OVER_LIMITS: dict[str, int] = {"t20": 4, "one_day": 8}

FORMAT_WORDS = {"t20": "T20", "one_day": "One Day", "two_day": "Two Day"}

REASONS = {
    "maidens_over_overs": "more maidens than completed overs",
    "maidens_with_runs": "every over a maiden but runs were conceded",
    "over_limit": "more overs than a bowler may bowl in this match type (the overs or the game's match type are wrong)",
}


def spell_check_sql(*, overs: str, maidens: str, runs: str, fmt: str) -> str:
    """A SQL CASE yielding the reason key, or NULL for a spell that adds up.

    ``fmt`` is an SQL expression giving the game's format key (see
    ``format_sql_case``)."""
    limits = " ".join(
        f"WHEN {overs} IS NOT NULL AND ({fmt}) = '{k}' AND {overs} > {v} THEN 'over_limit'"
        for k, v in FORMAT_OVER_LIMITS.items()
    )
    return (
        "CASE"
        f" WHEN {overs} IS NOT NULL AND {maidens} IS NOT NULL AND {maidens} > FLOOR({overs})"
        " THEN 'maidens_over_overs'"
        f" WHEN {overs} IS NOT NULL AND {maidens} IS NOT NULL AND {maidens} > 0"
        f" AND {overs} = FLOOR({overs}) AND {maidens} = FLOOR({overs})"
        f" AND COALESCE({runs}, 0) > 0 THEN 'maidens_with_runs'"
        f" {limits}"
        " ELSE NULL END"
    )


def spell_check_for_game_sql(*, game_alias: str, spell_alias: str = "bs") -> str:
    """`spell_check_sql` for a spell joined to a row carrying ``match_format``."""
    return spell_check_sql(
        overs=f"{spell_alias}.overs", maidens=f"{spell_alias}.maidens",
        runs=f"{spell_alias}.runs", fmt=format_sql_case(game_alias),
    )


def spell_check(overs, maidens, runs, fmt: str | None) -> str | None:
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
    limit = FORMAT_OVER_LIMITS.get(fmt or "")
    if limit is not None and o > limit:
        return "over_limit"
    return None


def describe(reason: str | None, *, overs=None, maidens=None, runs=None, fmt: str | None = None) -> str | None:
    """Plain words for one flagged spell, e.g. '9 maidens off 7 overs: more maidens
    than completed overs'."""
    if not reason:
        return None
    o = (f"{float(overs):g}" if overs is not None else "?")
    if reason == "over_limit":
        limit = FORMAT_OVER_LIMITS.get(fmt or "")
        where = FORMAT_WORDS.get(fmt or "", "this match type")
        return (f"{o} overs in a {where} game, where a bowler may bowl {limit}: "
                "the overs or the game's match type are wrong")
    return f"{maidens} maidens off {o} overs for {runs} runs: {REASONS[reason]}"
