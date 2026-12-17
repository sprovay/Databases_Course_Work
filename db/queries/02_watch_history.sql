-- Возвращает страницу истории пользователя с прогрессом и рецензиями за выбранный период.
SELECT * FROM cinema.v_watch_operations
WHERE user_id = %(user_id)s
  AND (%(from_time)s::timestamptz IS NULL OR watched_at >= %(from_time)s)
  AND (%(to_time)s::timestamptz IS NULL OR watched_at < %(to_time)s)
ORDER BY {sort}
LIMIT %(limit)s OFFSET %(offset)s
