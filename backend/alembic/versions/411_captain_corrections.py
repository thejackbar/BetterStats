"""game_captain_fills.replaces_card: a club corrects a captain the card names wrongly

Runs services/manual_game_roles_ddl.VIEW_STATEMENTS (the table with its new column and index, then
v_game_roles where a correcting pick wins over the card), the same list main.py's lifespan runs.
Idempotent. The downgrade puts the view back as 409 left it and drops only the column and index
this migration added.

Revision ID: 411
Revises: 410
"""
from alembic import op

from app.services.manual_game_roles_ddl import CAPTAIN_CORRECTION_DOWNGRADE, VIEW_STATEMENTS

revision = "411"
down_revision = "410"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for statement in VIEW_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    for statement in CAPTAIN_CORRECTION_DOWNGRADE:
        op.execute(statement)
