from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.agents.runner import AgentRunner
    from app.database.models import Employee, Task


class AgentHarness:
    """Phase 2 facade.

    Owns the execution boundary for a single agent run. Today it delegates to the
    existing runner implementation to preserve behavior; subsequent H2 steps move
    context/tool/retry/trace responsibilities behind this interface.
    """

    def __init__(self, runner: "AgentRunner") -> None:
        self.runner = runner

    async def run(self, task: "Task", employee: "Employee") -> None:
        await self.runner._run_agent(task, employee)
