"""DDL for ``module_trial_early_ends``: the record that a module's trial was cut short.

A trial that runs out and a trial that somebody ended leave the same row behind (status ``trial``, an end
date in the past), and a removed module leaves no row at all. This append-only table is the only place the
difference is kept. Whether a record still counts is derived on read (see
``services/trial_early_end.early_end_exists``); nothing here is ever updated or cleared.

One list, run by alembic's 432 and by the ``main.py`` lifespan. Idempotent.
"""

STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS module_trial_early_ends (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        organisation_id UUID NOT NULL REFERENCES organisations(id) ON DELETE CASCADE,
        module_key TEXT NOT NULL,
        ended_at TIMESTAMPTZ NOT NULL,
        how TEXT NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_module_trial_early_ends_org "
    "ON module_trial_early_ends (organisation_id, module_key)",
]

# This migration owns the table, so the downgrade may drop it.
DOWNGRADE = ["DROP TABLE IF EXISTS module_trial_early_ends"]
