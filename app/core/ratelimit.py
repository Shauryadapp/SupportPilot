"""A small in-memory sliding-window rate limiter.

It lives in one process, so with several server instances each would keep its own
count. When we scale out it should move to Redis (planned for a later phase).
"""

import time
from collections import defaultdict, deque
from collections.abc import Callable


class SlidingWindowLimiter:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._events: dict[str, deque[float]] = defaultdict(deque)

    def hit(self, key: str, limit: int, window_seconds: float) -> float | None:
        """Record a request. Returns None if allowed, else seconds until a retry works."""
        now = self._clock()
        events = self._events[key]
        while events and events[0] <= now - window_seconds:
            events.popleft()
        if len(events) >= limit:
            return events[0] + window_seconds - now
        events.append(now)
        return None

    def reset(self) -> None:
        self._events.clear()


ai_limiter = SlidingWindowLimiter()
