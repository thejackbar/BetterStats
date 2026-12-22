"""Index games by grade and grades by season

Runs services/club_games_index_ddl.STATEMENTS, the same list main.py's lifespan runs. Adds two
indexes. Idempotent.

Revision ID: 428
Revises: 427
"""
from alembic import op

from app.services.club_games_index_ddl import DOWNGRADE, STATEMENTS

revision = "428"
down_revision = "427"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
