"""Durable queue for the hosted feedback form and its authenticated office importer."""

import secrets
import sqlite3
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from fastapi.responses import StreamingResponse
from starlette.datastructures import UploadFile

CHUNK_SIZE = 1024 * 1024
MAX_PENDING_BYTES = 1024 * 1024 * 1024
PRIVATE_HEADERS = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}


class FeedbackQueue:
    def __init__(self, path: Path, token: str):
        if not path.is_absolute() or not path.parent.is_dir() or len(token) < 32:
            raise ValueError("Hosted feedback requires an absolute queue path on a mounted disk and a strong sync token.")
        self.path = path
        self.token = f"Bearer {token}".encode()
        with closing(self.connect()) as db, db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("""
                CREATE TABLE IF NOT EXISTS submissions (
                    id INTEGER PRIMARY KEY, submission_id TEXT NOT NULL UNIQUE,
                    received_at TEXT NOT NULL, name TEXT, division TEXT, job_card TEXT,
                    rating INTEGER, comments TEXT, suggestions TEXT, size INTEGER NOT NULL,
                    video BLOB
                )
            """)

    def connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA synchronous=FULL")
        db.execute("PRAGMA secure_delete=ON")
        return db

    def save(self, submission_id: uuid.UUID, name: str, division: str, job_card: str, video: UploadFile,
             *, rating: int | None, comments: str, suggestions: str) -> None:
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM submissions WHERE submission_id=?", (str(submission_id),)).fetchone():
                return
            pending_size = db.execute("SELECT COALESCE(SUM(size), 0) FROM submissions WHERE video IS NOT NULL").fetchone()[0]
            if pending_size + video.size > MAX_PENDING_BYTES:
                raise HTTPException(503, "Feedback storage is temporarily full. Please try again later.")
            cursor = db.execute("""
                INSERT INTO submissions (submission_id, received_at, name, division, job_card,
                                         rating, comments, suggestions, size, video)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, zeroblob(?))
            """, (str(submission_id), datetime.now(timezone.utc).isoformat(), name, division, job_card,
                  rating, comments, suggestions, video.size, video.size))
            with db.blobopen("submissions", "video", cursor.lastrowid) as blob:
                while chunk := video.file.read(CHUNK_SIZE):
                    blob.write(chunk)
                if blob.tell() != video.size:
                    raise OSError("Incomplete video")

    def router(self) -> APIRouter:
        def authorize(authorization: str = Header(default="")) -> None:
            if not secrets.compare_digest(authorization.encode(), self.token):
                raise HTTPException(401, "Unauthorized", headers=PRIVATE_HEADERS)

        router = APIRouter(prefix="/api/feedback-sync", dependencies=[Depends(authorize)])

        @router.get("/pending")
        def pending(response: Response, after: str = "") -> list[dict]:
            response.headers.update(PRIVATE_HEADERS)
            with closing(self.connect()) as db:
                rows = db.execute("""
                    SELECT submission_id, received_at, name, division, job_card, rating, comments, suggestions, size
                    FROM submissions WHERE video IS NOT NULL AND submission_id > ? ORDER BY submission_id LIMIT 8
                """, (after,)).fetchall()
            return [dict(row) for row in rows]

        @router.get("/{submission_id}/video")
        def download(submission_id: uuid.UUID) -> StreamingResponse:
            def chunks():
                with closing(self.connect()) as db:
                    row = db.execute("SELECT id FROM submissions WHERE submission_id=? AND video IS NOT NULL",
                                     (str(submission_id),)).fetchone()
                    if row:
                        with db.blobopen("submissions", "video", row["id"], readonly=True) as blob:
                            while chunk := blob.read(CHUNK_SIZE):
                                yield chunk

            return StreamingResponse(chunks(), media_type="application/octet-stream", headers=PRIVATE_HEADERS)

        @router.post("/{submission_id}/ack", status_code=204)
        def acknowledge(submission_id: uuid.UUID) -> Response:
            with closing(self.connect()) as db, db:
                db.execute("""
                    UPDATE submissions SET name=NULL, division=NULL, job_card=NULL, rating=NULL,
                        comments=NULL, suggestions=NULL, video=NULL WHERE submission_id=?
                """, (str(submission_id),))
            return Response(status_code=204, headers=PRIVATE_HEADERS)

        return router
