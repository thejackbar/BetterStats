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

from fastapi import BackgroundTasks, HTTPException, Response  # noqa: E402
from starlette.requests import Request  # noqa: E402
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
        # audit_logs is a raw-SQL lifespan table (main.py), copied column for column.
        await conn.execute(text(
            "CREATE TABLE IF NOT EXISTS audit_logs (id SERIAL PRIMARY KEY, created_at TIMESTAMPTZ DEFAULT NOW(), "
            "org_id UUID NOT NULL, user_id UUID, action TEXT NOT NULL, target_type TEXT, target_id TEXT, "
            "details JSONB DEFAULT '{}')"))
        from app.services.club_link_ddl import STATEMENTS as LINK_DDL
        for stmt in LINK_DDL:
            await conn.execute(text(stmt))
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
        made_id = g(made, "id", default=str(uuid.uuid4()))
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

        print("\n[association users] invited like a club colleague, BetterAssociation only")
        Create = getattr(ca, "AssociationUserCreate", None)
        make = getattr(ca, "create_association_user", None)
        new = await attempt("invite", lambda: make(Create(username="Eve.Assoc", display_name="Eve", email="eve@example.com",
                                                          workspace_ids=[str(pswl), str(wastca)]), BackgroundTasks(), anna, db)) if make else None
        check("the invite link comes back to the super admin", "/login?invite=" in (g(new, "invite_link") or ""))
        check("and whether email is live", isinstance(g(new, "email_live"), bool))
        check("she holds both workspaces", sorted(g(new, "workspace_ids", default=[])), sorted([str(wastca), str(pswl)]))
        check("listed as a BetterAssociation user, invite pending", (g(new, "kind"), g(new, "invite_pending")), ("association", True))
        eve_id = g(new, "id")
        row = (await db.execute(text(
            "SELECT u.password_hash IS NULL, u.invite_token IS NOT NULL, cm.club_id::text, cm.role "
            "FROM users u JOIN club_memberships cm ON cm.user_id = u.id WHERE u.username = 'eve.assoc'"))).first()
        check("no password set, an invite token, a club_admin row on the first workspace ticked",
              tuple(row) if row else None, (True, True, str(pswl), "club_admin"))
        check("a taken username is refused (409)", await status_of(lambda: make(Create(username="eve.assoc", email="x@example.com",
              workspace_ids=[str(wastca)]), BackgroundTasks(), anna, db)) if make else None, 409)
        check("no workspace is refused (422)", await status_of(lambda: make(Create(username="nobody", email="n@example.com",
              workspace_ids=[]), BackgroundTasks(), anna, db)) if make else None, 422)
        check("a club is not a workspace (422)", await status_of(lambda: make(Create(username="nobody", email="n@example.com",
              workspace_ids=[str(club)]), BackgroundTasks(), anna, db)) if make else None, 422)
        check("a bad email is refused (422)", await status_of(lambda: make(Create(username="nobody", email="nope",
              workspace_ids=[str(wastca)]), BackgroundTasks(), anna, db)) if make else None, 422)
        check("only a super admin may invite one (403 for a club admin)",
              await status_of(lambda: auth_router.require_super_admin(clubber, db)), 403)

        # She accepts the invite (sets a password) and logs in.
        await db.execute(text("UPDATE users SET password_hash = :h, invite_token = NULL WHERE username = 'eve.assoc'"),
                         {"h": auth_router._hash_password("a-long-enough-password")})
        await db.commit()
        eve = await db.get(User, uuid.UUID(eve_id)) if eve_id else None
        req = Request({"type": "http", "method": "POST", "path": "/auth/login", "headers": [], "client": ("1.2.3.4", 1)})
        logged = await attempt("login", lambda: auth_router.login(auth_router.LoginRequest(username="eve.assoc", password="a-long-enough-password"), Response(), req, db)) if eve else None
        check("she can log in although a workspace is never is_active", g(logged, "association_user") if logged else bool(logged), True)
        if eve is not None:
            await db.refresh(eve)
        me_e = await attempt("me eve", lambda: auth_router._build_me(eve, db)) if eve else None
        check("/me: she lands in her home workspace", (g(me_e, "club_id"), g(me_e, "workspace_kind")), (str(pswl), "association"))
        check("/me: both workspaces for the picker, by name",
              [w["name"] for w in g(me_e, "association_workspaces", default=[])], ["PSWL", "WASTCA"])
        check("/me: not locked, and no club switcher", (g(me_e, "association_locked"), g(me_e, "can_switch_clubs")), (False, False))
        check("every workspace route serves her home workspace", await acting(db, eve) if eve else None, str(pswl))
        check("she switches to her other workspace",
              await status_of(lambda: auth_router.switch_club(Switch(club_id=str(wastca)), eve, db)) if eve else None, 200)
        check("and works there", await acting(db, eve) if eve else None, str(wastca))
        check("she cannot switch into a club (403)",
              await status_of(lambda: auth_router.switch_club(Switch(club_id=str(club)), eve, db)) if eve else None, 403)
        check("nor a workspace she does not hold (403)",
              await status_of(lambda: auth_router.switch_club(Switch(club_id=str(made_id)), eve, db)) if eve else None, 403)
        lst = await attempt("list", lambda: ca.list_association_access(anna, db))
        check("the Users panel lists her with the BetterAssociation users",
              [(u.get("display_name"), u.get("kind")) for u in g(lst, "users", default=[]) if u.get("kind") == "association"], [("Eve", "association")])

        await attempt("take WASTCA off", lambda: ca.set_association_access(eve_id, Access(workspace_ids=[str(pswl)]), anna, db)) if eve_id else None
        check("taken off the workspace she is in, she is moved to the one she holds", await acting(db, eve) if eve else None, str(pswl))
        await attempt("take everything off", lambda: ca.set_association_access(eve_id, Access(workspace_ids=[]), anna, db)) if eve_id else None
        check("with nothing left, every route refuses her (403)", await acting(db, eve) if eve else None, "http 403")
        me_x = await attempt("me locked", lambda: auth_router._build_me(eve, db)) if eve else None
        check("/me says she is locked out, and is not scoped to her old workspace",
              (g(me_x, "association_locked"), g(me_x, "club_id")), (True, None))
        from app.auth.modules import require_module
        check("the module gate refuses her too",
              await status_of(lambda: require_module("socials")(current_user=eve, db=db)) if eve else None, 403)
        await attempt("give one back", lambda: ca.set_association_access(eve_id, Access(workspace_ids=[str(wastca)]), anna, db)) if eve_id else None
        check("given one back, she works there again", await acting(db, eve) if eve else None, str(wastca))
        check("an ordinary club admin's own club is untouched", await acting(db, clubber), str(club))

    print(f"\n{PASS} passed, {FAIL} failed")
    await engine.dispose()
    sys.exit(1 if FAIL else 0)


asyncio.run(main())
