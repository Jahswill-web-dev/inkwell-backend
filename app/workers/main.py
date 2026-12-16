from __future__ import annotations

import asyncio
import logging
import sys

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.infrastructure.database.session import create_engine, create_session_factory
from app.modules.growth.runner import process_growth
from app.workers.seo_audit import process_next

logger = logging.getLogger(__name__)


async def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    engine = create_engine(settings)
    factory = create_session_factory(engine)
    try:
        while True:
            try:
                growth = await process_growth(factory, settings)
            except Exception:
                logger.exception("Growth worker polling failed")
                growth = False
            try:
                processed = await process_next(factory, settings) or growth
            except Exception:
                logger.exception("Audit worker polling failed")
                processed = False
            if not processed:
                await asyncio.sleep(3)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    if sys.platform == "win32":
        with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
            runner.run(main())
    else:
        asyncio.run(main())
