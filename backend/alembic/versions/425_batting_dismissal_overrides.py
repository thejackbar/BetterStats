"""How a batter was out, typed by a club for its own innings of a synced match

Runs services/dismissal_overrides_ddl.STATEMENTS, the same list main.py's lifespan runs. Adds one
table this migration owns. Idempotent.

Revision ID: 425
Revises: 424
"""
from alembic import op

from app.services.dismissal_overrides_ddl import DOWNGRADE, STATEMENTS

revision = "425"
down_revision = "424"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
