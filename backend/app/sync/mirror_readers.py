from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.models.sync_mirrors import (
    SyncComplaint,
    SyncDesignTask,
    SyncEnquiry,
    SyncQuotation,
    SyncStaffDirectory,
    SyncWorkConfirmed,
)
from app.sync.source_readers import original_staff_names, read_original_production, read_original_rows, uses_original_databases
from app.sync.mapper import parse_date, parse_decimal
from uuid import UUID, uuid5
from app.sync.quotation_details import option_view, quotation_sections, records
from app.sync.workflow import normalize_status, stage_of, is_confirmed, is_dropped, design_history_status, stage_status, STAGES
from app.schemas.design import DesignRead
from app.schemas.enquiry import EnquiryRead
from app.schemas.feedback import FeedbackRead
from app.schemas.quotation import QuotationItemRead, QuotationRead


IST = timezone(timedelta(hours=5, minutes=30))


def _dt_range_bounds(date_from: date | None, date_to: date | None) -> tuple[datetime | None, datetime | None]:
    start = datetime.combine(date_from, time.min, tzinfo=timezone.utc) if date_from else None
    end = datetime.combine(date_to, time.max, tzinfo=timezone.utc) if date_to else None
    return start, end


def map_sync_enquiry_status(raw_status: str | None) -> str:
    s = normalize_status(raw_status)
    if is_confirmed(s) or s in {"confirmed", "completed", "converted", "approved", "job card"}:
        return "Converted"
    if is_dropped(s):
        return "Rejected"
    if stage_of(s) in {"proposal", "reccee", "design", "estimation", "quotation", "quote"} or s in {"qualified", "quoted", "quote requested", "in progress"}:
        return "Qualified"
    if s in {"rejected", "cancelled", "lost", "dropped"}:
        return "Rejected"
    return "Pending"


def map_sync_design_status(raw_status: str | None) -> str:
    s = (raw_status or "").strip().lower()
    if s in {"completed", "approved", "done"}:
        return "Completed"
    if s in {"in_progress", "in progress", "active", "working"}:
        return "In Progress"
    if s in {"dropped"}:
        return "Dropped"
    if s in {"cancelled", "rejected"}:
        return "Cancelled"
    return "Assigned"


def map_sync_quotation_status(source_status: str | None, approval_status: str | None) -> str:
    app = (approval_status or "").strip().lower()
    src = (source_status or "").strip().lower()
    if app == "approved":
        return "Approved"
    if app in {"rejected", "cancelled"}:
        return "Rejected"
    if src in {"estimator part", "fo/coordinator part", "forwarded to front office"}:
        return "Awaiting Response"
    return "Draft"


def map_sync_complaint_status(raw_status: str | None) -> str:
    s = (raw_status or "").strip().lower()
    if s in {"rectified", "closed", "resolved", "settled"}:
        return "Closed"
    if s in {"reviewed", "in progress"}:
        return "Reviewed"
    return "Awaiting"


def get_sync_enquiry_counts(
    db: Session, date_from: date | None = None, date_to: date | None = None
) -> dict[str, int]:
    if uses_original_databases(db):
        rows = read_original_rows(db, SyncEnquiry, date_from, date_to)
    else:
        q = db.query(SyncEnquiry).filter(SyncEnquiry.is_deleted.is_(False))
        if date_from:
            q = q.filter(func.coalesce(SyncEnquiry.start_date, func.date(SyncEnquiry.last_synced_at)) >= date_from)
        if date_to:
            q = q.filter(func.coalesce(SyncEnquiry.start_date, func.date(SyncEnquiry.last_synced_at)) <= date_to)
        rows = q.all()
    counts = {"total": len(rows), "qualified": 0, "pending": 0, "converted": 0, "rejected": 0}
    for r in rows:
        mapped = map_sync_enquiry_status(r.source_status)
        if mapped == "Converted":
            counts["converted"] += 1
        elif mapped == "Qualified":
            counts["qualified"] += 1
        elif mapped == "Rejected":
            counts["rejected"] += 1
        else:
            counts["pending"] += 1
    return counts


def list_sync_enquiries_as_read(
    db: Session,
    *,
    status_filter: str | None = None,
    search: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    enquiry_id: UUID | None = None,
) -> list[EnquiryRead]:
    if uses_original_databases(db):
        rows = read_original_rows(db, SyncEnquiry, date_from, date_to, records=True, search=search,
                                  include_details=enquiry_id is not None, enquiry_id=enquiry_id)
    else:
        q = db.query(SyncEnquiry).filter(SyncEnquiry.is_deleted.is_(False))
        if date_from:
            q = q.filter(func.coalesce(SyncEnquiry.start_date, func.date(SyncEnquiry.last_synced_at)) >= date_from)
        if date_to:
            q = q.filter(func.coalesce(SyncEnquiry.start_date, func.date(SyncEnquiry.last_synced_at)) <= date_to)
        if search:
            term = f"%{search.strip()}%"
            q = q.filter(
                or_(
                    SyncEnquiry.project_name.ilike(term),
                    SyncEnquiry.client_name.ilike(term),
                    SyncEnquiry.quotation_number.ilike(term),
                    SyncEnquiry.job_card_no.ilike(term),
                )
            )
        rows = q.order_by(SyncEnquiry.sl_no.desc().nullslast(), SyncEnquiry.source_pk.desc()).all()
    out: list[EnquiryRead] = []
    for r in rows:
        mapped_status = map_sync_enquiry_status(r.source_status)
        if status_filter and mapped_status != status_filter and (r.source_status or "") != status_filter:
            continue
        ts = r.source_created_at or r.last_synced_at
        out.append(
            EnquiryRead(
                id=r.id,
                customer_id=r.avora_customer_id,
                assigned_employee_id=None,
                source="Designer Task Scheduler",
                enquiry_type=r.department or r.sub_category,
                requirement_summary=r.project_name or f"Enquiry #{r.sl_no or r.source_pk}",
                estimated_budget=r.quotation_amount,
                priority=(r.priority or "Medium").title(),
                remarks=r.remarks,
                enquiry_number=f"ENQ-{r.sl_no or r.source_pk}",
                status=mapped_status,
                source_status=r.source_status,
                workflow_history=r.workflow_history or [],
                workflow_stage_statuses={stage: value for stage in STAGES if (value := stage_status(r, stage))},
                workflow_review_required=bool(r.workflow_review_required),
                scheduler_work_id=r.linked_work_confirmed_source_pk,
                drop_reason=((r.drop_reason or "").strip() or None) if is_dropped(r.source_status) else None,
                is_read_only=True,
                source_system=r.source_system,
                created_at=ts,
                updated_at=r.source_updated_at or r.last_synced_at or ts,
                customer_name=r.client_name,
                site_location=r.site_location,
                start_date=parse_date(r.start_date),
                reference=r.reference,
                customer_phone=r.client_phone,
                customer_email=r.client_email,
                scheduler_details=getattr(r, "scheduler_details", None),
                assigned_employee_name=r.designer_name,
                status_history=[],
            )
        )
    return out


def _read_designing_enquiries(db: Session, date_from: date | None, date_to: date | None) -> list[SyncEnquiry]:
    if uses_original_databases(db):
        rows = read_original_rows(db, SyncEnquiry, date_from, date_to, records=True)
    else:
        q = db.query(SyncEnquiry).filter(SyncEnquiry.is_deleted.is_(False))
        if date_from:
            q = q.filter(func.coalesce(SyncEnquiry.start_date, func.date(SyncEnquiry.last_synced_at)) >= date_from)
        if date_to:
            q = q.filter(func.coalesce(SyncEnquiry.start_date, func.date(SyncEnquiry.last_synced_at)) <= date_to)
        rows = q.all()
    return [row for row in rows if design_history_status(row)]


def _is_design_stage_enquiry(enquiry: SyncEnquiry) -> bool:
    return bool((enquiry.designer_name or "").strip() or enquiry.linked_task_source_pk or enquiry.design_assigned_date)


def _was_legacy_design_drop(row: SyncEnquiry) -> bool:
    if not _is_design_stage_enquiry(row):
        return False
    if (row.source_status or "").strip().lower() == "dropped":
        return True
    return not design_history_status(row) and any(
        (event.get("to_status") or "").strip().lower() == "dropped"
        for event in row.workflow_history or []
    )


def _read_dropped_design_enquiries(db: Session, date_from: date | None, date_to: date | None) -> list[SyncEnquiry]:
    if uses_original_databases(db):
        rows = read_original_rows(db, SyncEnquiry, date_from, date_to, records=True, source_status="dropped")
        return [row for row in rows if _was_legacy_design_drop(row)]
    q = db.query(SyncEnquiry).filter(
        SyncEnquiry.is_deleted.is_(False),
        or_(
            SyncEnquiry.designer_name.isnot(None),
            SyncEnquiry.linked_task_source_pk.isnot(None),
            SyncEnquiry.design_assigned_date.isnot(None),
        ),
    )
    if date_from:
        q = q.filter(func.coalesce(SyncEnquiry.start_date, func.date(SyncEnquiry.last_synced_at)) >= date_from)
    if date_to:
        q = q.filter(func.coalesce(SyncEnquiry.start_date, func.date(SyncEnquiry.last_synced_at)) <= date_to)
    return [row for row in q.all() if _was_legacy_design_drop(row)]


def get_sync_design_counts(
    db: Session, date_from: date | None = None, date_to: date | None = None
) -> dict[str, int]:
    designing: list[SyncEnquiry] = []
    dropped_enquiries = _read_dropped_design_enquiries(db, date_from, date_to)
    designing = _read_designing_enquiries(db, date_from, date_to)
    if uses_original_databases(db):
        linked_tasks = {
            enquiry.linked_task_source_pk
            for enquiry in [*designing, *dropped_enquiries]
            if enquiry.linked_task_source_pk
        }
        rows = read_original_rows(db, SyncDesignTask, date_from, date_to)
        rows = [task for task in rows if task.source_pk not in linked_tasks]
    else:
        linked_tasks = {enquiry.linked_task_source_pk for enquiry in [*designing, *dropped_enquiries] if enquiry.linked_task_source_pk}
        q = db.query(SyncDesignTask).filter(SyncDesignTask.is_deleted.is_(False), SyncDesignTask.is_break.is_(False))
        if date_from:
            q = q.filter(func.coalesce(SyncDesignTask.task_date, func.date(SyncDesignTask.last_synced_at)) >= date_from)
        if date_to:
            q = q.filter(func.coalesce(SyncDesignTask.task_date, func.date(SyncDesignTask.last_synced_at)) <= date_to)
        rows = [task for task in q.all() if task.source_pk not in linked_tasks]
    now_utc = datetime.now(timezone.utc)
    counts = {
        "total": len(rows) + len(designing) + len(dropped_enquiries),
        "pending": 0,
        "in_progress": sum(design_history_status(row) == "In Progress" for row in designing),
        "completed": sum(design_history_status(row) == "Completed" for row in designing),
        "dropped": len(dropped_enquiries),
        "overdue": 0,
    }
    for enquiry in designing:
        if design_history_status(enquiry) != "In Progress":
            continue
        due = parse_date(enquiry.target_date)
        if due and due < now_utc.date():
            counts["overdue"] += 1
    for r in rows:
        mapped = map_sync_design_status(r.source_status)
        if mapped == "Completed":
            counts["completed"] += 1
        elif mapped == "In Progress":
            counts["in_progress"] += 1
        elif mapped == "Dropped":
            counts["dropped"] += 1
        elif mapped != "Cancelled":
            counts["pending"] += 1
        if mapped not in {"Completed", "Cancelled", "Dropped"} and r.deadline_at and r.deadline_at < now_utc:
            counts["overdue"] += 1
    return counts


def list_sync_designs_as_read(
    db: Session,
    *,
    status_filter: str | None = None,
    search: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> list[DesignRead]:
    staff_names = original_staff_names() if uses_original_databases(db) else {s.source_pk: s.name for s in db.query(SyncStaffDirectory).all()}
    designing: list[SyncEnquiry] = []
    dropped_enquiries: list[SyncEnquiry] = []
    normalized_status_filter = (status_filter or "").strip().lower()
    if not normalized_status_filter or normalized_status_filter == "dropped":
        dropped_enquiries = _read_dropped_design_enquiries(db, date_from, date_to)
    designing = _read_designing_enquiries(db, date_from, date_to)
    if uses_original_databases(db):
        linked_tasks = {
            enquiry.linked_task_source_pk
            for enquiry in [*designing, *dropped_enquiries]
            if enquiry.linked_task_source_pk
        }
        task_reference = (search or "").strip().upper()
        task_id = task_reference[4:] if task_reference.startswith("TSK-") else ""
        all_task_rows = read_original_rows(
            db,
            SyncDesignTask,
            date_from,
            date_to,
            records=True,
            search=None if task_id.isdecimal() else search,
        )
        if task_id.isdecimal():
            all_task_rows = [task for task in all_task_rows if task.source_pk == task_id]
        task_by_pk = {task.source_pk: task for task in all_task_rows}
        rows = [task for task in all_task_rows if task.source_pk not in linked_tasks]
    else:
        linked_tasks = {enquiry.linked_task_source_pk for enquiry in [*designing, *dropped_enquiries] if enquiry.linked_task_source_pk}
        q = db.query(SyncDesignTask).filter(SyncDesignTask.is_deleted.is_(False), SyncDesignTask.is_break.is_(False))
        if date_from:
            q = q.filter(func.coalesce(SyncDesignTask.task_date, func.date(SyncDesignTask.last_synced_at)) >= date_from)
        if date_to:
            q = q.filter(func.coalesce(SyncDesignTask.task_date, func.date(SyncDesignTask.last_synced_at)) <= date_to)
        if search:
            task_reference = search.strip().upper()
            task_id = task_reference[4:] if task_reference.startswith("TSK-") else ""
            if task_id.isdecimal():
                q = q.filter(SyncDesignTask.source_pk == task_id)
            else:
                term = f"%{search.strip()}%"
                q = q.filter(or_(SyncDesignTask.title.ilike(term), SyncDesignTask.description.ilike(term), SyncDesignTask.reason.ilike(term)))
        all_task_rows = q.order_by(SyncDesignTask.task_date.desc().nullslast(), SyncDesignTask.source_pk.desc()).all()
        task_by_pk = {task.source_pk: task for task in all_task_rows}
        rows = [task for task in all_task_rows if task.source_pk not in linked_tasks]
    out: list[DesignRead] = []
    if not normalized_status_filter or normalized_status_filter in {"in progress", "designing", "completed"}:
        term = (search or "").strip().lower()
        for enquiry in designing:
            mapped_design = design_history_status(enquiry)
            if normalized_status_filter in {"in progress", "designing"} and mapped_design != "In Progress":
                continue
            if normalized_status_filter == "completed" and mapped_design != "Completed":
                continue
            number = f"ENQ-{enquiry.sl_no or enquiry.source_pk}"
            title = enquiry.project_name or enquiry.client_name or number
            if term and not any(term in (value or "").lower() for value in (
                number, title, enquiry.client_name, enquiry.remarks, enquiry.designer_name,
            )):
                continue
            created_at = enquiry.source_created_at or enquiry.last_synced_at
            out.append(DesignRead(
                id=enquiry.id,
                design_number=number,
                enquiry_number=number,
                source_enquiry_id=enquiry.source_pk,
                title=title,
                description=enquiry.remarks,
                site_location=enquiry.site_location,
                priority=(enquiry.priority or "Medium").title(),
                status=mapped_design,
                source_status=stage_status(enquiry, "design"),
                approval_status="Approved" if mapped_design == "Completed" else "Pending",
                is_read_only=True,
                source_system=enquiry.source_system,
                expected_completion_date=parse_date(enquiry.target_date),
                assigned_designer_name=enquiry.designer_name,
                created_at=created_at,
                updated_at=enquiry.source_updated_at or created_at,
            ))
    if not normalized_status_filter or normalized_status_filter == "dropped":
        term = (search or "").strip().lower()
        for enquiry in dropped_enquiries:
            number = f"ENQ-{enquiry.sl_no or enquiry.source_pk}"
            title = enquiry.project_name or enquiry.client_name or number
            linked_task = task_by_pk.get(enquiry.linked_task_source_pk) if enquiry.linked_task_source_pk else None
            drop_reason = (enquiry.drop_reason or "").strip() or (enquiry.remarks or "").strip() or ((linked_task.reason or "").strip() if linked_task else "") or None
            if term and not any(term in (value or "").lower() for value in (
                number, title, enquiry.client_name, enquiry.remarks, enquiry.designer_name, drop_reason,
            )):
                continue
            created_at = enquiry.source_created_at or enquiry.last_synced_at
            out.append(DesignRead(
                id=enquiry.id,
                design_number=number,
                enquiry_number=number,
                source_enquiry_id=enquiry.source_pk,
                title=title,
                description=enquiry.remarks,
                drop_reason=drop_reason,
                site_location=enquiry.site_location,
                priority=(enquiry.priority or "Medium").title(),
                approval_status="Dropped",
                status="Dropped",
                is_read_only=True,
                source_system=enquiry.source_system,
                expected_completion_date=parse_date(enquiry.target_date),
                assigned_designer_name=enquiry.designer_name,
                created_at=created_at,
                updated_at=enquiry.source_updated_at or created_at,
            ))
    for r in rows:
        mapped = map_sync_design_status(r.source_status)
        if status_filter and mapped != status_filter and (r.source_status or "") != status_filter:
            continue
        ts = r.source_created_at or r.last_synced_at
        actual_hrs = (
            Decimal(str(round((r.total_active_seconds or 0) / 3600, 2)))
            if r.total_active_seconds
            else Decimal("0.00")
        )
        drop_reason = (r.reason or "").strip() or None
        out.append(
            DesignRead(
                id=r.id,
                design_number=f"TSK-{r.source_pk}",
                enquiry_id=None,
                project_id=None,
                assigned_designer_id=None,
                title=r.title or f"Design Task #{r.source_pk}",
                description=r.description,
                drop_reason=drop_reason if mapped in {"Dropped", "Cancelled"} else None,
                site_location=None,
                priority=(r.priority or "Medium").title(),
                approval_status="Approved" if mapped == "Completed" else ("Dropped" if mapped == "Dropped" else "Pending"),
                status=mapped,
                is_read_only=True,
                source_system=r.source_system,
                expected_completion_date=r.deadline_at.astimezone(IST).date() if r.deadline_at else None,
                actual_hours=actual_hrs,
                completed_at=r.completed_at,
                created_at=ts,
                updated_at=r.source_updated_at or r.last_synced_at or ts,
                enquiry_number=None,
                assigned_designer_name=staff_names.get(r.assignee_source_pk or ""),
                versions=[],
            )
        )
    return out


def get_sync_quotation_stats(
    db: Session, date_from: date | None = None, date_to: date | None = None
) -> dict:
    if uses_original_databases(db):
        rows = read_original_rows(db, SyncQuotation, date_from, date_to)
    else:
        q = db.query(SyncQuotation).filter(SyncQuotation.is_deleted.is_(False))
        if date_from:
            q = q.filter(func.coalesce(SyncQuotation.quote_date, func.date(SyncQuotation.last_synced_at)) >= date_from)
        if date_to:
            q = q.filter(func.coalesce(SyncQuotation.quote_date, func.date(SyncQuotation.last_synced_at)) <= date_to)
        rows = q.all()
    total_val = Decimal("0.00")
    approved_val = Decimal("0.00")
    approved_cnt = 0
    pending_cnt = 0
    for r in rows:
        val = r.source_grand_total if r.source_grand_total is not None else Decimal("0.00")
        total_val += val
        mapped = map_sync_quotation_status(r.source_status, r.approval_status)
        if mapped == "Approved":
            approved_cnt += 1
            approved_val += val
        elif mapped in {"Draft", "Awaiting Response"}:
            pending_cnt += 1
    return {
        "total_count": len(rows),
        "total_value": total_val,
        "approved_count": approved_cnt,
        "approved_value": approved_val,
        "pending_count": pending_cnt,
    }


def list_sync_quotations_as_read(
    db: Session,
    *,
    status_filter: str | None = None,
    search: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    include_details: bool = False,
    quotation_id=None,
    internal: bool = False,
    option_index: int | None = None,
) -> list[QuotationRead]:
    if uses_original_databases(db):
        rows = read_original_rows(db, SyncQuotation, date_from, date_to, records=True, search=search, include_details=include_details, quotation_id=quotation_id)
    else:
        q = db.query(SyncQuotation).filter(SyncQuotation.is_deleted.is_(False))
        if date_from:
            q = q.filter(func.coalesce(SyncQuotation.quote_date, func.date(SyncQuotation.last_synced_at)) >= date_from)
        if date_to:
            q = q.filter(func.coalesce(SyncQuotation.quote_date, func.date(SyncQuotation.last_synced_at)) <= date_to)
        if search:
            term = f"%{search.strip()}%"
            q = q.filter(
                or_(
                    SyncQuotation.quote_no.ilike(term),
                    SyncQuotation.quote_id.ilike(term),
                    SyncQuotation.project_name.ilike(term),
                    SyncQuotation.client_name.ilike(term),
                )
            )
        rows = q.order_by(
        SyncQuotation.quote_date.desc().nullslast(),
        SyncQuotation.source_updated_at.desc().nullslast(),
    ).all()
    out: list[QuotationRead] = []
    for r in rows:
        mapped = map_sync_quotation_status(r.source_status, r.approval_status)
        if status_filter and mapped != status_filter and (r.source_status or "") != status_filter:
            continue
        ts = r.source_created_at or r.last_synced_at
        details, choices = option_view(r.detail_data, option_index) if hasattr(r, "detail_data") else (None, {})
        alternative = choices.get("option_index") != choices.get("saved_option_index")
        selected_items = r.selected_option_items
        if alternative:
            option = details["options"][0]
            selected_items = (records(option.get("quotation_line_items")) or records(option.get("products"))
                              or records(option.get("line_items")) or records(option.get("items")))
        items: list[QuotationItemRead] = []
        if include_details and isinstance(selected_items, list):
            for idx, it in enumerate(selected_items):
                if isinstance(it, dict):
                    qty = parse_decimal(it.get("quantity", it.get("qty")))
                    price = parse_decimal(it.get("rate", it.get("unit_price")))
                    amount = parse_decimal(it.get("amount", it.get("total", it.get("rounded_total"))))
                    items.append(QuotationItemRead(
                        id=uuid5(r.id, str(idx)),
                        item_code=it.get("code") and str(it["code"]) or None,
                        description=str(it.get("title") or it.get("name") or it.get("description")
                                        or it.get("work_description") or it.get("specification") or f"Item {idx + 1}"),
                        quantity=qty if qty and qty > 0 else 1,
                        unit=str(it.get("units") or it.get("unit") or ""),
                        unit_price=max(price if price is not None else amount or 0, 0),
                        total_price=amount if amount is not None else (price or 0) * (qty or 1),
                        sort_order=idx,
                    ))
        grand = r.source_grand_total if r.source_grand_total is not None else Decimal("0.00")
        rounded = r.source_rounded_total if r.source_rounded_total is not None else grand
        tax_amt = r.source_tax_amount if r.source_tax_amount is not None else Decimal("0.00")
        tax_pct = r.source_tax_percent if r.source_tax_percent is not None else Decimal("0.00")
        if alternative:
            grand = parse_decimal(option.get("grand_total")) or Decimal(0)
            rounded = parse_decimal(option.get("rounded_total")) or Decimal(0)
            tax_amt = parse_decimal(option.get("gst_amount", option.get("tax_amount"))) or Decimal(0)
            tax_pct = parse_decimal(option.get("gst_percent", option.get("tax_percent"))) or Decimal(0)
        out.append(
            QuotationRead(
                **choices,
                id=r.id,
                quotation_number=r.quote_no or r.quote_id or r.source_pk,
                project_name=r.project_name,
                sections=quotation_sections(details, internal) if details else [],
                revision_number=r.quote_version or 1,
                enquiry_id=None,
                design_id=None,
                project_id=None,
                customer_id=r.avora_customer_id,
                status=mapped,
                is_read_only=True,
                source_system=r.source_system,
                source_quote_id=r.quote_id if quotation_id is not None else None,
                source_row_revision=str(details['row_revision']) if details and details.get('row_revision') else None,
                subtotal=rounded,
                discount_rate=Decimal("0.00"),
                discount_amount=Decimal("0.00"),
                tax_rate=tax_pct,
                tax_amount=tax_amt,
                total_amount=grand,
                approved_value=grand if mapped == "Approved" and not alternative else None,
                currency="INR",
                sent_date=r.quote_date,
                valid_until=None,
                approved_at=r.approved_at,
                rejection_reason=None,
                remarks=f"{r.project_name or ''} ({r.selected_option_label or 'Option 1'})".strip(),
                created_at=ts,
                updated_at=r.source_updated_at or r.last_synced_at or ts,
                customer_name=r.client_name,
                customer_company=r.place,
                items=items,
                revisions=[],
                has_work_order=False,
            )
        )
    return out


def map_sync_production_status(raw_status: str | None, current_workflow_status: str | None = None) -> str:
    if current_workflow_status and (stage_of(current_workflow_status) in {"installation", "billing", "payment", "feedback"} or normalize_status(current_workflow_status) == "completed"):
        return "completed"
    return "completed" if normalize_status(raw_status) in {"production - completed", "completed", "delivered", "closed"} else "active"


def get_sync_production_counts(
    db: Session, date_from: date | None = None, date_to: date | None = None
) -> dict[str, int]:
    if uses_original_databases(db):
        statuses = [map_sync_production_status(row["production_status"], row.get("current_workflow_status")) for row in read_original_production(date_from, date_to, workflow_only=True)]
    else:
        q = db.query(SyncWorkConfirmed).filter(SyncWorkConfirmed.is_deleted.is_(False))
        if date_from:
            q = q.filter(func.coalesce(SyncWorkConfirmed.job_card_date, func.date(SyncWorkConfirmed.last_synced_at)) >= date_from)
        if date_to:
            q = q.filter(func.coalesce(SyncWorkConfirmed.job_card_date, func.date(SyncWorkConfirmed.last_synced_at)) <= date_to)
        statuses = [row.production_status for row in q.all()]
    completed = sum(map_sync_production_status(value) == "completed" for value in statuses)
    return {"total": len(statuses), "active": len(statuses) - completed, "completed": completed}


def get_sync_complaint_counts(
    db: Session, date_from: date | None = None, date_to: date | None = None
) -> dict[str, int]:
    if uses_original_databases(db):
        rows = read_original_rows(db, SyncComplaint, date_from, date_to)
    else:
        q = db.query(SyncComplaint).filter(SyncComplaint.is_deleted.is_(False))
        if date_from:
            q = q.filter(func.coalesce(SyncComplaint.complaint_date, func.date(SyncComplaint.last_synced_at)) >= date_from)
        if date_to:
            q = q.filter(func.coalesce(SyncComplaint.complaint_date, func.date(SyncComplaint.last_synced_at)) <= date_to)
        rows = q.all()
    received = 0
    awaiting = 0
    for r in rows:
        if map_sync_complaint_status(r.source_status) in {"Closed", "Reviewed"}:
            received += 1
        else:
            awaiting += 1
    return {"total": len(rows), "received": received, "awaiting": awaiting}


def list_sync_complaints_as_feedback_read(
    db: Session,
    *,
    status_filter: str | None = None,
    category: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    source_pk: str | None = None,
) -> list[FeedbackRead]:
    if uses_original_databases(db):
        rows = read_original_rows(db, SyncComplaint, date_from, date_to, records=True, search=category)
    else:
        q = db.query(SyncComplaint).filter(SyncComplaint.is_deleted.is_(False))
        if date_from:
            q = q.filter(func.coalesce(SyncComplaint.complaint_date, func.date(SyncComplaint.last_synced_at)) >= date_from)
        if date_to:
            q = q.filter(func.coalesce(SyncComplaint.complaint_date, func.date(SyncComplaint.last_synced_at)) <= date_to)
        if category:
            q = q.filter(SyncComplaint.category.ilike(f"%{category.strip()}%"))
        rows = q.order_by(SyncComplaint.sl_no.desc().nullslast()).all()
    if source_pk is not None:
        rows = [r for r in rows if r.source_pk == source_pk]
    out: list[FeedbackRead] = []
    for r in rows:
        mapped = map_sync_complaint_status(r.source_status)
        if status_filter and mapped != status_filter and (r.source_status or "") != status_filter:
            continue
        ts = r.source_created_at or r.last_synced_at
        out.append(
            FeedbackRead(
                id=r.id,
                customer_id=None,
                work_order_id=None,
                project_id=None,
                category=r.category or "Complaint",
                rating=None,
                comments=None,
                suggestions=None,
                complaints=r.complaint_details,
                status=mapped,
                is_read_only=True,
                source_system=r.source_system,
                internal_review=f"Rectified by: {r.rectified_by}" if r.rectified_by else None,
                resolution_notes=r.resolution_notes,
                received_at=datetime.combine(parse_date(r.complaint_date), time.min, tzinfo=IST) if parse_date(r.complaint_date) else ts,
                resolved_at=datetime.combine(r.rectified_date, time.min, tzinfo=timezone.utc) if r.rectified_date else None,
                created_at=ts,
                updated_at=r.source_updated_at or r.last_synced_at or ts,
                customer_name=r.client_name,
                customer_company=None,
                work_order_number=r.linked_task_title,
            )
        )
    return out
