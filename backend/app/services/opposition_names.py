"""How an opponent is read once a club has merged opposition names (`opposition_merges`).

An opponent key is the club's organisation id (as text) when we have one, else the club name.
`opp_key_sql` maps a raw key through the club's live merge to the key it now reads as, and
`opp_name_sql` gives the name to show. A key with no merge reads as itself. Every reader that
groups or filters by opponent must use these, or a merged club splits in two again.

Both take the raw key as SQL and the club as SQL (a bound `CAST(:org AS UUID)` or a column).
"""

IQ_RAW_KEY = "COALESCE(g.opp_org_id, g.opp_club_name)"


def _merge(col: str, raw_key: str, org: str) -> str:
    return (f"(SELECT om.{col} FROM opposition_merges om WHERE om.org_id = {org}"
            f" AND om.alias_key = ({raw_key}) AND om.undone_at IS NULL LIMIT 1)")


def opp_key_sql(raw_key: str = IQ_RAW_KEY, org: str = "CAST(:org_id AS UUID)") -> str:
    return f"COALESCE({_merge('canonical_key', raw_key, org)}, {raw_key})"


def opp_name_sql(raw_key: str = IQ_RAW_KEY, raw_name: str = "g.opp_club_name",
                 org: str = "CAST(:org_id AS UUID)") -> str:
    return f"COALESCE({_merge('canonical_name', raw_key, org)}, {raw_name})"


def profile_key_sql(org: str = "CAST(:org AS UUID)") -> str:
    """The opponent key the player profile uses (aggregations.get_player_by_opposition), less its
    last fallback on the player's own team sheet: the other side's org when the game records which
    side is ours, else the stamped opponent org, else the stamped club name."""
    return f"""COALESCE(
        CASE WHEN g.home_org_id = {org} THEN COALESCE(g.away_org_id::text, g.away_club)
             WHEN g.away_org_id = {org} THEN COALESCE(g.home_org_id::text, g.home_club) END,
        g.opp_org_id, g.opp_club_name)"""


def profile_name_sql(org: str = "CAST(:org AS UUID)") -> str:
    return f"""COALESCE(
        CASE WHEN g.home_org_id = {org} THEN g.away_club
             WHEN g.away_org_id = {org} THEN g.home_club END,
        g.opp_club_name)"""


def merge_group_match_sql(param: str, org: str = "CAST(:org_id AS UUID)") -> str:
    """True when the game's opponent sits in a live merge group any of whose names, or the name
    the group shows as, matches `param` (a bound LIKE pattern, with its colon). So a StatLab
    opposition filter typed as the kept name, or as any name merged into it, takes in every game
    of the group. False for an opponent with no merge: the caller's own name match covers those."""
    key = profile_key_sql(org)
    return f"""EXISTS (
        SELECT 1 FROM opposition_merges om
        WHERE om.org_id = {org} AND om.undone_at IS NULL AND om.alias_key = ({key})
          AND (LOWER(om.canonical_name) LIKE LOWER({param})
               OR EXISTS (SELECT 1 FROM opposition_merges om2
                          WHERE om2.org_id = om.org_id AND om2.undone_at IS NULL
                            AND om2.canonical_key = om.canonical_key
                            AND LOWER(om2.alias_name) LIKE LOWER({param}))))"""
