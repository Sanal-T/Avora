import uuid
from typing import Annotated, Literal
from urllib.parse import quote

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import get_db, require_roles
from app.core.config import get_settings
from app.models.auth import User
from app.sync.mirror_readers import list_sync_quotations_as_read

router = APIRouter()
Manager = Annotated[User, Depends(require_roles(["Administrator", "Super Admin", "Management"]))]
Database = Annotated[Session, Depends(get_db)]


class ReviewMessage(BaseModel):
    message_id: uuid.UUID
    kind: Literal["comment", "revision"]
    body: str = Field(min_length=1, max_length=4000)
    option_index: int | None = Field(default=None, ge=0)
    row_revision: str | None = None


def call_review_service(user: User, method: str, path: str, data=None):
    settings = get_settings()
    if not settings.quotation_review_token:
        raise HTTPException(503, "Quotation review connection is not configured.")
    headers = {
        "x-quotation-review-token": settings.quotation_review_token.get_secret_value(),
        "x-avora-user-id": str(user.id),
        "x-avora-user-name": quote(user.full_name, safe=""),
    }
    try:
        response = httpx.request(method, settings.quotation_review_api_url.rstrip("/") + "/api/avora-review" + path,
                                 headers=headers, json=data, timeout=8.0)
    except httpx.RequestError as exc:
        raise HTTPException(503, "Quotation System review service is unavailable.") from exc
    if response.is_error:
        message = "Quotation System review service is unavailable."
        if response.status_code in (400, 403, 404, 409):
            try:
                message = response.json().get("error", message)
            except ValueError:
                pass
            raise HTTPException(response.status_code, message)
        raise HTTPException(503, message)
    try:
        return response.json()
    except ValueError as exc:
        raise HTTPException(503, "Invalid response from Quotation System review service.") from exc


def source_quote(db: Session, quotation_id: uuid.UUID) -> str:
    rows = list_sync_quotations_as_read(db, quotation_id=quotation_id)
    row = next((item for item in rows if item.id == quotation_id and item.source_quote_id), None)
    if row is None:
        raise HTTPException(404, "Connected quotation not found.")
    return row.source_quote_id


@router.get("/quotes/{quotation_id}")
def get_reviews(quotation_id: uuid.UUID, db: Database, user: Manager):
    return call_review_service(user, "GET", "/quotes/" + quote(source_quote(db, quotation_id), safe=""))


@router.post("/quotes/{quotation_id}")
def post_review(quotation_id: uuid.UUID, data: ReviewMessage, db: Database, user: Manager):
    if data.kind == "revision" and (data.option_index is None or not data.row_revision):
        raise HTTPException(409, "Reload and select the quotation option before requesting revision.")
    payload = data.model_dump(mode="json")
    payload["avora_quote_id"] = str(quotation_id)
    return call_review_service(user, "POST", "/quotes/" + quote(source_quote(db, quotation_id), safe=""), payload)


@router.get("/notifications")
def get_notifications(user: Manager):
    return call_review_service(user, "GET", "/notifications")


@router.patch("/notifications/{notification_id}")
def read_notification(notification_id: str, user: Manager):
    if notification_id != "all":
        try:
            uuid.UUID(notification_id)
        except ValueError as exc:
            raise HTTPException(400, "Invalid notification.") from exc
    return call_review_service(user, "PATCH", "/notifications/" + notification_id)
