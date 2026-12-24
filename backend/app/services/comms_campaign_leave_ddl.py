"""Migration 431: a campaign can have a "Leave when" rule.

ONE copy of the DDL, run by alembic's 431 AND by the lifespan mirror in ``main.py``. Every statement is idempotent.

``comms_sequences.leave_segment_id`` is an optional saved segment. A club found in it is not enrolled, and a club
already in the campaign leaves at the next pass, before anything is sent to it. NULL (every campaign that exists
today) means no rule, so nothing changes for a running campaign. Like the entry and goal segments it has no foreign
key on purpose: a deleted segment must be noticed and reported by the engine (which then holds the campaign's sends),
not silently turned into "no rule" by a cascade.
"""
from __future__ import annotations

STATEMENTS: list[str] = [
    "ALTER TABLE comms_sequences ADD COLUMN IF NOT EXISTS leave_segment_id UUID",
]

DOWNGRADE: list[str] = [
    "ALTER TABLE comms_sequences DROP COLUMN IF EXISTS leave_segment_id",
]
