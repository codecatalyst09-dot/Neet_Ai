"""Creating accounts, opening them for people Neon Auth has identified, and changing a password."""

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import hash_password, verify_password
from app.models import User, UserProfile
from app.models.base import utcnow
from app.services.neon_auth import Identity

TAKEN = "This address already has an account. Sign in instead."


class AccountError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def find(db: Session, email: str) -> User | None:
    return db.scalar(select(User).where(User.email == email))


def _managed(email: str) -> bool:
    """These passwords are kept in step with the server's settings, so a new one would not last."""
    s = get_settings()
    return email in {s.student_email.lower(), s.admin_email.lower()}


def _create(db: Session, email: str, full_name: str, **fields) -> User:
    user = User(email=email, role="student", last_login_at=utcnow(), profile=UserProfile(full_name=full_name), **fields)
    db.add(user)
    try:
        db.commit()
    except IntegrityError:  # two requests finished at the same moment
        db.rollback()
        raise AccountError(409, TAKEN) from None
    return user


def sign_up(db: Session, full_name: str, email: str, password: str) -> User:
    if find(db, email):
        raise AccountError(409, TAKEN)
    return _create(db, email, full_name, password_hash=hash_password(password), sign_in_method="password")


def change_password(db: Session, user: User, current: str, new: str) -> None:
    if _managed(user.email):
        raise AccountError(409, "This account's password is set in the server's settings.")
    if user.password_hash is None:
        raise AccountError(409, "Change this password with a code sent to your email.")
    if not verify_password(current, user.password_hash):
        raise AccountError(400, "Your current password isn't right.")
    user.password_hash = hash_password(new)
    user.session_version += 1  # signs out every other device
    db.commit()


def with_neon(db: Session, who: Identity, new_password: bool = False, method: str = "email") -> User:
    """The account for a person Neon Auth has identified: linked before, linked now by its address, or new."""
    if _managed(who.email):  # whoever can read that mailbox must not become the administrator
        raise AccountError(409, "This account's password is set in the server's settings. Sign in with that password.")
    user = db.scalar(select(User).where(User.neon_sub == who.sub))
    if user is None and (user := find(db, who.email)):
        # Neon has just checked who reads this mailbox, which nobody did when the account was made: a stranger may have used the
        # address. So the old password and every open session stop working, and the account and its tests go to the owner.
        user.neon_sub = who.sub
        user.password_hash = None
        user.session_version += 1
    elif user is not None and new_password:
        user.session_version += 1
    if user is None:
        name = who.name or who.email.partition("@")[0]
        return _create(db, who.email, name, neon_sub=who.sub, email_verified_at=utcnow(), sign_in_method=method)
    if not user.is_active or user.deleted_at:
        db.rollback()
        raise AccountError(403, "This account is blocked. Contact the administrator.")
    user.last_login_at = utcnow()
    user.email_verified_at = user.email_verified_at or user.last_login_at
    user.sign_in_method = method
    db.commit()
    return user
