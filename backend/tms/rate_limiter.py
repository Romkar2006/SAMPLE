"""Async token-bucket rate limiter to stay safely under the TMS 30 req/min limit."""

from __future__ import annotations

import asyncio
import time


class TokenBucketRateLimiter:
    """Shared async token-bucket rate limiter."""

    def __init__(self, max_per_minute: int = 28) -> None:
        self.capacity = max(1, max_per_minute)
        self.tokens = float(self.capacity)
        self.refill_rate = self.capacity / 60.0  # tokens per second
        self.last_refill = time.monotonic()
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        """Wait until at least 1 token is available, then consume it."""
        while True:
            async with self._lock:
                now = time.monotonic()
                elapsed = now - self.last_refill
                self.tokens = min(self.capacity, self.tokens + elapsed * self.refill_rate)
                self.last_refill = now
                if self.tokens >= 1.0:
                    self.tokens -= 1.0
                    return
                wait_seconds = (1.0 - self.tokens) / self.refill_rate
            await asyncio.sleep(min(wait_seconds, 2.0))


_SHARED_LIMITERS: dict[str, TokenBucketRateLimiter] = {}


def get_shared_rate_limiter(api_key: str, max_per_minute: int = 28) -> TokenBucketRateLimiter:
    """Return a shared TokenBucketRateLimiter per TMS API key across concurrent requests."""
    key = api_key or "__default__"
    if key not in _SHARED_LIMITERS:
        _SHARED_LIMITERS[key] = TokenBucketRateLimiter(max_per_minute=max_per_minute)
    return _SHARED_LIMITERS[key]
