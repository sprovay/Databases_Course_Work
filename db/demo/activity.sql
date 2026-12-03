CREATE TEMP TABLE demo_plans ON COMMIT DROP AS
WITH plans AS (
    INSERT INTO cinema.subscription_plans (name, duration_days, max_quality)
    VALUES ('Вечер', 30, 'HD'), ('Семейный экран', 30, 'FULLHD'), ('Премьера', 30, '4K')
    RETURNING plan_id, max_quality
)
SELECT plan_id, row_number() OVER (ORDER BY plan_id)::int AS ordinal,
       CASE max_quality WHEN 'HD' THEN 249.00 WHEN 'FULLHD' THEN 449.00 ELSE 649.00 END AS amount
FROM plans;

INSERT INTO cinema.plan_price_versions (plan_id, amount, valid_from, valid_to)
SELECT plan_id, amount - 50, (anchor - 30 * periods)::timestamp AT TIME ZONE 'Europe/Moscow',
       (anchor - 30 * (periods / 2))::timestamp AT TIME ZONE 'Europe/Moscow'
FROM demo_plans CROSS JOIN demo_parameters
UNION ALL
SELECT plan_id, amount, (anchor - 30 * (periods / 2))::timestamp AT TIME ZONE 'Europe/Moscow', NULL
FROM demo_plans CROSS JOIN demo_parameters;

CREATE TEMP TABLE demo_subscriptions ON COMMIT DROP AS
WITH criteria AS (
    SELECT u.user_id, u.ordinal, i.period,
           anchor - 30 * (periods - i.period) AS start_on,
           u.ordinal = 2 AND i.period = 0 AS cancelled
    FROM demo_parameters
    CROSS JOIN LATERAL unnest(user_ids) WITH ORDINALITY AS u(user_id, ordinal)
    CROSS JOIN LATERAL generate_series(0, periods - 1) AS i(period)
), inserted AS (
    INSERT INTO cinema.subscriptions (user_id, plan_id, start_date, end_date, cancelled_at, request_key)
    SELECT c.user_id, p.plan_id, c.start_on, c.start_on + 30,
           CASE WHEN cancelled THEN (start_on + 25)::timestamp AT TIME ZONE 'Europe/Moscow' END,
           md5('cinema-demo/' || c.user_id || '/' || c.start_on)::uuid
    FROM criteria AS c JOIN demo_plans AS p ON p.ordinal = 1 + (c.ordinal + c.period) % 3
    ORDER BY c.user_id, c.start_on
    RETURNING subscription_id, user_id, plan_id, start_date, end_date, cancelled_at
)
SELECT * FROM inserted;

WITH links AS (
    SELECT subscription_id, lag(subscription_id) OVER by_user AS previous,
           lag(cancelled_at) OVER by_user AS previous_cancelled
    FROM demo_subscriptions
    WINDOW by_user AS (PARTITION BY user_id ORDER BY start_date)
)
UPDATE cinema.subscriptions AS s SET renewed_from = links.previous
FROM links
WHERE s.subscription_id = links.subscription_id
  AND links.previous IS NOT NULL AND links.previous_cancelled IS NULL;

WITH charges AS (
    SELECT subscription_id, plan_id,
           (start_date - CASE WHEN renewed_from IS NULL THEN 0 ELSE 1 END)::timestamp
               AT TIME ZONE 'Europe/Moscow' AS paid_at
    FROM cinema.subscriptions
    JOIN demo_subscriptions USING (subscription_id, plan_id, start_date)
)
INSERT INTO cinema.payments (subscription_id, amount, paid_at)
SELECT s.subscription_id, p.amount, s.paid_at
FROM charges AS s JOIN cinema.plan_price_versions AS p
  ON p.plan_id = s.plan_id AND tstzrange(p.valid_from, p.valid_to, '[)') @> s.paid_at;

CREATE TEMP TABLE demo_watches ON COMMIT DROP AS
WITH user_periods AS (
    SELECT array_agg(subscription_id ORDER BY subscription_id) AS ids
    FROM demo_subscriptions WHERE cancelled_at IS NULL
), films AS (
    SELECT array_agg(movie_id ORDER BY movie_id) AS ids
    FROM cinema.movies WHERE is_active AND title <> 'Ночная переправа'
), samples AS (
    SELECT n, sub.ids[1 + (hashint4(n)::bigint + 2147483648) % cardinality(sub.ids)] AS subscription_id,
           mov.ids[1 + (hashint4(n + 987632)::bigint + 2147483648) %
               CASE WHEN n % 4 = 0 THEN least(12, cardinality(mov.ids)) ELSE cardinality(mov.ids) END] AS movie_id
    FROM demo_parameters CROSS JOIN generate_series(1, views) AS src(n)
    CROSS JOIN user_periods AS sub CROSS JOIN films AS mov
), inserted AS (
    INSERT INTO cinema.watch_history (user_id, movie_id, watched_at, progress_minutes)
    SELECT s.user_id, t.movie_id, (s.start_date::timestamp AT TIME ZONE 'Europe/Moscow')
               + ((hashint4(t.n + 44031)::bigint + 2147483648) % (30 * 86400)) * interval '1 second',
           CASE t.n % 8 WHEN 0 THEN 0 WHEN 2 THEN m.duration_minutes / 3
                WHEN 4 THEN m.duration_minutes * 3 / 4 ELSE m.duration_minutes END
    FROM samples AS t JOIN demo_subscriptions AS s USING (subscription_id)
    JOIN cinema.movies AS m USING (movie_id) ORDER BY t.n
    RETURNING watch_id, watched_at, duration_at_start, progress_minutes
)
SELECT * FROM inserted;

INSERT INTO cinema.reviews (watch_id, rating, review_text, created_at)
SELECT watch_id, (5 + watch_id % 6)::smallint,
       (ARRAY['Понравился темп повествования.', 'Отдельно отмечу работу оператора.',
              'После просмотра хочется обсудить концовку.', 'Хорошая подборка музыки.'])[1 + watch_id % 4],
       watched_at + interval '2 hours'
FROM demo_watches WHERE progress_minutes = duration_at_start AND watch_id % 13 = 0;
