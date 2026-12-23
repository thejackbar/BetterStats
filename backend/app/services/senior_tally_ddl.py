"""DDL for what a club counts towards its senior tally (migration 429).

THE ONE COPY. Both alembic (versions/429_senior_tally.py) and the lifespan
mirror in main.py run this same list, in this order. Idempotent throughout.

Three answers a club can give, all of them "does not count":

  - ``organisations.senior_excluded_formats``: a JSONB list of match types
    (grade_labels.MATCH_FORMATS keys). NULL means every match type counts.
  - ``grades.counts_senior`` and ``club_competitions.counts_senior``: FALSE
    means it does not count. NULL and TRUE both mean it does, so a grade row a
    sync adds next season never switches anything on or off by itself.

Read through services/senior_tally.py, never directly.
"""

STATEMENTS: list[str] = [
    "ALTER TABLE organisations ADD COLUMN IF NOT EXISTS senior_excluded_formats JSONB",
    "ALTER TABLE grades ADD COLUMN IF NOT EXISTS counts_senior BOOLEAN",
    "ALTER TABLE club_competitions ADD COLUMN IF NOT EXISTS counts_senior BOOLEAN",
]

DOWNGRADE: list[str] = [
    "ALTER TABLE club_competitions DROP COLUMN IF EXISTS counts_senior",
    "ALTER TABLE grades DROP COLUMN IF EXISTS counts_senior",
    "ALTER TABLE organisations DROP COLUMN IF EXISTS senior_excluded_formats",
]
