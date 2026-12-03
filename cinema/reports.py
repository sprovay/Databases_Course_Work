from datetime import date
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import AwareDatetime

from .db import query
from .http import DB, Admin, Paging, format_money, page_of
from .schemas import (
    AuditOut, EngagedViewer, GenreMonth, Items, MovieRank, MovieScore,
    MovieSummary, Paged, PositiveID, ReferenceID, RevenueMonth, Snapshot,
)

router = APIRouter(prefix="/admin", tags=["Отчёты и аудит"])


def range_parameters(from_time, to_time, page):
    if from_time >= to_time:
        raise HTTPException(422, "Начало периода должно предшествовать концу")
    return {**page.model_dump(), "from_time": from_time, "to_time": to_time}


def month_parameters(start, end):
    months = (end.year - start.year) * 12 + end.month - start.month
    if start.day != 1 or end.day != 1 or not 1 <= months <= 36:
        raise HTTPException(422, "Укажите первые числа месяцев и период от 1 до 36 месяцев")
    return {"start": start, "end": end}


@router.get("/reports/unwatched", response_model=Paged[MovieSummary], summary="Найти фильмы без просмотров за период")
def unwatched(db: DB, _admin: Admin, page: Paging, from_time: AwareDatetime, to_time: AwareDatetime):
    return page_of(db.execute(query("03_unwatched"), range_parameters(from_time, to_time, page)).fetchall(), page)


@router.get("/reports/engaged-viewers", response_model=Paged[EngagedViewer], summary="Найти зрителей, завершивших просмотр за период")
def engaged_viewers(db: DB, _admin: Admin, page: Paging, from_time: AwareDatetime, to_time: AwareDatetime):
    return page_of(
        db.execute(query("04_engaged_viewers"), range_parameters(from_time, to_time, page)).fetchall(), page
    )


@router.get("/reports/review-scores", response_model=Paged[MovieScore], summary="Найти фильмы с достаточным числом высоких оценок")
def review_scores(db: DB, _admin: Admin, page: Paging, min_count: int = Query(2, ge=1, le=10000),
                  min_rating: Decimal = Query(Decimal("8"), ge=1, le=10)):
    rows = db.execute(query("05_review_scores"), {
        **page.model_dump(), "min_count": min_count, "min_rating": min_rating,
    }).fetchall()
    return page_of(rows, page)


@router.get("/reports/genre-ranking", response_model=Paged[MovieRank], summary="Получить рейтинг фильмов внутри жанров")
def genre_ranking(db: DB, _admin: Admin, page: Paging, genre_id: ReferenceID | None = None,
                  top: int = Query(10, ge=1, le=100)):
    return page_of(db.execute(query("06_genre_ranking"), {
        **page.model_dump(), "genre_id": genre_id, "top": top,
    }).fetchall(), page)


@router.get("/reports/genre-monthly", response_model=Items[GenreMonth], summary="Рассчитать помесячную статистику жанров по исходным просмотрам")
def genre_monthly(db: DB, _admin: Admin, start: date, end: date):
    return {"items": db.execute(query("07_genre_monthly"), month_parameters(start, end)).fetchall()}


@router.get("/reports/subscription-revenue", response_model=Items[RevenueMonth], summary="Рассчитать выручку и продления по месяцам и тарифам")
def subscription_revenue(db: DB, _admin: Admin, start: date, end: date):
    rows = db.execute(query("08_subscription_revenue"), month_parameters(start, end)).fetchall()
    return {"items": [format_money(row, "revenue", "previous_revenue", "revenue_change") for row in rows]}


@router.get("/reports/genre-snapshot", response_model=Snapshot, summary="Прочитать витрину и время её обновления")
def genre_snapshot(db: DB, _admin: Admin, start: date, end: date):
    return db.execute(query("09_genre_snapshot"), month_parameters(start, end)).fetchone()


@router.get("/audit", response_model=Paged[AuditOut], summary="Прочитать журнал изменений подписок и цен")
def audit(db: DB, _admin: Admin, page: Paging,
          entity: Literal["subscriptions", "plan_price_versions"] | None = None,
          entity_id: PositiveID | None = None):
    rows = db.execute("""
        SELECT * FROM cinema.audit_log
        WHERE (%s::text IS NULL OR entity = %s) AND (%s::bigint IS NULL OR entity_id = %s)
        ORDER BY audit_id DESC LIMIT %s OFFSET %s
    """, (entity, entity, entity_id, entity_id, page.limit, page.offset)).fetchall()
    return page_of(rows, page)
