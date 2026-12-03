"""The ONE copy of migration 405's DDL, run by alembic and by the lifespan mirror.

Same one-copy rule as services/milestone_scheme_ddl.py. Every statement is idempotent, because the lifespan
re-runs the whole list on every boot.

`kept_stats_cache` holds the lists `milestone_cache` and `leaderboard_cache` keep in memory, so a restart or a
deploy does not empty them. One row per (cache, key): `payload` is the list as tagged JSON (see
services/kept_store.py, which is the only reader and writer), `version` is that module's payload-shape number
(a row of another version is ignored, never read), `built_epoch` is when it was built, `meta` carries what a
rebuild needs (a board's request, the scheme a milestone list was built under). A row goes with its club.
"""

STATEMENTS = [
    """CREATE TABLE IF NOT EXISTS kept_stats_cache (
        cache           TEXT NOT NULL,
        cache_key       TEXT NOT NULL,
        organisation_id UUID NOT NULL REFERENCES organisations(id) ON DELETE CASCADE,
        version         INTEGER NOT NULL,
        built_epoch     DOUBLE PRECISION NOT NULL,
        built_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
        meta            JSONB,
        payload         JSONB NOT NULL,
        PRIMARY KEY (cache, cache_key)
    )""",
    "CREATE INDEX IF NOT EXISTS ix_kept_stats_cache_org ON kept_stats_cache (organisation_id, cache)",
]

# Drops only the table this migration added.
DOWNGRADE_405 = [
    "DROP TABLE IF EXISTS kept_stats_cache",
]
