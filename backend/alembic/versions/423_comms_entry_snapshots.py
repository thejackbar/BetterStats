"""A daily record of who was in each campaign entry segment at the start of the day

Runs services/comms_entry_snapshot_ddl.STATEMENTS, the same list main.py's lifespan runs. Adds one table this
migration owns. Idempotent.

Revision ID: 423
Revises: 422
"""
from alembic import op

from app.services.comms_entry_snapshot_ddl import DOWNGRADE, STATEMENTS

revision = "423"
down_revision = "422"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
