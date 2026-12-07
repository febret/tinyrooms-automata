"""Fleet-wide LLM concurrency semaphore and RPM rate limiter."""

from __future__ import annotations

import asyncio
from collections import deque
from contextlib import asynccontextmanager
import time
from typing import AsyncIterator


class LLMGovernor:
    """Bounds concurrent LLM calls and requests-per-minute across all managed bots."""

    def __init__(self, max_concurrency: int = 4, requests_per_minute: int = 30) -> None:
        self._semaphore = asyncio.Semaphore(max(1, max_concurrency))
        self._rpm = max(1, requests_per_minute)
        self._timestamps: deque[float] = deque()
        self._lock = asyncio.Lock()

    @asynccontextmanager
    async def acquire(self) -> AsyncIterator[None]:
        async with self._semaphore:
            await self._wait_rate_slot()
            yield

    async def _wait_rate_slot(self) -> None:
        while True:
            async with self._lock:
                now = time.monotonic()
                cutoff = now - 60.0
                while self._timestamps and self._timestamps[0] < cutoff:
                    self._timestamps.popleft()
                if len(self._timestamps) < self._rpm:
                    self._timestamps.append(now)
                    return
                wait_for = max(0.1, (self._timestamps[0] + 60.0) - now)
            await asyncio.sleep(wait_for)
