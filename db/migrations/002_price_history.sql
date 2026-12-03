SET LOCAL search_path = cinema, public;

CREATE TABLE plan_price_versions (
    price_version_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    plan_id integer NOT NULL REFERENCES subscription_plans ON DELETE CASCADE,
    amount numeric(10,2) NOT NULL CHECK (amount >= 0 AND amount < 'Infinity'::numeric),
    valid_from timestamptz NOT NULL CHECK (isfinite(valid_from)),
    valid_to timestamptz CHECK (valid_to IS NULL OR (isfinite(valid_to) AND valid_from < valid_to)),
    CONSTRAINT plan_price_no_overlap EXCLUDE USING gist (
        plan_id WITH =, tstzrange(valid_from, valid_to, '[)') WITH &&
    )
);

INSERT INTO plan_price_versions (plan_id, amount, valid_from)
SELECT plan_id, price, transaction_timestamp()
FROM subscription_plans;

ALTER TABLE subscription_plans DROP COLUMN price;
