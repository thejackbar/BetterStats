"""Player payments report: paid_amount, merchant_reference and merchant_fee on online_payments

Runs services/online_pay_report_ddl.STATEMENTS, which the main.py lifespan also runs. Every statement is
idempotent. The downgrade drops only the columns this migration added.

Revision ID: 404
Revises: 403
"""
from alembic import op

from app.services.online_pay_report_ddl import DOWNGRADE_404, STATEMENTS

revision = "404"
down_revision = "403"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE_404:
        op.execute(statement)
