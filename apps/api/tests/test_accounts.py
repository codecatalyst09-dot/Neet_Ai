"""Creating an account, Neon Auth, changing a password, and keeping every account's data apart."""

import json
import time
import uuid

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from jwt.algorithms import OKPAlgorithm
from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.db import session_scope
from app.models import User
from app.services import neon_auth
from tests.conftest import full_mock

PASSWORD = "Quiet-river-7"


def address() -> str:
    return f"{uuid.uuid4().hex[:12]}@example.com"


def signup(c, email, password=PASSWORD, name="Asha"):
    return c.post("/api/auth/signup", json={"full_name": name, "email": email, "password": password})


def make_account(c, email=None) -> str:
    email = email or address()
    assert signup(c, email).status_code == 201
    return email


def users(email: str) -> int:
    with session_scope() as db:
        return db.scalar(select(func.count()).select_from(User).where(User.email == email))


# ------------------------------------------------------------------ creating an account


def test_signing_up_creates_the_account_and_signs_in(anon):
    email = address()
    r = signup(anon, f"  {email.upper()} ")
    assert r.status_code == 201 and r.json()["role"] == "student" and r.json()["full_name"] == "Asha" and PASSWORD not in r.text
    assert "httponly" in r.headers["set-cookie"].lower() and anon.get("/api/auth/me").json()["email"] == email
    anon.post("/api/auth/logout")
    assert anon.post("/api/auth/login", json={"email": email, "password": PASSWORD}).status_code == 200


def test_one_account_for_each_address(anon):
    email = make_account(anon)
    anon.post("/api/auth/logout")
    r = signup(anon, email.upper(), "Another-pass-9")
    assert r.status_code == 409 and "already has an account" in r.json()["detail"] and "set-cookie" not in r.headers and users(email) == 1
    assert anon.post("/api/auth/login", json={"email": email, "password": "Another-pass-9"}).status_code == 401
    assert signup(anon, get_settings().admin_email).status_code == 409


@pytest.mark.parametrize("change,says", [
    ({"email": "not-an-address"}, "valid email"), ({"password": "short"}, "8 characters"),
    ({"password": "Password123"}, "too easy"), ({"password": "é" * 40}, "72"), ({"full_name": ""}, "full_name"), ({"role": "admin"}, "role"),
])  # fmt: skip
def test_bad_details_are_refused(anon, change, says):
    r = anon.post("/api/auth/signup", json={"full_name": "A", "email": address(), "password": PASSWORD} | change)
    assert r.status_code == 422 and says in r.json()["detail"] and anon.get("/api/auth/me").status_code == 401


def test_sign_up_is_limited_by_address_whatever_cookie_is_sent(anon, monkeypatch):
    monkeypatch.setattr(get_settings(), "signups_per_address", 80)
    codes = [anon.post("/api/auth/signup", json={}, headers={"x-test-rate-limit": "1", "cookie": f"neet_session={uuid.uuid4()}"}).status_code for _ in range(82)]
    assert codes[-2:] == [429, 429]


# ------------------------------------------------------------------ a new password


def test_changing_the_password_needs_the_old_one_and_ends_other_sessions(app, anon):
    from fastapi.testclient import TestClient

    email, phone = make_account(anon), TestClient(app)
    assert phone.post("/api/auth/login", json={"email": email, "password": PASSWORD}).status_code == 200
    for current in ("", "wrong"):
        assert anon.post("/api/auth/password", json={"current": current, "password": "New-morning-8"}).status_code == 400
    assert anon.post("/api/auth/password", json={"current": PASSWORD, "password": "short"}).status_code == 422
    assert anon.post("/api/auth/password", json={"current": PASSWORD, "password": "New-morning-8"}).status_code == 200
    assert anon.get("/api/auth/me").json()["email"] == email and phone.get("/api/auth/me").status_code == 401
    assert phone.post("/api/auth/login", json={"email": email, "password": PASSWORD}).status_code == 401
    assert phone.post("/api/auth/login", json={"email": email, "password": "New-morning-8"}).status_code == 200


def test_guessing_the_current_password_is_limited(anon):
    make_account(anon)
    body, h = {"current": "wrong", "password": "New-morning-8"}, {"x-test-rate-limit": "1"}
    assert [anon.post("/api/auth/password", json=body, headers=h).status_code for _ in range(11)] == [400] * 10 + [429]


def test_passwords_from_the_settings_are_changed_there(anon):
    s = get_settings()
    anon.post("/api/auth/login", json={"email": s.student_email, "password": s.student_password})
    r = anon.post("/api/auth/password", json={"current": s.student_password, "password": "New-morning-8"})
    assert r.status_code == 409 and "settings" in r.json()["detail"]


# ------------------------------------------------------------------ Neon Auth

BASE = "https://auth.example.test/neondb/auth"
ORIGIN = "https://auth.example.test"


@pytest.fixture
def neon(anon, monkeypatch):
    """Neon's side: signs a note for whoever `sign_in` describes, with a key published where the server looks for it."""
    s, key = get_settings(), Ed25519PrivateKey.generate()
    monkeypatch.setattr(s, "neon_auth_base_url", BASE)
    neon_auth.keys.cache_clear()

    class Neon:
        published = {"keys": [json.loads(OKPAlgorithm.to_jwk(key.public_key())) | {"kid": "k1", "alg": "EdDSA"}]}

        def note(self, key=key, algorithm="EdDSA", kid="k1", **who):
            now = int(time.time())
            who = {"sub": str(uuid.uuid4()), "email": address(), "emailVerified": True, "name": "Ravi", "iat": now, "exp": now + 900, "iss": ORIGIN, "aud": ORIGIN} | who
            return jwt.encode({k: v for k, v in who.items() if v is not None}, key, algorithm=algorithm, headers={"kid": kid})

        def sign_in(self, c=anon, new_password=False, method="email", **who):
            return c.post("/api/auth/neon", json={"token": self.note(**who), "new_password": new_password, "method": method})

    n = Neon()

    def fetch(client):
        assert client.uri == BASE + "/.well-known/jwks.json"
        if n.published is None:
            raise jwt.PyJWKClientConnectionError("down")
        return n.published

    monkeypatch.setattr(jwt.PyJWKClient, "fetch_data", fetch)
    yield n
    neon_auth.keys.cache_clear()


def test_neon_creates_an_account_and_finds_it_again(anon, neon):
    email, sub = address(), str(uuid.uuid4())
    r = neon.sign_in(sub=sub, email=email.upper())
    assert r.status_code == 200 and "httponly" in r.headers["set-cookie"].lower()
    me = anon.get("/api/auth/me").json()
    assert me["email"] == email and me["full_name"] == "Ravi" and me["role"] == "student" and me["verified"] and not me["has_password"]
    anon.post("/api/auth/logout")
    assert neon.sign_in(sub=sub, email=address()).json()["id"] == me["id"]  # Neon's number decides, not the address
    assert anon.post("/api/auth/login", json={"email": email, "password": "x"}).status_code == 401  # there is no password here to guess


def test_the_user_table_keeps_the_sign_in_details(anon, admin, neon):
    def row() -> dict:
        page = admin.get("/api/admin/users?size=100").json()
        return next(u for u in page["items"] if u["email"] == who["email"])

    who = {"sub": str(uuid.uuid4()), "email": address()}
    assert neon.sign_in(method="google", **who).status_code == 200
    first = row()
    assert first["sign_in_method"] == "google" and first["email_verified_at"] and first["verified"]
    assert neon.sign_in(**who).status_code == 200
    assert row()["sign_in_method"] == "email" and row()["email_verified_at"] == first["email_verified_at"]  # the first time stays
    assert neon.sign_in(method="magic", **who).status_code == 422


def test_an_account_with_a_password_here_has_no_confirmed_address(anon, admin, monkeypatch):
    monkeypatch.setattr(get_settings(), "neon_auth_base_url", "")
    email = make_account(anon)
    u = next(u for u in admin.get("/api/admin/users?size=100").json()["items"] if u["email"] == email)
    assert u["sign_in_method"] == "password" and u["email_verified_at"] is None


def test_the_owner_of_an_address_gets_the_account_and_a_stranger_loses_it(app, anon, neon, monkeypatch):
    """Accounts from before Neon Auth were made without checking the address."""
    from fastapi.testclient import TestClient

    stranger = TestClient(app)
    with monkeypatch.context() as m:
        m.setattr(get_settings(), "neon_auth_base_url", "")
        email = make_account(stranger)
    me = stranger.get("/api/auth/me").json()
    assert not me["verified"]
    after = neon.sign_in(email=email).json()
    assert after["id"] == me["id"] and after["verified"] and not after["has_password"] and after["full_name"] == me["full_name"]
    assert stranger.get("/api/auth/me").status_code == 401
    assert stranger.post("/api/auth/login", json={"email": email, "password": PASSWORD}).status_code == 401 and users(email) == 1


def test_a_new_password_signs_out_other_devices(app, anon, neon):
    from fastapi.testclient import TestClient

    phone, who = TestClient(app), {"sub": str(uuid.uuid4()), "email": address()}
    assert neon.sign_in(phone, **who).status_code == neon.sign_in(**who).status_code == 200
    assert phone.get("/api/auth/me").status_code == 200  # signing in elsewhere changes nothing
    assert neon.sign_in(new_password=True, **who).status_code == 200
    assert phone.get("/api/auth/me").status_code == 401 and anon.get("/api/auth/me").status_code == 200
    r = anon.post("/api/auth/password", json={"password": "New-morning-8"})
    assert r.status_code == 409 and "code" in r.json()["detail"]


@pytest.mark.parametrize("claims,status", [
    ({"emailVerified": False}, 403), ({"emailVerified": "true"}, 403), ({"emailVerified": None}, 403), ({"email": ""}, 403), ({"banned": True}, 403),
    ({"iss": "https://evil.example"}, 401), ({"aud": "https://evil.example"}, 401), ({"exp": 1}, 401), ({"exp": None}, 401), ({"sub": None}, 401),
    ({"kid": "other"}, 401), ({"key": Ed25519PrivateKey.generate()}, 401), ({"key": "k" * 40, "algorithm": "HS256"}, 401),
])  # fmt: skip
def test_neon_notes_are_checked(anon, neon, claims, status):
    email = address()
    assert neon.sign_in(**({"email": email} | claims)).status_code == status
    assert users(email) == 0 and anon.get("/api/auth/me").status_code == 401


def test_neon_never_opens_an_account_from_the_settings(anon, neon):
    """Someone may own the domain in the administrator's address."""
    for email in (get_settings().admin_email, get_settings().student_email):
        r = neon.sign_in(email=email)
        assert r.status_code == 409 and "settings" in r.json()["detail"] and anon.get("/api/auth/me").status_code == 401
    s = get_settings()
    assert anon.post("/api/auth/login", json={"email": s.admin_email, "password": s.admin_password}).json()["role"] == "admin"


def test_a_blocked_account_stays_blocked_with_neon(anon, admin, neon):
    who = {"sub": str(uuid.uuid4()), "email": address()}
    me = neon.sign_in(**who).json()["id"]
    admin.patch(f"/api/admin/users/{me}", json={"is_active": False})
    r = neon.sign_in(**who)
    assert r.status_code == 403 and "blocked" in r.json()["detail"]


def test_sign_up_without_a_checked_address_closes_with_neon(anon, neon):
    email = address()
    assert anon.get("/api/auth/options").json() == {"neon": True}
    assert signup(anon, email).status_code == 409 and users(email) == 0


def test_neon_accounts_do_not_use_up_the_limit_on_wrong_passwords(anon, neon):
    """The page asks this server first and Neon second, so for these accounts every sign-in starts with a refusal here."""
    s, h = get_settings(), {"x-test-rate-limit": "1"}
    assert {anon.post("/api/auth/login", json={"email": "in-neon@example.com", "password": "x"}, headers=h).status_code for _ in range(15)} == {401}
    codes = [anon.post("/api/auth/login", json={"email": s.student_email, "password": "x"}, headers=h).status_code for _ in range(11)]
    assert codes == [401] * 10 + [429]


def test_neon_is_absent_or_silent(anon, neon, monkeypatch):
    note = neon.note()
    neon.published = None
    assert anon.post("/api/auth/neon", json={"token": note}).status_code == 503
    monkeypatch.setattr(get_settings(), "neon_auth_base_url", "")
    assert anon.post("/api/auth/neon", json={"token": note}).status_code == 404 and anon.get("/api/auth/options").json() == {"neon": False}


# ------------------------------------------------------------------ every account sees only its own data


def test_accounts_share_nothing(app):
    """One account takes a test, makes mistakes and reports a question. A second one sees none of it and can't open it."""
    from fastapi.testclient import TestClient

    a, b = TestClient(app), TestClient(app)
    make_account(a), make_account(b)
    personal = ["/api/mock-tests", "/api/analytics/dashboard", "/api/analytics/study-next", "/api/analytics/time", "/api/notebook/summary",
                "/api/notebook", "/api/notebook/due", "/api/ai/threads"]  # fmt: skip

    def see(c) -> dict:
        pages = {p: c.get(p).json() for p in personal}
        pages["/api/analytics/dashboard"].pop("generated_at")
        return pages

    empty = see(b)
    assert see(a) == empty  # new accounts begin alike

    t = full_mock(a)
    attempt = a.post(f"/api/mock-tests/{t['id']}/start").json()["attempt_id"]
    screen = a.get(f"/api/attempts/{attempt}").json()
    q = screen["questions"][0]["id"]
    for x in screen["questions"][:12]:
        assert a.post(f"/api/attempts/{attempt}/answer", json={"question_id": x["id"], "selected": "A", "time_spent_seconds": 9}).status_code == 200
    a.post(f"/api/mock-tests/{t['id']}/submit")
    a.post(f"/api/questions/{q}/report", json={"kind": "text", "note": "private note"})

    mine = see(a)
    assert mine["/api/mock-tests"] != empty["/api/mock-tests"] and mine["/api/analytics/dashboard"] != empty["/api/analytics/dashboard"]
    assert mine["/api/notebook/summary"] != empty["/api/notebook/summary"]
    assert see(b) == empty

    for method, path, body in (
        ("GET", f"/api/mock-tests/{t['id']}", None), ("DELETE", f"/api/mock-tests/{t['id']}", None), ("POST", f"/api/mock-tests/{t['id']}/start", None),
        ("POST", f"/api/mock-tests/{t['id']}/submit", None), ("GET", f"/api/attempts/{attempt}", None), ("GET", f"/api/attempts/{attempt}/result", None),
        ("GET", f"/api/attempts/{attempt}/analysis", None), ("POST", f"/api/attempts/{attempt}/answer", {"question_id": q, "selected": "B", "time_spent_seconds": 1}),
    ):  # fmt: skip
        assert b.request(method, path, json=body).status_code == 404, (method, path)
    assert b.get("/api/admin/reports").status_code == 403
    assert see(a) == mine  # and nothing b tried changed anything
