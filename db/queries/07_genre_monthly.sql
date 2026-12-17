-- Формирует помесячную статистику по жанрам и сравнивает число просмотров с прошлым месяцем.
WITH months AS (
    SELECT (%(start)s::date + make_interval(months => i))::date AS month_start
    FROM generate_series(
        0,
        12 * extract(year FROM age(%(end)s::date, %(start)s::date))::int
           + extract(month FROM age(%(end)s::date, %(start)s::date))::int - 1
    ) AS months_offset(i)
), facts AS (
    SELECT * FROM cinema.genre_monthly_facts(%(start)s, %(end)s)
), metrics AS (
    SELECT m.month_start, g.genre_id, g.name AS genre,
           coalesce(f.views_count, 0) AS views_count,
           coalesce(f.viewers_count, 0) AS viewers_count,
           coalesce(f.completed_count, 0) AS completed_count,
           coalesce(f.watched_minutes, 0) AS watched_minutes,
           coalesce(round(100.0 * f.completed_count / nullif(f.views_count, 0), 2), 0) AS completion_percent
    FROM months AS m CROSS JOIN cinema.genres AS g
    LEFT JOIN facts AS f ON f.month_start = m.month_start AND f.genre_id = g.genre_id
), compared AS (
    SELECT metrics.*, lag(views_count) OVER (PARTITION BY genre_id ORDER BY month_start) AS previous_views
    FROM metrics
)
SELECT compared.*, views_count - previous_views AS views_change
FROM compared
ORDER BY month_start, genre, genre_id
