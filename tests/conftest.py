import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import os

import psycopg
import pytest

DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://cobol:cobol@localhost:5432/lineage")


@pytest.fixture
def pg():
    """Live connection, rolled back after each test so gates can't pollute."""
    with psycopg.connect(DATABASE_URL, autocommit=False) as conn:
        yield conn
        conn.rollback()
