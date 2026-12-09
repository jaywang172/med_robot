"""送藥車確定性安全護欄（SafetyGuard）與二次確認狀態定義。"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Literal, Optional

from medbot_ai.config import HospitalConfig

DecisionType = Literal["ALLOW", "REQUIRE_CONFIRMATION", "DENY"]


@dataclass
class RobotState:
    mode: str = "IDLE"  # IDLE | NAVIGATING | AWAITING_CONFIRMATION | EMERGENCY_STOPPED
    battery_pct: float = 85.0
    current_location: str = "pharmacy"
    moving: bool = False
    open_compartments: List[int] = field(default_factory=list)
    active_task: Optional[Dict[str, Any]] = None


@dataclass
class PendingAction:
    tool_name: str
    arguments: Dict[str, Any]
    prompt: str
    created_at: float
    expires_at: float

    def is_expired(self, now: Optional[float] = None) -> bool:
        return (now if now is not None else time.time()) > self.expires_at


@dataclass
class GuardDecision:
    decision: DecisionType
    reason: str
    tool_name: str
    normalized_args: Dict[str, Any] = field(default_factory=dict)
    confirmation_prompt: str = ""


class SafetyGuard:
    """所有 LLM 工具呼叫送往 ROS 2 / 硬體前的最後一道確定性安全防線。"""

    ALLOWED_TOOLS = {
        "deliver_medicine",
        "open_compartment",
        "confirm_delivery",
        "cancel_task",
        "emergency_stop",
        "return_to_base",
        "get_robot_status",
        "lookup_medication_info",
    }

    def __init__(self, config: HospitalConfig) -> None:
        self.config = config

    def validate(self, tool_name: str, raw_args: Dict[str, Any], state: RobotState) -> GuardDecision:
        if tool_name not in self.ALLOWED_TOOLS:
            return GuardDecision("DENY", f"不支援或未授權的工具：{tool_name}", tool_name)

        # 緊急停止永遠無條件放行
        if tool_name == "emergency_stop":
            return GuardDecision("ALLOW", "緊急停止已立即放行", tool_name, {})

        # 查詢狀態與藥品衛教屬於唯讀資訊，永遠放行（但仍驗證藥格編號範圍）
        if tool_name == "get_robot_status":
            return GuardDecision("ALLOW", "狀態查詢放行", tool_name, {})

        if tool_name == "lookup_medication_info":
            return self._validate_medication_lookup(raw_args)

        # 處於急停鎖定時，拒絕任何移動或解鎖動作，需人員解除急停
        if state.mode == "EMERGENCY_STOPPED":
            return GuardDecision(
                "DENY",
                "車輛目前處於緊急停止鎖定狀態，請現場人員檢查安全並解除急停後再操作。",
                tool_name,
            )

        if tool_name == "cancel_task":
            return GuardDecision("ALLOW", "允許取消目前任務", tool_name, {})

        if tool_name == "deliver_medicine":
            return self._validate_delivery(raw_args, state)

        if tool_name == "open_compartment":
            return self._validate_open_compartment(raw_args, state)

        if tool_name == "confirm_delivery":
            return self._validate_confirm_delivery(raw_args)

        if tool_name == "return_to_base":
            return self._validate_return_to_base(raw_args, state)

        return GuardDecision("DENY", f"未處理的工具：{tool_name}", tool_name)

    def _parse_compartment_id(self, raw_args: Dict[str, Any]) -> Optional[int]:
        raw_val = raw_args.get("compartment_id")
        if raw_val is None or isinstance(raw_val, bool):
            return None
        try:
            cid = int(raw_val)
        except (TypeError, ValueError):
            return None
        return cid if cid in self.config.compartments else None

    def _validate_delivery(self, raw_args: Dict[str, Any], state: RobotState) -> GuardDecision:
        if state.moving:
            return GuardDecision("DENY", "車輛正在行駛中，請先取消或等待目前任務完成再派新任務。", "deliver_medicine")

        if state.open_compartments:
            return GuardDecision(
                "DENY",
                f"藥格 {state.open_compartments} 尚未關閉，發車前請先關妥所有藥格。",
                "deliver_medicine",
            )

        if state.battery_pct < self.config.safety.min_battery_for_delivery_pct:
            return GuardDecision(
                "DENY",
                f"電量過低（{state.battery_pct:.0f}% < {self.config.safety.min_battery_for_delivery_pct}%），禁止派送新任務，請先回充電座。",
                "deliver_medicine",
            )

        raw_room = str(raw_args.get("room_id", "")).strip()
        loc = self.config.resolve_location(raw_room, expected_type="ward")
        if not loc:
            valid_wards = "、".join(self.config.ward_ids())
            return GuardDecision(
                "DENY",
                f"無效或不在白名單內的病房「{raw_room or '未提供'}」。目前核准病房：{valid_wards}。",
                "deliver_medicine",
            )

        cid = self._parse_compartment_id(raw_args)
        if cid is None:
            return GuardDecision(
                "DENY",
                f"藥格編號無效，請指定 {self.config.compartments} 其中之一。",
                "deliver_medicine",
            )

        patient_name = str(raw_args.get("patient_name", "")).strip()
        norm_args: Dict[str, Any] = {
            "room_id": loc.id,
            "room_label": loc.label,
            "compartment_id": cid,
        }
        if patient_name:
            norm_args["patient_name"] = patient_name

        patient_note = f"（收藥人：{patient_name}）" if patient_name else ""
        if "deliver_medicine" in self.config.safety.require_confirmation_actions:
            prompt = f"請二次確認：將 {cid} 號藥格送往 {loc.label}{patient_note}？回覆「確認」執行或「取消」放棄。"
            return GuardDecision("REQUIRE_CONFIRMATION", "高風險送藥動作需二次確認", "deliver_medicine", norm_args, prompt)

        return GuardDecision("ALLOW", "送藥參數驗證通過", "deliver_medicine", norm_args)

    def _validate_open_compartment(self, raw_args: Dict[str, Any], state: RobotState) -> GuardDecision:
        if state.moving and not self.config.safety.allow_open_compartment_while_moving:
            return GuardDecision("DENY", "車輛行駛中禁止開啟藥格，請等待車輛完全停止。", "open_compartment")

        cid = self._parse_compartment_id(raw_args)
        if cid is None:
            return GuardDecision(
                "DENY",
                f"藥格編號無效，請指定 {self.config.compartments} 其中之一。",
                "open_compartment",
            )

        norm_args = {"compartment_id": cid}
        if "open_compartment" in self.config.safety.require_confirmation_actions:
            prompt = f"請二次確認：解鎖並開啟 {cid} 號藥格？回覆「確認」執行或「取消」放棄。"
            return GuardDecision("REQUIRE_CONFIRMATION", "藥格解鎖需二次確認", "open_compartment", norm_args, prompt)

        return GuardDecision("ALLOW", "開啟藥格參數驗證通過", "open_compartment", norm_args)

    def _validate_confirm_delivery(self, raw_args: Dict[str, Any]) -> GuardDecision:
        cid = self._parse_compartment_id(raw_args)
        if cid is None:
            return GuardDecision(
                "DENY",
                f"請提供正確的領藥藥格編號（{self.config.compartments}）。",
                "confirm_delivery",
            )
        return GuardDecision("ALLOW", "領藥完成確認通過", "confirm_delivery", {"compartment_id": cid})

    def _validate_return_to_base(self, raw_args: Dict[str, Any], state: RobotState) -> GuardDecision:
        if state.open_compartments:
            return GuardDecision(
                "DENY",
                f"藥格 {state.open_compartments} 尚未關閉，返回據點前請先關妥藥格。",
                "return_to_base",
            )

        raw_target = str(raw_args.get("target", "")).strip()
        loc = self.config.resolve_location(raw_target)
        if not loc or loc.type not in ("base", "charger", "station"):
            return GuardDecision(
                "DENY",
                f"無效的返航據點「{raw_target}」，僅支援藥局（pharmacy）、充電座（charging_dock）或護理站（nurse_station_3f）。",
                "return_to_base",
            )

        # 低電量時只允許回充電座
        if state.battery_pct < self.config.safety.critical_battery_pct and loc.id != "charging_dock":
            return GuardDecision(
                "DENY",
                f"電量已達危險水位（{state.battery_pct:.0f}%），僅允許返回充電座（charging_dock）。",
                "return_to_base",
            )

        return GuardDecision("ALLOW", "返航據點驗證通過", "return_to_base", {"target": loc.id, "target_label": loc.label})

    def _validate_medication_lookup(self, raw_args: Dict[str, Any]) -> GuardDecision:
        norm: Dict[str, Any] = {}
        if raw_args.get("compartment_id") is not None:
            cid = self._parse_compartment_id(raw_args)
            if cid is None:
                return GuardDecision(
                    "DENY",
                    f"查詢藥品衛教的藥格編號無效，請指定 {self.config.compartments} 其中之一。",
                    "lookup_medication_info",
                )
            norm["compartment_id"] = cid

        drug_name = str(raw_args.get("drug_name", "")).strip()
        if drug_name:
            norm["drug_name"] = drug_name

        if not norm:
            return GuardDecision("DENY", "請提供要查詢的藥格編號或藥品名稱。", "lookup_medication_info")
        return GuardDecision("ALLOW", "藥品衛教查詢放行", "lookup_medication_info", norm)

    def make_pending_action(self, decision: GuardDecision, now: Optional[float] = None) -> PendingAction:
        ts = now if now is not None else time.time()
        return PendingAction(
            tool_name=decision.tool_name,
            arguments=dict(decision.normalized_args),
            prompt=decision.confirmation_prompt,
            created_at=ts,
            expires_at=ts + self.config.safety.confirmation_timeout_sec,
        )
