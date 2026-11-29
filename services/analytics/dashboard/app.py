"""Дашборд Streamlit. Читает только базу аналитики, но не базу магазина.

SQL лежит в `queries/*.sql`; этот файл отвечает за компоновку и подключения.
Все числа берутся из проекций, которые воркер построил из сырого лога событий,
поэтому дашборду не нужен доступ ни к базе магазина, ни к брокеру.

4-й этап покрывает то, что поддерживает `order.paid`: выручку, AOV, категории
и когорты первых покупок. Воронка оформления требует событий, ещё запланированных
(`product.viewed`, `cart.item_added`, `checkout.started`), поэтому не имитируется.
"""

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st
from sqlalchemy import create_engine, text

QUERIES = Path(__file__).resolve().parent.parent / "queries"
BASE_CURRENCY = os.environ.get("BASE_CURRENCY", "EUR")
WINDOWS = {"Last 30 days": 30, "Last 90 days": 90, "Last 365 days": 365, "All time": None}
STEP_LABELS = {
    "product.viewed": "1 · product viewed",
    "cart.item_added": "2 · added to cart",
    "order.created": "3 · order created",
    "order.paid": "4 · order paid",
}

st.set_page_config(page_title="CFA kit · analytics", page_icon="📊", layout="wide")


def _sync_url() -> str:
    # воркер использует asyncpg; дашборд синхронный и подключается ролью
    # только для чтения, поэтому эта переменная отделена от переменной воркера.
    url = os.environ.get("ANALYTICS_DASHBOARD_URL") or os.environ["ANALYTICS_DATABASE_URL"]
    return url.replace("+asyncpg", "+psycopg")


@st.cache_resource
def engine():  # type: ignore[no-untyped-def]
    return create_engine(_sync_url(), pool_pre_ping=True, pool_size=5)


def query(name: str, **params: object) -> pd.DataFrame:
    """Выполнить один файл из `queries/`. Имя — литерал, никогда не ввод пользователя."""
    with engine().connect() as conn:
        return pd.read_sql(text((QUERIES / name).read_text(encoding="utf-8")), conn, params=params)


def money(minor: float | int) -> str:
    return f"{int(minor) / 100:,.2f} {BASE_CURRENCY}"


def empty_state(what: str) -> None:
    st.info(
        f"No {what} yet. Pay an order through the shop: the API writes `order.paid` "
        "to the outbox, the relay publishes it, and the worker projects it here."
    )


st.title("CFA kit · analytics")
st.caption(
    "Projections built by the analytics worker from the event log. "
    "The shop database is not reachable from this service by design."
)

with st.sidebar:
    st.subheader("Health")
    try:
        # Проверка живости, а не метрика, поэтому она не лежит в queries/.
        with engine().connect() as conn:
            conn.execute(text("SELECT 1"))
        st.success("analytics database: reachable")
    except Exception as exc:  # noqa: BLE001 - намеренно показывается пользователю
        st.error(f"analytics database: {exc.__class__.__name__}")
        st.stop()
    st.caption("Read-only role; the shop database is not reachable by design.")

    st.subheader("Window")
    window = st.selectbox("Range", list(WINDOWS), index=1)
    days = WINDOWS[window]
    since = (
        datetime(1970, 1, 1, tzinfo=UTC)
        if days is None
        else datetime.now(UTC) - timedelta(days=days)
    )
    st.caption(f"currency: {BASE_CURRENCY} · from {since:%Y-%m-%d}")

    st.subheader("Pipeline")
    try:
        pipeline = query("pipeline.sql").iloc[0]
        st.metric("Events in raw log", int(pipeline["raw_events"]))
        st.metric("Projected orders", int(pipeline["projected_orders"]))
        if pd.notna(pipeline["last_received_at"]):
            st.caption(f"last event: {pipeline['last_received_at']:%Y-%m-%d %H:%M:%S} UTC")
        else:
            st.caption("no events yet")
        st.caption("`make analytics-rebuild` replays the log into the projections.")
    except Exception as exc:  # noqa: BLE001 - воркер мог ещё не создать схему
        st.caption(f"pipeline tables: {exc.__class__.__name__}")

summary = query("summary.sql", currency=BASE_CURRENCY, since=since).iloc[0]
funnel = query("funnel.sql", since=since)
funnel_users = int(funnel["users"].sum())

columns = st.columns(4)
columns[0].metric("Revenue", money(summary["revenue_minor"]))
columns[1].metric("Paid orders", f"{int(summary['orders']):,}")
columns[2].metric("Average order value", money(summary["aov_minor"]))
columns[3].metric("Units sold", f"{int(summary['units']):,}")

if int(summary["orders"]) == 0 and funnel_users == 0:
    empty_state("orders or funnel events in this window")
    st.stop()

funnel_tab, revenue_tab, categories_tab, cohorts_tab, orders_tab = st.tabs(
    ["Funnel", "Revenue", "Categories", "Cohorts & LTV", "Orders"]
)

with funnel_tab:
    st.caption(
        "Distinct authenticated users per step. Steps are counted independently, so a "
        "user who added to cart without a view in the window still counts at step 2. "
        "There is no `checkout.started` event: abandoned checkouts are invisible, and "
        "step 3 means the order was created, not that the customer opened checkout."
    )
    if funnel_users == 0:
        empty_state("funnel events in this window")
    else:
        funnel["step_label"] = funnel["event_type"].map(STEP_LABELS).fillna(funnel["event_type"])
        figure = px.funnel(funnel, x="users", y="step_label", title="Checkout funnel")
        figure.update_layout(height=340, margin={"l": 0, "r": 0, "t": 40, "b": 0})
        st.plotly_chart(figure, width="stretch")
        st.dataframe(
            funnel[
                ["step", "step_label", "users", "share_of_views_pct", "step_conversion_pct"]
            ].rename(
                columns={
                    "step": "#",
                    "step_label": "step",
                    "users": "users",
                    "share_of_views_pct": "of views (%)",
                    "step_conversion_pct": "from previous (%)",
                }
            ),
            hide_index=True,
            width="stretch",
        )

with revenue_tab:
    daily = query("revenue_daily.sql", currency=BASE_CURRENCY, since=since)
    if daily.empty:
        # События воронки без оплаченного заказа — допустимое состояние, поэтому
        # эта вкладка должна деградировать, а не падать на пустом DataFrame.
        empty_state("paid orders in this window")
    else:
        # Категориальная ось не даёт однодневному окну отрисоваться как диапазон
        # дат нулевой ширины с субсекундными делениями.
        daily["day"] = pd.to_datetime(daily["day"]).dt.strftime("%Y-%m-%d")
        daily["revenue"] = daily["revenue_minor"] / 100
        figure = px.bar(
            daily,
            x="day",
            y="revenue",
            labels={"day": "", "revenue": BASE_CURRENCY},
            title="Revenue per day (UTC)",
        )
        figure.update_layout(height=320, margin={"l": 0, "r": 0, "t": 40, "b": 0})
        # Plotly автоматически распознаёт ISO-строки как даты; категориальная ось
        # не даёт однодневному окну схлопнуться в диапазон нулевой ширины.
        figure.update_xaxes(type="category")
        st.plotly_chart(figure, width="stretch")

        weekly = query("aov.sql", currency=BASE_CURRENCY, since=since)
        weekly["week"] = pd.to_datetime(weekly["week"]).dt.strftime("%Y-%m-%d")
        weekly["aov"] = weekly["aov_minor"] / 100
        figure = px.line(
            weekly,
            x="week",
            y="aov",
            markers=True,
            labels={"week": "", "aov": BASE_CURRENCY},
            title="Average order value per week",
        )
        figure.update_layout(height=300, margin={"l": 0, "r": 0, "t": 40, "b": 0})
        figure.update_xaxes(type="category")
        st.plotly_chart(figure, width="stretch")

with categories_tab:
    categories = query("top_categories.sql", currency=BASE_CURRENCY, since=since)
    if categories.empty:
        empty_state("category revenue in this window")
    else:
        categories["revenue"] = categories["revenue_minor"] / 100
        figure = px.bar(
            categories,
            x="revenue",
            y="category",
            orientation="h",
            labels={"revenue": BASE_CURRENCY, "category": ""},
            title="Revenue by category",
        )
        figure.update_layout(height=340, margin={"l": 0, "r": 0, "t": 40, "b": 0})
        st.plotly_chart(figure, width="stretch")
        st.dataframe(
            categories[["category", "units", "revenue", "revenue_share_pct"]].rename(
                columns={"revenue": f"revenue ({BASE_CURRENCY})", "revenue_share_pct": "share (%)"}
            ),
            hide_index=True,
            width="stretch",
        )

with cohorts_tab:
    st.caption(
        "First-purchase cohorts: the first paid order defines the cohort, so a later "
        "`user.registered` event cannot move a customer between cohorts. Registration "
        "cohorts are the next step — the events are already in the raw log."
    )
    cohorts = query("cohort_ltv.sql", currency=BASE_CURRENCY, since=since)
    if cohorts.empty:
        empty_state("repeat-purchase history")
    else:
        cohorts["cohort"] = pd.to_datetime(cohorts["cohort_month"]).dt.strftime("%Y-%m")
        pivot = cohorts.pivot_table(
            index="cohort",
            columns="month_index",
            values="revenue_minor",
            aggfunc="sum",
            fill_value=0,
        ).cumsum(axis=1)
        pivot = pivot / 100
        figure = px.imshow(
            pivot,
            text_auto=".0f",
            aspect="auto",
            labels={"x": "months since first order", "y": "cohort", "color": BASE_CURRENCY},
            title="Cumulative revenue by cohort",
        )
        figure.update_layout(height=380, margin={"l": 0, "r": 0, "t": 40, "b": 0})
        # По той же причине, что и для графиков выручки: одну когорту/месяц
        # нельзя отображать как растянутый диапазон дат.
        figure.update_xaxes(type="category")
        figure.update_yaxes(type="category")
        st.plotly_chart(figure, width="stretch")

with orders_tab:
    orders = query("recent_orders.sql", currency=BASE_CURRENCY, row_limit=25)
    orders["paid_at"] = pd.to_datetime(orders["paid_at"]).dt.strftime("%Y-%m-%d %H:%M")
    orders["amount"] = orders["amount_minor"].map(money)
    st.dataframe(
        orders[["paid_at", "order_id", "user_id", "amount", "item_count", "unit_count"]],
        hide_index=True,
        width="stretch",
    )
    st.caption(
        "`order_id` is the projection key: replaying the same event updates this row "
        "instead of adding a second one."
    )
