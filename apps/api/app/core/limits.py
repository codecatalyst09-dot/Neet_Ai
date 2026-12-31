"""Sliding-window rate limits: Redis when configured, otherwise per process."""

import threading
import time
import uuid
from collections import defaultdict, deque
from collections.abc import Callable
from functools import lru_cache

from fastapi import HTTPException, Request

from .config import get_settings


@lru_cache
def _redis():
    url = get_settings().redis_url
    if not url:
        return None
    import redis

    return redis.Redis.from_url(url, socket_timeout=2)


_hits: dict[str, deque] = defaultdict(deque)
_lock = threading.Lock()


def _allowed(key: str, limit: int, window: int) -> tuple[bool, int]:
    now = time.time()
    if (r := _redis()) is not None:
        k = f"rl:{key}"
        with r.pipeline() as p:
            p.zremrangebyscore(k, 0, now - window)
            p.zcard(k)
            p.zrange(k, 0, 0, withscores=True)
            _, n, oldest = p.execute()
        if n >= limit:  # refused calls are not recorded, so a client that keeps retrying is let in when its window ends
            return False, int(oldest[0][1] + window - now) + 1
        with r.pipeline() as p:
            p.zadd(k, {f"{now}:{uuid.uuid4().hex[:8]}": now})
            p.expire(k, window)
            p.execute()
        return True, 0
    with _lock:
        q = _hits[key]
        while q and q[0] <= now - window:
            q.popleft()
        if len(q) >= limit:
            return False, int(q[0] + window - now) + 1
        q.append(now)
        if len(_hits) > 20000:
            for k in [k for k, v in _hits.items() if not v or v[-1] < now - 3600]:
                _hits.pop(k)
        return True, 0


def address(request: Request) -> str:
    """The visitor's address. Vercel overwrites these headers, so a visitor cannot forge them there; elsewhere uvicorn decides."""
    if get_settings().on_vercel and (ip := request.headers.get("x-real-ip") or request.headers.get("x-forwarded-for", "").split(",")[0].strip()):
        return ip
    return request.client.host if request.client else "?"


def _active(request: Request) -> bool:
    return get_settings().app_env != "test" or bool(request.headers.get("x-test-rate-limit"))


class FailedLogins:
    """Counts only wrong passwords, so a shared school network does not lock itself out: per account and address, and, against
    someone trying one password on many accounts, for the whole address."""

    LIMIT, ADDRESS_LIMIT, WINDOW = 10, 200, 300

    @classmethod
    def _keys(cls, request: Request, email: str) -> tuple[tuple[str, int], ...]:
        at = address(request)
        return (f"login-failed:{email.strip().lower()}:{at}", cls.LIMIT), (f"login-failed-at:{at}", cls.ADDRESS_LIMIT)

    @classmethod
    def check(cls, request: Request, email: str) -> None:
        if not _active(request):
            return
        now = time.time()
        for key, limit in cls._keys(request, email):
            if (r := _redis()) is not None:
                n = r.zcount(f"rl:{key}", now - cls.WINDOW, "+inf")
            else:
                with _lock:
                    n = sum(t > now - cls.WINDOW for t in _hits.get(key, ()))
            if n >= limit:
                raise HTTPException(429, "Too many wrong passwords. Try again in a few minutes.", headers={"Retry-After": str(cls.WINDOW)})

    @classmethod
    def record(cls, request: Request, email: str) -> None:
        if _active(request):
            for key, limit in cls._keys(request, email):
                _allowed(key, limit, cls.WINDOW)


def rate_limit(name: str, limit: int | Callable[[], int], window: int, by_address: bool = False):
    """Dependency: `limit` requests per `window` seconds for each signed-in session or client address.

    Pages open to everyone count by address: the session cookie is not checked there, so a made-up one would start a new count."""

    def dep(request: Request) -> None:
        if not _active(request):
            return
        who = request.cookies.get("neet_session", "")[-24:] if not by_address else ""
        who = who or address(request)
        ok, wait = _allowed(f"{name}:{who}", limit() if callable(limit) else limit, window)
        if not ok:
            raise HTTPException(429, f"Too many requests. Try again in {wait} seconds.", headers={"Retry-After": str(wait)})

    return dep
