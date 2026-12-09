"""Opposition merges: a club says two opposition names are the one club.

An opponent is identified by a key: the club's organisation id when Cricket Australia gave one,
else the club name on the scorecard. The same club can reach us under several keys ("Curtin
Victoria Park" from one feed, "Curtin Victoria Park CC 5th XI (OD3 Red)" from another), so the
player profile's by-opposition table and BetterIQ split it in two.

`opposition_merges` holds one live row per (club, key): the key to read it as and the name to
show. `row_key` is the opposition row on the admin screen the alias came from (one row can carry
two keys, the profile's and BetterIQ's). Games are never rewritten: the merge is applied on read
through `opposition_names`. Undo marks `undone_at` and never deletes the row.

The ONE copy of the DDL: migration 410 and the main.py lifespan both run STATEMENTS. Every
statement is idempotent. No FK to organisations, the same as `grade_merge_logs`.
"""

STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS opposition_merges (
        id SERIAL PRIMARY KEY,
        org_id UUID NOT NULL,
        row_key TEXT NOT NULL,
        alias_key TEXT NOT NULL,
        alias_name TEXT NOT NULL,
        canonical_key TEXT NOT NULL,
        canonical_name TEXT NOT NULL,
        merged_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        merged_by UUID NULL,
        undone_at TIMESTAMPTZ NULL
    )
    """,
    """
    CREATE UNIQUE INDEX IF NOT EXISTS uq_opposition_merges_live
        ON opposition_merges (org_id, alias_key) WHERE undone_at IS NULL
    """,
]

DOWNGRADE = ["DROP TABLE IF EXISTS opposition_merges"]
