"""BetterAssociation is open only to nominated super admins, per workspace,
against a real Postgres.

Runs the SHIPPED route bodies: POST /auth/switch-club, /auth/me (_build_me),
get_current_club (so every workspace route), the Super Admin workspace list and
create, and the new /club-admin/super/association-access routes. Three super
admins (ANNA, BEN, CARL), two workspaces (WASTCA, PSWL), one ordinary club.

Run:  DATABASE_URL=postgresql+asyncpg://postgres@/access_verify?host=/var/tmp/pgassoc/sock&port=5544 \\
      python verification/verify_association_access.py
A control run on the commit before this change reports the new checks as FAIL
without crashing (every super admin could open every workspace).
"""
from __future__ import annotations

import asyncio
import os
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("SECRET_KEY", "verify-secret-key-for-tests-only")

from fastapi import HTTPException  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402

from app.models.db import Base, ClubMembership, Organisation, User  # noqa: E402
from app.routers import auth as auth_router  # noqa: E402
from app.routers import club_admin as ca  # noqa: E402

try:
    from app.services.association_access_ddl import STATEMENTS as ACCESS_DDL  # noqa: E402
except Exception:  # the control commit has none
    ACCESS_DDL = []

engine = create_async_engine(os.environ["DATABASE_URL"], echo=False)
Session = async_sessionmaker(engine, expire_on_commit=False)
PASS = FAIL = 0


def check(label, got, want=True):
    global PASS, FAIL
    if got == want:
        PASS += 1
        print(f"  ok   {label}")
    else:
        FAIL += 1
        print(f"  FAIL {label}: got {got!r}, want {want!r}")


def g(d, *path, default=None):
    for k in path:
        try:
            d = d[k]
        except (KeyError, IndexError, TypeError):
            return default
    return d


async def attempt(label, make):
    global FAIL
    try:
        return await make()
    except Exception as exc:  # noqa: BLE001
        FAIL += 1
        print(f"  FAIL {label}: raised {type(exc).__name__}: {str(exc)[:200]}")
        return None


async def status_of(make):
    try:
        await make()
    except HTTPException as e:
        return e.status_code
    except Exception as e:  # noqa: BLE001
        return f"raised {type(e).__name__}: {str(e)[:120]}"
    return 200


async def setup():
    async with engine.begin() as conn:
        await conn.execute(text("DROP SCHEMA public CASCADE"))
        await conn.execute(text("CREATE SCHEMA public"))
        await conn.run_sync(Base.metadata.create_all)
        await conn.execute(text("ALTER TABLE organisations ADD COLUMN IF NOT EXISTS workspace_kind TEXT"))
        for stmt in ACCESS_DDL + ACCESS_DDL:  # the lifespan re-runs it on every boot: idempotent
            await conn.execute(text(stmt))


async def make_org(db, name, kind):
    oid = uuid.uuid4()
    await db.execute(text(
        "INSERT INTO organisations (id, name, short_name, is_active, workspace_kind, module_overrides, tier, "
        "subscription_status) VALUES (:id, :n, :n, :a, :k, '[\"socials\"]', 'good', 'active')"),
        {"id": oid, "n": name, "k": kind, "a": kind is None})
    await db.commit()
    return oid


async def make_user(db, name, club_id, role):
    u = User(id=uuid.uuid4(), username=name.lower(), display_name=name, password_hash="x")
    db.add(u)
    await db.flush()
    db.add(ClubMembership(id=uuid.uuid4(), club_id=club_id, user_id=u.id, role=role))
    await db.commit()
    return u


async def acting(db, user):
    """Which organisation every club-scoped route would serve this user."""
    await db.refresh(user)
    club = await get_club(db, user)
    return club


async def get_club(db, user):
    try:
        c = await auth_router.get_current_club(current_user=user, db=db)
        return str(c.id)
    except HTTPException as e:
        return f"http {e.status_code}"


async def main():
    await setup()
    async with Session() as db:
        home = await make_org(db, "Better HQ", None)
        club = await make_org(db, "Alpha Cricket Club", None)
        wastca = await make_org(db, "WASTCA", "association")
        pswl = await make_org(db, "PSWL", "association")
        anna = await make_user(db, "Anna", home, "super_admin")
        ben = await make_user(db, "Ben", home, "super_admin")
        carl = await make_user(db, "Carl", home, "super_admin")
        clubber = await make_user(db, "Dee", club, "club_admin")
        Switch = auth_router.SwitchClubRequest
        Access = getattr(ca, "AssociationAccessSet", None)
        has_routes = Access is not None and hasattr(ca, "set_association_access")

        print("\n[default] nobody is on the list")
        check("the table exists", (await db.execute(text("SELECT to_regclass('public.association_access')"))).scalar() is not None)
        check("switching into a workspace is refused (403)",
              await status_of(lambda: auth_router.switch_club(Switch(club_id=str(wastca)), anna, db)), 403)
        await db.execute(text("UPDATE users SET active_club_id = :w WHERE id = :u"), {"w": wastca, "u": anna.id})
        await db.commit()
        check("a stale switch into a workspace is scoped back home", await acting(db, anna), str(home))
        me = await attempt("me", lambda: auth_router._build_me(anna, db))
        check("/me says no workspaces", g(me, "association_workspace_ids"), [])
        check("/me is not acting as the workspace", (g(me, "club_id"), g(me, "workspace_kind")), (str(home), None))
        check("a super admin still switches into an ordinary club",
              await status_of(lambda: auth_router.switch_club(Switch(club_id=str(club)), anna, db)), 200)
        check("and acts as it", await acting(db, anna), str(club))

        print("\n[set] Super Admin → Users → Set BetterAssociation users")
        rows = await attempt("list", lambda: ca.list_association_access(anna, db)) if has_routes else None
        check("every super admin is listed, club admins are not",
              sorted(u["display_name"] for u in g(rows, "users", default=[])), ["Anna", "Ben", "Carl"])
        check("both workspaces can be chosen", sorted(w["name"] for w in g(rows, "workspaces", default=[])), ["PSWL", "WASTCA"])
        out = await attempt("set Ben", lambda: ca.set_association_access(str(ben.id), Access(workspace_ids=[str(wastca)]), anna, db)) if has_routes else None
        check("Ben gets WASTCA", g(out, "workspace_ids"), [str(wastca)])
        check("Ben may now switch into WASTCA",
              await status_of(lambda: auth_router.switch_club(Switch(club_id=str(wastca)), ben, db)), 200)
        check("and every workspace route is scoped to it", await acting(db, ben), str(wastca))
        me_b = await attempt("me ben", lambda: auth_router._build_me(ben, db))
        check("/me lists his workspace", g(me_b, "association_workspace_ids"), [str(wastca)])
        check("but not PSWL (403)", await status_of(lambda: auth_router.switch_club(Switch(club_id=str(pswl)), ben, db)), 403)
        check("Anna is still not on it (403)",
              await status_of(lambda: auth_router.switch_club(Switch(club_id=str(wastca)), anna, db)), 403)
        check("a club admin cannot be nominated (422)",
              await status_of(lambda: ca.set_association_access(str(clubber.id), Access(workspace_ids=[str(wastca)]), anna, db)) if has_routes else None, 422)
        check("an ordinary club is not a workspace (422)",
              await status_of(lambda: ca.set_association_access(str(carl.id), Access(workspace_ids=[str(club)]), anna, db)) if has_routes else None, 422)
        check("a refused set grants nothing",
              (await db.execute(text("SELECT COUNT(*) FROM association_access WHERE user_id = :u"), {"u": carl.id})).scalar() if ACCESS_DDL else None, 0)

        print("\n[workspace list] every workspace shown, opening only where listed")
        wl = await attempt("list workspaces", lambda: ca.list_association_workspaces(ben, db))
        check("Ben can open WASTCA, not PSWL",
              {w["name"]: w.get("can_open") for w in g(wl, "workspaces", default=[])}, {"PSWL": False, "WASTCA": True})
        made = await attempt("Carl creates one", lambda: ca.create_association_workspace(
            ca.AssociationWorkspaceCreate(name="Country Socials"), carl, db))
        check("whoever creates a workspace is put on its list", g(made, "can_open"), True)
        me_c = await attempt("me carl", lambda: auth_router._build_me(carl, db))
        check("and /me lists it", g(me_c, "association_workspace_ids"), [g(made, "id")])

        print("\n[revoke] taking someone off keeps the record")
        out = await attempt("revoke Ben", lambda: ca.set_association_access(str(ben.id), Access(workspace_ids=[]), anna, db)) if has_routes else None
        check("Ben has none", g(out, "workspace_ids"), [])
        check("he is scoped home on his next request, mid-switch", await acting(db, ben), str(home))
        kept = (await db.execute(text(
            "SELECT COUNT(*), COUNT(revoked_at), MAX(revoked_by::text) FROM association_access WHERE user_id = :u"), {"u": ben.id})).one() if ACCESS_DDL else None
        check("the grant row is kept, marked revoked by Anna", tuple(kept) if kept else None, (1, 1, str(anna.id)))
        await attempt("grant again", lambda: ca.set_association_access(str(ben.id), Access(workspace_ids=[str(wastca), str(pswl)]), anna, db)) if has_routes else None
        again = (await db.execute(text(
            "SELECT COUNT(*), COUNT(*) FILTER (WHERE revoked_at IS NULL) FROM association_access WHERE user_id = :u"), {"u": ben.id})).one() if ACCESS_DDL else None
        check("granting again writes fresh rows beside the old one", tuple(again) if again else None, (3, 2))
        await attempt("set the same again", lambda: ca.set_association_access(str(ben.id), Access(workspace_ids=[str(wastca), str(pswl)]), anna, db)) if has_routes else None
        same = (await db.execute(text("SELECT COUNT(*) FROM association_access WHERE user_id = :u"), {"u": ben.id})).scalar() if ACCESS_DDL else None
        check("setting the same list again changes nothing", same, 3)
        check("a club admin cannot read the list",
              await status_of(lambda: auth_router.require_super_admin(clubber, db)), 403)

    print(f"\n{PASS} passed, {FAIL} failed")
    await engine.dispose()
    sys.exit(1 if FAIL else 0)


asyncio.run(main())
