from typing import Annotated
from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.api.deps import require_roles
from app.models.auth import User
from app.sync.mapper import SOURCE_QUOTATIONS, SOURCE_SCHEDULER
from app.sync.source_readers import source_enabled, source_engine
from sqlalchemy.orm import Session

from app.api.deps import get_db

router = APIRouter()


@router.get("/health/integrations")
def integration_health(
    _: Annotated[User, Depends(require_roles(["Administrator", "Super Admin", "Management"]))],
) -> JSONResponse:
    checks = {}
    for system, table in [(SOURCE_SCHEDULER, "tasks"), (SOURCE_QUOTATIONS, "quotations")]:
        if not source_enabled(system):
            checks[system] = "disabled"
            continue
        try:
            with source_engine(system).connect() as conn:
                conn.execute(text(f"SELECT id FROM public.{table} LIMIT 1"))
            checks[system] = "ok"
        except SQLAlchemyError:
            checks[system] = "unavailable"
    return JSONResponse(status_code=503 if "unavailable" in checks.values() else 200, content=checks)


@router.get("/health")
def health_check(db: Annotated[Session, Depends(get_db)]) -> JSONResponse:
    try:
        db.execute(text("SELECT id FROM users LIMIT 1"))
    except Exception:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"status": "error", "database": "unavailable"},
        )
    return JSONResponse(
        status_code=status.HTTP_200_OK,
        content={"status": "ok", "database": "ok"},
    )
