"""Runtime configuration for Mustafa AI Virtual Company.

Everything is local-first. No cloud credentials, no paid services.
"""
from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = PROJECT_ROOT / "backend"
DATA_DIR = BACKEND_DIR / "data"
WORKSPACE_DIR = BACKEND_DIR / "workspace"
FRONTEND_DIR = PROJECT_ROOT / "frontend"
ASSETS_DIR = PROJECT_ROOT / "assets"

DATA_DIR.mkdir(parents=True, exist_ok=True)
WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)

DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{(DATA_DIR / 'company.db').as_posix()}")
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")
OLLAMA_TIMEOUT_SECONDS = float(os.getenv("OLLAMA_TIMEOUT_SECONDS", "240"))
OLLAMA_MAX_RETRIES = int(os.getenv("OLLAMA_MAX_RETRIES", "2"))
AGENT_MAX_CONCURRENCY = int(os.getenv("AGENT_MAX_CONCURRENCY", "2"))
AGENT_MAX_STEPS = int(os.getenv("AGENT_MAX_STEPS", "7"))
AGENT_TEMPERATURE = float(os.getenv("AGENT_TEMPERATURE", "0.2"))
AGENT_NUM_CTX = int(os.getenv("AGENT_NUM_CTX", "8192"))
_DEFAULT_CORS_ORIGINS = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:4173",
    "http://127.0.0.1:4173",
    "http://localhost:8000",
    "http://127.0.0.1:8000",
]
# Production: set CORS_ORIGINS to the exact comma-separated frontend origins.
CORS_ORIGINS = [
    item.strip()
    for item in os.getenv("CORS_ORIGINS", ",".join(_DEFAULT_CORS_ORIGINS)).split(",")
    if item.strip()
]

# http_check is deliberately narrow: the local API health endpoint only.
# Extend with care through HTTP_CHECK_ALLOWED_PATHS (comma separated globs).
HTTP_CHECK_ALLOWED_PATHS = tuple(
    item.strip()
    for item in os.getenv("HTTP_CHECK_ALLOWED_PATHS", "/api/health").split(",")
    if item.strip()
)

# Preferred local models, in order. Detection is always live; never assumed.
PREFERRED_MODELS = [
    "qwen2.5:7b",
    "qwen2.5:3b",
    "qwen3:8b",
    "gemma3:12b",
    "deepseek-r1:7b",
]

# Local embedding model used for long-term memory / RAG (no cloud calls).
PREFERRED_EMBED_MODELS = [
    "nomic-embed-text:latest",
    "nomic-embed-text",
    "mxbai-embed-large:latest",
    "all-minilm:latest",
]
