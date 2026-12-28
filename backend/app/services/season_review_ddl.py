"""Schema for the Mid Season Review's saved words (migration 426).

Run by alembic's 426 and by the `main.py` lifespan on every boot, so every statement is idempotent.

``season_review_notes``: one row per club and review period (``period_key``, e.g.
``2026-09-01:now``). It holds only what the club typed or picked (headline, notes, the
player it chose to feature, rows taken off). Every figure is read live from the club's games
(services/season_review.py), so nothing stored here can go stale against a correction.
"""

STATEMENTS: list[str] = [
    """
    CREATE TABLE IF NOT EXISTS season_review_notes (
        organisation_id  UUID NOT NULL REFERENCES organisations(id) ON DELETE CASCADE,
        period_key       TEXT NOT NULL,
        data             JSONB NOT NULL DEFAULT '{}'::jsonb,
        updated_by       UUID,
        created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        updated_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        PRIMARY KEY (organisation_id, period_key)
    )
    """,
]

DOWNGRADE: list[str] = [
    "DROP TABLE IF EXISTS season_review_notes",
]
