import csv

from pydantic import ValidationError

from .db import DB_DIR
from .schemas import Movie

CATALOG_COLUMNS = ("title", "release_year", "duration_minutes", "age_rating", "description", "genres")
GENRE_NAMES = (
    "Драма", "Комедия", "Детектив", "Триллер", "Приключения",
    "Фантастика", "Документальный", "Семейный", "Немое кино",
)


class ImportFailure(ValueError):
    def __init__(self, errors):
        super().__init__("Пакет отклонён")
        self.errors = errors


def import_catalog(db, stream):
    reader = csv.DictReader(stream, strict=True)
    if tuple(reader.fieldnames or ()) != CATALOG_COLUMNS:
        raise ImportFailure([{"line": 1, "reason": "Столбцы: " + ", ".join(CATALOG_COLUMNS)}])

    errors = []
    db.execute("""
        CREATE TEMP TABLE staged_movies (
            line integer PRIMARY KEY, title text, release_year smallint, duration_minutes smallint,
            age_rating smallint, description text, genres text[]
        ) ON COMMIT DROP
    """)
    with db.cursor().copy("COPY staged_movies FROM STDIN") as copy:
        for row in reader:
            line = reader.line_num
            if None in row or any(value is None for value in row.values()):
                errors.append({"line": line, "reason": "Неверное число полей"})
                continue
            names = [name.strip() for name in row["genres"].split("|")] if row["genres"].strip() else []
            if len(set(names)) != len(names) or any(not name for name in names) or len(names) > 30:
                errors.append({"line": line, "reason": "Пустой, повторяющийся или лишний жанр"})
                continue
            try:
                movie = Movie(
                    title=row["title"], release_year=row["release_year"],
                    duration_minutes=row["duration_minutes"], age_rating=int(row["age_rating"]),
                    description=row["description"] or None,
                )
            except (ValidationError, ValueError) as exc:
                fields = ", ".join(str(error["loc"][0]) for error in exc.errors()) \
                    if isinstance(exc, ValidationError) else "age_rating"
                errors.append({"line": line, "reason": f"Недопустимые поля: {fields}"})
                continue

            copy.write_row((line, movie.title, movie.release_year, movie.duration_minutes,
                            movie.age_rating, movie.description, names))

    errors.extend(db.execute("""
        SELECT line, 'Дубликат названия и года в файле' AS reason
        FROM (
            SELECT line, count(*) OVER (PARTITION BY title, release_year) AS matches
            FROM staged_movies
        ) AS rows WHERE matches > 1
        UNION ALL
        SELECT s.line, 'Неизвестный жанр: ' || names.genre AS reason
        FROM staged_movies AS s CROSS JOIN LATERAL unnest(s.genres) AS names(genre)
        WHERE NOT EXISTS (SELECT 1 FROM cinema.genres AS g WHERE g.name = names.genre)
    """).fetchall())
    count = db.execute("SELECT count(*) AS count FROM staged_movies").fetchone()["count"]
    if not count and not errors:
        errors.append({"line": 2, "reason": "Пакет не содержит фильмов"})
    if errors:
        raise ImportFailure(sorted(errors, key=lambda error: error["line"]))

    db.execute("""
        INSERT INTO cinema.movies (title, release_year, duration_minutes, age_rating, description)
        SELECT title, release_year, duration_minutes, age_rating, description
        FROM staged_movies ORDER BY title, release_year
        ON CONFLICT (title, release_year) DO UPDATE SET duration_minutes = excluded.duration_minutes,
            age_rating = excluded.age_rating, description = excluded.description
    """)
    db.execute("""
        DELETE FROM cinema.movie_genres AS mg USING cinema.movies AS m, staged_movies AS s
        WHERE mg.movie_id = m.movie_id AND (m.title, m.release_year) = (s.title, s.release_year)
    """)
    db.execute("""
        INSERT INTO cinema.movie_genres (movie_id, genre_id)
        SELECT m.movie_id, g.genre_id
        FROM staged_movies AS s
        JOIN cinema.movies AS m USING (title, release_year)
        CROSS JOIN LATERAL unnest(s.genres) AS names(genre)
        JOIN cinema.genres AS g ON g.name = names.genre
    """)
    return count


def seed(db, profile, anchor, usernames, views):
    usernames = sorted(set(usernames))
    db.execute("SELECT pg_advisory_xact_lock(823911, 2)")
    previous = db.execute("SELECT profile, anchor, usernames, views_count FROM cinema.demo_load").fetchone()
    if previous is not None:
        if tuple(previous.values()) == (profile, anchor, usernames, views):
            return {"profile": profile, "views": views, "already_loaded": True}
        raise ValueError("Для другого набора используйте отдельную БД")

    accounts = db.execute("""
        SELECT user_id, username FROM cinema.users
        WHERE username = ANY(%s) AND is_active AND account_role = 'viewer'
        ORDER BY user_id FOR UPDATE
    """, (usernames,)).fetchall()
    missing = sorted(set(usernames) - {account["username"] for account in accounts})
    if not usernames or missing:
        raise ValueError("Создайте вручную активных зрителей: " + (", ".join(missing) or "список пуст"))

    periods = 36 if profile == "benchmark" else 6
    db.execute("""
        INSERT INTO cinema.genres (name)
        SELECT * FROM unnest(%s::text[]) ON CONFLICT (name) DO NOTHING
    """, (list(GENRE_NAMES),))
    with (DB_DIR / "demo" / "catalog.csv").open(encoding="utf-8", newline="") as stream:
        import_catalog(db, stream)

    if profile == "benchmark":
        db.execute((DB_DIR / "demo" / "benchmark_catalog.sql").read_text(encoding="utf-8"))
    db.execute((DB_DIR / "demo" / "activity_prepare.sql").read_text(encoding="utf-8"))
    db.execute("""
        INSERT INTO demo_parameters VALUES (%s, %s, %s, %s)
    """, (anchor, periods, views, [account["user_id"] for account in accounts]))
    db.execute((DB_DIR / "demo" / "activity.sql").read_text(encoding="utf-8"))
    db.execute("""
        INSERT INTO cinema.demo_load (profile, anchor, usernames, views_count)
        VALUES (%s, %s, %s, %s)
    """, (profile, anchor, usernames, views))
    return {"profile": profile, "views": views, "already_loaded": False}
