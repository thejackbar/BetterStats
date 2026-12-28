"""The ONE copy of migration 428's DDL, run by alembic and by the lifespan mirror. Every statement is idempotent.

`games.grade_id` and `grades.season_id` had no index, so "the games in this club's seasons" read every game on the
platform (`club_grades.club_game_ids`, and any view join from a grade to its games).
"""

STATEMENTS = [
    "CREATE INDEX IF NOT EXISTS ix_games_grade_id ON games (grade_id)",
    "CREATE INDEX IF NOT EXISTS ix_grades_season_id ON grades (season_id)",
]

DOWNGRADE = [
    "DROP INDEX IF EXISTS ix_games_grade_id",
    "DROP INDEX IF EXISTS ix_grades_season_id",
]
