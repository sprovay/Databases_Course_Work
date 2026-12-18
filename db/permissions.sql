-- postgress - миграции и служебные операции
-- cinema_api - api-handles
-- cinema_refresh - обновление mv
REVOKE ALL ON SCHEMA cinema FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA cinema FROM PUBLIC;
GRANT USAGE ON SCHEMA cinema TO cinema_api, cinema_refresh;

GRANT SELECT ON cinema.users, cinema.movies, cinema.genres, cinema.movie_genres,
    cinema.subscription_plans, cinema.plan_price_versions, cinema.subscriptions,
    cinema.payments, cinema.watch_history, cinema.reviews, cinema.audit_log,
    cinema.v_watch_operations, cinema.v_genre_movie_ranking,
    cinema.mv_genre_monthly_stats, cinema.report_refresh TO cinema_api;

GRANT INSERT (username, email, password_hash), UPDATE (email, is_active), DELETE
    ON cinema.users TO cinema_api;
GRANT INSERT, UPDATE, DELETE ON cinema.movies, cinema.genres, cinema.movie_genres TO cinema_api;
GRANT UPDATE (name, duration_days, max_quality, is_active), DELETE
    ON cinema.subscription_plans TO cinema_api;
GRANT UPDATE (rating, review_text), DELETE ON cinema.reviews TO cinema_api;

GRANT EXECUTE ON FUNCTION
    cinema.create_plan(text, smallint, text, numeric),
    cinema.change_plan_price(integer, numeric, timestamptz),
    cinema.purchase_subscription(bigint, integer, uuid, boolean, timestamptz),
    cinema.start_watch(bigint, bigint, timestamptz),
    cinema.save_progress(bigint, bigint, smallint),
    cinema.finish_with_review(bigint, bigint, smallint, text),
    cinema.genre_monthly_facts(date, date)
TO cinema_api;

GRANT SELECT ON cinema.report_refresh TO cinema_refresh;
GRANT EXECUTE ON FUNCTION cinema.refresh_genre_summary() TO cinema_refresh;
