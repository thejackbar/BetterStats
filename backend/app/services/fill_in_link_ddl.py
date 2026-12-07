"""The DDL behind a hidden fill-in linked to one of the club's players (migration 412), in ONE place.

Alembic and ``main.py``'s lifespan both run ``STATEMENTS``, in order, so the two copies cannot drift.
The lifespan re-runs the list on every boot, so every statement is idempotent.

``fill_in_hidden_links``
    A participant Cricket Australia hides for privacy is named ``********`` on the card and carries
    the placeholder id every hidden participant shares, so they cannot be claimed by id. A club that
    knows who it was links the hidden player who batted at ``bat_order`` in the club's first innings
    of ``game_id`` to ``player_id``, and that person's rows are stored on that player.

    ``game_id`` has NO foreign key on purpose (as ``fow_overrides``): a Full Rebuild deletes every
    synced game and pulls it back under the same id, and sync re-applies the link as it stores the
    game again. ``row_ids`` holds the ids of the rows the link wrote, refreshed on each apply, so
    Remove deletes exactly those and nothing a sync wrote. A removed link is kept with
    ``removed_at`` set, never deleted.
"""

STATEMENTS: list[str] = [
    """CREATE TABLE IF NOT EXISTS fill_in_hidden_links (
        id SERIAL PRIMARY KEY,
        organisation_id UUID NOT NULL REFERENCES organisations(id) ON DELETE CASCADE,
        game_id UUID NOT NULL,
        innings_number INTEGER NOT NULL,
        bat_order INTEGER NOT NULL,
        player_id UUID NOT NULL REFERENCES players(id) ON DELETE CASCADE,
        row_ids JSONB NOT NULL DEFAULT '{}',
        created_by UUID REFERENCES users(id) ON DELETE SET NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        removed_at TIMESTAMPTZ,
        removed_by UUID REFERENCES users(id) ON DELETE SET NULL
    )""",
    "CREATE INDEX IF NOT EXISTS ix_fill_in_hidden_links_game ON fill_in_hidden_links (game_id)",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_fill_in_hidden_links_slot ON fill_in_hidden_links "
    "(organisation_id, game_id, innings_number, bat_order) WHERE removed_at IS NULL",
]

DOWNGRADE: list[str] = [
    "DROP TABLE IF EXISTS fill_in_hidden_links",
]
