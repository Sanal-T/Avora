import uuid
from datetime import date, datetime, time, timezone
from sqlalchemy import and_, case, func, or_
from sqlalchemy.orm import Session, joinedload, selectinload
from fastapi import HTTPException, status

from app.models.auth import Employee
from app.models.auth import Employee
from app.models.design import Design, DesignStatusHistory, DesignVersion
from app.models.enquiry import Enquiry
from app.schemas.design import DesignCreate, DesignRead, DesignStatusHistoryRead, DesignStatusUpdate, DesignSummaryResponse, DesignUpdate, DesignVersionCreate, DesignVersionRead
from app.services import audit_service
from app.sync.source_readers import scheduler_task_titles, uses_scheduler_workflow
from app.sync.mirror_readers import IST, get_sync_design_counts, list_sync_designs_as_read


VALID_DESIGN_STATUSES = [
    "Not Started",
    "Assigned",
    "In Progress",
    "Internal Review",
    "Client Review",
    "Under Review",
    "Revision Required",
    "Approved",
    "Completed",
    "Rejected",
    "On Hold",
    "Cancelled",
    "Dropped",
]


def _to_design_read(design: Design, include_versions: bool = True, include_history: bool = False) -> DesignRead:
    version_reads = (
        [
            DesignVersionRead(
                id=v.id,
                version_number=v.version_number,
                file_name=v.file_name,
                file_url=v.file_url,
                change_notes=v.change_notes,
                is_approved=v.is_approved,
                created_at=v.created_at,
                submitted_by_name=v.submitted_by.full_name if v.submitted_by else None,
            )
            for v in design.versions
        ]
        if include_versions
        else []
    )
    return DesignRead(
        id=design.id,
        design_number=design.design_number,
        enquiry_id=design.enquiry_id,
        project_id=design.project_id,
        assigned_designer_id=design.assigned_designer_id,
        title=design.title,
        description=design.description,
        site_location=design.site_location,
        status=design.status,
        approval_status=design.approval_status,
        priority=design.priority,
        design_value=design.design_value,
        estimated_hours=design.estimated_hours,
        actual_hours=design.actual_hours,
        expected_completion_date=design.expected_completion_date,
        completed_at=design.completed_at,
        remarks=design.remarks,
        drop_reason=design.drop_reason,
        created_at=design.created_at,
        updated_at=design.updated_at,
        enquiry_number=design.enquiry.enquiry_number if design.enquiry else None,
        assigned_designer_name=f"{design.assigned_designer.first_name} {design.assigned_designer.last_name}" if design.assigned_designer else None,
        versions=version_reads,
        status_history=[
            DesignStatusHistoryRead(
                id=entry.id,
                from_status=entry.from_status,
                to_status=entry.to_status,
                notes=entry.notes,
                changed_by_name=entry.changed_by.full_name if entry.changed_by else None,
                created_at=entry.created_at,
            )
            for entry in design.status_history
        ] if include_history else [],
    )


def exclude_scheduler_imports(db: Session, query):
    if not uses_scheduler_workflow(db):
        return query
    titles = scheduler_task_titles()
    candidates = db.query(Design.id, Design.design_number, Design.title).filter(Design.is_deleted.is_(False))
    duplicates = [
        row.id for row in candidates
        if row.title and row.title == titles.get(row.design_number)
    ]
    return query.filter(Design.id.notin_(duplicates)) if duplicates else query


def list_designs(
    db: Session,
    page: int = 1,
    page_size: int = 20,
    status_filter: str | None = None,
    dashboard_filter: str | None = None,
    search: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    compact: bool = False,
) -> tuple[int, list[DesignRead]]:
    query = db.query(Design).filter(Design.is_deleted == False)
    if status_filter:
        query = query.filter(Design.status == status_filter)
    if date_from:
        query = query.filter(Design.created_at >= datetime.combine(date_from, time.min, tzinfo=timezone.utc))
    if date_to:
        query = query.filter(Design.created_at <= datetime.combine(date_to, time.max, tzinfo=timezone.utc))
    if search:
        search_filter = f"%{search}%"
        query = query.filter(
            or_(
                Design.design_number.ilike(search_filter),
                Design.title.ilike(search_filter),
                Design.description.ilike(search_filter),
                Design.drop_reason.ilike(search_filter),
            )
        )
    options = [
        joinedload(Design.enquiry),
        joinedload(Design.assigned_designer),
    ]
    if not compact:
        options.append(selectinload(Design.versions).joinedload(DesignVersion.submitted_by))

    native_items = (
        exclude_scheduler_imports(db, query).options(*options)
        .order_by(Design.created_at.desc())
        .all()
    )
    combined: list[DesignRead] = [_to_design_read(item, include_versions=not compact) for item in native_items]
    combined.extend(
        list_sync_designs_as_read(
            db,
            status_filter=status_filter,
            search=search,
            date_from=date_from,
            date_to=date_to,
        )
    )
    combined.sort(key=lambda x: (x.created_at if x.created_at.tzinfo else x.created_at.replace(tzinfo=timezone.utc), str(x.id)), reverse=True)
    statuses = {
        "pending": {"Not Started", "Assigned", "Internal Review", "Client Review", "Under Review", "Revision Required", "On Hold"},
        "in_progress": {"In Progress"},
        "completed": {"Approved", "Completed"},
        "dropped": {"Dropped"},
    }.get(dashboard_filter)
    if statuses is not None:
        combined = [item for item in combined if item.status in statuses]
    total = len(combined)
    start = (page - 1) * page_size
    return total, combined[start : start + page_size]


def get_design(db: Session, design_id: uuid.UUID) -> Design:
    design = (
        db.query(Design)
        .options(
            joinedload(Design.enquiry),
            joinedload(Design.assigned_designer),
            selectinload(Design.versions).joinedload(DesignVersion.submitted_by),
            selectinload(Design.status_history).joinedload(DesignStatusHistory.changed_by),
        )
        .filter(Design.id == design_id, Design.is_deleted == False)
        .first()
    )
    if not design:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Design not found.")
    return design


def create_design(db: Session, data: DesignCreate, user_id: uuid.UUID | None = None) -> DesignRead:
    if data.assigned_designer_id and not db.query(Employee.id).filter_by(
        id=data.assigned_designer_id, is_active=True, department_id="designs"
    ).first():
        raise HTTPException(422, "Select an active Avora designer.")
    count = db.query(Design).count() + 1
    design_number = f"D-{count:03d}"

    design = Design(
        design_number=design_number,
        enquiry_id=data.enquiry_id,
        project_id=data.project_id,
        assigned_designer_id=data.assigned_designer_id,
        title=data.title,
        description=data.description,
        site_location=data.site_location,
        status="Assigned" if data.assigned_designer_id else "Not Started",
        approval_status=data.approval_status,
        priority=data.priority,
        design_value=data.design_value,
        estimated_hours=data.estimated_hours,
        expected_completion_date=data.expected_completion_date,
        remarks=data.remarks,
    )
    try:
        db.add(design)
        db.flush()

        history = DesignStatusHistory(
            design_id=design.id,
            from_status=None,
            to_status="Not Started",
            changed_by_id=user_id,
            notes="Design work order created.",
        )
        db.add(history)

        audit_service.log_audit_action(
            db,
            action="CREATE",
            entity_type="design",
            entity_id=design.id,
            user_id=user_id,
            changes_summary=f"Created design {design.design_number}: {design.title}",
            commit=False,
        )
        db.commit()
        db.refresh(design)
        return _to_design_read(design)
    except Exception:
        db.rollback()
        raise


def update_design_status(db: Session, design_id: uuid.UUID, data: DesignStatusUpdate, user_id: uuid.UUID | None = None) -> DesignRead:
    if data.status not in VALID_DESIGN_STATUSES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid design status. Allowed: {VALID_DESIGN_STATUSES}")

    design = get_design(db, design_id)
    old_status = design.status
    if old_status == data.status:
        return _to_design_read(design, include_history=True)

    design.status = data.status
    reason_text = (data.drop_reason or "").strip() or None
    if data.status == "Completed":
        design.completed_at = datetime.now(timezone.utc)
    elif data.status == "Approved":
        design.approval_status = "Approved"
    elif data.status == "Rejected":
        design.approval_status = "Rejected"
        if reason_text:
            design.drop_reason = reason_text
    elif data.status == "Dropped":
        design.approval_status = "Dropped"
        design.drop_reason = reason_text or ((data.notes or "").strip() or None)
    elif old_status == "Dropped":
        design.drop_reason = None

    history = DesignStatusHistory(
        design_id=design.id,
        from_status=old_status,
        to_status=data.status,
        changed_by_id=user_id,
        notes=data.notes or (f"Reason: {design.drop_reason}" if data.status == "Dropped" and design.drop_reason else None),
    )

    try:
        db.add(history)
        audit_service.log_audit_action(
            db,
            action="STATUS_CHANGE",
            entity_type="design",
            entity_id=design.id,
            user_id=user_id,
            changes_summary=f"Design {design.design_number} status changed from {old_status} to {data.status}",
            commit=False,
        )
        db.commit()
        db.refresh(design)
        return _to_design_read(design, include_history=True)
    except Exception:
        db.rollback()
        raise


def add_design_version(db: Session, design_id: uuid.UUID, data: DesignVersionCreate, user_id: uuid.UUID | None = None) -> DesignRead:
    design = get_design(db, design_id)
    version_num = len(design.versions) + 1
    version = DesignVersion(
        design_id=design.id,
        version_number=version_num,
        file_name=data.file_name,
        file_url=data.file_url,
        change_notes=data.change_notes,
        submitted_by_id=user_id,
        is_approved=False,
    )
    try:
        db.add(version)
        design.status = "Under Review"

        audit_service.log_audit_action(
            db,
            action="ADD_VERSION",
            entity_type="design",
            entity_id=design.id,
            user_id=user_id,
            changes_summary=f"Added version {version_num} ({data.file_name}) to design {design.design_number}",
            commit=False,
        )
        db.commit()
        db.refresh(design)
        return _to_design_read(design)
    except Exception:
        db.rollback()
        raise


def get_design_summary(db: Session, date_from: date | None = None, date_to: date | None = None) -> DesignSummaryResponse:
    query = db.query(Design).filter(Design.is_deleted == False)
    if date_from:
        query = query.filter(Design.created_at >= datetime.combine(date_from, time.min, tzinfo=timezone.utc))
    if date_to:
        query = query.filter(Design.created_at <= datetime.combine(date_to, time.max, tzinfo=timezone.utc))

    today = datetime.now(IST).date()
    stats = exclude_scheduler_imports(db, query).with_entities(
        func.count(Design.id),
        func.count(
            case(
                (
                    Design.status.in_(
                        ["Not Started", "Assigned", "Internal Review", "Client Review", "Under Review", "Revision Required", "On Hold"]
                    ),
                    1,
                )
            )
        ),
        func.count(case((Design.status == "In Progress", 1))),
        func.count(case((Design.status.in_(["Approved", "Completed"]), 1))),
        func.count(case((Design.status == "Dropped", 1))),
        func.count(
            case(
                (
                    and_(
                        Design.status.notin_(["Approved", "Completed", "Cancelled", "Rejected", "Dropped"]),
                        Design.expected_completion_date != None,
                        Design.expected_completion_date < today,
                    ),
                    1,
                )
            )
        ),
    ).first()

    sync_counts = get_sync_design_counts(db, date_from=date_from, date_to=date_to)
    total = (stats[0] if stats else 0) + sync_counts["total"]
    pending = (stats[1] if stats else 0) + sync_counts["pending"]
    in_progress = (stats[2] if stats else 0) + sync_counts["in_progress"]
    completed = (stats[3] if stats else 0) + sync_counts["completed"]
    dropped = (stats[4] if stats else 0) + sync_counts.get("dropped", 0)
    overdue = (stats[5] if stats else 0) + sync_counts["overdue"]

    return DesignSummaryResponse(
        total_designs=total,
        pending_designs=pending,
        in_progress_designs=in_progress,
        completed_designs=completed,
        dropped_designs=dropped,
        overdue_designs=overdue,
    )
