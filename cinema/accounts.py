from typing import Literal

from fastapi import APIRouter, HTTPException, Request, Response
from psycopg import sql

from .http import DB, Actor, Admin, Paging, find, page_of, unauthorized
from .schemas import AccountOut, AccountStatus, Login, Paged, PositiveID, ProfileUpdate, Register, Token
from .security import dummy_hash, hash_password, issue_token, verify_password

router = APIRouter(tags=["Учётные записи"])
public_fields = sql.SQL("user_id, username, email, account_role, is_active, registered_at")


@router.post("/auth/register", response_model=AccountOut, status_code=201, summary="Создать учётную запись зрителя")
def register(body: Register, db: DB):
    return db.execute(sql.SQL("""
        INSERT INTO cinema.users (username, email, password_hash)
        VALUES (%s, %s, %s) RETURNING {}
    """).format(public_fields), (body.username, body.email, hash_password(body.password))).fetchone()


@router.post("/auth/login", response_model=Token, summary="Получить токен доступа")
def login(body: Login, request: Request, db: DB):
    user = db.execute("""
        SELECT user_id, password_hash, is_active FROM cinema.users WHERE username = %s
    """, (body.username,)).fetchone()
    password_ok = verify_password(user["password_hash"] if user else dummy_hash, body.password)
    if user is None or not password_ok or not user["is_active"]:
        raise unauthorized()
    return Token(access_token=issue_token(user["user_id"], request.app.state.jwt_secret))


@router.get("/me", response_model=AccountOut, summary="Посмотреть свой профиль")
def profile(db: DB, actor: Actor):
    return find(db.execute(sql.SQL("SELECT {} FROM cinema.users WHERE user_id = %s").format(public_fields),
                           (actor["user_id"],)).fetchone(), "Профиль не найден")


@router.patch("/me", response_model=AccountOut, summary="Изменить адрес электронной почты")
def update_profile(body: ProfileUpdate, db: DB, actor: Actor):
    return find(db.execute(sql.SQL("""
        UPDATE cinema.users SET email = %s WHERE user_id = %s AND is_active RETURNING {}
    """).format(public_fields), (body.email, actor["user_id"])).fetchone(), "Профиль не найден")


@router.delete("/me", status_code=204, summary="Удалить профиль без истории")
def delete_profile(db: DB, actor: Actor):
    result = db.execute("""
        DELETE FROM cinema.users WHERE user_id = %s AND account_role = 'viewer' RETURNING user_id
    """, (actor["user_id"],)).fetchone()
    if result is None:
        raise HTTPException(403, "Учётная запись администратора управляется отдельно")
    return Response(status_code=204)


@router.get("/admin/users", response_model=Paged[AccountOut], summary="Показать учётные записи")
def users(db: DB, _admin: Admin, page: Paging, active: bool | None = None,
          username: str = "", sort: Literal["newest", "username"] = "newest"):
    order = {"newest": "registered_at DESC, user_id DESC", "username": "username, user_id"}
    rows = db.execute(sql.SQL("""
        SELECT {} FROM cinema.users
        WHERE (%s::boolean IS NULL OR is_active = %s) AND starts_with(username, %s)
        ORDER BY {} LIMIT %s OFFSET %s
    """).format(public_fields, sql.SQL(order[sort])),
        (active, active, username.lower(), page.limit, page.offset)).fetchall()
    return page_of(rows, page)


@router.patch("/admin/users/{user_id}/status", response_model=AccountOut, summary="Включить или отключить профиль зрителя")
def update_status(user_id: PositiveID, body: AccountStatus, db: DB, _admin: Admin):
    return find(db.execute(sql.SQL("""
        UPDATE cinema.users SET is_active = %s WHERE user_id = %s AND account_role = 'viewer' RETURNING {}
    """).format(public_fields), (body.is_active, user_id)).fetchone(), "Профиль зрителя не найден")
