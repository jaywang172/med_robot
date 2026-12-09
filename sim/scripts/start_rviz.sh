#!/usr/bin/env bash
# 開啟 RViz2（預載光達點雲 /scan、地圖 /map、Costmap 與路徑規劃）
set -e
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/_ros_env.sh"

exec rviz2 -d "${SIM_DIR}/config/medbot_sim.rviz" --ros-args -p use_sim_time:=true
