"""Migration 423: who was already in a campaign's entry segment at the start of the day.

ONE copy of the DDL, run by alembic's 423 AND by the lifespan mirror in ``main.py``. Every statement is idempotent.

A segment says who qualifies NOW, never when they started. "Only new clubs meeting the criteria" has to mean clubs that
started qualifying TODAY, so each entry segment of a draft, running or paused rolling campaign is recorded once a day,
just after local midnight. The clubs in that record were already qualifying before today and are left alone; anyone else
who qualifies is new today.
"""
from __future__ import annotations

STATEMENTS: list[str] = [
    """
    CREATE TABLE IF NOT EXISTS comms_entry_snapshots (
        segment_id  UUID NOT NULL REFERENCES comms_segments(id) ON DELETE CASCADE,
        tz          TEXT NOT NULL,
        day         DATE NOT NULL,
        taken_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        unit_keys   JSONB NOT NULL DEFAULT '[]',
        PRIMARY KEY (segment_id, tz, day)
    )
    """,
]

DOWNGRADE: list[str] = [
    "DROP TABLE IF EXISTS comms_entry_snapshots",
]
