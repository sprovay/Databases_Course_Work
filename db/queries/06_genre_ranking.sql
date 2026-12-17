-- Возвращает фильмы с верхних позиций рейтинга завершённых просмотров по выбранному жанру или всем жанрам.
SELECT * FROM cinema.v_genre_movie_ranking
WHERE (%(genre_id)s::int IS NULL OR genre_id = %(genre_id)s) AND place <= %(top)s
ORDER BY genre, place, title, movie_id
LIMIT %(limit)s OFFSET %(offset)s
