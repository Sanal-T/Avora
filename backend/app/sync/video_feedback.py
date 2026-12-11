"""Pull hosted feedback into the office database and private uploads directory."""

import base64
import logging
import uuid
from datetime import datetime
from tempfile import TemporaryFile

import httpx
from starlette.datastructures import UploadFile

from app.core.config import Settings
from app.video_feedback import MAX_VIDEO_SIZE, save_feedback

logger = logging.getLogger(__name__)


def _video_chunks(client: httpx.Client, path: str, chunk_count: int | None):
    if chunk_count is not None:
        if not 1 <= chunk_count <= 100:
            raise ValueError("Invalid hosted chunk count")
        for part in range(chunk_count):
            with client.stream("GET", f"{path}/chunks/{part}") as response:
                response.raise_for_status()
                encoded = bytearray()
                for block in response.iter_bytes():
                    encoded.extend(block)
                    if len(encoded) > 1024 * 1024:
                        raise ValueError("Hosted video part is too large")
            yield base64.b64decode(encoded, validate=True)
        return
    with client.stream("GET", f"{path}/video") as response:
        yield from response.raise_for_status().iter_bytes()


def import_video_feedback(settings: Settings) -> int:
    if not settings.video_feedback_inbox_url and not settings.video_feedback_sync_token:
        return 0
    origin = httpx.URL(settings.video_feedback_inbox_url or "")
    token = settings.video_feedback_sync_token
    if (origin.scheme != "https" or not origin.host or origin.userinfo or origin.path not in {"/", ""}
            or origin.query or origin.fragment or not token or len(token.get_secret_value()) < 32):
        raise ValueError("Configure the HTTPS feedback inbox origin and its sync token.")
    imported = 0
    with httpx.Client(base_url=origin, timeout=httpx.Timeout(60, connect=10),
                      headers={"Authorization": f"Bearer {token.get_secret_value()}"}) as client:
        rows = client.get("/api/feedback-sync/pending").raise_for_status().json()
        for row in rows:
            try:
                submission_id = uuid.UUID(row["submission_id"])
                size = int(row["size"])
                if not 0 < size <= MAX_VIDEO_SIZE:
                    raise ValueError("Invalid hosted video size")
                path = f"/api/feedback-sync/{submission_id}"
                with TemporaryFile() as clip:
                    for chunk in _video_chunks(client, path, row.get("chunk_count")):
                        if clip.tell() + len(chunk) > size:
                            raise ValueError("Hosted video exceeds its declared size")
                        clip.write(chunk)
                    if clip.tell() != size:
                        raise ValueError("Hosted video is incomplete")
                    clip.seek(0)
                    save_feedback(
                        submission_id, row["name"], row["division"], row["job_card"], UploadFile(clip, size=size),
                        rating=row["rating"], comments=row["comments"], suggestions=row["suggestions"],
                        received_at=datetime.fromisoformat(row["received_at"]),
                    )
                client.post(f"{path}/ack").raise_for_status()
                imported += 1
            except Exception as exc:
                logger.warning("Video feedback import will retry (%s).", type(exc).__name__)
    return imported
