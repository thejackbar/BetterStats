"""Record when a module's trial is cut short

Runs services/trial_early_end_ddl.STATEMENTS, the same list main.py's lifespan runs. Adds one table this
migration owns. Idempotent.

Revision ID: 432
Revises: 431
"""
from alembic import op

from app.services.trial_early_end_ddl import DOWNGRADE, STATEMENTS

revision = "432"
down_revision = "431"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
