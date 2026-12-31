import pytest

from app.core.config import Settings

ADMIN = {"email": "admin@neet.ai", "password": "admin123"}


def test_sign_in_sets_a_protected_cookie(anon):
    r = anon.post("/api/auth/login", json={"email": " Student@NEET.ai ", "password": "student123"})
    assert r.status_code == 200 and r.json()["role"] == "student" and "student123" not in r.text and "hash" not in r.text
    c = r.headers["set-cookie"].lower()
    assert "httponly" in c and "samesite=lax" in c
    assert anon.get("/api/auth/me").json()["email"] == "student@neet.ai"
    anon.post("/api/auth/logout")
    assert anon.get("/api/auth/me").status_code == 401


@pytest.mark.parametrize("email,password", [("student@neet.ai", "wrong"), ("nobody@neet.ai", "student123")])
def test_wrong_credentials_get_the_same_answer(anon, email, password):
    r = anon.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 401 and r.json()["detail"] == "The email or password is not correct"


def test_repeated_sign_in_attempts_are_limited(anon):
    codes = [anon.post("/api/auth/login", json={"email": "a@b.c", "password": "x"}, headers={"x-test-rate-limit": "1"}).status_code for _ in range(12)]
    assert codes[:10] == [401] * 10 and codes[10:] == [429] * 2


def test_correct_sign_ins_never_lock_anyone_out(anon):
    """Thirty students on one school network share an address."""
    from app.core.config import get_settings

    s, h = get_settings(), {"x-test-rate-limit": "1"}
    good = {"email": s.student_email, "password": s.student_password}
    assert {anon.post("/api/auth/login", json=good, headers=h).status_code for _ in range(30)} == {200}
    for _ in range(10):
        anon.post("/api/auth/login", json={"email": "someone@else.test", "password": "x"}, headers=h)
    assert anon.post("/api/auth/login", json=good, headers=h).status_code == 200  # another account's failures do not matter


def test_tests_never_read_the_private_settings_file():
    from app.core import config

    assert config.ENV_FILES is None and not config.Settings().llm_api_key


def test_forged_tokens_are_refused(anon):
    for token in ("x.y.z", "eyJhbGciOiJub25lIn0.eyJzdWIiOiIxIiwiYXVkIjoibmVldC1haSJ9."):
        assert anon.get("/api/auth/me", headers={"authorization": f"Bearer {token}"}).status_code == 401


def _routes(app):
    for path, methods in app.openapi()["paths"].items():
        for m in methods:
            yield m.upper(), path


def test_every_route_needs_a_session(app, anon):
    open_ = {"/api/public/stats", "/api/health"} | {f"/api/auth/{p}" for p in (
        "options", "login", "logout", "signup", "neon")}
    seen = 0
    for m, path in _routes(app):
        if path not in open_:
            url = path.replace("{index}", "0").replace("{entry_id}", "1").replace("{exclusion_id}", "1")
            url = "/".join("00000000-0000-0000-0000-000000000000" if p.startswith("{") else p for p in url.split("/"))
            assert anon.request(m, url).status_code == 401, (m, path)
            seen += 1
    assert seen > 40


def test_every_admin_route_refuses_students(app, student):
    seen = 0
    for m, path in _routes(app):
        if path.startswith("/api/admin") or path == "/api/ai/generate-questions":
            url = path.replace("{entry_id}", "1").replace("{exclusion_id}", "1")
            url = "/".join("00000000-0000-0000-0000-000000000000" if p.startswith("{") else p for p in url.split("/"))
            assert student.request(m, url).status_code == 403, (m, path)
            seen += 1
    assert seen > 20


def test_deactivated_accounts_are_locked_out(new_student, admin):
    s = new_student()
    assert admin.patch(f"/api/admin/users/{s.user_id}", json={"is_active": False}).status_code == 200
    assert s.get("/api/auth/me").status_code == 401
    me = admin.get("/api/auth/me").json()["id"]
    assert admin.patch(f"/api/admin/users/{me}", json={"is_active": False}).status_code == 409


def test_profile_update(student):
    r = student.patch("/api/auth/me", json={"full_name": "Asha", "target_year": 2027, "target_score": 650})
    assert r.json()["full_name"] == "Asha" and r.json()["target_score"] == 650
    assert student.patch("/api/auth/me", json={"target_score": 900}).status_code == 422
    assert student.patch("/api/auth/me", json={"role": "admin"}).status_code == 422


def test_production_refuses_development_credentials():
    with pytest.raises(ValueError, match="before running in production"):
        Settings(app_env="production", database_url="postgresql://x/y")
    good = {"app_env": "production", "database_url": "postgresql://x/y", "admin_password": "b-long-one", "jwt_secret": "s" * 40}
    with pytest.raises(ValueError, match="before running in production"):
        Settings(**good, student_password="student123")
    assert Settings(**good, student_password="a-long-one").student_password == "a-long-one"
    assert Settings(**good).student_password == ""  # no shared student unless one is asked for


def test_a_copied_shared_student_loses_its_well_known_password(database, monkeypatch):
    """`publish` copies accounts from a computer, where student123 works."""
    from app.core.config import get_settings
    from app.core.db import session_scope
    from app.core.security import seed_users, verify_password
    from app.services.accounts import find

    s = get_settings()
    with session_scope() as db:
        seed_users(db)
    try:
        monkeypatch.setattr(s, "student_password", "")
        with session_scope() as db:
            seed_users(db)
            assert find(db, s.student_email).password_hash is None
    finally:
        monkeypatch.undo()
        with session_scope() as db:
            seed_users(db)
            assert verify_password("student123", find(db, s.student_email).password_hash)


def test_health_and_docs(anon):
    assert anon.get("/api/health").json() == {"status": "ok", "database": "ok", "vector_store": "ok"}
    assert "/api/mock-tests/generate" in anon.get("/api/openapi.json").json()["paths"]
    assert anon.get("/api/health").headers["x-content-type-options"] == "nosniff"
