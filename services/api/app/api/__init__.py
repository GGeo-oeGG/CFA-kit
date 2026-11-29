"""HTTP-слой. По одному роутеру на домен; только связка, без бизнес-логики."""

from fastapi import APIRouter

from app.api.health import router as health_router
from app.domains.auth.router import router as auth_router
from app.domains.cart.router import router as cart_router
from app.domains.catalog.router import router as catalog_router
from app.domains.orders.router import router as orders_router

api_router = APIRouter()
api_router.include_router(health_router)
api_router.include_router(auth_router)
api_router.include_router(catalog_router)
api_router.include_router(cart_router)
api_router.include_router(orders_router)

__all__ = ["api_router"]
