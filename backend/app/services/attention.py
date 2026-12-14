"""Live attention queue. Only supplemental dates are stored in Avora."""
from collections import Counter
from datetime import date, datetime, time, timedelta, timezone
from typing import Literal

from fastapi import HTTPException, status
from pydantic import BaseModel
from sqlalchemy import String, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Mapped, Session, mapped_column, joinedload, selectinload

from app.core.config import get_settings
from app.db.base import Base
from app.models.design import Design
from app.models.enquiry import Enquiry
from app.models.feedback import Feedback
from app.models.production import ProductionSlot, WorkOrder
from app.models.quotation import Quotation, QuotationFollowUp
from app.services import audit_service
from app.sync.mapper import parse_date, parse_datetime, SOURCE_SCHEDULER, SOURCE_QUOTATIONS
from app.sync.mirror_readers import map_sync_design_status, map_sync_complaint_status, map_sync_production_status
from app.sync.source_readers import (
    source_engine, source_enabled, uses_original_databases, read_original_production, read_scheduler_accounts,
)

IST = timezone(timedelta(hours=5, minutes=30))
PRIORITIES = ("Critical", "High", "Upcoming")
ALL_ACCESS_ROLES = {
    "Administrator",
    "Super Admin",
    "Management",
    "Department Manager",
    "Read-Only Management",
}
DEPARTMENT_VIEW_ROLES = {
    "enquiries": ALL_ACCESS_ROLES | {"Sales / Accounts", "Enquiry Staff", "Sales"},
    "designs": ALL_ACCESS_ROLES | {"Design Team", "Designer", "Project Manager"},
    "quotations": ALL_ACCESS_ROLES | {"Sales / Accounts", "Sales", "Production Manager", "Project Manager"},
    "production": ALL_ACCESS_ROLES | {"Production Manager", "Project Manager"},
    "feedback": ALL_ACCESS_ROLES | {"Enquiry Staff", "Sales / Accounts", "Production Manager", "Design Team", "Project Manager"},
}
EDIT_ROLES = {
    "designs": {"Administrator", "Super Admin", "Management", "Design Team"},
    "quotations": {"Administrator", "Super Admin", "Management", "Sales / Accounts"},
}


class AttentionDate(Base):
    __tablename__ = "attention_dates"
    record_key: Mapped[str] = mapped_column(String(180), primary_key=True)
    event_date: Mapped[date]


class FollowUpRemark(Base):
    __tablename__ = "quotation_follow_up_remarks"
    record_key: Mapped[str] = mapped_column(String(180), primary_key=True)
    remarks: Mapped[str] = mapped_column(String(2000))


class ActionItem(BaseModel):
    key: str
    department_id: str
    title: str
    description: str
    reference: str
    client: str = ""
    project: str = ""
    owner: str = ""
    status: str = ""
    enquiry_id: str | None = None
    due: datetime | None = None
    opened: datetime | None = None
    priority: Literal["Critical", "High", "Upcoming"] | None = None
    date_label: str | None = None
    event_date: date | None = None
    remarks: str = ""
    editable: bool = False


def day_end(value):
    day = parse_date(value)
    return datetime.combine(day, time(23, 59, 59), IST) if day else None


def parse_ist_datetime(value):
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.replace(tzinfo=IST) if value.tzinfo is None else value.astimezone(IST)
    if isinstance(value, date):
        return day_end(value)
    if isinstance(value, str):
        txt = value.strip()
        if not txt:
            return None
        if "T" not in txt and " " not in txt and len(txt) <= 10:
            return day_end(txt)
        try:
            dt = datetime.fromisoformat(txt.replace("Z", "+00:00"))
        except ValueError:
            return day_end(txt)
        return dt.replace(tzinfo=IST) if dt.tzinfo is None else dt.astimezone(IST)
    return None


def name(employee):
    return f"{employee.first_name} {employee.last_name}".strip() if employee else ""


def normalized(value):
    return str(value or "").strip().casefold()


def source_rows(system, query):
    if not source_enabled(system):
        raise ConnectionError("Source disabled")
    with source_engine(system).connect() as connection:
        return connection.execute(text(query)).mappings().all()


def department_for_record_key(record_key: str) -> str | None:
    if record_key.startswith(("approval:", "local-approval:")):
        return "designs"
    if record_key.startswith(("follow:", "local-follow:", "handoff:")):
        return "quotations"
    if record_key.startswith("work-confirmed:"):
        return "accounts"
    return None


class Attention:
    def __init__(self, db: Session, user, finance_view_roles, finance_edit_roles, now=None):
        self.db = db
        if now is None:
            self.now = datetime.now(IST)
        elif now.tzinfo is None:
            self.now = now.replace(tzinfo=IST)
        else:
            self.now = now.astimezone(IST)
        self.settings = get_settings()
        self.user = user
        self.roles = {role.name for role in user.roles}
        self.finance_view_roles = set(finance_view_roles)
        self.edit_roles = {**EDIT_ROLES, "accounts": set(finance_edit_roles)}
        self.dates = dict(db.query(AttentionDate.record_key, AttentionDate.event_date).all())
        self.items: dict[str, ActionItem] = {}
        self.records: dict[str, ActionItem] = {}
        self.slots: dict[str, list[ProductionSlot]] = {}
        self.scheduled_cards: set[str] = set()
        self.closed_jobs: set[str] = set()
        self.scheduler_task_titles: dict[str, str | None] = {}
        self.unavailable_sources: list[str] = []

    def mark_unavailable(self, source_name: str):
        if source_name not in self.unavailable_sources:
            self.unavailable_sources.append(source_name)

    def can_view_department(self, department: str) -> bool:
        if self.user.is_superuser:
            return True
        if department == "accounts":
            return bool(self.roles & self.finance_view_roles)
        if not self.roles:
            return True
        return bool(self.roles & DEPARTMENT_VIEW_ROLES.get(department, ALL_ACCESS_ROLES))

    def add(self, key, department, title, ref, *, due=None, level="Critical", immediate=False,
            client=None, project=None, owner=None, status=None, enquiry=None, opened=None, label=None):
        if not self.can_view_department(department):
            return
        editable = bool(label and (self.user.is_superuser or self.roles & self.edit_roles.get(department, set())))
        item = ActionItem(
            key=key, department_id=department, title=title, reference=str(ref or key),
            description=" · ".join(str(v) for v in (ref, client, project) if v),
            client=client or "", project=project or "", owner=owner or "", status=status or "",
            enquiry_id=str(enquiry) if enquiry else None, due=due, opened=opened,
            date_label=label, event_date=self.dates.get(key), editable=editable,
        )
        if editable:
            self.records[key] = item
        if immediate or (due and due <= self.now):
            item.priority = level
        elif due and due <= self.now + timedelta(hours=self.settings.attention_upcoming_hours):
            item.priority = "Upcoming"
        else:
            return
        self.items[key] = item

    def restrict_to_recent_designs(self):
        # Dashboard ranges never widen the attention centre's 30 IST calendar days.
        start = datetime.combine(self.now.date() - timedelta(days=29), time.min, IST)
        self.items = {
            key: item for key, item in self.items.items()
            if item.department_id == "designs" and item.due and start <= item.due <= self.now
        }

    def latest_designs(self):
        return sorted(self.items.values(), key=lambda row: (-row.due.timestamp(), row.key))

    def ordered(self):
        return sorted(self.items.values(), key=lambda row: (
            PRIORITIES.index(row.priority), row.due or row.opened or self.now, row.key,
        ))

    def counts(self):
        counts = Counter(item.priority for item in self.items.values())
        return {p: counts[p] for p in PRIORITIES}

    def department_counts(self):
        counts = Counter(item.department_id for item in self.items.values())
        return dict(counts)

    def approval(self, key, ref, **fields):
        requested = self.dates.get(key)
        due = day_end(requested + timedelta(days=self.settings.attention_approval_days)) if requested else None
        self.add(key, "designs", "Customer approval pending", ref, due=due, level="High",
                 label="Approval requested", **fields)

    def follow_up(self, key, ref, sent, scheduled, **fields):
        activity = self.dates.get(key)
        base = max(filter(None, (activity, sent)), default=None)
        due = scheduled
        if not due or (activity and activity >= due):
            due = base + timedelta(days=self.settings.attention_follow_up_days) if base else None
        self.add(key, "quotations", "Follow up with customer", ref, due=day_end(due), level="High",
                 label="Last sent or contacted", **fields)

    def scheduler(self):
        try:
            enquiries = source_rows(SOURCE_SCHEDULER, """
                SELECT id, sl_no, status, client_name, project_name, designer_name, linked_task_id,
                       target_date, quotation_number, follow_up_date, job_card_date, linked_work_confirmed_id,
                       job_card_no, updated_at, created_at
                FROM public.enquiries_register
            """)
            tasks = source_rows(SOURCE_SCHEDULER, """
                SELECT t.id, t.title, t.status, t.deadline_at, u.name
                FROM public.tasks t LEFT JOIN public.users u ON u.id = t.user_id
                WHERE NOT COALESCE(t.is_break, false)
            """)
            complaints = source_rows(SOURCE_SCHEDULER, """
                SELECT id, sl_no, status, client_name, complaint_details, complaint_date, rectified_date
                FROM public.complaints_register
            """)
        except (SQLAlchemyError, ConnectionError, OSError):
            self.mark_unavailable("Designer Scheduler")
            return

        by_number = {}
        try:
            quotes = source_rows(SOURCE_QUOTATIONS, """
                SELECT quote_no, client_name, project_name FROM public.quotations
                WHERE quote_no IS NOT NULL ORDER BY updated_at DESC NULLS LAST, id DESC
            """)
            for quote in quotes:
                if normalized(quote["quote_no"]):
                    by_number.setdefault(normalized(quote["quote_no"]), quote)
        except (SQLAlchemyError, ConnectionError, OSError):
            self.mark_unavailable("Quotation Software")

        tasks_by_id = {}
        for task in tasks:
            tid = task["id"]
            tasks_by_id[tid] = task
            self.scheduler_task_titles[f"D-{int(tid):04d}"] = task["title"]

        linked = set()
        for row in enquiries:
            pk = row["id"]
            ref = f"ENQ-{row['sl_no'] or pk}"
            status = normalized(row["status"])
            fields = dict(client=row["client_name"], project=row["project_name"], status=row["status"], enquiry=pk)
            if status in ("new", "enquiry", "details pending"):
                last = parse_ist_datetime(row["updated_at"] or row["created_at"])
                if last:
                    self.add(f"enquiry:{pk}", "enquiries", "Enquiry awaiting action", ref, level="High",
                             due=last + timedelta(hours=self.settings.attention_enquiry_hours), **fields)
            elif status == "designing":
                linked_task_id = row["linked_task_id"]
                linked_task = tasks_by_id.get(linked_task_id) if linked_task_id is not None else None
                if linked_task_id is not None:
                    linked.add(linked_task_id)
                due = day_end(row["target_date"])
                owner = row["designer_name"]
                if due is None and linked_task is not None:
                    if map_sync_design_status(linked_task["status"]) not in ("Completed", "Cancelled", "Dropped") and linked_task["deadline_at"]:
                        due = parse_ist_datetime(linked_task["deadline_at"])
                        owner = owner or linked_task["name"]
                if due is not None:
                    self.add(f"designing:{pk}", "designs", "Design deadline", ref,
                             owner=owner, due=due, **fields)
            elif status == "design approval pending":
                self.approval(f"approval:{pk}", ref, owner=row["designer_name"], **fields)
            elif status in ("quote sent", "quote approval pending", "work confirmed"):
                number = normalized(row["quotation_number"])
                quote = by_number.get(number, {})
                fields["client"] = fields["client"] or quote.get("client_name")
                fields["project"] = fields["project"] or quote.get("project_name")
                if number:
                    ref += f" / {row['quotation_number']}"
                if status == "work confirmed":
                    job_id = str(row["linked_work_confirmed_id"] or "")
                    enq_job_id = f"enquiry-{pk}"
                    card = normalized(row["job_card_no"])
                    confirmed = parse_date(row["job_card_date"])
                    if (
                        confirmed
                        and job_id not in self.slots
                        and enq_job_id not in self.slots
                        and card not in self.scheduled_cards
                        and job_id not in self.closed_jobs
                        and enq_job_id not in self.closed_jobs
                    ):
                        self.add(f"handoff:{pk}", "quotations", "Hand off confirmed work", ref, level="High",
                                 due=day_end(confirmed + timedelta(days=self.settings.attention_handoff_days)), **fields)
                else:
                    self.follow_up(f"follow:{pk}", ref, None, parse_date(row["follow_up_date"]), **fields)

        for task in tasks:
            if task["id"] in linked or not task["deadline_at"] or map_sync_design_status(task["status"]) in ("Completed", "Cancelled", "Dropped"):
                continue
            self.add(f"task:{task['id']}", "designs", "Design deadline", f"TSK-{task['id']}",
                     project=task["title"], owner=task["name"], status=task["status"],
                     due=parse_ist_datetime(task["deadline_at"]))

        for row in complaints:
            if map_sync_complaint_status(row["status"]) != "Closed" and not parse_date(row["rectified_date"]):
                self.add(f"complaint:{row['id']}", "feedback", "Unresolved complaint", f"CMP-{row['sl_no'] or row['id']}",
                         client=row["client_name"], project=row["complaint_details"], status=row["status"],
                         immediate=True, opened=day_end(row["complaint_date"]))

    def accounts(self):
        for ledger in ("purchases", "work-confirmed"):
            try:
                rows = read_scheduler_accounts(ledger)
            except (SQLAlchemyError, ConnectionError, OSError):
                self.mark_unavailable("Designer Scheduler Finance")
                return
            for row in rows:
                if (row["balance"] or 0) <= 0 or normalized(row["status"]) in ("paid", "settled", "cancelled", "fully paid"):
                    continue
                vendor = ledger == "purchases"
                key = f"{ledger}:{row['id']}"
                self.add(key, "accounts", "Vendor payment" if vendor else "Customer payment",
                         row["reference"] or row["document_number"] or f"#{row['id']}",
                         client=row["party_name"], project=row["description"], status=row["status"],
                         due=day_end(row["due_date"] if vendor else self.dates.get(key)),
                         label=None if vendor else "Customer payment due")

    def production(self, external):
        slots = self.db.query(ProductionSlot).filter_by(is_deleted=False).all()
        self.scheduled_cards = set()
        for slot in slots:
            if normalized(slot.status) in ("cancelled", "canceled"):
                continue
            job_id = slot.scheduler_job_id or str(slot.work_order_id or "")
            if job_id:
                self.slots.setdefault(job_id, []).append(slot)
            if normalized(slot.work_order_code):
                self.scheduled_cards.add(normalized(slot.work_order_code))

        jobs = []
        if external:
            try:
                jobs = read_original_production(None, None)
            except (SQLAlchemyError, ConnectionError, OSError):
                self.mark_unavailable("Designer Scheduler")
        for job in jobs:
            key = job["id"]
            if map_sync_production_status(job["production_status"]) == "completed" or normalized(job["production_status"]) in ("cancelled", "dropped"):
                self.closed_jobs.add(key)
                continue
            card = normalized(job["job_card_no"])
            if key not in self.slots and (not card or card not in self.scheduled_cards):
                self.add(f"job:{key}", "production", "Schedule production", job["job_card_no"] or key,
                         level="High", immediate=True, client=job["client_name"], project=job["project_name"],
                         status=job["production_status"], enquiry=job["enquiry_id"], opened=day_end(job["job_card_date"]))

        orders = self.db.query(WorkOrder).options(joinedload(WorkOrder.customer)).all()
        for order in orders:
            key = str(order.id)
            if order.is_deleted or order.actual_completion_date or normalized(order.status) in ("completed", "cancelled", "delivered", "closed"):
                self.closed_jobs.add(key)
                continue
            fields = dict(client=order.customer.name if order.customer else "", project=order.title, owner=order.responsible_team, status=order.status)
            if key not in self.slots and not order.production_slot:
                self.add(f"job:{key}", "production", "Schedule production", order.work_order_number,
                         level="High", immediate=True, opened=parse_ist_datetime(order.created_at), **fields)
            if order.planned_end_date:
                self.add(f"order:{key}", "production", "Work order completion", order.work_order_number,
                         due=day_end(order.planned_end_date), **fields)
                if f"order:{key}" in self.items:
                    self.items.pop(f"job:{key}", None)

        for slot in slots:
            key = slot.scheduler_job_id or str(slot.work_order_id or "")
            if key in self.closed_jobs or normalized(slot.status) in ("cancelled", "canceled", "completed", "done"):
                continue
            if f"order:{key}" in self.items:
                continue
            self.add(f"slot:{slot.id}", "production", "Scheduled completion", slot.code,
                     client=slot.client, project=slot.title, owner=slot.lead_worker, status=slot.status,
                     due=datetime.combine(slot.end_date, time.fromisoformat(slot.end_time or "17:00"), IST))

    def local(self, external: bool = False):
        for row in self.db.query(Enquiry).options(joinedload(Enquiry.customer), joinedload(Enquiry.assigned_employee)).filter_by(is_deleted=False):
            if normalized(row.status) in ("new", "details pending"):
                self.add(f"local-enquiry:{row.id}", "enquiries", "Enquiry awaiting action", row.enquiry_number,
                         level="High", client=row.customer.name if row.customer else "", project=row.requirement_summary, status=row.status,
                         owner=name(row.assigned_employee), due=parse_ist_datetime(row.updated_at) + timedelta(hours=self.settings.attention_enquiry_hours))
        for design in self.db.query(Design).options(joinedload(Design.assigned_designer)).filter_by(is_deleted=False):
            if external and design.title and design.title == self.scheduler_task_titles.get(design.design_number):
                continue
            if normalized(design.status) in ("approved", "completed", "cancelled", "rejected", "dropped") or design.completed_at:
                continue
            fields = dict(project=design.title, owner=name(design.assigned_designer), status=design.status)
            self.add(f"design:{design.id}", "designs", "Design deadline", design.design_number,
                     due=day_end(design.expected_completion_date), **fields)
            if normalized(design.status) in ("client review", "design approval pending") and normalized(design.approval_status) == "pending":
                self.approval(f"local-approval:{design.id}", design.design_number, **fields)
        quotes = self.db.query(Quotation).options(
            joinedload(Quotation.customer), selectinload(Quotation.follow_ups).joinedload(QuotationFollowUp.assigned_employee)
        ).filter_by(is_deleted=False)
        for quote in quotes:
            if normalized(quote.status) in ("converted", "rejected", "cancelled", "approved", "expired"):
                continue
            pending = [f for f in quote.follow_ups if not f.is_completed]
            if not pending and (quote.follow_ups or not quote.sent_date):
                continue
            follow = min(pending, key=lambda f: f.next_follow_up_date or f.scheduled_date, default=None)
            self.follow_up(f"local-follow:{quote.id}", quote.quotation_number, quote.sent_date,
                           (follow.next_follow_up_date or follow.scheduled_date) if follow else None,
                           client=quote.customer.name if quote.customer else "", status=quote.status, owner=name(follow.assigned_employee) if follow else "")
        for row in self.db.query(Feedback).options(joinedload(Feedback.customer)).filter_by(is_deleted=False, resolved_at=None):
            if normalized(row.complaints) and map_sync_complaint_status(row.status) != "Closed":
                self.add(f"feedback:{row.id}", "feedback", "Unresolved complaint", row.submitted_job_card or str(row.id),
                         client=row.submitted_customer_name or (row.customer.name if row.customer else ""),
                         project=row.complaints, status=row.status, immediate=True, opened=parse_ist_datetime(row.received_at or row.created_at))


def save_attention_date(
    db: Session,
    record_key: str,
    event_date: date | None,
    user,
    finance_edit_roles,
) -> date | None:
    dept = department_for_record_key(record_key)
    if not dept:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unsupported record_key prefix.")
    roles = {role.name for role in user.roles}
    allowed = EDIT_ROLES.get(dept, set()) if dept != "accounts" else set(finance_edit_roles)
    if not user.is_superuser and not (roles & allowed):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Not permitted to update {dept} attention dates.",
        )

    existing = db.query(AttentionDate).filter(AttentionDate.record_key == record_key).first()
    try:
        if event_date is None:
            if existing:
                db.delete(existing)
        elif existing:
            existing.event_date = event_date
        else:
            db.add(AttentionDate(record_key=record_key, event_date=event_date))

        audit_service.log_audit_action(
            db,
            action="UPDATE" if event_date is not None else "DELETE",
            entity_type="attention_date",
            entity_id=None,
            user_id=user.id,
            changes_summary=f"Attention date for {record_key} set to {event_date.isoformat() if event_date else 'cleared'}",
            commit=False,
        )
        db.commit()
        return event_date
    except Exception:
        db.rollback()
        raise


def collect(db, user, finance_view_roles, finance_edit_roles, now=None):
    queue = Attention(db, user, finance_view_roles, finance_edit_roles, now=now)
    external = uses_original_databases(db)
    queue.production(external)
    if external:
        queue.scheduler()
        if user.is_superuser or queue.roles.intersection(finance_view_roles):
            queue.accounts()
    queue.local(external=external)
    return queue
