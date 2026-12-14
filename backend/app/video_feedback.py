"""Standalone public intake app. Run on loopback and tunnel only this listener."""

import ipaddress
import logging
import os
import sqlite3
import time
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import BinaryIO

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from app import models
from app.api.routes.files import UPLOAD_DIR
from app.db.session import SessionLocal
from app.video_feedback_queue import FeedbackQueue

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False)
logger = logging.getLogger(__name__)
MAX_VIDEO_SIZE = 50 * 1024 * 1024
MAX_REQUEST_SIZE = MAX_VIDEO_SIZE + 64 * 1024
DIVISIONS = {"Interior", "Exterior", "Signage"}
MAX_FEEDBACK_LENGTH = 1000
PAGE = Path(__file__).with_name("video_feedback.html")
request_counts: Counter[str] = Counter()
request_window = 0
queue_path = os.environ.get("VIDEO_FEEDBACK_QUEUE_PATH")
feedback_queue = (
    FeedbackQueue(Path(queue_path), os.environ.get("VIDEO_FEEDBACK_SYNC_TOKEN", ""))
    if queue_path else None
)
if feedback_queue:
    app.include_router(feedback_queue.router())


class UploadTooLarge(MultiPartException):
    pass


@app.get("/")
def feedback_page() -> FileResponse:
    return FileResponse(PAGE, media_type="text/html", headers={
        "Cache-Control": "no-store",
        "Referrer-Policy": "no-referrer",
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": (
            "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
            "media-src blob:; connect-src 'self'; form-action 'self'; frame-ancestors 'none'"
        ),
    })


def check_rate_limit(request: Request) -> None:
    global request_window
    host = request.client.host if request.client else "127.0.0.1"
    # Cloudflare supplies the visitor address to the quick tunnel and Render's public gateway.
    if feedback_queue or host == "127.0.0.1":
        try:
            host = str(ipaddress.ip_address(request.headers.get("CF-Connecting-IP", "")))
        except ValueError:
            pass
    window = int(time.monotonic()) // 600
    if window != request_window:
        request_counts.clear()
        request_window = window
    if (host not in request_counts and len(request_counts) >= 1024) or request_counts[host] >= 12:
        raise HTTPException(429, "Too many attempts. Try again in a few minutes.")
    request_counts[host] += 1


async def bounded_body(request: Request):
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_REQUEST_SIZE:
            raise UploadTooLarge("Video exceeds the 50 MB limit.")
        yield chunk


def video_format(file: BinaryIO) -> tuple[str, str]:
    head = file.read(4096)
    file.seek(0)
    if head.startswith(b"\x1a\x45\xdf\xa3") and b"\x42\x82\x84webm" in head:
        return ".webm", "video/webm"
    if head[4:8] == b"ftyp" and len(head) >= 16:
        brand = head[8:12]
        if brand == b"qt  ":
            return ".mov", "video/quicktime"
        if brand in {b"isom", b"iso2", b"iso4", b"iso5", b"iso6", b"mp41", b"mp42", b"avc1", b"M4V "}:
            return ".mp4", "video/mp4"
    raise HTTPException(415, "Choose an MP4, MOV, or WebM video.")


def existing_video_is_saved(db, submission_id: uuid.UUID, size: int) -> bool:
    feedback_id = db.scalar(select(models.Feedback.id).where(
        models.Feedback.video_submission_id == submission_id
    ))
    if feedback_id is None:
        return False
    attachments = db.scalars(select(models.Attachment).where(
        models.Attachment.entity_type == "feedback",
        models.Attachment.entity_id == str(feedback_id),
        models.Attachment.file_size == size,
    ))
    if any(Path(item.storage_path).is_file() and Path(item.storage_path).stat().st_size == size for item in attachments):
        return True
    raise HTTPException(503, "Existing feedback video is missing or incomplete.")


def save_feedback(
    submission_id: uuid.UUID, name: str, division: str, job_card: str, video: UploadFile,
    *, rating: int | None, comments: str, suggestions: str, received_at: datetime | None = None,
) -> None:
    if not video.size or video.size > MAX_VIDEO_SIZE:
        raise HTTPException(413, "Choose a video up to 50 MB.")
    extension, mime = video_format(video.file)
    path = None
    try:
        with SessionLocal.begin() as db:
            if existing_video_is_saved(db, submission_id, video.size):
                return
            received_at = received_at or datetime.now(timezone.utc)
            feedback = models.Feedback(
                video_submission_id=submission_id, submitted_customer_name=name,
                submitted_job_card=job_card or None, category=division, status="Received",
                rating=rating, comments=comments or None, suggestions=suggestions or None,
                received_at=received_at, created_at=received_at,
            )
            db.add(feedback)
            db.flush()
            folder = Path(UPLOAD_DIR) / "feedback"
            folder.mkdir(parents=True, exist_ok=True)
            target = folder / f"{feedback.id}{extension}"
            with target.open("xb") as output:
                path = target
                while chunk := video.file.read(1024 * 1024):
                    output.write(chunk)
                output.flush()
                os.fsync(output.fileno())
            if target.stat().st_size != video.size:
                raise OSError("Incomplete feedback video")
            db.add(models.Attachment(
                entity_type="feedback", entity_id=str(feedback.id), file_name=f"Video feedback{extension}",
                file_size=video.size, mime_type=mime, storage_path=str(path),
            ))
    except Exception as exc:
        if path is not None:
            path.unlink(missing_ok=True)
        if isinstance(exc, IntegrityError):
            with SessionLocal() as db:
                if existing_video_is_saved(db, submission_id, video.size):
                    return
        logger.exception("Video feedback could not be saved")
        raise HTTPException(503, "Could not save the video. Please retry.") from exc


@app.post("/api/public/video-feedback", status_code=201)
async def submit_feedback(request: Request) -> dict[str, bool]:
    check_rate_limit(request)
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "multipart/form-data":
        raise HTTPException(415, "Send the video using the feedback form.")
    try:
        form = await MultiPartParser(
            request.headers, bounded_body(request), max_files=1, max_fields=7, max_part_size=4096,
        ).parse()
    except UploadTooLarge as exc:
        raise HTTPException(413, exc.message) from exc
    except MultiPartException as exc:
        raise HTTPException(400, "Invalid feedback form.") from exc
    try:
        name = str(form.get("name", "")).strip()
        division = str(form.get("division", "")).strip()
        job_card = str(form.get("job_card", "")).strip()
        rating = str(form.get("rating", "")).strip()
        comments = str(form.get("comments", "")).strip()
        suggestions = str(form.get("suggestions", "")).strip()
        video = form.get("video")
        try:
            submission_id = uuid.UUID(str(form.get("submission_id")))
        except ValueError as exc:
            raise HTTPException(400, "Refresh the form and try again.") from exc
        if not 1 <= len(name) <= 150 or division not in DIVISIONS or len(job_card) > 100:
            raise HTTPException(422, "Enter your name and division. Job card number is optional.")
        if rating and rating not in {"1", "2", "3", "4", "5"}:
            raise HTTPException(422, "Choose a rating from 1 to 5 or leave it blank.")
        if len(comments) > MAX_FEEDBACK_LENGTH or len(suggestions) > MAX_FEEDBACK_LENGTH:
            raise HTTPException(422, f"Use at most {MAX_FEEDBACK_LENGTH} characters in each written field.")
        if not isinstance(video, UploadFile):
            raise HTTPException(422, "Record or choose a video.")
        if feedback_queue:
            if not video.size or video.size > MAX_VIDEO_SIZE:
                raise HTTPException(413, "Choose a video up to 50 MB.")
            video_format(video.file)
        await run_in_threadpool(
            feedback_queue.save if feedback_queue else save_feedback, submission_id, name, division, job_card, video,
            rating=int(rating) if rating else None, comments=comments, suggestions=suggestions,
        )
        return {"received": True}
    except (OSError, sqlite3.Error) as exc:
        logger.exception("Hosted video feedback could not be queued")
        raise HTTPException(503, "Could not save the video. Please retry.") from exc
    finally:
        await form.close()
