"""game_captain_fills: a club types the captain of a game whose card names none

Runs services/manual_game_roles_ddl.VIEW_STATEMENTS (the table, then v_game_roles with the typed
captain arm), the same list main.py's lifespan runs. Idempotent. The downgrade puts the view back
as 382 left it and drops only the table this migration added.

Revision ID: 409
Revises: 408
"""
from alembic import op

from app.services.manual_game_roles_ddl import CAPTAIN_FILL_DOWNGRADE, VIEW_STATEMENTS

revision = "409"
down_revision = "408"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for statement in VIEW_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    for statement in CAPTAIN_FILL_DOWNGRADE:
        op.execute(statement)
