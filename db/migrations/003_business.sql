SET LOCAL search_path = cinema, public;

CREATE TABLE audit_log (
    audit_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    entity text NOT NULL,
    entity_id bigint NOT NULL,
    operation text NOT NULL CHECK (operation IN ('INSERT', 'UPDATE', 'DELETE')),
    changed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    actor_db name NOT NULL DEFAULT session_user,
    old_data jsonb,
    new_data jsonb
);

CREATE FUNCTION audit_change() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, cinema, pg_temp
AS $$
DECLARE
    before_row jsonb;
    after_row jsonb;
BEGIN
    IF TG_OP <> 'INSERT' THEN
        before_row := to_jsonb(OLD);
    END IF;
    IF TG_OP <> 'DELETE' THEN
        after_row := to_jsonb(NEW);
    END IF;
    INSERT INTO audit_log (entity, entity_id, operation, old_data, new_data)
    VALUES (TG_TABLE_NAME, (coalesce(after_row, before_row) ->> TG_ARGV[0])::bigint,
            TG_OP, before_row, after_row);
    RETURN NULL;
END;
$$;

CREATE TRIGGER subscriptions_audit
AFTER INSERT OR UPDATE OR DELETE ON subscriptions
FOR EACH ROW EXECUTE FUNCTION audit_change('subscription_id');

CREATE TRIGGER prices_audit
AFTER INSERT OR UPDATE OR DELETE ON plan_price_versions
FOR EACH ROW EXECUTE FUNCTION audit_change('price_version_id');

CREATE FUNCTION guard_watch() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, cinema, pg_temp
AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        SELECT duration_minutes INTO STRICT NEW.duration_at_start
        FROM movies WHERE movie_id = NEW.movie_id FOR SHARE;
    ELSE
        IF ROW(NEW.user_id, NEW.movie_id, NEW.watched_at, NEW.duration_at_start)
            IS DISTINCT FROM ROW(OLD.user_id, OLD.movie_id, OLD.watched_at, OLD.duration_at_start)
        THEN
            RAISE EXCEPTION 'Поля начатого просмотра неизменяемы' USING ERRCODE = '23514';
        END IF;
        IF NEW.progress_minutes < OLD.progress_minutes THEN
            RAISE EXCEPTION 'Прогресс просмотра не может уменьшаться' USING ERRCODE = '23514';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER watch_integrity
BEFORE INSERT OR UPDATE ON watch_history
FOR EACH ROW EXECUTE FUNCTION guard_watch();

CREATE FUNCTION guard_review() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, cinema, pg_temp
AS $$
DECLARE
    watch watch_history%ROWTYPE;
BEGIN
    SELECT * INTO STRICT watch FROM watch_history WHERE watch_id = NEW.watch_id FOR UPDATE;
    IF watch.progress_minutes <> watch.duration_at_start THEN
        RAISE EXCEPTION 'Рецензия разрешена после завершения просмотра' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER review_integrity
BEFORE INSERT OR UPDATE OF watch_id ON reviews
FOR EACH ROW EXECUTE FUNCTION guard_review();

CREATE FUNCTION create_plan(p_name text, p_days smallint, p_quality text, p_amount numeric)
RETURNS subscription_plans
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, cinema, pg_temp
AS $$
DECLARE
    plan subscription_plans%ROWTYPE;
BEGIN
    INSERT INTO subscription_plans (name, duration_days, max_quality)
    VALUES (p_name, p_days, p_quality) RETURNING * INTO plan;

    INSERT INTO plan_price_versions (plan_id, amount, valid_from)
    VALUES (plan.plan_id, p_amount, clock_timestamp());

    RETURN plan;
END;
$$;

CREATE FUNCTION change_plan_price(p_plan integer, p_amount numeric, p_effective_at timestamptz)
RETURNS plan_price_versions
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, cinema, pg_temp
AS $$
DECLARE
    previous plan_price_versions%ROWTYPE;
    new_price plan_price_versions%ROWTYPE;
    current_time_at_lock timestamptz;
BEGIN
    PERFORM 1 FROM subscription_plans WHERE plan_id = p_plan FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Тариф не найден' USING ERRCODE = 'P0002';
    END IF;

    current_time_at_lock := clock_timestamp();
    p_effective_at := coalesce(p_effective_at, current_time_at_lock);
    IF p_effective_at < current_time_at_lock THEN
        RAISE EXCEPTION 'Новая цена должна вступать в силу сейчас или в будущем'
            USING ERRCODE = '22023';
    END IF;

    SELECT * INTO STRICT previous
    FROM plan_price_versions WHERE plan_id = p_plan AND valid_to IS NULL;

    IF p_effective_at <= previous.valid_from THEN
        RAISE EXCEPTION 'Дата должна быть позже начала последней версии цены'
            USING ERRCODE = 'P1001';
    END IF;

    UPDATE plan_price_versions SET valid_to = p_effective_at
    WHERE price_version_id = previous.price_version_id;
    INSERT INTO plan_price_versions (plan_id, amount, valid_from)
    VALUES (p_plan, p_amount, p_effective_at)
    RETURNING * INTO new_price;
    RETURN new_price;
END;
$$;

CREATE FUNCTION purchase_subscription(
    p_user bigint, p_plan integer, p_key uuid, p_renew boolean,
    p_at timestamptz DEFAULT NULL
)
RETURNS TABLE (
    subscription_id bigint, plan_id integer, start_date date, end_date date,
    renewed_from bigint, payment_id bigint, amount numeric, paid_at timestamptz
)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, cinema, pg_temp
AS $$
DECLARE
    plan subscription_plans%ROWTYPE;
    existing subscriptions%ROWTYPE;
    prior subscriptions%ROWTYPE;
    purchase_at timestamptz;
    local_day date;
    start_on date;
    end_on date;
    charge numeric(10,2);
BEGIN
    PERFORM 1 FROM users WHERE user_id = p_user AND is_active FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Активная учётная запись не найдена' USING ERRCODE = 'P0002';
    END IF;

    SELECT * INTO existing FROM subscriptions AS s
    WHERE s.user_id = p_user AND s.request_key = p_key;

    IF FOUND THEN
        IF existing.plan_id IS DISTINCT FROM p_plan
            OR (existing.renewed_from IS NOT NULL) IS DISTINCT FROM p_renew
        THEN
            RAISE EXCEPTION 'Ключ уже использован с другими параметрами' USING ERRCODE = 'P1001';
        END IF;
    ELSE
        SELECT * INTO plan FROM subscription_plans AS sp
        WHERE sp.plan_id = p_plan AND sp.is_active FOR SHARE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Доступный тариф не найден' USING ERRCODE = 'P0002';
        END IF;

        purchase_at := coalesce(p_at, clock_timestamp());
        local_day := (purchase_at AT TIME ZONE 'Europe/Moscow')::date;
        start_on := local_day;

        IF p_renew THEN
            SELECT s.* INTO prior
            FROM subscriptions AS s JOIN payments AS pay USING (subscription_id)
            WHERE s.user_id = p_user AND s.cancelled_at IS NULL
              AND daterange(s.start_date, s.end_date, '[)') @> local_day
              AND pay.paid_at <= purchase_at;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'Для продления нужна действующая подписка' USING ERRCODE = 'P1001';
            END IF;
            start_on := prior.end_date;
        END IF;

        end_on := start_on + plan.duration_days;
        IF EXISTS (
            SELECT 1 FROM subscriptions AS s
            WHERE s.user_id = p_user AND s.cancelled_at IS NULL
              AND daterange(s.start_date, s.end_date, '[)') && daterange(start_on, end_on, '[)')
        ) THEN
            RAISE EXCEPTION 'Период пересекается с другой подпиской' USING ERRCODE = 'P1001';
        END IF;

        SELECT pv.amount INTO charge FROM plan_price_versions AS pv
        WHERE pv.plan_id = p_plan AND tstzrange(pv.valid_from, pv.valid_to, '[)') @> purchase_at;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Цена тарифа на момент покупки отсутствует' USING ERRCODE = 'P1001';
        END IF;

        INSERT INTO subscriptions (user_id, plan_id, start_date, end_date, renewed_from, request_key)
        VALUES (p_user, p_plan, start_on, end_on, prior.subscription_id, p_key)
        RETURNING * INTO existing;

        INSERT INTO payments (subscription_id, amount, paid_at)
        VALUES (existing.subscription_id, charge, purchase_at);
    END IF;

    RETURN QUERY
    SELECT existing.subscription_id, existing.plan_id, existing.start_date, existing.end_date,
           existing.renewed_from, pay.payment_id, pay.amount, pay.paid_at
    FROM payments AS pay WHERE pay.subscription_id = existing.subscription_id;
END;
$$;

CREATE FUNCTION start_watch(p_user bigint, p_movie bigint, p_at timestamptz DEFAULT NULL)
RETURNS watch_history
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, cinema, pg_temp
AS $$
DECLARE
    started watch_history%ROWTYPE;
    at_time timestamptz;
    local_day date;
BEGIN
    PERFORM 1 FROM users WHERE user_id = p_user AND is_active FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Активная учётная запись не найдена' USING ERRCODE = 'P0002';
    END IF;
    PERFORM 1 FROM movies WHERE movie_id = p_movie AND is_active FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Доступный фильм не найден' USING ERRCODE = 'P0002';
    END IF;

    at_time := coalesce(p_at, clock_timestamp());
    local_day := (at_time AT TIME ZONE 'Europe/Moscow')::date;
    IF NOT EXISTS (
        SELECT 1 FROM subscriptions AS s JOIN payments AS pay USING (subscription_id)
        WHERE s.user_id = p_user AND s.cancelled_at IS NULL
          AND daterange(s.start_date, s.end_date, '[)') @> local_day AND pay.paid_at <= at_time
    ) THEN
        RAISE EXCEPTION 'Для начала просмотра нужна действующая подписка' USING ERRCODE = 'P1002';
    END IF;

    INSERT INTO watch_history (user_id, movie_id, watched_at)
    VALUES (p_user, p_movie, at_time) RETURNING * INTO started;
    RETURN started;
END;
$$;

CREATE FUNCTION save_progress(p_user bigint, p_watch bigint, p_minutes smallint)
RETURNS watch_history
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, cinema, pg_temp
AS $$
DECLARE
    watch watch_history%ROWTYPE;
BEGIN
    SELECT * INTO watch FROM watch_history
    WHERE watch_id = p_watch AND user_id = p_user FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Просмотр не найден' USING ERRCODE = 'P0002';
    END IF;
    IF p_minutes < 0 OR p_minutes > watch.duration_at_start THEN
        RAISE EXCEPTION 'Прогресс выходит за границы длительности фильма' USING ERRCODE = '22023';
    END IF;
    IF p_minutes > watch.progress_minutes THEN
        UPDATE watch_history SET progress_minutes = p_minutes WHERE watch_id = p_watch
        RETURNING * INTO watch;
    END IF;
    RETURN watch;
END;
$$;

CREATE FUNCTION finish_with_review(p_user bigint, p_watch bigint, p_rating smallint, p_text text)
RETURNS reviews
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, cinema, pg_temp
AS $$
DECLARE
    review reviews%ROWTYPE;
BEGIN
    UPDATE watch_history SET progress_minutes = duration_at_start
    WHERE watch_id = p_watch AND user_id = p_user;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Просмотр не найден' USING ERRCODE = 'P0002';
    END IF;

    INSERT INTO reviews (watch_id, rating, review_text)
    VALUES (p_watch, p_rating, p_text) RETURNING * INTO review;
    RETURN review;
END;
$$;

CREATE TABLE demo_load (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    profile text NOT NULL CHECK (profile IN ('demo', 'benchmark')),
    anchor date NOT NULL,
    usernames text[] NOT NULL,
    views_count integer NOT NULL CHECK (views_count > 0)
);
