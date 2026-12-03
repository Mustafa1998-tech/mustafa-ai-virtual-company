from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


class OfficeCapacityError(RuntimeError):
    pass


@dataclass(frozen=True)
class OfficePosition:
    id: str
    zone_id: str
    x: float
    y: float
    z: float
    rotation: float = 0.0


class OfficeManager:
    DEFAULT_POSITIONS = (
        OfficePosition("desk_analytics_01", "analytics", -3.8, 0.0, -2.84),
        OfficePosition("desk_analytics_02", "analytics", 2.75, 0.0, -3.39),
        OfficePosition("desk_engineering_01", "engineering", -3.8, 0.0, 3.59),
        OfficePosition("desk_engineering_02", "engineering", 2.75, 0.0, 3.69),
        OfficePosition("desk_expansion_01", "expansion", -1.2, 0.0, 0.4),
        OfficePosition("desk_expansion_02", "expansion", 1.2, 0.0, 0.4),
        OfficePosition("desk_expansion_03", "expansion", -6.2, 0.0, 0.8),
        OfficePosition("desk_expansion_04", "expansion", 6.2, 0.0, 0.8),
        OfficePosition("desk_private_01", "private", -6.2, 0.0, 3.8),
        OfficePosition("desk_private_02", "private", 6.2, 0.0, 3.8),
    )

    def __init__(self, _workspace_root: Path | None = None, capacity: int | None = None):
        positions = self.DEFAULT_POSITIONS[: capacity or len(self.DEFAULT_POSITIONS)]
        self.positions = positions

    def position_for_index(self, index: int) -> OfficePosition:
        if index < 0 or index >= len(self.positions):
            raise OfficeCapacityError("لا توجد مكاتب متاحة إضافية في المكتب الافتراضي")
        return self.positions[index]
