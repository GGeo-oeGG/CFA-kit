from uuid import UUID

from pydantic import BaseModel, Field


class CartItemAdd(BaseModel):
    product_id: UUID
    quantity: int = Field(default=1, ge=1, le=99)


class CartItemUpdate(BaseModel):
    quantity: int = Field(ge=1, le=99)


class CartLine(BaseModel):
    product_id: UUID
    slug: str
    name: str
    quantity: int
    unit_price_minor: int
    line_total_minor: int


class CartRead(BaseModel):
    items: list[CartLine]
    total_minor: int
    currency: str | None = Field(default=None, description="Null while the cart is empty")
