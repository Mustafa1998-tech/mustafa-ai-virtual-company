from __future__ import annotations

import asyncio
import logging
from typing import Any

import httpx

from app.config import (
    OLLAMA_BASE_URL,
    OLLAMA_MAX_RETRIES,
    OLLAMA_TIMEOUT_SECONDS,
)

logger = logging.getLogger(__name__)


class OllamaError(RuntimeError):
    pass


class OllamaUnavailable(OllamaError):
    pass


class OllamaClient:
    """Thin, fully local Ollama HTTP client.

    Model availability is always discovered at runtime from /api/tags.
    """

    def __init__(self, base_url: str = OLLAMA_BASE_URL) -> None:
        self.base_url = base_url.rstrip("/")

    async def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        url = f"{self.base_url}{path}"
        last_error: Exception | None = None
        for attempt in range(OLLAMA_MAX_RETRIES + 1):
            try:
                timeout = httpx.Timeout(OLLAMA_TIMEOUT_SECONDS, connect=6.0)
                async with httpx.AsyncClient(timeout=timeout, trust_env=False) as client:
                    response = await client.request(method, url, **kwargs)
                    response.raise_for_status()
                    return response.json()
            except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                last_error = exc
                if attempt >= OLLAMA_MAX_RETRIES:
                    raise OllamaUnavailable(f"Ollama is not reachable at {self.base_url}") from exc
            except httpx.HTTPStatusError as exc:
                last_error = exc
                if attempt >= OLLAMA_MAX_RETRIES:
                    raise OllamaError(f"Ollama HTTP error {exc.response.status_code}") from exc
                await asyncio.sleep(1.0 + attempt)
            except (httpx.ReadTimeout, httpx.WriteTimeout) as exc:
                last_error = exc
                if attempt >= OLLAMA_MAX_RETRIES:
                    raise OllamaError("Ollama request timed out") from exc
                await asyncio.sleep(0.5)
        raise OllamaError(str(last_error) if last_error else "Unknown Ollama error")

    async def health(self) -> dict[str, Any]:
        try:
            version = await self._request("GET", "/api/version")
            tags = await self._request("GET", "/api/tags")
            return {
                "connected": True,
                "base_url": self.base_url,
                "version": version.get("version", ""),
                "model_count": len(tags.get("models", [])),
            }
        except OllamaError as exc:
            return {"connected": False, "base_url": self.base_url, "error": str(exc), "model_count": 0}

    async def list_models(self) -> list[dict[str, Any]]:
        tags = await self._request("GET", "/api/tags")
        models: list[dict[str, Any]] = []
        for item in tags.get("models", []):
            name = item.get("name") or item.get("model") or ""
            details = item.get("details") or {}
            capabilities = item.get("capabilities") or []
            family = str(details.get("family", ""))
            # nomic-embed-text is an embedding model; it cannot run an employee.
            if "embed" in name.lower() or "bert" in family.lower():
                continue
            if capabilities and "completion" not in capabilities:
                continue
            models.append(
                {
                    "name": name,
                    "size": item.get("size", 0),
                    "parameter_size": details.get("parameter_size", ""),
                    "family": family,
                    "modified_at": item.get("modified_at", ""),
                }
            )
        models.sort(key=lambda m: m["name"])
        return models

    async def chat(
        self,
        *,
        model: str,
        messages: list[dict[str, str]],
        json_mode: bool = True,
        temperature: float = 0.2,
        num_ctx: int = 8192,
    ) -> str:
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": False,
            "options": {
                "temperature": temperature,
                "num_ctx": num_ctx,
                "num_predict": 2048,
            },
        }
        if json_mode:
            payload["format"] = "json"
        data = await self._request("POST", "/api/chat", json=payload)
        content = (data.get("message") or {}).get("content", "")
        if not content:
            raise OllamaError("Ollama returned an empty response")
        logger.info("Ollama chat model=%s chars=%d", model, len(content))
        return content

    async def show(self, model: str) -> dict[str, Any]:
        return await self._request("POST", "/api/show", json={"model": model})

    async def embedding_models(self) -> list[str]:
        """Names of locally installed embedding-capable models."""
        tags = await self._request("GET", "/api/tags")
        found: list[str] = []
        for item in tags.get("models", []):
            name = str(item.get("name") or item.get("model") or "")
            details = item.get("details") or {}
            family = str(details.get("family", "")).lower()
            if "embed" in name.lower() or "bert" in family:
                found.append(name)
        return found

    async def embed(self, *, model: str, texts: list[str]) -> list[list[float]]:
        """Local embeddings via /api/embed with a legacy /api/embeddings fallback."""
        if not texts:
            return []
        try:
            data = await self._request(
                "POST", "/api/embed", json={"model": model, "input": texts}
            )
            embeddings = data.get("embeddings")
            if isinstance(embeddings, list) and len(embeddings) == len(texts):
                return [[float(value) for value in vector] for vector in embeddings]
        except OllamaError:
            pass
        results: list[list[float]] = []
        for text in texts:
            data = await self._request(
                "POST", "/api/embeddings", json={"model": model, "prompt": text}
            )
            vector = data.get("embedding") or []
            results.append([float(value) for value in vector])
        return results


ollama = OllamaClient()
