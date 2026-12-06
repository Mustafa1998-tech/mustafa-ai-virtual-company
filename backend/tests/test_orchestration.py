from tests.conftest import client


def test_orchestrator_refuses_plan_without_real_project_manager() -> None:
    with client() as api:
        response = api.post(
            "/api/orchestration/plans",
            json={"title": "نظام الموارد البشرية", "description": "بناء نظام HR", "acceptance": "اختبارات ناجحة"},
        )
    assert response.status_code == 409
    assert "project-manager" in response.json()["detail"]


def test_orchestrator_does_not_invent_missing_roles() -> None:
    with client() as api:
        response = api.post(
            "/api/orchestration/plans",
            json={"title": "مشروع", "description": "اختبار"},
        )
    assert response.status_code == 409
