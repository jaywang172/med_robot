#!/usr/bin/env bash
# 一鍵關閉所有智慧送藥車模擬、Nav2、Gazebo、RViz2 與護理站網頁程序
set -e

echo "正在停止智慧送藥車模擬系統..."

PATTERNS=(
  "medbot_ai.nurse_station_server"
  "pedestrian_controller.py"
  "sim/launch/nav2.launch.py"
  "sim/launch/slam.launch.py"
  "sim/launch/medbot_sim.launch.py"
  "hospital_ward.sdf"
  "gz sim -g"
  "medbot_sim.rviz"
  "ros_gz_bridge/parameter_bridge"
  "robot_state_publisher"
  "opennav_docking"
  "nav2_"
  "slam_toolbox"
  "ros2-daemon"
)

for pat in "${PATTERNS[@]}"; do
  pkill -TERM -f "${pat}" 2>/dev/null || true
done

sleep 2

# 保底清理任何仍未退出的殘留程序
for pat in "${PATTERNS[@]}"; do
  pkill -9 -f "${pat}" 2>/dev/null || true
done

echo "已全數停止完成。"
