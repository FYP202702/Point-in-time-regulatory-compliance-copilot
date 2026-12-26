from fastapi.testclient import TestClient

import backend.main as m
from backend.auth import AuthSettings, authenticate, password_hash, verify_password
from test_data_versioning import make_mgr


def test_password_hash_round_trip():
    encoded = password_hash("correct horse battery staple")
    assert verify_password("correct horse battery staple", encoded)
    assert not verify_password("wrong password", encoded)


def test_auth_login_and_role_guard(monkeypatch):
    mgr = make_mgr()
    monkeypatch.setattr(m, "store", lambda: mgr.store)
    monkeypatch.setenv("COPILOT_AUTH_ENABLED", "true")
    monkeypatch.setenv("COPILOT_AUTH_SECRET", "test-only-secret")
    monkeypatch.setenv("COPILOT_AUTH_TOKEN_TTL", "60")

    mgr.store.db.execute(
        "INSERT INTO users(username, password_hash, role, active, created_at, updated_at)"
        " VALUES (?,?,?,?,?,?)",
        ("analyst1", password_hash("password-123"), "analyst", 1, "2026-01-01", "2026-01-01"),
    )
    client = TestClient(m.app)

    status = client.get("/api/v1/auth/status")
    assert status.status_code == 200 and status.json()["enabled"] is True

    denied = client.get("/api/v1/admin/users")
    assert denied.status_code == 401

    login = client.post("/api/v1/auth/login", json={"username": "analyst1", "password": "password-123"})
    assert login.status_code == 200
    token = login.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    me = client.get("/api/v1/auth/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["username"] == "analyst1" and me.json()["role"] == "analyst"

    forbidden = client.get("/api/v1/admin/users", headers=headers)
    assert forbidden.status_code == 403

    allowed = client.get("/api/v1/admin/overview", headers=headers)
    assert allowed.status_code == 200
