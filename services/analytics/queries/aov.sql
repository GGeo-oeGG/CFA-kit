-- Средний чек по неделям ISO. NULLIF не даёт неделе без заказов делить на ноль,
-- если окно когда-либо начнётся в середине недели.
SELECT
    (date_trunc('week', paid_at) AT TIME ZONE 'UTC')::date AS week,
    count(*)                                              AS orders,
    (sum(amount_minor) / NULLIF(count(*), 0))::bigint      AS aov_minor
FROM orders_fact
WHERE currency = :currency
  AND paid_at >= :since
GROUP BY 1
ORDER BY 1;
