from collections.abc import Callable

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import select

from app.core.config import get_settings
from app.core.limits import FailedLogins, rate_limit
from app.core.security import COOKIE, DB, CurrentUser, create_token, verify_password
from app.models import User
from app.models.base import utcnow
from app.schemas.api import LoginIn, NeonIn, PasswordIn, ProfileIn, SignupIn
from app.services import accounts, neon_auth

router = APIRouter(prefix="/api/auth", tags=["auth"])


def user_out(u: User) -> dict:
    p = u.profile
    return {
        "id": str(u.id), "email": u.email, "role": u.role, "full_name": p.full_name if p else "",
        "target_year": p.target_year if p else None, "target_score": p.target_score if p else None,
        "has_password": u.password_hash is not None, "verified": u.neon_sub is not None,
    }  # fmt: skip


def _start_session(response: Response, user: User) -> None:
    s = get_settings()
    response.set_cookie(
        COOKIE, create_token(user), max_age=s.session_hours * 3600, httponly=True, samesite="lax", secure=s.is_production, path="/"
    )


# These count by address, and a whole school can share one. Wrong passwords have their own, much lower limits: see FailedLogins.
def _limit(name: str, limit: Callable[[], int], window: int) -> list:
    return [Depends(rate_limit(name, limit, window, by_address=True))]


@router.get("/options")
def options() -> dict:
    """Which ways to sign in work on this server, so the pages offer only those."""
    return {"neon": bool(get_settings().neon_auth_base_url)}


@router.post("/login", dependencies=_limit("login", lambda: get_settings().signins_per_address, 300))
def login(body: LoginIn, request: Request, response: Response, db: DB) -> dict:
    """Signs in with an email and password and sets an httpOnly session cookie."""
    FailedLogins.check(request, body.email)
    user = db.scalar(select(User).where(User.email == body.email.strip().lower(), User.deleted_at.is_(None)))
    if not verify_password(body.password, user.password_hash if user else None) or not user.is_active:
        # An account that lives in Neon Auth has no password here. The page asks Neon next, which counts the wrong ones itself.
        if not (get_settings().neon_auth_base_url and (user is None or user.password_hash is None)):
            FailedLogins.record(request, body.email)
        raise HTTPException(401, "The email or password is not correct")
    user.last_login_at = utcnow()
    user.sign_in_method = "password"
    db.commit()
    _start_session(response, user)
    return user_out(user)


@router.post("/logout", status_code=204)
def logout(response: Response) -> None:
    response.delete_cookie(COOKIE, path="/")


@router.post("/signup", status_code=201, dependencies=_limit("signup", lambda: get_settings().signups_per_address, 3600))
def signup(body: SignupIn, response: Response, db: DB) -> dict:
    """Creates a student account and signs it in. Closed where Neon Auth is set up, because nothing here checks the address."""
    if get_settings().neon_auth_base_url:
        raise HTTPException(409, "Create your account on the sign-up page, which sends a code to your email.")
    user = accounts.sign_up(db, body.full_name.strip() or body.email, body.email, body.password)
    _start_session(response, user)
    return user_out(user)


@router.post("/neon", dependencies=_limit("neon", lambda: get_settings().signins_per_address, 300))
def neon(body: NeonIn, response: Response, db: DB) -> dict:
    """Opens our session for someone who has just signed in through Neon Auth, with a mailed code, a password or Google."""
    if not get_settings().neon_auth_base_url:
        raise HTTPException(404, "Neon Auth is not set up on this server")
    user = accounts.with_neon(db, neon_auth.read(body.token), body.new_password, body.method)
    _start_session(response, user)
    return user_out(user)


# ------------------------------------------------------------------ the signed-in account


@router.get("/me")
def me(user: CurrentUser) -> dict:
    return user_out(user)


@router.post("/password")
def password(body: PasswordIn, request: Request, response: Response, user: CurrentUser, db: DB) -> dict:
    """Changes the password of an account that does not use Neon Auth. Every other device is signed out."""
    FailedLogins.check(request, user.email)
    try:
        accounts.change_password(db, user, body.current, body.password)
    except accounts.AccountError as e:
        if e.status == 400:
            FailedLogins.record(request, user.email)
        raise
    _start_session(response, user)
    return user_out(user)


@router.patch("/me")
def update_me(body: ProfileIn, user: CurrentUser, db: DB) -> dict:
    for k, v in body.model_dump(exclude_unset=True).items():
        if k == "full_name" and v is None:
            continue
        setattr(user.profile, k, v)
    db.commit()
    return user_out(user)
