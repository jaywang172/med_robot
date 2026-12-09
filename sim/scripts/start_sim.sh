#!/usr/bin/env bash
# 終端 1：啟動 Gazebo Server（醫院走廊場景）+ MedBot 機器人 + YDLIDAR/IMU + ROS 2 橋接
set -e
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/_ros_env.sh"

echo "=== 啟動智慧送藥車 Gazebo Server 與 ROS 2 橋接 ==="
echo "提示：請另開一個終端執行 'bash sim/scripts/start_gz_gui.sh' 開啟 3D 畫面"
exec ros2 launch "${SIM_DIR}/launch/medbot_sim.launch.py" "$@"
