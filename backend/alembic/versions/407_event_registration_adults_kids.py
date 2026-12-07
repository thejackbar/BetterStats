"""event_registration_adults_kids: an event registration records adults and kids separately

Runs services/event_headcount_ddl.STATEMENTS, which the main.py lifespan also runs. Every statement is
idempotent. The downgrade drops only the two columns this migration added.

Revision ID: 407
Revises: 406
"""
from alembic import op

from app.services.event_headcount_ddl import DOWNGRADE, STATEMENTS

revision = "407"
down_revision = "406"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
