from tests.conftest import client
from pathlib import Path


def test_hire_employee_with_skill_and_workspace():
    with client() as api:
        response = api.post(
        "/api/employees",
        json={
            "name": "أحمد",
            "name_en": "Ahmed",
            "job_title": "محلل بيانات",
            "department": "Data & Analytics",
            "model": "qwen2.5:3b",
            "avatar_key": "businessman",
            "permissions": ["read_workspace_file"],
            "skills": [{"filename": "analysis.md", "content": "---\nname: data-analysis\ndescription: Data\n---\n# Analyze datasets safely"}],
        },
        )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["name"] == "أحمد"
    assert body["provisioning_status"] == "ready"
    assert Path(body["workspace_path"]).parts[-2:] == ("employees", body["id"])


def test_hire_employee_rejects_unknown_model():
    with client() as api:
        response = api.post(
        "/api/employees",
        json={"name": "No Model", "job_title": "Analyst", "department": "Data", "model": "missing:model", "skills": []},
        )
    assert response.status_code == 400
