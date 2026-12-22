"""Demo data loader (Sadat City projects, Arabic names, EGP prices).

Filled in as modules land; Phase 11 completes it. Run with ``make seed`` or
``python -m scripts.seed`` inside the API container.
"""

from __future__ import annotations

import asyncio

from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger


async def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level, json=settings.log_json)
    get_logger(__name__).info("seed_nothing_to_do", reason="no domain tables yet (phase 0)")


if __name__ == "__main__":
    asyncio.run(main())
