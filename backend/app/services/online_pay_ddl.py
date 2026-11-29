"""Paying a club balance by card (migration 403): the one copy of its DDL.

Alembic's 403 and the ``main.py`` lifespan both run ``STATEMENTS``, so every statement is
idempotent (``IF NOT EXISTS``, no bare inserts).

A player pays what they owe the club (membership, match fees, a squad's fines) through the club's
OWN merchant account: Stripe Connect or Square. Two doors lead to the same place: the player's own
page, and a Fines master taking a card payment at the fines session.

``online_payments``  one row per card checkout opened. ``lines`` is the plan fixed at the moment the
                     link was made (what each ledger gets), never a balance: what a player owes is
                     still derived on read from the fee and fine ledgers. A payment is recorded into
                     those ledgers once, when the provider says it was paid, and the row then reads
                     ``paid``. Rows are never deleted.
``fine_payments``    gains ``source`` and ``external_ref`` so a card payment is recorded once however
                     many times the provider tells us (a replayed webhook, the 15 minute read-back).
                     ``fee_payments`` already has ``source`` and a unique ``external_ref``.
"""

STATEMENTS: list[str] = [
    """
    CREATE TABLE IF NOT EXISTS online_payments (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        organisation_id UUID NOT NULL REFERENCES organisations(id) ON DELETE CASCADE,
        player_id UUID NOT NULL REFERENCES players(id) ON DELETE CASCADE,
        source TEXT NOT NULL,
        provider TEXT NOT NULL,
        external_id TEXT,
        provider_order_id TEXT,
        url TEXT,
        amount NUMERIC(10,2) NOT NULL,
        lines JSONB NOT NULL DEFAULT '[]'::jsonb,
        status TEXT NOT NULL DEFAULT 'open',
        created_by UUID REFERENCES users(id) ON DELETE SET NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        completed_at TIMESTAMPTZ
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_online_payments_player ON online_payments(player_id, created_at DESC)",
    "CREATE INDEX IF NOT EXISTS ix_online_payments_open ON online_payments(organisation_id, provider) WHERE status = 'open'",
    """
    CREATE UNIQUE INDEX IF NOT EXISTS uq_online_payments_external
        ON online_payments(provider, external_id) WHERE external_id IS NOT NULL
    """,
    "ALTER TABLE fine_payments ADD COLUMN IF NOT EXISTS source TEXT",
    "ALTER TABLE fine_payments ADD COLUMN IF NOT EXISTS external_ref TEXT",
    """
    CREATE UNIQUE INDEX IF NOT EXISTS uq_fine_payments_external_ref
        ON fine_payments(organisation_id, external_ref) WHERE external_ref IS NOT NULL
    """,
]

# Drops only what 403 added. fine_payments belongs to 341 and stays.
DOWNGRADE_403: list[str] = [
    "DROP TABLE IF EXISTS online_payments",
    "DROP INDEX IF EXISTS uq_fine_payments_external_ref",
    "ALTER TABLE fine_payments DROP COLUMN IF EXISTS external_ref",
    "ALTER TABLE fine_payments DROP COLUMN IF EXISTS source",
]
