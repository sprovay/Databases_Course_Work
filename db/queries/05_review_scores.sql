-- Считает число рецензий и среднюю оценку фильма, затем отбирает фильмы по обоим порогам.
SELECT m.movie_id, m.title, count(*) AS reviews_count, round(avg(r.rating), 2) AS average_rating
FROM cinema.reviews AS r
JOIN cinema.watch_history AS w USING (watch_id)
JOIN cinema.movies AS m USING (movie_id)
GROUP BY m.movie_id
HAVING count(*) >= %(min_count)s AND avg(r.rating) >= %(min_rating)s
ORDER BY average_rating DESC, reviews_count DESC, m.movie_id
LIMIT %(limit)s OFFSET %(offset)s
