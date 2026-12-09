#!/usr/bin/env bash
# 啟動 SLAM Toolbox 即時建圖（建圖模式請勿與 Nav2 同時啟動）
set -e
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/_ros_env.sh"

echo "=== 啟動 SLAM Toolbox 即時建圖 ==="
echo "提示：另開終端執行 'bash sim/scripts/start_teleop.sh' 用鍵盤開著送藥車繞醫院建圖"
exec ros2 launch "${SIM_DIR}/launch/slam.launch.py" "$@"
