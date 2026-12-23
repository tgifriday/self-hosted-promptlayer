import os
from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

os.environ.setdefault(
    "DATABASE_URL",
    "postgresql+psycopg://rescue:rescue@127.0.0.1:5432/promptlayer_rescue_test",
)
os.environ.setdefault("RESCUE_API_KEY", "plr_test_key")
os.environ.setdefault("AUTH_SECRET", "test-auth-secret")
os.environ["OPENAI_API_KEY"] = ""
os.environ["ANTHROPIC_API_KEY"] = ""
os.environ["GEMINI_API_KEY"] = ""

from app.config import get_settings
from app.db import Base, SessionLocal, engine, init_db
from app.main import app

get_settings.cache_clear()


@pytest.fixture(autouse=True)
def clean_db() -> Generator[None, None, None]:
    init_db()
    with engine.begin() as conn:
        for table in reversed(Base.metadata.sorted_tables):
            conn.execute(text(f'TRUNCATE TABLE "{table.name}" RESTART IDENTITY CASCADE'))
        conn.execute(
            text(
                "INSERT INTO workspaces (id, name, source_workspace_id) VALUES (1, 'default', NULL)"
            )
        )
    yield


@pytest.fixture
def client() -> Generator[TestClient, None, None]:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def api_headers() -> dict[str, str]:
    return {"X-API-KEY": "plr_test_key"}


@pytest.fixture
def db_session():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
