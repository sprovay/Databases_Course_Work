import os
from secrets import token_urlsafe

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

from cinema.api import create_app
from cinema.db import conninfo, disposable_database
from cinema.migrations import migrate


@pytest.fixture(scope="session")
def database():
    with disposable_database() as name:
        migrate(dbname=name)
        yield name


@pytest.fixture
def db(database):
    with psycopg.connect(conninfo(dbname=database), row_factory=dict_row, autocommit=True) as connection:
        connection.execute("""
            TRUNCATE cinema.users, cinema.movies, cinema.genres, cinema.movie_genres,
                     cinema.subscription_plans, cinema.plan_price_versions, cinema.subscriptions,
                     cinema.payments, cinema.watch_history, cinema.reviews, cinema.audit_log,
                     cinema.demo_load RESTART IDENTITY
        """)
        connection.execute("SELECT cinema.refresh_genre_summary()")
        yield connection


@pytest.fixture
def api(database, db):
    url = conninfo(dbname=database, user="cinema_api", password=os.environ["API_DB_PASSWORD"])
    with TestClient(create_app(url, token_urlsafe(48))) as client:
        yield client
