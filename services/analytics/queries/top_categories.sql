-- Число единиц и выручка по категориям с долей каждой категории в окне.
-- Категории берутся из снимка заказа, поэтому последующее переименование в
-- каталоге не переписывает историю.
SELECT
    i.category,
    sum(i.quantity)       AS units,
    sum(i.revenue_minor)  AS revenue_minor,
    round(
        100.0 * sum(i.revenue_minor) / NULLIF(sum(sum(i.revenue_minor)) OVER (), 0),
        1
    )                     AS revenue_share_pct
FROM order_items_fact AS i
JOIN orders_fact AS o USING (order_id)
WHERE o.currency = :currency
  AND o.paid_at >= :since
GROUP BY i.category
ORDER BY revenue_minor DESC;
