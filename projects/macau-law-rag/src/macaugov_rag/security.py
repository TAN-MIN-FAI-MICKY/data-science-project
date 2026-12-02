from __future__ import annotations

import ipaddress
import secrets
import time
from collections import defaultdict, deque
from threading import Lock


class ApiKeyAuth:
    def __init__(self, keys: tuple[str, ...]) -> None:
        self._keys = frozenset(keys)

    @property
    def enabled(self) -> bool:
        return bool(self._keys)

    def has_strong_keys(self, minimum_length: int = 32) -> bool:
        return bool(self._keys) and all(len(key) >= minimum_length for key in self._keys)

    def valid(self, candidate: str | None) -> bool:
        if not candidate:
            return False
        return any(secrets.compare_digest(candidate, key) for key in self._keys)


class SlidingWindowRateLimiter:
    def __init__(self, limit: int, window_seconds: int = 60) -> None:
        self.limit = max(1, limit)
        self.window_seconds = max(1, window_seconds)
        self._events: dict[str, deque[float]] = defaultdict(deque)
        self._lock = Lock()

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            events = self._events[key]
            while events and events[0] < cutoff:
                events.popleft()
            if len(events) >= self.limit:
                return False
            events.append(now)
            if len(self._events) > 10000:
                stale_keys = [item for item, values in self._events.items() if not values or values[-1] < cutoff]
                for stale_key in stale_keys:
                    self._events.pop(stale_key, None)
            return True


def trusted_client_ip(peer_ip: str, forwarded_for: str | None, trusted_proxies: tuple[str, ...]) -> str:
    """Only honor X-Forwarded-For when the immediate peer is a trusted proxy."""
    if not forwarded_for:
        return peer_ip
    try:
        peer = ipaddress.ip_address(peer_ip)
        trusted = any(peer in ipaddress.ip_network(cidr, strict=False) for cidr in trusted_proxies)
    except ValueError:
        trusted = False
    if not trusted:
        return peer_ip
    first_hop = forwarded_for.split(",", 1)[0].strip()
    try:
        return str(ipaddress.ip_address(first_hop))
    except ValueError:
        return peer_ip
