"""A campaign can have a "Leave when" rule

Runs services/comms_campaign_leave_ddl.STATEMENTS, the same list main.py's lifespan runs. Adds one column this
migration owns. Idempotent.

Revision ID: 431
Revises: 430
"""
from alembic import op

from app.services.comms_campaign_leave_ddl import DOWNGRADE, STATEMENTS

revision = "431"
down_revision = "430"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
