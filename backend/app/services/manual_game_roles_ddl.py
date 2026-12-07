"""The DDL behind "who captained and who kept wicket in a hand-entered game" (migration 377), in ONE place.

Alembic and ``main.py``'s lifespan both run ``STATEMENTS``, in order, so the two copies cannot drift. The
lifespan re-runs the list on every boot, so every statement is idempotent.

``manual_game_roles``
    One row for each player who was the captain or the wicket keeper of a manual (typed-in or imported)
    game, with the two flags. A player who held neither has no row, so the table is exactly "the
    people the club named". It is a table of its own, not columns on the batting rows, because a
    captain who did not bat has no batting row, and because the same person is on one row per innings
    there. A synced game keeps these on ``game_appearances``; a hand-entered game has no such table.

    Two keepers in one match is real (a keeper replaced mid-match), so a game can have more than one
    row flagged; the screens show one and keep the rest. ``player_id`` is ``ON DELETE CASCADE`` like
    every manual per-game table, which is why ``services/merge_carry.CARRIED`` lists it: a merge moves
    the role to the kept player rather than letting the delete take it.

    No ``created_at``: a snapshot of the rows (for undo) is JSON, and a timestamp does not round-trip.
"""

STATEMENTS: list[str] = [
    """
    CREATE TABLE IF NOT EXISTS manual_game_roles (
        id               SERIAL PRIMARY KEY,
        manual_game_id   UUID NOT NULL REFERENCES manual_games(id) ON DELETE CASCADE,
        player_id        UUID NOT NULL REFERENCES players(id) ON DELETE CASCADE,
        is_captain       BOOLEAN NOT NULL DEFAULT FALSE,
        is_wicket_keeper BOOLEAN NOT NULL DEFAULT FALSE,
        UNIQUE (manual_game_id, player_id)
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_manual_game_roles_player ON manual_game_roles (player_id)",
]

# Drops only the table this migration added.
DOWNGRADE: list[str] = [
    "DROP TABLE IF EXISTS manual_game_roles",
]

# Migration 409: a captain the club types for a game whose card names none for its side
# (`game_captain_fills`). Kept apart from the game, keyed on the game id with NO FK to games, so a
# resync or a Full Rebuild that rewrites `game_appearances` cannot wipe it (as `game_venue_fills`).
# One live row per (club, game); clearing marks `cleared_at` and never deletes. `player_id` cascades
# like every per-game player table, which is why `services/merge_carry.CARRIED` lists it.
#
# It is created here, ahead of the view that reads it, so migration 382 on a fresh database (which
# runs VIEW_STATEMENTS) and the lifespan both have the table before the view names it.
CAPTAIN_FILL_STATEMENTS: list[str] = [
    """
    CREATE TABLE IF NOT EXISTS game_captain_fills (
        id          SERIAL PRIMARY KEY,
        org_id      UUID NOT NULL,
        game_id     UUID NOT NULL,
        player_id   UUID NOT NULL REFERENCES players(id) ON DELETE CASCADE,
        set_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        set_by      UUID NULL,
        cleared_at  TIMESTAMPTZ NULL
    )
    """,
    """
    CREATE UNIQUE INDEX IF NOT EXISTS uq_game_captain_fills_live
        ON game_captain_fills (org_id, game_id) WHERE cleared_at IS NULL
    """,
    "CREATE INDEX IF NOT EXISTS ix_game_captain_fills_player ON game_captain_fills (player_id)",
]

# Migration 382: ONE place that answers "who captained / kept wicket in this game", for a synced game
# (game_appearances) and a hand-entered one (manual_game_roles) alike. Every stats lens that filters on the
# captain or the keeper (Records, the Leaderboard filter, a player's captain record, StatLab) joins this view
# instead of game_appearances, which a hand-entered game never has a row in. Only the rows that carry a
# flag are in it, so a join to it is small; a game id here is the id the effective views give the game (a
# synced game's own id, a manual game's own id), so `bi.game_id = r.game_id` works for both.
#
# Migration 409 adds the third arm: a typed captain counts only while neither the card nor the
# manual game's own roles name a captain from THAT club (players are per club, so a shared fixture's
# other side never hides or is hidden by ours). When the card gains a captain, the card wins.
_BASE_ROLES = """
        SELECT ga.game_id, ga.player_id, ga.is_captain, ga.is_wicket_keeper
        FROM game_appearances ga
        WHERE ga.is_captain OR ga.is_wicket_keeper
        UNION ALL
        SELECT r.manual_game_id AS game_id, r.player_id, r.is_captain, r.is_wicket_keeper
        FROM manual_game_roles r
        WHERE r.is_captain OR r.is_wicket_keeper"""

# Migration 409's view, kept so 411 can put it back on downgrade: a typed captain counted only
# while the card named none from that club.
_VIEW_409 = f"""
    CREATE OR REPLACE VIEW v_game_roles AS{_BASE_ROLES}
        UNION ALL
        SELECT f.game_id, f.player_id, TRUE AS is_captain, FALSE AS is_wicket_keeper
        FROM game_captain_fills f
        JOIN players fp ON fp.id = f.player_id AND fp.organisation_id = f.org_id
        WHERE f.cleared_at IS NULL
          AND NOT EXISTS (
              SELECT 1 FROM game_appearances ga
              JOIN players cp ON cp.id = ga.player_id AND cp.organisation_id = f.org_id
              WHERE ga.game_id = f.game_id AND ga.is_captain)
          AND NOT EXISTS (
              SELECT 1 FROM manual_game_roles r
              JOIN players cp ON cp.id = r.player_id AND cp.organisation_id = f.org_id
              WHERE r.manual_game_id = f.game_id AND r.is_captain)
"""

# Migration 411: a typed captain wins over the card for THAT club. A card can be wrong, and the club
# fixes it here: while a typed captain is live for a club and game, the card's captain flag for that
# club's players reads false (their keeper flag stays). The card itself is never changed, so clearing
# the typed captain puts the card's captain back. The other side of a shared fixture keeps its own
# card captain. One row per game and player (BOOL_OR), so a player who keeps wicket on the card and is
# typed as captain is one row, never two (StatLab joins this view per player per game).
VIEW_STATEMENTS: list[str] = CAPTAIN_FILL_STATEMENTS + [
    """
    CREATE INDEX IF NOT EXISTS ix_game_captain_fills_game_live
        ON game_captain_fills (game_id) WHERE cleared_at IS NULL
    """,
    """
    CREATE OR REPLACE VIEW v_game_roles AS
        SELECT r.game_id, r.player_id, BOOL_OR(r.is_captain) AS is_captain,
               BOOL_OR(r.is_wicket_keeper) AS is_wicket_keeper
        FROM (
            SELECT ga.game_id, ga.player_id,
                   ga.is_captain AND NOT EXISTS (
                       SELECT 1 FROM game_captain_fills f
                       JOIN players cp ON cp.id = ga.player_id AND cp.organisation_id = f.org_id
                       WHERE f.game_id = ga.game_id AND f.cleared_at IS NULL) AS is_captain,
                   ga.is_wicket_keeper
            FROM game_appearances ga
            WHERE ga.is_captain OR ga.is_wicket_keeper
            UNION ALL
            SELECT mr.manual_game_id AS game_id, mr.player_id, mr.is_captain, mr.is_wicket_keeper
            FROM manual_game_roles mr
            WHERE mr.is_captain OR mr.is_wicket_keeper
            UNION ALL
            SELECT f.game_id, f.player_id, TRUE AS is_captain, FALSE AS is_wicket_keeper
            FROM game_captain_fills f
            JOIN players fp ON fp.id = f.player_id AND fp.organisation_id = f.org_id
            WHERE f.cleared_at IS NULL
        ) r
        GROUP BY r.game_id, r.player_id
        HAVING BOOL_OR(r.is_captain) OR BOOL_OR(r.is_wicket_keeper)
    """,
]

# Migration 411's downgrade: 409's view (the index is harmless and left).
TYPED_WINS_DOWNGRADE: list[str] = [_VIEW_409]

VIEW_DOWNGRADE: list[str] = [
    "DROP VIEW IF EXISTS v_game_roles",
]

# Migration 409's downgrade: the view as 382 left it, then the table 409 added.
CAPTAIN_FILL_DOWNGRADE: list[str] = [
    f"CREATE OR REPLACE VIEW v_game_roles AS{_BASE_ROLES}",
    "DROP TABLE IF EXISTS game_captain_fills",
]
