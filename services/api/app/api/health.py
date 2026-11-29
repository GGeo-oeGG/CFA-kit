import logging
from typing import Any

from fastapi import APIRouter, Request, Response, status

from app.core.config import settings
from app.db.session import check_db
from app.events.relay import OutboxRelay, count_unpublished

log = logging.getLogger(__name__)

router = APIRouter(tags=["system"])


@router.get("/health", summary="Liveness probe")
async def health() -> dict[str, str]:
    """Процесс работает. Не обращается к зависимостям: применяется для healthcheck контейнеров."""
    return {"status": "ok", "service": settings.service_name, "version": settings.version}


@router.get("/ready", summary="Readiness probe")
async def ready(request: Request, response: Response) -> dict[str, Any]:
    """Сервис может обслуживать запросы: база данных доступна.

    Состояние брокера лишь сообщается, а не блокирует работу. Отказ брокера не должен
    выводить API из ротации: заказы по-прежнему коммитятся, события ждут в outbox,
    а relay публикует их после восстановления RabbitMQ. Только отказ базы дает 503.
    """
    db_ok = await check_db()
    if not db_ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        log.warning("readiness failed", extra={"database": "unavailable"})

    relay: OutboxRelay | None = getattr(request.app.state, "relay", None)
    if relay is None:
        broker = "disabled"
    elif relay.running and relay.connected:
        broker = "ok"
    else:
        broker = "fail"

    return {
        "status": "ok" if db_ok else "degraded",
        "database": "ok" if db_ok else "fail",
        "broker": broker,
        "outbox_backlog": await count_unpublished() if db_ok else None,
    }
