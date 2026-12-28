from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Response, Request, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload
from pydantic import BaseModel
import bcrypt as _bcrypt
from jose import JWTError, jwt
from datetime import datetime, timedelta, timezone
import secrets
import uuid

from app.models.db import User, ClubMembership, Organisation, get_db
from app.auth.revenue_access import may_view_revenues
from app.config.settings import settings
from app.services import player_audit, junior_hiding
from app.services import access as access_service

router = APIRouter(prefix="/auth", tags=["auth"])


def _verify_password(plain: str, hashed: str) -> bool:
    return _bcrypt.checkpw(plain.encode(), hashed.encode())


def _hash_password(plain: str) -> str:
    return _bcrypt.hashpw(plain.encode(), _bcrypt.gensalt()).decode()

COOKIE_NAME = "bs_session"
MAX_FAILED_ATTEMPTS = 5
LOCKOUT_MINUTES = 15
# Mirrors club_admin.py's _PASSWORD_RESET_TOKEN_TTL_HOURS (the admin-triggered
# reset) — same token pair, same lifetime, different trigger.
PASSWORD_RESET_TOKEN_TTL_HOURS = 24


def create_session_token(user_id: str) -> str:
    """Mint a session JWT for a user id — no password check, so callers must
    already have established the right to log this user in (a verified
    password, or an equivalently-authorized flow like self-serve trial
    registration, routers/self_serve_trial.py). Not module-private: this is
    the one real "establish a session" primitive, reused wherever a user
    needs logging in without going through the login form."""
    expire = datetime.now(timezone.utc) + timedelta(minutes=settings.access_token_expire_minutes)
    return jwt.encode({"sub": user_id, "exp": expire}, settings.secret_key, algorithm=settings.algorithm)


def set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        max_age=settings.access_token_expire_minutes * 60,
        path="/",
    )


async def get_current_user(request: Request, db: AsyncSession = Depends(get_db)) -> User:
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=[settings.algorithm])
        user_id: str = payload.get("sub")
        if not user_id:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    except JWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")

    user = await db.get(User, uuid.UUID(user_id))
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    # Who is acting, for the audit trail's shared writers (see services/player_audit).
    player_audit.set_actor(user)
    return user


async def get_optional_user(request: Request, db: AsyncSession = Depends(get_db)) -> User | None:
    """Like get_current_user, but returns None instead of 401 when there's no
    valid session. For public endpoints that show more to a signed-in club admin
    (e.g. hidden grades stay visible in their own admin-side views)."""
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return None
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=[settings.algorithm])
        user_id = payload.get("sub")
        if not user_id:
            return None
    except JWTError:
        return None
    try:
        return await db.get(User, uuid.UUID(user_id))
    except (ValueError, TypeError):
        return None


async def user_can_view_org_private(db: AsyncSession, user: User | None, org_id) -> bool:
    """True if this user may see a club's non-public data (its own admins + Better
    staff). Used to decide whether to filter hidden grades from a public surface."""
    if user is None:
        return False
    res = await db.execute(
        select(ClubMembership).where(ClubMembership.user_id == user.id)
    )
    membership = res.scalar_one_or_none()
    if not membership:
        return False
    if membership.role == "super_admin":
        return True
    eff = await effective_club_id(db, membership, user)
    return eff is not None and str(eff) == str(org_id)


async def public_junior_hiding(
    db: AsyncSession, user: User | None, org_id, *, with_players: bool = True
):
    """What a club hides of its junior programme FROM THIS VIEWER.

    Inactive for a club's own admins and Better staff, who see the club whole,
    and for every club that has not switched ``hide_juniors`` on, which is
    nearly all of them. Callers pass ``.grade_ids`` to ``resolve_scope`` as
    ``hidden_grade_ids`` and ``.player_ids`` to the player-visibility helpers.
    """
    hiding = await junior_hiding.resolve(db, org_id, with_players=with_players)
    if not hiding.enabled:
        return hiding
    if await user_can_view_org_private(db, user, org_id):
        return junior_hiding.OFF
    return hiding


async def require_super_admin(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> User:
    result = await db.execute(
        select(ClubMembership).where(
            ClubMembership.user_id == current_user.id,
            ClubMembership.role == "super_admin",
        )
    )
    if not result.scalar_one_or_none():
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Super admin access required")
    return current_user


class SalesActor:
    """The current user + their membership role, for the Sales Workspace
    (routers/sales_workspace.py) — the one place in the app a non-super-admin
    role gets cross-club platform access, restricted to what they own
    (crm_deals.owner_user_id). A super_admin using the Workspace gets the
    unrestricted view; role is what the route handlers key their row-level
    filtering off, since there's no capability-boolean for "only my own
    rows" to reuse from auth/capabilities.py."""
    __slots__ = ("user", "role")

    def __init__(self, user: User, role: str):
        self.user = user
        self.role = role


async def require_sales_or_super(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> SalesActor:
    result = await db.execute(
        select(ClubMembership).where(ClubMembership.user_id == current_user.id)
    )
    membership = result.scalar_one_or_none()
    role = membership.role if membership else None
    if role not in ("super_admin", "sales"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Sales access required")
    return SalesActor(user=current_user, role=role)


async def require_self_serve_registration_enabled(db: AsyncSession = Depends(get_db)) -> None:
    """Route dependency for the *public* self-serve club trial registration
    flow (routers/public_self_serve.py — the /trial ad-campaign landing page
    and the website's "Request access" / "Get your club on BetterCricket"
    CTAs). 404s, not 403s, when the ``self_serve_registration_enabled``
    platform flag is off, so a disabled feature reads as "doesn't exist"
    rather than revealing a gated feature.

    This does NOT gate the internal Super Admin flow
    (routers/self_serve_trial.py) — that router depends on
    ``require_super_admin`` alone and always works for a super admin,
    checkbox or no checkbox. This flag is a feature-flag check, not an
    authorization check, which is why the public router pairs it with
    per-IP rate limits and bot guardrails rather than any auth dependency."""
    from app.services import platform_settings as ps
    if not await ps.get_self_serve_registration_enabled(db):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)


async def require_onboarding_wizard_enabled(db: AsyncSession = Depends(get_db)) -> None:
    """Route dependency for the club onboarding wizard. 404s when the
    ``onboarding_wizard_enabled`` platform flag is off. See
    ``require_self_serve_registration_enabled`` for the rationale."""
    from app.services import platform_settings as ps
    if not await ps.get_onboarding_wizard_enabled(db):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)


async def effective_club_id(db: AsyncSession, membership: ClubMembership | None, user: User) -> uuid.UUID | None:
    """The club a request is scoped to.

    Super admins are Better staff who manage every club, so they can "act as"
    any club via ``User.active_club_id`` (set through ``POST /auth/switch-club``).

    A club admin is pinned to the club on their membership, except that a Super
    Admin may have linked that club to others (services/club_links.py): then they
    can act in any club of the group, through the same column. The link is
    checked on every request, so unlinking, deactivating or archiving the club
    ends the switch at once and a stale ``active_club_id`` can never widen their
    reach. Every other role is always pinned to the membership's club.
    """
    if membership is None:
        return None
    active = getattr(user, "active_club_id", None)
    if membership.role != "super_admin":
        # A BetterAssociation user (their membership is on an association
        # workspace) works only in the workspaces they hold a live grant for,
        # and in none once they hold none (services/association_access.py).
        from app.services import association_access
        if await association_access.is_workspace(db, membership.club_id):
            return await association_access.member_scope(db, user.id, membership.club_id, active)
    if not active or active == membership.club_id:
        return membership.club_id
    if membership.role == "super_admin":
        # BetterAssociation is open only to the super admins nominated for that
        # workspace (services/association_access.py): anyone else is scoped back
        # to their own club, so a stale switch or a revoked grant ends at once.
        from app.services import association_access
        if not await association_access.may_act_in(db, user.id, active):
            return membership.club_id
        return active
    if membership.role == "club_admin":
        from app.services import club_links
        if await club_links.can_switch_to(db, membership.club_id, active):
            return active
    return membership.club_id


async def get_current_club(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Organisation:
    result = await db.execute(
        select(ClubMembership).where(ClubMembership.user_id == current_user.id)
    )
    membership = result.scalar_one_or_none()
    if not membership:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="No club membership found")
    eff_id = await effective_club_id(db, membership, current_user)
    if eff_id is None:
        # A BetterAssociation user who holds no workspace any more: nothing to
        # scope to, and never their home workspace by fallback.
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="You no longer have access to a BetterAssociation workspace.")
    acting_as_override = eff_id != membership.club_id
    # Eager-load per-module subscriptions so the entitlement gate enforces
    # read-time trial expiry exactly (see app/auth/modules.py).
    _opts = [selectinload(Organisation.module_subscriptions)]
    club = await db.get(Organisation, eff_id, options=_opts) if eff_id else None
    # A super admin acting as an archived club reads the same as a dangling
    # active_club_id below — archiving never removes the row, so the club-is-
    # None check alone can't catch it.
    if club is not None and acting_as_override and club.archived_at is not None:
        club = None
    # A dangling active_club_id (e.g. the acted-as club was deleted, or has
    # since been archived) falls back to the staff member's home membership
    # club rather than 403-ing them out or silently acting as an archived club.
    if club is None and acting_as_override:
        club = await db.get(Organisation, membership.club_id, options=_opts)
    if not club:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Club not found")
    return club


class LoginRequest(BaseModel):
    username: str
    password: str


class UserOut(BaseModel):
    id: uuid.UUID
    username: str | None
    display_name: str | None
    role: str | None = None

    class Config:
        from_attributes = True


@router.post("/login")
async def login(data: LoginRequest, response: Response, request: Request, db: AsyncSession = Depends(get_db)):
    from app.services import login_audit

    username = (data.username or "").lower()
    ip = login_audit.client_ip(request)
    user_agent = request.headers.get("user-agent")
    country = request.headers.get("cf-ipcountry")

    async def _log(success: bool, reason: str | None = None,
                   user_id=None, org_id=None) -> None:
        await login_audit.record_login_attempt(
            username=username, success=success, failure_reason=reason,
            user_id=user_id, org_id=org_id, ip=ip, user_agent=user_agent,
            country=country,
        )

    result = await db.execute(select(User).where(User.username == username))
    user = result.scalar_one_or_none()

    # Generic error — do not leak which field was wrong
    if not user or not user.password_hash:
        await _log(False, login_audit.REASON_UNKNOWN_USER)
        raise HTTPException(status_code=401, detail="Invalid username or password")

    now = datetime.now(timezone.utc)

    # Check lockout
    if user.locked_until and user.locked_until.replace(tzinfo=timezone.utc) > now:
        await _log(False, login_audit.REASON_LOCKED, user_id=user.id)
        raise HTTPException(status_code=429, detail="Account temporarily locked. Try again later.")

    if not _verify_password(data.password, user.password_hash):
        user.failed_login_count = (user.failed_login_count or 0) + 1
        if user.failed_login_count >= MAX_FAILED_ATTEMPTS:
            user.locked_until = now + timedelta(minutes=LOCKOUT_MINUTES)
        await db.commit()
        await _log(False, login_audit.REASON_BAD_PASSWORD, user_id=user.id)
        raise HTTPException(status_code=401, detail="Invalid username or password")

    # Check user has an active club membership (super_admin bypasses the is_active check)
    membership_res = await db.execute(
        select(ClubMembership).where(ClubMembership.user_id == user.id)
    )
    membership = membership_res.scalar_one_or_none()
    if not membership:
        await _log(False, login_audit.REASON_NO_MEMBERSHIP, user_id=user.id)
        raise HTTPException(status_code=403, detail="No club membership found")

    club = await db.get(Organisation, membership.club_id)
    # super_admin and sales both bypass the is_active check — neither is an
    # ordinary club admin logging into a subscribing club's own dashboard.
    # A 'sales' user's membership is pinned to the platform's designated
    # outreach org (see services/marketing_org.get_outreach_org), an internal
    # bookkeeping org that was never meant to be "activated" like a real
    # club, so gating their login on it would make provisioning a sales
    # account depend on an unrelated admin action.
    # A BetterAssociation user's home is an association workspace, which is
    # never is_active (it has no public site and never syncs). Whether they may
    # work in it is the grant check on every request (association_access).
    is_workspace_home = bool(club and getattr(club, "workspace_kind", None) == "association" and club.archived_at is None)
    if membership.role not in ("super_admin", "sales") and not is_workspace_home:
        if not club or not club.is_active:
            await _log(False, login_audit.REASON_CLUB_INACTIVE,
                       user_id=user.id, org_id=membership.club_id)
            raise HTTPException(status_code=403, detail="Club is not active")

    # Success — reset counters, update last login
    user.failed_login_count = 0
    user.locked_until = None
    user.last_login_at = now
    await db.commit()
    await _log(True, user_id=user.id, org_id=membership.club_id)

    token = create_session_token(str(user.id))
    set_session_cookie(response, token)

    return await _build_me(user, db)


@router.post("/logout")
async def logout(response: Response):
    response.delete_cookie(key=COOKIE_NAME, path="/")
    return {"status": "logged_out"}


class InviteAcceptRequest(BaseModel):
    password: str
    confirm_password: str


@router.get("/invite/{token}")
async def get_invite(token: str, db: AsyncSession = Depends(get_db)):
    """Public: resolve a club-user invite token (routers/club_admin.py's
    "Invite admin" — create_club_user) to the invited person's basic
    identity, so the accept-invite step on the login page can greet them by
    name before asking for a password. Generic "invalid or expired" on any
    failure — doesn't leak whether a token ever existed."""
    result = await db.execute(select(User).where(User.invite_token == token))
    user = result.scalar_one_or_none()
    if user is None or user.password_hash is not None:
        raise HTTPException(status_code=404, detail="This invite link is invalid or has already been used")
    expires = user.invite_token_expires_at
    if expires is not None:
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        if datetime.now(timezone.utc) > expires:
            raise HTTPException(
                status_code=410,
                detail="This invite link has expired — ask an admin at your club to invite you again",
            )

    membership_res = await db.execute(select(ClubMembership).where(ClubMembership.user_id == user.id))
    membership = membership_res.scalar_one_or_none()
    club = await db.get(Organisation, membership.club_id) if membership else None
    return {
        "username": user.username,
        "display_name": user.display_name,
        "club_name": club.name if club else None,
    }


@router.post("/invite/{token}/accept")
async def accept_invite(token: str, data: InviteAcceptRequest, response: Response, db: AsyncSession = Depends(get_db)):
    """Set the invited user's own password (the "first login must set a
    password" step) and log them in immediately — same session-minting
    primitive login() itself uses. Same password rule as self-serve trial
    registration (services/password_policy.py), so the two flows can never
    silently diverge."""
    from app.services import password_policy

    result = await db.execute(select(User).where(User.invite_token == token))
    user = result.scalar_one_or_none()
    if user is None or user.password_hash is not None:
        raise HTTPException(status_code=404, detail="This invite link is invalid or has already been used")
    expires = user.invite_token_expires_at
    if expires is not None:
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        if datetime.now(timezone.utc) > expires:
            raise HTTPException(
                status_code=410,
                detail="This invite link has expired — ask an admin at your club to invite you again",
            )

    errors = password_policy.password_errors(data.password, data.confirm_password)
    if errors:
        raise HTTPException(status_code=422, detail={"errors": errors})

    user.password_hash = _hash_password(data.password)
    user.invite_token = None
    user.invite_token_expires_at = None
    user.last_login_at = datetime.now(timezone.utc)
    await db.commit()

    token_value = create_session_token(str(user.id))
    set_session_cookie(response, token_value)
    return await _build_me(user, db)


class ForgotPasswordRequest(BaseModel):
    email: str


@router.post("/forgot-password")
async def forgot_password(
    data: ForgotPasswordRequest,
    background_tasks: BackgroundTasks,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Public, self-serve password reset request from the login page's
    "Forgot your password?" link — the self-serve mirror of
    routers/club_admin.py::send_password_reset_link (that one's admin-
    triggered on behalf of a user; this one the user triggers themselves).
    Reuses the exact same token pair (password_reset_token /
    password_reset_token_expires_at) and reset-accept flow.

    Always returns the same generic response regardless of whether the
    email matches an account, so this can't be used to enumerate registered
    addresses. users.email is not unique (migration 145 — club-user emails
    are format-validated only), so more than one account can share an
    email; every match gets its own token and its own email, each naming
    its own club, rather than guessing which one the caller meant."""
    from app.services import login_audit, rate_limit

    email = (data.email or "").strip().lower()
    generic = {"status": "sent"}
    if not email:
        return generic

    ip = login_audit.client_ip(request)
    rate_limit.enforce(f"forgot-password-ip:{ip}", limit=10, window_sec=3600)
    rate_limit.enforce(
        f"forgot-password-email:{email}", limit=3, window_sec=3600,
        detail="Too many reset requests for this address — try again later",
    )

    result = await db.execute(
        select(User).where(func.lower(User.email) == email, User.password_hash.isnot(None))
    )
    users = result.scalars().all()

    for user in users:
        membership_res = await db.execute(select(ClubMembership).where(ClubMembership.user_id == user.id))
        membership = membership_res.scalar_one_or_none()
        club = await db.get(Organisation, membership.club_id) if membership else None

        user.password_reset_token = secrets.token_urlsafe(32)
        user.password_reset_token_expires_at = (
            datetime.now(timezone.utc) + timedelta(hours=PASSWORD_RESET_TOKEN_TTL_HOURS)
        )
        await db.commit()

        from app.services.user_invite import send_self_password_reset_email
        reset_link = f"{settings.public_base_url}/login?reset={user.password_reset_token}"
        background_tasks.add_task(
            send_self_password_reset_email, email=user.email,
            display_name=user.display_name or user.username,
            club_name=club.name if club else "BetterCricket", link=reset_link,
        )

    return generic


class ResetPasswordAcceptRequest(BaseModel):
    password: str
    confirm_password: str


@router.get("/reset-password/{token}")
async def get_password_reset(token: str, db: AsyncSession = Depends(get_db)):
    """Public: resolve a club-admin "reset your password" token
    (routers/club_admin.py::send_password_reset_link) to the account's basic
    identity, so the reset step on the login page can greet them by name.
    Generic "invalid or expired" on any failure — doesn't leak whether a
    token ever existed. Unlike get_invite, doesn't care about password_hash —
    this is for an account that already has one."""
    result = await db.execute(select(User).where(User.password_reset_token == token))
    user = result.scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=404, detail="This reset link is invalid or has already been used")
    expires = user.password_reset_token_expires_at
    if expires is not None:
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        if datetime.now(timezone.utc) > expires:
            raise HTTPException(
                status_code=410,
                detail="This reset link has expired — ask an admin at your club to send a new one",
            )

    membership_res = await db.execute(select(ClubMembership).where(ClubMembership.user_id == user.id))
    membership = membership_res.scalar_one_or_none()
    club = await db.get(Organisation, membership.club_id) if membership else None
    return {
        "username": user.username,
        "display_name": user.display_name,
        "club_name": club.name if club else None,
    }


@router.post("/reset-password/{token}/accept")
async def accept_password_reset(token: str, data: ResetPasswordAcceptRequest, response: Response, db: AsyncSession = Depends(get_db)):
    """Set an existing club-admin's password from an admin-triggered reset
    link and log them in — same session-minting primitive login() and
    accept_invite() use. Same shared password rule as every other
    self-set-password flow (services/password_policy.py)."""
    from app.services import password_policy

    result = await db.execute(select(User).where(User.password_reset_token == token))
    user = result.scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=404, detail="This reset link is invalid or has already been used")
    expires = user.password_reset_token_expires_at
    if expires is not None:
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        if datetime.now(timezone.utc) > expires:
            raise HTTPException(
                status_code=410,
                detail="This reset link has expired — ask an admin at your club to send a new one",
            )

    errors = password_policy.password_errors(data.password, data.confirm_password)
    if errors:
        raise HTTPException(status_code=422, detail={"errors": errors})

    user.password_hash = _hash_password(data.password)
    user.password_reset_token = None
    user.password_reset_token_expires_at = None
    user.last_login_at = datetime.now(timezone.utc)
    await db.commit()

    token_value = create_session_token(str(user.id))
    set_session_cookie(response, token_value)
    return await _build_me(user, db)


async def _build_me(current_user: User, db: AsyncSession) -> dict:
    """The shared identity payload returned by /login, /me and /switch-club.

    For a super admin this resolves to whichever club they're currently acting
    as (``active_club_id``), and also carries the home-club + acting flags the
    frontend club switcher needs.
    """
    from app.auth.capabilities import effective_capabilities
    from app.auth.modules import entitlement_summary
    from app.services.marketing_org import org_is_outreach

    membership_res = await db.execute(
        select(ClubMembership).where(ClubMembership.user_id == current_user.id)
    )
    membership = membership_res.scalar_one_or_none()
    role = membership.role if membership else None
    caps = effective_capabilities(role, membership.capabilities if membership else None) if role else []

    # Loaded WITH the subscription rows. For a club admin at their own club this
    # is also the club entitlement_summary reads below, and a second db.get with
    # eager-load options returns this cached copy without loading them, which
    # skipped read-time trial expiry (an ended trial's module stayed listed until
    # the daily sweep). A linked club is loaded fresh below, so without this a
    # linked admin saw the correct, stricter plan and the club's own admin did not.
    home_club = await db.get(
        Organisation, membership.club_id,
        options=[selectinload(Organisation.module_subscriptions)],
    ) if membership else None
    eff_id = await effective_club_id(db, membership, current_user)
    acting_as_override = bool(membership) and eff_id != membership.club_id
    # Eager-load per-module subscriptions so entitlement_summary can return each
    # module's status / renewal / trial end (and apply read-time trial expiry).
    club = await db.get(
        Organisation, eff_id,
        options=[selectinload(Organisation.module_subscriptions)],
    ) if eff_id else None
    # A super admin acting as an archived club reads the same as a dangling
    # active_club_id below — the row still exists (archiving never deletes
    # it), so this can't be caught by the club-is-None check alone.
    if club is not None and acting_as_override and club.archived_at is not None:
        club = None
    # active_club_id may dangle (acted-as club deleted, or since archived) —
    # fall back to home.
    # A BetterAssociation user with no workspace left is scoped to nothing:
    # never fall back to their home workspace.
    association_locked = bool(membership) and eff_id is None
    if club is None and membership is not None and not association_locked:
        club = home_club
        eff_id = membership.club_id

    is_super = role == "super_admin"
    acting = bool(is_super and home_club and club and club.id != home_club.id)

    # Linked clubs (services/club_links.py): the clubs a Club Admin may work in
    # because a Super Admin linked their club to them, home club first. Empty
    # for everyone else, and for a club with no active link, which is what hides
    # the switcher in the admin app. Super admins have the full switcher instead.
    linked_clubs: list[dict] = []
    if role == "club_admin" and membership is not None:
        from app.services import club_links
        linked_clubs = await club_links.switchable_clubs(db, membership.club_id)
        for c in linked_clubs:
            c["is_current"] = c["id"] == str(eff_id)
    acting_linked = bool(
        role == "club_admin" and membership is not None and eff_id and eff_id != membership.club_id
    )
    # BetterAssociation: the workspaces this super admin was nominated for
    # (services/association_access.py). Empty for everyone else, which hides the module.
    # BetterAssociation: the workspaces this person may open
    # (services/association_access.py). A super admin's come from Users → Set
    # BetterAssociation users; a BetterAssociation user's are the workspaces they
    # were invited into. Empty for everyone else, which hides the module.
    from app.services import association_access
    association_user = bool(
        membership and role != "super_admin"
        and await association_access.is_workspace(db, membership.club_id)
    )
    association_workspaces: list[dict] = []
    if is_super or association_user:
        association_workspaces = await association_access.workspaces_for(db, current_user.id)
    association_workspace_ids = [w["id"] for w in association_workspaces]

    return {
        "id": str(current_user.id),
        "username": current_user.username,
        "display_name": current_user.display_name,
        "role": role,
        "club_id": str(eff_id) if eff_id else None,
        "club_slug": club.slug if club else None,
        "club_name": club.name if club else None,
        # 'association' for a BetterSocials-only workspace with no club behind it
        # (migration 392); the admin shell shows it only Posts and branding.
        "workspace_kind": getattr(club, "workspace_kind", None) if club else None,
        # True when acting as the BetterCricket marketing-outreach org (not a real
        # club), so the public club navbar can suppress its club links.
        "is_marketing_org": org_is_outreach(club),
        "capabilities": caps,
        # The capabilities above held at VIEW level only: the screens draw read only for
        # them and the server refuses a write (auth/capabilities.require_cap).
        "view_only_capabilities": (
            list(getattr(membership, "view_only_caps", None) or []) if role == "club_member" else []
        ),
        "entitlements": entitlement_summary(club, role),
        # Revenues is for named people, not every super admin (routers/revenues.py).
        "can_view_revenues": may_view_revenues(current_user.username, role),
        # Super-admin club-switch context. can_switch_clubs gates the UI switcher;
        # acting_as_club is true only while scoped to a club other than home.
        "can_switch_clubs": is_super,
        "home_club_id": str(membership.club_id) if membership else None,
        "home_club_name": home_club.name if home_club else None,
        "acting_as_club": acting,
        # Club Admin of linked clubs: the group they can switch between and
        # whether they are currently working in one other than their home club.
        "linked_clubs": linked_clubs,
        "can_switch_linked_clubs": bool(linked_clubs),
        "acting_as_linked_club": acting_linked,
        "association_workspace_ids": association_workspace_ids,
        "association_workspaces": association_workspaces,
        # A BetterAssociation user's login belongs to BetterAssociation alone;
        # association_locked is true once they hold no workspace.
        "association_user": association_user,
        "association_locked": association_user and association_locked,
        # The club's primary/owner admin gate: only the primary may request a paid
        # module subscription (any club_admin may request a trial). True for a super
        # admin so the UI never blocks them.
        "is_primary_admin": bool(is_super or (membership and getattr(membership, "is_primary_admin", False))),
        # "full" for everyone except a person a Primary Admin locked to one
        # module (services/access.py), who reads {"mode": "module", "module_key": ...}.
        "access": access_service.describe(
            await access_service.get_access(db, current_user.id, membership.club_id)
            if membership and role == "club_member" else None
        ),
    }


@router.get("/me")
async def me(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await _build_me(current_user, db)


class SwitchClubRequest(BaseModel):
    # None / omitted resets the super admin back to their home club.
    club_id: str | None = None


@router.post("/switch-club")
async def switch_club(
    data: SwitchClubRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Re-scope the whole admin app to another club.

    A super admin may pick any club. A club admin may pick a club a Super Admin
    has linked to their own (services/club_links.py), or their home club. The
    choice is persisted on the user row so every subsequent club-scoped request
    (and a page reload) resolves to the acted-as club until they switch again.
    """
    from app.services import club_links
    from app.services import association_access as association_access_mod

    result = await db.execute(
        select(ClubMembership).where(ClubMembership.user_id == current_user.id)
    )
    membership = result.scalar_one_or_none()
    if not membership or membership.role not in ("super_admin", "club_admin"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only club admins and super admins can switch clubs")
    is_super = membership.role == "super_admin"

    if not data.club_id:
        current_user.active_club_id = None
    else:
        try:
            target_id = uuid.UUID(data.club_id)
        except ValueError:
            raise HTTPException(status_code=422, detail="Invalid club id")
        if is_super:
            target = await db.get(Organisation, target_id)
            if not target:
                raise HTTPException(status_code=404, detail="Club not found")
            from app.services import association_access
            if not await association_access.may_act_in(db, current_user.id, target_id):
                raise HTTPException(
                    status_code=403,
                    detail="You are not on the BetterAssociation list for that workspace. A super admin can add you under Users.",
                )
        elif await association_access_mod.is_workspace(db, membership.club_id):
            # A BetterAssociation user moves between the workspaces they hold.
            if not await association_access_mod.has_access(db, current_user.id, target_id):
                raise HTTPException(status_code=403, detail="You do not have access to that workspace")
        elif target_id != membership.club_id and not await club_links.can_switch_to(db, membership.club_id, target_id):
            # One answer for "not linked", "inactive", "archived" and "no such
            # club", so this cannot be used to probe which clubs exist.
            raise HTTPException(status_code=403, detail="That club is not linked to yours")
        # Acting as the home club is just the cleared state — keep it NULL so
        # acting_as_club reads false.
        current_user.active_club_id = None if target_id == membership.club_id else target_id

    await db.commit()
    await db.refresh(current_user)
    return await _build_me(current_user, db)
