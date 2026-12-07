"""Card deposits: merchant_payouts and merchant_payout_lines, and online_payments.merchant_payment_id

Runs services/merchant_payouts_ddl.STATEMENTS, which the main.py lifespan also runs. Every statement is
idempotent. The downgrade drops only what this migration added.

Revision ID: 413
Revises: 412
"""
from alembic import op

from app.services.merchant_payouts_ddl import DOWNGRADE_413, STATEMENTS

revision = "413"
down_revision = "412"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE_413:
        op.execute(statement)
