#!/usr/bin/env python3
"""依 configs/hospital_map.json 房號／別名，透過 Nav2 派發送藥導航任務。

範例：
  source /opt/homebrew/opt/ros2-jazzy/setup.zsh
  python3 sim/scripts/send_ward_goal.py 302
  python3 sim/scripts/send_ward_goal.py 三樓護理站
  python3 sim/scripts/send_ward_goal.py 藥局
  python3 sim/scripts/send_ward_goal.py --list
"""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parents[2]
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

from medbot_ai.config import load_hospital_config  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="派發智慧送藥車 Nav2 病房導航任務")
    parser.add_argument("target", nargs="?", help="目標地點 ID 或別名（例如 301、302病房、護理站、藥局、充電座）")
    parser.add_argument("--list", action="store_true", help="列出所有支援的醫院地點與座標")
    parser.add_argument("--timeout", type=float, default=120.0, help="等待抵達的最長秒數")
    args = parser.parse_args()

    cfg = load_hospital_config(PROJECT_DIR / "configs" / "hospital_map.json")
    if args.list or not args.target:
        print("支援的醫院地點（與 configs/hospital_map.json 同步）：")
        for loc in cfg.locations.values():
            print(f"  - {loc.id:18s} | {loc.label:8s} | x={loc.x:5.1f}, y={loc.y:5.1f}, yaw={loc.yaw_deg:6.1f}°")
        return 0

    loc = cfg.resolve_location(args.target)
    if loc is None:
        print(f"[錯誤] 找不到地點：{args.target}。請加 --list 查看可用病房。", file=sys.stderr)
        return 1

    import rclpy
    from action_msgs.msg import GoalStatus
    from geometry_msgs.msg import PoseStamped
    from nav2_msgs.action import NavigateToPose
    from rclpy.action import ActionClient
    from rclpy.parameter import Parameter

    rclpy.init()
    node = rclpy.create_node(
        "medbot_ward_goal_sender",
        parameter_overrides=[Parameter("use_sim_time", Parameter.Type.BOOL, True)],
    )
    client = ActionClient(node, NavigateToPose, "navigate_to_pose")

    print(f"[MedBot] 等待 Nav2 Action Server (navigate_to_pose)...")
    if not client.wait_for_server(timeout_sec=15.0):
        print("[錯誤] 連線 Nav2 逾時，請確認已啟動 `bash sim/scripts/start_nav2.sh`。", file=sys.stderr)
        node.destroy_node()
        rclpy.shutdown()
        return 2

    goal = NavigateToPose.Goal()
    pose = PoseStamped()
    pose.header.frame_id = cfg.map_frame
    pose.header.stamp = node.get_clock().now().to_msg()
    pose.pose.position.x = loc.x
    pose.pose.position.y = loc.y
    yaw_rad = math.radians(loc.yaw_deg)
    pose.pose.orientation.z = math.sin(yaw_rad / 2.0)
    pose.pose.orientation.w = math.cos(yaw_rad / 2.0)
    goal.pose = pose

    last_printed = {"t": -99.0}

    def on_feedback(feedback_msg):
        fb = feedback_msg.feedback
        now = node.get_clock().now().nanoseconds / 1e9
        if now - last_printed["t"] >= 2.0:
            last_printed["t"] = now
            p = fb.current_pose.pose.position
            print(
                f"  -> 目前位置 ({p.x:5.2f}, {p.y:5.2f}) | 剩餘距離: {fb.distance_remaining:5.2f} m"
            )

    print(f"[MedBot] 出發前往 {loc.label} ({loc.id})：x={loc.x}, y={loc.y}, yaw={loc.yaw_deg}°")
    send_future = client.send_goal_async(goal, feedback_callback=on_feedback)
    rclpy.spin_until_future_complete(node, send_future, timeout_sec=10.0)
    goal_handle = send_future.result()
    if not goal_handle or not goal_handle.accepted:
        print("[錯誤] Nav2 拒絕此導航目標。", file=sys.stderr)
        node.destroy_node()
        rclpy.shutdown()
        return 3

    result_future = goal_handle.get_result_async()
    rclpy.spin_until_future_complete(node, result_future, timeout_sec=args.timeout)
    if not result_future.done():
        print("[逾時] 導航超過時限，正在取消任務...", file=sys.stderr)
        goal_handle.cancel_goal_async()
        node.destroy_node()
        rclpy.shutdown()
        return 4

    status = result_future.result().status
    node.destroy_node()
    rclpy.shutdown()

    if status == GoalStatus.STATUS_SUCCEEDED:
        print(f"[完成] 送藥車已安全抵達 {loc.label}！")
        return 0
    print(f"[未完成] Nav2 回傳狀態碼: {status}", file=sys.stderr)
    return 5


if __name__ == "__main__":
    raise SystemExit(main())
