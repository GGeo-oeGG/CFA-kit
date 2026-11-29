"""События каталога.

`product.viewed` — первый шаг воронки. Он публикуется только для
аутентифицированного пользователя: в магазине пока нет идентификатора анонимной
сессии, а выдумывать его в API было бы нечестно (см. contracts/README.md).
"""

from typing import Any
from uuid import UUID

from app.domains.catalog.models import Product


def product_viewed_payload(product: Product, user_id: UUID) -> dict[str, Any]:
    return {
        "user_id": str(user_id),
        "product_id": str(product.id),
        "slug": product.slug,
        "category": product.category,
        # Равно user_id, пока не появятся анонимные сессии.
        "session_id": str(user_id),
    }
