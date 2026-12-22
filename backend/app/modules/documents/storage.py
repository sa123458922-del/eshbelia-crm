"""Where uploaded bytes live (PLAN.md §6 default 7).

``Storage`` is the seam: today a directory on a Docker volume, later any S3-compatible bucket,
without touching the services. Keys are opaque (``2026/12/<uuid>.pdf``) and never derived from
the user's filename, so a name can't escape the storage root.
"""

from __future__ import annotations

import asyncio
import os
import re
from pathlib import Path
from typing import Protocol

from app.core.config import get_settings

_KEY = re.compile(r"^[0-9]{4}/[0-9]{2}/[0-9a-f-]{36}\.[a-z0-9]{2,5}$")


class Storage(Protocol):
    async def save(self, key: str, data: bytes) -> None: ...
    async def read(self, key: str) -> bytes: ...


class LocalStorage:
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).resolve()

    def _path(self, key: str) -> Path:
        if not _KEY.fullmatch(key):
            msg = f"invalid storage key: {key!r}"
            raise ValueError(msg)
        return self.root / key

    async def save(self, key: str, data: bytes) -> None:
        path = self._path(key)

        def write() -> None:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(path.suffix + ".part")
            tmp.write_bytes(data)
            os.replace(tmp, path)  # never leave a half-written file under the real key

        await asyncio.to_thread(write)

    async def read(self, key: str) -> bytes:
        return await asyncio.to_thread(self._path(key).read_bytes)


_storage: Storage | None = None


def get_storage() -> Storage:
    global _storage  # noqa: PLW0603
    if _storage is None:
        _storage = LocalStorage(get_settings().storage_dir)
    return _storage


def set_storage(storage: Storage | None) -> None:
    """Tests swap in a temporary directory."""
    global _storage  # noqa: PLW0603
    _storage = storage
