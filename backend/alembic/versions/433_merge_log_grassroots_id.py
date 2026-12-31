"""Record the Cricket Australia id of a player who is merged away

Runs services/merge_log_identity_ddl.STATEMENTS, the same list main.py's lifespan runs. Adds one column.
Idempotent.

Revision ID: 433
Revises: 432
"""
from alembic import op

from app.services.merge_log_identity_ddl import DOWNGRADE, STATEMENTS

revision = "433"
down_revision = "432"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
