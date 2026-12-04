"""opposition_merges: a club merges two names of one opposition club

Runs services/opposition_merge_ddl.STATEMENTS, which the main.py lifespan also runs. Every
statement is idempotent. The downgrade drops only the table this migration added.

Revision ID: 410
Revises: 409
"""
from alembic import op

from app.services.opposition_merge_ddl import DOWNGRADE, STATEMENTS

revision = "410"
down_revision = "409"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
