SET LOCAL search_path = cinema, public;

-- Объединяет просмотры с названиями фильмов, признаком завершения и рецензиями.
CREATE VIEW v_watch_operations AS
SELECT w.watch_id, w.user_id, w.movie_id, m.title, w.watched_at,
       w.progress_minutes, w.duration_at_start,
       w.progress_minutes = w.duration_at_start AS is_completed,
       r.review_id, r.rating, r.review_text
FROM watch_history AS w
JOIN movies AS m USING (movie_id)
LEFT JOIN reviews AS r USING (watch_id);

-- Ранжирует фильмы внутри жанра по числу завершённых просмотров.
CREATE VIEW v_genre_movie_ranking AS
WITH movie_stats AS (
    SELECT m.movie_id, m.title, count(w.watch_id) AS views_count,
           count(w.watch_id) FILTER (WHERE w.progress_minutes = w.duration_at_start) AS completed_count
    FROM movies AS m
    LEFT JOIN watch_history AS w USING (movie_id)
    GROUP BY m.movie_id
)
SELECT g.genre_id, g.name AS genre, s.movie_id, s.title, s.views_count, s.completed_count,
       dense_rank() OVER (PARTITION BY g.genre_id ORDER BY s.completed_count DESC) AS place
FROM movie_stats AS s
JOIN movie_genres AS mg USING (movie_id)
JOIN genres AS g USING (genre_id);

-- Считает просмотры, зрителей, завершения и минуты по жанрам.
CREATE FUNCTION genre_monthly_facts(p_from date, p_to date)
RETURNS TABLE (
    month_start date, genre_id integer, views_count bigint, viewers_count bigint,
    completed_count bigint, watched_minutes bigint
)
LANGUAGE sql STABLE AS $$
    SELECT date_trunc('month', w.watched_at AT TIME ZONE 'Europe/Moscow')::date AS month_start,
           mg.genre_id, count(*), count(DISTINCT w.user_id),
           count(*) FILTER (WHERE w.progress_minutes = w.duration_at_start),
           sum(w.progress_minutes)
    FROM cinema.watch_history AS w
    JOIN cinema.movie_genres AS mg USING (movie_id)
    WHERE (p_from IS NULL OR w.watched_at >= p_from::timestamp AT TIME ZONE 'Europe/Moscow')
      AND (p_to IS NULL OR w.watched_at < p_to::timestamp AT TIME ZONE 'Europe/Moscow')
    GROUP BY 1, 2
$$;

-- Сохраняет рассчитанную статистику за всё время.
CREATE MATERIALIZED VIEW mv_genre_monthly_stats AS
SELECT * FROM genre_monthly_facts(NULL, NULL);

CREATE UNIQUE INDEX mv_genre_monthly_stats_key
ON mv_genre_monthly_stats (month_start, genre_id);

CREATE TABLE report_refresh (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    refreshed_at timestamptz NOT NULL
);

INSERT INTO report_refresh (refreshed_at) VALUES (clock_timestamp());

-- Обновляет витрину и возвращает отметку времени завершения.
CREATE FUNCTION refresh_genre_summary() RETURNS timestamptz
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, cinema, pg_temp
AS $$
DECLARE
    finished_at timestamptz;
BEGIN
    PERFORM 1 FROM report_refresh WHERE singleton FOR UPDATE;
    REFRESH MATERIALIZED VIEW CONCURRENTLY mv_genre_monthly_stats;
    UPDATE report_refresh SET refreshed_at = clock_timestamp()
    WHERE singleton RETURNING refreshed_at INTO finished_at;
    RETURN finished_at;
END;
$$;
