"""Small, process-local rate limiter for repeated failed logins."""

from __future__ import annotations

import math
import threading
import time
from collections import deque
from collections.abc import Callable, Iterable


class LoginRateLimiter:
    """Track recent failed logins by client and account identifier.

    This deliberately has no external storage dependency. Each application
    process keeps its own counters, which is suitable for the local deployment
    and can later be replaced by a shared Redis-backed limiter if needed.
    """

    def __init__(
        self,
        *,
        max_attempts: int = 5,
        window_seconds: int = 300,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if max_attempts < 1:
            raise ValueError("max_attempts must be positive")
        if window_seconds < 1:
            raise ValueError("window_seconds must be positive")

        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self._clock = clock
        self._attempts: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def retry_after(self, identifiers: Iterable[str]) -> int | None:
        """Return seconds until another attempt is allowed, or ``None``."""
        keys = tuple(set(identifiers))
        now = self._clock()
        longest_wait = 0

        with self._lock:
            for key in keys:
                attempts = self._attempts.get(key)
                if attempts is None:
                    continue
                self._discard_expired(attempts, now)
                if not attempts:
                    self._attempts.pop(key, None)
                    continue
                if len(attempts) >= self.max_attempts:
                    wait = math.ceil(
                        self.window_seconds - (now - attempts[0])
                    )
                    longest_wait = max(longest_wait, wait)

        return max(longest_wait, 1) if longest_wait else None

    def record_failure(self, identifiers: Iterable[str]) -> None:
        """Record one failed login against each supplied identifier."""
        keys = tuple(set(identifiers))
        now = self._clock()
        with self._lock:
            for key in keys:
                attempts = self._attempts.setdefault(key, deque())
                self._discard_expired(attempts, now)
                attempts.append(now)

    def clear(self, identifiers: Iterable[str]) -> None:
        """Forget failures after a successful authentication."""
        with self._lock:
            for key in set(identifiers):
                self._attempts.pop(key, None)

    def _discard_expired(self, attempts: deque[float], now: float) -> None:
        cutoff = now - self.window_seconds
        while attempts and attempts[0] <= cutoff:
            attempts.popleft()
