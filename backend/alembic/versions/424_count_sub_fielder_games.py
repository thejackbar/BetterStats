"""A club decides whether a game a player was marked as a substitute fielder in counts

Adds `organisations.count_sub_fielder_games` (off by default, as Play Cricket counts) and the
"Substitute fielder" reason for a club's mark (services/game_exclusions.py). Runs
services/game_exclusion_ddl.STATEMENTS, the same list main.py's lifespan runs, then re-runs
services/superseded_ddl.STATEMENTS so the fielding view reads the setting. Idempotent.

Revision ID: 424
Revises: 423
"""
from alembic import op

from app.services.game_exclusion_ddl import STATEMENTS as GX_STATEMENTS
from app.services.superseded_ddl import STATEMENTS as VIEW_STATEMENTS

revision = "424"
down_revision = "423"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for statement in GX_STATEMENTS:
        op.execute(statement)
    for statement in VIEW_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    # As 401: the fielding view reads the column, so it stays until the views go back to the earlier
    # definitions by re-running the previous statement list. With it FALSE, every mark acts as before.
    pass
