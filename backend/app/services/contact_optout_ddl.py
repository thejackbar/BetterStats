"""Migration 422: who asked a contact to be taken off BetterCricket's emails, and why.

ONE copy of the DDL, run by alembic's 422 AND by the lifespan mirror in ``main.py``. Every statement is
idempotent because the lifespan re-runs the whole list on every boot.

``comms_contacts.unsubscribe_reason`` / ``unsubscribed_by``
    Recorded when a super admin opts a set of contacts out on a club's behalf ("the committee asked not to
    be emailed"). The link in an email sets neither: a person who clicks it needs no explanation. A person
    who is later subscribed again has both cleared.
"""
from __future__ import annotations

STATEMENTS: list[str] = [
    "ALTER TABLE comms_contacts ADD COLUMN IF NOT EXISTS unsubscribe_reason TEXT",
    "ALTER TABLE comms_contacts ADD COLUMN IF NOT EXISTS unsubscribed_by TEXT",
]

DOWNGRADE: list[str] = [
    "ALTER TABLE comms_contacts DROP COLUMN IF EXISTS unsubscribed_by",
    "ALTER TABLE comms_contacts DROP COLUMN IF EXISTS unsubscribe_reason",
]
