"""Run a job's coroutine from a synchronous Celery task."""

from __future__ import annotations

import asyncio
import sys
from collections.abc import Coroutine
from typing import Any


def run_async[T](coro: Coroutine[Any, Any, T]) -> T:
    """``asyncio.run`` on a fresh loop that psycopg's async mode accepts.

    Windows defaults to the proactor loop, which psycopg can't use, so a worker started
    outside Docker on Windows needs the selector loop instead.
    """
    factory = asyncio.SelectorEventLoop if sys.platform == "win32" else None
    return asyncio.run(coro, loop_factory=factory)
