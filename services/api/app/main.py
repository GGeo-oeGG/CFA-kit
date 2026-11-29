import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api import api_router
from app.core.config import settings
from app.core.errors import register_error_handlers
from app.db.session import SessionFactory
from app.events.relay import OutboxRelay

log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    relay: OutboxRelay | None = None
    if settings.outbox_relay_enabled:
        relay = OutboxRelay(
            SessionFactory,
            amqp_url=settings.rabbitmq_url,
            batch_size=settings.outbox_relay_batch_size,
            poll_interval=settings.outbox_relay_poll_interval,
            retry_interval=settings.outbox_relay_retry_interval,
        )
        relay.start()
        log.info("outbox relay started", extra={"batch_size": settings.outbox_relay_batch_size})
    else:
        log.warning("outbox relay is disabled; events will accumulate unpublished")

    # /ready сообщает состояние relay, не завися от глобальной переменной уровня модуля.
    app.state.relay = relay

    log.info("api started", extra={"environment": settings.environment})
    try:
        yield
    finally:
        if relay is not None:
            # Остановить после того, как сервер перестанет принимать запросы: текущий пакет
            # завершится, затем закроется соединение с брокером.
            await relay.stop()
        log.info("api stopped")


def create_app() -> FastAPI:
    app = FastAPI(
        title="CFA kit API",
        version=settings.version,
        lifespan=lifespan,
        description=(
            "Sales, catalogue and users for the CFA kit demo store. "
            "Analytics lives in a different service and a different database."
        ),
        swagger_ui_parameters={"defaultModelsExpandDepth": -1},
    )

    register_error_handlers(app)

    if settings.cors_origins:
        from fastapi.middleware.cors import CORSMiddleware

        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    app.include_router(api_router)
    return app


app = create_app()
