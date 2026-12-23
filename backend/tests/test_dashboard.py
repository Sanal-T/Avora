def get_auth_token(client):
    login_res = client.post("/api/auth/login", json={
        "email": "admin@avora.io",
        "password": "Admin@123456"
    })
    return login_res.json()["access_token"]


def test_unavailable_department_does_not_break_overview(client, monkeypatch):
    from app.api.routes import dashboard

    def missing(*args):
        raise ConnectionError("fixture unavailable")

    monkeypatch.setattr(dashboard, "_build_designs_summary", missing)
    response = client.get("/api/dashboard/overview", headers={"Authorization": f"Bearer {get_auth_token(client)}"})
    assert response.status_code == 200
    data = response.json()
    assert "Designs" in data["unavailable_sources"]
    assert next(card for card in data["departments"] if card["id"] == "designs")["primary_label"] == "Data unavailable"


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
    local = client.get("/api/production?compact=true", headers=headers).json()["items"]
    assert int(summary.json()["primary_value"]) == len(local) + 2
    assert {m["label"]: int(m["value"]) for m in summary.json()["metrics"]} == {
        "Active": 1 + sum(item["status"] not in {"Completed", "Cancelled"} for item in local),
        "Completed": 1 + sum(item["status"] == "Completed" for item in local),
    }
    assert [r["id"] for r in register.json()["items"] if r["status_group"] == "active"] == ["enquiry-27"]



def test_dashboard_register_pages_keep_totals_and_apply_filters(client):
    headers = {"Authorization": f"Bearer {get_auth_token(client)}"}
    for path in ("/api/enquiries", "/api/designs", "/api/quotations", "/api/dashboard/production/jobs", "/api/feedback"):
        first = client.get(path, params={"page_size": 1}, headers=headers)
        second = client.get(path, params={"page_size": 1, "page": 2}, headers=headers)
        assert first.status_code == second.status_code == 200
        page_one, page_two = first.json(), second.json()
        assert page_one["total"] == page_two["total"]
        if page_one["total"] > 1:
            assert len(page_one["items"]) == len(page_two["items"]) == 1
            assert page_one["items"][0] != page_two["items"][0]

    for path, status, key in (
        ("/api/enquiries", "Converted", "converted"),
        ("/api/designs", "In Progress", "in_progress"),
        ("/api/quotations", "Converted", "converted"),
    ):
        response = client.get(path, params={"dashboard_filter": key}, headers=headers)
        assert response.status_code == 200
        assert all(item["status"] == status for item in response.json()["items"])

    missing = client.get("/api/dashboard/production/jobs", params={"search": "no-matching-job-9c89b"}, headers=headers)
    assert missing.status_code == 200
    assert missing.json()["total"] == 0

def test_designing_enquiries_count_once_as_in_progress(client, monkeypatch):
    from datetime import datetime, timezone
    from uuid import uuid4

    from app.models.sync_mirrors import SyncDesignTask, SyncEnquiry
    from app.sync import mirror_readers

    recent = datetime(2020, 12, 5, tzinfo=timezone.utc)
    enquiries = [
        SyncEnquiry(id=uuid4(), source_pk="27", sl_no=27, source_status="Designing",
                    source_system="designer_task_scheduler", source_created_at=recent, linked_task_source_pk="8"),
        SyncEnquiry(id=uuid4(), source_pk="28", sl_no=28, source_status="Design - Approval Pending",
                    source_system="designer_task_scheduler", source_created_at=recent),
        SyncEnquiry(id=uuid4(), source_pk="29", sl_no=29, source_status="Estimation - Pending",
                    source_system="designer_task_scheduler", source_created_at=recent,
                    workflow_history=[{"to_status":"Design - In Progress"}]),
    ]
    task = SyncDesignTask(id=uuid4(), source_pk="8", source_status="completed", source_created_at=recent)

    def read_rows(db, model, date_from, date_to, **kwargs):
        assert (str(date_from), str(date_to)) == ("2020-12-01", "2020-12-12")
        if model is SyncEnquiry:
            if kwargs.get("source_status") in (None, "designing"):
                return enquiries
            assert kwargs.get("source_status") == "dropped"
            return []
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
    assert next(r["status"] for r in all_records.json()["items"] if r["source_enquiry_id"] == "29") == "Completed"


def test_dropped_designs_include_reason_and_counts(client, monkeypatch):
    from datetime import datetime, timezone
    from uuid import uuid4

    from app.models.sync_mirrors import SyncDesignTask, SyncEnquiry
    from app.sync import mirror_readers

    recent = datetime(2020, 11, 5, tzinfo=timezone.utc)
    dropped_enquiries = [
        SyncEnquiry(
            id=uuid4(),
            source_pk="91",
            sl_no=91,
            source_status="Dropped",
            project_name="Skyline Facade",
            client_name="Skyline Corp",
            designer_name="Maya K",
            remarks="General site notes",
            drop_reason="Client cancelled facade scope due to budget",
            linked_task_source_pk="901",
            source_system="designer_task_scheduler",
            source_created_at=recent,
        ),
        SyncEnquiry(
            id=uuid4(),
            source_pk="92",
            sl_no=92,
            source_status="Dropped",
            project_name="Unassigned Enquiry",
            client_name="Lead Only",
            remarks="Dropped before design",
            source_system="designer_task_scheduler",
            source_created_at=recent,
        ),
    ]
    tasks = [
        SyncDesignTask(
            id=uuid4(),
            source_pk="901",
            title="Skyline Facade Task",
            source_status="dropped",
            reason="Task dropped with enquiry",
            source_created_at=recent,
        ),
        SyncDesignTask(
            id=uuid4(),
            source_pk="902",
            title="Reception Backdrop",
            source_status="dropped",
            reason="Material discontinued by vendor",
            source_created_at=recent,
        ),
    ]

    def read_rows(db, model, date_from, date_to, **kwargs):
        if model is SyncEnquiry:
            if kwargs.get("source_status") == "dropped":
                return dropped_enquiries
            return []
        assert model is SyncDesignTask
        return tasks

    monkeypatch.setattr(mirror_readers, "uses_original_databases", lambda db: True)
    monkeypatch.setattr(mirror_readers, "read_original_rows", read_rows)
    monkeypatch.setattr(mirror_readers, "original_staff_names", lambda: {})

    headers = {"Authorization": f"Bearer {get_auth_token(client)}"}
    window = "date_from=2020-11-01&date_to=2020-11-10"
    summary = client.get(f"/api/dashboard/designs/summary?{window}", headers=headers)
    dropped_res = client.get(f"/api/designs?{window}&dashboard_filter=dropped", headers=headers)
    assert summary.status_code == dropped_res.status_code == 200
    assert next(m["value"] for m in summary.json()["metrics"] if m["label"] == "Dropped") == "2"

    items = {item["design_number"]: item for item in dropped_res.json()["items"]}
    assert set(items) == {"ENQ-91", "TSK-902"}
    assert items["ENQ-91"]["status"] == "Dropped"
    assert items["ENQ-91"]["drop_reason"] == "Client cancelled facade scope due to budget"
    assert items["TSK-902"]["status"] == "Dropped"
    assert items["TSK-902"]["drop_reason"] == "Material discontinued by vendor"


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


def test_scheduler_enquiry_reason_is_only_read_for_dropped_workflow(client, monkeypatch):
    from datetime import datetime, timezone
    from uuid import uuid4

    from app.models.sync_mirrors import SyncEnquiry
    from app.sync import mirror_readers

    rows = [
        SyncEnquiry(
            id=uuid4(), source_pk=str(number), sl_no=number, source_status=status,
            project_name=status, drop_reason="Customer changed scope",
            source_created_at=datetime(2020, 11, 5, tzinfo=timezone.utc),
        )
        for number, status in [(91, " dRoPpEd "), (92, "Qualified"), (93, "Rejected")]
    ]
    monkeypatch.setattr(mirror_readers, "uses_original_databases", lambda db: True)
    monkeypatch.setattr(mirror_readers, "read_original_rows", lambda *args, **kwargs: rows)
    headers = {"Authorization": f"Bearer {get_auth_token(client)}"}
    response = client.get("/api/enquiries", params={"date_to": "2020-11-10"}, headers=headers)
    assert response.status_code == 200
    enquiries = {row["enquiry_number"]: row for row in response.json()["items"]}
    assert enquiries["ENQ-91"]["drop_reason"] == "Customer changed scope"
    assert enquiries["ENQ-92"]["drop_reason"] is None
    assert enquiries["ENQ-93"]["drop_reason"] is None
    detail = client.get(f"/api/enquiries/{rows[0].id}", headers=headers)
    assert detail.status_code == 200
    assert detail.json()["drop_reason"] == "Customer changed scope"
