"""BetterAssociation: the association links a workspace keeps.

An association workspace follows one or more associations on play.cricket.com.au
(the club page of the association itself, for example
``/club/perth-scorchers-women-s-league/93af5915-...``). The id in that address is
a Cricket Australia organisation id, and its grades for a season come from
``/fixturesladders/organisations/{id}/grades``. Saving the link once means a round
is set up by ticking grades and picking a weekend, never by pasting a match link
per grade.

A saved link is archived (`archived_at`), never deleted: somebody chose it.

One copy: alembic migration 420 and main.py's lifespan run these lists. Every
statement is idempotent.
"""

STATEMENTS_420 = [
    """
    CREATE TABLE IF NOT EXISTS association_sources (
        id UUID PRIMARY KEY,
        organisation_id UUID NOT NULL REFERENCES organisations(id) ON DELETE CASCADE,
        ca_org_id TEXT NOT NULL,
        name TEXT NOT NULL DEFAULT '',
        url TEXT NOT NULL DEFAULT '',
        grade_picks JSONB NOT NULL DEFAULT '[]'::jsonb,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        created_by UUID,
        archived_at TIMESTAMPTZ
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_association_sources_org "
    "ON association_sources (organisation_id, archived_at)",
]

STATEMENTS = STATEMENTS_420

DOWNGRADE = [
    "DROP TABLE IF EXISTS association_sources",
]
