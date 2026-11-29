"""Перестроить все проекции из сырого лога событий.

Лог — источник истины; проекции производные. Запуск после ошибки в проекции
или после добавления новой проигрывает историю заново, вместо того чтобы просить
магазин повторно отправить события или надеяться, что брокер ещё их хранит.

Запуск: python -m app.rebuild   (или `make analytics-rebuild`)
"""

import asyncio
import logging

from app.config import settings
from app.db import SessionFactory, engine
from app.projections import rebuild

logging.basicConfig(
    level=settings.log_level,
    format="%(asctime)s %(levelname)-8s %(name)s %(message)s",
)
log = logging.getLogger("analytics.rebuild")


async def main() -> None:
    stats = await rebuild(SessionFactory)
    await engine.dispose()
    print(
        f"replayed {stats.events} events: {stats.projected} projected, "
        f"{stats.ignored} ignored, {stats.skipped} skipped"
    )


if __name__ == "__main__":
    asyncio.run(main())
