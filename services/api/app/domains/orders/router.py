from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.db.session import get_session
from app.domains.auth.models import User
from app.domains.orders import service
from app.domains.orders.models import Order
from app.domains.orders.schemas import OrderRead

router = APIRouter(prefix="/orders", tags=["orders"])


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=OrderRead,
    summary="Turn the cart into an order (reserves stock)",
)
async def checkout(
    user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)
) -> Order:
    return await service.checkout(session, user.id)


@router.get("", response_model=list[OrderRead], summary="Orders visible to the caller")
async def list_orders(
    user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)
) -> list[Order]:
    return await service.list_orders(session, user)


@router.get("/{order_id}", response_model=OrderRead, summary="One order")
async def get_order(
    order_id: UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> Order:
    return await service.get_order(session, user, order_id)


@router.post(
    "/{order_id}/pay",
    response_model=OrderRead,
    summary="Mock payment: marks the order paid and enqueues order.paid",
)
async def pay(
    order_id: UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> Order:
    return await service.pay(session, user, order_id)
