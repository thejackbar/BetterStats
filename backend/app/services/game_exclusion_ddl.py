"""The DDL behind a club marking a player as not having played a synced game (migration 391), in ONE place.

Alembic and ``main.py``'s lifespan both run ``STATEMENTS``, in order, so the two copies cannot
drift. The lifespan re-runs the list on every boot, so every statement is idempotent.

``game_exclusions``
    One row per (club, game, player): the club says this player was named in the side but did not
    play (12th man, 13th man, a late withdrawal). The game stays on the team list with that reason
    and comes off every games-played count, because the row sets ``game_appearances.is_reserve``
    and every count already reads that flag (``game_status.appearance_counts_as_match``, the
    season view's reserve rule, the by-grade grid's ``uncounted`` map).

    ``game_id`` has NO foreign key, as with ``fow_overrides``: a Full Rebuild deletes every synced
    game and stores it again under the same id, which would cascade a foreign key and take the
    club's decision with it. The flag is written again each time sync stores the game
    (``game_exclusions.reapply``) and by the last statement below on every boot.
    ``prior_is_reserve`` is the flag as it stood before the club's mark, so taking the mark off
    puts the app's own judgement back. ``swapped_adjustment_id`` is the season adjustment the club
    moved onto this game (a -1 typed before this existed), so undoing the mark restores it.

    ``source`` is NULL for a mark made on the match page or the Adjustments screen, ``premiers``
    for one written by giving the player 12th Man or 13th Man in the Premiers squad editor, so taking
    that role off takes the mark off and leaves a mark the club made by hand alone, and ``ca_matched``
    for one the app made where CA's per-grade total and the scorecard agree (services/ca_matched_extras).
    Taking a ``ca_matched`` mark off keeps that game as played (``game_check_dismissals``).

``organisations.count_sub_fielder_games``
    The club's choice for a player it marked as a substitute fielder (reason ``sub_fielder``). FALSE,
    the default, follows Play Cricket and CA's own totals: a sub's game is not one of the player's games.
    The catch is theirs either way (v9.174.14). TRUE counts the game, and the mark stays only as a label.
    Every reader asks ``in_force_sql`` whether a mark takes the game off, so the two cannot drift.

``game_sheet_checks``
    A side's team sheet with more than 11 names that the club has looked over (every such sheet named
    at least one extra, often a sub fielder in older seasons and finals). Kept so the list does not
    offer it again. ``team_name`` separates the two sides of a fixture between two of the club's teams.

``game_check_dismissals``
    A suggestion on the "Games to check" list the club looked at and kept as played. Kept so the
    list does not offer it again.
"""

SUB_FIELDER = "sub_fielder"

# Added to the organisations table here, and again in services/superseded_ddl (whose fielding view
# reads it) so either list can run first.
ORG_COLUMN = ("ALTER TABLE organisations ADD COLUMN IF NOT EXISTS "
              "count_sub_fielder_games BOOLEAN NOT NULL DEFAULT FALSE")


def in_force_sql(alias: str) -> str:
    """TRUE when the mark `alias` (a game_exclusions row) takes the game off the player.

    Every mark does, except a substitute fielder mark of a club that counts substitute games. The
    one place this rule is written: the fielding view, fees, sync's reapply and the boot heal all
    read it.
    """
    return (f"NOT ({alias}.reason = '{SUB_FIELDER}' AND EXISTS (SELECT 1 FROM organisations _gxo "
            f"WHERE _gxo.id = {alias}.organisation_id AND _gxo.count_sub_fielder_games))")


def takes_fielding_sql(alias: str) -> str:
    """TRUE when the mark `alias` also takes the player's fielding line in that game off their figures.

    A substitute fielder took the catch, so a `sub_fielder` mark never does: only the game comes off
    (and only while the club does not count sub games). Any other mark with a fielding line does.
    """
    return f"({alias}.reason <> '{SUB_FIELDER}' AND {in_force_sql(alias)})"


# `v_effective_fielding_stats.sub_only`: the line is a substitute fielder's, in a game that is not one of
# their games. The catch counts; the line is NOT evidence of a game played.
SUB_ONLY = "sub_only"


def sub_only_sql(t: str) -> str:
    """For a raw `fielding_stats` row `t`: a substitute fielder's line in a game that does not count."""
    return (f"EXISTS (SELECT 1 FROM game_exclusions _gxs WHERE _gxs.game_id = {t}.game_id "
            f"AND _gxs.player_id = {t}.player_id AND _gxs.reason = '{SUB_FIELDER}' AND {in_force_sql('_gxs')})")


def fielded_game_sql(fs: str) -> str:
    """For a row `fs` of `v_effective_fielding_stats` (or a copy of it): does this fielding line make the
    game one the player played? Every reader that counts a fielding line as a game played ANDs this."""
    return f"NOT COALESCE({fs}.{SUB_ONLY}, FALSE)"


STATEMENTS: list[str] = [
    """CREATE TABLE IF NOT EXISTS game_exclusions (
        id SERIAL PRIMARY KEY,
        organisation_id UUID NOT NULL REFERENCES organisations(id) ON DELETE CASCADE,
        game_id UUID NOT NULL,
        player_id UUID NOT NULL REFERENCES players(id) ON DELETE CASCADE,
        reason TEXT NOT NULL,
        note TEXT,
        prior_is_reserve BOOLEAN,
        swapped_adjustment_id INTEGER,
        source TEXT,
        entered_by UUID REFERENCES users(id) ON DELETE SET NULL,
        entered_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        CONSTRAINT uq_game_exclusions UNIQUE (organisation_id, game_id, player_id)
    )""",
    "CREATE INDEX IF NOT EXISTS ix_game_exclusions_game ON game_exclusions (game_id)",
    "CREATE INDEX IF NOT EXISTS ix_game_exclusions_player ON game_exclusions (player_id)",
    """CREATE TABLE IF NOT EXISTS game_check_dismissals (
        id SERIAL PRIMARY KEY,
        organisation_id UUID NOT NULL REFERENCES organisations(id) ON DELETE CASCADE,
        game_id UUID NOT NULL,
        player_id UUID NOT NULL REFERENCES players(id) ON DELETE CASCADE,
        dismissed_by UUID REFERENCES users(id) ON DELETE SET NULL,
        dismissed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        CONSTRAINT uq_game_check_dismissals UNIQUE (organisation_id, game_id, player_id)
    )""",
    """CREATE TABLE IF NOT EXISTS game_sheet_checks (
        id SERIAL PRIMARY KEY,
        organisation_id UUID NOT NULL REFERENCES organisations(id) ON DELETE CASCADE,
        game_id UUID NOT NULL,
        team_name TEXT NOT NULL DEFAULT '',
        checked_by UUID REFERENCES users(id) ON DELETE SET NULL,
        checked_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        CONSTRAINT uq_game_sheet_checks UNIQUE (organisation_id, game_id, team_name)
    )""",
    ORG_COLUMN,
    # Self-heal on every boot: a club's mark is written onto the appearance again wherever a sync,
    # a rebuild or a backfill script has put the flag back. Touches only rows that need it, and
    # leaves alone a substitute fielder mark of a club that counts those games.
    """UPDATE game_appearances ga SET is_reserve = TRUE
         FROM game_exclusions e
        WHERE e.game_id = ga.game_id AND e.player_id = ga.player_id
          AND ga.is_reserve IS NOT TRUE
          AND """ + in_force_sql("e"),
]

DOWNGRADE: list[str] = [
    "DROP TABLE IF EXISTS game_sheet_checks",
    "DROP TABLE IF EXISTS game_check_dismissals",
    "DROP TABLE IF EXISTS game_exclusions",
]
