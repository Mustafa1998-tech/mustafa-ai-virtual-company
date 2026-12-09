from __future__ import annotations

import json
import logging
import math
import re
from typing import Any, TYPE_CHECKING

from sqlalchemy import func, or_, select

from app.config import PREFERRED_EMBED_MODELS
from app.database.db import SessionLocal
from app.database.models import MemoryEntry
from app.services.ollama import OllamaError, ollama

if TYPE_CHECKING:  # pragma: no cover
    from app.services.company import Company

logger = logging.getLogger(__name__)

_TOKEN_RE = re.compile(r"[^\w\u0600-\u06FF]+", re.UNICODE)
MAX_CANDIDATES = 500


class MemoryError(ValueError):
    pass


def _tokens(text: str) -> set[str]:
    return {token for token in _TOKEN_RE.split((text or "").casefold()) if len(token) > 1}


def _cosine(left: list[float], right: list[float]) -> float:
    if not left or not right or len(left) != len(right):
        return 0.0
    dot = sum(a * b for a, b in zip(left, right))
    left_norm = math.sqrt(sum(a * a for a in left))
    right_norm = math.sqrt(sum(b * b for b in right))
    if left_norm == 0.0 or right_norm == 0.0:
        return 0.0
    return dot / (left_norm * right_norm)


class MemoryService:
    """Local long-term memory with embeddings plus lexical fallback.

    Nothing here calls a cloud API. When the local embedding model is missing
    the service still stores and retrieves entries using lexical overlap, and
    reports honestly which mode was used.
    """

    def __init__(self, company: "Company") -> None:
        self.company = company
        self._model_cache: str | None = None

    async def _embedding_model(self) -> str:
        if self._model_cache is not None:
            return self._model_cache
        try:
            models = await ollama.embedding_models()
        except OllamaError as exc:
            logger.info("Embedding model discovery failed: %s", exc)
            models = []
        chosen = next(
            (name for name in PREFERRED_EMBED_MODELS if name in models),
            models[0] if models else "",
        )
        self._model_cache = chosen
        return chosen

    async def _embed(self, text: str) -> tuple[list[float], str]:
        try:
            model = await self._embedding_model()
            if not model:
                return [], ""
            vectors = await ollama.embed(model=model, texts=[text[:8000]])
            return (vectors[0] if vectors else []), model
        except OllamaError as exc:
            logger.info("Embedding skipped (local model unavailable): %s", exc)
            return [], ""

    # ----------------------------------------------------------------- capture
    async def capture(
        self,
        *,
        kind: str,
        title: str,
        content: str,
        employee_id: str | None = None,
        task_id: str | None = None,
        source_type: str = "",
        source_id: str = "",
        tags: list[str] | None = None,
        importance: float = 0.5,
        embed: bool = True,
    ) -> dict[str, Any]:
        content = (content or "").strip()
        title = (title or "").strip()[:300]
        if not content and not title:
            raise MemoryError("لا يمكن حفظ ذكرى فارغة")
        vector: list[float] = []
        model = ""
        if embed:
            vector, model = await self._embed(f"{title}\n{content}")
        with SessionLocal() as db:
            row = MemoryEntry(
                kind=(kind or "note")[:40],
                title=title,
                content=content,
                employee_id=employee_id,
                task_id=task_id,
                source_type=(source_type or "")[:40],
                source_id=(source_id or "")[:40],
                tags=json.dumps(tags or [], ensure_ascii=False),
                importance=max(0.0, min(1.0, float(importance))),
                embedding=json.dumps(vector) if vector else "",
                embedding_model=model,
            )
            db.add(row)
            db.commit()
            db.refresh(row)
            return self.entry_dto(row)

    async def remember_task_result(
        self,
        *,
        task_id: str,
        title: str,
        employee_id: str | None,
        summary: str,
        detail: str = "",
        outcome: str = "completed",
    ) -> dict[str, Any] | None:
        try:
            return await self.capture(
                kind="task_result" if outcome == "completed" else "task_failure",
                title=f"{title} ({outcome})",
                content=(
                    f"المهمة {task_id} — الحالة: {outcome}.\n"
                    f"الملخص: {summary or '—'}\n{detail}".strip()
                ),
                employee_id=employee_id,
                task_id=task_id,
                source_type="task",
                source_id=task_id,
                tags=["task", outcome],
                importance=0.7 if outcome == "completed" else 0.55,
            )
        except MemoryError:
            return None

    async def remember_meeting(
        self,
        *,
        meeting_id: str,
        title: str,
        minutes: str,
        action_items: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any] | None:
        items = action_items or []
        lines = [f"اجتماع: {title}", (minutes or "").strip()]
        if items:
            lines.append("بنود تنفيذية:")
            lines.extend(
                f"- {item.get('title', '')} → {item.get('assignee', '')}" for item in items
            )
        content = "\n".join(line for line in lines if line).strip()
        if not content:
            return None
        try:
            return await self.capture(
                kind="meeting",
                title=f"اجتماع: {title}"[:300],
                content=content,
                source_type="meeting",
                source_id=meeting_id,
                tags=["meeting"],
                importance=0.65,
            )
        except MemoryError:
            return None

    # ------------------------------------------------------------------ search
    async def search(
        self,
        query: str = "",
        *,
        limit: int = 8,
        kind: str | None = None,
        employee_id: str | None = None,
        include_shared: bool = True,
    ) -> dict[str, Any]:
        limit = max(1, min(int(limit), 50))
        with SessionLocal() as db:
            statement = select(MemoryEntry).order_by(MemoryEntry.created_at.desc())
            if kind:
                statement = statement.where(MemoryEntry.kind == kind)
            if employee_id:
                if include_shared:
                    statement = statement.where(
                        or_(
                            MemoryEntry.employee_id == employee_id,
                            MemoryEntry.employee_id.is_(None),
                        )
                    )
                else:
                    statement = statement.where(MemoryEntry.employee_id == employee_id)
            rows = db.scalars(statement.limit(MAX_CANDIDATES)).all()
            entries = [self.entry_dto(row) for row in rows]
            raw_vectors = {
                row.id: self._parse_vector(row.embedding) for row in rows
            }

        query = (query or "").strip()
        if not query:
            return {
                "entries": entries[:limit],
                "embedding_used": False,
                "model": self._model_cache or "",
                "query": query,
            }

        query_vector, model = await self._embed(query)
        query_tokens = _tokens(query)
        scored: list[tuple[float, dict[str, Any]]] = []
        for entry in entries:
            vector = raw_vectors.get(entry["id"], [])
            cosine = _cosine(query_vector, vector) if query_vector else 0.0
            entry_tokens = _tokens(f"{entry['title']} {entry['content']}")
            lexical = (
                len(query_tokens & entry_tokens) / len(query_tokens)
                if query_tokens
                else 0.0
            )
            score = (0.7 * cosine + 0.3 * lexical) if query_vector else lexical
            if score <= 0:
                continue
            enriched = {**entry, "score": round(score, 4)}
            scored.append((score + entry["importance"] * 0.05, enriched))
        scored.sort(key=lambda item: item[0], reverse=True)
        return {
            "entries": [entry for _, entry in scored[:limit]],
            "embedding_used": bool(model and query_vector),
            "model": model,
            "query": query,
        }

    async def recall_for_prompt(
        self, query: str, *, employee_id: str | None = None, limit: int = 4
    ) -> str:
        if not (query or "").strip():
            return ""
        try:
            result = await self.search(
                query, limit=limit, employee_id=employee_id, include_shared=True
            )
        except Exception:  # retrieval must never break task execution
            logger.debug("memory recall failed", exc_info=True)
            return ""
        entries = result.get("entries") or []
        if not entries:
            return ""
        lines = []
        for entry in entries:
            content = " ".join((entry.get("content") or "").split())
            lines.append(
                f"- [{entry['kind']}] {entry['title']}: {content[:280]}"
            )
        return "\n".join(lines)

    # ----------------------------------------------------------------- reading
    def list_entries(
        self,
        *,
        limit: int = 50,
        kind: str | None = None,
        employee_id: str | None = None,
    ) -> list[dict[str, Any]]:
        with SessionLocal() as db:
            statement = select(MemoryEntry).order_by(MemoryEntry.created_at.desc())
            if kind:
                statement = statement.where(MemoryEntry.kind == kind)
            if employee_id:
                statement = statement.where(MemoryEntry.employee_id == employee_id)
            rows = db.scalars(statement.limit(max(1, min(limit, 300)))).all()
            return [self.entry_dto(row) for row in rows]

    def stats(self) -> dict[str, Any]:
        with SessionLocal() as db:
            total = db.scalar(select(func.count(MemoryEntry.id))) or 0
            embedded = (
                db.scalar(
                    select(func.count(MemoryEntry.id)).where(MemoryEntry.embedding != "")
                )
                or 0
            )
            by_kind = {
                kind: count
                for kind, count in db.execute(
                    select(MemoryEntry.kind, func.count(MemoryEntry.id)).group_by(
                        MemoryEntry.kind
                    )
                ).all()
            }
            latest = db.scalars(
                select(MemoryEntry).order_by(MemoryEntry.created_at.desc()).limit(1)
            ).first()
        return {
            "total": total,
            "embedded": embedded,
            "lexical_only": total - embedded,
            "by_kind": by_kind,
            "embedding_model": self._model_cache or "",
            "latest_at": latest.created_at.isoformat() if latest else None,
        }

    def delete(self, entry_id: str) -> bool:
        with SessionLocal() as db:
            row = db.get(MemoryEntry, entry_id)
            if not row:
                return False
            db.delete(row)
            db.commit()
            return True

    # -------------------------------------------------------------------- DTOs
    @staticmethod
    def _parse_vector(raw: str) -> list[float]:
        if not raw:
            return []
        try:
            value = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            return []
        if not isinstance(value, list):
            return []
        return [float(item) for item in value if isinstance(item, (int, float))]

    @staticmethod
    def entry_dto(row: MemoryEntry) -> dict[str, Any]:
        return {
            "id": row.id,
            "kind": row.kind,
            "title": row.title,
            "content": row.content,
            "employee_id": row.employee_id,
            "task_id": row.task_id,
            "source_type": row.source_type,
            "source_id": row.source_id,
            "tags": json.loads(row.tags or "[]"),
            "importance": row.importance,
            "embedding_model": row.embedding_model,
            "has_embedding": bool(row.embedding),
            "created_at": row.created_at.isoformat() if row.created_at else None,
        }
