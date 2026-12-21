import uuid
from datetime import date
from typing import Annotated, Literal
from fastapi.responses import Response
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.deps import get_db, require_roles
from app.models.auth import User
from app.schemas.accounts import (
    AccountsListResponse,
    AccountsRecordRead,
    AccountsRecordUpdate,
    AccountsSummaryResponse,
    InvoiceCreate,
    PaymentCreate,
    SchedulerLedger,
    SchedulerLedgerEntry,
)
from app.services import accounts_service, purchase_reports
from app.sync.mapper import parse_date
from app.sync.source_readers import read_scheduler_accounts

router = APIRouter()

FINANCE_VIEW_ROLES = [
    "Administrator",
    "Super Admin",
    "Management",
    "Read-Only Management",
    "Accounts Manager",
    "Sales / Accounts",
]
FINANCE_EDIT_ROLES = [
    "Administrator",
    "Super Admin",
    "Management",
    "Accounts Manager",
    "Sales / Accounts",
]


@router.get("/summary", response_model=AccountsSummaryResponse)
def get_accounts_summary(
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[User, Depends(require_roles(FINANCE_VIEW_ROLES))],
) -> AccountsSummaryResponse:
    return accounts_service.get_accounts_summary(db)


@router.get("", response_model=AccountsListResponse)
def list_accounts_records(
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[User, Depends(require_roles(FINANCE_VIEW_ROLES))],
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=5000),
    status_filter: str | None = Query(default=None, alias="status"),
    search: str | None = Query(default=None),
    compact: bool = Query(default=False),
) -> AccountsListResponse:
    total, items = accounts_service.list_accounts_records(
        db,
        page=page,
        page_size=page_size,
        status_filter=status_filter,
        search=search,
        compact=compact,
    )
    return AccountsListResponse(total=total, items=items, page=page, page_size=page_size)


@router.get("/scheduler/{ledger}", response_model=list[SchedulerLedgerEntry])
def list_scheduler_accounts(
    ledger: SchedulerLedger,
    current_user: Annotated[User, Depends(require_roles(FINANCE_VIEW_ROLES))],
    date_from: date | None = None,
    date_to: date | None = None,
):
    if date_from and date_to and date_from > date_to:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "date_from must be on or before date_to")
    try:
        rows = read_scheduler_accounts(ledger)
    except SQLAlchemyError:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Could not load the Scheduler accounts register") from None
    if not date_from and not date_to:
        return rows
    selected = []
    for row in rows:
        record_date = parse_date(row["record_date"])
        if record_date and (not date_from or record_date >= date_from) and (not date_to or record_date <= date_to):
            selected.append(row)
    return selected


@router.get("/purchases/report/{format}")
def download_purchase_report(
    format: Literal["pdf", "xlsx"],
    current_user: Annotated[User, Depends(require_roles(FINANCE_VIEW_ROLES))],
    destination: Literal["All", "Site", "Store", "Unassigned"] = "All",
    site: str | None = None,
    search: str = "",
    date_from: date | None = None,
    date_to: date | None = None,
    sort: Literal["date-desc", "date-asc", "site-asc", "site-desc", "supplier-asc", "supplier-desc"] = "date-desc",
):
    rows = list_scheduler_accounts("purchases", current_user, date_from, date_to)
    rows = [r for r in rows if purchase_reports.matches(r, destination, site, search.strip().lower())]
    if not rows:
        raise HTTPException(404, "No purchases match these filters.")
    rows = purchase_reports.sort_purchases(rows, sort)
    period = "All time"
    if date_from or date_to:
        period = str(date_from) if date_from == date_to else f"{date_from or 'Start'} to {date_to or 'Today'}"
    scope = "All destinations" if destination == "All" else destination
    if site is not None:
        scope += " / " + (site or "Unnamed site")
    subtitle = f"{period}   |   {scope}" + (f"   |   Search: {search.strip()}" if search.strip() else "")
    pdf = format == "pdf"
    body = (purchase_reports.pdf_report if pdf else purchase_reports.excel_report)(rows, subtitle)
    return Response(body, media_type="application/pdf" if pdf else purchase_reports.XLSX,
                    headers={"Cache-Control": "private, no-store",
                             "Content-Disposition": f'attachment; filename="Avora-purchases-{period}.{format}"'})


@router.get("/{record_id}", response_model=AccountsRecordRead)
def get_accounts_record(
    record_id: uuid.UUID,
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[User, Depends(require_roles(FINANCE_VIEW_ROLES))],
) -> AccountsRecordRead:
    return accounts_service.get_accounts_record(db, record_id)


@router.patch("/{record_id}", response_model=AccountsRecordRead)
def update_accounts_record(
    record_id: uuid.UUID,
    data: AccountsRecordUpdate,
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[User, Depends(require_roles(FINANCE_EDIT_ROLES))],
) -> AccountsRecordRead:
    return accounts_service.update_accounts_record(db, record_id, data, user_id=current_user.id)


@router.post("/{record_id}/invoices", response_model=AccountsRecordRead, status_code=status.HTTP_201_CREATED)
def create_invoice(
    record_id: uuid.UUID,
    data: InvoiceCreate,
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[User, Depends(require_roles(FINANCE_EDIT_ROLES))],
) -> AccountsRecordRead:
    return accounts_service.create_invoice(db, record_id, data, user_id=current_user.id)


@router.post("/{record_id}/payments", response_model=AccountsRecordRead, status_code=status.HTTP_201_CREATED)
def record_payment(
    record_id: uuid.UUID,
    data: PaymentCreate,
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[User, Depends(require_roles(FINANCE_EDIT_ROLES))],
) -> AccountsRecordRead:
    return accounts_service.record_payment(db, record_id, data, user_id=current_user.id)
