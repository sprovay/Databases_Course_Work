from typing import Literal

from fastapi import APIRouter, HTTPException, Response
from psycopg import sql
from pydantic import AwareDatetime

from .db import query
from .http import DB, Actor, Paging, find, format_money, page_of
from .schemas import (
    Paged, PositiveID, Progress, Purchase, PurchaseOut, Review,
    ReviewOut, SubscriptionOut, WatchDetails, WatchOut, WatchStart,
)

router = APIRouter(tags=["Подписки и просмотры"])

WATCH_SORTS = {"newest": "watched_at DESC, watch_id DESC", "oldest": "watched_at, watch_id"}


@router.post("/subscriptions", response_model=PurchaseOut, summary="Купить или продлить подписку с подтверждением оплаты")
def buy(body: Purchase, db: DB, actor: Actor):
    row = db.execute("""
        SELECT * FROM cinema.purchase_subscription(%s, %s, %s, %s)
    """, (actor["user_id"], body.plan_id, body.request_key, body.renew)).fetchone()
    return format_money(row, "amount")


@router.get("/subscriptions", response_model=Paged[SubscriptionOut], summary="Просмотреть свои подписки и оплаты")
def subscriptions(db: DB, actor: Actor, page: Paging,
                  state: Literal["cancelled", "expired", "scheduled", "active"] | None = None,
                  sort: Literal["newest", "oldest"] = "newest"):
    order = {"newest": "start_date DESC, subscription_id DESC", "oldest": "start_date, subscription_id"}
    rows = db.execute(sql.SQL("""
        WITH snapshot AS (
            SELECT (statement_timestamp() AT TIME ZONE 'Europe/Moscow')::date AS today
        ), owned AS (
            SELECT s.subscription_id, s.plan_id, sp.name AS plan, s.start_date, s.end_date,
                s.renewed_from, p.payment_id, p.amount, p.paid_at,
                CASE WHEN s.cancelled_at IS NOT NULL THEN 'cancelled'
                     WHEN s.end_date <= today THEN 'expired'
                     WHEN s.start_date > today THEN 'scheduled'
                     ELSE 'active'
                END AS state
            FROM cinema.subscriptions AS s
            JOIN cinema.subscription_plans AS sp USING (plan_id)
            JOIN cinema.payments AS p USING (subscription_id)
            CROSS JOIN snapshot WHERE s.user_id = %s
        )
        SELECT * FROM owned WHERE (%s::text IS NULL OR state = %s)
        ORDER BY {} LIMIT %s OFFSET %s
    """).format(sql.SQL(order[sort])),
        (actor["user_id"], state, state, page.limit, page.offset)).fetchall()
    return page_of([format_money(row, "amount") for row in rows], page)


@router.post("/watches", response_model=WatchOut, status_code=201, summary="Начать просмотр фильма")
def start_watch(body: WatchStart, db: DB, actor: Actor):
    return db.execute("SELECT * FROM cinema.start_watch(%s, %s)",
                      (actor["user_id"], body.movie_id)).fetchone()


@router.get("/watches", response_model=Paged[WatchDetails], summary="Посмотреть свою историю просмотров")
def history(db: DB, actor: Actor, page: Paging, from_time: AwareDatetime | None = None,
            to_time: AwareDatetime | None = None, sort: Literal["newest", "oldest"] = "newest"):
    if from_time is not None and to_time is not None and from_time >= to_time:
        raise HTTPException(422, "Начало периода должно предшествовать концу")
    rows = db.execute(query("02_watch_history").format(sort=sql.SQL(WATCH_SORTS[sort])), {
        **page.model_dump(), "from_time": from_time, "to_time": to_time, "user_id": actor["user_id"],
    }).fetchall()
    return page_of(rows, page)


@router.get("/watches/{watch_id}", response_model=WatchDetails, summary="Получить сохранённый прогресс и рецензию")
def watch(watch_id: PositiveID, db: DB, actor: Actor):
    return find(db.execute("""
        SELECT * FROM cinema.v_watch_operations WHERE watch_id = %s AND user_id = %s
    """, (watch_id, actor["user_id"])).fetchone(), "Просмотр не найден")


@router.patch("/watches/{watch_id}/progress", response_model=WatchOut, summary="Сохранить прогресс просмотра")
def progress(watch_id: PositiveID, body: Progress, db: DB, actor: Actor):
    return db.execute("SELECT * FROM cinema.save_progress(%s, %s, %s::smallint)",
                      (actor["user_id"], watch_id, body.progress_minutes)).fetchone()


@router.post("/watches/{watch_id}/review", response_model=ReviewOut, status_code=201, summary="Завершить просмотр и создать рецензию")
def create_review(watch_id: PositiveID, body: Review, db: DB, actor: Actor):
    return db.execute("SELECT * FROM cinema.finish_with_review(%s, %s, %s::smallint, %s)",
                      (actor["user_id"], watch_id, body.rating, body.review_text)).fetchone()


@router.get("/reviews/{review_id}", response_model=ReviewOut, summary="Посмотреть свою рецензию")
def review(review_id: PositiveID, db: DB, actor: Actor):
    return find(db.execute("""
        SELECT r.* FROM cinema.reviews AS r JOIN cinema.watch_history AS w USING (watch_id)
        WHERE r.review_id = %s AND w.user_id = %s
    """, (review_id, actor["user_id"])).fetchone(), "Рецензия не найдена")


@router.put("/reviews/{review_id}", response_model=ReviewOut, summary="Изменить свою рецензию")
def update_review(review_id: PositiveID, body: Review, db: DB, actor: Actor):
    return find(db.execute("""
        UPDATE cinema.reviews AS r SET rating = %s, review_text = %s
        FROM cinema.watch_history AS w
        WHERE r.watch_id = w.watch_id AND r.review_id = %s AND w.user_id = %s RETURNING r.*
    """, (body.rating, body.review_text, review_id, actor["user_id"])).fetchone(), "Рецензия не найдена")


@router.delete("/reviews/{review_id}", status_code=204, summary="Удалить свою рецензию")
def delete_review(review_id: PositiveID, db: DB, actor: Actor):
    find(db.execute("""
        DELETE FROM cinema.reviews AS r
        USING cinema.watch_history AS w
        WHERE r.watch_id = w.watch_id AND r.review_id = %s AND w.user_id = %s RETURNING r.review_id
    """, (review_id, actor["user_id"])).fetchone(), "Рецензия не найдена")
    return Response(status_code=204)
