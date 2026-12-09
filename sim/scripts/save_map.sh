#!/usr/bin/env bash
# 將 SLAM Toolbox 建好的地圖存檔至 sim/maps/
set -e
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/_ros_env.sh"

MAP_NAME="${1:-my_hospital_map}"
OUT_PREFIX="${SIM_DIR}/maps/${MAP_NAME}"
echo "=== 儲存 SLAM 地圖至 ${OUT_PREFIX}.pgm / .yaml ==="
exec ros2 run nav2_map_server map_saver_cli -f "${OUT_PREFIX}" --ros-args -p use_sim_time:=true
