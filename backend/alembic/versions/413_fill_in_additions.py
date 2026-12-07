"""fill_in_additions: the record of each fill-in whose figures a club added from a synced game

Runs services/fill_in_link_ddl.RECORD_STATEMENTS, the same list main.py's lifespan runs: one table,
and a guarded fill from the activity log for adds made before it existed. Idempotent.

Revision ID: 413
Revises: 412
"""
from alembic import op

from app.services.fill_in_link_ddl import RECORD_DOWNGRADE, RECORD_STATEMENTS

revision = "413"
down_revision = "412"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for statement in RECORD_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    for statement in RECORD_DOWNGRADE:
        op.execute(statement)
