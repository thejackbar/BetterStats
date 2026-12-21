"""Schema for how a batter was out, typed by a club for its own innings of a synced match (migration 425).

Run by alembic's 425 and by the `main.py` lifespan on every boot, so every statement is idempotent.

``batting_dismissal_overrides``: one row per club, game, innings and batting spot. NO foreign key to
`games` (a Full Rebuild deletes and re-stores every synced game and would cascade the club's typing
away) and none to `players` (the row is keyed by the batting spot, so a later merge of the batter
leaves it pointing at the right innings). `player_id` and `batter_name` only record who it was when
saved. `services/dismissal_overrides.py` reads and applies it.
"""

STATEMENTS: list[str] = [
    """
    CREATE TABLE IF NOT EXISTS batting_dismissal_overrides (
        org_id            UUID NOT NULL,
        game_id           UUID NOT NULL,
        innings_number    INTEGER NOT NULL,
        batting_position  INTEGER NOT NULL,
        player_id         UUID,
        batter_name       TEXT,
        method            TEXT NOT NULL,
        dismissal_type    TEXT NOT NULL,
        fielder_name      TEXT,
        bowler_name       TEXT,
        caught_behind     BOOLEAN,
        card_text         TEXT,
        entered_by        UUID,
        created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        updated_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        PRIMARY KEY (org_id, game_id, innings_number, batting_position)
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_batting_dismissal_overrides_game ON batting_dismissal_overrides(game_id)",
]

DOWNGRADE: list[str] = [
    "DROP TABLE IF EXISTS batting_dismissal_overrides",
]
