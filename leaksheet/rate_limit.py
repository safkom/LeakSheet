from __future__ import annotations

import bisect
import hmac
import os
import time

from fastapi.datastructures import Headers
from fastapi.responses import Response

_RATE_LIMIT_PATHS = ("/sheet", "/stream", "/metadata")
_IMAGE_RATE_LIMIT_MULTIPLIER = 10
_ADMIN_RATE_LIMIT_PER_MIN = 10
_RATE_LIMIT_WINDOW_S = 60.0
_rate_hits: dict[str, list[float]] = {}
_rate_last_prune = 0.0


# See docs/decisions.md::rate_limit.py::_client_ip
def _client_ip(scope) -> str:
    client = scope.get("client")
    peer = client[0] if client else "unknown"
    try:
        hops = int(os.environ.get("LEAKSHEET_TRUSTED_PROXY_HOPS", "0") or 0)
    except ValueError:
        hops = 0
    if hops <= 0:
        return peer
    forwarded = Headers(scope=scope).get("x-forwarded-for", "")
    chain = [p.strip() for p in forwarded.split(",") if p.strip()]
    return chain[-hops] if len(chain) >= hops else peer


def _admin_token_ok(scope) -> bool:
    expected = os.environ.get("LEAKSHEET_ADMIN_TOKEN", "").encode()
    provided = next((v for k, v in scope.get("headers", ()) if k == b"x-admin-token"), b"")
    return bool(expected) and hmac.compare_digest(provided, expected)


# See docs/decisions.md::rate_limit.py::RateLimitMiddleware
class RateLimitMiddleware:

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and self._should_limit(scope):
            resp = Response(
                status_code=429,
                content="Too Many Requests",
                headers={"Retry-After": str(int(_RATE_LIMIT_WINDOW_S))},
            )
            await resp(scope, receive, send)
            return
        await self.app(scope, receive, send)

    def _should_limit(self, scope) -> bool:
        path = scope.get("path", "").rstrip("/")
        if path.endswith("/cache/clear"):
            return not _admin_token_ok(scope) and self._over("|admin", _ADMIN_RATE_LIMIT_PER_MIN, scope)
        try:
            limit = int(os.environ.get("LEAKSHEET_RATE_LIMIT_PER_MIN", "0") or 0)
        except ValueError:
            limit = 0
        if limit <= 0:
            return False
        if path.endswith("/image-proxy"):
            key_suffix, limit = "|img", limit * _IMAGE_RATE_LIMIT_MULTIPLIER
        elif any(path.endswith(p) for p in _RATE_LIMIT_PATHS):
            key_suffix = ""
        else:
            return False
        return self._over(key_suffix, limit, scope)

    def _over(self, key_suffix: str, limit: int, scope) -> bool:
        key = _client_ip(scope) + key_suffix
        now = time.monotonic()
        cutoff = now - _RATE_LIMIT_WINDOW_S
        hits = _rate_hits.setdefault(key, [])
        del hits[: bisect.bisect_right(hits, cutoff)]
        if len(hits) >= limit:
            return True
        hits.append(now)
        self._maybe_prune(now, cutoff)
        return False

    @staticmethod
    def _maybe_prune(now: float, cutoff: float) -> None:
        global _rate_last_prune
        if now - _rate_last_prune <= _RATE_LIMIT_WINDOW_S:
            return
        _rate_last_prune = now
        for k in [k for k, v in _rate_hits.items() if not v or v[-1] < cutoff]:
            _rate_hits.pop(k, None)
