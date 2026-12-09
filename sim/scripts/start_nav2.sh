#!/usr/bin/env bash
# 啟動 Nav2 自主導航與即時避障（預設載入 sim/maps/hospital_ward.yaml）
set -e
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/_ros_env.sh"

echo "=== 啟動 Nav2 自主導航（AMCL + DWB + 動態避障）==="
echo "提示：可執行 'python3 sim/scripts/send_ward_goal.py 302' 派發送藥任務至 302 病房"
exec ros2 launch "${SIM_DIR}/launch/nav2.launch.py" "$@"
