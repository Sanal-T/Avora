"""Import responses from the company feedback form into AVORA."""

import json
import logging
import uuid
from pathlib import Path
from urllib.parse import quote

import httpx
from sqlalchemy import select, text

from app.api.routes.files import MAX_FILE_SIZE, UPLOAD_DIR
from app.core.config import Settings
from app.db.session import SessionLocal
from app.models.feedback import Feedback
from app.models.system import Attachment
from app.sync.mapper import parse_datetime

logger = logging.getLogger(__name__)
SCOPES = [
    "https://www.googleapis.com/auth/forms.body.readonly",
    "https://www.googleapis.com/auth/forms.responses.readonly",
    "https://www.googleapis.com/auth/drive.readonly",
]
QUESTIONS = {
    "customer": "Customer or company name",
    "division": "Division",
    "rating": "Overall rating",
    "comments": "Service and product quality",
    "suggestions": "Suggestions or complaints",
    "job_card": "Job card number (if known)",
    "photos": "Photos (optional)",
}
IMAGE_TYPES = {
    "image/jpeg": ".jpg", "image/png": ".png", "image/gif": ".gif",
    "image/webp": ".webp", "image/heic": ".heic", "image/heif": ".heif",
    "image/bmp": ".bmp", "image/tiff": ".tiff", "image/avif": ".avif",
}


def _json(client: httpx.Client, url: str, **params):
    response = client.get(url, params=params)
    response.raise_for_status()
    return response.json()


def _save_photo(client: httpx.Client, db, feedback_id: uuid.UUID, photo: dict) -> Path:
    mime = photo.get("mimeType", "")
    folder = Path(UPLOAD_DIR) / "feedback"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (str(uuid.uuid4()) + IMAGE_TYPES[mime])
    file_id = quote(photo["fileId"], safe="")
    size = 0
    try:
        with client.stream("GET", f"https://www.googleapis.com/drive/v3/files/{file_id}", params={"alt": "media"}) as response:
            response.raise_for_status()
            with path.open("xb") as output:
                for chunk in response.iter_bytes():
                    size += len(chunk)
                    if size > MAX_FILE_SIZE:
                        raise ValueError("Photo exceeds the 10 MB limit.")
                    output.write(chunk)
        db.add(Attachment(
            entity_type="feedback", entity_id=str(feedback_id),
            file_name=(photo.get("fileName") or path.name)[:255],
            file_size=size, mime_type=mime, storage_path=str(path),
        ))
    except Exception:
        path.unlink(missing_ok=True)
        raise
    return path


def _import_response(client: httpx.Client, form_id: str, ids: dict, response: dict) -> bool:
    response_key = f"{form_id}/{response['responseId']}"
    answers = response.get("answers", {})

    def answer(field):
        values = answers.get(ids[field], {}).get("textAnswers", {}).get("answers", [])
        return values[0]["value"].strip() if values else ""

    paths = []
    try:
        with SessionLocal.begin() as db:
            if db.get_bind().dialect.name == "postgresql":
                db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"), {"key": response_key})
            if db.scalar(select(Feedback.id).where(Feedback.google_response_key == response_key)):
                return False
            division, rating = answer("division"), answer("rating")
            if division not in {"Interior", "Exterior", "Signage"} or rating not in {"1", "2", "3", "4", "5"}:
                raise ValueError("Invalid feedback division or rating.")
            submitted = parse_datetime(response["createTime"])
            if submitted is None:
                raise ValueError("Missing submission time.")
            feedback = Feedback(
                id=uuid.uuid4(), google_response_key=response_key, category=division,
                rating=int(rating), status="Received", received_at=submitted, created_at=submitted,
                submitted_customer_name=answer("customer") or None,
                submitted_job_card=answer("job_card") or None,
                comments=answer("comments") or None, suggestions=answer("suggestions") or None,
            )
            db.add(feedback)
            photos = answers.get(ids["photos"], {}).get("fileUploadAnswers", {}).get("answers", [])
            for photo in photos:
                if photo.get("mimeType") in IMAGE_TYPES:
                    paths.append(_save_photo(client, db, feedback.id, photo))
                else:
                    logger.warning("Skipped unsupported Google feedback photo type.")
    except Exception:
        for path in paths:
            path.unlink(missing_ok=True)
        raise
    return True


def import_google_feedback(settings: Settings) -> tuple[int, int]:
    if settings.google_feedback_credentials_file is None:
        raise ValueError("Set GOOGLE_FEEDBACK_CREDENTIALS_FILE before importing feedback.")
    credentials = json.loads(settings.google_feedback_credentials_file.read_text(encoding="utf-8"))
    form_id = settings.google_feedback_form_id
    base_url = f"https://forms.googleapis.com/v1/forms/{quote(form_id, safe='')}"
    with httpx.Client(timeout=30) as client:
        token = client.post("https://oauth2.googleapis.com/token", data={
            "grant_type": "refresh_token",
            **{key: credentials[key] for key in ("client_id", "client_secret", "refresh_token")},
        })
        token.raise_for_status()
        client.headers["Authorization"] = f"Bearer {token.json()['access_token']}"
        fields = {
            item["title"]: item["questionItem"]["question"]["questionId"]
            for item in _json(client, base_url).get("items", []) if "questionItem" in item
        }
        ids = {key: fields[title] for key, title in QUESTIONS.items()}
        imported = failed = 0
        params = {}
        while True:
            page = _json(client, f"{base_url}/responses", pageSize=100, **params)
            for response in page.get("responses", []):
                try:
                    imported += _import_response(client, form_id, ids, response)
                except Exception as exc:
                    failed += 1
                    logger.warning("Google feedback response import failed (%s); will retry.", type(exc).__name__)
            if not page.get("nextPageToken"):
                return imported, failed
            params["pageToken"] = page["nextPageToken"]
