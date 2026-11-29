from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.db.session import get_session
from app.domains.auth.models import User
from app.domains.cart import service
from app.domains.cart.schemas import CartItemAdd, CartItemUpdate, CartRead

router = APIRouter(prefix="/cart", tags=["cart"])


@router.get("", response_model=CartRead, summary="The current user's cart")
async def get_cart(
    user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)
) -> CartRead:
    return await service.get_cart(session, user.id)


@router.post("", response_model=CartRead, summary="Add a product to the cart")
async def add_item(
    payload: CartItemAdd,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> CartRead:
    return await service.add_item(
        session, user.id, product_id=payload.product_id, quantity=payload.quantity
    )


@router.patch("/items/{product_id}", response_model=CartRead, summary="Set line quantity")
async def update_item(
    product_id: UUID,
    payload: CartItemUpdate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> CartRead:
    return await service.update_item(
        session, user.id, product_id=product_id, quantity=payload.quantity
    )


@router.delete(
    "/items/{product_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove a line (idempotent)",
)
async def remove_item(
    product_id: UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> None:
    await service.remove_item(session, user.id, product_id=product_id)
