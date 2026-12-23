"""Record when an invoice was paid

Runs services/invoice_billing_ddl.PAID_AT_STATEMENTS, which main.py's lifespan also runs as
part of STATEMENTS. Adds one column. Idempotent.

Revision ID: 429
Revises: 428
"""
from alembic import op

from app.services.invoice_billing_ddl import PAID_AT_DOWNGRADE, PAID_AT_STATEMENTS

revision = "429"
down_revision = "428"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for statement in PAID_AT_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    for statement in PAID_AT_DOWNGRADE:
        op.execute(statement)
