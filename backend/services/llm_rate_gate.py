"""The gate every model call passes before its first request
(``ChatClaude._admit``): the spend rules decide whether it may go
(``services/llm_spend.py``), and background calls keep a small distance
from each other, so loops that wake together don't stampede.
"""

from __future__ import annotations

import asyncio
import time
from collections import deque
from typing import Awaitable, Callable, Deque, Optional


class LLMRateLimitDeferred(ValueError):
    """Raised when a background LLM call is skipped (the day's share for
    background work is spent, the Claude credit is out, or an eval's own stop).

    Subclasses ValueError so existing ``except Exception`` handlers in
    the background loops log-and-continue without code changes.
    """


class LLMRateGate:
    # Minimum spacing between background calls (stampede guard only).
    BACKGROUND_MIN_INTERVAL_SECONDS = 5.0

    def __init__(
        self,
        clock: Optional[Callable[[], float]] = None,
        sleep: Optional[Callable[[float], Awaitable[None]]] = None,
    ):
        self._clock = clock or time.monotonic
        self._sleep = sleep or asyncio.sleep
        self._last_background_at: Optional[float] = None
        self._lock = asyncio.Lock()
        self._call_times: Deque[float] = deque()

    def calls_last_hour(self) -> int:
        cutoff = self._clock() - 3600.0
        while self._call_times and self._call_times[0] <= cutoff:
            self._call_times.popleft()
        return len(self._call_times)

    async def acquire_spend(self, priority: str = "interactive", purpose: str = "",
                            open_model: bool = False) -> bool:
        """May this call go? Raises as ``llm_spend.check_spend`` does; a
        background call then waits its turn."""
        from services import llm_spend

        await llm_spend.check_spend(priority, purpose=purpose or None, **({"open_model": True} if open_model else {}))
        wait = 0.0
        async with self._lock:
            now = self._clock()
            self.calls_last_hour()  # drops what is over an hour old
            if priority == "background":
                if self._last_background_at is not None:
                    wait = max(0.0, self.BACKGROUND_MIN_INTERVAL_SECONDS - (now - self._last_background_at))
                self._last_background_at = now + wait
            self._call_times.append(now + wait)
        # Sleep outside the lock: a spaced call must never block others.
        if wait > 0:
            await self._sleep(wait)
        return True


_gate: Optional[LLMRateGate] = None


def get_llm_rate_gate() -> LLMRateGate:
    global _gate
    if _gate is None:
        _gate = LLMRateGate()
    return _gate
