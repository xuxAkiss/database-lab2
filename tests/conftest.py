from __future__ import annotations

import os
import sys
import uuid
from pathlib import Path

import psycopg
import pytest
from dotenv import load_dotenv
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

load_dotenv(ROOT_DIR / ".env")

from backend.main import app  # noqa: E402


def get_database_url() -> str:
    return os.environ.get(
        "DATABASE_URL",
        "postgresql://douban:douban_pass@127.0.0.1:5433/newdouban",
    )


@pytest.fixture(scope="session")
def database_url() -> str:
    return get_database_url()


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as tc:
        yield tc


@pytest.fixture()
def pg_conn(database_url: str):
    with psycopg.connect(database_url, row_factory=dict_row) as conn:
        yield conn


@pytest.fixture(autouse=True)
def cleanup_test_records(database_url: str):
    yield
    with psycopg.connect(database_url) as conn:
        with conn.transaction():
            conn.execute("DELETE FROM users WHERE username LIKE 'utest_%'")
            conn.execute("DELETE FROM works WHERE douban_id LIKE 'test_%'")


def unique_username(prefix: str = "utest_") -> str:
    return f"{prefix}{uuid.uuid4().hex[:10]}"
