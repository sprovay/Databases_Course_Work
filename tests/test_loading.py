from datetime import date
from io import StringIO

import pytest

from cinema.loading import CATALOG_COLUMNS, ImportFailure, import_catalog, seed
from tests.helpers import count, user

HEADER = ",".join(CATALOG_COLUMNS) + "\n"


def test_csv_validation_rejects_whole_batch_then_upserts(db):
    db.execute("INSERT INTO cinema.genres (name) VALUES ('Драма'), ('Комедия')")
    sample = (
        HEADER + "Обсерватория,2023,92,12,,Драма\n"
        "Ошибка,2023,0,12,,Драма\n"
        "Иная ошибка,2023,92,6,,Выдуманный жанр\n"
        "Обсерватория,2023,93,12,,Комедия\n"
    )
    with pytest.raises(ImportFailure) as failure, db.transaction():
        import_catalog(db, StringIO(sample))
    assert [e["line"] for e in failure.value.errors] == [2, 3, 4, 5]
    assert count(db, "movies") == 0
    with db.transaction():
        assert import_catalog(db, StringIO(HEADER + "Обсерватория,2023,92,12,,Драма\n")) == 1
    initial = db.execute("SELECT movie_id FROM cinema.movies").fetchone()["movie_id"]
    with db.transaction():
        assert import_catalog(db, StringIO(HEADER + "Обсерватория,2023,97,12,,Комедия\n")) == 1
    assert db.execute("""
        SELECT movie_id, duration_minutes, name AS genre
        FROM cinema.movies JOIN cinema.movie_genres USING (movie_id) JOIN cinema.genres USING (genre_id)
    """).fetchone() == {"movie_id": initial, "duration_minutes": 97, "genre": "Комедия"}


def test_seed_requires_existing_users_and_is_repeatable(db):
    anchor = date(2026, 11, 1)
    with pytest.raises(ValueError, match="Создайте вручную"), db.transaction():
        seed(db, "demo", anchor, ["demo_viewer"], 1000)
    assert count(db, "users") == count(db, "movies") == 0
    user(db, "demo_viewer")
    with db.transaction():
        assert not seed(db, "demo", anchor, ["demo_viewer"], 1000)["already_loaded"]
    with db.transaction():
        assert seed(db, "demo", anchor, ["demo_viewer"], 1000)["already_loaded"]
    assert count(db, "users") == 1
    assert count(db, "watch_history") == 1000
    assert count(db, "payments") == count(db, "subscriptions") == 6
