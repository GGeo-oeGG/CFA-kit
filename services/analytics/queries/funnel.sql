-- Воронка оформления заказа по сырому логу событий.
--
-- Шаги считаются по пользователям независимо: пользователь, добавивший в корзину
-- без просмотра внутри окна, всё равно учитывается на шаге 2. Это обычная
-- неупорядоченная воронка, и именно её честно поддерживают события A1.
-- `checkout.started` не существует, поэтому брошенные оформления невидимы;
-- шаг 3 — «заказ создан», а не «оформление открыто».
--
-- Запрос намеренно читает `events`, а не проекцию: воронка — это сканирование
-- в рамках сессии, а проекция на каждого пользователя переписывалась бы при
-- каждом событии без выгоды в масштабе демо.
WITH funnel_steps AS (
    SELECT * FROM (VALUES
        (1, 'product.viewed'),
        (2, 'cart.item_added'),
        (3, 'order.created'),
        (4, 'order.paid')
    ) AS steps(step, event_type)
),
counts AS (
    SELECT
        event_type,
        count(DISTINCT payload->>'user_id') AS users
    FROM events
    WHERE occurred_at >= :since
      AND event_type IN ('product.viewed', 'cart.item_added', 'order.created', 'order.paid')
      AND payload->>'user_id' IS NOT NULL
    GROUP BY event_type
)
SELECT
    s.step,
    s.event_type,
    coalesce(c.users, 0) AS users,
    -- Доля от вершины воронки: 100% для шага 1, если на нём есть пользователи.
    -- `first_value` вместо `max` намеренно: воронка неупорядочена, поэтому
    -- поздний шаг может превысить число просмотров, и «доля от просмотров»
    -- всё равно должна делиться на просмотры.
    round(
        100.0 * coalesce(c.users, 0)
        / NULLIF(first_value(coalesce(c.users, 0)) OVER (ORDER BY s.step), 0),
        1
    ) AS share_of_views_pct,
    -- Конверсия с предыдущего шага; NULL, если предыдущий шаг пуст.
    round(
        100.0 * coalesce(c.users, 0)
        / NULLIF(lag(coalesce(c.users, 0)) OVER (ORDER BY s.step), 0),
        1
    ) AS step_conversion_pct
FROM funnel_steps AS s
LEFT JOIN counts AS c USING (event_type)
ORDER BY s.step;
