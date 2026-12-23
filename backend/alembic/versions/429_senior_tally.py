"""What a club counts towards its senior tally

Runs services/senior_tally_ddl.STATEMENTS, the same list main.py's lifespan runs. Three nullable
columns, NULL meaning "counts", so no club's figures move. Idempotent.

Revision ID: 429
Revises: 428
"""
from alembic import op

from app.services.senior_tally_ddl import DOWNGRADE, STATEMENTS

revision = "429"
down_revision = "428"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
