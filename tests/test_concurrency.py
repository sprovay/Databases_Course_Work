from concurrent.futures import ThreadPoolExecutor
from time import monotonic, sleep

import psycopg
import pytest
from psycopg.rows import dict_row

from cinema.db import conninfo
from tests.helpers import JANUARY, count, movie, plan, purchased, user, watch


def wait_for_block(db, connection, pending):
    deadline = monotonic() + 4
    while monotonic() < deadline:
        blocked_by = db.execute("SELECT pg_blocking_pids(%s) AS pids",
                                (connection.info.backend_pid,)).fetchone()["pids"]
        if blocked_by or pending.done():
            return blocked_by
        sleep(0.02)
    return []


def test_check_then_insert_can_accept_overlapping_periods(db, database):
    account = user(db)
    db.execute("""
        CREATE TABLE cinema.unsafe_periods (
            user_id bigint, start_date date, end_date date, UNIQUE (user_id, start_date, end_date)
        )
    """)
    try:
        with psycopg.connect(conninfo(dbname=database)) as a, psycopg.connect(conninfo(dbname=database)) as b:
            for connection in (a, b):
                rows = connection.execute("""
                    SELECT * FROM cinema.unsafe_periods
                    WHERE user_id = %s
                      AND daterange(start_date, end_date) && daterange('2026-01-20', '2026-04-20')
                """, (account,)).fetchall()
                assert not rows
            a.execute("INSERT INTO cinema.unsafe_periods VALUES (%s, '2026-01-20', '2026-02-19')", (account,))
            b.execute("INSERT INTO cinema.unsafe_periods VALUES (%s, '2026-01-20', '2026-04-20')", (account,))
        assert count(db, "unsafe_periods") == 2
    finally:
        db.execute("DROP TABLE cinema.unsafe_periods")


@pytest.mark.parametrize(("first_commits", "reverse"), [(True, False), (True, True), (False, False)])
def test_purchase_with_independent_connections(db, database, first_commits, reverse):
    account = user(db)
    plans = [plan(db, "30 дней", 30), plan(db, "90 дней", 90)]
    if reverse:
        plans.reverse()
    url = conninfo(dbname=database)
    with (
        psycopg.connect(url, row_factory=dict_row) as a,
        psycopg.connect(url, row_factory=dict_row) as b,
        ThreadPoolExecutor(max_workers=1) as workers,
    ):
        a.execute("SET LOCAL lock_timeout = '7s'")
        b.execute("SET LOCAL lock_timeout = '7s'")
        first = purchased(a, account, plans[0], at=JANUARY)
        waiter = workers.submit(purchased, b, account, plans[1])
        try:
            assert a.info.backend_pid in wait_for_block(db, b, waiter)
            assert not waiter.done()
            assert count(db, "subscriptions") == 0
        finally:
            if first_commits:
                a.commit()
            else:
                a.rollback()

        if first_commits:
            with pytest.raises(psycopg.Error) as conflict:
                waiter.result(timeout=8)
            assert conflict.value.sqlstate == "P1001"
            b.rollback()
            expected = first["subscription_id"]
        else:
            expected = waiter.result(timeout=8)["subscription_id"]
            b.commit()
    assert count(db, "subscriptions") == count(db, "payments") == 1
    assert db.execute("SELECT subscription_id FROM cinema.payments").fetchone()["subscription_id"] == expected



def test_concurrent_review_only_completes_once(db, database):
    account, film = user(db), movie(db)
    watch_id = watch(db, account, film, progress=25)
    statement = "SELECT * FROM cinema.finish_with_review(%s, %s, %s::smallint, NULL)"
    url = conninfo(dbname=database)
    with (
        psycopg.connect(url) as a,
        psycopg.connect(url) as b,
        ThreadPoolExecutor(max_workers=1) as workers,
    ):
        a.execute(statement, (account, watch_id, 9))
        b.execute("SET LOCAL lock_timeout = '7s'")
        pending = workers.submit(b.execute, statement, (account, watch_id, 7))
        try:
            assert a.info.backend_pid in wait_for_block(db, b, pending)
            assert count(db, "reviews") == 0
        finally:
            a.commit()
        with pytest.raises(psycopg.errors.UniqueViolation):
            pending.result(timeout=8)
        b.rollback()

    row = db.execute("SELECT rating, progress_minutes FROM cinema.v_watch_operations").fetchone()
    assert row == {"rating": 9, "progress_minutes": 90}
    assert count(db, "reviews") == 1
