import os
from datetime import datetime
from decimal import Decimal
from uuid import uuid4

import psycopg
import pytest
from psycopg.rows import dict_row

from cinema.db import conninfo, disposable_database
from cinema.migrations import migrate
from tests.helpers import JANUARY, count, movie, plan, purchased, user, watch


def test_preserve_rows_during_price_migration_and_rollback():
    with disposable_database() as name:
        migrate(dbname=name, target="001")
        with psycopg.connect(conninfo(dbname=name), row_factory=dict_row, autocommit=True) as db:
            account = user(db)
            plan_id = db.execute("""
                INSERT INTO cinema.subscription_plans (name, duration_days, max_quality, price)
                VALUES ('Начальный тариф', 30, 'HD', 725.80) RETURNING plan_id
            """).fetchone()["plan_id"]
            subscription = db.execute("""
                INSERT INTO cinema.subscriptions (user_id, plan_id, start_date, end_date, request_key)
                VALUES (%s, %s, '2026-01-01', '2026-01-31', %s) RETURNING subscription_id
            """, (account, plan_id, uuid4())).fetchone()["subscription_id"]
            db.execute("""
                INSERT INTO cinema.payments (subscription_id, amount, paid_at) VALUES (%s, 699.75, %s)
            """, (subscription, JANUARY))
            db.execute("""
                CREATE FUNCTION public.interrupt_migration() RETURNS event_trigger LANGUAGE plpgsql AS $$
                BEGIN RAISE EXCEPTION 'Проверочный отказ после ALTER TABLE'; END $$;
                CREATE EVENT TRIGGER interrupt_price_migration ON ddl_command_end
                    WHEN TAG IN ('ALTER TABLE') EXECUTE FUNCTION public.interrupt_migration()
            """)
            with pytest.raises(psycopg.errors.RaiseException):
                migrate(dbname=name, target="002")
            assert db.execute("SELECT to_regclass('cinema.plan_price_versions') AS tbl").fetchone()["tbl"] is None
            assert db.execute("SELECT price FROM cinema.subscription_plans").fetchone()["price"] == Decimal("725.80")
            assert count(db, "schema_migrations") == 1
            db.execute("DROP EVENT TRIGGER interrupt_price_migration")

            migrate(dbname=name)
            assert db.execute("SELECT plan_id, amount FROM cinema.plan_price_versions").fetchone() == {
                "plan_id": plan_id, "amount": Decimal("725.80"),
            }
            assert db.execute("SELECT subscription_id, amount FROM cinema.payments").fetchone() == {
                "subscription_id": subscription, "amount": Decimal("699.75"),
            }
            assert db.execute("SELECT user_id FROM cinema.users").fetchone()["user_id"] == account
            assert count(db, "schema_migrations") == 5
            migrate(dbname=name)
            assert count(db, "plan_price_versions") == 1


def test_purchase_renew_and_idempotence(db):
    account, plan_id = user(db), plan(db)
    first_key = uuid4()
    first = purchased(db, account, plan_id, first_key)
    assert first["amount"] == Decimal("400.00")
    assert first == purchased(db, account, plan_id, first_key)
    next_period = purchased(db, account, plan_id, renew=True)
    assert next_period["start_date"] == first["end_date"]
    assert next_period["renewed_from"] == first["subscription_id"]
    assert count(db, "payments") == count(db, "subscriptions") == 2
    with pytest.raises(psycopg.Error) as changed:
        purchased(db, account, plan_id, first_key, renew=True)
    assert changed.value.sqlstate == "P1001"
    with pytest.raises(psycopg.Error) as overlapping:
        purchased(db, account, plan_id)
    assert overlapping.value.sqlstate == "P1001"


def test_purchase_rolls_back_subscription_and_audit_on_payment_error(db):
    account, plan_id = user(db), plan(db)
    original_audit_count = count(db, "audit_log")
    with db.transaction():
        db.execute("""
            ALTER TABLE cinema.payments ADD CONSTRAINT inject_payment_error CHECK (amount < 1)
        """)
        with pytest.raises(psycopg.errors.CheckViolation), db.transaction():
            purchased(db, account, plan_id)
        assert count(db, "subscriptions") == count(db, "payments") == 0
        assert count(db, "audit_log") == original_audit_count
        db.execute("ALTER TABLE cinema.payments DROP CONSTRAINT inject_payment_error")
    assert purchased(db, account, plan_id)["payment_id"]


def test_no_overlap_and_adjacent_periods_enforced_by_database(db):
    account, plan_id = user(db), plan(db)
    first = purchased(db, account, plan_id)
    with pytest.raises(psycopg.errors.ExclusionViolation):
        db.execute("""
            INSERT INTO cinema.subscriptions (user_id, plan_id, start_date, end_date, request_key)
            VALUES (%s, %s, %s, %s::date + 1, %s)
        """, (account, plan_id, first["start_date"], first["end_date"], uuid4()))
    with pytest.raises(psycopg.errors.ExclusionViolation):
        db.execute("""
            INSERT INTO cinema.plan_price_versions (plan_id, amount, valid_from, valid_to)
            VALUES (%s, 100, '2026-01-02Z', '2026-02-02Z')
        """, (plan_id,))
    assert purchased(db, account, plan_id, renew=True)["start_date"] == first["end_date"]


def test_price_history_boundary_and_audit(db):
    account, plan_id = user(db), plan(db)
    first = purchased(db, account, plan_id)
    boundary = datetime.fromisoformat("2100-02-01T00:00:00+03:00")
    new = db.execute("SELECT * FROM cinema.change_plan_price(%s, %s, %s)",
                     (plan_id, Decimal("510.00"), boundary)).fetchone()
    assert new["valid_from"] == boundary
    after = purchased(db, account, plan_id, at=boundary)
    assert after["amount"] == Decimal("510.00")
    assert db.execute("""
        SELECT amount FROM cinema.payments WHERE subscription_id = %s
    """, (first["subscription_id"],)).fetchone()["amount"] == Decimal("400.00")
    records = db.execute("""
        SELECT operation, old_data, new_data, changed_at FROM cinema.audit_log
        WHERE entity = 'plan_price_versions' ORDER BY audit_id
    """).fetchall()
    assert [r["operation"] for r in records] == ["INSERT", "UPDATE", "INSERT"]
    assert records[1]["old_data"]["valid_to"] is None
    assert records[1]["new_data"]["valid_to"] is not None
    assert all(r["changed_at"] for r in records)

    unbought = plan(db, "Тариф без подписок")
    db.execute("DELETE FROM cinema.subscription_plans WHERE plan_id = %s", (unbought,))
    deleted = db.execute("""
        SELECT old_data, new_data FROM cinema.audit_log
        WHERE entity = 'plan_price_versions' AND operation = 'DELETE'
    """).fetchone()
    assert deleted["old_data"]["plan_id"] == unbought
    assert deleted["new_data"] is None


def test_watch_entitlement_at_start_and_expiration_boundary(db):
    account, plan_id, film = user(db), plan(db), movie(db)
    with pytest.raises(psycopg.Error) as denied:
        db.execute("SELECT * FROM cinema.start_watch(%s, %s, %s)", (account, film, JANUARY))
    assert denied.value.sqlstate == "P1002"
    purchased(db, account, plan_id)
    before = datetime.fromisoformat("2026-01-20T17:59:59+03:00")
    end = datetime.fromisoformat("2026-02-19T00:00:00+03:00")
    for moment in (before, end):
        with pytest.raises(psycopg.Error) as denied:
            db.execute("SELECT * FROM cinema.start_watch(%s, %s, %s)", (account, film, moment))
        assert denied.value.sqlstate == "P1002"
    assert db.execute("SELECT * FROM cinema.start_watch(%s, %s, %s)",
                      (account, film, JANUARY)).fetchone()["progress_minutes"] == 0


def test_progress_snapshot_and_review_rollback(db):
    account, film = user(db), movie(db)
    watch_id = watch(db, account, film, 35)
    db.execute("UPDATE cinema.movies SET duration_minutes = 120 WHERE movie_id = %s", (film,))
    with pytest.raises(psycopg.errors.CheckViolation):
        db.execute("UPDATE cinema.watch_history SET progress_minutes = 91 WHERE watch_id = %s", (watch_id,))
    with pytest.raises(psycopg.errors.CheckViolation):
        db.execute("INSERT INTO cinema.reviews (watch_id, rating) VALUES (%s, 9)", (watch_id,))
    with pytest.raises(psycopg.errors.CheckViolation):
        db.execute("SELECT * FROM cinema.finish_with_review(%s, %s, 11::smallint, NULL)", (account, watch_id))
    old_watch = db.execute("SELECT * FROM cinema.watch_history WHERE watch_id = %s", (watch_id,)).fetchone()
    assert old_watch["progress_minutes"] == 35 and old_watch["duration_at_start"] == 90
    assert count(db, "reviews") == 0
    review = db.execute("SELECT * FROM cinema.finish_with_review(%s, %s, 8::smallint, NULL)",
                        (account, watch_id)).fetchone()
    latest = db.execute("SELECT * FROM cinema.v_watch_operations WHERE watch_id = %s", (watch_id,)).fetchone()
    assert latest["progress_minutes"] == 90 and latest["review_id"] == review["review_id"]
    with pytest.raises(psycopg.errors.UniqueViolation):
        db.execute("SELECT * FROM cinema.finish_with_review(%s, %s, 9::smallint, NULL)", (account, watch_id))


def test_runtime_role_has_no_table_write_bypass(db, database):
    url = conninfo(dbname=database, user="cinema_api", password=os.environ["API_DB_PASSWORD"])
    with psycopg.connect(url, autocommit=True) as runtime:
        for table in ("subscriptions", "payments", "watch_history", "plan_price_versions", "audit_log"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                runtime.execute(f"INSERT INTO cinema.{table} DEFAULT VALUES")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            runtime.execute("SELECT cinema.refresh_genre_summary()")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            runtime.execute("INSERT INTO cinema.users (account_role) VALUES ('admin')")
    maint = conninfo(dbname=database, user="cinema_refresh", password=os.environ["REFRESH_DB_PASSWORD"])
    with psycopg.connect(maint, autocommit=True) as refresh_role:
        assert refresh_role.execute("SELECT cinema.refresh_genre_summary()").fetchone()[0]
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            refresh_role.execute("SELECT * FROM cinema.users")
