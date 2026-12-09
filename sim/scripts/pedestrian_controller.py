#!/usr/bin/env python3
"""控制 Gazebo 醫院走廊內的動態巡邏人員（透過 SetEntityPose 平滑移動，零物理震盪，遇車禮讓）。"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import rclpy
from geometry_msgs.msg import PoseStamped
from nav_msgs.msg import Odometry
from rclpy.node import Node
from rclpy.parameter import Parameter
from ros_gz_interfaces.msg import Entity
from ros_gz_interfaces.srv import SetEntityPose


@dataclass
class PatrolPerson:
    name: str
    waypoints: List[Tuple[float, float]]
    speed: float = 0.36
    x: float = 0.0
    y: float = 0.0
    yaw: float = 0.0
    wp_idx: int = 1
    pose_pub: object = field(default=None, repr=False)


class PedestrianControllerNode(Node):
    def __init__(self) -> None:
        super().__init__(
            "medbot_pedestrian_controller",
            parameter_overrides=[Parameter("use_sim_time", Parameter.Type.BOOL, True)],
        )
        self.robot_xy: Optional[Tuple[float, float]] = None
        self.create_subscription(Odometry, "/odom", self._on_robot_odom, 10)
        self.set_pose_cli = self.create_client(SetEntityPose, "/world/hospital_ward/set_pose")

        self.people: Dict[str, PatrolPerson] = {
            "walking_nurse_1": PatrolPerson(
                name="walking_nurse_1",
                waypoints=[(4.80, -0.45), (11.60, -0.45)],
                speed=0.40,
                x=5.00,
                y=-0.45,
                yaw=0.0,
            ),
            "walking_visitor_1": PatrolPerson(
                name="walking_visitor_1",
                waypoints=[(13.40, 0.35), (17.20, 0.35)],
                speed=0.34,
                x=13.50,
                y=0.35,
                yaw=0.0,
            ),
        }

        for name, person in self.people.items():
            person.pose_pub = self.create_publisher(PoseStamped, f"/model/{name}/pose", 10)

        self.dt = 0.1
        self.create_timer(self.dt, self._step)
        self.get_logger().info("醫院走廊動態行人巡邏控制器已啟動（SetEntityPose 平滑模式）。")

    def _on_robot_odom(self, msg: Odometry) -> None:
        p = msg.pose.pose.position
        self.robot_xy = (float(p.x), float(p.y))

    def _step(self) -> None:
        srv_ready = self.set_pose_cli.service_is_ready()
        now_msg = self.get_clock().now().to_msg()

        for person in self.people.values():
            # 送藥車進入 1.0m 範圍時禮讓停步，避免狹窄通道互卡
            yielding = False
            if self.robot_xy is not None:
                rx, ry = self.robot_xy
                if math.hypot(rx - person.x, ry - person.y) < 1.0:
                    yielding = True

            if not yielding:
                tx, ty = person.waypoints[person.wp_idx]
                dx, dy = tx - person.x, ty - person.y
                dist = math.hypot(dx, dy)
                step_d = person.speed * self.dt
                if dist <= step_d + 0.02:
                    person.x, person.y = tx, ty
                    person.wp_idx = (person.wp_idx + 1) % len(person.waypoints)
                    nx, ny = person.waypoints[person.wp_idx]
                    person.yaw = math.atan2(ny - person.y, nx - person.x)
                else:
                    person.x += (dx / dist) * step_d
                    person.y += (dy / dist) * step_d
                    person.yaw = math.atan2(dy, dx)

            qz = math.sin(person.yaw / 2.0)
            qw = math.cos(person.yaw / 2.0)

            # 發佈即時位置給護理站網頁平面圖
            ps = PoseStamped()
            ps.header.stamp = now_msg
            ps.header.frame_id = "map"
            ps.pose.position.x = person.x
            ps.pose.position.y = person.y
            ps.pose.position.z = 0.0
            ps.pose.orientation.z = qz
            ps.pose.orientation.w = qw
            person.pose_pub.publish(ps)

            # 同步更新 Gazebo 3D 模型位姿
            if srv_ready:
                req = SetEntityPose.Request()
                req.entity.name = person.name
                req.entity.type = Entity.MODEL
                req.pose.position.x = person.x
                req.pose.position.y = person.y
                req.pose.position.z = 0.0
                req.pose.orientation.z = qz
                req.pose.orientation.w = qw
                self.set_pose_cli.call_async(req)


def main() -> int:
    rclpy.init()
    node = PedestrianControllerNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
