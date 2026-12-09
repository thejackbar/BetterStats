"""organisations.starter_brand: the crest and colours a new club was given at setup

Runs services/starter_brand_ddl.STATEMENTS, the same list main.py's lifespan runs. Adds one
nullable column. Idempotent.

Revision ID: 417
Revises: 416
"""
from alembic import op

from app.services.starter_brand_ddl import DOWNGRADE, STATEMENTS

revision = "417"
down_revision = "416"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
