"""Request limits keyed by a client address that a visitor cannot choose."""

from __future__ import annotations

import hmac
import ipaddress
import math
import threading
import time
from collections import deque

from fastapi import Request

from app.config import get_settings


EDGE_SECRET_HEADER = "x-edge-auth"
EDGE_CLIENT_HEADER = "x-edge-client-ip"
EDGE_CLIENT_SCOPE = "edge_client"


def edge_secret_matches(request: Request, secret: str) -> bool:
    supplied = request.headers.get(EDGE_SECRET_HEADER, "")
    return hmac.compare_digest(supplied.encode("utf-8"), secret.encode("utf-8"))


def edge_client(request: Request) -> str:
    """Visitor address from the Worker. Call only after the secret matched.

    One IPv6 subscriber holds a whole /64, so that prefix is the key.
    """
    try:
        address = ipaddress.ip_address(request.headers.get(EDGE_CLIENT_HEADER, ""))
    except ValueError:
        return "edge"
    if address.version == 6:
        return str(ipaddress.ip_network((address, 64), strict=False))
    return str(address)


def client_host(request: Request) -> str:
    """Return the connecting address, or the forwarded one behind a trusted proxy.

    ``X-Forwarded-For`` is read only when the peer is listed in
    ``TRUSTED_PROXY_IPS``. It is read from the right, because a visitor can
    write the left part. Without that setting every visitor behind one proxy
    shares one limit: the limit is stricter, not avoidable.
    """

    edge_client = request.scope.get(EDGE_CLIENT_SCOPE)
    if edge_client:
        return edge_client
    peer = request.client.host if request.client else "unknown"
    networks = [ipaddress.ip_network(item, strict=False) for item in get_settings().trusted_proxy_ips]

    def trusted(value: str) -> bool:
        try:
            address = ipaddress.ip_address(value)
        except ValueError:
            return False
        return any(address in network for network in networks)

    if not trusted(peer):
        return peer
    for entry in reversed(",".join(request.headers.getlist("x-forwarded-for")).split(",")):
        value = entry.strip()
        try:
            ipaddress.ip_address(value)
        except ValueError:
            return peer
        if not trusted(value):
            return value
    return peer


class WindowLimiter:
    """Several sliding windows per client. Counts live in this process."""

    def __init__(self) -> None:
        self._events: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def reset(self) -> None:
        with self._lock:
            self._events.clear()

    def check(self, client: str, limits: list[tuple[int, int]]) -> int | None:
        """Count one request, or return the seconds to wait. ``limits`` is (seconds, count)."""
        now = time.monotonic()
        longest = max(seconds for seconds, _count in limits)
        with self._lock:
            for key in [key for key, seen in self._events.items() if seen[-1] <= now - longest]:
                del self._events[key]
            events = self._events.get(client, deque())
            while events and events[0] <= now - longest:
                events.popleft()
            wait = 0.0
            for seconds, count in limits:
                recent = [at for at in events if at > now - seconds]
                if len(recent) >= count:
                    wait = max(wait, recent[-count] + seconds - now)
            if wait > 0:
                return max(1, math.ceil(wait))
            events.append(now)
            self._events[client] = events
            return None


chat_limiter = WindowLimiter()
