"""Schema for three scorecard corrections a club makes on its own matches (migration 419).

Run by alembic's 419 and by the `main.py` lifespan on every boot, so every statement is idempotent.

  - ``innings_extras_overrides``: the extras a club typed for one innings of a SYNCED match whose
    Cricket Australia card is missing them or has them wrong (`services/extras_overrides.py`). One
    row per club, game and innings. NO foreign key to `games`: a Full Rebuild deletes and stores
    every synced game again and would cascade the club's typing away. `total_runs` is the innings
    total worked out when the club saved (the card's batters' runs plus the typed extras), which the
    team records read; `bat_runs` is the batters' runs it was worked out from, so a card whose
    batting changed afterwards can be told apart.
  - ``player_achievements.source``: which tool wrote a row. ``hat_trick_tick`` (the scorecard's
    hat-trick tick) and ``ten_wicket_match`` (the automatic 10 wickets in a match honour,
    `services/match_honours.py`). NULL for every row a person typed or imported. A tool only
    removes rows carrying its own source.
  - ``match_honour_exclusions``: a person who deletes an automatic 10 wickets in a match honour
    has decided something; the reconcile never writes that honour again.
"""

STATEMENTS: list[str] = [
    """
    CREATE TABLE IF NOT EXISTS innings_extras_overrides (
        org_id          UUID NOT NULL,
        game_id         UUID NOT NULL,
        innings_number  INTEGER NOT NULL,
        extras_total    INTEGER NOT NULL,
        byes            INTEGER,
        leg_byes        INTEGER,
        wides           INTEGER,
        no_balls        INTEGER,
        penalties       INTEGER,
        bat_runs        INTEGER,
        total_runs      INTEGER,
        entered_by      UUID,
        created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        PRIMARY KEY (org_id, game_id, innings_number)
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_innings_extras_overrides_game ON innings_extras_overrides(game_id)",
    "ALTER TABLE player_achievements ADD COLUMN IF NOT EXISTS source TEXT",
    """
    CREATE TABLE IF NOT EXISTS match_honour_exclusions (
        org_id      UUID NOT NULL,
        game_id     UUID NOT NULL,
        player_id   UUID NOT NULL,
        source      TEXT NOT NULL,
        created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        PRIMARY KEY (org_id, game_id, player_id, source)
    )
    """,
]

# Only what this migration added. `player_achievements` and its other columns belong to earlier work.
DOWNGRADE: list[str] = [
    "DROP TABLE IF EXISTS match_honour_exclusions",
    "ALTER TABLE player_achievements DROP COLUMN IF EXISTS source",
    "DROP TABLE IF EXISTS innings_extras_overrides",
]
