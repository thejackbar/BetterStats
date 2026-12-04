"""venue_aliases: a club merges spellings of one ground

Runs services/venue_alias_ddl.STATEMENTS, which the main.py lifespan also runs. Every statement is
idempotent. The downgrade drops only the table this migration added.

Revision ID: 408
Revises: 407
"""
from alembic import op

from app.services.venue_alias_ddl import DOWNGRADE, STATEMENTS

revision = "408"
down_revision = "407"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
