"""BetterAssociation: saved association links (association_sources)

Runs services/association_sources_ddl.STATEMENTS, the same list main.py's lifespan runs. Adds one
table this migration owns. Idempotent.

Revision ID: 420
Revises: 419
"""
from alembic import op

from app.services.association_sources_ddl import DOWNGRADE, STATEMENTS

revision = "420"
down_revision = "419"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
