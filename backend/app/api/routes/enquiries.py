import uuid
from datetime import date
from typing import Annotated
from fastapi import APIRouter, HTTPException, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_active_user, get_db, require_roles
from app.models.auth import User
from app.models.design import Design
from app.models.quotation import Quotation
from app.schemas.enquiry import EnquiryCreate, EnquiryListResponse, EnquiryRead, EnquiryStatusUpdate, EnquirySummaryResponse, EnquiryUpdate
from app.services import enquiry_service

from app.api.routes.accounts import FINANCE_VIEW_ROLES
from app.sync.source_readers import ENQUIRY_FINANCE
from app.sync.mirror_readers import list_sync_enquiries_as_read

router = APIRouter()


@router.get("", response_model=EnquiryListResponse)
def list_enquiries(
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_active_user)],
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=5000),
    status: str | None = Query(default=None),
    dashboard_filter: str | None = Query(default=None),
    search: str | None = Query(default=None),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    compact: bool = Query(default=False),
) -> EnquiryListResponse:
    total, items = enquiry_service.list_enquiries(
        db,
        page=page,
        page_size=page_size,
        status_filter=status,
        dashboard_filter=dashboard_filter,
        search=search,
        date_from=date_from,
        date_to=date_to,
        compact=compact,
    )
    return EnquiryListResponse(total=total, items=items, page=page, page_size=page_size)


@router.get("/summary", response_model=EnquirySummaryResponse)
def get_enquiry_summary(
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_active_user)],
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
) -> EnquirySummaryResponse:
    return enquiry_service.get_enquiry_summary(db, date_from=date_from, date_to=date_to)


@router.post("", response_model=EnquiryRead, status_code=status.HTTP_201_CREATED)
def create_enquiry(
    data: EnquiryCreate,
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[User, Depends(require_roles(["Administrator", "Management", "Sales / Accounts", "Enquiry Staff"]))],
) -> EnquiryRead:
    return enquiry_service.create_enquiry(db, data, user_id=current_user.id)


@router.get("/{enquiry_id}", response_model=EnquiryRead)
def get_enquiry(
    enquiry_id: uuid.UUID,
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_active_user)],
) -> EnquiryRead:
    try:
        enquiry = enquiry_service.get_enquiry(db, enquiry_id, for_update=False)
    except HTTPException as exc:
        if exc.status_code != 404:
            raise
        record = next((row for row in list_sync_enquiries_as_read(db, enquiry_id=enquiry_id) if row.id == enquiry_id), None)
        if record is None:
            raise
        if record.scheduler_details and not (current_user.is_superuser or any(
            role.name in FINANCE_VIEW_ROLES for role in current_user.roles
        )):
            for key in ENQUIRY_FINANCE:
                record.scheduler_details.pop(key, None)
        return record
    result = enquiry_service._to_enquiry_read(enquiry)
    for model, number, section in (
        (Design, Design.design_number, "designs"),
        (Quotation, Quotation.quotation_number, "quotations"),
    ):
        rows = db.query(model.id, number, model.status).filter(
            model.enquiry_id == enquiry_id, model.is_deleted.is_(False)
        ).order_by(number)
        result.related_records.extend(
            {"section": section, "id": str(key), "number": label, "status": state}
            for key, label, state in rows
        )
    return result


@router.patch("/{enquiry_id}", response_model=EnquiryRead)
def update_enquiry(
    enquiry_id: uuid.UUID,
    data: EnquiryUpdate,
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[User, Depends(require_roles(["Administrator", "Management", "Sales / Accounts", "Enquiry Staff"]))],
) -> EnquiryRead:
    return enquiry_service.update_enquiry(db, enquiry_id, data)


@router.post("/{enquiry_id}/status", response_model=EnquiryRead)
@router.patch("/{enquiry_id}/status", response_model=EnquiryRead)
def update_enquiry_status(
    enquiry_id: uuid.UUID,
    data: EnquiryStatusUpdate,
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[User, Depends(require_roles(["Administrator", "Management", "Sales / Accounts", "Enquiry Staff"]))],
) -> EnquiryRead:
    return enquiry_service.update_enquiry_status(db, enquiry_id, data, user_id=current_user.id)
