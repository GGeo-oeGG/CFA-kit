-- Новейшие оплаченные заказы для таблицы «жив ли конвейер» внизу.
SELECT
    paid_at,
    order_id,
    user_id,
    amount_minor,
    currency,
    item_count,
    unit_count
FROM orders_fact
WHERE currency = :currency
ORDER BY paid_at DESC
LIMIT :row_limit;
