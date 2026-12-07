"""fill_in_hidden_links.show_name: show a linked hidden player's own name on the match page

Runs services/fill_in_link_ddl.NAME_STATEMENTS, the same list main.py's lifespan runs. Adds three
columns, off by default. Idempotent.

Revision ID: 414
Revises: 413
"""
from alembic import op

from app.services.fill_in_link_ddl import NAME_DOWNGRADE, NAME_STATEMENTS

revision = "414"
down_revision = "413"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for statement in NAME_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    for statement in NAME_DOWNGRADE:
        op.execute(statement)
