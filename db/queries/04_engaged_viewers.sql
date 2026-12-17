-- Возвращает страницу зрителей с хотя бы одним завершённым просмотром, начатым в указанный период.
SELECT u.user_id, u.username
FROM cinema.users AS u
WHERE EXISTS (
    SELECT 1 FROM cinema.watch_history AS w
    WHERE w.user_id = u.user_id AND w.watched_at >= %(from_time)s AND w.watched_at < %(to_time)s
      AND w.progress_minutes = w.duration_at_start
)
ORDER BY u.username, u.user_id
LIMIT %(limit)s OFFSET %(offset)s
