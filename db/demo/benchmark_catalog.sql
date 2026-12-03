-- Дополнительный каталог для замеров с популярными и редкими жанрами.
WITH generated AS (
    SELECT n,
           (ARRAY['Северный маршрут', 'Дорога мимо моря', 'Станция в лесу', 'Городские огни',
                  'Музей под снегом', 'Метеоритный дождь', 'Старая пристань', 'Сад на рассвете',
                  'Дальний сигнал', 'Дежурный рейс', 'Тихая площадь', 'Автобус в тумане'])[1 + n % 12]
                  || ' / фильм ' || n AS title
    FROM generate_series(1, 6000) AS src(n)
), inserted AS (
    INSERT INTO cinema.movies (title, release_year, duration_minutes, age_rating, description)
    SELECT title, 1980 + n % 47, 65 + n % 95, (ARRAY[0,6,12,16,18])[1 + n % 5],
           'Учебная карточка фильма для сравнения планов.'
    FROM generated ORDER BY n RETURNING movie_id, title
), assigned AS (
    SELECT i.movie_id,
           CASE WHEN s.n % 197 = 0 THEN 'Немое кино'
                ELSE (ARRAY['Драма','Драма','Комедия','Триллер','Фантастика',
                            'Документальный','Приключения','Детектив','Семейный'])[1 + s.n % 9]
           END AS genre
    FROM inserted AS i JOIN generated AS s USING (title)
    UNION
    SELECT i.movie_id, 'Драма'
    FROM inserted AS i JOIN generated AS s USING (title)
    WHERE s.n % 7 = 0
)
INSERT INTO cinema.movie_genres (movie_id, genre_id)
SELECT a.movie_id, g.genre_id FROM assigned AS a JOIN cinema.genres AS g ON g.name = a.genre;
