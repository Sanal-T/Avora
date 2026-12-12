def get_auth_token(client):
    login_res = client.post("/api/auth/login", json={
        "email": "admin@avora.io",
        "password": "Admin@123456"
    })
    return login_res.json()["access_token"]


def test_dashboard_overview_returns_database_source(client):
    token = get_auth_token(client)
    response = client.get("/api/dashboard/overview", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    data = response.json()
    assert data["source"] == "database"
    assert "departments" in data
    assert {card["id"] for card in data["departments"]} == {
        "enquiries", "designs", "quotations", "production", "feedback", "accounts"
    }
    assert "snapshot" in data
    assert "action_items" in data
    assert "recent_activities" in data


def test_dashboard_date_filter_validation(client):
    token = get_auth_token(client)
    response = client.get(
        "/api/dashboard/overview?date_from=2026-12-01&date_to=2026-11-01",
        headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 422


def test_department_summary_endpoints(client):
    token = get_auth_token(client)
    for dept_id in ["enquiries", "designs", "quotations", "production", "feedback"]:
        response = client.get(
            f"/api/dashboard/{dept_id}/summary",
            headers={"Authorization": f"Bearer {token}"}
        )
        assert response.status_code == 200
        summary = response.json()
        assert summary["id"] == dept_id
        assert "primary_value" in summary
        assert "metrics" in summary


def test_production_dashboard_counts_the_workflow_register(client, monkeypatch):
    from app.api.routes import dashboard

    headers = {"Authorization": f"Bearer {get_auth_token(client)}"}
    rows = [
        {"id": "enquiry-27", "production_status": "Production"},
        {"id": "enquiry-28", "production_status": "Completed"},
    ]

    def read_production(date_from, date_to, *, workflow_only, offset=0, limit=None):
        assert workflow_only
        return rows[offset:] if limit is None else rows[offset:offset + limit]

    monkeypatch.setattr(dashboard, "uses_scheduler_workflow", lambda db: True)
    monkeypatch.setattr(dashboard, "read_original_production", read_production)
    summary = client.get("/api/dashboard/production/summary", headers=headers)
    register = client.get("/api/dashboard/registers/production-enquiries", headers=headers)
    assert summary.status_code == register.status_code == 200
    assert summary.json()["primary_value"] == "2"
    assert {m["label"]: m["value"] for m in summary.json()["metrics"]} == {"Active": "1", "Completed": "1"}
    assert [r["id"] for r in register.json()["items"] if r["status_group"] == "active"] == ["enquiry-27"]


def test_designing_enquiries_count_once_as_in_progress(client, monkeypatch):
    from datetime import datetime, timezone
    from uuid import uuid4

    from app.models.sync_mirrors import SyncDesignTask, SyncEnquiry
    from app.sync import mirror_readers

    recent = datetime(2020, 12, 5, tzinfo=timezone.utc)
    enquiries = [
        SyncEnquiry(id=uuid4(), source_pk="27", sl_no=27, source_status="Designing",
                    source_system="designer_task_scheduler", source_created_at=recent, linked_task_source_pk="8"),
        SyncEnquiry(id=uuid4(), source_pk="28", sl_no=28, source_status="Designing",
                    source_system="designer_task_scheduler", source_created_at=recent),
    ]
    task = SyncDesignTask(id=uuid4(), source_pk="8", source_status="completed", source_created_at=recent)

    def read_rows(db, model, date_from, date_to, **kwargs):
        assert (str(date_from), str(date_to)) == ("2020-12-01", "2020-12-12")
        if model is SyncEnquiry:
            assert kwargs["source_status"] == "designing"
            return enquiries
        assert model is SyncDesignTask
        return [task]

    monkeypatch.setattr(mirror_readers, "uses_original_databases", lambda db: True)
    monkeypatch.setattr(mirror_readers, "read_original_rows", read_rows)
    monkeypatch.setattr(mirror_readers, "original_staff_names", lambda: {})
    headers = {"Authorization": f"Bearer {get_auth_token(client)}"}
    window = "date_from=2020-12-01&date_to=2020-12-12"
    summary = client.get(f"/api/dashboard/designs/summary?{window}", headers=headers)
    records = client.get(f"/api/designs?{window}&status=In%20Progress", headers=headers)
    all_records = client.get(f"/api/designs?{window}", headers=headers)
    assert summary.status_code == records.status_code == all_records.status_code == 200
    assert next(m["value"] for m in summary.json()["metrics"] if m["label"] == "In progress") == "2"
    assert {r["source_enquiry_id"] for r in records.json()["items"] if r["is_read_only"]} == {"27", "28"}
    assert str(task.id) not in {r["id"] for r in all_records.json()["items"]}


def test_dashboard_accounts_access_restricted_to_finance_roles(client, db_session):
    from app.core.security import get_password_hash
    from app.models.auth import User

    admin_token = get_auth_token(client)
    admin_headers = {"Authorization": f"Bearer {admin_token}"}

    # Admin / finance role can access accounts summary card
    acc_res = client.get("/api/dashboard/accounts/summary", headers=admin_headers)
    assert acc_res.status_code == 200
    assert acc_res.json()["id"] == "accounts"

    # Create a non-finance user (active, non-superuser, no finance roles)
    user = User(
        email="designer_dash@avora.io",
        full_name="Dashboard Designer",
        hashed_password=get_password_hash("Password@123"),
        is_active=True,
        is_superuser=False,
    )
    db_session.add(user)
    db_session.commit()

    login_res = client.post(
        "/api/auth/login",
        json={"email": "designer_dash@avora.io", "password": "Password@123"},
    )
    assert login_res.status_code == 200
    designer_headers = {"Authorization": f"Bearer {login_res.json()['access_token']}"}

    # Overview should succeed but omit the accounts card
    overview_res = client.get("/api/dashboard/overview", headers=designer_headers)
    assert overview_res.status_code == 200
    dept_ids = [d["id"] for d in overview_res.json()["departments"]]
    assert "accounts" not in dept_ids

    # Direct accounts summary card should be forbidden
    acc_forbidden = client.get("/api/dashboard/accounts/summary", headers=designer_headers)
    assert acc_forbidden.status_code == 403
