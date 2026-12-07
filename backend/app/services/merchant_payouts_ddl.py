"""Card deposits (migration 415): the one copy of its DDL.

Alembic's 415 and the ``main.py`` lifespan both run ``STATEMENTS``, so every statement is idempotent.

Stripe and Square do not pay each card payment into the club's bank one by one. They pay out in batches, a few
days later, less their fees, and the batch can also hold refunds, adjustments and sales the club took outside
BetterCricket. These tables mirror what the processor says each deposit contained, so the club can see (a) what
a deposit is made of and (b) which deposit carried each player's payment.

``merchant_payouts``       one row per deposit (Stripe calls it a payout; so does Square): when it arrives, what
                           reached the bank, and whether its lines could be read.
``merchant_payout_lines``  what the processor says the deposit contained: one row per charge, refund, fee or
                           adjustment, with gross, fee and net, and the BetterCricket record it was when it was one
                           (``source_kind`` and ``source_id``): a player's balance payment, a member portal fee, a
                           teamwear order, a merch shop order or an event ticket, whoever paid (players, members who
                           do not play, people outside the club). A line that is not one of ours is kept and labelled.

These rows are a copy of the processor's records, refreshed from it. Nothing here changes what a player owes:
that comes from the payment itself, when it was paid. ``online_payments.merchant_payment_id`` holds the Square
payment id (the Stripe reference is already ``merchant_reference``), which is what a Square deposit line names.
"""

STATEMENTS: list[str] = [
    """
    CREATE TABLE IF NOT EXISTS merchant_payouts (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        organisation_id UUID NOT NULL REFERENCES organisations(id) ON DELETE CASCADE,
        provider TEXT NOT NULL,
        external_id TEXT NOT NULL,
        status TEXT NOT NULL,
        arrival_date DATE,
        amount NUMERIC(12,2) NOT NULL,
        currency TEXT,
        provider_created_at TIMESTAMPTZ,
        lines_status TEXT NOT NULL DEFAULT 'pending',
        lines_synced_at TIMESTAMPTZ,
        synced_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
    )
    """,
    """
    CREATE UNIQUE INDEX IF NOT EXISTS uq_merchant_payouts_external
        ON merchant_payouts(organisation_id, provider, external_id)
    """,
    "CREATE INDEX IF NOT EXISTS ix_merchant_payouts_arrival ON merchant_payouts(organisation_id, arrival_date DESC)",
    """
    CREATE TABLE IF NOT EXISTS merchant_payout_lines (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        payout_id UUID NOT NULL REFERENCES merchant_payouts(id) ON DELETE CASCADE,
        organisation_id UUID NOT NULL REFERENCES organisations(id) ON DELETE CASCADE,
        external_id TEXT NOT NULL,
        kind TEXT NOT NULL,
        provider_type TEXT,
        gross NUMERIC(12,2) NOT NULL,
        fee NUMERIC(12,2) NOT NULL,
        net NUMERIC(12,2) NOT NULL,
        description TEXT,
        payment_ref TEXT,
        online_payment_id UUID REFERENCES online_payments(id) ON DELETE SET NULL,
        occurred_at TIMESTAMPTZ,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
    )
    """,
    """
    CREATE UNIQUE INDEX IF NOT EXISTS uq_merchant_payout_lines_external
        ON merchant_payout_lines(payout_id, external_id)
    """,
    "CREATE INDEX IF NOT EXISTS ix_merchant_payout_lines_payment ON merchant_payout_lines(online_payment_id)",
    # What BetterCricket record a line was, whoever paid: a player's balance ('player_payment', also in
    # online_payment_id), a member portal fee ('member_fee', a fee_payments row), a teamwear payment
    # ('teamwear', teamwear_payments), a merch shop order ('merch', merch_orders) or an event ticket ('event',
    # event_registrations). NULL means it is not from BetterCricket. Who paid and what for are read from the record.
    "ALTER TABLE merchant_payout_lines ADD COLUMN IF NOT EXISTS source_kind TEXT",
    "ALTER TABLE merchant_payout_lines ADD COLUMN IF NOT EXISTS source_id UUID",
    "CREATE INDEX IF NOT EXISTS ix_merchant_payout_lines_source ON merchant_payout_lines(source_kind, source_id)",
    "ALTER TABLE online_payments ADD COLUMN IF NOT EXISTS merchant_payment_id TEXT",
]

# Drops only what 415 added. online_payments belongs to 403 and stays.
DOWNGRADE_415: list[str] = [
    "DROP TABLE IF EXISTS merchant_payout_lines",
    "DROP TABLE IF EXISTS merchant_payouts",
    "ALTER TABLE online_payments DROP COLUMN IF EXISTS merchant_payment_id",
]
