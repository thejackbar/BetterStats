"""A campaign is Marketing or Service

Runs services/comms_campaign_type_ddl.STATEMENTS, the same list main.py's lifespan runs. Adds one column this
migration owns. Idempotent.

Revision ID: 427
Revises: 426
"""
from alembic import op

from app.services.comms_campaign_type_ddl import DOWNGRADE, STATEMENTS

revision = "427"
down_revision = "426"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
