"""Venue merges and typed venues.

Merges: a club says two spellings on the cards are one ground.

`venue_aliases` holds one live row per (club, spelling): the spelling's key and the name the club
wants it read as. The games keep the venue exactly as the card gave it (a resync rewrites it
anyway); the merge is applied on read through `venue_names.venue_sql`. Undo marks `undone_at` and
never deletes the row, so the history of what the club decided stays.

Typed venues (`game_venue_fills`): a club types the ground for a game whose card names none (a
source that dropped it). Keyed on the game id with NO FK to games, so a Full Rebuild that
re-creates the game keeps it (as `game_exclusions` does). It only fills a blank: the card's own
venue always wins when it has one. Clearing marks `cleared_at`, never deletes.

The ONE copy of the DDL: migration 408 and the main.py lifespan both run STATEMENTS. Every
statement is idempotent. No FK to organisations, the same as `grade_merge_logs`.
"""

STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS venue_aliases (
        id SERIAL PRIMARY KEY,
        org_id UUID NOT NULL,
        alias_key TEXT NOT NULL,
        alias_name TEXT NOT NULL,
        canonical_name TEXT NOT NULL,
        merged_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        merged_by UUID NULL,
        undone_at TIMESTAMPTZ NULL
    )
    """,
    # One live answer per spelling. Also the index every read's lookup uses.
    """
    CREATE UNIQUE INDEX IF NOT EXISTS uq_venue_aliases_live
        ON venue_aliases (org_id, alias_key) WHERE undone_at IS NULL
    """,
    """
    CREATE TABLE IF NOT EXISTS game_venue_fills (
        id SERIAL PRIMARY KEY,
        org_id UUID NOT NULL,
        game_id UUID NOT NULL,
        venue TEXT NOT NULL,
        set_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        set_by UUID NULL,
        cleared_at TIMESTAMPTZ NULL
    )
    """,
    """
    CREATE UNIQUE INDEX IF NOT EXISTS uq_game_venue_fills_live
        ON game_venue_fills (org_id, game_id) WHERE cleared_at IS NULL
    """,
]

# Both tables are this migration's own, so the downgrade may drop them.
DOWNGRADE = [
    "DROP TABLE IF EXISTS game_venue_fills",
    "DROP TABLE IF EXISTS venue_aliases",
]
