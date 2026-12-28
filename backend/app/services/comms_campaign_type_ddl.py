"""Migration 427: a campaign is Marketing or Service.

ONE copy of the DDL, run by alembic's 427 AND by the lifespan mirror in ``main.py``. Every statement is idempotent.

``comms_sequences.category`` says what a campaign is for, and so which send gate it uses:

  marketing  (default)  respects the marketing unsubscribe. Promotion is allowed in it.
  service               functional email about the person's own account or trial, with no promotion. It ignores the
                        marketing unsubscribe, and still stops for a bounce, a complaint, an exclusion, the global
                        suppression list and a person hidden at their own request.

Every campaign that exists today is Marketing, so nothing changes for a running campaign.
"""
from __future__ import annotations

STATEMENTS: list[str] = [
    "ALTER TABLE comms_sequences ADD COLUMN IF NOT EXISTS category TEXT NOT NULL DEFAULT 'marketing'",
]

DOWNGRADE: list[str] = [
    "ALTER TABLE comms_sequences DROP COLUMN IF EXISTS category",
]
