import uuid

from app.api import deps
from app.api.routes import quotation_reviews
from app.main import app
from app.models.auth import User


def test_manager_review_proxy_validates_identity_and_revision(client, monkeypatch):
    quote_id = uuid.uuid4()
    message_id = uuid.uuid4()
    monkeypatch.setattr(quotation_reviews, "source_quote", lambda db, quotation_id: "saved-quote-1")
    calls = []

    def bridge(user, method, path, data=None):
        calls.append((user.id, method, path, data))
        return []

    monkeypatch.setattr(quotation_reviews, "call_review_service", bridge)
    path = f"/api/quotation-reviews/quotes/{quote_id}"
    assert client.get(path).status_code == 401

    staff = User(id=uuid.uuid4(), full_name="Designer", email="designer@example.test", is_superuser=False, roles=[])
    app.dependency_overrides[deps.get_current_active_user] = lambda: staff
    try:
        assert client.get(path).status_code == 403
        assert not calls
    finally:
        app.dependency_overrides.pop(deps.get_current_active_user, None)

    token = client.post("/api/auth/login", json={"email": "admin@avora.io", "password": "Admin@123456"}).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    assert client.get(path, headers=headers).status_code == 200
    request = {"message_id": str(message_id), "kind": "revision", "body": "Correct cost", "option_index": 1}
    assert client.post(path, headers=headers, json=request).status_code == 409
    request["row_revision"] = "123"
    assert client.post(path, headers=headers, json=request).status_code == 200
    assert calls[-1][1:3] == ("POST", "/quotes/saved-quote-1")
    assert calls[-1][3] == {**request, "avora_quote_id": str(quote_id)}
