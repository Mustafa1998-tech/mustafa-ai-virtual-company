import pytest

from app.services.permissions import PermissionDenied, PermissionManager


def test_permission_manager_does_not_trust_skill_tools():
    manager = PermissionManager({"read_workspace_file"})
    manager.assert_allowed(["read_workspace_file"], "read_workspace_file")
    with pytest.raises(PermissionDenied):
        manager.assert_allowed(["read_workspace_file"], "run_shell")
