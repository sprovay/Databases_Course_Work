CREATE EXTENSION IF NOT EXISTS btree_gist WITH SCHEMA public;
SET LOCAL search_path = cinema, public;

CREATE TABLE users (
    user_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    username varchar(40) NOT NULL UNIQUE CHECK (username ~ '^[a-z][a-z0-9_]{2,39}$'),
    email varchar(254) NOT NULL UNIQUE
        CHECK (email = lower(email) AND email ~ '^[^@[:space:]]+@[^@[:space:]]+[.][^@[:space:]]+$'),
    password_hash text NOT NULL,
    account_role text NOT NULL DEFAULT 'viewer' CHECK (account_role IN ('viewer', 'admin')),
    is_active boolean NOT NULL DEFAULT true,
    registered_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

CREATE TABLE genres (
    genre_id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name varchar(80) NOT NULL UNIQUE CHECK (btrim(name) <> '')
);

CREATE TABLE movies (
    movie_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    title varchar(200) NOT NULL CHECK (btrim(title) <> ''),
    release_year smallint NOT NULL CHECK (release_year BETWEEN 1888 AND 2100),
    duration_minutes smallint NOT NULL CHECK (duration_minutes BETWEEN 1 AND 600),
    age_rating smallint NOT NULL DEFAULT 0 CHECK (age_rating IN (0, 6, 12, 16, 18)),
    description text,
    is_active boolean NOT NULL DEFAULT true,
    UNIQUE (title, release_year)
);

CREATE TABLE movie_genres (
    movie_id bigint REFERENCES movies ON DELETE CASCADE,
    genre_id integer REFERENCES genres ON DELETE RESTRICT,
    PRIMARY KEY (movie_id, genre_id)
);

CREATE TABLE subscription_plans (
    plan_id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name varchar(80) NOT NULL UNIQUE CHECK (btrim(name) <> ''),
    duration_days smallint NOT NULL CHECK (duration_days BETWEEN 1 AND 366),
    max_quality text NOT NULL CHECK (max_quality IN ('HD', 'FULLHD', '4K')),
    is_active boolean NOT NULL DEFAULT true,
    price numeric(10,2) NOT NULL CHECK (price >= 0 AND price < 'Infinity'::numeric)
);

CREATE TABLE subscriptions (
    subscription_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id bigint NOT NULL REFERENCES users ON DELETE RESTRICT,
    plan_id integer NOT NULL REFERENCES subscription_plans ON DELETE RESTRICT,
    start_date date NOT NULL,
    end_date date NOT NULL,
    cancelled_at timestamptz,
    renewed_from bigint REFERENCES subscriptions ON DELETE RESTRICT,
    request_key uuid NOT NULL,
    CONSTRAINT subscription_dates CHECK (isfinite(start_date) AND isfinite(end_date) AND start_date < end_date),
    CONSTRAINT subscription_request_key UNIQUE (user_id, request_key),
    CONSTRAINT subscription_period_no_overlap EXCLUDE USING gist (
        user_id WITH =, daterange(start_date, end_date, '[)') WITH &&
    ) WHERE (cancelled_at IS NULL)
);

CREATE TABLE payments (
    payment_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    subscription_id bigint NOT NULL UNIQUE REFERENCES subscriptions ON DELETE RESTRICT,
    amount numeric(10,2) NOT NULL CHECK (amount >= 0 AND amount < 'Infinity'::numeric),
    paid_at timestamptz NOT NULL CHECK (isfinite(paid_at))
);

CREATE TABLE watch_history (
    watch_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id bigint NOT NULL REFERENCES users ON DELETE RESTRICT,
    movie_id bigint NOT NULL REFERENCES movies ON DELETE RESTRICT,
    watched_at timestamptz NOT NULL DEFAULT clock_timestamp() CHECK (isfinite(watched_at)),
    duration_at_start smallint NOT NULL CHECK (duration_at_start BETWEEN 1 AND 600),
    progress_minutes smallint NOT NULL DEFAULT 0,
    CONSTRAINT watch_progress_range CHECK (progress_minutes BETWEEN 0 AND duration_at_start)
);

CREATE TABLE reviews (
    review_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    watch_id bigint NOT NULL UNIQUE REFERENCES watch_history ON DELETE RESTRICT,
    rating smallint NOT NULL CHECK (rating BETWEEN 1 AND 10),
    review_text text CHECK (length(review_text) <= 4000),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
