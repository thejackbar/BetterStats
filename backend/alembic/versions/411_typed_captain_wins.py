"""v_game_roles: a captain the club typed wins over the card's captain for that club

Runs services/manual_game_roles_ddl.VIEW_STATEMENTS, the same list main.py's lifespan runs. Adds a
partial index on game_captain_fills (game_id) and replaces the view; nothing is written to any table.
Idempotent. The downgrade puts 409's view back (a typed captain counts only while the card names none).

Revision ID: 411
Revises: 410
"""
from alembic import op

from app.services.manual_game_roles_ddl import TYPED_WINS_DOWNGRADE, VIEW_STATEMENTS

revision = "411"
down_revision = "410"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for statement in VIEW_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    for statement in TYPED_WINS_DOWNGRADE:
        op.execute(statement)
