"""public_cache_schedules: Super Admin scheduled rebuilds of the public-page caches

Runs services/public_cache_schedule_ddl.STATEMENTS, which the main.py lifespan also runs. Every statement is
idempotent. The downgrade drops only the table this migration added.

Revision ID: 406
Revises: 405
"""
from alembic import op

from app.services.public_cache_schedule_ddl import DOWNGRADE_406, STATEMENTS

revision = "406"
down_revision = "405"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE_406:
        op.execute(statement)
