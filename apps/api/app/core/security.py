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

from .config import get_settings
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
        {"sub": str(user.id), "role": user.role, "iat": now, "exp": now + timedelta(hours=s.session_hours), "aud": "neet-ai"},
        s.jwt_secret, algorithm="HS256",
    )  # fmt: skip


def current_user(request: Request, db: Annotated[Session, Depends(get_db)]) -> User:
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
    return user


def current_admin(user: Annotated[User, Depends(current_user)]) -> User:
    if user.role != "admin":
        raise HTTPException(403, "Administrator access is required")
    return user


CurrentUser = Annotated[User, Depends(current_user)]
AdminUser = Annotated[User, Depends(current_admin)]
DB = Annotated[Session, Depends(get_db)]


def seed_users(db: Session) -> None:
    """Keep the two configured accounts in step with settings."""
    s = get_settings()
    for email, password, role, name in (
        (s.student_email, s.student_password, "student", "Student"), (s.admin_email, s.admin_password, "admin", "Administrator"),
    ):  # fmt: skip
        user = db.scalar(select(User).where(User.email == email.lower()))
        if user is None:
            user = User(email=email.lower(), role=role, password_hash=hash_password(password), profile=UserProfile(full_name=name))
            db.add(user)
        elif not verify_password(password, user.password_hash):
            user.password_hash = hash_password(password)
    db.flush()
