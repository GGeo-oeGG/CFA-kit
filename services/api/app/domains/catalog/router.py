from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_optional_user, require_admin
from app.core.pagination import Page
from app.db.session import get_session
from app.domains.auth.models import User
from app.domains.catalog import service
from app.domains.catalog.models import Product
from app.domains.catalog.schemas import (
    ProductCreate,
    ProductRead,
    ProductUpdate,
)

router = APIRouter(prefix="/products", tags=["catalog"])


@router.get("", response_model=Page[ProductRead], summary="Browse the catalogue")
async def list_products(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    category: str | None = None,
    q: str | None = Query(default=None, description="Search by product name"),
    session: AsyncSession = Depends(get_session),
) -> Page[ProductRead]:
    items, total = await service.list_products(
        session, limit=limit, offset=offset, category=category, search=q
    )
    return Page[ProductRead](
        items=[ProductRead.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{slug}", response_model=ProductRead, summary="One product by slug")
async def get_product(
    slug: str,
    user: User | None = Depends(get_optional_user),
    session: AsyncSession = Depends(get_session),
) -> Product:
    product = await service.get_by_slug(session, slug)
    # Шаг 1 воронки. Публичный просмотр работает, но записываются только
    # просмотры аутентифицированных пользователей: анонимного id сессии нет.
    await service.record_view(session, product, user_id=user.id if user else None)
    return product


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=ProductRead,
    summary="Add a product (admin)",
)
async def create_product(
    payload: ProductCreate,
    _: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> Product:
    return await service.create_product(session, payload)


@router.patch(
    "/{slug}",
    response_model=ProductRead,
    summary="Update price, stock or visibility (admin)",
)
async def update_product(
    slug: str,
    payload: ProductUpdate,
    _: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> Product:
    return await service.update_product(session, slug, payload)
