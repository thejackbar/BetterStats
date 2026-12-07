"""Player payments report (migration 404): the one copy of its DDL.

Alembic's 404 and the ``main.py`` lifespan both run ``STATEMENTS``, so every statement is idempotent.

``online_payments`` already says WHAT a card checkout was for. The report also needs what the provider
actually collected, the provider's own reference, and the merchant fee the processor took:

``paid_amount``         what the provider reported collected, set once when the row is claimed paid.
``merchant_reference``  the Stripe payment intent or the Square order id.
``merchant_fee``        the processing fee, read from Stripe's balance transaction or Square's payment. NULL
                        means "not known yet", never zero: a fee that has not been read is shown as pending.
``fee_checked_at`` / ``fee_attempts``  pace the read-back so a fee that is slow to appear is retried a few
                        times and then left alone.
"""

STATEMENTS: list[str] = [
    "ALTER TABLE online_payments ADD COLUMN IF NOT EXISTS paid_amount NUMERIC(10,2)",
    "ALTER TABLE online_payments ADD COLUMN IF NOT EXISTS merchant_reference TEXT",
    "ALTER TABLE online_payments ADD COLUMN IF NOT EXISTS merchant_fee NUMERIC(10,2)",
    "ALTER TABLE online_payments ADD COLUMN IF NOT EXISTS fee_checked_at TIMESTAMPTZ",
    "ALTER TABLE online_payments ADD COLUMN IF NOT EXISTS fee_attempts INTEGER NOT NULL DEFAULT 0",
    # Rows paid before this release collected exactly what they planned.
    "UPDATE online_payments SET paid_amount = amount WHERE status = 'paid' AND paid_amount IS NULL",
]

# Drops only what 404 added. online_payments belongs to 403 and stays.
DOWNGRADE_404: list[str] = [
    "ALTER TABLE online_payments DROP COLUMN IF EXISTS fee_attempts",
    "ALTER TABLE online_payments DROP COLUMN IF EXISTS fee_checked_at",
    "ALTER TABLE online_payments DROP COLUMN IF EXISTS merchant_fee",
    "ALTER TABLE online_payments DROP COLUMN IF EXISTS merchant_reference",
    "ALTER TABLE online_payments DROP COLUMN IF EXISTS paid_amount",
]
