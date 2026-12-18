-- Возвращает страницу каталога с фильтрами по году, жанру и доступности.
WITH page AS (
    SELECT m.*
    FROM cinema.movies AS m
    WHERE (m.is_active OR %(include_archived)s)
      AND (%(year_from)s::int IS NULL OR m.release_year >= %(year_from)s)
      AND (%(year_to)s::int IS NULL OR m.release_year <= %(year_to)s)
      AND (%(genre_id)s::int IS NULL OR EXISTS (
          SELECT 1 FROM cinema.movie_genres AS mg
          WHERE mg.movie_id = m.movie_id AND mg.genre_id = %(genre_id)s
      ))
    ORDER BY {sort}
    LIMIT %(limit)s OFFSET %(offset)s
)
SELECT m.*, coalesce(g.genres, ARRAY[]::text[]) AS genres
FROM page AS m
LEFT JOIN LATERAL (
    SELECT array_agg(g.name::text ORDER BY g.name) AS genres
    FROM cinema.movie_genres AS mg JOIN cinema.genres AS g USING (genre_id)
    WHERE mg.movie_id = m.movie_id
) AS g ON true
ORDER BY {sort}
