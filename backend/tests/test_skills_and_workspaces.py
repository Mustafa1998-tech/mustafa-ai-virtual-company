from pathlib import Path

import pytest

from app.services.skills import SkillManager, SkillValidationError
from app.services.workspaces import WorkspaceManager


def test_valid_skill_frontmatter_is_parsed():
    draft = SkillManager.validate_markdown("analysis.md", b"---\nname: data-analysis\ndescription: Analyze data\nversion: 1.0.0\ncategory: analytics\n---\n# Work responsibly")
    assert draft.name == "data-analysis"
    assert draft.category == "analytics"


@pytest.mark.parametrize("filename,content", [("analysis.txt", b"# x"), ("analysis.md", b"---\ndescription: missing name\n---\n# x")])
def test_invalid_skill_is_rejected(filename: str, content: bytes):
    with pytest.raises(SkillValidationError):
        SkillManager.validate_markdown(filename, content)


def test_workspace_manager_creates_isolated_layout(tmp_path: Path):
    path = WorkspaceManager(tmp_path).create_employee_workspace("emp_123")
    assert path == tmp_path / "employees" / "emp_123"
    assert {p.name for p in path.iterdir()} == {"input", "output", "working", "reports", "logs"}
