"""How a club reads a game's ground: the card's venue, folded through the club's venue merges.

Every read that groups or filters by venue goes through `venue_sql`, so StatLab, the picker, the
player profile and BetterIQ name a merged ground the same way. A spelling's key ignores case,
leading and trailing spaces and runs of spaces, the same in SQL (`venue_key_sql`) and Python
(`venue_key`), so "Ray Marshall  Park" and "ray marshall park" are one spelling before any merge.
"""
from __future__ import annotations

import re

_SPACES = re.compile(r"\s+")


def venue_key(name: str | None) -> str:
    return _SPACES.sub(" ", (name or "").strip()).lower()


def venue_key_sql(col: str) -> str:
    return f"LOWER(REGEXP_REPLACE(TRIM({col}), '\\s+', ' ', 'g'))"


def raw_venue_sql(col: str = "g.venue", org: str = "CAST(:org_id AS UUID)", game_id: str | None = None) -> str:
    """The ground before any merge: the one the club typed for that game (`game_venue_fills`) when
    `game_id` is given, else the card's own venue (trimmed), else NULL. A typed ground wins over the
    card (v9.170.12): the club types one to fill a blank or to correct a wrong card."""
    card = f"NULLIF(TRIM({col}), '')"
    if not game_id:
        return card
    return (f"COALESCE((SELECT gvf.venue FROM game_venue_fills gvf"
            f" WHERE gvf.org_id = {org} AND gvf.game_id = {game_id}"
            f" AND gvf.cleared_at IS NULL LIMIT 1), {card})")


def venue_sql(col: str = "g.venue", org: str = "CAST(:org_id AS UUID)", game_id: str | None = None) -> str:
    """The ground's name as this club reads it: the raw ground (`raw_venue_sql`) folded through the
    club's merges, NULL when neither the card nor the club names one. `org` is an SQL expression
    for the club's id; pass `game_id` (the game's id column) so a typed venue counts."""
    raw = raw_venue_sql(col, org, game_id)
    return (
        "COALESCE((SELECT va.canonical_name FROM venue_aliases va"
        f" WHERE va.org_id = {org} AND va.alias_key = {venue_key_sql(raw)}"
        f" AND va.undone_at IS NULL LIMIT 1), {raw})"
    )
