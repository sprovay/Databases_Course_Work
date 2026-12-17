-- Читает сохранённую статистику по жанрам за период и время её последнего обновления.
WITH snapshot_rows AS (
    SELECT ms.month_start, ms.genre_id, g.name AS genre, ms.views_count, ms.viewers_count,
           ms.completed_count, ms.watched_minutes,
           round(100.0 * ms.completed_count / nullif(ms.views_count, 0), 2) AS completion_percent
    FROM cinema.mv_genre_monthly_stats AS ms
    JOIN cinema.genres AS g USING (genre_id)
    WHERE ms.month_start >= %(start)s AND ms.month_start < %(end)s
)
SELECT refreshed_at, (
    SELECT coalesce(jsonb_agg(to_jsonb(s) ORDER BY s.month_start, s.genre, s.genre_id), '[]'::jsonb)
    FROM snapshot_rows AS s
) AS items
FROM cinema.report_refresh
