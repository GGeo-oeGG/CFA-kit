"""События корзины. `cart.item_added` — шаг 2 воронки."""

from typing import Any
from uuid import UUID

from app.domains.catalog.models import Product


def cart_item_added_payload(*, user_id: UUID, product: Product, quantity: int) -> dict[str, Any]:
    """`quantity` — то, что добавил этот запрос, а не итоговое количество позиции.

    Воронке нужно лишь "этот пользователь дошёл до корзины"; хранить правдивое
    добавленное количество дешевле, чем объяснять число с изменившимся смыслом.
    """
    return {
        "user_id": str(user_id),
        "product_id": str(product.id),
        "quantity": quantity,
        "unit_price_minor": product.price_minor,
        "currency": product.currency,
        # Равно user_id, пока не появятся анонимные сессии.
        "session_id": str(user_id),
    }
