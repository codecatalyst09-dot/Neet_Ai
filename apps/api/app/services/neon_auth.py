"""Neon Auth: proves who someone is (mailed code, password or Google). This reads its signed note; our own session does the rest."""

from dataclasses import dataclass
from functools import lru_cache
from urllib.parse import urlsplit

import jwt

from app.core.config import get_settings


class NeonAuthError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class Identity:
    sub: str
    email: str  # Neon has checked that this person can read its mail
    name: str


@lru_cache
def keys(url: str) -> jwt.PyJWKClient:
    return jwt.PyJWKClient(url, lifespan=3600, timeout=10)


def read(token: str) -> Identity:
    s = get_settings()
    at = urlsplit(s.neon_auth_base_url)
    origin = f"{at.scheme}://{at.netloc}"  # Neon names itself, and us, by this alone
    try:
        key = keys(s.neon_auth_keys).get_signing_key_from_jwt(token)
        c = jwt.decode(token, key, algorithms=["EdDSA"], issuer=origin, audience=origin, leeway=30, options={"require": ["exp", "iss", "aud", "sub"]})
    except jwt.PyJWKClientConnectionError as e:
        raise NeonAuthError(503, "The sign-in service isn't answering. Try again in a moment.") from e
    except jwt.PyJWTError as e:
        raise NeonAuthError(401, "This sign-in has run out. Try again.") from e
    email = str(c.get("email") or "").strip().lower()
    if not email or len(email) > 254 or c.get("emailVerified") is not True:
        raise NeonAuthError(403, "Confirm your email address first.")
    if c.get("banned"):
        raise NeonAuthError(403, "This account is blocked. Contact the administrator.")
    return Identity(sub=str(c["sub"]), email=email, name=str(c.get("name") or "").strip()[:120])
