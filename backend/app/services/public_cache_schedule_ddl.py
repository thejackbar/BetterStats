"""The ONE copy of migration 406's DDL, run by alembic and by the lifespan mirror.

Same one-copy rule as services/kept_cache_ddl.py. Every statement is idempotent, because the lifespan re-runs the
whole list on every boot.

`public_cache_schedules` holds the Super Admin's scheduled public-page rebuilds (All Clubs). One row per
schedule: when it is due (`run_at`, an instant), which clubs (`club_ids`, a JSON list of club ids taken when the
schedule was made), a `label` saying how they were picked, and how the run went (`status`, `total`, `done`,
`failed_clubs`, `started_at`, `finished_at`). A schedule is never deleted: cancelling marks it `cancelled`, so the
list can still say who cancelled what and when. `created_by_user_id` goes NULL if the user is deleted.
"""

STATEMENTS = [
    """CREATE TABLE IF NOT EXISTS public_cache_schedules (
        id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        run_at             TIMESTAMPTZ NOT NULL,
        club_ids           JSONB NOT NULL,
        label              TEXT NOT NULL DEFAULT '',
        status             TEXT NOT NULL DEFAULT 'pending',
        total              INTEGER NOT NULL DEFAULT 0,
        done               INTEGER NOT NULL DEFAULT 0,
        failed_clubs       INTEGER NOT NULL DEFAULT 0,
        created_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
        created_by_user_id UUID REFERENCES users(id) ON DELETE SET NULL,
        started_at         TIMESTAMPTZ,
        finished_at        TIMESTAMPTZ,
        cancelled_at       TIMESTAMPTZ,
        cancelled_by_user_id UUID REFERENCES users(id) ON DELETE SET NULL,
        note               TEXT
    )""",
    "CREATE INDEX IF NOT EXISTS ix_public_cache_schedules_due ON public_cache_schedules (status, run_at)",
]

# Drops only the table this migration added.
DOWNGRADE_406 = [
    "DROP TABLE IF EXISTS public_cache_schedules",
]
