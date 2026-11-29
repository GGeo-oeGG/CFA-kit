-- Состояние конвейера: сколько сырой истории существует и что из неё спроецировано.
SELECT
    (SELECT count(*) FROM events)          AS raw_events,
    (SELECT max(received_at) FROM events)  AS last_received_at,
    (SELECT count(*) FROM orders_fact)     AS projected_orders;
