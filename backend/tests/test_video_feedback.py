import asyncio
import base64
import uuid

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import video_feedback
from app.core.config import Settings
from app.models import Attachment, Feedback
from app.sync import video_feedback as importer
from app.video_feedback_queue import FeedbackQueue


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


@pytest.mark.parametrize("chunked", [False, True])
def test_hosted_feedback_import_retries_without_duplicates(db_session, tmp_path, monkeypatch, chunked):
    queue_path = tmp_path / "feedback.sqlite3"
    token = "a" * 48
    queue = FeedbackQueue(queue_path, token)
    monkeypatch.setattr(video_feedback, "feedback_queue", queue)
    monkeypatch.setattr(video_feedback, "UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(video_feedback, "request_counts", video_feedback.Counter())
    submission_id = uuid.uuid4()
    clip = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 32
    fields = {"submission_id": str(submission_id), "name": "Hosted feedback test", "division": "Signage",
              "rating": "5", "comments": "Good finish", "suggestions": "More updates"}
    intake = TestClient(video_feedback.app)
    endpoint = "/api/public/video-feedback"
    assert intake.post(endpoint, data=fields, files={"video": ("test.mp4", clip)}).status_code == 201
    assert db_session.scalar(select(Feedback).where(Feedback.video_submission_id == submission_id)) is None

    restarted_host = FastAPI()
    restarted_host.include_router(FeedbackQueue(queue_path, token).router())
    host = TestClient(restarted_host)
    pending = "/api/feedback-sync/pending"
    headers = {"Authorization": f"Bearer {token}"}
    assert host.get(pending).status_code == 401
    assert host.get(f"/api/feedback-sync/{submission_id}/video").status_code == 401
    assert host.post(f"/api/feedback-sync/{submission_id}/ack").status_code == 401
    queued = host.get(pending, headers=headers).json()
    assert [row["submission_id"] for row in queued] == [str(submission_id)]

    real_client = httpx.Client
    fail_ack = True

    def route(request):
        path = request.url.path
        if fail_ack and path.endswith("/ack"):
            return httpx.Response(503)
        if chunked and "/chunks/" in path:
            video_path, _, part = path.rpartition("/chunks/")
            result = host.get(f"{video_path}/video", headers=request.headers)
            segment = (result.content[:16], result.content[16:])[int(part)]
            return httpx.Response(result.status_code, content=base64.b64encode(segment))
        result = host.request(request.method, path, headers=request.headers)
        if chunked and path == pending:
            return httpx.Response(result.status_code, json=[{**row, "chunk_count": 2} for row in result.json()])
        return httpx.Response(result.status_code, content=result.content)

    monkeypatch.setattr(importer.httpx, "Client", lambda **kwargs: real_client(transport=httpx.MockTransport(route), **kwargs))
    settings = Settings(video_feedback_inbox_url="https://feedback.example.test/", video_feedback_sync_token=token)
    assert importer.import_video_feedback(settings) == 0
    assert len(host.get(pending, headers=headers).json()) == 1
    fail_ack = False
    assert importer.import_video_feedback(settings) == 1
    assert host.get(pending, headers=headers).json() == []
    assert intake.post(endpoint, data=fields, files={"video": ("test.mp4", clip)}).status_code == 201
    assert host.get(pending, headers=headers).json() == []
    feedback = db_session.scalars(select(Feedback).where(Feedback.video_submission_id == submission_id)).one()
    attachment = db_session.scalars(select(Attachment).where(Attachment.entity_id == str(feedback.id))).one()
    assert (feedback.rating, feedback.comments, feedback.suggestions) == (5, "Good finish", "More updates")
    assert (tmp_path / "feedback" / f"{feedback.id}.mp4").read_bytes() == clip
    assert attachment.file_size == len(clip)
