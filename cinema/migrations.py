import hashlib
import os

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

from .db import DB_DIR, conninfo


_PRE_COMMENT_CHECKSUMS = {
    # 001_initial.sql
    "cd0852ecca1c4c551a344910a0619f688229ae26f33ccb8745db0d16ca3537a3":
        "4d7289253247f37eefcff503d2f96d17d6f6741db556943c56e52bcf20247e35",
    # 002_price_history.sql
    "a9f74a92ab382d7a69a995fce4e25edfdf968a8f24c1953e42c1c697360e2c8f":
        "2a14547c69a7ff20eb2573cd678df135e82fe5e4c9baeaa25aee5a5869ff97fa",
    # 003_business.sql
    "199a4324b74577f28783289e44b445df527f7fb82ba80f42d685e4cb6cd7b648":
        "a2af3e1c6773dd1320a4c66c0a54a61b7601369ea1e9789b71be0541b9f8397b",
    # 004_reports.sql
    "9289783d773e2529e9491adaa312c80622a9ed04f414480db475721b3a6dc461":
        "25e882fb193db42f1519ca73d9ad83e73d8c891adba1d1b1dea7c080648b14fd",
    "ed4735c3978f231236fa0d2876194476065604b11af528eff45ab28190f248d0":
        "25e882fb193db42f1519ca73d9ad83e73d8c891adba1d1b1dea7c080648b14fd",
    # 005_indexes.sql
    "412ad0ab4221bacf28758fd6d01e57b0a8eb3cc921ca8af0ce3d62df5aa97265":
        "e4f5b6338763ccf44427c871152c4945069723544c80c412188d3a652ba73cc6",
}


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
                recorded_digest = applied[path.name]
                original_digest = _PRE_COMMENT_CHECKSUMS.get(digest, digest)
                if _PRE_COMMENT_CHECKSUMS.get(recorded_digest, recorded_digest) != original_digest:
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
