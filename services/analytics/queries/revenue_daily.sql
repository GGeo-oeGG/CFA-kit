-- Выручка по дням UTC. `date_trunc` для timestamptz следует часовому поясу
-- сессии, поэтому значение явно переводится в UTC, а не доверяется контейнеру.
SELECT
    (date_trunc('day', paid_at) AT TIME ZONE 'UTC')::date AS day,
    count(*)                                             AS orders,
    sum(amount_minor)                                    AS revenue_minor
FROM orders_fact
WHERE currency = :currency
  AND paid_at >= :since
GROUP BY 1
ORDER BY 1;
