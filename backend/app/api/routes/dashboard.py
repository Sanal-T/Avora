import uuid
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from typing import Annotated, Any
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy import func, literal, select, union_all
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, joinedload

from app.api.deps import get_current_active_user, get_db, require_roles
from app.api.routes.accounts import FINANCE_EDIT_ROLES, FINANCE_VIEW_ROLES
from app.models.auth import Department, User
from app.models.customer import Customer
from app.models.design import Design
from app.models.enquiry import Enquiry, EnquiryStatusHistory
from app.models.feedback import Feedback
from app.models.production import WorkOrder
from app.models.quotation import Quotation, QuotationFollowUp, QuotationStatusHistory
from app.api.routes.sync_mirrors import READ_ROLES
from app.models.sync_mirrors import SyncComplaint, SyncDesignTask, SyncEnquiry, SyncQuotation
from app.schemas.production import ProductionSummaryResponse
from app.sync.mirror_readers import map_sync_production_status
from app.sync.source_readers import original_activity_rows, original_staff_names, read_original_production, read_original_rows, read_scheduler_finance_totals, uses_original_databases, uses_scheduler_workflow
from app.services import (
    design_service,
    enquiry_service,
    feedback_service,
    production_service,
    project_service,
    quotation_service,
)
from app.services.attention import (
    ActionItem as AttentionActionItem,
    EDIT_ROLES,
    FollowUpRemark,
    collect as collect_attention,
    save_attention_date,
)

router = APIRouter()


class Metric(BaseModel):
    label: str
    value: str


class DepartmentSummary(BaseModel):
    id: str
    name: str
    primary_value: str
    primary_label: str
    metrics: list[Metric]
    trend: str


class PriorityCounts(BaseModel):
    critical: int = 0
    high: int = 0
    upcoming: int = 0


class ActionItem(BaseModel):
    title: str
    description: str
    department_id: str


class ActivityItem(BaseModel):
    title: str
    category: str
    time_ago: str


class OverallBusinessSnapshot(BaseModel):
    active_pipeline_value: str
    open_work_count: int
    needs_attention_count: int
    attention_counts: PriorityCounts = PriorityCounts()


class DashboardOverview(BaseModel):
    source: str
    date_from: date | None
    date_to: date | None
    snapshot: OverallBusinessSnapshot
    departments: list[DepartmentSummary]
    action_items: list[AttentionActionItem]
    attention_counts: PriorityCounts = PriorityCounts()
    unavailable_sources: list[str] = []
    recent_activities: list[ActivityItem]


class AttentionItemsResponse(BaseModel):
    total: int
    page: int
    page_size: int
    counts: PriorityCounts
    department_counts: dict[str, int]
    items: list[AttentionActionItem]
    unavailable_sources: list[str] = []


class AttentionDatesResponse(BaseModel):
    items: list[AttentionActionItem]
    unavailable_sources: list[str] = []


class AttentionDateUpdate(BaseModel):
    record_key: str
    event_date: date | None = None


def _format_inr(amount: Decimal) -> str:
    val = float(amount)
    if val >= 10000000:
        return f"₹{val / 10000000:.2f}Cr"
    elif val >= 100000:
        return f"₹{val / 100000:.1f}L"
    elif val >= 1000:
        return f"₹{val / 1000:.1f}k"
    return f"₹{val:.0f}"


def _build_enquiries_summary(db: Session, date_from: date | None = None, date_to: date | None = None) -> tuple[DepartmentSummary, Any]:
    enq_summary = enquiry_service.get_enquiry_summary(db, date_from=date_from, date_to=date_to)
    card = DepartmentSummary(
        id="enquiries",
        name="Enquiries",
        primary_value=str(enq_summary.total_enquiries),
        primary_label="Total enquiries",
        metrics=[
            Metric(label="Qualified", value=str(enq_summary.qualified_enquiries)),
            Metric(label="Pending", value=str(enq_summary.pending_enquiries)),
            Metric(label="Converted", value=str(enq_summary.converted_enquiries)),
        ],
        trend=f"{enq_summary.conversion_rate}% conversion",
    )
    return card, enq_summary


def _build_designs_summary(db: Session, date_from: date | None = None, date_to: date | None = None) -> tuple[DepartmentSummary, Any]:
    des_summary = design_service.get_design_summary(db, date_from=date_from, date_to=date_to)
    card = DepartmentSummary(
        id="designs",
        name="Designs",
        primary_value=str(des_summary.total_designs),
        primary_label="Total designs",
        metrics=[
            Metric(label="Pending", value=str(des_summary.pending_designs)),
            Metric(label="In progress", value=str(des_summary.in_progress_designs)),
            Metric(label="Completed", value=str(des_summary.completed_designs)),
            Metric(label="Dropped", value=str(des_summary.dropped_designs)),
        ],
        trend=f"{des_summary.overdue_designs} overdue" if des_summary.overdue_designs > 0 else "On schedule",
    )
    return card, des_summary


def _build_quotations_summary(db: Session, date_from: date | None = None, date_to: date | None = None) -> tuple[DepartmentSummary, Any]:
    q_summary = quotation_service.get_quotation_summary(db, date_from=date_from, date_to=date_to)
    converted = q_summary.converted_quotations
    if uses_scheduler_workflow(db):
        converted = len(read_original_rows(db, SyncEnquiry, date_from, date_to, source_status="work confirmed"))
    card = DepartmentSummary(
        id="quotations",
        name="Quotations",
        primary_value=_format_inr(q_summary.total_value),
        primary_label="Quotation value",
        metrics=[
            Metric(label="Approved", value=str(q_summary.approved_quotations)),
            Metric(label="Pending", value=str(q_summary.pending_quotations)),
            Metric(label="Converted", value=str(converted)),
        ],
        trend=f"{_format_inr(q_summary.approved_value)} approved",
    )
    return card, q_summary


def _build_production_summary(db: Session, date_from: date | None = None, date_to: date | None = None) -> tuple[DepartmentSummary, Any]:
    workflow = uses_scheduler_workflow(db)
    local_summary = production_service.get_production_summary(db, date_from=date_from, date_to=date_to, native_only=workflow)
    if workflow:
        rows = read_original_production(date_from, date_to, workflow_only=True)
        completed = sum(map_sync_production_status(row["production_status"]) == "completed" for row in rows)
        prod_summary = ProductionSummaryResponse(
            total_work_orders=len(rows) + local_summary.total_work_orders,
            active_work_orders=len(rows) - completed + local_summary.active_work_orders,
            completed_work_orders=completed + local_summary.completed_work_orders,
            delayed_work_orders=local_summary.delayed_work_orders,
            on_time_completion_rate=0.0,
        )
    else:
        prod_summary = local_summary
    card = DepartmentSummary(
        id="production",
        name="Production",
        primary_value=str(prod_summary.total_work_orders),
        primary_label="Production jobs",
        metrics=[
            Metric(label="Active", value=str(prod_summary.active_work_orders)),
            Metric(label="Completed", value=str(prod_summary.completed_work_orders)),
        ] + ([] if workflow else [
            Metric(label="Delayed", value=str(prod_summary.delayed_work_orders)),
        ]),
        trend="From the Enquiry Register" if workflow else (
            f"{prod_summary.delayed_work_orders} need attention" if prod_summary.delayed_work_orders > 0
            else f"{prod_summary.on_time_completion_rate}% on time"
        ),
    )
    return card, prod_summary


def _build_feedback_summary(db: Session, date_from: date | None = None, date_to: date | None = None) -> tuple[DepartmentSummary, Any]:
    fb_summary = feedback_service.get_feedback_summary(db, date_from=date_from, date_to=date_to)
    card = DepartmentSummary(
        id="feedback",
        name="Feedback",
        primary_value=str(fb_summary.total_feedback),
        primary_label="Feedback records",
        metrics=[
            Metric(label="Received", value=str(fb_summary.received_feedback)),
            Metric(label="Awaiting", value=str(fb_summary.awaiting_feedback)),
        ],
        trend=f"{fb_summary.response_rate}% response rate",
    )
    return card, fb_summary


def _has_finance_view_access(user: User) -> bool:
    if user.is_superuser:
        return True
    user_role_names = {r.name for r in user.roles}
    return any(role in user_role_names for role in FINANCE_VIEW_ROLES)


def _build_accounts_summary() -> DepartmentSummary:
    try:
        totals = read_scheduler_finance_totals()
    except SQLAlchemyError:
        totals = None
    if totals is None:
        return DepartmentSummary(
            id="accounts", name="Accounts", primary_value="Unavailable",
            primary_label="Balance receivables", metrics=[], trend="Scheduler finance unavailable",
        )
    return DepartmentSummary(
        id="accounts",
        name="Accounts",
        primary_value=f"₹{totals.receivables:,.2f}".removesuffix(".00"),
        primary_label="Balance receivables",
        metrics=[
            Metric(label="Advances received", value=f"₹{totals.advances:,.2f}".removesuffix(".00")),
            Metric(label="Pending payables", value=f"₹{totals.payables:,.2f}".removesuffix(".00")),
            Metric(label="Work confirmed", value=str(totals.jobs)),
        ],
        trend=f"{totals.purchase_count} purchases · all time",
    )


def build_department_summaries(db: Session, date_from: date | None = None, date_to: date | None = None) -> list[DepartmentSummary]:
    summaries, _ = build_department_summaries_with_data(db, date_from, date_to)
    return summaries


def build_department_summaries_with_data(
    db: Session,
    date_from: date | None = None,
    date_to: date | None = None,
    include_accounts: bool = True,
    unavailable: list[str] | None = None,
) -> tuple[list[DepartmentSummary], dict[str, Any]]:
    summaries = []
    raw_data = {}
    builders = [
        ("enquiries", _build_enquiries_summary),
        ("designs", _build_designs_summary),
        ("quotations", _build_quotations_summary),
        ("production", _build_production_summary),
        ("feedback", _build_feedback_summary),
    ]
    if include_accounts:
        builders.insert(-1, ("accounts", lambda *_: (_build_accounts_summary(), None)))
    for department, build in builders:
        try:
            card, data = build(db, date_from, date_to)
        except (SQLAlchemyError, ConnectionError, OSError):
            if unavailable is None:
                raise
            db.rollback()
            unavailable.append(department.title())
            card = DepartmentSummary(id=department, name=department.title(), primary_value="—",
                                     primary_label="Data unavailable", metrics=[], trend=None)
            data = None
        summaries.append(card)
        raw_data[department] = data
    return summaries, raw_data


def recent_design_alerts(db: Session, current_user: User):
    queue = collect_attention(db, current_user, FINANCE_VIEW_ROLES, FINANCE_EDIT_ROLES)
    queue.restrict_to_recent_designs()
    return queue


def build_action_items(db: Session, current_user: User | None = None) -> list[AttentionActionItem]:
    if current_user is None:
        return []
    return recent_design_alerts(db, current_user).latest_designs()


def _format_time_ago(dt: datetime | None) -> str:
    if not dt:
        return "Recently"
    if dt.tzinfo is not None:
        now = datetime.now(dt.tzinfo)
    else:
        now = datetime.now(timezone.utc).replace(tzinfo=None)
    diff = now - dt
    total_seconds = int(diff.total_seconds())

    if total_seconds < 0:
        return dt.strftime("%b %d, %I:%M %p")
    elif total_seconds < 60:
        return "Just now"
    elif total_seconds < 3600:
        mins = total_seconds // 60
        return f"{mins}m ago"
    elif total_seconds < 86400 and dt.date() == now.date():
        hours = total_seconds // 3600
        return f"{hours}h ago"
    elif (now.date() - dt.date()).days == 1:
        return f"Yesterday, {dt.strftime('%I:%M %p')}"
    elif total_seconds < 7 * 86400:
        days = (now.date() - dt.date()).days
        return f"{days}d ago"
    else:
        return dt.strftime("%b %d, %I:%M %p")


def _normalize_dt(dt: datetime | None) -> datetime:
    if dt is None:
        return datetime.min.replace(tzinfo=timezone.utc)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _coerce_dt(dt: Any) -> datetime | None:
    if dt is None:
        return None
    if isinstance(dt, datetime):
        return dt
    if isinstance(dt, str):
        try:
            return datetime.fromisoformat(dt.replace("Z", "+00:00"))
        except ValueError:
            return None
    return None


def build_recent_activities(db: Session) -> list[ActivityItem]:
    q_sel = (
        select(
            func.coalesce(Quotation.updated_at, Quotation.created_at).label("ts"),
            literal("Quotation").label("category"),
            Quotation.quotation_number.label("ref_num"),
            Quotation.status.label("status_val"),
            literal("").label("extra_text"),
        )
        .where(Quotation.is_deleted == False)
        .order_by(func.coalesce(Quotation.updated_at, Quotation.created_at).desc())
        .limit(6)
    )
    d_sel = (
        select(
            func.coalesce(Design.updated_at, Design.created_at).label("ts"),
            literal("Design").label("category"),
            Design.design_number.label("ref_num"),
            Design.status.label("status_val"),
            Design.title.label("extra_text"),
        )
        .where(Design.is_deleted == False)
        .order_by(func.coalesce(Design.updated_at, Design.created_at).desc())
        .limit(6)
    )
    w_sel = (
        select(
            func.coalesce(WorkOrder.updated_at, WorkOrder.created_at).label("ts"),
            literal("Production").label("category"),
            WorkOrder.work_order_number.label("ref_num"),
            WorkOrder.status.label("status_val"),
            literal("").label("extra_text"),
        )
        .where(WorkOrder.is_deleted == False)
        .order_by(func.coalesce(WorkOrder.updated_at, WorkOrder.created_at).desc())
        .limit(6)
    )
    e_sel = (
        select(
            Enquiry.created_at.label("ts"),
            literal("Enquiry").label("category"),
            Enquiry.enquiry_number.label("ref_num"),
            Enquiry.status.label("status_val"),
            func.coalesce(Customer.name, "Client").label("extra_text"),
        )
        .select_from(Enquiry)
        .outerjoin(Customer, Enquiry.customer_id == Customer.id)
        .where(Enquiry.is_deleted == False)
        .order_by(Enquiry.created_at.desc())
        .limit(6)
    )
    sq_sel = (
        select(
            func.coalesce(SyncQuotation.source_updated_at, SyncQuotation.last_synced_at).label("ts"),
            literal("Quotation").label("category"),
            func.coalesce(SyncQuotation.quote_no, SyncQuotation.quote_id, SyncQuotation.source_pk).label("ref_num"),
            func.coalesce(SyncQuotation.approval_status, SyncQuotation.source_status, "Pending").label("status_val"),
            func.coalesce(SyncQuotation.client_name, "").label("extra_text"),
        )
        .where(SyncQuotation.is_deleted == False)
        .order_by(func.coalesce(SyncQuotation.source_updated_at, SyncQuotation.last_synced_at).desc())
        .limit(6)
    )
    se_sel = (
        select(
            func.coalesce(SyncEnquiry.source_updated_at, SyncEnquiry.last_synced_at).label("ts"),
            literal("Enquiry").label("category"),
            func.concat("ENQ-", func.coalesce(SyncEnquiry.sl_no, 0)).label("ref_num"),
            func.coalesce(SyncEnquiry.source_status, "Pending").label("status_val"),
            func.coalesce(SyncEnquiry.client_name, "Client").label("extra_text"),
        )
        .where(SyncEnquiry.is_deleted == False)
        .order_by(func.coalesce(SyncEnquiry.source_updated_at, SyncEnquiry.last_synced_at).desc())
        .limit(6)
    )
    sd_sel = (
        select(
            func.coalesce(SyncDesignTask.source_updated_at, SyncDesignTask.last_synced_at).label("ts"),
            literal("Design").label("category"),
            func.concat("TSK-", SyncDesignTask.source_pk).label("ref_num"),
            func.coalesce(SyncDesignTask.source_status, "Pending").label("status_val"),
            func.coalesce(SyncDesignTask.title, "").label("extra_text"),
        )
        .where(SyncDesignTask.is_deleted == False, SyncDesignTask.is_break == False)
        .order_by(func.coalesce(SyncDesignTask.source_updated_at, SyncDesignTask.last_synced_at).desc())
        .limit(6)
    )

    queries = [q_sel, d_sel, w_sel, e_sel]
    direct = uses_original_databases(db)
    if not direct:
        queries.extend([sq_sel, se_sel, sd_sel])
    combined = union_all(*(select(query.subquery()) for query in queries)).subquery()
    rows = list(db.execute(select(combined).order_by(combined.c.ts.desc()).limit(6)))
    if direct:
        rows.extend(original_activity_rows())
        rows.sort(key=lambda row: _normalize_dt(_coerce_dt(row.ts)), reverse=True)
        rows = rows[:6]

    activities: list[ActivityItem] = []
    for row in rows:
        ts = _coerce_dt(row.ts)
        cat = row.category
        ref = row.ref_num
        st = row.status_val or ""
        extra = row.extra_text or ""
        if cat == "Quotation":
            title = f"Quotation {ref} status is {st}"
        elif cat == "Design":
            title = f"Design {ref} '{extra[:30]}' {st.lower()}"
        elif cat == "Production":
            title = f"Work order {ref} is {st.lower()}"
        else:
            title = f"New enquiry {ref} from {extra or 'Client'}"
        activities.append(ActivityItem(title=title, category=cat, time_ago=_format_time_ago(ts)))
    return activities


@router.get("/overview", response_model=DashboardOverview)
def get_overview(
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_active_user)],
    date_from: Annotated[date | None, Query()] = None,
    date_to: Annotated[date | None, Query()] = None,
) -> DashboardOverview:
    if date_from and date_to and date_from > date_to:
        raise HTTPException(status_code=422, detail="date_from must not be after date_to")

    unavailable: list[str] = []
    summaries, raw_data = build_department_summaries_with_data(
        db,
        date_from,
        date_to,
        include_accounts=_has_finance_view_access(current_user),
        unavailable=unavailable,
    )
    attention_queue = recent_design_alerts(db, current_user)
    ordered_alerts = attention_queue.latest_designs()
    raw_counts = attention_queue.counts()
    priority_counts = PriorityCounts(
        critical=raw_counts["Critical"],
        high=raw_counts["High"],
        upcoming=raw_counts["Upcoming"],
    )
    try:
        activities = build_recent_activities(db)
    except (SQLAlchemyError, ConnectionError, OSError):
        db.rollback()
        activities = []
        unavailable.append("Activity stream")

    # Compute overall snapshot directly from already-calculated department summaries (ZERO duplicate queries!)
    q_summary = raw_data["quotations"]
    prod_summary = raw_data["production"]
    des_summary = raw_data["designs"]

    snapshot = OverallBusinessSnapshot(
        active_pipeline_value=_format_inr(q_summary.total_value) if q_summary else "—",
        open_work_count=(prod_summary.active_work_orders if prod_summary else 0)
        + (des_summary.in_progress_designs if des_summary else 0)
        + (q_summary.pending_quotations if q_summary else 0),
        needs_attention_count=sum(raw_counts.values()),
        attention_counts=priority_counts,
    )

    return DashboardOverview(
        source="database",
        date_from=date_from,
        date_to=date_to,
        snapshot=snapshot,
        departments=summaries,
        action_items=ordered_alerts[:5],
        attention_counts=priority_counts,
        unavailable_sources=sorted(set(unavailable + attention_queue.unavailable_sources)),
        recent_activities=activities,
    )


@router.get("/attention-items", response_model=AttentionItemsResponse)
def get_attention_items(
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_active_user)],
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=200),
    department: str | None = None,
    priority: str | None = None,
    search: str | None = None,
) -> AttentionItemsResponse:
    attention_queue = recent_design_alerts(db, current_user)
    dept_filter = department.strip().lower() if department and department.strip() else None
    if dept_filter and dept_filter != "all" and not attention_queue.can_view_department(dept_filter):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Operation not permitted for department: {dept_filter}",
        )

    prio_filter = priority.strip().lower() if priority and priority.strip() else None
    search_term = search.strip().lower() if search and search.strip() else None

    items = attention_queue.latest_designs()
    if dept_filter and dept_filter != "all":
        items = [item for item in items if item.department_id == dept_filter]
    if prio_filter and prio_filter != "all":
        items = [item for item in items if (item.priority or "").lower() == prio_filter]
    if search_term:
        items = [
            item
            for item in items
            if any(
                search_term in (value or "").lower()
                for value in (
                    item.reference,
                    item.client,
                    item.project,
                    item.title,
                    item.description,
                    item.owner,
                    item.department_id,
                    item.status,
                )
            )
        ]

    raw_counts = attention_queue.counts()
    priority_counts = PriorityCounts(
        critical=raw_counts["Critical"],
        high=raw_counts["High"],
        upcoming=raw_counts["Upcoming"],
    )
    start = (page - 1) * page_size
    return AttentionItemsResponse(
        total=len(items),
        page=page,
        page_size=page_size,
        counts=priority_counts,
        department_counts=attention_queue.department_counts(),
        items=items[start : start + page_size],
        unavailable_sources=attention_queue.unavailable_sources,
    )


@router.get("/attention-dates", response_model=AttentionDatesResponse)
def get_attention_dates(
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_active_user)],
    department: str | None = None,
) -> AttentionDatesResponse:
    attention_queue = collect_attention(db, current_user, FINANCE_VIEW_ROLES, FINANCE_EDIT_ROLES)
    dept_filter = department.strip().lower() if department and department.strip() else None
    if dept_filter and dept_filter != "all" and not attention_queue.can_view_department(dept_filter):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Operation not permitted for department: {dept_filter}",
        )
    records = list(attention_queue.records.values())
    if dept_filter and dept_filter != "all":
        records = [item for item in records if item.department_id == dept_filter]
    keys = [item.key for item in records if item.department_id == "quotations"]
    if keys:
        remarks = dict(db.query(FollowUpRemark.record_key, FollowUpRemark.remarks)
                       .filter(FollowUpRemark.record_key.in_(keys)).all())
        for item in records:
            item.remarks = remarks.get(item.key, "")
    records.sort(key=lambda item: (item.event_date is not None, item.event_date or date.max, item.reference, item.key))
    return AttentionDatesResponse(items=records, unavailable_sources=attention_queue.unavailable_sources)


class RemarkUpdate(BaseModel):
    record_key: str = Field(max_length=180, pattern=r"^(follow|local-follow):[a-zA-Z0-9-]+$")
    remarks: str = Field(max_length=2000)


@router.put("/follow-up-remarks")
def save_remark(
    payload: RemarkUpdate,
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[User, Depends(require_roles(list(EDIT_ROLES["quotations"])))],
):
    queue = collect_attention(db, current_user, FINANCE_VIEW_ROLES, FINANCE_EDIT_ROLES)
    if payload.record_key not in queue.records:
        raise HTTPException(404, "Follow-up unavailable. Refresh and try again.")
    remarks = payload.remarks.strip()
    insert = sqlite_insert if db.get_bind().dialect.name == "sqlite" else pg_insert
    statement = insert(FollowUpRemark).values(record_key=payload.record_key, remarks=remarks)
    db.execute(statement.on_conflict_do_update(index_elements=["record_key"], set_={"remarks": remarks}))
    from app.services.audit_service import log_audit_action
    log_audit_action(db, action="UPDATE", entity_type="quotation_follow_up_remark", entity_id=payload.record_key,
                     user_id=current_user.id, changes_summary=f"{payload.record_key}: {remarks}", commit=False)
    db.commit()
    return {"remarks": remarks}


@router.put("/attention-dates")
def upsert_attention_date(
    payload: AttentionDateUpdate,
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_active_user)],
):
    saved = save_attention_date(db, payload.record_key, payload.event_date, current_user, FINANCE_EDIT_ROLES)
    return {"record_key": payload.record_key, "event_date": saved}


@router.get("/{department_id}/summary", response_model=DepartmentSummary)
def get_department_summary(
    department_id: str,
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_active_user)],
    date_from: Annotated[date | None, Query()] = None,
    date_to: Annotated[date | None, Query()] = None,
) -> DepartmentSummary:
    # Only calculate the single requested department rather than all six!
    if department_id == "enquiries":
        card, _ = _build_enquiries_summary(db, date_from, date_to)
        return card
    elif department_id == "designs":
        card, _ = _build_designs_summary(db, date_from, date_to)
        return card
    elif department_id == "quotations":
        card, _ = _build_quotations_summary(db, date_from, date_to)
        return card
    elif department_id == "production":
        card, _ = _build_production_summary(db, date_from, date_to)
        return card
    elif department_id == "feedback":
        card, _ = _build_feedback_summary(db, date_from, date_to)
        return card
    elif department_id == "projects":
        p_sum = project_service.get_project_summary(db)
        return DepartmentSummary(
            id="projects",
            name="Projects",
            primary_value=str(p_sum.total_projects),
            primary_label="Total projects",
            metrics=[
                Metric(label="Approved", value=str(p_sum.approved_projects)),
                Metric(label="In Production", value=str(p_sum.in_production_projects)),
                Metric(label="Closed", value=str(p_sum.closed_projects)),
            ],
            trend=f"{p_sum.delayed_projects} delayed" if p_sum.delayed_projects > 0 else "On schedule",
        )
    elif department_id == "accounts":
        if not _has_finance_view_access(current_user):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Operation not permitted. Required roles: {FINANCE_VIEW_ROLES}",
            )
        return _build_accounts_summary()

    raise HTTPException(status_code=404, detail="Unknown dashboard department")


REGISTER_FIELDS = {
    "quotations": (SyncQuotation, "quote_no quote_id quote_version project_name client_name selected_option_label active_option_index source_rounded_total source_tax_amount include_tax source_grand_total source_status approval_status"),
    "enquiries": (SyncEnquiry, "sl_no project_name client_name designer_name linked_task_source_pk source_status quotation_number quotation_amount remarks"),
    "designs": (SyncDesignTask, "title assignee_source_pk task_date priority source_status reason"),
    "complaints": (SyncComplaint, "sl_no client_name complaint_details rectified_by source_status"),
}


@router.get("/production/jobs")
def get_dashboard_production_jobs(
    db: Annotated[Session, Depends(get_db)],
    _: Annotated[User, Depends(require_roles(READ_ROLES))],
    date_from: date | None = None,
    date_to: date | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=100),
    search: str | None = Query(None, max_length=200),
    dashboard_filter: str | None = None,
):
    workflow = uses_scheduler_workflow(db)
    rows = read_original_production(date_from, date_to, workflow_only=True) if workflow else []
    _, local = production_service.list_work_orders(
        db, page_size=None, date_from=date_from, date_to=date_to, compact=True,
    )
    scheduler = [
        dict(row, status_group=map_sync_production_status(row["production_status"])) for row in rows
    ]
    jobs = []
    for row in scheduler:
        reference = (row["job_card_no"] or "").strip() or f"ENQ-{row['enquiry_number'] or row['enquiry_id']}"
        jobs.append((row["record_date"], str(row["id"]), row["status_group"],
                     (reference, row["project_name"], row["client_name"], row["remarks"],
                      row["confirmed_quotation_no"], row["production_status"]), row, None))
    for order in local:
        state = order.status.casefold()
        group = state if state in {"completed", "cancelled", "delayed"} else "active"
        jobs.append((order.created_at.date(), str(order.id), group,
                     (order.work_order_number, order.title, order.customer_name, order.customer_company,
                      order.status, order.notes), None, order))

    term = (search or "").strip().casefold()
    matches = []
    for job in jobs:
        _, _, group, fields, _, _ = job
        if dashboard_filter and dashboard_filter != group and (dashboard_filter, group) != ("active", "delayed"):
            continue
        if term and not any(term in str(field).casefold() for field in (*fields, group) if field):
            continue
        matches.append(job)
    matches.sort(key=lambda job: (job[0] or date.min, job[1]), reverse=True)
    start = (page - 1) * page_size
    return {"total": len(matches), "workflow": workflow, "items": [
        {"scheduler": row, "local": order} for _, _, _, _, row, order in matches[start:start + page_size]
    ]}


@router.get("/registers/{register}")
def get_operational_register(
    register: str,
    db: Annotated[Session, Depends(get_db)],
    _: Annotated[User, Depends(require_roles(READ_ROLES))],
    date_from: date | None = None,
    date_to: date | None = None,
    page: int = Query(1, ge=1),
):
    size = 20
    offset = (page - 1) * size
    if register in {"work-confirmed", "production-enquiries"}:
        workflow_only = register == "production-enquiries"
        if workflow_only and not uses_scheduler_workflow(db):
            return {"items": [], "has_more": False, "enabled": False}
        rows = read_original_production(date_from, date_to, workflow_only=workflow_only, offset=offset, limit=size + 1)
        return {
            "items": [
                dict(row, source_pk=row["id"], status_group=map_sync_production_status(row["production_status"]))
                for row in rows[:size]
            ],
            "has_more": len(rows) > size,
        }
    if register not in REGISTER_FIELDS:
        raise HTTPException(404, "Unknown register")
    model, fields = REGISTER_FIELDS[register]
    rows = read_original_rows(db, model, date_from, date_to, records=True, offset=offset, limit=size + 1)
    names = original_staff_names() if model is SyncDesignTask else {}
    items = []
    for row in rows[:size]:
        item = {field: getattr(row, field) for field in fields.split()}
        item.update(id=row.source_pk, source_pk=row.source_pk)
        if model is SyncDesignTask:
            item["assignee_name"] = names.get(row.assignee_source_pk)
        items.append(item)
    return {"items": items, "has_more": len(rows) > size}
