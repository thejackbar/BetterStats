"""Mid Season Review: the club's saved headline, notes and picks per review period

Runs services/season_review_ddl.STATEMENTS, the same list main.py's lifespan runs. Adds one
table this migration owns. Idempotent.

Revision ID: 426
Revises: 425
"""
from alembic import op

from app.services.season_review_ddl import DOWNGRADE, STATEMENTS

revision = "426"
down_revision = "425"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
