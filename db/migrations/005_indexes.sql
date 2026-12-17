-- Ускоряет поиск фильмов по жанру.
CREATE INDEX movie_genres_by_genre ON cinema.movie_genres (genre_id, movie_id);
-- Ускоряет чтение истории пользователя от новых просмотров к старым.
CREATE INDEX watch_by_user_time ON cinema.watch_history (user_id, watched_at DESC, watch_id DESC);
-- Ускоряет выборку просмотров за заданный период.
CREATE INDEX watch_by_time ON cinema.watch_history (watched_at);
