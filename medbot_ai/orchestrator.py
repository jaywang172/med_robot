"""智慧送藥車一條龍全自動閉環總排程器（Orchestrator）。

完整流程：
  護理站建立派單 -> 寫入本地藥格配藥庫 -> SafetyGuard 安全檢核 -> Nav2 導航前往病房
  -> 抵達停穩 -> 小藥台灣口語關懷 -> 紅旗不適檢測 -> 領藥身分核對（生日四碼/手環 QR）
  -> 開啟藥格＋多輪用藥問答 -> 選配拍照 -> 壓縮護理交班摘要回傳看板＋清空上下文
  -> 自動返航藥局待命

用法：
  # 1. 本地／連 Jetson 一鍵跑完整閉環示範（無需外接硬體）
  python3 -m medbot_ai.orchestrator --demo-once --llm-url http://100.106.178.10:8080

  # 2. 常駐輪詢護理站看板任務佇列
  python3 -m medbot_ai.orchestrator --station-url http://127.0.0.1:8090 --llm-url http://127.0.0.1:8080
"""

from __future__ import annotations

import argparse
import json
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, Optional

from medbot_ai.camera_reporter import (
    CameraCapture,
    MockCameraCapture,
    NurseStationReporter,
    OnDemandUSBCamera,
)
from medbot_ai.config import HospitalConfig, load_hospital_config
from medbot_ai.llm_client import LLMClient, LlamaServerClient, RuleBasedMockLLMClient
from medbot_ai.medication_db import MedicationDB
from medbot_ai.patient_care import PatientCareSession
from medbot_ai.ros2_bridge import MockRobotBridge, RobotBridge, Ros2Nav2Bridge
from medbot_ai.safety_guard import SafetyGuard
from medbot_ai.voice_io import MockVoiceIO, VoiceIO


class MedBotOrchestrator:
    """串接護理站派單、安全護欄、導航、病房關懷、交班壓縮與自動返航的總指揮。"""

    def __init__(
        self,
        config: HospitalConfig,
        llm_client: LLMClient,
        bridge: RobotBridge,
        voice: VoiceIO,
        med_db: MedicationDB,
        reporter: NurseStationReporter,
        camera: Optional[CameraCapture] = None,
        station_url: Optional[str] = None,
        auto_return_base: str = "pharmacy",
    ) -> None:
        self.config = config
        self.llm = llm_client
        self.bridge = bridge
        self.voice = voice
        self.med_db = med_db
        self.reporter = reporter
        self.camera = camera
        self.guard = SafetyGuard(config)
        self.station_url = station_url.rstrip("/") if station_url else None
        self.auto_return_base = auto_return_base

    def _update_task_status(self, task_id: str, status: str, note: str) -> None:
        if not self.station_url or not task_id:
            return
        req = urllib.request.Request(
            f"{self.station_url}/api/tasks/{task_id}/status",
            data=json.dumps({"status": status, "status_note": note}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=4.0):
                pass
        except urllib.error.URLError:
            pass

    def poll_next_task(self) -> Optional[Dict[str, Any]]:
        if not self.station_url:
            return None
        try:
            with urllib.request.urlopen(f"{self.station_url}/api/tasks/next", timeout=4.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                return data.get("task")
        except Exception:
            return None

    def execute_dispatch_task(self, task: Dict[str, Any]) -> Dict[str, Any]:
        """執行單筆完整送藥閉環任務。"""
        task_id = str(task.get("task_id", "local_task"))
        room_id = str(task["room_id"])
        compartment_id = int(task["compartment_id"])
        patient_name = str(task.get("patient_name", "病患"))
        birth_mmdd = str(task.get("birth_mmdd", ""))
        wristband_qr = str(task.get("wristband_qr", ""))
        license_nos = list(task.get("license_nos") or [])
        require_id = bool(task.get("require_identity_verify", True))
        cam_on = bool(task.get("camera_enabled", False))

        # 1. 若派單有指定藥品清單，同步寫入本地藥格資料庫
        if license_nos:
            self.med_db.assign_compartment(
                compartment_id=compartment_id,
                room_id=room_id,
                patient_name=patient_name,
                license_nos=license_nos,
                birth_mmdd=birth_mmdd,
                wristband_qr=wristband_qr,
            )

        # 2. 安全護欄驗證（白名單、藥格、電量、急停鎖定）
        state = self.bridge.get_state()
        decision = self.guard.validate(
            "deliver_medicine",
            {"room_id": room_id, "compartment_id": compartment_id, "patient_name": patient_name},
            state,
        )
        if decision.decision == "DENY":
            self._update_task_status(task_id, "REJECTED", decision.reason)
            return {"ok": False, "stage": "safety_guard", "reason": decision.reason}

        # 3. 派發 Nav2 導航前往病房
        ward_loc = self.config.resolve_location(decision.normalized_args["room_id"], expected_type="ward")
        assert ward_loc is not None
        self._update_task_status(task_id, "NAVIGATING", f"正在前往 {ward_loc.label}")
        nav_msg = self.bridge.navigate_to(
            ward_loc,
            task_meta={"task_id": task_id, "compartment_id": compartment_id, "patient_name": patient_name},
        )

        # 模擬底盤自動抵達；實機 ROS 2 環境由 Nav2 goal result 回呼確認抵達停穩
        if isinstance(self.bridge, MockRobotBridge):
            self.bridge.arrive_for_simulation()

        # 4. 抵達病房停穩 -> 啟動小藥關懷、身分核對、多輪衛教問答、選配拍照、壓縮交班回傳
        self._update_task_status(task_id, "AT_WARD", f"已抵達 {ward_loc.label}，進行病患關懷與領藥核對")
        session = PatientCareSession(
            voice=self.voice,
            bridge=self.bridge,
            reporter=self.reporter,
            camera=self.camera,
            camera_enabled=cam_on and (self.camera is not None),
            llm_client=self.llm,
            med_db=self.med_db,
        )
        care_out = session.run_arrival_care(
            room_id=ward_loc.id,
            compartment_id=compartment_id,
            patient_name=patient_name,
            require_identity_verify=require_id,
            expected_birth_mmdd=birth_mmdd,
            expected_qr=wristband_qr,
        )
        report = care_out["report"]

        # 5. 若無開啟中藥格且非急停，自動返航藥局（若電量過低則自動轉往充電座）
        final_status = "HIGH_ALERT" if report.alert_level == "HIGH_ALERT" else "COMPLETED"
        cur_state = self.bridge.get_state()
        return_target = (
            "charging_dock"
            if cur_state.battery_pct < self.config.safety.min_battery_for_delivery_pct
            else self.auto_return_base
        )
        return_msg = ""
        ret_dec = self.guard.validate("return_to_base", {"target": return_target}, cur_state)
        if ret_dec.decision == "ALLOW":
            base_loc = self.config.resolve_location(ret_dec.normalized_args["target"])
            if base_loc:
                self._update_task_status(task_id, "RETURNING", f"交班完成，返回 {base_loc.label}")
                return_msg = self.bridge.navigate_to(base_loc, task_meta={"task_type": "auto_return"})
                if isinstance(self.bridge, MockRobotBridge):
                    self.bridge.arrive_for_simulation()

        self._update_task_status(task_id, final_status, report.handover_summary)
        return {
            "ok": True,
            "task_id": task_id,
            "nav_msg": nav_msg,
            "return_msg": return_msg,
            "report": report,
            "dispatch": care_out["dispatch"],
        }


def main() -> int:
    parser = argparse.ArgumentParser(description="智慧送藥車全自動閉環總排程器")
    parser.add_argument("--station-url", default=None, help="護理站伺服器位址（如 http://127.0.0.1:8090）")
    parser.add_argument("--llm-url", default="http://127.0.0.1:8080", help="llama-server 位址")
    parser.add_argument("--mock-llm", action="store_true", help="使用離線模擬 LLM")
    parser.add_argument("--ros2", action="store_true", help="使用真實 ROS 2 Nav2 橋接")
    parser.add_argument("--usb-camera", action="store_true", help="使用實體 USB 鏡頭抓拍")
    parser.add_argument("--demo-once", action="store_true", help="單次執行完整閉環示範")
    parser.add_argument("--poll-interval", type=float, default=2.0)
    args = parser.parse_args()

    cfg = load_hospital_config()
    llm: LLMClient = RuleBasedMockLLMClient() if args.mock_llm else LlamaServerClient(base_url=args.llm_url)
    bridge: RobotBridge = Ros2Nav2Bridge(cfg) if args.ros2 else MockRobotBridge()
    camera: CameraCapture = OnDemandUSBCamera() if args.usb_camera else MockCameraCapture()
    reporter = NurseStationReporter(endpoint_url=args.station_url)
    med_db = MedicationDB()

    if args.demo_once:
        voice = MockVoiceIO(
            scripted_replies=[
                "昨晚睡不好傷口有點痠，但可以領藥",
                "五月十二號",
                "這顆胃藥要飯前還是飯後吃？",
                "好喔領完關門了謝謝小藥",
            ]
        )
        orch = MedBotOrchestrator(cfg, llm, bridge, voice, med_db, reporter, camera=camera, station_url=args.station_url)
        res = orch.execute_dispatch_task(
            {
                "task_id": "demo_001",
                "room_id": "302",
                "compartment_id": 1,
                "patient_name": "王先生",
                "birth_mmdd": "0512",
                "license_nos": ["DEMO-ACET-500", "DEMO-OMEP-20"],
                "require_identity_verify": True,
                "camera_enabled": True,
            }
        )
        rep = res["report"]
        print("=== 全自動閉環示範完成 ===")
        print("導航去程：", res["nav_msg"])
        print("壓縮交班：", rep.handover_summary)
        print("警示／狀態：", rep.alert_level, "/", rep.delivery_status)
        print("自動返航：", res["return_msg"])
        return 0

    voice = MockVoiceIO()
    orch = MedBotOrchestrator(cfg, llm, bridge, voice, med_db, reporter, camera=camera, station_url=args.station_url)
    print(f"送藥車總排程器啟動，持續輪詢護理站：{args.station_url}")
    try:
        while True:
            task = orch.poll_next_task()
            if task:
                print(f"\n[領取派單] {task['task_id']} -> {task['room_id']} 房 {task['patient_name']}")
                orch.execute_dispatch_task(task)
            time.sleep(args.poll_interval)
    except KeyboardInterrupt:
        print("\n排程器已停止。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
