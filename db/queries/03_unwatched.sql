-- Возвращает страницу доступных фильмов, которые никто не начинал смотреть в указанный период.
SELECT m.movie_id, m.title, m.release_year
FROM cinema.movies AS m
WHERE m.is_active AND NOT EXISTS (
    SELECT 1 FROM cinema.watch_history AS w
    WHERE w.movie_id = m.movie_id AND w.watched_at >= %(from_time)s AND w.watched_at < %(to_time)s
)
ORDER BY m.title, m.movie_id
LIMIT %(limit)s OFFSET %(offset)s
