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

# Migration 413. ``fill_in_additions``: one row per fill-in whose figures a club added from a synced
# game on the Fill-in Players screen or with Claim on the match page, so Manual Entries can list the
# games where that was done. A record of a decision, written in the same transaction as the rows.
# ``player_id`` is the player the figures ended on (the kept player after a link); it moves with a
# merge (merge_carry) and is set NULL if the player is deleted, with the names kept beside it. No FK to
# games (a Full Rebuild re-stores them under the same id). The last statement fills it once from the
# activity log for anything added before the table existed; it is guarded, so a re-run adds nothing.
RECORD_STATEMENTS: list[str] = [
    """CREATE TABLE IF NOT EXISTS fill_in_additions (
        id SERIAL PRIMARY KEY,
        organisation_id UUID NOT NULL REFERENCES organisations(id) ON DELETE CASCADE,
        game_id UUID NOT NULL,
        participant_id TEXT NOT NULL,
        sheet_name TEXT,
        player_id UUID REFERENCES players(id) ON DELETE SET NULL,
        player_name TEXT,
        kind TEXT NOT NULL,
        added JSONB NOT NULL DEFAULT '{}',
        created_by UUID REFERENCES users(id) ON DELETE SET NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
    )""",
    "CREATE INDEX IF NOT EXISTS ix_fill_in_additions_org ON fill_in_additions (organisation_id, created_at DESC)",
    """INSERT INTO fill_in_additions (organisation_id, game_id, participant_id, sheet_name, player_id, kind, added,
                                      created_by, created_at)
       SELECT a.org_id, CAST(a.target_id AS UUID), a.details->>'participant_id', a.details->>'sheet_name',
              p.id, CASE WHEN a.details->>'linked_to' IS NOT NULL THEN 'linked' ELSE 'new' END,
              COALESCE(a.details->'added', '{}'::jsonb), u.id, a.created_at
         FROM audit_logs a
         LEFT JOIN players p ON p.id = CAST(COALESCE(a.details->>'linked_to', a.details->>'player_id') AS UUID)
         LEFT JOIN users u ON u.id = a.user_id
        WHERE a.action = 'fill_in_stats_added' AND a.target_id ~* '^[0-9a-f-]{36}$'
          AND a.details->>'participant_id' IS NOT NULL
          AND NOT EXISTS (SELECT 1 FROM fill_in_additions f
                           WHERE f.organisation_id = a.org_id AND f.game_id = CAST(a.target_id AS UUID)
                             AND f.participant_id = a.details->>'participant_id')""",
]

RECORD_DOWNGRADE: list[str] = [
    "DROP TABLE IF EXISTS fill_in_additions",
]

# Migration 414. ``show_name``: an admin's choice to show the linked player's own name on the match
# page in place of ``********``. Off by default, so a link alone changes nothing a visitor reads. It
# is the club's call about its own player, separate from a person who asked to be hidden
# (``players.privacy_hidden_at``): the page never shows that person's name, whatever this says.
NAME_STATEMENTS: list[str] = [
    "ALTER TABLE fill_in_hidden_links ADD COLUMN IF NOT EXISTS show_name BOOLEAN NOT NULL DEFAULT FALSE",
    "ALTER TABLE fill_in_hidden_links ADD COLUMN IF NOT EXISTS show_name_by UUID REFERENCES users(id) ON DELETE SET NULL",
    "ALTER TABLE fill_in_hidden_links ADD COLUMN IF NOT EXISTS show_name_at TIMESTAMPTZ",
]

NAME_DOWNGRADE: list[str] = [
    "ALTER TABLE fill_in_hidden_links DROP COLUMN IF EXISTS show_name_at",
    "ALTER TABLE fill_in_hidden_links DROP COLUMN IF EXISTS show_name_by",
    "ALTER TABLE fill_in_hidden_links DROP COLUMN IF EXISTS show_name",
]

# Migration 416. ``extra_rows``: the hidden bowling and fielding lines a club said were this player's,
# keyed ``bowling:<innings>:<n>`` / ``fielding:<innings>:<n>`` (see ``fill_in_stats._extra_choices``).
# Only used when the side had two or more hidden players; with one, every hidden line is theirs. A link
# for a hidden player who did not bat is keyed ``innings_number = 0`` and ``bat_order = k`` (the k-th
# such player), which needs no new column.
EXTRA_STATEMENTS: list[str] = [
    "ALTER TABLE fill_in_hidden_links ADD COLUMN IF NOT EXISTS extra_rows JSONB NOT NULL DEFAULT '[]'",
]

EXTRA_DOWNGRADE: list[str] = [
    "ALTER TABLE fill_in_hidden_links DROP COLUMN IF EXISTS extra_rows",
]
