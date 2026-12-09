"""護理站智慧派藥控制台與即時交班伺服器（整合即時 ROS 2 Nav2 導航與遙測）。

功能：
  - GET  /                     ：護理站建築平面圖派車控制台（點擊病房即刻派車、即時追蹤位置與規劃路徑）
  - GET  /api/telemetry        ：即時遙測（機器人座標/朝向、Nav2 狀態、剩餘距離、即時路徑、光達點雲、任務與回報）
  - POST /api/navigate         ：一鍵指定病房／據點，直接透過 ROS 2 Nav2 派車前往（無 ROS 時自動平滑模擬移動）
  - POST /api/cancel           ：取消目前導航並安全停車
  - POST /api/estop            ：緊急停止（立即發零速度 + 中止 Nav2 + 鎖定派車）
  - POST /api/reset_estop      ：解除急停鎖定
  - POST /api/open_compartment ：解鎖指定藥格（移動中自動禁止）
  - POST /api/tasks            ：建立完整送藥派單（選病房、藥格、病人、生日四碼、藥品、拍照與身分核對；可同時出車）
  - GET  /api/tasks            ：查詢所有派單進度
  - GET  /api/tasks/next       ：供送藥車總排程器（Orchestrator）領取下一筆待執行派單
  - POST /api/tasks/<id>/status：車端更新任務狀態
  - POST /api/reports          ：接收送藥車回傳的壓縮護理交班摘要、逐字稿與現場照片
  - GET  /api/reports          ：查詢歷史回報 JSON

啟動方式：
  # 搭配正在運行的 Gazebo + Nav2 模擬：
  source /opt/homebrew/opt/ros2-jazzy/setup.zsh
  python3 -m medbot_ai.nurse_station_server --port 8090 --ros2 --sim-time

  # 純網頁展示（免 ROS 2，內建平滑移動模擬器）：
  python3 -m medbot_ai.nurse_station_server --port 8090
"""

from __future__ import annotations

import argparse
import json
import math
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from medbot_ai.config import HospitalConfig, LocationSpec, load_hospital_config
from medbot_ai.medication_db import MedicationDB

STATE_LOCK = threading.Lock()
REPORTS: List[Dict[str, Any]] = []
TASKS: List[Dict[str, Any]] = []
_TASK_SEQ = 0

WEB_TEMPLATE_PATH = Path(__file__).resolve().parent / "web" / "nurse_station.html"


class StationRobotController:
    """抽象派車與遙測介面：支援真實 ROS 2 Nav2（Gazebo / Jetson）與離線平滑模擬。"""

    def __init__(self, config: HospitalConfig) -> None:
        self.config = config
        self._lock = threading.Lock()
        self.mode: str = "SIM_FALLBACK"
        self.ros2_connected: bool = False
        self.nav_server_ready: bool = False
        self.pose: Dict[str, float] = {"x": 0.0, "y": 0.0, "yaw_deg": 0.0}
        self.nav_state: str = "IDLE"  # IDLE | NAVIGATING | ARRIVED | CANCELLED | FAILED | EMERGENCY_STOPPED
        self.status_message: str = "系統待命中，點擊平面圖任一病房即可派車"
        self.active_target: Optional[Dict[str, Any]] = None
        self.active_task_id: Optional[str] = None
        self.distance_remaining: float = 0.0
        self.battery_pct: float = 92.0
        self.open_compartments: List[int] = []
        self.plan_points: List[List[float]] = []
        self.scan_points: List[List[float]] = []
        self.pedestrians: Dict[str, Dict[str, Any]] = {
            "walking_nurse_1": {"id": "walking_nurse_1", "label": "巡房護理師", "role": "nurse", "x": 5.0, "y": -0.45, "mobile": True},
            "walking_visitor_1": {"id": "walking_visitor_1", "label": "走廊訪客", "role": "visitor", "x": 13.5, "y": 0.35, "mobile": True},
            "standing_doctor_1": {"id": "standing_doctor_1", "label": "醫師", "role": "doctor", "x": 2.40, "y": 0.55, "mobile": False},
            "standing_nurse_2": {"id": "standing_nurse_2", "label": "護理師", "role": "nurse", "x": 7.55, "y": 1.15, "mobile": False},
            "standing_patient_1": {"id": "standing_patient_1", "label": "病患", "role": "patient", "x": 12.60, "y": -1.05, "mobile": False},
        }
        self.last_pose_ts: float = time.time()
        self._stop_event = threading.Event()

    def get_snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "mode": self.mode,
                "ros2_connected": self.ros2_connected,
                "nav_server_ready": self.nav_server_ready,
                "pose": dict(self.pose),
                "nav_state": self.nav_state,
                "status_message": self.status_message,
                "active_target": dict(self.active_target) if self.active_target else None,
                "active_task_id": self.active_task_id,
                "distance_remaining": round(self.distance_remaining, 2),
                "battery_pct": round(self.battery_pct, 1),
                "open_compartments": list(self.open_compartments),
                "plan_points": list(self.plan_points),
                "scan_points": list(self.scan_points),
                "pedestrians": [dict(p) for p in self.pedestrians.values()],
            }

    def navigate_to(self, location: LocationSpec, task_id: Optional[str] = None) -> Tuple[bool, str]:
        with self._lock:
            if self.nav_state == "EMERGENCY_STOPPED":
                return False, "車輛目前處於緊急停止鎖定狀態，請先點擊「解除急停」。"
            if self.open_compartments:
                return False, f"藥格 {self.open_compartments} 尚未關閉，請先關妥藥格再出發。"
            self.active_target = {
                "id": location.id,
                "label": location.label,
                "x": location.x,
                "y": location.y,
                "yaw_deg": location.yaw_deg,
            }
            self.active_task_id = task_id
            self.nav_state = "NAVIGATING"
            self.status_message = f"[離線模擬] 正在前往 {location.label}..."
            start_x, start_y = self.pose["x"], self.pose["y"]
            # 建立走廊折線模擬路徑
            pts = [[start_x, start_y]]
            if abs(start_y) > 0.3:
                pts.append([start_x, 0.0])
            pts.append([location.x, 0.0])
            if abs(location.y) > 0.3:
                pts.append([location.x, location.y])
            self.plan_points = pts
            self.distance_remaining = math.hypot(location.x - start_x, location.y - start_y)

        _update_task_status_by_id(task_id, "NAVIGATING", f"正在前往 {location.label}")
        threading.Thread(target=self._simulate_travel, args=(location, task_id), daemon=True).start()
        return True, f"已派車前往 {location.label}"

    def _simulate_travel(self, location: LocationSpec, task_id: Optional[str]) -> None:
        with self._lock:
            waypoints = list(self.plan_points)
        speed = 1.6  # 離線視覺展示速度 m/s
        dt = 0.08
        for i in range(1, len(waypoints)):
            tx, ty = waypoints[i]
            while not self._stop_event.is_set():
                with self._lock:
                    if self.nav_state != "NAVIGATING" or (self.active_target and self.active_target["id"] != location.id):
                        return
                    cx, cy = self.pose["x"], self.pose["y"]
                    dx, dy = tx - cx, ty - cy
                    dist = math.hypot(dx, dy)
                    self.distance_remaining = math.hypot(location.x - cx, location.y - cy)
                    if dist <= speed * dt:
                        self.pose["x"] = tx
                        self.pose["y"] = ty
                        break
                    self.pose["x"] = cx + (dx / dist) * speed * dt
                    self.pose["y"] = cy + (dy / dist) * speed * dt
                    self.pose["yaw_deg"] = math.degrees(math.atan2(dy, dx))
                time.sleep(dt)
        with self._lock:
            if self.nav_state == "NAVIGATING":
                self.pose["x"] = location.x
                self.pose["y"] = location.y
                self.pose["yaw_deg"] = location.yaw_deg
                self.distance_remaining = 0.0
                self.nav_state = "ARRIVED"
                self.plan_points = []
                self.status_message = f"已安全抵達 {location.label}"
        _update_task_status_by_id(task_id, "AT_WARD", f"已抵達 {location.label}，等待領藥")

    def cancel_navigation(self) -> Tuple[bool, str]:
        with self._lock:
            task_id = self.active_task_id
            self.nav_state = "CANCELLED"
            self.plan_points = []
            self.status_message = "已取消目前導航並安全停車"
        _update_task_status_by_id(task_id, "CANCELLED", "護理站手動取消導航")
        return True, "已取消導航並停車"

    def emergency_stop(self) -> Tuple[bool, str]:
        with self._lock:
            task_id = self.active_task_id
            self.nav_state = "EMERGENCY_STOPPED"
            self.plan_points = []
            self.status_message = "緊急停止已觸發！底盤已鎖定"
        _update_task_status_by_id(task_id, "HIGH_ALERT", "護理站觸發緊急停止")
        return True, "緊急停止已觸發，車輛已安全鎖定"

    def reset_estop(self) -> Tuple[bool, str]:
        with self._lock:
            self.nav_state = "IDLE"
            self.status_message = "已解除急停鎖定，車輛恢復待命"
        return True, "已解除急停鎖定"

    def toggle_compartment(self, compartment_id: int, action: str = "open") -> Tuple[bool, str]:
        with self._lock:
            if self.nav_state == "NAVIGATING":
                return False, "車輛行駛中禁止開啟藥格，請等車輛停穩。"
            if action == "open":
                if compartment_id not in self.open_compartments:
                    self.open_compartments.append(compartment_id)
                self.status_message = f"已解鎖並開啟 {compartment_id} 號藥格"
                return True, f"已開啟 {compartment_id} 號藥格"
            if compartment_id in self.open_compartments:
                self.open_compartments.remove(compartment_id)
            self.status_message = f"已關閉並上鎖 {compartment_id} 號藥格"
            return True, f"已上鎖 {compartment_id} 號藥格"

    def shutdown(self) -> None:
        self._stop_event.set()


class Ros2StationController(StationRobotController):
    """直接對接本機／Jetson ROS 2 Nav2 的即時控制與遙測後端。"""

    def __init__(self, config: HospitalConfig, use_sim_time: bool = True) -> None:
        super().__init__(config)
        import rclpy
        import tf2_ros
        from action_msgs.msg import GoalStatus
        from geometry_msgs.msg import PoseStamped, PoseWithCovarianceStamped, Twist
        from nav2_msgs.action import NavigateToPose
        from nav_msgs.msg import Odometry, Path as NavPath
        from rclpy.action import ActionClient
        from rclpy.parameter import Parameter
        from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
        from sensor_msgs.msg import BatteryState, LaserScan
        from std_msgs.msg import Int32

        self._rclpy = rclpy
        self._GoalStatus = GoalStatus
        self._PoseStamped = PoseStamped
        self._Twist = Twist
        self._NavigateToPose = NavigateToPose
        self._Int32 = Int32
        self._goal_handle = None
        self._ros_lock = threading.Lock()

        if not rclpy.ok():
            rclpy.init()

        self._node = rclpy.create_node(
            "medbot_nurse_station_web",
            parameter_overrides=[Parameter("use_sim_time", Parameter.Type.BOOL, bool(use_sim_time))],
        )
        self._nav_client = ActionClient(self._node, NavigateToPose, "navigate_to_pose")
        self._cmd_vel_pub = self._node.create_publisher(Twist, "/cmd_vel", 10)
        self._compartment_pub = self._node.create_publisher(Int32, "/medbot/open_compartment", 10)

        self._tf_buffer = tf2_ros.Buffer()
        self._tf_listener = tf2_ros.TransformListener(self._tf_buffer, self._node)

        be_qos = QoSProfile(depth=5, reliability=ReliabilityPolicy.BEST_EFFORT)
        tl_qos = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL, reliability=ReliabilityPolicy.RELIABLE)

        self._node.create_subscription(Odometry, "/odom", self._on_odom, 10)
        self._node.create_subscription(PoseWithCovarianceStamped, "/amcl_pose", self._on_amcl_pose, tl_qos)
        self._node.create_subscription(NavPath, "/plan", self._on_plan, 10)
        self._node.create_subscription(LaserScan, "/scan", self._on_scan, be_qos)
        self._node.create_subscription(BatteryState, "/battery_state", self._on_battery, 10)
        for ped_id in ("walking_nurse_1", "walking_visitor_1"):
            self._node.create_subscription(
                PoseStamped,
                f"/model/{ped_id}/pose",
                lambda msg, pid=ped_id: self._on_pedestrian_pose(pid, msg),
                10,
            )

        self.mode = "ROS2_GAZEBO" if use_sim_time else "ROS2_REAL"
        self.ros2_connected = True
        self.status_message = "已連線 ROS 2，等待 Nav2 就緒..."

        self._spin_thread = threading.Thread(target=self._spin_loop, daemon=True)
        self._spin_thread.start()

    @staticmethod
    def _quat_to_yaw_deg(q: Any) -> float:
        return math.degrees(math.atan2(2.0 * (q.w * q.z + q.x * q.y), 1.0 - 2.0 * (q.y * q.y + q.z * q.z)))

    def _on_battery(self, msg: Any) -> None:
        pct = float(msg.percentage)
        with self._lock:
            self.battery_pct = pct * 100.0 if 0.0 <= pct <= 1.0 else pct

    def _on_pedestrian_pose(self, ped_id: str, msg: Any) -> None:
        p = msg.pose.position
        with self._lock:
            if ped_id in self.pedestrians:
                self.pedestrians[ped_id]["x"] = round(float(p.x), 2)
                self.pedestrians[ped_id]["y"] = round(float(p.y), 2)

    def _on_amcl_pose(self, msg: Any) -> None:
        p = msg.pose.pose.position
        yaw = self._quat_to_yaw_deg(msg.pose.pose.orientation)
        with self._lock:
            self.pose = {"x": round(p.x, 3), "y": round(p.y, 3), "yaw_deg": round(yaw, 1)}
            self.last_pose_ts = time.time()

    def _on_odom(self, msg: Any) -> None:
        # 若 TF map->base_footprint 尚未更新時，用 odom 當備援
        if time.time() - self.last_pose_ts > 1.0:
            p = msg.pose.pose.position
            yaw = self._quat_to_yaw_deg(msg.pose.pose.orientation)
            with self._lock:
                self.pose = {"x": round(p.x, 3), "y": round(p.y, 3), "yaw_deg": round(yaw, 1)}

    def _on_plan(self, msg: Any) -> None:
        poses = msg.poses
        if not poses:
            return
        step = max(1, len(poses) // 80)
        pts = [[round(p.pose.position.x, 3), round(p.pose.position.y, 3)] for p in poses[::step]]
        last = poses[-1].pose.position
        pts.append([round(last.x, 3), round(last.y, 3)])
        with self._lock:
            self.plan_points = pts

    def _on_scan(self, msg: Any) -> None:
        # 將光達距離轉成地圖座標（降採樣至 ~72 點，供平面圖即時顯示障礙物回波）
        with self._lock:
            rx, ry, yaw_deg = self.pose["x"], self.pose["y"], self.pose["yaw_deg"]
        yaw_rad = math.radians(yaw_deg)
        lx = rx + 0.04 * math.cos(yaw_rad)
        ly = ry + 0.04 * math.sin(yaw_rad)
        ranges = msg.ranges
        step = max(1, len(ranges) // 72)
        pts: List[List[float]] = []
        for idx in range(0, len(ranges), step):
            r = ranges[idx]
            if not math.isfinite(r) or r < msg.range_min or r > min(msg.range_max, 7.8):
                continue
            ang = yaw_rad + msg.angle_min + idx * msg.angle_increment
            pts.append([round(lx + r * math.cos(ang), 2), round(ly + r * math.sin(ang), 2)])
        with self._lock:
            self.scan_points = pts

    def _spin_loop(self) -> None:
        last_tf_check = 0.0
        while not self._stop_event.is_set() and self._rclpy.ok():
            with self._ros_lock:
                try:
                    self._rclpy.spin_once(self._node, timeout_sec=0.05)
                except Exception:
                    pass
            now = time.time()
            if now - last_tf_check >= 0.15:
                last_tf_check = now
                ready = self._nav_client.server_is_ready()
                try:
                    tr = self._tf_buffer.lookup_transform(
                        self.config.map_frame,
                        "base_footprint",
                        self._rclpy.time.Time(),
                    )
                    t = tr.transform.translation
                    yaw = self._quat_to_yaw_deg(tr.transform.rotation)
                    with self._lock:
                        self.pose = {"x": round(t.x, 3), "y": round(t.y, 3), "yaw_deg": round(yaw, 1)}
                        self.last_pose_ts = now
                except Exception:
                    pass
                with self._lock:
                    was_ready = self.nav_server_ready
                    self.nav_server_ready = ready
                    if ready and not was_ready and self.nav_state == "IDLE":
                        self.status_message = "Nav2 已連線就緒，點擊平面圖病房即可立即派車"
            time.sleep(0.02)

    def navigate_to(self, location: LocationSpec, task_id: Optional[str] = None) -> Tuple[bool, str]:
        with self._lock:
            if self.nav_state == "EMERGENCY_STOPPED":
                return False, "車輛處於緊急停止鎖定，請先點擊「解除急停」。"
            if self.open_compartments:
                return False, f"藥格 {self.open_compartments} 尚未關閉，請先上鎖再出車。"

        if not self._nav_client.server_is_ready():
            return False, "尚未偵測到 Nav2 Action Server（請確認已啟動 start_nav2.sh）。"

        goal = self._NavigateToPose.Goal()
        pose = self._PoseStamped()
        pose.header.frame_id = self.config.map_frame
        pose.header.stamp = self._node.get_clock().now().to_msg()
        pose.pose.position.x = location.x
        pose.pose.position.y = location.y
        yaw_rad = math.radians(location.yaw_deg)
        pose.pose.orientation.z = math.sin(yaw_rad / 2.0)
        pose.pose.orientation.w = math.cos(yaw_rad / 2.0)
        goal.pose = pose

        with self._lock:
            self.active_target = {
                "id": location.id,
                "label": location.label,
                "x": location.x,
                "y": location.y,
                "yaw_deg": location.yaw_deg,
            }
            self.active_task_id = task_id
            self.nav_state = "NAVIGATING"
            self.status_message = f"正在派發 Nav2 導航前往 {location.label}..."
            self.distance_remaining = math.hypot(location.x - self.pose["x"], location.y - self.pose["y"])

        def on_feedback(fb_msg: Any) -> None:
            fb = fb_msg.feedback
            with self._lock:
                self.distance_remaining = float(fb.distance_remaining)
                if self.nav_state == "NAVIGATING":
                    self.status_message = f"自主導航前往 {location.label}（剩餘 {fb.distance_remaining:.2f} m）"

        def on_goal_response(fut: Any) -> None:
            try:
                gh = fut.result()
            except Exception as exc:
                with self._lock:
                    self.nav_state = "FAILED"
                    self.status_message = f"Nav2 派發失敗：{exc}"
                _update_task_status_by_id(task_id, "FAILED", f"Nav2 派發失敗：{exc}")
                return
            if not gh or not gh.accepted:
                with self._lock:
                    self.nav_state = "FAILED"
                    self.status_message = f"Nav2 拒絕前往 {location.label} 的請求"
                _update_task_status_by_id(task_id, "FAILED", "Nav2 拒絕導航請求")
                return
            self._goal_handle = gh
            _update_task_status_by_id(task_id, "NAVIGATING", f"送藥車正前往 {location.label}")
            res_fut = gh.get_result_async()
            res_fut.add_done_callback(lambda rf: self._on_nav_result(rf, location, task_id))

        with self._ros_lock:
            send_fut = self._nav_client.send_goal_async(goal, feedback_callback=on_feedback)
            send_fut.add_done_callback(on_goal_response)

        return True, f"已透過 Nav2 派車前往 {location.label}"

    def _on_nav_result(self, res_fut: Any, location: LocationSpec, task_id: Optional[str]) -> None:
        try:
            status = res_fut.result().status
        except Exception:
            status = None
        self._goal_handle = None
        with self._lock:
            if self.nav_state == "EMERGENCY_STOPPED":
                return
            if status == self._GoalStatus.STATUS_SUCCEEDED:
                self.nav_state = "ARRIVED"
                self.distance_remaining = 0.0
                self.plan_points = []
                self.status_message = f"已安全抵達 {location.label}！"
                _update_task_status_by_id(task_id, "AT_WARD", f"已抵達 {location.label}，等待領藥")
            elif status == self._GoalStatus.STATUS_CANCELED:
                self.nav_state = "CANCELLED"
                self.plan_points = []
                self.status_message = "導航已取消"
                _update_task_status_by_id(task_id, "CANCELLED", "導航已取消")
            else:
                self.nav_state = "FAILED"
                self.plan_points = []
                self.status_message = f"導航未完成（狀態碼 {status}）"
                _update_task_status_by_id(task_id, "FAILED", f"導航中斷（狀態碼 {status}）")

    def _publish_zero_twist(self) -> None:
        stop_msg = self._Twist()
        with self._ros_lock:
            for _ in range(3):
                self._cmd_vel_pub.publish(stop_msg)

    def cancel_navigation(self) -> Tuple[bool, str]:
        if self._goal_handle is not None:
            with self._ros_lock:
                try:
                    self._goal_handle.cancel_goal_async()
                except Exception:
                    pass
            self._goal_handle = None
        self._publish_zero_twist()
        return super().cancel_navigation()

    def emergency_stop(self) -> Tuple[bool, str]:
        self._publish_zero_twist()
        if self._goal_handle is not None:
            with self._ros_lock:
                try:
                    self._goal_handle.cancel_goal_async()
                except Exception:
                    pass
            self._goal_handle = None
        return super().emergency_stop()

    def toggle_compartment(self, compartment_id: int, action: str = "open") -> Tuple[bool, str]:
        ok, msg = super().toggle_compartment(compartment_id, action)
        if ok and action == "open":
            ros_msg = self._Int32()
            ros_msg.data = int(compartment_id)
            with self._ros_lock:
                self._compartment_pub.publish(ros_msg)
        return ok, msg

    def shutdown(self) -> None:
        super().shutdown()
        try:
            self._node.destroy_node()
        except Exception:
            pass


STATION_CONTROLLER: Optional[StationRobotController] = None


def get_station_controller() -> StationRobotController:
    global STATION_CONTROLLER
    if STATION_CONTROLLER is None:
        STATION_CONTROLLER = StationRobotController(load_hospital_config())
    return STATION_CONTROLLER


def _update_task_status_by_id(task_id: Optional[str], status: str, note: str) -> None:
    if not task_id:
        return
    with STATE_LOCK:
        for t in TASKS:
            if t["task_id"] == task_id:
                t["status"] = status
                t["status_note"] = note
                t["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
                return


def reset_station_state() -> None:
    """供單元測試重設記憶體狀態用。"""
    global _TASK_SEQ, STATION_CONTROLLER
    with STATE_LOCK:
        REPORTS.clear()
        TASKS.clear()
        _TASK_SEQ = 0
    if STATION_CONTROLLER is not None:
        STATION_CONTROLLER.shutdown()
        STATION_CONTROLLER = None


def create_dispatch_task(payload: Dict[str, Any]) -> Dict[str, Any]:
    global _TASK_SEQ
    with STATE_LOCK:
        _TASK_SEQ += 1
        task_id = f"task_{time.strftime('%H%M%S')}_{_TASK_SEQ:03d}"
        room_id = str(payload.get("room_id", "")).strip()
        birth_mmdd = str(payload.get("birth_mmdd", "")).strip()
        task = {
            "task_id": task_id,
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "status": "QUEUED",
            "room_id": room_id,
            "compartment_id": int(payload.get("compartment_id", 1)),
            "patient_name": str(payload.get("patient_name", "")).strip() or "病患",
            "birth_mmdd": birth_mmdd,
            "wristband_qr": str(payload.get("wristband_qr", "")).strip()
            or (f"MEDBOT:{room_id}:{birth_mmdd}" if birth_mmdd else ""),
            "license_nos": list(payload.get("license_nos") or []),
            "require_identity_verify": bool(payload.get("require_identity_verify", True)),
            "camera_enabled": bool(payload.get("camera_enabled", True)),
            "status_note": "等待送藥車領取派單",
        }
        TASKS.append(task)
        return dict(task)


class NurseStationHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        return  # 保持終端輸出簡潔

    def _send_json(self, code: int, obj: Any) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> Dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length > 0 else b"{}"
        return json.loads(raw.decode("utf-8"))

    def do_GET(self) -> None:
        path = self.path.split("?", 1)[0]

        if path == "/api/telemetry":
            ctrl = get_station_controller()
            cfg = ctrl.config
            meds = MedicationDB().list_all_medications(limit=20)
            with STATE_LOCK:
                tasks_snap = list(reversed(TASKS[-20:]))
                reports_snap = list(reversed(REPORTS[-20:]))
            locations = [
                {
                    "id": loc.id,
                    "label": loc.label,
                    "type": loc.type,
                    "x": loc.x,
                    "y": loc.y,
                    "yaw_deg": loc.yaw_deg,
                }
                for loc in cfg.locations.values()
            ]
            self._send_json(
                200,
                {
                    "robot": ctrl.get_snapshot(),
                    "locations": locations,
                    "tasks": tasks_snap,
                    "reports": reports_snap,
                    "medications": [
                        {
                            "license_no": m["license_no"],
                            "name_zh": m["name_zh"],
                            "meal_timing": m.get("meal_timing", ""),
                        }
                        for m in meds
                    ],
                },
            )
            return

        if path == "/api/reports":
            with STATE_LOCK:
                self._send_json(200, {"count": len(REPORTS), "reports": list(REPORTS)})
            return

        if path == "/api/tasks":
            with STATE_LOCK:
                self._send_json(200, {"count": len(TASKS), "tasks": list(TASKS)})
            return

        if path == "/api/tasks/next":
            with STATE_LOCK:
                for t in TASKS:
                    if t["status"] == "QUEUED":
                        t["status"] = "CLAIMED"
                        t["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
                        t["status_note"] = "送藥車已領取任務，準備出車"
                        self._send_json(200, {"task": dict(t)})
                        return
            self._send_json(200, {"task": None})
            return

        if path == "/":
            self._render_dashboard()
            return

        self.send_error(404, "Not Found")

    def do_POST(self) -> None:
        path = self.path.split("?", 1)[0]
        try:
            data = self._read_json()
        except json.JSONDecodeError:
            self._send_json(400, {"error": "invalid json"})
            return

        if path == "/api/navigate":
            ctrl = get_station_controller()
            target_raw = str(data.get("target_id") or data.get("room_id") or "").strip()
            loc = ctrl.config.resolve_location(target_raw)
            if loc is None:
                self._send_json(400, {"ok": False, "error": f"不支援的目標地點：{target_raw}"})
                return
            task = None
            if data.get("create_task", True):
                task = create_dispatch_task(
                    {
                        "room_id": loc.id,
                        "compartment_id": data.get("compartment_id", 1),
                        "patient_name": data.get("patient_name", loc.label),
                        "birth_mmdd": data.get("birth_mmdd", ""),
                        "license_nos": data.get("license_nos", []),
                        "require_identity_verify": data.get("require_identity_verify", False),
                        "camera_enabled": data.get("camera_enabled", False),
                    }
                )
            ok, msg = ctrl.navigate_to(loc, task_id=task["task_id"] if task else None)
            self._send_json(200 if ok else 409, {"ok": ok, "message": msg, "target": loc.id, "task": task})
            return

        if path == "/api/cancel":
            ok, msg = get_station_controller().cancel_navigation()
            self._send_json(200 if ok else 400, {"ok": ok, "message": msg})
            return

        if path == "/api/estop":
            ok, msg = get_station_controller().emergency_stop()
            self._send_json(200 if ok else 400, {"ok": ok, "message": msg})
            return

        if path == "/api/reset_estop":
            ok, msg = get_station_controller().reset_estop()
            self._send_json(200 if ok else 400, {"ok": ok, "message": msg})
            return

        if path == "/api/open_compartment":
            cid = int(data.get("compartment_id", 1))
            action = str(data.get("action", "open"))
            ok, msg = get_station_controller().toggle_compartment(cid, action=action)
            self._send_json(200 if ok else 409, {"ok": ok, "message": msg})
            return

        if path == "/api/reports":
            with STATE_LOCK:
                REPORTS.append(data)
                total = len(REPORTS)
            self._send_json(200, {"ok": True, "total": total})
            return

        if path == "/api/tasks":
            if not data.get("room_id"):
                self._send_json(400, {"error": "room_id is required"})
                return
            task = create_dispatch_task(data)
            nav_msg = None
            if data.get("dispatch_now"):
                ctrl = get_station_controller()
                loc = ctrl.config.resolve_location(task["room_id"])
                if loc is not None:
                    ok, nav_msg = ctrl.navigate_to(loc, task_id=task["task_id"])
                    if not ok:
                        self._send_json(409, {"ok": False, "error": nav_msg, "task": task})
                        return
            self._send_json(201, {"ok": True, "task": task, "message": nav_msg})
            return

        if path.startswith("/api/tasks/") and path.endswith("/status"):
            parts = path.strip("/").split("/")
            if len(parts) == 4:
                task_id = parts[2]
                with STATE_LOCK:
                    for t in TASKS:
                        if t["task_id"] == task_id:
                            if "status" in data:
                                t["status"] = str(data["status"])
                            if "status_note" in data:
                                t["status_note"] = str(data["status_note"])
                            t["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
                            self._send_json(200, {"ok": True, "task": dict(t)})
                            return
                self._send_json(404, {"error": f"task {task_id} not found"})
                return

        self.send_error(404, "Not Found")

    def _render_dashboard(self) -> None:
        raw = WEB_TEMPLATE_PATH.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


def main() -> int:
    global STATION_CONTROLLER
    parser = argparse.ArgumentParser(description="護理站派藥與即時交班看板伺服器")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8090)
    parser.add_argument("--ros2", action="store_true", help="直接連接 ROS 2 Nav2 派車並顯示即時位置與光達")
    parser.add_argument("--sim-time", action="store_true", help="搭配 Gazebo 模擬時啟用 use_sim_time")
    args = parser.parse_args()

    cfg = load_hospital_config()
    if args.ros2:
        STATION_CONTROLLER = Ros2StationController(cfg, use_sim_time=args.sim_time)
    else:
        STATION_CONTROLLER = StationRobotController(cfg)

    server = ThreadingHTTPServer((args.host, args.port), NurseStationHandler)
    mode_label = "ROS 2 Nav2 即時連線" if args.ros2 else "離線互動模擬模式"
    print(f"護理站控制台已啟動（{mode_label}）：http://127.0.0.1:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        if STATION_CONTROLLER is not None:
            STATION_CONTROLLER.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
