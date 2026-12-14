"""Record why and by whom a contact was opted out

Runs services/contact_optout_ddl.STATEMENTS, the same list main.py's lifespan runs. Adds two columns this
migration owns. Idempotent.

Revision ID: 422
Revises: 421
"""
from alembic import op

from app.services.contact_optout_ddl import DOWNGRADE, STATEMENTS

revision = "422"
down_revision = "421"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
