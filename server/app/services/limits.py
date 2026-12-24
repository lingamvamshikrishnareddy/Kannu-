"""Small in-memory rate limiter for sign-in, sign-up and pairing."""

import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException


class RateLimiter:
    def __init__(self):
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str, limit: int, seconds: int):
        now = time.monotonic()
        with self._lock:
            if len(self._hits) > 20_000:
                self._hits = defaultdict(deque, {k: v for k, v in self._hits.items() if v and v[-1] > now - 3600})
            q = self._hits[key]
            while q and q[0] < now - seconds:
                q.popleft()
            if len(q) >= limit:
                raise HTTPException(429, "Too many tries. Wait a few minutes and try again.")
            q.append(now)

    def reset(self, key: str):
        with self._lock:
            self._hits.pop(key, None)


limiter = RateLimiter()
