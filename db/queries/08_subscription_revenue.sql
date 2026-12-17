-- Считает выручку, новые покупки и продления по тарифам и месяцам.
WITH months AS (
    SELECT (%(start)s::date + make_interval(months => i))::date AS month_start
    FROM generate_series(
        0,
        12 * extract(year FROM age(%(end)s::date, %(start)s::date))::int
           + extract(month FROM age(%(end)s::date, %(start)s::date))::int - 1
    ) AS months_offset(i)
), sales AS (
    SELECT date_trunc('month', p.paid_at AT TIME ZONE 'Europe/Moscow')::date AS month_start,
           s.plan_id, p.amount, s.renewed_from IS NOT NULL AS is_renewal
    FROM cinema.payments AS p
    JOIN cinema.subscriptions AS s USING (subscription_id)
    WHERE p.paid_at >= %(start)s::timestamp AT TIME ZONE 'Europe/Moscow'
      AND p.paid_at < %(end)s::timestamp AT TIME ZONE 'Europe/Moscow'
), grouped AS (
    SELECT month_start, plan_id, count(*) AS sales_count,
           count(*) FILTER (WHERE is_renewal) AS renewal_count, sum(amount) AS revenue
    FROM sales GROUP BY month_start, plan_id
), monthly AS (
    SELECT m.month_start, p.plan_id, p.name AS plan,
           coalesce(g.sales_count, 0) AS sales_count, coalesce(g.renewal_count, 0) AS renewal_count,
           coalesce(g.revenue, 0.00) AS revenue,
           coalesce(round(100.0 * g.renewal_count / nullif(g.sales_count, 0), 2), 0) AS renewal_percent
    FROM months AS m CROSS JOIN cinema.subscription_plans AS p
    LEFT JOIN grouped AS g ON g.month_start = m.month_start AND g.plan_id = p.plan_id
), compared AS (
    SELECT monthly.*, lag(revenue) OVER (PARTITION BY plan_id ORDER BY month_start) AS previous_revenue
    FROM monthly
)
SELECT compared.*, sales_count - renewal_count AS new_sales_count, revenue - previous_revenue AS revenue_change
FROM compared
ORDER BY month_start, plan, plan_id
