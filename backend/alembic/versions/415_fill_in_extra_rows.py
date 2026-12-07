"""fill_in_hidden_links.extra_rows: the hidden bowling and fielding lines a club picked for a link

Runs services/fill_in_link_ddl.EXTRA_STATEMENTS, the same list main.py's lifespan runs. Adds one
column, empty by default. Idempotent.

Revision ID: 415
Revises: 414
"""
from alembic import op

from app.services.fill_in_link_ddl import EXTRA_DOWNGRADE, EXTRA_STATEMENTS

revision = "415"
down_revision = "414"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for statement in EXTRA_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    for statement in EXTRA_DOWNGRADE:
        op.execute(statement)
