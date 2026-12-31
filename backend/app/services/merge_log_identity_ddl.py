"""DDL for ``merge_logs.removed_player_grassroots_id``: the Cricket Australia id a merged-away record held.

The merge deletes the record, so the id has to be written down for Undo to give it back. It cannot be worked
out from the record's own id: a player who is also at another club has ``uuid5(club, id)`` there, and a
hand-added player has no Cricket Australia id at all. An empty string means the record held none; NULL means the
merge is older than this column (see ``services/player_identity.restored_grassroots_id``).

One list, run by alembic's 433 and by the ``main.py`` lifespan. Idempotent.
"""

STATEMENTS = [
    "ALTER TABLE IF EXISTS merge_logs ADD COLUMN IF NOT EXISTS removed_player_grassroots_id TEXT",
]

DOWNGRADE = ["ALTER TABLE IF EXISTS merge_logs DROP COLUMN IF EXISTS removed_player_grassroots_id"]
