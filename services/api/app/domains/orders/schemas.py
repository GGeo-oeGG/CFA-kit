from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.domains.orders.models import OrderStatus


class OrderItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    product_id: UUID
    product_name: str
    category: str
    quantity: int
    unit_price_minor: int


class OrderRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    status: OrderStatus
    total_minor: int
    currency: str
    created_at: datetime
    paid_at: datetime | None
    items: list[OrderItemRead]
