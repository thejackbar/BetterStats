"""Paying a club balance by card: online_payments, and a source and external_ref on fine_payments

Runs services/online_pay_ddl.STATEMENTS, which the main.py lifespan also runs. Every statement is
idempotent. The downgrade drops only what this migration added.

Revision ID: 403
Revises: 402
"""
from alembic import op

from app.services.online_pay_ddl import DOWNGRADE_403, STATEMENTS

revision = "403"
down_revision = "402"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE_403:
        op.execute(statement)
