from datetime import date, datetime
from decimal import Decimal
from uuid import uuid4

from cinema.db import query
from cinema.manage import schedule_cutoff
from tests.helpers import movie, plan, purchased, user, watch


def time_at(value):
    return datetime.fromisoformat(value + "+03:00")


def add_genre(db, name, movies):
    genre_id = db.execute("INSERT INTO cinema.genres (name) VALUES (%s) RETURNING genre_id",
                          (name,)).fetchone()["genre_id"]
    for movie_id in movies:
        db.execute("INSERT INTO cinema.movie_genres VALUES (%s, %s)", (movie_id, genre_id))
    return genre_id


def test_ranking_counts_ties_and_zero(db):
    account = user(db)
    first, second, empty = movie(db, "Первый"), movie(db, "Второй"), movie(db, "Без просмотров")
    genre = add_genre(db, "Драма", (first, second, empty))
    watch(db, account, first, 90)
    watch(db, account, first, 15)
    watch(db, account, second, 90)
    rows = db.execute(query("06_genre_ranking"), {
        "genre_id": genre, "top": 3, "limit": 10, "offset": 0,
    }).fetchall()
    assert {r["movie_id"]: (r["place"], r["views_count"], r["completed_count"]) for r in rows} == {
        first: (1, 2, 1), second: (1, 1, 1), empty: (2, 0, 0),
    }


def test_monthly_report_boundary_and_snapshot_refresh(db):
    first, second = user(db), user(db, "other_user")
    film, other = movie(db), movie(db, "Другая история", 80)
    drama = add_genre(db, "Драма", [film])
    science = add_genre(db, "Фантастика", [film, other])
    params = {"start": date(2026, 1, 1), "end": date(2026, 4, 1)}
    original = db.execute(query("09_genre_snapshot"), params).fetchone()
    watch(db, first, film, 90, time_at("2026-01-31T23:59:59"))
    watch(db, first, film, 30, time_at("2026-01-27T12:30:00"))
    watch(db, second, other, 80, time_at("2026-01-31T23:00:00"))
    watch(db, second, film, 90, time_at("2026-02-01T00:00:00"))
    assert db.execute(query("09_genre_snapshot"), params).fetchone() == original
    rows = db.execute(query("07_genre_monthly"), params).fetchall()
    expected = {
        (drama, 1): (2, 1, 1, 120, Decimal("50.00"), None),
        (science, 1): (3, 2, 2, 200, Decimal("66.67"), None),
        (drama, 2): (1, 1, 1, 90, Decimal("100.00"), -1),
        (science, 2): (1, 1, 1, 90, Decimal("100.00"), -2),
        (drama, 3): (0, 0, 0, 0, Decimal("0"), -1),
        (science, 3): (0, 0, 0, 0, Decimal("0"), -1),
    }
    assert {(r["genre_id"], r["month_start"].month): (
        r["views_count"], r["viewers_count"], r["completed_count"], r["watched_minutes"],
        r["completion_percent"], r["views_change"],
    ) for r in rows} == expected
    db.execute("SELECT cinema.refresh_genre_summary()")
    after = db.execute(query("09_genre_snapshot"), params).fetchone()
    assert after["refreshed_at"] > original["refreshed_at"]
    assert {(r["genre_id"], date.fromisoformat(r["month_start"]).month): r["views_count"] for r in after["items"]} == {
        key: value[0] for key, value in expected.items() if value[0]
    }


def test_revenue_uses_recorded_payments_and_reports_renewals(db):
    account, other = user(db), user(db, "trial_user")
    plan_id = plan(db)
    purchased(db, account, plan_id)
    db.execute("UPDATE cinema.plan_price_versions SET valid_to = %s WHERE plan_id = %s",
               (time_at("2026-02-01T00:00:00"), plan_id))
    db.execute("""
        INSERT INTO cinema.plan_price_versions (plan_id, amount, valid_from) VALUES (%s, 550, %s)
    """, (plan_id, time_at("2026-02-01T00:00:00")))
    purchased(db, account, plan_id, renew=True, at=time_at("2026-02-02T10:00:00"))
    db.execute("""
        INSERT INTO cinema.subscriptions (user_id, plan_id, start_date, end_date, request_key)
        VALUES (%s, %s, '2026-02-01', '2026-03-01', %s)
    """, (other, plan_id, uuid4()))
    rows = db.execute(query("08_subscription_revenue"), {
        "start": date(2026, 1, 1), "end": date(2026, 4, 1),
    }).fetchall()
    assert [(r["sales_count"], r["renewal_count"], r["revenue"], r["revenue_change"]) for r in rows] == [
        (1, 0, Decimal("400.00"), None),
        (1, 1, Decimal("550.00"), Decimal("150.00")),
        (0, 0, Decimal("0.00"), Decimal("-550.00")),
    ]


def test_day_cutoff_uses_moscow_time():
    assert schedule_cutoff(time_at("2026-04-08T03:59:59")) == time_at("2026-04-07T04:00:00")
    assert schedule_cutoff(time_at("2026-04-08T04:00:00")) == time_at("2026-04-08T04:00:00")
