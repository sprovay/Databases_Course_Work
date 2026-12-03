from datetime import date
from statistics import median
from time import perf_counter

from psycopg import sql

from .catalog import CATALOG_SORTS
from .db import DB_DIR, query
from .viewing import WATCH_SORTS

INDEXES = ("movie_genres_by_genre", "watch_by_user_time", "watch_by_time")
BATCH_INSERT = sql.SQL("""
    INSERT INTO cinema.watch_history (user_id, movie_id, watched_at)
    SELECT user_id, movie_id, watched_at
    FROM cinema.watch_history ORDER BY watch_id LIMIT 1500
""")


def measure(db, statement, parameters=None, repetitions=5, rollback=False):
    runs = []
    for _ in range(repetitions + 1):
        explain = sql.SQL("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) ") + statement
        with db.transaction(force_rollback=rollback):
            row = db.execute(explain, parameters, prepare=False).fetchone()
            runs.append(row["QUERY PLAN"][0])
    runs = runs[1:]
    representative = sorted(runs, key=lambda run: run["Execution Time"])[len(runs) // 2]
    return {
        "execution_ms": median(run["Execution Time"] for run in runs),
        "planning_ms": median(run["Planning Time"] for run in runs),
        "shared_hit_blocks": representative["Plan"].get("Shared Hit Blocks", 0),
        "shared_read_blocks": representative["Plan"].get("Shared Read Blocks", 0),
        "plan": representative,
    }


def benchmark(db, repetitions):
    state = db.execute("SELECT profile, anchor FROM cinema.demo_load").fetchone()
    views = db.execute("SELECT count(*) AS n FROM cinema.watch_history").fetchone()["n"]
    if state is None or state["profile"] != "benchmark" or views < 100_000:
        raise ValueError("Сначала загрузите набор benchmark от 100000 просмотров в отдельную БД")

    user_id = db.execute("""
        SELECT user_id FROM cinema.watch_history ORDER BY watch_id LIMIT 1
    """).fetchone()["user_id"]
    genre_id = db.execute("SELECT genre_id FROM cinema.genres WHERE name = 'Немое кино'").fetchone()["genre_id"]
    start = date(state["anchor"].year - 1, 2, 1)
    end = date(start.year, 3, 1)

    workload = {
        "catalog": (query("01_catalog").format(sort=sql.SQL(CATALOG_SORTS["newest"])), {
            "genre_id": genre_id, "year_from": 1990, "year_to": 2026,
            "include_archived": False, "limit": 30, "offset": 0,
        }),
        "history": (query("02_watch_history").format(sort=sql.SQL(WATCH_SORTS["newest"])), {
            "user_id": user_id, "from_time": None, "to_time": None, "limit": 30, "offset": 100,
        }),
        "genre_monthly": (query("07_genre_monthly"), {"start": start, "end": end}),
    }

    def measure_stage():
        result = {
            name: measure(db, statement, params, repetitions)
            for name, (statement, params) in workload.items()
        }
        result["insert_1500"] = measure(db, BATCH_INSERT, repetitions=repetitions, rollback=True)
        return result

    db.execute("SET LOCAL lock_timeout = '10s'")
    db.execute("ANALYZE cinema.movies, cinema.movie_genres, cinema.watch_history, cinema.reviews")
    counts = db.execute("""
        SELECT (SELECT count(*) FROM cinema.users) AS users,
               (SELECT count(*) FROM cinema.movies) AS movies,
               (SELECT count(*) FROM cinema.watch_history) AS watches,
               (SELECT count(*) FROM cinema.subscriptions) AS subscriptions,
               (SELECT count(*) FROM cinema.reviews) AS reviews
    """).fetchone()

    with db.transaction(force_rollback=True):
        for name in INDEXES:
            db.execute(sql.SQL("DROP INDEX {}").format(sql.Identifier("cinema", name)))
        before_rows = {name: db.execute(statement, params).fetchall()
                       for name, (statement, params) in workload.items()}
        before = measure_stage()

        db.execute((DB_DIR / "migrations" / "005_indexes.sql").read_text(encoding="utf-8"))
        for name, (statement, params) in workload.items():
            if db.execute(statement, params).fetchall() != before_rows[name]:
                raise RuntimeError(f"После оптимизации изменились результаты запроса {name}")
        after = measure_stage()
        snapshot = measure(db, query("09_genre_snapshot"), {"start": start, "end": end}, repetitions)
        started = perf_counter()
        db.execute("SELECT cinema.refresh_genre_summary()")
        refresh_ms = (perf_counter() - started) * 1_000

    return {
        "server": db.execute("SHOW server_version").fetchone()["server_version"],
        "repetitions": repetitions,
        "counts": counts,
        "parameters": {name: params for name, (_, params) in workload.items()},
        "before": before,
        "after": after,
        "snapshot": snapshot,
        "refresh_ms": refresh_ms,
    }
