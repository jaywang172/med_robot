"""載入醫院地圖、房號白名單、藥格與安全策略設定。"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent / "configs" / "hospital_map.json"


@dataclass(frozen=True)
class LocationSpec:
    id: str
    label: str
    type: str
    aliases: List[str]
    x: float
    y: float
    yaw_deg: float


@dataclass(frozen=True)
class SafetyPolicy:
    min_battery_for_delivery_pct: int
    critical_battery_pct: int
    require_confirmation_actions: List[str]
    confirmation_timeout_sec: int
    allow_open_compartment_while_moving: bool


class HospitalConfig:
    def __init__(self, raw: Dict[str, Any]) -> None:
        self.map_frame: str = raw.get("map_frame", "map")
        self.compartments: List[int] = [int(c) for c in raw.get("compartments", [1, 2, 3, 4])]

        s = raw.get("safety", {})
        self.safety = SafetyPolicy(
            min_battery_for_delivery_pct=int(s.get("min_battery_for_delivery_pct", 20)),
            critical_battery_pct=int(s.get("critical_battery_pct", 12)),
            require_confirmation_actions=list(
                s.get("require_confirmation_actions", ["deliver_medicine", "open_compartment"])
            ),
            confirmation_timeout_sec=int(s.get("confirmation_timeout_sec", 60)),
            allow_open_compartment_while_moving=bool(s.get("allow_open_compartment_while_moving", False)),
        )

        self.locations: Dict[str, LocationSpec] = {}
        self._alias_map: Dict[str, str] = {}
        for loc_id, info in raw.get("locations", {}).items():
            pose = info.get("pose", {})
            spec = LocationSpec(
                id=str(loc_id),
                label=str(info.get("label", loc_id)),
                type=str(info.get("type", "ward")),
                aliases=[str(a) for a in info.get("aliases", [])],
                x=float(pose.get("x", 0.0)),
                y=float(pose.get("y", 0.0)),
                yaw_deg=float(pose.get("yaw_deg", 0.0)),
            )
            self.locations[spec.id] = spec
            self._register_alias(spec.id, spec.id)
            self._register_alias(spec.label, spec.id)
            for alias in spec.aliases:
                self._register_alias(alias, spec.id)

    def _register_alias(self, alias: str, canonical_id: str) -> None:
        key = self._clean_key(alias)
        if key:
            self._alias_map[key] = canonical_id

    @staticmethod
    def _clean_key(text: str) -> str:
        return re.sub(r"[\s\-_號房病房]+$", "", text.strip().lower()).replace(" ", "")

    def resolve_location(self, raw_name: str, expected_type: Optional[str] = None) -> Optional[LocationSpec]:
        if not raw_name:
            return None
        direct = raw_name.strip()
        if direct in self.locations:
            spec = self.locations[direct]
            return spec if (expected_type is None or spec.type == expected_type) else None

        # 先試完整去空白比對，再試去尾綴比對
        for candidate in (direct.lower().replace(" ", ""), self._clean_key(direct)):
            loc_id = self._alias_map.get(candidate)
            if loc_id:
                spec = self.locations[loc_id]
                if expected_type is None or spec.type == expected_type:
                    return spec
        return None

    def ward_ids(self) -> List[str]:
        return [loc.id for loc in self.locations.values() if loc.type == "ward"]


def load_hospital_config(path: Optional[Path] = None) -> HospitalConfig:
    cfg_path = Path(path) if path else DEFAULT_CONFIG_PATH
    data = json.loads(cfg_path.read_text(encoding="utf-8"))
    return HospitalConfig(data)
