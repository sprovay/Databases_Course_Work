import os
from contextlib import asynccontextmanager

import psycopg
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool, PoolTimeout

from . import accounts, catalog, reports, viewing
from .db import conninfo
from .http import DB, database_error


def create_app(database_url=None, jwt_secret=None):
    @asynccontextmanager
    async def lifespan(app):
        secret = jwt_secret if jwt_secret is not None else os.environ["JWT_SECRET"]
        if len(secret.encode("utf-8")) < 32:
            raise ValueError("JWT_SECRET должен содержать не менее 32 байт")
        app.state.jwt_secret = secret
        with ConnectionPool(
            database_url or conninfo(), min_size=1, max_size=8, timeout=5, open=False,
            kwargs={"row_factory": dict_row, "autocommit": True},
        ) as pool:
            pool.wait(timeout=10)
            app.state.pool = pool
            yield

    app = FastAPI(
        title="Онлайн-кинотеатр",
        version="1.0.0",
        description=(
            "Учебный API PostgreSQL. Создайте пользователя, войдите через /auth/login и укажите "
            "access_token в Authorize. Подписка использует учебное подтверждение оплаты. "
            "Денежные значения передаются в рублях строками с двумя знаками после точки."
        ),
        lifespan=lifespan,
    )
    for router in (accounts.router, catalog.router, viewing.router, reports.router):
        app.include_router(router)
    app.add_exception_handler(psycopg.Error, database_error)
    app.add_exception_handler(PoolTimeout, database_error)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_request: Request, exc: RequestValidationError):
        return JSONResponse({"detail": [
            {"loc": issue["loc"], "msg": issue["msg"], "type": issue["type"]}
            for issue in exc.errors()
        ]}, status_code=422)

    @app.get("/health", tags=["Сервис"], summary="Проверить соединение с PostgreSQL")
    def health(db: DB):
        db.execute("SELECT refreshed_at FROM cinema.report_refresh").fetchone()
        return {"status": "ok"}

    return app


app = create_app()
