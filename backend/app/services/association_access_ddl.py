"""BetterAssociation: which super admins may open which association workspace.

BetterAssociation is open only to the people Better nominates (Super Admin →
Users → "Set BetterAssociation users"). A row grants one super admin one
workspace. Taking someone off sets `revoked_at` and `revoked_by`; the row is
never deleted, so who had access and who decided stays on record. Granting it
again writes a fresh row. At most one live row per user and workspace (the
partial unique index).

One copy: alembic migration 421 and main.py's lifespan run these lists. Every
statement is idempotent.
"""

STATEMENTS_421 = [
    """
    CREATE TABLE IF NOT EXISTS association_access (
        id UUID PRIMARY KEY,
        user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        organisation_id UUID NOT NULL REFERENCES organisations(id) ON DELETE CASCADE,
        granted_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        granted_by UUID,
        revoked_at TIMESTAMPTZ,
        revoked_by UUID
    )
    """,
    "CREATE UNIQUE INDEX IF NOT EXISTS ux_association_access_live "
    "ON association_access (user_id, organisation_id) WHERE revoked_at IS NULL",
    "CREATE INDEX IF NOT EXISTS ix_association_access_org "
    "ON association_access (organisation_id) WHERE revoked_at IS NULL",
]

STATEMENTS = STATEMENTS_421

DOWNGRADE = [
    "DROP TABLE IF EXISTS association_access",
]
