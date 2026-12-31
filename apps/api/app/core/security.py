import uuid
from datetime import timedelta
from typing import Annotated

import bcrypt
import jwt
from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import User, UserProfile
from app.models.base import utcnow

from .config import DEV_PASSWORDS, get_settings
from .db import get_db

COOKIE = "neet_session"
_DUMMY = bcrypt.hashpw(b"timing-equaliser", bcrypt.gensalt(10))


def hash_password(p: str) -> str:
    return bcrypt.hashpw(p.encode()[:72], bcrypt.gensalt(12)).decode()


def verify_password(p: str, hashed: str | None) -> bool:
    ok = bcrypt.checkpw(p.encode()[:72], hashed.encode() if hashed else _DUMMY)
    return ok and hashed is not None


def create_token(user: User) -> str:
    s = get_settings()
    now = utcnow()
    return jwt.encode(
        {"sub": str(user.id), "role": user.role, "v": user.session_version, "iat": now, "exp": now + timedelta(hours=s.session_hours), "aud": "neet-ai"},
        s.jwt_secret, algorithm="HS256",
    )  # fmt: skip


# "function": closed as soon as the reply is ready, not after a slow phone has downloaded it
DB = Annotated[Session, Depends(get_db, scope="function")]


def current_user(request: Request, db: DB) -> User:
    header = request.headers.get("authorization", "")
    token = header[7:] if header.lower().startswith("bearer ") else request.cookies.get(COOKIE)
    if not token:
        raise HTTPException(401, "Sign in to continue")
    try:
        claims = jwt.decode(token, get_settings().jwt_secret, algorithms=["HS256"], audience="neet-ai")
        user = db.get(User, uuid.UUID(claims["sub"]))
    except (jwt.PyJWTError, ValueError, KeyError) as e:
        raise HTTPException(401, "Your session has expired. Sign in again.") from e
    if user is None or not user.is_active or user.deleted_at:
        raise HTTPException(401, "This account is not active")
    if claims.get("v", 0) != user.session_version:
        raise HTTPException(401, "Your password was changed. Sign in again.")
    # Gives the connection back until the request itself runs. Nothing was changed, so nothing is saved.
    db.commit()
    return user


def current_admin(user: Annotated[User, Depends(current_user)]) -> User:
    if user.role != "admin":
        raise HTTPException(403, "Administrator access is required")
    return user


CurrentUser = Annotated[User, Depends(current_user)]
AdminUser = Annotated[User, Depends(current_admin)]


def seed_users(db: Session) -> None:
    """Keep the configured accounts in step with settings: the administrator, and a shared student where one is set."""
    s = get_settings()
    for email, password, role, name in (
        (s.student_email, s.student_password, "student", "Student"), (s.admin_email, s.admin_password, "admin", "Administrator"),
    ):  # fmt: skip
        user = db.scalar(select(User).where(User.email == email.lower()))
        if not password:  # production without a shared student: one copied from a computer must not keep its well-known password
            if user and any(verify_password(p, user.password_hash) for p in DEV_PASSWORDS):
                user.password_hash = None
                user.session_version += 1
            continue
        if user is None:
            user = User(email=email.lower(), role=role, password_hash=hash_password(password), profile=UserProfile(full_name=name))
            db.add(user)
        elif not verify_password(password, user.password_hash):
            user.password_hash = hash_password(password)
        if role == "admin":
            user.role = role  # someone may have signed up with this address before it was made the administrator's
    db.flush()
