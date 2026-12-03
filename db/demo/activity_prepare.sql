CREATE TEMP TABLE demo_parameters (
    anchor date NOT NULL,
    periods integer NOT NULL,
    views integer NOT NULL,
    user_ids bigint[] NOT NULL
) ON COMMIT DROP;
