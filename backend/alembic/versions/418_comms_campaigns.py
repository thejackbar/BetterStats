"""BetterComms Campaigns: automated email sequences, their enrolments and audit trail

Runs services/comms_sequence_ddl.STATEMENTS, the same list main.py's lifespan runs. Adds four
tables this migration owns. Idempotent.

Revision ID: 418
Revises: 417
"""
from alembic import op

from app.services.comms_sequence_ddl import DOWNGRADE, STATEMENTS

revision = "418"
down_revision = "417"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
