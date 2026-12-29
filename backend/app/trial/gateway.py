"""Dispatch a visitor's existing workspace API calls to their private runtime."""
from __future__ import annotations

import asyncio
import hashlib
import logging
import re
import secrets
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request
from starlette.responses import JSONResponse, StreamingResponse


ENTRY = "/v1/auth/trial"
TOKEN_PREFIX = "trial_"
TRIAL_TOKEN = re.compile(r"trial_[A-Za-z0-9_-]{43}")
REQUEST_HEADERS = {
    "accept", "accept-encoding", "accept-language", "content-type", "content-length", "content-encoding",
    "range", "if-match", "if-none-match", "if-range", "if-modified-since", "if-unmodified-since",
}
RESPONSE_HEADERS = {
    "content-type", "content-length", "content-encoding", "content-disposition", "content-range",
    "accept-ranges", "etag", "last-modified", "retry-after", "allow", "vary", "location",
    "content-security-policy", "x-content-type-options", "x-accel-buffering",
}
log = logging.getLogger(__name__)


def error(status, detail, **headers):
    return JSONResponse({"detail": detail}, status, headers={"Cache-Control": "no-store", **headers})


class TrialGateway:
    def __init__(self, pool, capacity_error, *, transport=None):
        self.pool = pool
        self.capacity_error = capacity_error
        self.client = httpx.AsyncClient(trust_env=False, follow_redirects=False, transport=transport,
                                        timeout=httpx.Timeout(360, connect=5, pool=5))
        # Bound provisioning separately so normal requests can still use the thread pool.
        self.start_slots = asyncio.Semaphore(2)

    @asynccontextmanager
    async def lifespan(self):
        async def prune():
            while True:
                try:
                    await asyncio.to_thread(self.pool.prune)
                except Exception as exc:
                    log.warning("Trial workspace cleanup interrupted (%s)", type(exc).__name__)
                await asyncio.sleep(60)

        task = asyncio.create_task(prune())
        try:
            yield
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            await self.client.aclose()

    async def enter(self, request: Request):
        # No browser cookie or existing account session is necessary to request a new space.
        if request.headers.get("sec-fetch-site") == "cross-site":
            return error(403, "请从信肤首页进入体验")
        if self.start_slots.locked():
            return error(429, "体验空间正在准备，请稍后重试", **{"Retry-After": "10"})
        token = TOKEN_PREFIX + secrets.token_urlsafe(32)
        digest = hashlib.sha256(token.encode("ascii")).hexdigest()
        try:
            async with self.start_slots:
                lease = await asyncio.to_thread(self.pool.create, digest)
            if await request.is_disconnected():
                await asyncio.to_thread(self.pool.release, digest)
                return error(499, "体验请求已取消")
        except self.capacity_error:
            return error(429, "体验空间已满，请稍后重试", **{"Retry-After": "30"})
        except Exception as exc:
            log.error("Trial provisioning failed (%s)", type(exc).__name__)
            return error(503, "暂时无法创建体验空间，请重试")
        return JSONResponse({
            "access_token": token,
            "token_type": "bearer",
            "expires_in": getattr(lease, "expires_in", 12 * 3600),
            "user": lease.user,
            "case_id": lease.case_id,
        }, headers={"Cache-Control": "no-store"})

    async def dispatch(self, request: Request, call_next):
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not token.startswith(TOKEN_PREFIX):
            return await call_next(request)
        if not TRIAL_TOKEN.fullmatch(token):
            return error(401, "体验已结束，请重新进入")
        path = request.url.path
        if not path.startswith("/v1/") or path.rstrip("/") in {ENTRY, "/v1/auth/login"}:
            return error(403, "此操作不属于当前体验空间")
        digest = hashlib.sha256(token.encode("ascii")).hexdigest()
        try:
            lease = await asyncio.to_thread(self.pool.resolve, digest)
            if lease is None:
                return error(401, "体验已结束，请重新进入")
            if path.rstrip("/") == "/v1/auth/logout" and request.method == "POST":
                await asyncio.to_thread(self.pool.release, digest)
                return JSONResponse({"status": "logged_out"}, headers={"Cache-Control": "no-store"})
            return await self.proxy(request, lease)
        except httpx.TimeoutException:
            return error(504, "体验空间响应超时，请重试")
        except Exception as exc:
            log.error("Trial workspace request failed (%s)", type(exc).__name__)
            return error(503, "暂时无法连接体验空间，请重试")

    async def proxy(self, request, lease):
        raw_path = request.scope["raw_path"]
        query = request.scope["query_string"]
        target = httpx.URL(scheme="http", host="127.0.0.1", port=lease.port,
                           raw_path=raw_path + (b"?" + query if query else b""))
        headers = {key: value for key, value in request.headers.items() if key in REQUEST_HEADERS}
        headers["authorization"] = "Bearer " + lease.bearer
        has_body = request.method not in {"GET", "HEAD"} or request.headers.get("content-length", "0") != "0"
        # Construct the request directly so httpx's shared connection pool cannot
        # attach cookies received from a different loopback port.
        outgoing = httpx.Request(request.method, target, headers=headers,
                                 content=request.stream() if has_body else None)
        upstream = await self.client.send(outgoing, stream=True)
        response_headers = {key: value for key, value in upstream.headers.items() if key in RESPONSE_HEADERS}
        # FastAPI slash redirects must point back through this gateway.
        internal_origin = f"http://127.0.0.1:{lease.port}"
        location = response_headers.get("location", "")
        if location.startswith(internal_origin + "/"):
            response_headers["location"] = location[len(internal_origin):]
        response_headers.update({"Cache-Control": "no-store, no-transform", "Referrer-Policy": "no-referrer"})

        async def chunks():
            try:
                async for chunk in upstream.aiter_raw():
                    yield chunk
            finally:
                await upstream.aclose()

        return StreamingResponse(chunks(), status_code=upstream.status_code, headers=response_headers)


def install_trial_gateway(app: FastAPI):
    from backend.app.trial.workers import TrialCapacityError, WorkerPool

    gateway = TrialGateway(WorkerPool.from_env(), TrialCapacityError)
    app.add_api_route(ENTRY, gateway.enter, methods=["POST"], tags=["authentication"])
    app.middleware("http")(gateway.dispatch)
    return gateway
