"""BetterAssociation: nominated users per workspace (association_access)

Runs services/association_access_ddl.STATEMENTS, the same list main.py's lifespan runs. Adds one
table this migration owns. Idempotent.

Revision ID: 421
Revises: 420
"""
from alembic import op

from app.services.association_access_ddl import DOWNGRADE, STATEMENTS

revision = "421"
down_revision = "420"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
