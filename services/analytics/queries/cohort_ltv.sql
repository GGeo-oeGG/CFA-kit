-- Месячные когорты первых покупок, накопительная выручка по номеру месяца.
--
-- Это когорты *первых покупок*, а не регистрации: `user.registered` уже пишется
-- в сырой лог, но дашборд пока группирует по первой оплате.
-- Номер месяца 0 — это сам месяц когорты.
WITH first_paid AS (
    SELECT
        user_id,
        date_trunc('month', min(paid_at)) AS cohort_month
    FROM orders_fact
    WHERE currency = :currency
    GROUP BY user_id
),
cohort_orders AS (
    SELECT
        f.cohort_month,
        o.user_id,
        date_trunc('month', o.paid_at) AS order_month,
        o.amount_minor
    FROM orders_fact AS o
    JOIN first_paid AS f USING (user_id)
    WHERE o.currency = :currency
)
SELECT
    cohort_month,
    (EXTRACT(YEAR FROM order_month) - EXTRACT(YEAR FROM cohort_month)) * 12
        + (EXTRACT(MONTH FROM order_month) - EXTRACT(MONTH FROM cohort_month)) AS month_index,
    count(DISTINCT user_id) AS customers,
    sum(amount_minor)       AS revenue_minor
FROM cohort_orders
GROUP BY 1, 2
ORDER BY 1, 2;
