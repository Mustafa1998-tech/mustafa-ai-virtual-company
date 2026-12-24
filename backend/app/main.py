from __future__ import annotations

import logging
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.routes import router
from app.audio.api import router as audio_router
from app.config import CORS_ORIGINS, FRONTEND_DIR
from app.security import auth_enabled, authorize, rate_limit_per_minute, rate_limiter
from app.services.company import company

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
)
logger = logging.getLogger("mustafa.company")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    logger.info("Starting Mustafa AI Virtual Company (local-only)")
    if not auth_enabled():
        logger.warning(
            "ENTERPRISE_API_KEYS is not set: API authentication is DISABLED "
            "(local development mode). Configure API keys before any shared deployment."
        )
    await company.init()
    yield
    await company.shutdown()


app = FastAPI(
    title="Mustafa AI Virtual Company",
    version="1.0.0",
    description="Local AI agents in a real 3D virtual office. No cloud services.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(self), geolocation=()",
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: blob:; font-src 'self' data:; "
        "connect-src 'self' ws: wss: blob: data:; media-src 'self' blob: data:; "
        "worker-src 'self' blob:; frame-ancestors 'none'; base-uri 'self'"
    ),
}


@app.middleware("http")
async def enterprise_guard(request: Request, call_next):
    """Request ID + timing + security headers + API-key auth + rate limiting."""
    request_id = request.headers.get("x-request-id") or uuid.uuid4().hex
    started = time.perf_counter()
    path = request.url.path

    def finish(response):
        response.headers.update(SECURITY_HEADERS)
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Response-Time-Ms"] = f"{(time.perf_counter() - started) * 1000:.1f}"
        return response

    if path.startswith("/api/") and path not in {"/api/health", "/api/ready"}:
        limit = rate_limit_per_minute()
        client = request.client.host if request.client else "unknown"
        if not rate_limiter.allow(f"{client}:{limit}", limit):
            return finish(JSONResponse(
                {"detail": "تم تجاوز حد الطلبات، حاول بعد قليل", "request_id": request_id},
                status_code=429, headers={"Retry-After": "60"},
            ))
        candidate = request.headers.get("x-api-key")
        if not candidate:
            auth = request.headers.get("authorization", "")
            candidate = auth[7:].strip() if auth.lower().startswith("bearer ") else None
        allowed, role, status = authorize(request.method, path, candidate)
        if not allowed:
            detail = "مفتاح API مطلوب أو غير صالح" if status == 401 else "صلاحية غير كافية لهذا الإجراء"
            return finish(JSONResponse(
                {"detail": detail, "request_id": request_id}, status_code=status,
            ))
        request.state.api_role = role

    response = await call_next(request)
    logger.info("%s %s -> %s (%.1fms) rid=%s", request.method, path,
                response.status_code, (time.perf_counter() - started) * 1000, request_id)
    return finish(response)


app.include_router(router)
app.include_router(audio_router)


@app.get("/")
async def root():
    dist = FRONTEND_DIR / "dist" / "index.html"
    if dist.exists():
        return FileResponse(dist)
    return JSONResponse(
        {
            "service": "Mustafa AI Virtual Company",
            "status": "backend running",
            "frontend": "run `npm run dev` in frontend/ and open http://localhost:5173",
            "docs": "/docs",
        }
    )


# Optional production serving of the built frontend.
_DIST = FRONTEND_DIR / "dist"
if _DIST.exists():
    if (_DIST / "assets").exists():
        app.mount("/assets", StaticFiles(directory=_DIST / "assets"), name="built-assets")
    # The built page requests these at absolute root paths (3D models,
    # animations, fonts, licenses), so they must be mounted at the root too.
    for _folder in ("animations", "characters", "fonts", "licenses", "office"):
        if (_DIST / _folder).exists():
            app.mount(
                f"/{_folder}",
                StaticFiles(directory=_DIST / _folder),
                name=f"built-{_folder}",
            )
    app.mount("/app", StaticFiles(directory=_DIST, html=True), name="frontend")


@app.get("/favicon.ico")
async def favicon():
    icon = FRONTEND_DIR / "dist" / "favicon.svg"
    if icon.exists():
        return FileResponse(icon)
    return JSONResponse({}, status_code=204)
