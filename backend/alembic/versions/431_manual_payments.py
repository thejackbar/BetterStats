"""Payments received outside Stripe

Runs services/manual_payments_ddl.STATEMENTS, which main.py's lifespan also runs. Creates one table.
Downgrade leaves it in place: the rows are typed by hand and exist nowhere else.

Revision ID: 431
Revises: 430
"""
from alembic import op

from app.services.manual_payments_ddl import STATEMENTS

revision = "431"
down_revision = "430"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    pass
