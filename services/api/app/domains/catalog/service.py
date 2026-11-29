"""Сервис каталога.

Корзина и заказы используют публичные функции ниже, а не обращаются к таблице
`products` напрямую: резервирование остатков — инвариант каталога, поэтому
оно реализовано здесь.
"""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.errors import Conflict, NotFound
from app.domains.catalog.events import product_viewed_payload
from app.domains.catalog.models import Product
from app.domains.catalog.schemas import ProductCreate, ProductUpdate
from app.events.outbox import enqueue


@dataclass(frozen=True)
class StockLine:
    """Снимок цены и остатка, снятый под блокировкой строки при оформлении."""

    product_id: UUID
    name: str
    category: str
    quantity: int
    unit_price_minor: int
    currency: str


async def list_products(
    session: AsyncSession,
    *,
    limit: int,
    offset: int,
    category: str | None = None,
    search: str | None = None,
) -> tuple[list[Product], int]:
    filters: list[ColumnElement[bool]] = [Product.is_active.is_(True)]
    if category:
        filters.append(Product.category == category)
    if search:
        filters.append(Product.name.ilike(f"%{search}%"))

    total = await session.scalar(select(func.count()).select_from(Product).where(*filters)) or 0
    stmt = (
        select(Product)
        .where(*filters)
        .order_by(Product.name, Product.id)
        .limit(limit)
        .offset(offset)
    )
    items = list((await session.scalars(stmt)).all())
    return items, total


async def get_by_slug(session: AsyncSession, slug: str) -> Product:
    product = await get_by_slug_unfiltered(session, slug)
    if not product.is_active:
        raise NotFound(f"product {slug!r} not found")
    return product


async def get_by_slug_unfiltered(session: AsyncSession, slug: str) -> Product:
    """Поиск для админки: неактивные товары должны оставаться редактируемыми."""
    product = await session.scalar(select(Product).where(Product.slug == slug))
    if product is None:
        raise NotFound(f"product {slug!r} not found")
    return product


async def get_product(session: AsyncSession, product_id: UUID) -> Product:
    product = await session.get(Product, product_id)
    if product is None or not product.is_active:
        raise NotFound(f"product {product_id} not found")
    return product


async def get_products(session: AsyncSession, product_ids: list[UUID]) -> dict[UUID, Product]:
    """Поиск без фильтров для чтения существующих ссылок (позиции корзины, история)."""
    if not product_ids:
        return {}
    products = await session.scalars(select(Product).where(Product.id.in_(product_ids)))
    return {product.id: product for product in products.all()}


async def record_view(
    session: AsyncSession,
    product: Product,
    *,
    user_id: UUID | None,
    occurred_at: datetime | None = None,
) -> None:
    """Пишет `product.viewed` для аутентифицированного пользователя и коммитит.

    GET, который пишет, намерен: событие *и есть* запись. Оно делит транзакцию
    запроса и коммитится до ответа, поэтому воронка не увидит просмотр, который
    база забыла. Анонимные просмотры пропускаются: пока нет идентификатора
    сессии, к которому можно привязать анонимный просмотр.
    """
    if user_id is None:
        return
    enqueue(
        session,
        "product.viewed",
        product_viewed_payload(product, user_id),
        occurred_at=occurred_at,
    )
    await session.commit()


async def create_product(session: AsyncSession, payload: ProductCreate) -> Product:
    if await session.scalar(select(Product.id).where(Product.slug == payload.slug)):
        raise Conflict(f"product with slug {payload.slug!r} already exists")
    product = Product(
        **payload.model_dump(exclude={"currency"}),
        currency=payload.currency or settings.base_currency,
    )
    session.add(product)
    await session.commit()
    return product


async def update_product(session: AsyncSession, slug: str, payload: ProductUpdate) -> Product:
    product = await get_by_slug_unfiltered(session, slug)
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(product, field, value)
    await session.commit()
    return product


async def reserve_stock(session: AsyncSession, quantities: dict[UUID, int]) -> list[StockLine]:
    """Блокирует запрошенные товары, проверяет и уменьшает остатки.

    Строки блокируются в порядке id, чтобы два параллельных оформления с
    общими товарами не вызвали взаимоблокировку. `Conflict` без изменений
    при недоступной позиции оставляет транзакцию вызывающего пригодной для 409.
    """
    if not quantities:
        raise Conflict("cart is empty")

    stmt = select(Product).where(Product.id.in_(quantities)).order_by(Product.id).with_for_update()
    products = {product.id: product for product in (await session.scalars(stmt)).all()}

    currency: str | None = None
    lines: list[StockLine] = []
    for product_id, quantity in quantities.items():
        product = products.get(product_id)
        if product is None or not product.is_active:
            raise Conflict(f"product {product_id} is no longer available")
        if product.stock < quantity:
            raise Conflict(f"not enough stock for {product.slug!r}")
        if currency is None:
            currency = product.currency
        elif product.currency != currency:
            raise Conflict("a single order cannot mix currencies")

        lines.append(
            StockLine(
                product_id=product.id,
                name=product.name,
                category=product.category,
                quantity=quantity,
                unit_price_minor=product.price_minor,
                currency=product.currency,
            )
        )

    for line in lines:
        products[line.product_id].stock -= line.quantity
    return lines
