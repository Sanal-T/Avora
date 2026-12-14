from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import uuid

from sqlalchemy.exc import OperationalError

from app.api.routes.accounts import FINANCE_EDIT_ROLES, FINANCE_VIEW_ROLES
from app.core.security import get_password_hash
from app.models.auth import Role, User
from app.models.customer import Customer
from app.models.design import Design
from app.models.feedback import Feedback
from app.models.production import ProductionSlot, WorkOrder
from app.services import attention
from app.services.attention import Attention, AttentionDate, IST, collect
from app.sync.mapper import SOURCE_QUOTATIONS, SOURCE_SCHEDULER


def _admin_headers(client):
    res = client.post("/api/auth/login", json={"email": "admin@avora.io", "password": "Admin@123456"})
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def test_follow_up_remarks_independent_of_contact_date(client, monkeypatch):
    def add_follow_up(queue, external):
        queue.follow_up("follow:903", "ENQ-903", None, None)

    monkeypatch.setattr(Attention, "local", add_follow_up)
    headers = _admin_headers(client)
    key = {"record_key": "follow:903"}
    dates = "/api/dashboard/attention-dates"
    remarks = "/api/dashboard/follow-up-remarks"

    def read():
        rows = client.get(dates + "?department=quotations", headers=headers).json()["items"]
        return next(row for row in rows if row["key"] == key["record_key"])

    for note in ("Call back", "Client confirmed"):
        assert client.put(remarks, headers=headers, json={**key, "remarks": note}).status_code == 200
        assert read()["remarks"] == note
    for day in ("2026-12-12", None):
        assert client.put(dates, headers=headers, json={**key, "event_date": day}).status_code == 200
        assert read()["remarks"] == "Client confirmed"
    assert client.put(remarks, headers=headers, json={**key, "remarks": ""}).status_code == 200
    assert read()["remarks"] == ""


def test_recent_design_window(db_session):
    now = datetime(2026, 12, 12, 14, 43, tzinfo=IST)
    queue = Attention(db_session, User(is_superuser=True), [], [], now=now)
    start = datetime(2026, 11, 13, tzinfo=IST).astimezone(timezone.utc)
    for key, due in [
        ("old", start - timedelta(seconds=1)), ("first", start),
        ("today", now), ("future", now + timedelta(seconds=1)),
    ]:
        queue.add(key, "designs", "Design deadline", key, due=due)
    queue.add("vendor", "accounts", "Vendor payment", "PO", due=now)
    queue.add("approval", "designs", "Approval pending", "A", due=now - timedelta(hours=1), level="High")
    queue.restrict_to_recent_designs()
    assert [item.key for item in queue.latest_designs()] == ["today", "approval", "first"]
    assert queue.counts() == {"Critical": 2, "High": 1, "Upcoming": 0}
    assert queue.department_counts() == {"designs": 3}


def test_attention_thresholds_missing_dates_and_deduplication(db_session, monkeypatch):
    now = datetime(2026, 12, 12, 14, 0, 0, tzinfo=IST)
    admin = db_session.query(User).filter(User.email == "admin@avora.io").first()

    # Ensure clean local records don't collide
    cust = Customer(customer_code=f"CUST-{uuid.uuid4().hex[:6]}", name="Test Client", email="testclient@example.com")
    db_session.add(cust)
    db_session.flush()

    # Stale local design matching Scheduler task #718 (completed locally? no, still In Progress locally, completed in scheduler!)
    stale_local = Design(
        design_number="D-0718",
        title="Completed Linked Task",
        status="In Progress",
        expected_completion_date=date(2026, 12, 1),
    )
    # Native local design that IS overdue
    native_design = Design(
        design_number=f"NAT-{uuid.uuid4().hex[:4]}",
        title="Native Overdue Design",
        status="In Progress",
        expected_completion_date=date(2026, 12, 10),
    )
    # Local work order without slot
    unscheduled_wo = WorkOrder(
        work_order_number=f"WO-ATT-{uuid.uuid4().hex[:4]}",
        customer_id=cust.id,
        title="Unscheduled Local WO",
        status="Active",
        planned_end_date=date(2026, 12, 15),
    )
    # Local feedback with unresolved complaint vs resolved complaint
    unresolved_fb = Feedback(
        customer_id=cust.id,
        status="Received",
        submitted_customer_name="Complaint Client",
        complaints="Scratch on acrylic panel",
        received_at=now - timedelta(days=2),
    )
    resolved_fb = Feedback(
        customer_id=cust.id,
        status="Closed",
        submitted_customer_name="Resolved Client",
        complaints="Fixed issue",
        resolved_at=now - timedelta(hours=1),
    )
    db_session.add_all([stale_local, native_design, unscheduled_wo, unresolved_fb, resolved_fb])
    db_session.flush()

    # Pre-seed AttentionDate for approval:201 (3 days ago -> due today at 23:59:59 IST -> Upcoming!)
    # and approval:202 (4 days ago -> due yesterday at 23:59:59 IST -> High!)
    db_session.add_all([
        AttentionDate(record_key="approval:201", event_date=date(2026, 12, 9)),
        AttentionDate(record_key="approval:202", event_date=date(2026, 12, 8)),
        AttentionDate(record_key="work-confirmed:901", event_date=date(2026, 12, 11)),
    ])
    db_session.flush()

    scheduler_enquiries = [
        # 48h boundary: 48h ago -> High; 25h ago (due in 23h) -> Upcoming; 10h ago -> Not alerted
        {"id": 101, "sl_no": 101, "status": "New", "client_name": "C1", "project_name": "Enq Overdue", "designer_name": None, "linked_task_id": None, "target_date": None, "quotation_number": None, "follow_up_date": None, "job_card_date": None, "linked_work_confirmed_id": None, "job_card_no": None, "updated_at": (now - timedelta(hours=48)).isoformat(), "created_at": None},
        {"id": 102, "sl_no": 102, "status": "Details Pending", "client_name": "C2", "project_name": "Enq Upcoming", "designer_name": None, "linked_task_id": None, "target_date": None, "quotation_number": None, "follow_up_date": None, "job_card_date": None, "linked_work_confirmed_id": None, "job_card_no": None, "updated_at": (now - timedelta(hours=25)).isoformat(), "created_at": None},
        {"id": 103, "sl_no": 103, "status": "New", "client_name": "C3", "project_name": "Enq Fresh", "designer_name": None, "linked_task_id": None, "target_date": None, "quotation_number": None, "follow_up_date": None, "job_card_date": None, "linked_work_confirmed_id": None, "job_card_no": None, "updated_at": (now - timedelta(hours=10)).isoformat(), "created_at": None},
        # Designing with linked_task_id=719 and target_date=None -> must inherit task 719 deadline (Critical) and NOT duplicate task:719
        {"id": 104, "sl_no": 104, "status": "Designing", "client_name": "C4", "project_name": "Linked Design", "designer_name": "Alice", "linked_task_id": 719, "target_date": None, "quotation_number": None, "follow_up_date": None, "job_card_date": None, "linked_work_confirmed_id": None, "job_card_no": None, "updated_at": now.isoformat(), "created_at": None},
        # Designing with linked_task_id=718 (completed in scheduler) and target_date=None -> skipped
        {"id": 105, "sl_no": 105, "status": "Designing", "client_name": "C5", "project_name": "Completed Linked", "designer_name": "Bob", "linked_task_id": 718, "target_date": None, "quotation_number": None, "follow_up_date": None, "job_card_date": None, "linked_work_confirmed_id": None, "job_card_no": None, "updated_at": now.isoformat(), "created_at": None},
        # Approval pending: 201 (Upcoming), 202 (High), 203 (no date -> skipped until date entered)
        {"id": 201, "sl_no": 201, "status": "Design Approval Pending", "client_name": "C6", "project_name": "App Upcoming", "designer_name": "Alice", "linked_task_id": None, "target_date": None, "quotation_number": None, "follow_up_date": None, "job_card_date": None, "linked_work_confirmed_id": None, "job_card_no": None, "updated_at": now.isoformat(), "created_at": None},
        {"id": 202, "sl_no": 202, "status": "Design Approval Pending", "client_name": "C7", "project_name": "App High", "designer_name": "Alice", "linked_task_id": None, "target_date": None, "quotation_number": None, "follow_up_date": None, "job_card_date": None, "linked_work_confirmed_id": None, "job_card_no": None, "updated_at": now.isoformat(), "created_at": None},
        {"id": 203, "sl_no": 203, "status": "Design Approval Pending", "client_name": "C8", "project_name": "App NoDate", "designer_name": "Alice", "linked_task_id": None, "target_date": None, "quotation_number": None, "follow_up_date": None, "job_card_date": None, "linked_work_confirmed_id": None, "job_card_no": None, "updated_at": now.isoformat(), "created_at": None},
        # Quote sent with follow_up_date overdue -> High, enriched with Quotation Software client/project
        {"id": 301, "sl_no": 301, "status": "Quote Sent", "client_name": None, "project_name": None, "designer_name": None, "linked_task_id": None, "target_date": None, "quotation_number": "QT-500", "follow_up_date": "2026-12-10", "job_card_date": None, "linked_work_confirmed_id": None, "job_card_no": None, "updated_at": now.isoformat(), "created_at": None},
        # Work confirmed awaiting handoff for 2 days -> High; 303 already scheduled via card -> skipped
        {"id": 302, "sl_no": 302, "status": "Work Confirmed", "client_name": "C9", "project_name": "Handoff Due", "designer_name": None, "linked_task_id": None, "target_date": None, "quotation_number": "QT-501", "follow_up_date": None, "job_card_date": "2026-12-09", "linked_work_confirmed_id": 801, "job_card_no": "JC-801", "updated_at": now.isoformat(), "created_at": None},
        {"id": 303, "sl_no": 303, "status": "Work Confirmed", "client_name": "C10", "project_name": "Already Scheduled", "designer_name": None, "linked_task_id": None, "target_date": None, "quotation_number": None, "follow_up_date": None, "job_card_date": "2026-12-09", "linked_work_confirmed_id": 802, "job_card_no": "JC-802", "updated_at": now.isoformat(), "created_at": None},
    ]

    scheduler_tasks = [
        {"id": 718, "title": "Completed Linked Task", "status": "completed", "deadline_at": "2026-12-01T18:00", "name": "Bob"},
        {"id": 719, "title": "Overdue Linked Task", "status": "pending", "deadline_at": "2026-12-11T18:00", "name": "Alice"},
        {"id": 720, "title": "Upcoming Unlinked Task", "status": "pending", "deadline_at": "2026-12-12T18:00", "name": "Charlie"},
    ]

    scheduler_complaints = [
        {"id": 401, "sl_no": 1, "status": "pending", "client_name": "Angry Client", "complaint_details": "Broken hinge", "complaint_date": "2026-12-10", "rectified_date": None},
        {"id": 402, "sl_no": 2, "status": "rectified", "client_name": "Happy Client", "complaint_details": "Fixed", "complaint_date": "2026-12-09", "rectified_date": "2026-12-11"},
    ]

    # Scheduled slot for JC-802 (clears handoff:303 and job:802!) + overdue slot for JC-803
    slot_802 = ProductionSlot(
        code="SLOT-802",
        work_order_code="JC-802",
        scheduler_job_id="802",
        client="C10",
        title="Scheduled Job",
        bay="CNC Bay 1",
        stage="Cutting",
        start_date=date(2026, 12, 10),
        end_date=date(2026, 12, 15),
        start_time="08:00",
        end_time="17:00",
        status="allocated",
    )
    slot_overdue = ProductionSlot(
        code="SLOT-803",
        work_order_code="JC-803",
        scheduler_job_id="803",
        client="C11",
        title="Overdue Slot",
        bay="CNC Bay 2",
        stage="Assembly",
        start_date=date(2026, 12, 8),
        end_date=date(2026, 12, 11),
        start_time="08:00",
        end_time="17:00",
        status="allocated",
    )
    db_session.add_all([slot_802, slot_overdue])
    db_session.flush()

    def fake_source_rows(system, query):
        if system == SOURCE_QUOTATIONS:
            return [{"quote_no": "QT-500", "client_name": "Quote Client", "project_name": "Quote Project"}]
        if "FROM public.enquiries_register" in query:
            return scheduler_enquiries
        if "FROM public.tasks" in query:
            return scheduler_tasks
        if "FROM public.complaints_register" in query:
            return scheduler_complaints
        return []

    def fake_production(date_from, date_to, **kwargs):
        return [
            {"id": "802", "enquiry_id": None, "job_card_no": "JC-802", "job_card_date": "2026-12-10", "project_name": "Scheduled Job", "client_name": "C10", "production_status": "Production"},
            {"id": "804", "enquiry_id": None, "job_card_no": "JC-804", "job_card_date": "2026-12-10", "project_name": "Unscheduled Job", "client_name": "C12", "production_status": "Production"},
            {"id": "805", "enquiry_id": None, "job_card_no": "JC-805", "job_card_date": "2026-12-10", "project_name": "Completed Job", "client_name": "C13", "production_status": "Completed"},
        ]

    def fake_accounts(ledger):
        if ledger == "purchases":
            return [
                {"id": 900, "reference": "PO-900", "document_number": "INV-900", "party_name": "Vendor A", "description": "Boards", "balance": Decimal("5000"), "status": "pending", "due_date": "2026-12-10"},
                {"id": 902, "reference": "PO-902", "document_number": "INV-902", "party_name": "Vendor Paid", "description": "Paid", "balance": Decimal("0"), "status": "paid", "due_date": "2026-12-01"},
            ]
        return [
            {"id": 901, "reference": "JC-901", "document_number": "QT-901", "party_name": "Debtor A", "description": "Signage", "balance": Decimal("12000"), "status": "partially_billed", "due_date": None},
            {"id": 903, "reference": "JC-903", "document_number": "QT-903", "party_name": "Debtor NoDate", "description": "Signage", "balance": Decimal("9000"), "status": "pending", "due_date": None},
        ]

    monkeypatch.setattr(attention, "uses_original_databases", lambda db: True)
    monkeypatch.setattr(attention, "source_rows", fake_source_rows)
    monkeypatch.setattr(attention, "read_original_production", fake_production)
    monkeypatch.setattr(attention, "read_scheduler_accounts", fake_accounts)

    queue = collect(db_session, admin, FINANCE_VIEW_ROLES, FINANCE_EDIT_ROLES, now=now)
    items = {item.key: item for item in queue.ordered()}

    # Enquiries thresholds
    assert items["enquiry:101"].priority == "High"
    assert items["enquiry:102"].priority == "Upcoming"
    assert "enquiry:103" not in items

    # Designs deduplication & IST deadline
    assert "designing:104" in items and items["designing:104"].priority == "Critical"
    assert "task:719" not in items  # deduplicated into designing:104
    assert "designing:105" not in items and "task:718" not in items  # completed in scheduler
    assert f"design:{stale_local.id}" not in items  # D-0718 skipped when scheduler active
    assert f"design:{native_design.id}" in items  # native design kept
    assert items["task:720"].priority == "Upcoming"  # 18:00 IST vs 14:00 IST = 4h (<24h)

    # Approval dates & missing dates
    assert items["approval:201"].priority == "Upcoming"
    assert items["approval:202"].priority == "High"
    assert "approval:203" not in items
    assert "approval:203" in queue.records  # editable even before date set

    # Quotations follow-up enrichment & handoff deduplication
    assert items["follow:301"].client == "Quote Client"
    assert items["follow:301"].priority == "High"
    assert items["handoff:302"].priority == "High"
    assert "handoff:303" not in items  # cleared by slot_802

    # Production scheduling & completion
    assert "job:802" not in items  # cleared by slot_802
    assert "job:804" in items and items["job:804"].priority == "High"
    assert "job:805" not in items  # completed job disappears
    assert f"slot:{slot_overdue.id}" in items and items[f"slot:{slot_overdue.id}"].priority == "Critical"
    assert f"job:{unscheduled_wo.id}" in items

    # Accounts vendor + customer payment deadlines
    assert "purchases:900" in items and items["purchases:900"].priority == "Critical"
    assert "purchases:902" not in items  # settled
    assert "work-confirmed:901" in items and items["work-confirmed:901"].priority == "Critical"
    assert "work-confirmed:903" not in items  # missing due date skipped

    # Feedback complaints
    assert "complaint:401" in items and items["complaint:401"].priority == "Critical"
    assert "complaint:402" not in items
    assert f"feedback:{unresolved_fb.id}" in items
    assert f"feedback:{resolved_fb.id}" not in items

    # Ordering: Critical first, then High, then Upcoming
    priorities = [item.priority for item in queue.ordered()]
    assert priorities == sorted(priorities, key=lambda p: ("Critical", "High", "Upcoming").index(p))

    db_session.rollback()


def test_attention_api_counts_permissions_and_source_failure(client, db_session, monkeypatch):
    monkeypatch.setattr(attention, "uses_original_databases", lambda db: True)

    def failing_source_rows(system, query):
        raise OperationalError("SELECT 1", {}, Exception("Connection refused"))

    monkeypatch.setattr(attention, "source_rows", failing_source_rows)
    monkeypatch.setattr(attention, "read_original_production", lambda *a, **kw: [])
    monkeypatch.setattr(attention, "read_scheduler_accounts", lambda ledger: (_ for _ in ()).throw(OperationalError("SELECT 1", {}, Exception("Connection refused"))))

    admin_headers = _admin_headers(client)

    # Clear local items that might trigger so we also confirm no synthetic "All operations on schedule"
    overview_res = client.get("/api/dashboard/overview", headers=admin_headers)
    assert overview_res.status_code == 200
    overview = overview_res.json()
    assert "Designer Scheduler" in overview["unavailable_sources"]
    assert all(item["title"] != "All operations on schedule" for item in overview["action_items"])

    items_res = client.get("/api/dashboard/attention-items?page=1&page_size=10", headers=admin_headers)
    assert items_res.status_code == 200
    body = items_res.json()
    counts = body["counts"]
    assert overview["snapshot"]["needs_attention_count"] == counts["critical"] + counts["high"] + counts["upcoming"]
    assert body["total"] == overview["snapshot"]["needs_attention_count"]
    assert overview["action_items"] == body["items"][:5]

    # Non-finance user cannot access accounts attention-items or edit accounts dates
    design_role = db_session.query(Role).filter(Role.name == "Design Team").first()
    non_fin = User(
        email=f"design_only_{uuid.uuid4().hex[:6]}@avora.io",
        full_name="Design Only",
        hashed_password=get_password_hash("Password@123"),
        is_active=True,
        is_superuser=False,
    )
    if design_role:
        non_fin.roles.append(design_role)
    db_session.add(non_fin)
    db_session.commit()

    login_res = client.post("/api/auth/login", json={"email": non_fin.email, "password": "Password@123"})
    design_headers = {"Authorization": f"Bearer {login_res.json()['access_token']}"}

    forbidden_items = client.get("/api/dashboard/attention-items?department=accounts", headers=design_headers)
    assert forbidden_items.status_code == 403

    forbidden_date = client.put(
        "/api/dashboard/attention-dates",
        json={"record_key": "work-confirmed:999", "event_date": "2026-12-20"},
        headers=design_headers,
    )
    assert forbidden_date.status_code == 403

    # Design user CAN set a design approval date, and Admin CAN set an accounts payment date
    ok_design_date = client.put(
        "/api/dashboard/attention-dates",
        json={"record_key": "approval:999", "event_date": "2026-12-10"},
        headers=design_headers,
    )
    assert ok_design_date.status_code == 200
    assert ok_design_date.json()["event_date"] == "2026-12-10"

    ok_accounts_date = client.put(
        "/api/dashboard/attention-dates",
        json={"record_key": "work-confirmed:999", "event_date": "2026-12-15"},
        headers=admin_headers,
    )
    assert ok_accounts_date.status_code == 200
    assert ok_accounts_date.json()["event_date"] == "2026-12-15"
