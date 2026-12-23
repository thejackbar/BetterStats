"""Schema for payments recorded by hand (migration 431). One list, run by Alembic and by main.py's
lifespan. Additive and idempotent."""

STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS manual_payments (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        organisation_id UUID NOT NULL REFERENCES organisations(id) ON DELETE CASCADE,
        paid_on DATE NOT NULL,
        amount_cents INTEGER NOT NULL,
        amount_ex_tax_cents INTEGER NOT NULL,
        method TEXT NOT NULL,
        modules JSONB NOT NULL,
        covers_until DATE NOT NULL,
        reference TEXT,
        note TEXT,
        recorded_by_user_id UUID REFERENCES users(id) ON DELETE SET NULL,
        recorded_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        voided_at TIMESTAMPTZ,
        voided_by_user_id UUID REFERENCES users(id) ON DELETE SET NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_manual_payments_org ON manual_payments (organisation_id)",
]
