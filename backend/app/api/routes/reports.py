import csv
import io
from datetime import date
from typing import Annotated
from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session, joinedload

from app.api.deps import get_db, require_roles
from app.models.accounts import AccountsRecord
from app.models.auth import User
from app.models.production import WorkOrder
from app.models.project import Project
from app.services import accounts_service, enquiry_service, production_service, project_service, quotation_service

from app.sync.source_readers import read_original_production, read_scheduler_accounts, uses_scheduler_workflow

router = APIRouter()


def csv_row(writer, values):
    # Spreadsheet apps can interpret customer-provided text as formulas.
    writer.writerow([
        "'" + value if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")) else value
        for value in values
    ])


def in_range(day, date_from, date_to):
    return (not date_from or (day and day >= date_from)) and (not date_to or (day and day <= date_to))


@router.get("/enquiries/export")
def export_enquiries_csv(
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[User, Depends(require_roles(["Administrator", "Management", "Sales / Accounts", "Enquiry Staff"]))],
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
) -> Response:
    _, items = enquiry_service.list_enquiries(db, page_size=None, date_from=date_from, date_to=date_to)

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Enquiry Number", "Customer", "Status", "Priority", "Estimated Budget", "Created At", "Start Date", "Workflow Status", "Site", "Designer", "Reference"])
    for e in items:
        csv_row(writer, [
            e.enquiry_number,
            e.customer_name or "N/A",
            e.status,
            e.priority,
            str(e.estimated_budget) if e.estimated_budget is not None else "",
            e.created_at.isoformat() if e.created_at else "",
            e.start_date, e.source_status, e.site_location, e.assigned_employee_name, e.reference,
        ])

    return Response(
        content=output.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=enquiries_report.csv"},
    )


@router.get("/quotations/export")
def export_quotations_csv(
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[User, Depends(require_roles(["Administrator", "Management", "Sales / Accounts"]))],
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
) -> Response:
    _, items = quotation_service.list_quotations(db, page_size=None, date_from=date_from, date_to=date_to, compact=True)
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Quotation Number", "Rev", "Customer", "Status", "Subtotal", "Tax", "Total", "Created At"])
    for q in items:
        csv_row(writer, [
            q.quotation_number,
            q.revision_number,
            q.customer_name or "N/A",
            q.status,
            str(q.subtotal),
            str(q.tax_amount),
            str(q.total_amount),
            q.created_at.isoformat() if q.created_at else "",
        ])

    return Response(
        content=output.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=quotations_report.csv"},
    )


@router.get("/production/export")
def export_production_csv(
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[User, Depends(require_roles(["Administrator", "Management", "Production Manager"]))],
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
) -> Response:
    items = db.query(WorkOrder).options(joinedload(WorkOrder.customer)).filter(WorkOrder.is_deleted == False).all()
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Work Order Number", "Title", "Customer", "Status", "Priority", "Planned End", "Actual End"])
    if uses_scheduler_workflow(db):
        for row in read_original_production(date_from, date_to, workflow_only=True):
            csv_row(writer, [row["job_card_no"] or f"ENQ-{row['enquiry_number']}", row["project_name"],
                             row["client_name"], row["current_workflow_status"] or row["production_status"], "", "", ""])
    for w in items:
        if not in_range(w.created_at.date(), date_from, date_to):
            continue
        csv_row(writer, [
            w.work_order_number,
            w.title,
            w.customer.name if w.customer else "N/A",
            w.status,
            w.priority,
            str(w.planned_end_date or ""),
            str(w.actual_completion_date or ""),
        ])

    return Response(
        content=output.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=production_report.csv"},
    )


@router.get("/projects/export")
def export_projects_csv(
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[User, Depends(require_roles(["Administrator", "Super Admin", "Management"]))],
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
) -> Response:
    items = db.query(Project).options(joinedload(Project.customer)).filter(Project.is_deleted == False).all()
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Project Number", "Name", "Customer", "Status", "Priority", "Value", "Approval Date"])
    for p in items:
        if not in_range(p.created_at.date(), date_from, date_to):
            continue
        csv_row(writer, [
            p.project_number,
            p.name,
            p.customer.name if p.customer else "N/A",
            p.status,
            p.priority,
            str(p.project_value),
            str(p.approval_date or ""),
        ])
    return Response(
        content=output.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=projects_report.csv"},
    )


@router.get("/accounts/export")
def export_accounts_csv(
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[User, Depends(require_roles(["Administrator", "Super Admin", "Management", "Accounts Manager", "Sales / Accounts"]))],
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
) -> Response:
    items = db.query(AccountsRecord).options(joinedload(AccountsRecord.project)).filter(AccountsRecord.is_deleted == False).all()
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Reference", "Project", "Status / Document type", "Total Invoiced", "Total Received", "Outstanding", "Transfer / Bill Date", "Billing Document Amount", "Source"])
    for a in items:
        if not in_range(a.accounts_transfer_date, date_from, date_to):
            continue
        csv_row(writer, [
            a.accounts_number,
            a.project.project_number if a.project else "N/A",
            a.status,
            str(a.total_invoiced),
            str(a.total_received),
            str(a.outstanding_amount),
            str(a.accounts_transfer_date or ""),
            "",
            "Avora",
        ])
    if uses_scheduler_workflow(db):
        for row in read_scheduler_accounts("billing"):
            day = date.fromisoformat(row["record_date"]) if row["record_date"] else None
            if in_range(day, date_from, date_to):
                csv_row(writer, [row["document_number"], row["description"], row["status"],
                                 "", "", "", row["record_date"], row["amount"], "Designer Scheduler"])
    return Response(
        content=output.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=accounts_report.csv"},
    )


@router.get("/summary")
def get_reports_summary(
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[User, Depends(require_roles(["Administrator", "Super Admin", "Management", "Read-Only Management", "Accounts Manager"]))],
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
) -> dict:
    return {
        "enquiries": enquiry_service.get_enquiry_summary(db, date_from=date_from, date_to=date_to),
        "quotations": quotation_service.get_quotation_summary(db, date_from=date_from, date_to=date_to),
        "projects": project_service.get_project_summary(db),
        "production": production_service.get_production_summary(db, date_from=date_from, date_to=date_to),
        "accounts": accounts_service.get_accounts_summary(db),
    }
