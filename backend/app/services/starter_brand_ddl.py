"""The DDL behind a new club's starter brand (migration 417), in ONE place.

Alembic and ``main.py``'s lifespan both run ``STATEMENTS``, so the two copies cannot drift. The
lifespan re-runs the list on every boot, so every statement is idempotent.

``organisations.starter_brand``
    What ``services/starter_brand.apply_starter_brand`` put on a brand-new club: the crest address
    it wrote to ``logo_url``, the colours it wrote to ``theme_config`` and the Cricket Australia
    address the crest came from. NULL for every club it never touched. It is a record, not the
    brand itself: whether the club still shows the starter brand is worked out on read by comparing
    it with ``logo_url`` and ``theme_config``.
"""

STATEMENTS: list[str] = [
    "ALTER TABLE organisations ADD COLUMN IF NOT EXISTS starter_brand JSONB",
]

DOWNGRADE: list[str] = [
    "ALTER TABLE organisations DROP COLUMN IF EXISTS starter_brand",
]
