"""Генератор демо-истории.

Свежеподнятый стек показывает пустую панель — плохое первое впечатление.
Скрипт создаёт каталог, покупателей и несколько месяцев правдоподобных заказов,
чтобы воронка, когорты и графики выручки сразу показывали данные.

Он проходит через те же сервисы, что и API (регистрация, просмотр, добавление в корзину,
оформление, оплата), поэтому каждое событие идёт настоящим путём: outbox -> relay -> RabbitMQ
-> analytics worker -> projections. Единственное, чего не может HTTP и что задаёт скрипт, —
`occurred_at`: историю нужно распределить по месяцам, а не писать в момент запуска.

Запуск внутри контейнера api на пустом магазине:

    docker compose run --rm api python -m scripts.seed_demo
    docker compose run --rm api python -m scripts.seed_demo --months 6 --users 800 --orders 3000

Скрипт отказывается запускаться дважды: он либо дублировал бы пользователей, либо
упирался бы в ограничение уникальности email. Для чистого старта:

    docker compose down -v && docker compose up -d --build

Остатки считаются из плана (проданные единицы + небольшой запас на полке), поэтому
магазин заканчивает с правдоподобным остатком, а не с отрицательным.
"""

import argparse
import asyncio
import random
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFound
from app.db.session import SessionFactory
from app.domains.auth import service as auth
from app.domains.auth.models import User
from app.domains.cart import service as cart
from app.domains.catalog import service as catalog
from app.domains.catalog.models import Product
from app.domains.catalog.schemas import ProductCreate, ProductUpdate
from app.domains.orders import service as orders

# Небольшой каталог с длинным хвостом: несколько бестселлеров и много тихих товаров.
# Вес — относительная популярность, а не цена.
CATALOGUE: tuple[dict[str, object], ...] = (
    {
        "slug": "linen-apron",
        "name": "Linen apron",
        "category": "textiles",
        "price_minor": 4900,
        "weight": 14,
    },
    {
        "slug": "espresso-cup",
        "name": "Espresso cup",
        "category": "ceramics",
        "price_minor": 1299,
        "weight": 18,
    },
    {
        "slug": "pour-over-kettle",
        "name": "Pour-over kettle",
        "category": "kitchen",
        "price_minor": 7900,
        "weight": 9,
    },
    {
        "slug": "chef-knife",
        "name": "Chef knife",
        "category": "kitchen",
        "price_minor": 9800,
        "weight": 6,
    },
    {
        "slug": "cutting-board",
        "name": "Oak cutting board",
        "category": "kitchen",
        "price_minor": 3450,
        "weight": 8,
    },
    {
        "slug": "cotton-towel",
        "name": "Cotton tea towel",
        "category": "textiles",
        "price_minor": 1800,
        "weight": 12,
    },
    {
        "slug": "stoneware-bowl",
        "name": "Stoneware bowl",
        "category": "ceramics",
        "price_minor": 2400,
        "weight": 11,
    },
    {
        "slug": "cast-iron-skillet",
        "name": "Cast-iron skillet",
        "category": "kitchen",
        "price_minor": 8900,
        "weight": 5,
    },
    {
        "slug": "glass-carafe",
        "name": "Glass carafe",
        "category": "glassware",
        "price_minor": 2900,
        "weight": 7,
    },
    {
        "slug": "wool-blanket",
        "name": "Wool blanket",
        "category": "textiles",
        "price_minor": 12900,
        "weight": 3,
    },
    {
        "slug": "candle-amber",
        "name": "Amber candle",
        "category": "home",
        "price_minor": 2600,
        "weight": 10,
    },
    {
        "slug": "ceramic-vase",
        "name": "Ceramic vase",
        "category": "ceramics",
        "price_minor": 4500,
        "weight": 4,
    },
    {
        "slug": "tea-tin",
        "name": "Tea tin",
        "category": "pantry",
        "price_minor": 1550,
        "weight": 9,
    },
    {
        "slug": "olive-oil",
        "name": "Olive oil",
        "category": "pantry",
        "price_minor": 2200,
        "weight": 8,
    },
)

# Доля зарегистрированных пользователей, которые когда-либо оформляли заказ, и доля тех, кто
# создал заказ, но не оплатил его. Обе доли заданы намеренно: воронка, где покупает
# каждый просмотрщик, — не воронка.
BUYER_SHARE = 0.6
UNPAID_SHARE = 0.1
ABANDONED_CART_SHARE = 0.3
PASSWORD = "seed-demo-password"  # noqa: S105 - демо-аккаунты, пароль выводится в консоль


def spec_int(spec: dict[str, object], key: str) -> int:
    value = spec[key]
    if not isinstance(value, int):
        raise TypeError(f"catalogue field {key!r} must be an int, got {type(value).__name__}")
    return value


def spec_str(spec: dict[str, object], key: str) -> str:
    value = spec[key]
    if not isinstance(value, str):
        raise TypeError(f"catalogue field {key!r} must be a str, got {type(value).__name__}")
    return value


ActionKind = Literal["view", "cart", "checkout", "pay"]
PRIORITY: dict[ActionKind, int] = {"view": 0, "cart": 1, "checkout": 2, "pay": 3}


@dataclass(frozen=True)
class Line:
    product: Product
    quantity: int


@dataclass(frozen=True)
class OrderPlan:
    key: int
    user: User
    at: datetime
    cart_at: datetime
    lines: tuple[Line, ...]
    # None означает, что заказ создан и никогда не оплачен: видимый отток.
    pay_at: datetime | None


@dataclass(frozen=True)
class Action:
    at: datetime
    kind: ActionKind
    user: User
    product: Product | None = None
    lines: tuple[Line, ...] = ()
    plan: OrderPlan | None = None


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--months", type=int, default=3, help="history length in months")
    parser.add_argument("--users", type=int, default=400, help="number of registered users")
    parser.add_argument("--orders", type=int, default=1200, help="number of paid orders")
    parser.add_argument(
        "--seed", type=int, default=42, help="random seed, so demos are reproducible"
    )
    parser.add_argument(
        "--password",
        default=PASSWORD,
        help="password for every seed account (default: %(default)s)",
    )
    return parser.parse_args()


def allocate(total: int, weights: list[float]) -> list[int]:
    """Разделить `total` по весам методом наибольших остатков."""
    if total <= 0 or not weights:
        return [0] * len(weights)
    scale = total / sum(weights)
    raw = [weight * scale for weight in weights]
    counts = [int(value) for value in raw]
    remainder = total - sum(counts)
    if remainder:
        order = sorted(range(len(raw)), key=lambda i: raw[i] - counts[i], reverse=True)
        for index in order[:remainder]:
            counts[index] += 1
    return counts


def pick_products(
    rng: random.Random, products: list[Product], weights: list[int], count: int
) -> list[Product]:
    """`count` различных товаров, выбранных без возврата по популярности."""
    pool = list(products)
    pool_weights = list(weights)
    chosen: list[Product] = []
    for _ in range(min(count, len(pool))):
        product = rng.choices(pool, weights=pool_weights, k=1)[0]
        index = pool.index(product)
        pool.pop(index)
        pool_weights.pop(index)
        chosen.append(product)
    return chosen


def pick_lines(rng: random.Random, products: list[Product], weights: list[int]) -> tuple[Line, ...]:
    count = rng.choices([1, 2, 3], weights=[70, 25, 5], k=1)[0]
    lines = []
    for product in pick_products(rng, products, weights, count):
        quantity = rng.choices([1, 2, 3], weights=[80, 17, 3], k=1)[0]
        lines.append(Line(product=product, quantity=quantity))
    return tuple(lines)


def between(rng: random.Random, low: datetime, high: datetime) -> datetime:
    if high <= low:
        return low
    return low + (high - low) * rng.random()


async def ensure_catalogue(session: AsyncSession) -> list[Product]:
    products: list[Product] = []
    for spec in CATALOGUE:
        slug = spec_str(spec, "slug")
        try:
            product = await catalog.get_by_slug_unfiltered(session, slug)
        except NotFound:
            product = await catalog.create_product(
                session,
                ProductCreate(
                    slug=slug,
                    name=spec_str(spec, "name"),
                    category=spec_str(spec, "category"),
                    price_minor=spec_int(spec, "price_minor"),
                    stock=0,
                ),
            )
        products.append(product)
    return products


async def create_users(
    session: AsyncSession,
    rng: random.Random,
    args: argparse.Namespace,
    start: datetime,
    now: datetime,
) -> list[User]:
    users: list[User] = []
    # Все регистрируются в первых 70% интервала, чтобы даже поздние пользователи успевали покупать.
    join_span = (now - start) * 0.7
    for index in range(1, args.users + 1):
        joined = start + join_span * rng.random()
        user = await auth.register(
            session,
            email=f"seed-{index:04d}@example.com",
            password=args.password,
            occurred_at=joined,
        )
        users.append(user)
        if index % 50 == 0:
            print(f"  users: {index}/{args.users}")
    return users


def moment(rng: random.Random, start: datetime, width: timedelta) -> datetime:
    """Момент внутри слота со смещением к выходным.

    Реальные магазины продают неравномерно в течение недели, и плоская линия на
    графике выручки выглядит синтетической. Отбор с отклонением сохраняет недельный
    ритм без отдельной модели: суббота примерно в пять раз вероятнее вторника.
    """
    at = start
    for _ in range(8):
        at = start + width * rng.uniform(0.35, 0.75)
        if at.isoweekday() >= 6 or rng.random() < 0.45:
            break
    return at


def schedule(
    rng: random.Random, user: User, count: int, now: datetime, *, paid: bool
) -> list[tuple[datetime, datetime, datetime | None]]:
    """Выделить каждому заказу свой интервал в жизни пользователя.

    Корзина принадлежит пользователю, а не заказу. Два оформления, пересекающиеся
    по времени, поэтому боролись бы за одну корзину: первое очищает её, второе
    завершается ошибкой. Разбиение интервала на части по заказам сохраняет
    добавление в корзину и оформление одного заказа строго между соседними
    оформлениями.

    Возвращает `(cart_at, checkout_at, paid_at)` для каждого заказа, от старых к новым.
    """
    low = user.created_at + timedelta(days=1)
    if low >= now:
        return []
    width = (now - low) / count
    slots: list[tuple[datetime, datetime, datetime | None]] = []
    for index in range(count):
        start = low + width * index
        at = moment(rng, start, width)
        cart_at = max(start, at - timedelta(minutes=rng.uniform(5, 180)))
        pay_at = min(now, at + timedelta(minutes=rng.uniform(10, 240))) if paid else None
        slots.append((cart_at, at, pay_at))
    return slots


def plan_orders(
    rng: random.Random,
    users: list[User],
    products: list[Product],
    args: argparse.Namespace,
    now: datetime,
) -> tuple[list[OrderPlan], list[User]]:
    weights = [spec_int(spec, "weight") for spec in CATALOGUE]

    buyer_count = max(1, round(len(users) * BUYER_SHARE))
    buyers = rng.sample(users, min(buyer_count, len(users)))
    unpaid_count = max(1, round(len(buyers) * UNPAID_SHARE)) if len(buyers) > 1 else 0
    unpaid = rng.sample(buyers, unpaid_count)
    unpaid_ids = {user.id for user in unpaid}
    paying = [user for user in buyers if user.id not in unpaid_ids][: args.orders]

    counts = allocate(args.orders - len(paying), [rng.lognormvariate(0, 0.5) for _ in paying])
    counts = [count + 1 for count in counts]

    plans: list[OrderPlan] = []

    def add(user: User, cart_at: datetime, at: datetime, pay_at: datetime | None) -> None:
        plans.append(
            OrderPlan(
                key=len(plans),
                user=user,
                at=at,
                cart_at=cart_at,
                lines=pick_lines(rng, products, weights),
                pay_at=pay_at,
            )
        )

    for user, count in zip(paying, counts, strict=True):
        for cart_at, at, pay_at in schedule(rng, user, count, now, paid=True):
            add(user, cart_at, at, pay_at)

    # Несколько заказов, созданных и никогда не оплаченных: шаг 3 > шаг 4 по пользователям.
    for user in unpaid:
        for cart_at, at, _ in schedule(rng, user, rng.randint(1, 2), now, paid=False):
            add(user, cart_at, at, None)

    plans.sort(key=lambda plan: plan.at)
    return plans, buyers


async def set_stock(
    session: AsyncSession, rng: random.Random, products: list[Product], plans: list[OrderPlan]
) -> None:
    units: dict[UUID, int] = {product.id: 0 for product in products}
    for plan in plans:
        for line in plan.lines:
            units[line.product.id] += line.quantity
    for product in products:
        # Единицы, которые демо продаст, плюс запас на полке, чтобы при последнем оформлении
        # ещё был остаток и магазин заканчивал с правдоподобным числом.
        stock = units[product.id] + rng.randint(10, 40)
        await catalog.update_product(session, product.slug, ProductUpdate(stock=stock))


def build_actions(
    rng: random.Random,
    users: list[User],
    products: list[Product],
    plans: list[OrderPlan],
    buyers: list[User],
    now: datetime,
) -> list[Action]:
    weights = [spec_int(spec, "weight") for spec in CATALOGUE]
    actions: list[Action] = []

    # Просмотры делает каждый, покупатель он или нет: шаг 1 — самый широкий.
    for user in users:
        low = user.created_at + timedelta(minutes=5)
        for _ in range(rng.randint(1, 4)):
            actions.append(
                Action(
                    at=between(rng, low, now),
                    kind="view",
                    user=user,
                    product=rng.choices(products, weights=weights, k=1)[0],
                )
            )

    # Непокупатели также могут наполнить корзину и уйти.
    buyer_ids = {user.id for user in buyers}
    for user in users:
        if user.id in buyer_ids or rng.random() >= ABANDONED_CART_SHARE:
            continue
        low = user.created_at + timedelta(minutes=30)
        actions.append(
            Action(
                at=between(rng, low, now),
                kind="cart",
                user=user,
                lines=pick_lines(rng, products, weights),
            )
        )

    for plan in plans:
        low = plan.user.created_at + timedelta(minutes=5)
        view_at = max(low, plan.cart_at - timedelta(minutes=rng.uniform(10, 60 * 48)))
        for line in plan.lines[:2]:
            actions.append(Action(at=view_at, kind="view", user=plan.user, product=line.product))
        actions.append(Action(at=plan.cart_at, kind="cart", user=plan.user, lines=plan.lines))
        actions.append(Action(at=plan.at, kind="checkout", user=plan.user, plan=plan))
        if plan.pay_at is not None:
            actions.append(Action(at=plan.pay_at, kind="pay", user=plan.user, plan=plan))

    actions.sort(key=lambda action: (action.at, PRIORITY[action.kind]))
    return actions


async def run_actions(session: AsyncSession, actions: list[Action]) -> None:
    order_ids: dict[int, UUID] = {}
    for index, action in enumerate(actions, 1):
        if action.kind == "view":
            if action.product is None:
                raise RuntimeError("a view action needs a product")
            await catalog.record_view(
                session,
                action.product,
                user_id=action.user.id,
                occurred_at=action.at,
            )
        elif action.kind == "cart":
            for line in action.lines:
                await cart.add_item(
                    session,
                    action.user.id,
                    product_id=line.product.id,
                    quantity=line.quantity,
                    occurred_at=action.at,
                )
        elif action.kind == "checkout":
            if action.plan is None:
                raise RuntimeError("a checkout action needs an order plan")
            order = await orders.checkout(session, action.user.id, occurred_at=action.at)
            order_ids[action.plan.key] = order.id
        else:
            if action.plan is None:
                raise RuntimeError("a pay action needs an order plan")
            await orders.pay(
                session,
                action.user,
                order_ids[action.plan.key],
                occurred_at=action.at,
            )
        if index % 250 == 0:
            print(f"  actions: {index}/{len(actions)}")


async def seed(args: argparse.Namespace) -> None:
    rng = random.Random(args.seed)  # noqa: S311 - воспроизводимые демо-данные, не безопасность
    now = datetime.now(UTC)
    start = now - timedelta(days=30 * args.months)

    async with SessionFactory() as session:
        already = await session.scalar(
            select(func.count()).select_from(User).where(User.email.like("seed-%@example.com"))
        )
        if already:
            print(
                f"seed_demo: {already} seed users already exist, refusing to duplicate.\n"
                "For a clean slate: docker compose down -v && docker compose up -d --build"
            )
            return

        print("seed_demo: catalogue")
        products = await ensure_catalogue(session)
        print(f"seed_demo: {args.users} users over {args.months} months")
        users = await create_users(session, rng, args, start, now)

        plans, buyers = plan_orders(rng, users, products, args, now)
        await set_stock(session, rng, products, plans)

        actions = build_actions(rng, users, products, plans, buyers, now)
        print(f"seed_demo: {len(actions)} actions, {len(plans)} orders")
        await run_actions(session, actions)

    paid = [plan for plan in plans if plan.pay_at is not None]
    revenue = sum(
        sum(line.product.price_minor * line.quantity for line in plan.lines) for plan in paid
    )
    print(
        f"seed_demo: done. {len(users)} users, {len(paid)} paid + "
        f"{len(plans) - len(paid)} unpaid orders, revenue {revenue / 100:,.2f} EUR.\n"
        f"login: seed-0001@example.com / {args.password}\n"
        "the relay publishes in the background: give the dashboard a minute, then open /dash/"
    )


def main() -> None:
    asyncio.run(seed(parse_args()))


if __name__ == "__main__":
    main()
