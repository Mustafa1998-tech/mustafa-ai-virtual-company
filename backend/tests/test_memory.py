from __future__ import annotations

import asyncio

from app.services import memory as memory_module
from app.services.company import company
from app.services.ollama import OllamaError
from tests.conftest import client


def test_lexical_capture_and_search_work_without_embeddings(monkeypatch) -> None:
    async def no_embed(_text: str):
        return [], ""

    monkeypatch.setattr(company.memory, "_embed", no_embed)
    entry = asyncio.run(
        company.memory.capture(
            kind="note",
            title="قرار معماري لقاعدة البيانات",
            content="اعتمدنا SQLite محلياً مع WAL لضمان الاستقرار دون خدمات سحابية.",
            tags=["architecture", "database"],
            embed=False,
        )
    )
    assert entry["has_embedding"] is False

    result = asyncio.run(company.memory.search("SQLite"))
    ids = {row["id"] for row in result["entries"]}
    assert entry["id"] in ids
    assert result["embedding_used"] is False


def test_memory_api_crud_and_stats() -> None:
    with client() as api:
        created = api.post(
            "/api/memory",
            json={
                "kind": "note",
                "title": "ملاحظة اختبار API",
                "content": "محتوى حقيقي للبحث عبر واجهة الذاكرة.",
                "tags": ["api"],
                "embed": False,
            },
        )
        assert created.status_code == 201
        entry = created.json()

        listed = api.get("/api/memory", params={"query": "واجهة الذاكرة"})
        assert listed.status_code == 200
        assert any(row["id"] == entry["id"] for row in listed.json()["entries"])

        stats = api.get("/api/memory/stats")
        assert stats.status_code == 200
        assert stats.json()["total"] >= 1

        deleted = api.delete(f"/api/memory/{entry['id']}")
        assert deleted.status_code == 200
        assert api.delete(f"/api/memory/{entry['id']}").status_code == 404


def test_embedding_failure_falls_back_honestly(monkeypatch) -> None:
    async def unavailable(*_args, **_kwargs):
        raise OllamaError("local embedding model unavailable")

    monkeypatch.setattr(memory_module.ollama, "embedding_models", unavailable)
    service = memory_module.MemoryService(company)
    entry = asyncio.run(
        service.capture(
            kind="note",
            title="تعذر التضمين",
            content="يجب أن يبقى البحث المعجمي متاحاً عند غياب النموذج.",
            embed=True,
        )
    )
    assert entry["has_embedding"] is False
    result = asyncio.run(service.search("البحث المعجمي"))
    assert result["embedding_used"] is False
    assert any(row["id"] == entry["id"] for row in result["entries"])


def test_task_result_and_meeting_are_captured(monkeypatch) -> None:
    async def no_embed(_text: str):
        return [], ""

    monkeypatch.setattr(company.memory, "_embed", no_embed)
    asyncio.run(
        company.memory.remember_task_result(
            task_id="task_memory_test",
            title="مهمة ذاكرة",
            employee_id="developer",
            summary="أنجز المطور المهمة مع أدلة.",
            outcome="completed",
        )
    )
    task_entries = company.memory.list_entries(limit=20)
    assert any(
        row["task_id"] == "task_memory_test" and row["kind"] == "task_result"
        for row in task_entries
    )

    asyncio.run(
        company.memory.remember_meeting(
            meeting_id="meet_memory_test",
            title="اجتماع ذاكرة",
            minutes="تم اعتماد خطة العمل.",
            action_items=[{"title": "تنفيذ", "assignee": "developer"}],
        )
    )
    meeting_entries = company.memory.list_entries(limit=20)
    assert any(
        row["source_id"] == "meet_memory_test" and row["kind"] == "meeting"
        for row in meeting_entries
    )


def test_rag_recall_formats_real_entries() -> None:
    entry = asyncio.run(
        company.memory.capture(
            kind="task_result",
            title="نتيجة سابقة عن التكامل",
            content="تم ربط واجهة التكامل مع خدمة المهام المحلية.",
            tags=["integration"],
            embed=False,
        )
    )
    block = asyncio.run(company.memory.recall_for_prompt("التكامل مع خدمة المهام"))
    assert entry["title"] in block
    assert "task_result" in block
