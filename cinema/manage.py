import argparse
import csv
import getpass
import json
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path
from time import sleep
from zoneinfo import ZoneInfo

import psycopg

from .db import connect

MOSCOW = ZoneInfo("Europe/Moscow")


def create_admin():
    from .schemas import Register
    from .security import hash_password

    username = input("Имя администратора: ")
    email = input("Электронная почта: ")
    password = getpass.getpass("Пароль (от 12 символов): ")
    if password != getpass.getpass("Повторите пароль: "):
        raise ValueError("Пароли различаются")
    account = Register(username=username, email=email, password=password)
    with connect() as db:
        row = db.execute("""
            INSERT INTO cinema.users (username, email, password_hash, account_role)
            VALUES (%s, %s, %s, 'admin') RETURNING user_id, username
        """, (account.username, account.email, hash_password(account.password))).fetchone()
    print(f"Создан администратор {row['username']} (ID {row['user_id']})")


def refresh():
    with connect() as db:
        return db.execute("SELECT cinema.refresh_genre_summary() AS refreshed_at").fetchone()["refreshed_at"]


def schedule_cutoff(now):
    local = now.astimezone(MOSCOW)
    cutoff = datetime.combine(local.date(), time(4), tzinfo=MOSCOW)
    return cutoff if local >= cutoff else cutoff - timedelta(days=1)


def schedule_refresh():
    poll_seconds = 30
    while True:
        try:
            with connect() as db:
                last = db.execute("SELECT refreshed_at FROM cinema.report_refresh").fetchone()["refreshed_at"]
                if last < schedule_cutoff(datetime.now(MOSCOW)):
                    print(f"Витрина обновлена {refresh().isoformat()}", flush=True)
        except psycopg.Error as err:
            print(f"Сбой планового обновления: {err.sqlstate or type(err).__name__}. Повтор через {poll_seconds} с.",
                  file=sys.stderr, flush=True)
        sleep(poll_seconds)


def catalog_import(path):
    from .loading import ImportFailure, import_catalog

    try:
        with connect() as db:
            if path == "-":
                count = import_catalog(db, sys.stdin)
            else:
                with Path(path).open(encoding="utf-8-sig", newline="") as stream:
                    count = import_catalog(db, stream)
    except ImportFailure as exc:
        for error in exc.errors:
            print(f"Строка {error['line']}: {error['reason']}", file=sys.stderr)
        return 1
    except csv.Error as exc:
        print(f"Некорректный CSV: {exc}", file=sys.stderr)
        return 1
    print(f"Обработано фильмов: {count}")
    return 0


def run_seed(args):
    from .loading import seed

    if args.anchor > datetime.now(MOSCOW).date():
        raise ValueError("Опорная дата должна быть сегодня или в прошлом")
    minimum = 100_000 if args.profile == "benchmark" else 1_000
    views = args.views if args.views is not None else (120_000 if args.profile == "benchmark" else 1_200)
    if views < minimum or views > 1_000_000:
        raise ValueError(f"Допустимый объём: от {minimum} до 1000000 просмотров")
    with connect() as db:
        result = seed(db, args.profile, args.anchor, args.users, views)
    print(json.dumps(result, ensure_ascii=False))
    print(f"Витрина обновлена {refresh().isoformat()}")


def main():
    parser = argparse.ArgumentParser(description="Управление базой онлайн-кинотеатра")
    sub = parser.add_subparsers(dest="command", required=True)
    migration = sub.add_parser("migrate", help="Применить миграции")
    migration.add_argument("--target")
    sub.add_parser("create-admin", help="Создать администратора вручную")
    sub.add_parser("refresh", help="Обновить витрину просмотров")
    sub.add_parser("schedule-refresh", help="Запустить ежедневное обновление витрины")
    importer = sub.add_parser("import", help="Загрузить каталог из CSV")
    importer.add_argument("file", help="Путь к файлу или '-' для стандартного ввода")
    generator = sub.add_parser("seed", help="Добавить учебные фильмы и операции для указанных зрителей")
    generator.add_argument("--profile", choices=("demo", "benchmark"), default="demo")
    generator.add_argument("--anchor", type=date.fromisoformat, default=datetime.now(MOSCOW).date())
    generator.add_argument("--users", nargs="+", required=True)
    generator.add_argument("--views", type=int)
    bench = sub.add_parser("bench", help="Сравнить планы и записать результаты в JSON")
    bench.add_argument("--repetitions", type=int, choices=range(3, 16), metavar="3..15", default=5)
    sub.add_parser("test", help="Запустить тесты в отдельной временной БД")
    args = parser.parse_args()

    try:
        match args.command:
            case "migrate":
                from .migrations import migrate
                migrate(target=args.target)
            case "create-admin":
                create_admin()
            case "refresh":
                print(refresh().isoformat())
            case "schedule-refresh":
                schedule_refresh()
            case "import":
                return catalog_import(args.file)
            case "seed":
                run_seed(args)
            case "bench":
                from .benchmark import benchmark
                with connect() as db:
                    result = benchmark(db, args.repetitions)
                print(json.dumps(result, ensure_ascii=False, default=str, indent=2))
            case "test":
                import pytest
                return pytest.main(["-q", "-p", "no:cacheprovider", "tests"])
    except (OSError, ValueError, psycopg.Error) as exc:
        if args.command == "create-admin" and isinstance(exc, ValueError):
            print("Проверьте имя, адрес, длину и совпадение паролей.", file=sys.stderr)
        else:
            print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
