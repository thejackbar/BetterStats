"""The DDL behind splitting an event registration into adults and kids (migration 407), in ONE place.

Alembic and ``main.py``'s lifespan both run ``STATEMENTS``, in order, so the two
copies cannot drift. The lifespan re-runs the list on every boot, so every
statement is idempotent.

``event_registrations.adults`` / ``event_registrations.kids``
    How many of the registration's people are adults and how many are kids. When
    either is set, ``quantity`` is their sum, so capacity and price keep reading
    ``quantity`` as before. Both stay NULL on registrations taken before the split:
    the old form only asked for a total, so the code does not guess the mix.
"""

STATEMENTS: list[str] = [
    "ALTER TABLE event_registrations ADD COLUMN IF NOT EXISTS adults INTEGER",
    "ALTER TABLE event_registrations ADD COLUMN IF NOT EXISTS kids INTEGER",
]

DOWNGRADE: list[str] = [
    "ALTER TABLE event_registrations DROP COLUMN IF EXISTS kids",
    "ALTER TABLE event_registrations DROP COLUMN IF EXISTS adults",
]
