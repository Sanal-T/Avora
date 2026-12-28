import os
import sys
import tempfile
from pathlib import Path
import pytest
from fastapi.testclient import TestClient

# Ensure backend root is in pythonpath
backend_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(backend_dir))

# A unique file avoids deleting another test process's database.
fd, filename = tempfile.mkstemp(prefix="avora-", suffix=".db")
os.close(fd)
tmp_db_file = Path(filename)
os.environ["APP_ENV"] = "test"
os.environ["ADMIN_EMAIL"] = "admin@avora.io"
os.environ["ADMIN_PASSWORD"] = "Admin@123456"
os.environ["ERROR_WEBHOOK_URL"] = ""
os.environ["SENTRY_DSN"] = ""
os.environ["DATABASE_URL"] = f"sqlite:///{tmp_db_file.as_posix()}"

from app.core.config import get_settings
get_settings.cache_clear()

from app.db.base import Base
from app.db.session import engine, SessionLocal
from app.db.init_db import init_db
from app.main import app


@pytest.fixture(scope="session", autouse=True)
def setup_test_db():
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    init_db(db)
    db.close()
    yield
    try:
        engine.dispose()
        if tmp_db_file.exists():
            tmp_db_file.unlink()
    except Exception:
        pass


@pytest.fixture
def db_session():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture
def client():
    return TestClient(app)
