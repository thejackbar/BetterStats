"""Card deposits: merchant_payouts and merchant_payout_lines, and online_payments.merchant_payment_id

Runs services/merchant_payouts_ddl.STATEMENTS, which the main.py lifespan also runs. Every statement is
idempotent. The downgrade drops only what this migration added.

Revision ID: 414
Revises: 413
"""
from alembic import op

from app.services.merchant_payouts_ddl import DOWNGRADE_414, STATEMENTS

revision = "414"
down_revision = "413"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE_414:
        op.execute(statement)
