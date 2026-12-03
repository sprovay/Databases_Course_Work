from datetime import datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Response
from psycopg import sql
from pydantic import AwareDatetime

from .db import query
from .http import DB, Admin, Paging, find, format_money, page_of
from .schemas import (
    CatalogItem, Genre, GenreOut, Movie, MovieDetail, Paged, Plan,
    PlanCreate, PlanOut, PositiveID, PriceChange, PriceOut, ReferenceID,
)

router = APIRouter(tags=["Каталог и тарифы"])

CATALOG_SORTS = {
    "newest": "m.release_year DESC, m.movie_id DESC",
    "oldest": "m.release_year, m.movie_id",
    "title": "m.title, m.movie_id",
}
PLAN_FIELDS = """
    sp.*, p.amount, p.valid_from AS price_valid_from,
    p.valid_to AS price_valid_to
"""
PLAN_PRICE_JOIN = """
    LEFT JOIN cinema.plan_price_versions AS p ON p.plan_id = sp.plan_id
      AND tstzrange(p.valid_from, p.valid_to, '[)') @> coalesce(%s::timestamptz, statement_timestamp())
"""


def catalog_rows(db, page, genre_id, year_from, year_to, sort, include_archived=False):
    if year_from is not None and year_to is not None and year_from > year_to:
        raise HTTPException(422, "Начальный год должен быть не позже конечного")
    rows = db.execute(query("01_catalog").format(sort=sql.SQL(CATALOG_SORTS[sort])), {
        **page.model_dump(), "genre_id": genre_id, "year_from": year_from,
        "year_to": year_to, "include_archived": include_archived,
    }).fetchall()
    return page_of(rows, page)


def movie_detail(db, movie_id, include_archived=False):
    return find(db.execute("""
        SELECT m.*, coalesce(array_agg(mg.genre_id ORDER BY mg.genre_id)
                            FILTER (WHERE mg.genre_id IS NOT NULL), ARRAY[]::int[]) AS genre_ids
        FROM cinema.movies AS m LEFT JOIN cinema.movie_genres AS mg USING (movie_id)
        WHERE m.movie_id = %s AND (m.is_active OR %s)
        GROUP BY m.movie_id
    """, (movie_id, include_archived)).fetchone(), "Фильм не найден")


def replace_genres(db, movie_id, genres):
    db.execute("DELETE FROM cinema.movie_genres WHERE movie_id = %s", (movie_id,))
    if genres:
        db.execute("""
            INSERT INTO cinema.movie_genres (movie_id, genre_id)
            SELECT %s, id FROM unnest(%s::int[]) AS id
        """, (movie_id, genres))


@router.get("/movies", response_model=Paged[CatalogItem], summary="Просмотреть каталог фильмов")
def movies(db: DB, page: Paging, genre_id: ReferenceID | None = None,
           year_from: int | None = Query(None, ge=1888, le=2100),
           year_to: int | None = Query(None, ge=1888, le=2100),
           sort: Literal["newest", "oldest", "title"] = "newest"):
    return catalog_rows(db, page, genre_id, year_from, year_to, sort)


@router.get("/admin/movies", response_model=Paged[CatalogItem], summary="Просмотреть каталог вместе с архивом")
def admin_movies(db: DB, _admin: Admin, page: Paging, genre_id: ReferenceID | None = None,
                 year_from: int | None = Query(None, ge=1888, le=2100),
                 year_to: int | None = Query(None, ge=1888, le=2100),
                 sort: Literal["newest", "oldest", "title"] = "newest"):
    return catalog_rows(db, page, genre_id, year_from, year_to, sort, True)


@router.get("/movies/{movie_id}", response_model=MovieDetail, summary="Посмотреть карточку фильма")
def movie(movie_id: PositiveID, db: DB):
    return movie_detail(db, movie_id)


@router.post("/movies", response_model=MovieDetail, status_code=201, summary="Добавить фильм и его жанры")
def create_movie(body: Movie, db: DB, _admin: Admin):
    movie_id = db.execute("""
        INSERT INTO cinema.movies (title, release_year, duration_minutes, age_rating, description, is_active)
        VALUES (%(title)s, %(release_year)s, %(duration_minutes)s, %(age_rating)s, %(description)s, %(is_active)s)
        RETURNING movie_id
    """, body.model_dump()).fetchone()["movie_id"]
    replace_genres(db, movie_id, body.genre_ids)
    return movie_detail(db, movie_id, True)


@router.put("/movies/{movie_id}", response_model=MovieDetail, summary="Изменить фильм и связи с жанрами")
def update_movie(movie_id: PositiveID, body: Movie, db: DB, _admin: Admin):
    find(db.execute("""
        UPDATE cinema.movies SET title = %(title)s, release_year = %(release_year)s,
             duration_minutes = %(duration_minutes)s, age_rating = %(age_rating)s,
             description = %(description)s, is_active = %(is_active)s WHERE movie_id = %(movie_id)s
        RETURNING movie_id
    """, {**body.model_dump(), "movie_id": movie_id}).fetchone(), "Фильм не найден")
    replace_genres(db, movie_id, body.genre_ids)
    return movie_detail(db, movie_id, True)


@router.delete("/movies/{movie_id}", status_code=204, summary="Удалить фильм без просмотров")
def delete_movie(movie_id: PositiveID, db: DB, _admin: Admin):
    find(db.execute("DELETE FROM cinema.movies WHERE movie_id = %s RETURNING movie_id",
                    (movie_id,)).fetchone(), "Фильм не найден")
    return Response(status_code=204)


@router.get("/genres", response_model=Paged[GenreOut], summary="Просмотреть жанры")
def genres(db: DB, page: Paging, prefix: str = Query("", max_length=80),
           sort: Literal["name", "newest"] = "name"):
    order = {"name": "name, genre_id", "newest": "genre_id DESC"}
    rows = db.execute(sql.SQL("""
        SELECT * FROM cinema.genres WHERE starts_with(lower(name), lower(%s))
        ORDER BY {} LIMIT %s OFFSET %s
    """).format(sql.SQL(order[sort])), (prefix, page.limit, page.offset)).fetchall()
    return page_of(rows, page)


@router.get("/genres/{genre_id}", response_model=GenreOut, summary="Посмотреть жанр")
def genre(genre_id: ReferenceID, db: DB):
    return find(db.execute("SELECT * FROM cinema.genres WHERE genre_id = %s", (genre_id,)).fetchone(),
                "Жанр не найден")


@router.post("/genres", response_model=GenreOut, status_code=201, summary="Добавить жанр")
def create_genre(body: Genre, db: DB, _admin: Admin):
    return db.execute("INSERT INTO cinema.genres (name) VALUES (%s) RETURNING *", (body.name,)).fetchone()


@router.put("/genres/{genre_id}", response_model=GenreOut, summary="Переименовать жанр")
def update_genre(genre_id: ReferenceID, body: Genre, db: DB, _admin: Admin):
    return find(db.execute("UPDATE cinema.genres SET name = %s WHERE genre_id = %s RETURNING *",
                           (body.name, genre_id)).fetchone(), "Жанр не найден")


@router.delete("/genres/{genre_id}", status_code=204, summary="Удалить жанр без связанных фильмов")
def delete_genre(genre_id: ReferenceID, db: DB, _admin: Admin):
    find(db.execute("DELETE FROM cinema.genres WHERE genre_id = %s RETURNING genre_id",
                    (genre_id,)).fetchone(), "Жанр не найден")
    return Response(status_code=204)


def plan_detail(db, plan_id, as_of: datetime | None, include_archived=False):
    row = find(db.execute(f"""
        SELECT {PLAN_FIELDS}
        FROM cinema.subscription_plans AS sp {PLAN_PRICE_JOIN}
        WHERE sp.plan_id = %s AND (sp.is_active OR %s)
    """, (as_of, plan_id, include_archived)).fetchone(), "Тариф не найден")
    return format_money(row, "amount")


@router.get("/plans", response_model=Paged[PlanOut], summary="Просмотреть доступные тарифы и цены")
def plans(db: DB, page: Paging, as_of: AwareDatetime | None = None,
          quality: Literal["HD", "FULLHD", "4K"] | None = None,
          sort: Literal["name", "price"] = "name"):
    order = {"name": "sp.name, sp.plan_id", "price": "p.amount NULLS LAST, sp.plan_id"}
    rows = db.execute(sql.SQL(f"""
        SELECT {PLAN_FIELDS}
        FROM cinema.subscription_plans AS sp {PLAN_PRICE_JOIN}
        WHERE sp.is_active AND (%s::text IS NULL OR sp.max_quality = %s)
        ORDER BY {{}} LIMIT %s OFFSET %s
    """).format(sql.SQL(order[sort])), (as_of, quality, quality, page.limit, page.offset)).fetchall()
    return page_of([format_money(row, "amount") for row in rows], page)


@router.get("/plans/{plan_id}", response_model=PlanOut, summary="Получить цену тарифа на указанный момент")
def plan(plan_id: ReferenceID, db: DB, as_of: AwareDatetime | None = None):
    return plan_detail(db, plan_id, as_of)


@router.post("/plans", response_model=PlanOut, status_code=201, summary="Создать тариф с первой версией цены")
def create_plan(body: PlanCreate, db: DB, _admin: Admin):
    plan_id = db.execute("""
        SELECT plan_id FROM cinema.create_plan(%s, %s::smallint, %s, %s)
    """, (body.name, body.duration_days, body.max_quality, body.amount)).fetchone()["plan_id"]
    if not body.is_active:
        db.execute("UPDATE cinema.subscription_plans SET is_active = false WHERE plan_id = %s", (plan_id,))
    return plan_detail(db, plan_id, None, True)


@router.put("/plans/{plan_id}", response_model=PlanOut, summary="Изменить название, срок, качество или доступность тарифа")
def update_plan(plan_id: ReferenceID, body: Plan, db: DB, _admin: Admin):
    find(db.execute("""
        UPDATE cinema.subscription_plans SET name = %s, duration_days = %s, max_quality = %s, is_active = %s
        WHERE plan_id = %s RETURNING plan_id
    """, (body.name, body.duration_days, body.max_quality, body.is_active, plan_id)).fetchone(),
        "Тариф не найден")
    return plan_detail(db, plan_id, None, True)


@router.post("/plans/{plan_id}/prices", response_model=PriceOut, status_code=201, summary="Запланировать новую цену тарифа")
def change_price(plan_id: ReferenceID, body: PriceChange, db: DB, _admin: Admin):
    return format_money(db.execute("""
        SELECT * FROM cinema.change_plan_price(%s, %s, %s)
    """, (plan_id, body.amount, body.effective_at)).fetchone(), "amount")


@router.get("/admin/plans/{plan_id}/prices", response_model=Paged[PriceOut], summary="Посмотреть историю изменения цены")
def price_history(plan_id: ReferenceID, db: DB, _admin: Admin, page: Paging):
    find(db.execute("SELECT plan_id FROM cinema.subscription_plans WHERE plan_id = %s",
                    (plan_id,)).fetchone(), "Тариф не найден")
    rows = db.execute("""
        SELECT * FROM cinema.plan_price_versions WHERE plan_id = %s
        ORDER BY valid_from DESC, price_version_id DESC LIMIT %s OFFSET %s
    """, (plan_id, page.limit, page.offset)).fetchall()
    return page_of([format_money(row, "amount") for row in rows], page)


@router.delete("/plans/{plan_id}", status_code=204, summary="Удалить тариф без подписок")
def delete_plan(plan_id: ReferenceID, db: DB, _admin: Admin):
    find(db.execute("DELETE FROM cinema.subscription_plans WHERE plan_id = %s RETURNING plan_id",
                    (plan_id,)).fetchone(), "Тариф не найден")
    return Response(status_code=204)
