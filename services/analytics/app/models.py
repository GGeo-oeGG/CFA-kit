"""Таблицы аналитики: сырой лог событий и построенные из него проекции.

Воркер создаёт эту схему при запуске (`app.db.ensure_schema`). В продакшене
использовались бы миграции; ограничение аналитики одним воркером — осознанный
компромисс, описанный в README, а не скрытый.

Две таблицы намеренно похожи:

* `processed_events` — журнал дедупликации. Он нужен, чтобы распознать
  повторную доставку; его можно очищать после периода хранения в брокере.
* `events` — неизменяемый сырой лог. Он делает проекции перестраиваемыми:
  проигрывание читает эту таблицу, а не брокер.

Проекции — upsert по бизнес-идентификатору (`order_id`), поэтому повторное
проигрывание лога сходится к тем же строкам, не удваивая выручку.
"""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import BigInteger, DateTime, ForeignKey, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class ProcessedEvent(Base):
    """Журнал дедупликации: одна строка на `event_id`, вставляется до ack сообщения.

    Доставка at-least-once, поэтому одно сообщение может прийти дважды. Первичный
    ключ делает вторую вставку холостой. Строка дедупликации, сырое событие и
    запись проекции идут в одной транзакции, поэтому не могут разойтись.
    """

    __tablename__ = "processed_events"

    event_id: Mapped[UUID] = mapped_column(primary_key=True)
    event_type: Mapped[str] = mapped_column(String(100))
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    processed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Event(Base):
    """Неизменяемый сырой лог событий, пишется в одной транзакции со строкой дедупликации.

    Проигрывание читает эту таблицу. Хранение payload позволяет построить новую
    проекцию из истории, не прося магазин повторно отправлять события и не
    полагаясь на то, что брокер ещё их хранит.
    """

    __tablename__ = "events"

    event_id: Mapped[UUID] = mapped_column(primary_key=True)
    event_type: Mapped[str] = mapped_column(String(100), index=True)
    schema_version: Mapped[int]
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    producer: Mapped[str] = mapped_column(String(100))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class OrderFact(Base):
    """Одна строка на оплаченный заказ. `order.paid` — пока единственное событие с выручкой."""

    __tablename__ = "orders_fact"

    order_id: Mapped[UUID] = mapped_column(primary_key=True)
    user_id: Mapped[UUID] = mapped_column(index=True)
    # Когда произошёл факт (`occurred_at`), а не когда его увидел воркер.
    paid_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    amount_minor: Mapped[int] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(String(3))
    # Число строк и общее число единиц денормализованы: они нужны каждому
    # запросу дашборда и не меняются после оплаты заказа.
    item_count: Mapped[int]
    unit_count: Mapped[int]
    # Происхождение: какое событие создало строку; полезно при ошибке в проекции.
    event_id: Mapped[UUID]
    projected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class OrderItemFact(Base):
    """Одна строка на позицию заказа с категорией на момент оформления.

    Составной ключ делает проигрывание upsert: одна и та же строка, записанная
    дважды, остаётся одной. Товары снимаются снимком, поэтому последующее
    переименование категории не переписывает историю.
    """

    __tablename__ = "order_items_fact"

    order_id: Mapped[UUID] = mapped_column(
        ForeignKey("orders_fact.order_id", ondelete="CASCADE"), primary_key=True
    )
    product_id: Mapped[UUID] = mapped_column(primary_key=True)
    category: Mapped[str] = mapped_column(String(80), index=True)
    quantity: Mapped[int]
    unit_price_minor: Mapped[int] = mapped_column(BigInteger)
    revenue_minor: Mapped[int] = mapped_column(BigInteger)
