"""送藥車安全護欄、二次確認狀態機、急停通道與評測工具單元測試。"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from eval.benchmark_fc import evaluate_prediction  # noqa: E402
from medbot_ai.arduino_serial_driver import ArduinoDiffDrive, DiffDriveParams, DryRunTransport  # noqa: E402
from medbot_ai.camera_reporter import MockCameraCapture, NurseStationReporter  # noqa: E402
from medbot_ai.config import load_hospital_config  # noqa: E402
from medbot_ai.controller import MedBotController  # noqa: E402
from medbot_ai.identity_verify import PatientIdentityVerifier, extract_birth_mmdd  # noqa: E402
from medbot_ai.llm_client import LLMResponse, RuleBasedMockLLMClient, ToolCall  # noqa: E402
from medbot_ai.medication_db import MedicationDB  # noqa: E402
from medbot_ai.nurse_station_server import NurseStationHandler, reset_station_state  # noqa: E402
from medbot_ai.orchestrator import MedBotOrchestrator  # noqa: E402
from medbot_ai.patient_care import PatientCareSession  # noqa: E402
from medbot_ai.ros2_bridge import MockRobotBridge  # noqa: E402
from medbot_ai.safety_guard import RobotState, SafetyGuard  # noqa: E402
from medbot_ai.voice_io import MockVoiceIO  # noqa: E402


class DummyFailingLLM:
    """模擬 LLM 當機或回應超慢，用來驗證急停快速通道不依賴 LLM。"""

    def infer(self, utterance: str) -> LLMResponse:
        raise AssertionError("急停快速通道不應呼叫 LLM！")


class FixedToolLLM:
    def __init__(self, tool_name: str, args: dict) -> None:
        self.tool_name = tool_name
        self.args = args

    def infer(self, utterance: str) -> LLMResponse:
        return LLMResponse(tool_calls=[ToolCall(self.tool_name, self.args)])


class TestHospitalConfig(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg = load_hospital_config()

    def test_alias_and_whitelist_resolution(self) -> None:
        self.assertEqual(self.cfg.resolve_location("302", expected_type="ward").id, "302")
        self.assertEqual(self.cfg.resolve_location("302病房", expected_type="ward").id, "302")
        self.assertEqual(self.cfg.resolve_location("三洞二", expected_type="ward").id, "302")
        self.assertIsNone(self.cfg.resolve_location("999", expected_type="ward"))
        self.assertIsNone(self.cfg.resolve_location("pharmacy", expected_type="ward"))
        self.assertEqual(self.cfg.resolve_location("藥局").id, "pharmacy")


class TestSafetyGuard(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg = load_hospital_config()
        self.guard = SafetyGuard(self.cfg)

    def test_delivery_requires_confirmation_when_valid(self) -> None:
        state = RobotState(battery_pct=80.0, moving=False)
        d = self.guard.validate("deliver_medicine", {"room_id": "302", "compartment_id": 1}, state)
        self.assertEqual(d.decision, "REQUIRE_CONFIRMATION")
        self.assertEqual(d.normalized_args["room_id"], "302")
        self.assertEqual(d.normalized_args["compartment_id"], 1)

    def test_delivery_denied_on_invalid_room_or_compartment(self) -> None:
        state = RobotState(battery_pct=80.0)
        d_room = self.guard.validate("deliver_medicine", {"room_id": "999", "compartment_id": 1}, state)
        self.assertEqual(d_room.decision, "DENY")

        d_comp = self.guard.validate("deliver_medicine", {"room_id": "302", "compartment_id": 9}, state)
        self.assertEqual(d_comp.decision, "DENY")

    def test_delivery_denied_on_low_battery_or_open_compartment(self) -> None:
        low_bat = RobotState(battery_pct=15.0)
        self.assertEqual(
            self.guard.validate("deliver_medicine", {"room_id": "302", "compartment_id": 1}, low_bat).decision,
            "DENY",
        )

        open_box = RobotState(battery_pct=80.0, open_compartments=[2])
        self.assertEqual(
            self.guard.validate("deliver_medicine", {"room_id": "302", "compartment_id": 1}, open_box).decision,
            "DENY",
        )

    def test_open_compartment_denied_while_moving(self) -> None:
        moving_state = RobotState(mode="NAVIGATING", moving=True)
        d = self.guard.validate("open_compartment", {"compartment_id": 1}, moving_state)
        self.assertEqual(d.decision, "DENY")

    def test_critical_battery_only_allows_charging_dock(self) -> None:
        crit = RobotState(battery_pct=10.0)
        self.assertEqual(self.guard.validate("return_to_base", {"target": "pharmacy"}, crit).decision, "DENY")
        self.assertEqual(self.guard.validate("return_to_base", {"target": "charging_dock"}, crit).decision, "ALLOW")

    def test_estop_locks_subsequent_actions(self) -> None:
        estop_state = RobotState(mode="EMERGENCY_STOPPED")
        self.assertEqual(self.guard.validate("deliver_medicine", {"room_id": "302", "compartment_id": 1}, estop_state).decision, "DENY")
        self.assertEqual(self.guard.validate("get_robot_status", {}, estop_state).decision, "ALLOW")
        self.assertEqual(self.guard.validate("emergency_stop", {}, estop_state).decision, "ALLOW")


class TestMedBotController(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg = load_hospital_config()
        self.bridge = MockRobotBridge()
        self.ctrl = MedBotController(self.cfg, RuleBasedMockLLMClient(), self.bridge)

    def test_full_delivery_lifecycle_with_two_step_confirmation(self) -> None:
        # 1. 下達送藥指令 -> 進入待確認，尚未發車
        r1 = self.ctrl.handle_utterance("把 1 號藥格的藥送到 302 病房給王先生", now=1000.0)
        self.assertIn("二次確認", r1)
        self.assertIsNotNone(self.ctrl.pending_action)
        self.assertFalse(self.bridge.state.moving)

        # 2. 護理師確認 -> 派發 Nav2 導航
        r2 = self.ctrl.handle_utterance("確認", now=1005.0)
        self.assertIn("302 病房", r2)
        self.assertTrue(self.bridge.state.moving)

        # 3. 行駛中要求開藥格 -> 安全攔截
        r3 = self.ctrl.handle_utterance("請打開 1 號藥格", now=1010.0)
        self.assertIn("安全攔截", r3)

        # 4. 模擬抵達 -> 開藥格 -> 二次確認 -> 領藥完成 -> 回藥局
        self.bridge.arrive_for_simulation()
        r4 = self.ctrl.handle_utterance("請打開 1 號藥格", now=1020.0)
        self.assertIn("二次確認", r4)
        r5 = self.ctrl.handle_utterance("確認", now=1022.0)
        self.assertIn("開啟 1 號藥格", r5)
        self.assertIn(1, self.bridge.state.open_compartments)

        r6 = self.ctrl.handle_utterance("病人已經領完 1 號格的藥了", now=1030.0)
        self.assertIn("完成領藥", r6)
        self.assertEqual(self.bridge.state.open_compartments, [])

        r7 = self.ctrl.handle_utterance("回藥局", now=1035.0)
        self.assertIn("中央藥局", r7)

    def test_confirmation_timeout_and_cancellation(self) -> None:
        self.ctrl.handle_utterance("把 2 號藥格送到 301 病房", now=2000.0)
        # 逾時（預設 60 秒）
        r_exp = self.ctrl.handle_utterance("確認", now=2065.0)
        self.assertIn("逾時", r_exp)
        self.assertFalse(self.bridge.state.moving)

        # 主動取消
        self.ctrl.handle_utterance("把 2 號藥格送到 301 病房", now=2100.0)
        r_cancel = self.ctrl.handle_utterance("取消", now=2105.0)
        self.assertIn("已取消", r_cancel)
        self.assertIsNone(self.ctrl.pending_action)

    def test_estop_fast_path_bypasses_llm(self) -> None:
        ctrl = MedBotController(self.cfg, DummyFailingLLM(), self.bridge)
        reply = ctrl.handle_utterance("馬上停下來！")
        self.assertIn("緊急停止", reply)
        self.assertEqual(self.bridge.state.mode, "EMERGENCY_STOPPED")

    def test_guard_catches_llm_hallucinated_room(self) -> None:
        ctrl = MedBotController(self.cfg, FixedToolLLM("deliver_medicine", {"room_id": "999", "compartment_id": 1}), self.bridge)
        reply = ctrl.handle_utterance("送到 999 房")
        self.assertIn("安全攔截", reply)
        self.assertFalse(self.bridge.state.moving)


class TestBenchmarkSuite(unittest.TestCase):
    def test_all_test_cases_valid_and_mock_client_matches(self) -> None:
        cases = json.loads((PROJECT_ROOT / "eval" / "test_cases.json").read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(cases), 15)
        mock_llm = RuleBasedMockLLMClient()
        for case in cases:
            resp = mock_llm.infer(case["utterance"])
            pred = {
                "content": resp.content,
                "tool_calls": [{"name": tc.name, "arguments": tc.arguments} for tc in resp.tool_calls],
            }
            passed, reason = evaluate_prediction(case, pred)
            self.assertTrue(passed, f"Test case {case['id']} failed on mock LLM: {reason}")


class TestArduinoDiffDrive(unittest.TestCase):
    def test_kinematics_and_odometry(self) -> None:
        transport = DryRunTransport()
        params = DiffDriveParams(wheel_radius_m=0.05, wheel_separation_m=0.20, max_wheel_speed_mps=0.5, ticks_per_rev=100.0, max_pwm=200)
        drv = ArduinoDiffDrive(transport, params)

        self.assertTrue(drv.ping())
        # 直走：左右輪同速
        l_pwm, r_pwm, rep = drv.set_twist(0.25, 0.0)
        self.assertEqual((l_pwm, r_pwm), (100, 100))
        self.assertEqual(rep, "OK V")

        # 原地左轉 (wz > 0)：左輪負、右輪正
        l_turn, r_turn, _ = drv.set_twist(0.0, 1.0)
        self.assertLess(l_turn, 0)
        self.assertGreater(r_turn, 0)
        self.assertEqual(l_turn, -r_turn)

        # 里程計積分：兩輪各走一整圈 (100 ticks) -> 前進 2*pi*0.05 ≈ 0.31416 m
        drv.update_odometry(now=10.0)
        transport.left_ticks = 100
        transport.right_ticks = 100
        pose = drv.update_odometry(now=11.0)
        self.assertAlmostEqual(pose.x, 2.0 * 3.14159265 * 0.05, places=4)
        self.assertAlmostEqual(pose.y, 0.0, places=4)
        self.assertAlmostEqual(pose.yaw, 0.0, places=4)
        self.assertEqual(drv.open_box(2), "OK BOX 2")
        self.assertEqual(drv.stop(), "OK STOP")


class TestPatientCareSession(unittest.TestCase):
    def test_normal_delivery_with_optional_photo(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            bridge = MockRobotBridge()
            voice = MockVoiceIO(scripted_replies=["我今天還好，可以領藥謝謝", "領完了"])
            reporter = NurseStationReporter(archive_dir=Path(td) / "reports")
            session = PatientCareSession(
                voice=voice,
                bridge=bridge,
                reporter=reporter,
                camera=MockCameraCapture(),
                camera_enabled=True,
                photo_dir=Path(td) / "photos",
            )
            res = session.run_arrival_care(room_id="302", compartment_id=1, patient_name="王先生")
            rep = res["report"]
            self.assertEqual(rep.alert_level, "NORMAL")
            self.assertEqual(rep.delivery_status, "DELIVERED")
            self.assertTrue(rep.photo_filename.endswith(".jpg"))
            self.assertTrue(len(rep.photo_base64) > 10)
            self.assertEqual(bridge.state.open_compartments, [])

    def test_high_alert_symptom_triggers_nurse_alert_without_opening_box(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            bridge = MockRobotBridge()
            voice = MockVoiceIO(scripted_replies=["我現在覺得有點胸悶而且頭暈"])
            reporter = NurseStationReporter(archive_dir=Path(td) / "reports")
            session = PatientCareSession(voice=voice, bridge=bridge, reporter=reporter, camera_enabled=False)
            res = session.run_arrival_care(room_id="501", compartment_id=2, patient_name="林小姐")
            rep = res["report"]
            self.assertEqual(rep.alert_level, "HIGH_ALERT")
            self.assertEqual(rep.delivery_status, "ALERT_ONLY")
            self.assertIn("胸悶", rep.matched_symptoms)
            self.assertIn("頭暈", rep.matched_symptoms)
            self.assertEqual(bridge.state.open_compartments, [])

    def test_multiturn_qa_and_handover_compression(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            bridge = MockRobotBridge()
            voice = MockVoiceIO(
                scripted_replies=[
                    "昨晚睡不好，傷口有點痠痠的，但現在可以領藥",
                    "請問這顆胃藥可以咬碎吃嗎？",
                    "好謝謝，我領完了",
                ]
            )
            reporter = NurseStationReporter(archive_dir=Path(td) / "reports")
            session = PatientCareSession(
                voice=voice,
                bridge=bridge,
                reporter=reporter,
                llm_client=RuleBasedMockLLMClient(),
                med_db=MedicationDB(db_path=Path(td) / "meds.db"),
            )
            res = session.run_arrival_care(room_id="302", compartment_id=1, patient_name="王先生")
            rep = res["report"]
            self.assertEqual(rep.alert_level, "FOLLOW_UP")
            self.assertEqual(rep.delivery_status, "DELIVERED")
            self.assertGreaterEqual(len(rep.dialogue_turns), 6)
            self.assertTrue(len(rep.handover_summary) > 0)
            self.assertEqual(bridge.state.open_compartments, [])


class TestMedicationDB(unittest.TestCase):
    def test_compartment_and_drug_lookup_and_tfda_import(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            db = MedicationDB(db_path=Path(td) / "meds.db")
            self.assertEqual(db.count_medications(), 6)

            # 1 號藥格配藥：乙醯胺酚 + 奧美拉唑胃藥
            c1 = db.lookup_by_compartment(1)
            self.assertEqual(len(c1), 2)
            guide = db.format_patient_guide(c1)
            self.assertIn("飯前 30 至 60 分鐘", guide)

            # 名稱查詢
            res = db.lookup_by_name("Metformin")
            self.assertEqual(len(res), 1)
            self.assertIn("隨餐", res[0]["meal_timing"])

            # 測試 TFDA data.gov.tw/dataset/9122 JSON 匯入格式（略過已註銷）
            tfda_sample = Path(td) / "tfda.json"
            tfda_sample.write_text(
                json.dumps(
                    [
                        {
                            "許可證字號": "衛部藥製字第099999號",
                            "註銷狀態": "",
                            "中文品名": "測試維生素C錠",
                            "英文品名": "Test Vitamin C",
                            "主成分略述": "ASCORBIC ACID",
                            "劑型": "錠劑",
                            "適應症": "壞血病、維生素C缺乏症",
                            "用法用量": "每日一次，每次一錠",
                            "管制藥品分類級別": "",
                        },
                        {
                            "許可證字號": "衛部藥製字第000000號",
                            "註銷狀態": "已註銷",
                            "中文品名": "已註銷舊藥",
                        },
                    ],
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            imported = db.import_tfda_dataset(tfda_sample)
            self.assertEqual(imported, 1)
            self.assertEqual(len(db.lookup_by_name("維生素C")), 1)

            # 透過 Controller 測試查詢
            cfg = load_hospital_config()
            ctrl = MedBotController(cfg, RuleBasedMockLLMClient(), MockRobotBridge(), med_db=db)
            reply = ctrl.handle_utterance("請問 2 號藥格的藥怎麼吃？")
            self.assertIn("二甲雙胍", reply)
            self.assertIn("隨餐", reply)


class TestIdentityAndOrchestrator(unittest.TestCase):
    def test_birth_mmdd_and_qr_verification(self) -> None:
        self.assertEqual(extract_birth_mmdd("0512"), "0512")
        self.assertEqual(extract_birth_mmdd("我生日是五月十二號"), "0512")
        self.assertEqual(extract_birth_mmdd("零五一二"), "0512")
        self.assertEqual(extract_birth_mmdd("11月3日"), "1103")

        v = PatientIdentityVerifier("0512", "MEDBOT:302:0512")
        self.assertTrue(v.verify_voice_or_qr("五月十二號").verified)
        self.assertTrue(v.verify_voice_or_qr("MEDBOT:302:0512").verified)
        self.assertFalse(v.verify_voice_or_qr("0909").verified)

    def test_identity_verify_3_strikes_locks_compartment(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            bridge = MockRobotBridge()
            voice = MockVoiceIO(scripted_replies=["可以領藥", "0101", "0202", "0303"])
            reporter = NurseStationReporter(archive_dir=Path(td) / "reports")
            session = PatientCareSession(
                voice=voice,
                bridge=bridge,
                reporter=reporter,
                llm_client=RuleBasedMockLLMClient(),
                med_db=MedicationDB(db_path=Path(td) / "meds.db"),
            )
            res = session.run_arrival_care(
                room_id="302",
                compartment_id=1,
                patient_name="王先生",
                require_identity_verify=True,
                expected_birth_mmdd="0512",
                max_verify_attempts=3,
            )
            rep = res["report"]
            self.assertEqual(rep.delivery_status, "AUTH_FAILED")
            self.assertEqual(rep.alert_level, "HIGH_ALERT")
            self.assertEqual(bridge.state.open_compartments, [])

    def test_end_to_end_nurse_station_dispatch_to_return_loop(self) -> None:
        import tempfile
        import threading
        import urllib.request
        from http.server import ThreadingHTTPServer

        reset_station_state()
        server = ThreadingHTTPServer(("127.0.0.1", 0), NurseStationHandler)
        port = server.server_address[1]
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        station_url = f"http://127.0.0.1:{port}"

        try:
            with tempfile.TemporaryDirectory() as td:
                # 1. 護理站建立派單
                req = urllib.request.Request(
                    f"{station_url}/api/tasks",
                    data=json.dumps(
                        {
                            "room_id": "302",
                            "compartment_id": 1,
                            "patient_name": "王先生",
                            "birth_mmdd": "0512",
                            "license_nos": ["DEMO-ACET-500", "DEMO-OMEP-20"],
                            "require_identity_verify": True,
                            "camera_enabled": True,
                        }
                    ).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=5) as resp:
                    self.assertEqual(resp.status, 201)

                # 2. 車端排程器領單 -> 導航 -> 身分核對 -> 領藥 -> 拍照 -> 壓縮交班 -> 返航藥局
                bridge = MockRobotBridge()
                voice = MockVoiceIO(scripted_replies=["今天還好可以領藥", "五月十二號", "領完了謝謝"])
                orch = MedBotOrchestrator(
                    config=load_hospital_config(),
                    llm_client=RuleBasedMockLLMClient(),
                    bridge=bridge,
                    voice=voice,
                    med_db=MedicationDB(db_path=Path(td) / "meds.db"),
                    reporter=NurseStationReporter(endpoint_url=station_url, archive_dir=Path(td) / "reports"),
                    camera=MockCameraCapture(),
                    station_url=station_url,
                )
                task = orch.poll_next_task()
                self.assertIsNotNone(task)
                out = orch.execute_dispatch_task(task)
                self.assertTrue(out["ok"])
                self.assertEqual(out["report"].delivery_status, "DELIVERED")
                self.assertEqual(bridge.state.current_location, "pharmacy")

                # 3. 驗證護理站看板已收到交班報告與任務完成狀態
                with urllib.request.urlopen(f"{station_url}/api/reports", timeout=5) as r1:
                    rep_data = json.loads(r1.read().decode("utf-8"))
                    self.assertEqual(rep_data["count"], 1)
                    self.assertTrue(rep_data["reports"][0]["handover_summary"])
                with urllib.request.urlopen(f"{station_url}/api/tasks", timeout=5) as r2:
                    t_data = json.loads(r2.read().decode("utf-8"))
                    self.assertEqual(t_data["tasks"][0]["status"], "COMPLETED")
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
