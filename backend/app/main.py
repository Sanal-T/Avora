import asyncio
import contextlib
import importlib
import json
import logging
import urllib.request
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse

from app.api.router import api_router
from app.core.config import get_settings
from app.db.session import SessionLocal
from app.services import notification_service
from app.sync.config import get_sync_config
from app.sync.worker import SyncWorker
from app.sync.google_feedback import import_google_feedback
from app.sync.video_feedback import import_video_feedback

# Configure structured system logging with ISO timestamps
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%dT%H:%M:%S%z",
)
logger = logging.getLogger("avora.api")

settings = get_settings()

# Initialize optional Sentry SDK error tracking if configured
sentry_dsn = getattr(settings, "sentry_dsn", None)
if sentry_dsn:
    try:
        sentry_sdk = importlib.import_module("sentry_sdk")
        sentry_sdk.init(
            dsn=sentry_dsn,
            traces_sample_rate=0.2,
            environment=settings.app_env,
        )
        logger.info("Sentry error tracking initialized for environment: %s", settings.app_env)
    except ImportError:
        logger.warning("sentry_dsn provided but sentry_sdk package is not installed.")

async def _reminder_scheduler_loop() -> None:
    while True:
        try:
            db = SessionLocal()
            try:
                notification_service.run_reminder_checks(db)
            finally:
                db.close()
        except Exception as exc:
            logger.warning("Background reminder check failed: %s", exc)
        await asyncio.sleep(3600)


async def _google_feedback_loop() -> None:
    while True:
        try:
            imported, failed = await asyncio.to_thread(import_google_feedback, settings)
            if imported or failed:
                logger.info("Google feedback: %s imported, %s to retry", imported, failed)
        except Exception as exc:
            logger.warning("Google feedback sync failed (%s). Check Google authorization and AVORA database access.", type(exc).__name__)
        await asyncio.sleep(300)


async def _video_feedback_loop() -> None:
    while True:
        try:
            imported = await asyncio.to_thread(import_video_feedback, settings)
            if imported:
                logger.info("Imported %s hosted video feedback submissions", imported)
        except Exception as exc:
            logger.warning("Hosted video feedback sync will retry (%s).", type(exc).__name__)
        await asyncio.sleep(60)


async def _sync_loop() -> None:
    worker = SyncWorker()
    while True:
        delay = worker.config.sync_poll_interval_seconds
        try:
            results = await asyncio.to_thread(worker.poll_all_once)
            if any(result["processed"] and result["pending"] > 0 for result in results.values()):
                delay = 0
        except Exception as exc:
            logger.warning("External sync will retry (%s)", type(exc).__name__)
        await asyncio.sleep(delay)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    tasks = []
    if settings.app_env.lower() != "test":
        if get_sync_config().sync_embedded and settings.database_url.startswith("postgres"):
            tasks.append(asyncio.create_task(_sync_loop()))
        if settings.enable_background_reminders:
            tasks.append(asyncio.create_task(_reminder_scheduler_loop()))
        if settings.google_feedback_credentials_file:
            tasks.append(asyncio.create_task(_google_feedback_loop()))
        if settings.video_feedback_inbox_url or settings.video_feedback_sync_token:
            tasks.append(asyncio.create_task(_video_feedback_loop()))
    try:
        yield
    finally:
        for task in tasks:
            task.cancel()
        for task in tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await task


app = FastAPI(title=settings.app_name, version="0.1.0", lifespan=lifespan)
app.add_middleware(GZipMiddleware, minimum_size=500)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)


def _dispatch_error_webhook(method: str, path: str, exc: Exception) -> None:
    """Dispatches an asynchronous alert to Discord / Slack / Teams if configured."""
    webhook_url = getattr(settings, "error_webhook_url", None)
    if not webhook_url:
        return
    try:
        payload = {
            "text": (
                f"🚨 **[Avora ERP Error Alert - {settings.app_env.upper()}]**\n"
                f"**Endpoint:** `{method} {path}`\n"
                f"**Error:** `{type(exc).__name__}`\n"
                f"**Timestamp:** `{datetime.now(timezone.utc).isoformat()}`\n"
            )
        }
        req = urllib.request.Request(
            webhook_url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "User-Agent": "Avora-ERP-Monitor/1.0"},
            method="POST",
        )
        urllib.request.urlopen(req, timeout=3)
    except Exception as notify_err:
        logger.warning("Failed to dispatch error webhook notification: %s", notify_err)


@app.exception_handler(Exception)
async def global_unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    # SQL errors can include credentials and bound parameters. Use the route template only.
    route = getattr(request.scope.get("route"), "path", "unknown")
    logger.error("Unhandled API exception on %s %s: %s", request.method, route, type(exc).__name__)
    _dispatch_error_webhook(request.method, route, exc)

    # Never leak internal database schema, SQL errors, or stack traces to client
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={"detail": "An unexpected server error occurred. Please contact the administrator."},
    )


app.include_router(api_router, prefix="/api")
