import uuid
from datetime import date, datetime
from decimal import Decimal
from pydantic import BaseModel, ConfigDict, Field


class EnquiryStatusHistoryRead(BaseModel):
    id: uuid.UUID
    from_status: str | None = None
    to_status: str
    notes: str | None = None
    created_at: datetime
    changed_by_name: str | None = None

    model_config = ConfigDict(from_attributes=True)


class EnquiryBase(BaseModel):
    customer_id: uuid.UUID
    assigned_employee_id: uuid.UUID | None = None
    source: str | None = "Direct"
    enquiry_type: str | None = None
    requirement_summary: str = Field(min_length=1)
    estimated_budget: Decimal | None = Field(default=None, ge=Decimal("0.00"))
    priority: str = "Medium"
    remarks: str | None = None


class EnquiryCreate(EnquiryBase):
    pass


class EnquiryUpdate(BaseModel):
    assigned_employee_id: uuid.UUID | None = None
    source: str | None = None
    enquiry_type: str | None = None
    requirement_summary: str | None = None
    estimated_budget: Decimal | None = None
    priority: str | None = None
    pending_reason: str | None = None
    lost_reason: str | None = None
    remarks: str | None = None


class EnquiryStatusUpdate(BaseModel):
    status: str
    rejection_reason: str | None = None
    pending_reason: str | None = None
    lost_reason: str | None = None
    notes: str | None = None


class EnquiryRead(EnquiryBase):
    id: uuid.UUID
    customer_id: uuid.UUID | None = None
    enquiry_number: str
    status: str
    is_read_only: bool = False
    source_system: str | None = None
    source_status: str | None = None
    workflow_history: list[dict] = []
    workflow_stage_statuses: dict[str, str] = {}
    workflow_review_required: bool = False
    site_location: str | None = None
    start_date: date | None = None
    reference: str | None = None
    customer_phone: str | None = None
    customer_email: str | None = None
    related_records: list[dict[str, str]] = Field(default_factory=list)
    scheduler_details: dict[str, str | int | float | bool | None] | None = None
    scheduler_work_id: str | None = None
    drop_reason: str | None = None
    rejection_reason: str | None = None
    pending_reason: str | None = None
    lost_reason: str | None = None
    qualified_at: datetime | None = None
    qualified_by_name: str | None = None
    converted_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    customer_name: str | None = None
    customer_company: str | None = None
    assigned_employee_name: str | None = None
    status_history: list[EnquiryStatusHistoryRead] = []

    model_config = ConfigDict(from_attributes=True)


class EnquiryListResponse(BaseModel):
    total: int
    items: list[EnquiryRead]
    page: int
    page_size: int


class EnquirySummaryResponse(BaseModel):
    total_enquiries: int
    qualified_enquiries: int
    pending_enquiries: int
    converted_enquiries: int
    rejected_enquiries: int
    conversion_rate: float
