"""送藥車核心控制器：整合急停快速通道、LLM、安全護欄、二次確認狀態機與 ROS 2 橋接。"""

from __future__ import annotations

import time
from typing import Any, Dict, Optional

from medbot_ai.config import HospitalConfig
from medbot_ai.llm_client import LLMClient
from medbot_ai.medication_db import MedicationDB
from medbot_ai.ros2_bridge import RobotBridge
from medbot_ai.safety_guard import PendingAction, SafetyGuard


class MedBotController:
    # 緊急停止不經由 LLM，直接在毫秒級攔截觸發
    ESTOP_KEYWORDS = ("急停", "緊急停止", "馬上停", "立刻停", "立即停止", "停下來")
    CONFIRM_KEYWORDS = ("確認", "確定", "好", "好的", "是", "執行", "yes", "ok", "y")
    REJECT_KEYWORDS = ("取消", "不要", "不用", "否", "算了", "放棄", "no", "n")

    def __init__(
        self,
        config: HospitalConfig,
        llm_client: LLMClient,
        bridge: RobotBridge,
        guard: Optional[SafetyGuard] = None,
        med_db: Optional[MedicationDB] = None,
    ) -> None:
        self.config = config
        self.llm = llm_client
        self.bridge = bridge
        self.guard = guard or SafetyGuard(config)
        self.med_db = med_db or MedicationDB()
        self.pending_action: Optional[PendingAction] = None

    def handle_utterance(self, utterance: str, now: Optional[float] = None) -> str:
        text = utterance.strip()
        if not text:
            return "沒有偵測到指令，請再說一次。"

        ts = now if now is not None else time.time()

        # 1. 最高優先級：急停快速通道（不等待 LLM，直接剎車）
        if any(kw in text for kw in self.ESTOP_KEYWORDS):
            self.pending_action = None
            return self.bridge.emergency_stop()

        # 2. 檢查是否有待二次確認的高風險動作
        if self.pending_action is not None:
            if self.pending_action.is_expired(ts):
                expired_tool = self.pending_action.tool_name
                self.pending_action = None
                return f"前一個待確認動作（{expired_tool}）已超過 {self.config.safety.confirmation_timeout_sec} 秒逾時失效，請重新下達指令。"

            low = text.lower()
            if low in self.CONFIRM_KEYWORDS or any(k in text for k in ("確認執行", "確定執行", "確認送藥")):
                action = self.pending_action
                self.pending_action = None
                return self._execute_verified_tool(action.tool_name, action.arguments)

            if low in self.REJECT_KEYWORDS or "取消" in text:
                self.pending_action = None
                return "已取消該待確認操作。"

            return f"目前有一筆待確認操作：{self.pending_action.prompt}"

        # 3. 呼叫 LLM 進行語意理解與 Function Calling
        resp = self.llm.infer(text)
        if resp.error:
            return f"語音理解服務暫時異常（{resp.error}），車輛保持安全待命。"

        if not resp.tool_calls:
            return resp.content or "請問您需要送藥到哪一間病房以及幾號藥格？"

        # 安全策略：單次指令僅執行第一個工具呼叫，避免模型一次批次開多個藥格
        call = resp.tool_calls[0]
        state = self.bridge.get_state()
        decision = self.guard.validate(call.name, call.arguments, state)

        if decision.decision == "DENY":
            return f"【安全攔截】{decision.reason}"

        if decision.decision == "REQUIRE_CONFIRMATION":
            self.pending_action = self.guard.make_pending_action(decision, now=ts)
            return decision.confirmation_prompt

        return self._execute_verified_tool(decision.tool_name, decision.normalized_args)

    def _execute_verified_tool(self, tool_name: str, args: Dict[str, Any]) -> str:
        # 二次確認通過後，執行前再重檢一次即時車輛狀態（避免等待期間電量驟降或進入急停）
        state = self.bridge.get_state()
        if tool_name != "emergency_stop" and state.mode == "EMERGENCY_STOPPED":
            return "【安全攔截】車輛目前處於急停鎖定狀態，無法執行動作。"

        if tool_name == "emergency_stop":
            return self.bridge.emergency_stop()

        if tool_name == "cancel_task":
            return self.bridge.cancel_navigation()

        if tool_name == "get_robot_status":
            loc = self.config.resolve_location(state.current_location)
            loc_label = loc.label if loc else state.current_location
            open_str = ", ".join(str(c) for c in state.open_compartments) if state.open_compartments else "全部關閉"
            return (
                f"目前位置：{loc_label}｜狀態：{state.mode}｜"
                f"電量：{state.battery_pct:.0f}%｜開啟中藥格：{open_str}"
            )

        if tool_name == "deliver_medicine":
            loc = self.config.resolve_location(args["room_id"], expected_type="ward")
            if not loc:
                return f"【安全攔截】找不到病房座標：{args['room_id']}"
            return self.bridge.navigate_to(
                loc,
                task_meta={
                    "task_type": "deliver_medicine",
                    "compartment_id": args["compartment_id"],
                    "patient_name": args.get("patient_name", ""),
                },
            )

        if tool_name == "open_compartment":
            if state.moving and not self.config.safety.allow_open_compartment_while_moving:
                return "【安全攔截】車輛目前正在移動，無法開啟藥格。"
            return self.bridge.open_compartment(int(args["compartment_id"]))

        if tool_name == "confirm_delivery":
            return self.bridge.confirm_delivery(int(args["compartment_id"]))

        if tool_name == "return_to_base":
            loc = self.config.resolve_location(args["target"])
            if not loc:
                return f"【安全攔截】找不到據點座標：{args['target']}"
            return self.bridge.navigate_to(loc, task_meta={"task_type": "return_to_base"})

        if tool_name == "lookup_medication_info":
            if "compartment_id" in args:
                cid = int(args["compartment_id"])
                recs = self.med_db.lookup_by_compartment(cid)
                return self.med_db.format_patient_guide(recs, header=f"【{cid} 號藥格用藥衛教】")
            q = str(args.get("drug_name", "")).strip()
            recs = self.med_db.lookup_by_name(q)
            return self.med_db.format_patient_guide(recs, header=f"【藥品衛教查詢：{q}】")

        return f"【安全攔截】未知工具：{tool_name}"
