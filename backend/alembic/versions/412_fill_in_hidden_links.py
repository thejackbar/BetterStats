"""fill_in_hidden_links: a hidden (********) fill-in linked to one of the club's players

Runs services/fill_in_link_ddl.STATEMENTS, the same list main.py's lifespan runs. Adds one table, no
foreign key to games (a Full Rebuild re-stores games under the same id). Idempotent.

Revision ID: 412
Revises: 411
"""
from alembic import op

from app.services.fill_in_link_ddl import DOWNGRADE, STATEMENTS

revision = "412"
down_revision = "411"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
