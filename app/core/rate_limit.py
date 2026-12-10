"""Redis-backed API request throttling with fail-open behavior during Redis outages."""
from __future__ import annotations
import hashlib
from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
from app.core.config import settings

class RedisRateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, requests_per_minute: int = 120):
        super().__init__(app)
        self.requests_per_minute = max(30, requests_per_minute)
        self._redis = None

    async def _client(self):
        if self._redis is None:
            from redis.asyncio import Redis
            self._redis = Redis.from_url(settings.redis_url, encoding="utf-8", decode_responses=True,
                                         socket_connect_timeout=1, socket_timeout=1)
        return self._redis

    async def dispatch(self, request: Request, call_next):
        path=request.url.path
        if not path.startswith("/api/") or path=="/api/billing/nowpayments/ipn":
            return await call_next(request)
        client_ip=request.client.host if request.client else "unknown"
        digest=hashlib.sha256(client_ip.encode()).hexdigest()[:32]
        key=f"nexorun:ratelimit:{digest}"
        try:
            redis=await self._client()
            count=await redis.incr(key)
            if count==1: await redis.expire(key,60)
            if count>self.requests_per_minute:
                ttl=max(1,await redis.ttl(key))
                return JSONResponse(status_code=429,content={"detail":"Too many requests. Please retry shortly."},headers={"Retry-After":str(ttl)})
        except Exception:
            # Redis availability must not cause the whole control plane to go offline.
            pass
        return await call_next(request)
