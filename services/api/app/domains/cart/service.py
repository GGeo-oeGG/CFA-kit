"""Сервис корзины.

В корзине хранятся только ссылки на товары и количества. Цены берутся
из каталога при каждом чтении, остатки резервируются только при оформлении —
исчезновение товара со склада не изменит молча то, что уже видит покупатель.
"""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict, NotFound
from app.domains.cart.events import cart_item_added_payload
from app.domains.cart.models import Cart, CartItem
from app.domains.cart.schemas import CartLine, CartRead
from app.domains.catalog import service as catalog
from app.events.outbox import enqueue


@dataclass(frozen=True)
class CheckoutLine:
    """Что нужно оформлению из корзины: какой товар и в каком количестве.

    Без цены: оформление берёт цену под блокировкой из каталога, поэтому
    покупатель платит сумму, актуальную на момент покупки.
    """

    product_id: UUID
    quantity: int


async def get_checkout_lines(session: AsyncSession, user_id: UUID) -> list[CheckoutLine]:
    """Читает корзину для оформления заказа.

    Намеренно не управляет транзакцией: сервис заказов вызывает это в своей
    транзакции и коммитит один раз, поэтому неудачное оформление сохраняет корзину.
    """
    cart = await session.scalar(select(Cart).where(Cart.user_id == user_id))
    if cart is None:
        return []
    items = (
        await session.scalars(
            select(CartItem).where(CartItem.cart_id == cart.id).order_by(CartItem.product_id)
        )
    ).all()
    return [CheckoutLine(product_id=item.product_id, quantity=item.quantity) for item in items]


async def clear(session: AsyncSession, user_id: UUID) -> None:
    """Очищает корзину. Не коммитит: коммит — в ответственности вызывающего."""
    cart = await session.scalar(select(Cart).where(Cart.user_id == user_id))
    if cart is None:
        return
    await session.execute(delete(CartItem).where(CartItem.cart_id == cart.id))


async def get_or_create_cart(session: AsyncSession, user_id: UUID) -> Cart:
    # `ON CONFLICT DO NOTHING` + `SELECT` обрабатывает два первых запроса от
    # одного пользователя в гонке, без отката транзакции при IntegrityError.
    await session.execute(
        pg_insert(Cart)
        .values(user_id=user_id)
        .on_conflict_do_nothing(index_elements=[Cart.user_id])
    )
    cart = await session.scalar(select(Cart).where(Cart.user_id == user_id))
    if cart is None:  # pragma: no cover - только если строка исчезла между запросами
        raise Conflict("could not create a cart")
    return cart


async def get_cart(session: AsyncSession, user_id: UUID) -> CartRead:
    cart = await get_or_create_cart(session, user_id)
    rows = (
        await session.execute(
            select(CartItem).where(CartItem.cart_id == cart.id).order_by(CartItem.product_id)
        )
    ).scalars()
    items = list(rows)
    products = await catalog.get_products(session, [item.product_id for item in items])

    lines: list[CartLine] = []
    total = 0
    for item in items:
        product = products[item.product_id]
        line_total = product.price_minor * item.quantity
        total += line_total
        lines.append(
            CartLine(
                product_id=product.id,
                slug=product.slug,
                name=product.name,
                quantity=item.quantity,
                unit_price_minor=product.price_minor,
                line_total_minor=line_total,
            )
        )
    lines.sort(key=lambda line: line.name)
    currency = products[lines[0].product_id].currency if lines else None
    return CartRead(items=lines, total_minor=total, currency=currency)


async def add_item(
    session: AsyncSession,
    user_id: UUID,
    *,
    product_id: UUID,
    quantity: int,
    occurred_at: datetime | None = None,
) -> CartRead:
    cart = await get_or_create_cart(session, user_id)
    product = await catalog.get_product(session, product_id)

    existing = await session.scalar(
        select(CartItem).where(CartItem.cart_id == cart.id, CartItem.product_id == product_id)
    )
    wanted = quantity + (existing.quantity if existing else 0)
    if wanted > product.stock:
        raise Conflict(f"only {product.stock} item(s) of {product.slug!r} in stock")

    cart_currency = await _cart_currency(session, cart.id)
    if cart_currency is not None and cart_currency != product.currency:
        raise Conflict("a cart cannot mix currencies")

    if existing is None:
        session.add(CartItem(cart_id=cart.id, product_id=product_id, quantity=quantity))
    else:
        existing.quantity = wanted
    # Шаг 2 воронки, в той же транзакции, что и изменение корзины: неудачная
    # запись не должна оставлять факт "пользователь добавил товар в корзину".
    enqueue(
        session,
        "cart.item_added",
        cart_item_added_payload(user_id=user_id, product=product, quantity=quantity),
        occurred_at=occurred_at,
    )
    await session.commit()
    return await get_cart(session, user_id)


async def update_item(
    session: AsyncSession, user_id: UUID, *, product_id: UUID, quantity: int
) -> CartRead:
    cart = await get_or_create_cart(session, user_id)
    item = await session.scalar(
        select(CartItem).where(CartItem.cart_id == cart.id, CartItem.product_id == product_id)
    )
    if item is None:
        raise NotFound("product is not in the cart")

    product = await catalog.get_product(session, product_id)
    if quantity > product.stock:
        raise Conflict(f"only {product.stock} item(s) of {product.slug!r} in stock")

    item.quantity = quantity
    await session.commit()
    return await get_cart(session, user_id)


async def remove_item(session: AsyncSession, user_id: UUID, *, product_id: UUID) -> None:
    cart = await get_or_create_cart(session, user_id)
    await session.execute(
        delete(CartItem).where(CartItem.cart_id == cart.id, CartItem.product_id == product_id)
    )
    await session.commit()


async def _cart_currency(session: AsyncSession, cart_id: UUID) -> str | None:
    items = (await session.scalars(select(CartItem).where(CartItem.cart_id == cart_id))).all()
    products = await catalog.get_products(session, [item.product_id for item in items])
    currencies = {product.currency for product in products.values()}
    return currencies.pop() if currencies else None
