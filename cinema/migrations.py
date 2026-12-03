import hashlib
import os

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

from .db import DB_DIR, conninfo


def migrate(dbname=None, target=None):
    options = {"dbname": dbname} if dbname else {}
    paths = sorted((DB_DIR / "migrations").glob("*.sql"))
    if target is not None and target not in {p.name.split("_", 1)[0] for p in paths}:
        raise ValueError(f"Неизвестная версия схемы: {target}")

    with psycopg.connect(conninfo(**options), row_factory=dict_row, autocommit=True) as db:
        db.execute("SELECT pg_advisory_lock(823911, 1)")
        with db.transaction():
            db.execute("CREATE SCHEMA IF NOT EXISTS cinema")
            db.execute("""
                CREATE TABLE IF NOT EXISTS cinema.schema_migrations (
                    name text PRIMARY KEY, checksum text NOT NULL,
                    applied_at timestamptz NOT NULL DEFAULT clock_timestamp()
                )
            """)
        applied = {
            row["name"]: row["checksum"]
            for row in db.execute("SELECT name, checksum FROM cinema.schema_migrations")
        }
        if set(applied) - {path.name for path in paths}:
            raise ValueError("В базе есть миграции, отсутствующие в репозитории")
        for path in paths:
            version = path.name.split("_", 1)[0]
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            if path.name in applied:
                if applied[path.name] != digest:
                    raise ValueError(f"Применённая миграция была изменена: {path.name}")
                if target is not None and version > target:
                    raise ValueError("Откат версии этим методом не поддерживается")
                continue
            if target is not None and version > target:
                break
            with db.transaction():
                db.execute(path.read_text(encoding="utf-8"))
                db.execute(
                    "INSERT INTO cinema.schema_migrations (name, checksum) VALUES (%s, %s)",
                    (path.name, digest),
                )
            print(f"Применена {path.name}")

        if target is None or target == paths[-1].name.split("_", 1)[0]:
            with db.transaction():
                for role, variable in (
                    ("cinema_api", "API_DB_PASSWORD"),
                    ("cinema_refresh", "REFRESH_DB_PASSWORD"),
                ):
                    password = os.environ[variable]
                    if not password:
                        raise ValueError(f"Задайте {variable}")
                    if not db.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)).fetchone():
                        db.execute(sql.SQL("CREATE ROLE {} LOGIN").format(sql.Identifier(role)))
                    db.execute(
                        sql.SQL("ALTER ROLE {} PASSWORD {}").format(sql.Identifier(role), sql.Literal(password))
                    )
                db.execute((DB_DIR / "permissions.sql").read_text(encoding="utf-8"))
