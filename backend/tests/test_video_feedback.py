import asyncio
import uuid

import httpx
from sqlalchemy import select

from app import video_feedback
from app.models import Attachment, Feedback


def test_video_feedback_upload_is_private_and_idempotent(db_session, tmp_path, monkeypatch):
    monkeypatch.setattr(video_feedback, "UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(video_feedback, "request_counts", video_feedback.Counter())
    submission_id = uuid.uuid4()
    rated_submission_id = uuid.uuid4()
    fields = {
        "submission_id": str(submission_id),
        "name": "Video feedback test",
        "division": "Interior",
        "job_card": "JC-1",
    }
    # ISO media signature is enough to test upload handling, independent of playback.
    clip = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 32

    async def check():
        transport = httpx.ASGITransport(app=video_feedback.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            page = await client.get("/")
            assert page.status_code == 200
            assert "Rating (optional)" in page.text
            assert "Service &amp; Product Quality (optional)" in page.text
            assert "Suggestions / Complaints (optional)" in page.text
            for path in ("/docs", "/api/feedback", "/api/files", "/uploads/feedback"):
                assert (await client.get(path)).status_code == 404
            endpoint = "/api/public/video-feedback"
            invalid = await client.post(endpoint, data=fields, files={"video": ("bad.mp4", b"invalid")})
            assert invalid.status_code == 415
            with monkeypatch.context() as patch:
                patch.setattr(video_feedback, "MAX_REQUEST_SIZE", 512)
                oversized = await client.post(endpoint, data=fields, files={"video": ("big.mp4", b"x" * 1024)})
            assert oversized.status_code == 413
            for _ in range(2):
                response = await client.post(endpoint, data=fields, files={"video": ("test.mp4", clip)})
                assert response.status_code == 201
            optional_fields = {
                **fields, "submission_id": str(rated_submission_id), "rating": "5",
                "comments": "Good finish", "suggestions": "Share a delivery update",
            }
            for invalid_fields in ({"rating": "6"}, {"suggestions": "x" * 1001}):
                response = await client.post(
                    endpoint, data={**optional_fields, **invalid_fields}, files={"video": ("test.mp4", clip)},
                )
                assert response.status_code == 422
            response = await client.post(endpoint, data=optional_fields, files={"video": ("test.mp4", clip)})
            assert response.status_code == 201

    asyncio.run(check())
    feedback = db_session.scalars(select(Feedback).where(Feedback.video_submission_id == submission_id)).one()
    attachment = db_session.scalars(select(Attachment).where(Attachment.entity_id == str(feedback.id))).one()
    assert feedback.status == "Received" and feedback.rating is None
    assert feedback.comments is None and feedback.suggestions is None
    rated_feedback = db_session.scalars(select(Feedback).where(Feedback.video_submission_id == rated_submission_id)).one()
    assert (rated_feedback.rating, rated_feedback.comments, rated_feedback.suggestions) == (
        5, "Good finish", "Share a delivery update",
    )
    assert feedback.submitted_job_card == "JC-1"
    assert attachment.mime_type == "video/mp4"
    assert (tmp_path / "feedback" / f"{feedback.id}.mp4").read_bytes() == clip
