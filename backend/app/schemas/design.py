import uuid
from datetime import date, datetime
from decimal import Decimal
from pydantic import BaseModel, ConfigDict


class DesignVersionRead(BaseModel):
    id: uuid.UUID
    version_number: int
    file_name: str
    file_url: str
    change_notes: str | None = None
    is_approved: bool
    created_at: datetime
    submitted_by_name: str | None = None

    model_config = ConfigDict(from_attributes=True)


class DesignVersionCreate(BaseModel):
    file_name: str
    file_url: str
    change_notes: str | None = None


class DesignBase(BaseModel):
    enquiry_id: uuid.UUID | None = None
    project_id: uuid.UUID | None = None
    assigned_designer_id: uuid.UUID | None = None
    title: str
    description: str | None = None
    site_location: str | None = None
    priority: str = "Medium"
    approval_status: str = "Pending"
    design_value: Decimal | None = None
    estimated_hours: Decimal | None = None
    expected_completion_date: date | None = None
    remarks: str | None = None
    drop_reason: str | None = None


class DesignCreate(DesignBase):
    pass


class DesignUpdate(BaseModel):
    project_id: uuid.UUID | None = None
    assigned_designer_id: uuid.UUID | None = None
    title: str | None = None
    description: str | None = None
    site_location: str | None = None
    priority: str | None = None
    approval_status: str | None = None
    design_value: Decimal | None = None
    estimated_hours: Decimal | None = None
    actual_hours: Decimal | None = None
    expected_completion_date: date | None = None
    remarks: str | None = None
    drop_reason: str | None = None


class DesignStatusUpdate(BaseModel):
    status: str
    notes: str | None = None
    drop_reason: str | None = None


class DesignStatusHistoryRead(BaseModel):
    id: uuid.UUID
    from_status: str | None = None
    to_status: str
    notes: str | None = None
    changed_by_name: str | None = None
    created_at: datetime


class DesignRead(DesignBase):
    id: uuid.UUID
    design_number: str
    status: str
    is_read_only: bool = False
    source_system: str | None = None
    source_enquiry_id: str | None = None
    source_status: str | None = None
    actual_hours: Decimal | None = None
    completed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    enquiry_number: str | None = None
    assigned_designer_name: str | None = None
    versions: list[DesignVersionRead] = []
    status_history: list[DesignStatusHistoryRead] = []

    model_config = ConfigDict(from_attributes=True)


class DesignListResponse(BaseModel):
    total: int
    items: list[DesignRead]
    page: int
    page_size: int


class DesignSummaryResponse(BaseModel):
    total_designs: int
    pending_designs: int
    in_progress_designs: int
    completed_designs: int
    dropped_designs: int = 0
    overdue_designs: int
