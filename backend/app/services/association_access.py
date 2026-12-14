"""BetterAssociation access: only the super admins Better nominates, and only
for the workspaces chosen for each of them (table association_access, migration
421, services/association_access_ddl.py).

The gate sits where a super admin acts as another organisation
(routers/auth.effective_club_id) and at the switch itself
(POST /auth/switch-club), so every workspace route is covered at once: a super
admin without a live grant for a workspace is scoped back to their own club.
It fails closed: no row, a revoked row, or a lookup that cannot answer means no
access.
"""
from __future__ import annotations

import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


async def is_workspace(db: AsyncSession, org_id) -> bool:
    """True when the organisation is an association workspace. Reads the one
    column so the session never holds an Organisation without its eager-loaded
    subscriptions (routers/auth._build_me relies on loading it fresh)."""
    kind = (await db.execute(
        text("SELECT workspace_kind FROM organisations WHERE id = CAST(:o AS uuid)"), {"o": str(org_id)},
    )).scalar()
    return kind == "association"


async def has_access(db: AsyncSession, user_id, org_id) -> bool:
    row = (await db.execute(text("""
        SELECT 1 FROM association_access
        WHERE user_id = CAST(:u AS uuid) AND organisation_id = CAST(:o AS uuid) AND revoked_at IS NULL
        LIMIT 1
    """), {"u": str(user_id), "o": str(org_id)})).first()
    return row is not None


async def may_act_in(db: AsyncSession, user_id, org_id) -> bool:
    """A super admin may act as any club; an association workspace only with a grant."""
    if not await is_workspace(db, org_id):
        return True
    return await has_access(db, user_id, org_id)


async def workspace_ids_for(db: AsyncSession, user_id) -> list[str]:
    # The football app shares /auth/me but never runs this module's DDL: no table, no workspaces.
    if (await db.execute(text("SELECT to_regclass('public.association_access')"))).scalar() is None:
        return []
    rows = (await db.execute(text("""
        SELECT a.organisation_id FROM association_access a
        JOIN organisations o ON o.id = a.organisation_id
        WHERE a.user_id = CAST(:u AS uuid) AND a.revoked_at IS NULL
          AND o.workspace_kind = 'association' AND o.archived_at IS NULL
        ORDER BY o.name
    """), {"u": str(user_id)})).scalars().all()
    return [str(r) for r in rows]


async def grant(db: AsyncSession, user_id, org_id, by) -> None:
    await db.execute(text("""
        INSERT INTO association_access (id, user_id, organisation_id, granted_at, granted_by)
        SELECT CAST(:id AS uuid), CAST(:u AS uuid), CAST(:o AS uuid), NOW(), CAST(:by AS uuid)
        WHERE NOT EXISTS (
            SELECT 1 FROM association_access
            WHERE user_id = CAST(:u AS uuid) AND organisation_id = CAST(:o AS uuid) AND revoked_at IS NULL
        )
    """), {"id": str(uuid.uuid4()), "u": str(user_id), "o": str(org_id), "by": str(by) if by else None})


async def revoke(db: AsyncSession, user_id, org_id, by) -> None:
    await db.execute(text("""
        UPDATE association_access SET revoked_at = NOW(), revoked_by = CAST(:by AS uuid)
        WHERE user_id = CAST(:u AS uuid) AND organisation_id = CAST(:o AS uuid) AND revoked_at IS NULL
    """), {"u": str(user_id), "o": str(org_id), "by": str(by) if by else None})
