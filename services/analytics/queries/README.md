# Dashboard queries

One `.sql` file per metric, loaded by `dashboard/app.py`. Keeping SQL here stops the
dashboard from turning into a pile of f-strings and makes every number reviewable.

| File | Metric |
| --- | --- |
| `funnel.sql` | distinct users per funnel step, share of views and step conversion |
| `summary.sql` | header metrics: orders, revenue, AOV, units, customers |
| `revenue_daily.sql` | revenue per UTC day |
| `aov.sql` | average order value per ISO week |
| `top_categories.sql` | units, revenue and revenue share per category |
| `cohort_ltv.sql` | first-purchase cohorts, cumulative revenue by month index |
| `recent_orders.sql` | newest paid orders, for the pipeline table |
| `pipeline.sql` | raw log size, last event, projected orders |

`funnel.sql` reads `events`, not a projection: a funnel is a session-scoped scan, and a
per-user projection would be rewritten on every event for no gain at this scale. The
steps are counted independently (an unordered funnel), and step 3 is `order.created`:
there is no `checkout.started`, so abandoned checkouts are invisible.

Rules:

1. Money stays in integer minor units; only the dashboard divides by 100.
2. `date_trunc` runs on a `timestamptz` and is converted with `AT TIME ZONE 'UTC'`, then
   cast to `date` — the axis should be a day, not a zero-width timestamp range.
3. Never divide without `NULLIF`; a window with no orders must return rows, not an error.
4. Currency and the time window are bind parameters (`:currency`, `:since`), never
   literals. `:row_limit` is the only place a `LIMIT` is parameterised.
5. Categories and prices come from the order snapshot, not from the current catalogue:
   a later rename must not rewrite history.
