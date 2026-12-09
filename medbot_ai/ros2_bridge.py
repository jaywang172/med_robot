"""送藥車硬體／ROS 2 Nav2 橋接介面（含本地模擬器與 Jetson rclpy 實作）。"""

from __future__ import annotations

import math
from abc import ABC, abstractmethod
from typing import Any, Dict, Optional

from medbot_ai.config import HospitalConfig, LocationSpec
from medbot_ai.safety_guard import RobotState


class RobotBridge(ABC):
    """抽象底層控制介面，讓控制邏輯可在無 ROS 2 環境測試，也能無縫部署到 Jetson ROS 2。"""

    @abstractmethod
    def get_state(self) -> RobotState: ...

    @abstractmethod
    def navigate_to(self, location: LocationSpec, task_meta: Optional[Dict[str, Any]] = None) -> str: ...

    @abstractmethod
    def open_compartment(self, compartment_id: int) -> str: ...

    @abstractmethod
    def confirm_delivery(self, compartment_id: int) -> str: ...

    @abstractmethod
    def cancel_navigation(self) -> str: ...

    @abstractmethod
    def emergency_stop(self) -> str: ...

    @abstractmethod
    def reset_emergency_stop(self) -> str: ...


class MockRobotBridge(RobotBridge):
    """本地開發與單元測試用的模擬送藥車底盤。"""

    def __init__(self, initial_state: Optional[RobotState] = None) -> None:
        self.state = initial_state or RobotState()
        self.action_log: list[Dict[str, Any]] = []

    def get_state(self) -> RobotState:
        return self.state

    def navigate_to(self, location: LocationSpec, task_meta: Optional[Dict[str, Any]] = None) -> str:
        self.state.mode = "NAVIGATING"
        self.state.moving = True
        self.state.active_task = {
            "target_id": location.id,
            "target_label": location.label,
            "pose": {"x": location.x, "y": location.y, "yaw_deg": location.yaw_deg},
            **(task_meta or {}),
        }
        self.action_log.append({"action": "navigate_to", "location": location.id, "meta": task_meta})
        return f"已派發 Nav2 導航任務前往 {location.label}（座標 x={location.x}, y={location.y}）。"

    def arrive_for_simulation(self) -> str:
        """模擬車輛抵達目標點（供本地 CLI 測試使用）。"""
        if not self.state.active_task:
            return "目前沒有進行中的導航任務。"
        target_id = self.state.active_task["target_id"]
        target_label = self.state.active_task["target_label"]
        self.state.current_location = target_id
        self.state.moving = False
        self.state.mode = "IDLE"
        return f"[模擬] 車輛已抵達 {target_label} 並完全停穩。"

    def open_compartment(self, compartment_id: int) -> str:
        if compartment_id not in self.state.open_compartments:
            self.state.open_compartments.append(compartment_id)
        self.action_log.append({"action": "open_compartment", "compartment_id": compartment_id})
        return f"已解鎖並開啟 {compartment_id} 號藥格，請取藥後關妥格門。"

    def confirm_delivery(self, compartment_id: int) -> str:
        if compartment_id in self.state.open_compartments:
            self.state.open_compartments.remove(compartment_id)
        self.state.active_task = None
        self.state.mode = "IDLE"
        self.action_log.append({"action": "confirm_delivery", "compartment_id": compartment_id})
        return f"已記錄 {compartment_id} 號藥格完成領藥並上鎖。"

    def cancel_navigation(self) -> str:
        self.state.moving = False
        self.state.active_task = None
        self.state.mode = "IDLE"
        self.action_log.append({"action": "cancel_navigation"})
        return "已取消目前導航任務並安全停車。"

    def emergency_stop(self) -> str:
        self.state.moving = False
        self.state.active_task = None
        self.state.mode = "EMERGENCY_STOPPED"
        self.action_log.append({"action": "emergency_stop"})
        return "【緊急停止已觸發】已送出零速度指令並中止 Nav2 導航，車輛進入安全鎖定。"

    def reset_emergency_stop(self) -> str:
        self.state.mode = "IDLE"
        self.action_log.append({"action": "reset_emergency_stop"})
        return "已解除緊急停止鎖定，車輛恢復待命。"


class Ros2Nav2Bridge(RobotBridge):
    """Jetson ROS 2 (Humble / Jazzy) + Nav2 實機橋接節點。

    僅在實際執行初始化時才匯入 rclpy 與 nav2_msgs，確保本地非 ROS 環境不會 ImportError。
    """

    def __init__(
        self,
        config: HospitalConfig,
        node_name: str = "medbot_ai_bridge",
        use_sim_time: bool = False,
    ) -> None:
        try:
            import rclpy
            from action_msgs.msg import GoalStatus
            from geometry_msgs.msg import PoseStamped, Twist
            from nav2_msgs.action import NavigateToPose
            from rclpy.action import ActionClient
            from rclpy.node import Node
            from rclpy.parameter import Parameter
            from sensor_msgs.msg import BatteryState
            from std_msgs.msg import Int32
        except ImportError as exc:
            raise RuntimeError(
                "未偵測到 ROS 2 Python 套件 (rclpy / nav2_msgs)。請先在 Jetson 執行 `source /opt/ros/<distro>/setup.bash`。"
            ) from exc

        self._rclpy = rclpy
        self._GoalStatus = GoalStatus
        self._PoseStamped = PoseStamped
        self._Twist = Twist
        self._NavigateToPose = NavigateToPose
        self._Int32 = Int32
        self.config = config
        self.state = RobotState()
        self._goal_handle = None

        if not rclpy.ok():
            rclpy.init()

        param_overrides = [Parameter("use_sim_time", Parameter.Type.BOOL, bool(use_sim_time))]
        self._node: Node = rclpy.create_node(node_name, parameter_overrides=param_overrides)
        self._nav_client = ActionClient(self._node, NavigateToPose, "navigate_to_pose")
        self._cmd_vel_pub = self._node.create_publisher(Twist, "/cmd_vel", 10)
        self._compartment_pub = self._node.create_publisher(Int32, "/medbot/open_compartment", 10)
        self._node.create_subscription(BatteryState, "/battery_state", self._on_battery, 10)

    def _on_battery(self, msg: Any) -> None:
        # ROS BatteryState.percentage 可能是 0.0~1.0 或 0~100
        pct = float(msg.percentage)
        self.state.battery_pct = pct * 100.0 if 0.0 <= pct <= 1.0 else pct

    def spin_once(self, timeout_sec: float = 0.05) -> None:
        self._rclpy.spin_once(self._node, timeout_sec=timeout_sec)

    def get_state(self) -> RobotState:
        self.spin_once(0.01)
        return self.state

    def navigate_to(self, location: LocationSpec, task_meta: Optional[Dict[str, Any]] = None) -> str:
        if not self._nav_client.wait_for_server(timeout_sec=3.0):
            return "無法連線到 Nav2 Action Server（navigate_to_pose），請檢查導航節點是否啟動。"

        goal_msg = self._NavigateToPose.Goal()
        pose = self._PoseStamped()
        pose.header.frame_id = self.config.map_frame
        pose.header.stamp = self._node.get_clock().now().to_msg()
        pose.pose.position.x = location.x
        pose.pose.position.y = location.y
        yaw_rad = math.radians(location.yaw_deg)
        pose.pose.orientation.z = math.sin(yaw_rad / 2.0)
        pose.pose.orientation.w = math.cos(yaw_rad / 2.0)
        goal_msg.pose = pose

        send_future = self._nav_client.send_goal_async(goal_msg)
        self._rclpy.spin_until_future_complete(self._node, send_future, timeout_sec=5.0)
        goal_handle = send_future.result()
        if not goal_handle or not goal_handle.accepted:
            return f"Nav2 拒絕前往 {location.label} 的導航請求。"

        self._goal_handle = goal_handle
        self.state.mode = "NAVIGATING"
        self.state.moving = True
        self.state.active_task = {"target_id": location.id, "target_label": location.label, **(task_meta or {})}
        result_future = goal_handle.get_result_async()
        result_future.add_done_callback(lambda fut, target_id=location.id: self._on_nav_result(fut, target_id))
        return f"Nav2 已接受導航目標：{location.label}。"

    def _on_nav_result(self, future: Any, target_id: str) -> None:
        try:
            status = future.result().status
        except Exception:
            status = None
        self._goal_handle = None
        self.state.moving = False
        if self.state.mode != "EMERGENCY_STOPPED":
            self.state.mode = "IDLE"
        if status == self._GoalStatus.STATUS_SUCCEEDED:
            self.state.current_location = target_id

    def open_compartment(self, compartment_id: int) -> str:
        msg = self._Int32()
        msg.data = int(compartment_id)
        self._compartment_pub.publish(msg)
        if compartment_id not in self.state.open_compartments:
            self.state.open_compartments.append(compartment_id)
        return f"已發送開啟 {compartment_id} 號藥格指令至 /medbot/open_compartment。"

    def confirm_delivery(self, compartment_id: int) -> str:
        if compartment_id in self.state.open_compartments:
            self.state.open_compartments.remove(compartment_id)
        self.state.active_task = None
        self.state.mode = "IDLE"
        return f"已記錄 {compartment_id} 號藥格完成領藥。"

    def cancel_navigation(self) -> str:
        if self._goal_handle is not None:
            cancel_future = self._goal_handle.cancel_goal_async()
            self._rclpy.spin_until_future_complete(self._node, cancel_future, timeout_sec=2.0)
            self._goal_handle = None
        self._publish_zero_twist()
        self.state.moving = False
        self.state.active_task = None
        self.state.mode = "IDLE"
        return "已向 Nav2 發送取消導航並停止底盤。"

    def emergency_stop(self) -> str:
        # 先發零速度再取消 Nav2，確保第一時間剎車
        self._publish_zero_twist()
        if self._goal_handle is not None:
            try:
                self._goal_handle.cancel_goal_async()
            except Exception:
                pass
            self._goal_handle = None
        self.state.moving = False
        self.state.active_task = None
        self.state.mode = "EMERGENCY_STOPPED"
        return "【ROS 2 急停已觸發】已發佈零速度 /cmd_vel 並中止導航。"

    def reset_emergency_stop(self) -> str:
        self.state.mode = "IDLE"
        return "已解除 ROS 2 急停鎖定。"

    def _publish_zero_twist(self) -> None:
        stop_msg = self._Twist()
        for _ in range(3):
            self._cmd_vel_pub.publish(stop_msg)

    def shutdown(self) -> None:
        self._node.destroy_node()
