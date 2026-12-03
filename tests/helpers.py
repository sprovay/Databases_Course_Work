from datetime import datetime
from secrets import token_urlsafe
from uuid import uuid4

from cinema.security import hash_password

TEST_PASSWORD = token_urlsafe(18)
TEST_HASH = hash_password(TEST_PASSWORD)
JANUARY = datetime.fromisoformat("2026-01-20T18:00:00+03:00")


def user(db, username="test_viewer", role="viewer"):
    return db.execute("""
        INSERT INTO cinema.users (username, email, password_hash, account_role)
        VALUES (%s, %s, %s, %s) RETURNING user_id
    """, (username, f"{username}@example.test", TEST_HASH, role)).fetchone()["user_id"]


def plan(db, name="Проверочный", days=30, amount="400.00"):
    plan_id = db.execute("""
        INSERT INTO cinema.subscription_plans (name, duration_days, max_quality)
        VALUES (%s, %s, 'HD') RETURNING plan_id
    """, (name, days)).fetchone()["plan_id"]
    db.execute("""
        INSERT INTO cinema.plan_price_versions (plan_id, amount, valid_from)
        VALUES (%s, %s, '2025-01-01T00:00:00+03:00')
    """, (plan_id, amount))
    return plan_id


def movie(db, title="Спутник", minutes=90):
    return db.execute("""
        INSERT INTO cinema.movies (title, release_year, duration_minutes) VALUES (%s, 2020, %s)
        RETURNING movie_id
    """, (title, minutes)).fetchone()["movie_id"]


def purchased(db, account, plan_id, key=None, renew=False, at=JANUARY):
    return db.execute("""
        SELECT * FROM cinema.purchase_subscription(%s, %s, %s, %s, %s)
    """, (account, plan_id, key or uuid4(), renew, at)).fetchone()


def watch(db, account, movie_id, progress=0, at=JANUARY):
    return db.execute("""
        INSERT INTO cinema.watch_history (user_id, movie_id, watched_at, progress_minutes)
        VALUES (%s, %s, %s, %s) RETURNING watch_id
    """, (account, movie_id, at, progress)).fetchone()["watch_id"]


def auth(api, username, password=TEST_PASSWORD):
    response = api.post("/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def count(db, table):
    from psycopg import sql
    return db.execute(sql.SQL("SELECT count(*) AS n FROM cinema.{}").format(sql.Identifier(table))).fetchone()["n"]
