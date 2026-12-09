#!/usr/bin/env bash
# 啟動護理站網頁控制台（直連 ROS 2 Nav2 與 Gazebo 模擬，預設 http://127.0.0.1:8090）
set -e
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/_ros_env.sh"

PORT="${1:-8090}"
echo "=== 啟動護理站智慧派藥控制台：http://127.0.0.1:${PORT} ==="
exec "${ROS_PYTHON}" -m medbot_ai.nurse_station_server --host 0.0.0.0 --port "${PORT}" --ros2 --sim-time
