import logging
from typing import Annotated

import jwt
import psycopg
from fastapi import Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from psycopg_pool import PoolTimeout
from pydantic import BaseModel, Field

from .security import read_token

logger = logging.getLogger(__name__)
bearer = HTTPBearer(auto_error=False)


def connection(request: Request):
    with request.app.state.pool.connection() as db, db.transaction():
        yield db


DB = Annotated[psycopg.Connection, Depends(connection)]


class Page(BaseModel):
    limit: int = Field(30, ge=1, le=100)
    offset: int = Field(0, ge=0, le=100_000)


def pagination(
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
):
    return Page(limit=limit, offset=offset)


Paging = Annotated[Page, Depends(pagination)]


def unauthorized():
    return HTTPException(401, "Войдите в систему с действующей учётной записью",
                         headers={"WWW-Authenticate": "Bearer"})


def current_actor(
    request: Request,
    db: DB,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
):
    if credentials is None:
        raise unauthorized()
    try:
        user_id = read_token(credentials.credentials, request.app.state.jwt_secret)
    except (jwt.InvalidTokenError, ValueError) as exc:
        raise unauthorized() from exc
    if not 0 < user_id <= 9223372036854775807:
        raise unauthorized()
    actor = db.execute("""
        SELECT user_id, username, account_role FROM cinema.users WHERE user_id = %s AND is_active
    """, (user_id,)).fetchone()
    if actor is None:
        raise unauthorized()
    return actor


Actor = Annotated[dict, Depends(current_actor)]


def admin_only(actor: Actor):
    if actor["account_role"] != "admin":
        raise HTTPException(403, "Требуются права администратора")
    return actor


Admin = Annotated[dict, Depends(admin_only)]


def find(row, message):
    if row is None:
        raise HTTPException(404, message)
    return row


def page_of(rows, page):
    return {"items": rows, "limit": page.limit, "offset": page.offset}


def format_money(row, *columns):
    for column in columns:
        if row[column] is not None:
            row[column] = f"{row[column]:.2f}"
    return row


def database_error(_request, err):
    if isinstance(err, (psycopg.OperationalError, PoolTimeout)) and not getattr(err, "sqlstate", None):
        logger.warning("PostgreSQL недоступен (%s)", type(err).__name__)
        return JSONResponse({"detail": "Сервис PostgreSQL временно недоступен"}, status_code=503)

    expected = {
        "P0002": (404, "Запись не найдена"),
        "P1001": (409, "Конфликт состояния"),
        "P1002": (403, "Операция недоступна"),
        "22023": (422, "Недопустимое значение"),
        "22001": (422, "Значение слишком длинное"),
        "22003": (422, "Число за пределами допустимого диапазона"),
        "23502": (422, "Обязательное поле отсутствует"),
        "23503": (409, "Связанная запись отсутствует или используется"),
        "23505": (409, "Запись с таким ключом уже существует"),
        "23514": (422, "Нарушено ограничение данных"),
        "23P01": (409, "Период пересекается с существующим"),
        "40001": (409, "Конфликт транзакций, повторите запрос"),
        "40P01": (409, "Конфликт транзакций, повторите запрос"),
    }
    if isinstance(err, psycopg.Error) and err.sqlstate in expected:
        status, detail = expected[err.sqlstate]
        if err.sqlstate in {"P0002", "P1001", "P1002", "22023"} and err.diag.message_primary:
            detail = err.diag.message_primary
        return JSONResponse({"detail": detail, "code": err.sqlstate}, status_code=status)

    logger.error("Ошибка PostgreSQL %s", getattr(err, "sqlstate", None))
    return JSONResponse({"detail": "Ошибка при работе с базой данных"}, status_code=500)
