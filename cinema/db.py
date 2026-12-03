import os
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo
from psycopg.rows import dict_row

DB_DIR = Path(__file__).resolve().parents[1] / "db"


def conninfo(**overrides):
    options = {
        "host": os.getenv("DB_HOST", "localhost"),
        "port": os.getenv("DB_PORT", "5432"),
        "dbname": os.getenv("DB_NAME", "online_cinema"),
        "user": os.getenv("DB_USER", "cinema_api"),
        "password": os.getenv("DB_PASSWORD", ""),
        "connect_timeout": 5,
        "options": "-c timezone=UTC",
    }
    options.update(overrides)
    return make_conninfo(**options)


def connect(**overrides):
    return psycopg.connect(conninfo(**overrides), row_factory=dict_row)


@lru_cache
def query(name):
    return sql.SQL((DB_DIR / "queries" / f"{name}.sql").read_text(encoding="utf-8"))


@contextmanager
def disposable_database():
    """Create a project-owned sandbox for tests and remove it after closing clients."""
    name = f"cinema_test_{uuid4().hex}"
    with psycopg.connect(conninfo(), autocommit=True) as owner:
        owner.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        try:
            yield name
        finally:
            owner.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))
