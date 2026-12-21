"""What Cricket Australia's match status means to us (migration 266).

`games.status` holds CA's own string for a fixture, verbatim. There is exactly
one question this codebase asks of it: **was this fixture actually played**.

That question could not be answered before the column existed. `games.result`
is NULL for a washout, and equally NULL for a fixture still to be played, one
in progress, and one whose result we could not classify — so no read-side rule
built on a null result can tell a rained-off Saturday from next Saturday.

Keeping the vocabulary here rather than inlining the two strings means the
sync, the season-stats view, the read paths and the backfill script cannot
drift into disagreeing about what counts as a game.
"""

# A fixture that appears on the card and never happened. Both come straight
# from CA (`status` on /scores/grades/{id}/matches and /scores/matches/{id}).
#
# NO RESULT (statusId 5) is deliberately NOT here. A no-result match is one
# that started and could not be finished, which is a game the players turned
# up to and the club counts. Only a fixture called off outright is excluded.
NOT_PLAYED_STATUSES = ("ABANDONED", "CANCELLED")

# Ready to interpolate into a WHERE clause. Bound values would be tidier, but
# this fragment goes into the view definition in migration 266 as well as into
# ordinary queries, and a view cannot carry bind parameters.
NOT_PLAYED_SQL_LIST = ", ".join(f"'{s}'" for s in NOT_PLAYED_STATUSES)


def is_not_played(status: str | None) -> bool:
    """True when CA says this fixture was called off rather than played."""
    return (status or "").strip().upper() in NOT_PLAYED_STATUSES


def card_called_off(card: dict | None) -> bool | None:
    """Did CA call this fixture off while still marking it COMPLETED? (`games.ca_called_off`)

    Leederville CC, 14 Nov 2020: six games with `status` COMPLETED and `resultText` "Match drawn"
    whose two teams both carry `matchSummary.teams[].resultType` ABANDONED. CA does not count a
    named-only player in them, and nothing else on the row says so: `status` reads COMPLETED,
    `result` is NULL (sync maps ABANDONED to no result) and the opposition scored 19 to 22 overs,
    so `looks_unplayed_sql` does not fire either. A genuine draw carries DREW (Applecross 8a5f61d3),
    which CA does count.

    True when every team on the summary carries ABANDONED, False when the card has been read and
    does not, None when it cannot be judged (no card, no summary, or CA has not called the game
    COMPLETED: a card read mid-game says nothing yet, and NULL is what the backfill re-reads).
    A fixture whose `status` is already ABANDONED is called off by `NOT_PLAYED_STATUSES`, so it
    is left None here rather than stamped twice.
    """
    if not card or (card.get("status") or "").strip().upper() != "COMPLETED":
        return None
    teams = (card.get("matchSummary") or {}).get("teams") or []
    if not teams:
        return None
    return all((t.get("resultType") or "").strip().upper() == "ABANDONED" for t in teams)


def abandoned_without_play_sql(status_expr: str, game_id_expr: str) -> str:
    """SQL predicate, never NULL: CA's own STATUS says this fixture did not happen.

    CANCELLED always. ABANDONED only when no cricket was played in it: a game
    abandoned after the first ball (rain after a few overs, a pitch or an
    injury) is a match the club turned up to, so a player named in it keeps it
    whether or not they got a bat, a bowl or a catch. "Play started" is a
    scored innings, a real batting line, or a bowling spell on the game.
    Applecross, 19 Oct 2025: Applecross A were 0 for 17 when the game was
    abandoned and CA counts a player named in it; a washout with no score does not.

    `ca_called_off` (COMPLETED but both teams ABANDONED) is a separate signal and
    is deliberately NOT softened here: CA leaves named-only players out of those
    even after overs were bowled (Leederville, 14 Nov 2020).

    A CASE so the correlated probes only run for an ABANDONED row. `status_expr` and
    `game_id_expr` are SQL for the row's status and its `games.id`, because the views
    that use this alias them differently (`ag.status` with `ag.game_id`).
    """
    runs = ("COALESCE(NULLIF(left(regexp_replace(_it.v->>'runs_scored', "
            "'[^0-9]', '', 'g'), 9), ''), '0')::int")
    wkts = ("COALESCE(NULLIF(left(regexp_replace(_it.v->>'wickets', "
            "'[^0-9]', '', 'g'), 9), ''), '0')::int")
    return f"""(CASE
                WHEN COALESCE({status_expr}, '') = 'CANCELLED' THEN TRUE
                WHEN COALESCE({status_expr}, '') = 'ABANDONED' THEN NOT (
                    EXISTS (SELECT 1 FROM games _pg, jsonb_array_elements(
                                CASE WHEN jsonb_typeof(_pg.innings_totals) = 'array'
                                     THEN _pg.innings_totals ELSE '[]'::jsonb END) AS _it(v)
                            WHERE _pg.id = {game_id_expr} AND jsonb_typeof(_it.v) = 'object'
                              AND ({runs} > 0 OR {wkts} > 0))
                    OR EXISTS (SELECT 1 FROM batting_innings _pb WHERE _pb.game_id = {game_id_expr}
                               AND NOT COALESCE(_pb.did_not_bat, FALSE))
                    OR EXISTS (SELECT 1 FROM bowling_spells _pw WHERE _pw.game_id = {game_id_expr})
                )
                ELSE FALSE
            END)"""


def called_off_sql(g: str) -> str:
    """SQL predicate, never NULL: CA called this fixture off, by `status` or by `ca_called_off`.

    `g` is the alias of a `games` row OR of `v_effective_games` / a copy of it: all expose `id` and
    `status`. `ca_called_off` is read from the `games` table by id rather than from `g`, so the view's
    column list stays as it was and a copy made before the column existed still works.
    This is the CA-says-so half of `not_played_game_sql`, without the empty-scorecard inference.
    """
    return (f"({abandoned_without_play_sql(f'{g}.status', f'{g}.id')} OR EXISTS ("
            f"SELECT 1 FROM games _cog WHERE _cog.id = {g}.id AND _cog.ca_called_off IS TRUE))")


def _scored_innings_sql(g: str) -> str:
    """SQL count of innings in `g.innings_totals` where anything was scored.

    `innings_totals` is a JSONB list written once from CA's own `innings[]`
    (`sync._extract_innings_totals`) and is NULL for a game CA sent no innings
    for. A placeholder innings that never started reads 0 runs, 0 wickets and
    does not count. The digits are stripped before the cast so an odd value in
    a stored payload can never raise inside a read query.
    """
    runs = ("COALESCE(NULLIF(left(regexp_replace(_it.v->>'runs_scored', "
            "'[^0-9]', '', 'g'), 9), ''), '0')::int")
    wkts = ("COALESCE(NULLIF(left(regexp_replace(_it.v->>'wickets', "
            "'[^0-9]', '', 'g'), 9), ''), '0')::int")
    return f"""(
                    SELECT COUNT(*) FROM jsonb_array_elements(
                        CASE WHEN jsonb_typeof({g}.innings_totals) = 'array'
                             THEN {g}.innings_totals ELSE '[]'::jsonb END) AS _it(v)
                    WHERE jsonb_typeof(_it.v) = 'object'
                      AND ({runs} > 0 OR {wkts} > 0)
                )"""


# Statuses `looks_unplayed_sql` may read as "no cricket was played", given an empty
# scorecard. NULL (a row from before the column) is handled beside these.
#
# UPCOMING is here because sync stores a `games` row, and a `game_appearances` row
# for every named player, for a fixture that has not been played: CA hands back the
# selected side as soon as a club publishes it, and the match loop has no status
# gate. Without this, naming next round's XI mid-week added a match to every player
# in it (Leederville, Oct 2026: two extra games for most of the club, nobody having
# touched anything). LIVE is deliberately NOT here: a game in progress is not ours
# to call.
INFERABLE_STATUSES = ("COMPLETED", "UPCOMING")
INFERABLE_STATUS_SQL = ", ".join(f"'{s}'" for s in INFERABLE_STATUSES)


def looks_unplayed_sql(g: str) -> str:
    """SQL predicate: a game CA calls COMPLETED or UPCOMING that has nothing in its scorecard.

    CA's `status` is the first word on whether a fixture went ahead, but it is
    not the last. A completed fixture can carry a result with no cricket behind
    it: a forfeit or a walkover entered as a result, or a scorecard never filled
    in. Cricket Australia's own season totals leave these out of a player's
    matches, so counting the named side here put a club's figure above PlayHQ's
    (Jonathon Seen, 202 against 197: the gap was games like this).

    The test is deliberately only "nothing was recorded". A synced game CA does
    not call live or called off is treated as not played when no innings scored
    a run or lost a wicket AND nobody has a real batting line AND nobody has a
    bowling spell. A game that STARTED and was then stopped (rain after a few
    overs, a result of any kind) has an innings or a spell behind it, so it still
    counts, exactly as an abandoned game with play does. Whether the recorded
    result "matches" the play is NOT judged: a drawn game with 4.4 overs bowled
    is a game Cricket Australia counts, and an earlier draft that dropped it
    over-reached.

    `g` is the alias of a `games` row exposing `id`, `status` and
    `innings_totals`. A hand-typed game is never a `games` row, so it is never
    inferred away: it has no upstream to re-pull from.

    An UPCOMING fixture has no scorecard by definition, so it reads as unplayed until
    one arrives; a game whose status is stale (still UPCOMING after it was played) has
    rows and an innings behind it and counts as soon as they are stored.

    This only ever decides whether a NAMED player with no real line of their own
    counts the match. A player who batted, bowled or fielded in the game keeps
    it, exactly as for an abandoned one (see `appearance_counts_as_match`).
    """
    real_bat = (f"EXISTS (SELECT 1 FROM batting_innings _rb WHERE _rb.game_id = {g}.id "
                f"AND NOT COALESCE(_rb.did_not_bat, FALSE))")
    bowl = f"EXISTS (SELECT 1 FROM bowling_spells _rw WHERE _rw.game_id = {g}.id)"
    # Same four conditions, tried cheapest first. A game with a batting line or a spell (nearly every
    # game) leaves at the first index probe; the JSONB walk and its regexps run only for a card with
    # no line at all. A plain AND leaves the order to the planner, which put the JSONB walk first and
    # made the rollup in `v_effective_player_season_stats` parse every re-sourced game's innings on
    # every read. All four are never NULL, so the CASE and the AND agree on every row.
    return f"""(
                CASE WHEN NOT ({g}.status IS NULL OR {g}.status IN ({INFERABLE_STATUS_SQL})) THEN FALSE
                     WHEN {real_bat} THEN FALSE
                     WHEN {bowl} THEN FALSE
                     ELSE {_scored_innings_sql(g)} = 0
                END
            )"""


def not_played_game_sql(g: str) -> str:
    """SQL predicate, never NULL: this game was not played.

    CA says so (`NOT_PLAYED_STATUSES`, or a COMPLETED game whose teams both read ABANDONED:
    `card_called_off`) or the scorecard is empty (`looks_unplayed_sql`).
    `g` is the alias of a `games` row. COALESCE so `NOT` over it can never turn a
    NULL status into a row that silently drops out of a WHERE.
    """
    return (f"COALESCE(({abandoned_without_play_sql(f'{g}.status', f'{g}.id')} "
            f"OR {g}.ca_called_off IS TRUE "
            f"OR {looks_unplayed_sql(g)}), FALSE)")


def appearance_counts_as_match(ga: str = "ga", *, for_stats: bool = True) -> str:
    """SQL predicate: does this `game_appearances` row count as a match played?

    Being named in a side is what makes a match a match, EXCEPT for a fixture
    that was called off — a club names a team for a game that is then washed
    out, and a Saturday nobody played is not a match. A game abandoned after
    play started IS one, so the rule is "called off AND this player recorded
    nothing at all in it", never "called off".

    "Called off" is CA's status OR a scorecard that shows no cricket was played
    (`not_played_game_sql`): CA marks some games COMPLETED with a result and an
    empty scorecard, and its own season totals leave those out of a match count.

    Exists because the same test is needed in five separate queries, and the
    migration 266 view expresses it a sixth time in its own SQL. Five hand-typed
    copies of a five-line predicate is how one of them ends up subtly different
    and one screen quietly disagrees with the rest.

    A RESERVE (`game_appearances.is_reserve`, services/reserve_players.py: a 12th man or
    substitute fielder, named on the sheet and nowhere on the card) does not count either, and
    like the called-off game it keeps the match if the player has a row of their own. NULL
    (not judged) reads as played. This one predicate is also how fees decide who is charged
    a match day, so a reserve who did not play is not charged.

    `ga` is the alias of the `game_appearances` row being tested; it must expose
    `game_id`, `player_id` and `is_reserve`. The three EXISTS branches are redundant
    inside a UNION that already has batting/bowling/fielding branches of its own
    (a game with a recorded contribution arrives there anyway) and load-bearing
    where this is the only source of the count, as in StatLab's `appear` CTE.
    They are kept in both cases so there is one predicate rather than two.

    A MATCH THE PLAYER'S CLUB LEFT OUT OF ITS STATS (`game_stat_exclusions`, migration 401: a
    friendly, a pre-season cup) is not a match played for any figure. ``for_stats=False`` keeps it,
    for the one reader that is not a figure: fees, where a player who turned out for a friendly
    still played a match day. The effective views behind the three EXISTS branches already leave
    the match's rows out, so only the team-sheet branch needed the extra test.
    """
    from app.services.stat_exclusion_ddl import kept_sql
    kept = f"\n            AND {kept_sql(f'{ga}.game_id', f'{ga}.player_id')}" if for_stats else ""
    return f"""((
                (NOT EXISTS (
                    SELECT 1 FROM games _co
                    WHERE _co.id = {ga}.game_id
                      AND {not_played_game_sql("_co")}
                )
                AND NOT COALESCE({ga}.is_reserve, FALSE))
                OR EXISTS (
                    SELECT 1 FROM v_effective_batting_innings _cb
                    WHERE _cb.game_id = {ga}.game_id AND _cb.player_id = {ga}.player_id
                )
                OR EXISTS (
                    SELECT 1 FROM v_effective_bowling_spells _cw
                    WHERE _cw.game_id = {ga}.game_id AND _cw.player_id = {ga}.player_id
                )
                OR EXISTS (
                    SELECT 1 FROM v_effective_fielding_stats _cf
                    WHERE _cf.game_id = {ga}.game_id AND _cf.player_id = {ga}.player_id AND NOT _cf.sub_only
                )
            ){kept})"""
