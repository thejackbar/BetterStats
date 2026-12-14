"""Scorecard corrections: typed extras, the hat-trick tick, automatic 10 wickets in a match

Runs services/match_corrections_ddl.STATEMENTS, the same list main.py's lifespan runs. Adds two
tables and one column this migration owns. Idempotent.

Revision ID: 419
Revises: 418
"""
from alembic import op

from app.services.match_corrections_ddl import DOWNGRADE, STATEMENTS

revision = "419"
down_revision = "418"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
