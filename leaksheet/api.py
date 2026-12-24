from __future__ import annotations

import asyncio
import json
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import Response

from leaksheet import app_logging  # noqa: F401
from leaksheet import covers, host_health, metadata, rate_limit, sheet_routes, stream_proxy, tracker_feed
from leaksheet.config import COMMIT, VERSION
from leaksheet.fetcher import close_sheets_client
from leaksheet.http_helpers import GZIP_LEVEL, MIME_JSON
from leaksheet.streaming import close_shared_client


class _StreamSafeGZipMiddleware(GZipMiddleware):

    _GZIP_EXEMPT_PATHS = {"/stream", "/image-proxy"}

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope.get("path", "").rstrip("/") in self._GZIP_EXEMPT_PATHS:
            await self.app(scope, receive, send)
            return
        await super().__call__(scope, receive, send)


@asynccontextmanager
async def lifespan(app: FastAPI):
    loops = [asyncio.create_task(host_health.probe_forever())]
    if os.environ.get("LEAKSHEET_PREWARM") == "1":
        loops.append(asyncio.create_task(sheet_routes.prewarm_forever()))
    yield
    for loop in loops:
        loop.cancel()
    await covers.close_proxy_client()
    await close_shared_client()
    await close_sheets_client()


app = FastAPI(
    title="LeakSheet",
    description="Parser + API for Google Spreadsheet-based music tracker documents",
    version=VERSION,
    lifespan=lifespan,
    openapi_url=None,
)

app.add_middleware(_StreamSafeGZipMiddleware, minimum_size=1000, compresslevel=GZIP_LEVEL)
app.add_middleware(rate_limit.RateLimitMiddleware)
for routes in (sheet_routes, covers, metadata, tracker_feed, stream_proxy):
    app.include_router(routes.router)


@app.get("/health")
async def health() -> Response:
    """Liveness probe for the container HEALTHCHECK."""
    return Response(
        content=json.dumps({"status": "ok", "version": VERSION, "commit": COMMIT}, separators=(",", ":")),
        media_type=MIME_JSON,
        headers={"Cache-Control": "no-store"},
    )
