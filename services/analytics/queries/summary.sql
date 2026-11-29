-- Заголовочные метрики для одной валюты и одного окна.
-- Деньги остаются в целых младших единицах; форматирование — задача дашборда.
SELECT
    count(*)                              AS orders,
    coalesce(sum(amount_minor), 0)        AS revenue_minor,
    coalesce(round(avg(amount_minor)), 0)::bigint AS aov_minor,
    coalesce(sum(unit_count), 0)          AS units,
    count(DISTINCT user_id)               AS customers
FROM orders_fact
WHERE currency = :currency
  AND paid_at >= :since;
