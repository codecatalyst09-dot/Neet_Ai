from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import select

from app.core.config import get_settings
from app.core.limits import FailedLogins, rate_limit
from app.core.security import COOKIE, DB, CurrentUser, create_token, verify_password
from app.models import User
from app.models.base import utcnow
from app.schemas.api import LoginIn, ProfileIn

router = APIRouter(prefix="/api/auth", tags=["auth"])


def user_out(u: User) -> dict:
    p = u.profile
    return {
        "id": str(u.id), "email": u.email, "role": u.role, "full_name": p.full_name if p else "",
        "target_year": p.target_year if p else None, "target_score": p.target_score if p else None,
    }  # fmt: skip


@router.post("/login", dependencies=[Depends(rate_limit("login", 120, 300))])
def login(body: LoginIn, request: Request, response: Response, db: DB) -> dict:
    """Signs in one of the two configured accounts and sets an httpOnly session cookie."""
    FailedLogins.check(request, body.email)
    user = db.scalar(select(User).where(User.email == body.email.strip().lower(), User.deleted_at.is_(None)))
    if not verify_password(body.password, user.password_hash if user else None) or not user.is_active:
        FailedLogins.record(request, body.email)
        raise HTTPException(401, "The email or password is not correct")
    user.last_login_at = utcnow()
    db.commit()
    s = get_settings()
    response.set_cookie(
        COOKIE, create_token(user), max_age=s.session_hours * 3600, httponly=True, samesite="lax", secure=s.is_production, path="/"
    )
    return user_out(user)


@router.post("/logout", status_code=204)
def logout(response: Response) -> None:
    response.delete_cookie(COOKIE, path="/")


@router.get("/me")
def me(user: CurrentUser) -> dict:
    return user_out(user)


@router.patch("/me")
def update_me(body: ProfileIn, user: CurrentUser, db: DB) -> dict:
    for k, v in body.model_dump(exclude_unset=True).items():
        if k == "full_name" and v is None:
            continue
        setattr(user.profile, k, v)
    db.commit()
    return user_out(user)
