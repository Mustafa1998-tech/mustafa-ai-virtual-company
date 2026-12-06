from __future__ import annotations

import math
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
    # Positions verified against the 3D floor plan: every desk sits on free
    # floor, away from the seeded workstations, the CEO office, the meeting
    # room, the lounge and the coffee niche.
    DEFAULT_POSITIONS = (
        OfficePosition("desk_west_01", "analytics", -11.6, 0.0, -6.6, math.pi),
        OfficePosition("desk_west_02", "analytics", -11.6, 0.0, -2.2, math.pi),
        OfficePosition("desk_west_03", "analytics", -11.6, 0.0, 2.2, math.pi),
        OfficePosition("desk_east_01", "engineering", 11.3, 0.0, -2.6, math.pi),
        OfficePosition("desk_east_02", "engineering", 7.0, 0.0, -2.6, math.pi),
        OfficePosition("desk_front_01", "expansion", -6.6, 0.0, 6.3, 0.0),
        OfficePosition("desk_front_02", "expansion", 0.2, 0.0, 6.6, 0.0),
        OfficePosition("desk_front_03", "expansion", 4.4, 0.0, 6.4, 0.0),
        OfficePosition("desk_private_01", "private", -10.8, 0.0, 6.2, 0.0),
        OfficePosition("desk_private_02", "private", 9.2, 0.0, 6.4, 0.0),
    )

    def __init__(self, _workspace_root: Path | None = None, capacity: int | None = None):
        positions = self.DEFAULT_POSITIONS[: capacity or len(self.DEFAULT_POSITIONS)]
        self.positions = positions

    def position_for_index(self, index: int) -> OfficePosition:
        if index < 0 or index >= len(self.positions):
            raise OfficeCapacityError("لا توجد مكاتب متاحة إضافية في المكتب الافتراضي")
        return self.positions[index]
