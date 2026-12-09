from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.routes import router
from app.audio.api import router as audio_router
from app.config import CORS_ORIGINS, FRONTEND_DIR
from app.services.company import company

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
)
logger = logging.getLogger("mustafa.company")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    logger.info("Starting Mustafa AI Virtual Company (local-only)")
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
