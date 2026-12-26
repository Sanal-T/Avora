def test_production_requires_explicit_database(monkeypatch):
    import pytest
    from app.core.config import Settings

    monkeypatch.delenv("DATABASE_URL", raising=False)
    options = dict(_env_file=None, app_env="production", secret_key="a" * 48, admin_password="test-only-password")
    with pytest.raises(ValueError, match="explicit DATABASE_URL"):
        Settings(**options)
    Settings(**options, database_url="postgresql://app@postgres/avora")


def test_login_limit_is_per_client_and_expires(monkeypatch):
    import pytest
    from fastapi import HTTPException
    from app.api.routes import auth

    monkeypatch.setattr(auth, "monotonic", lambda: 100)
    for _ in range(60):
        auth.check_login_rate("rate-test")
    with pytest.raises(HTTPException) as error:
        auth.check_login_rate("rate-test")
    assert error.value.status_code == 429
    auth.check_login_rate("other-client")
    monkeypatch.setattr(auth, "monotonic", lambda: 161)
    auth.check_login_rate("rate-test")


def test_login_success(client):
    response = client.post("/api/auth/login", json={
        "email": "admin@avora.io",
        "password": "Admin@123456"
    })
    assert response.status_code == 200
    data = response.json()
    assert "access_token" in data
    assert data["token_type"] == "bearer"


def test_login_invalid_password(client):
    response = client.post("/api/auth/login", json={
        "email": "admin@avora.io",
        "password": "WrongPassword"
    })
    assert response.status_code == 401


def test_get_current_user_profile(client):
    login_res = client.post("/api/auth/login", json={
        "email": "admin@avora.io",
        "password": "Admin@123456"
    })
    token = login_res.json()["access_token"]

    response = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    user_data = response.json()
    assert user_data["email"] == "admin@avora.io"
    assert "Administrator" in user_data["roles"]
    assert user_data["is_superuser"] is True


def test_sign_out_revokes_only_one_session(client):
    def login():
        response = client.post("/api/auth/login", json={"email": "admin@avora.io", "password": "Admin@123456"})
        return {"Authorization": "Bearer " + response.json()["access_token"]}

    first, other = login(), login()
    assert first != other
    assert client.post("/api/auth/logout", headers=first).status_code == 200
    assert client.get("/api/auth/me", headers=first).status_code == 401
    assert client.get("/api/auth/me", headers=other).status_code == 200


def test_password_change_invalidates_old_session():
    from app.core.security import create_access_token, decode_access_token, session_valid

    payload = decode_access_token(create_access_token("fixture", password_hash="original"))
    assert "original" not in str(payload)
    assert session_valid(payload, "original")
    assert not session_valid(payload, "changed")
