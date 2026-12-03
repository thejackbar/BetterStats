"""kept_stats_cache: the Milestones in reach list and the home page boards, kept across restarts

Runs services/kept_cache_ddl.STATEMENTS, which the main.py lifespan also runs. Every statement is idempotent.
The downgrade drops only the table this migration added.

Revision ID: 405
Revises: 404
"""
from alembic import op

from app.services.kept_cache_ddl import DOWNGRADE_405, STATEMENTS

revision = "405"
down_revision = "404"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE_405:
        op.execute(statement)
