#!/usr/bin/env bash
# 終端 2：開啟 Gazebo 3D 視窗（連線至正在運行的 Gazebo Server）
set -e
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/_ros_env.sh"

echo "=== 開啟 Gazebo 3D GUI（連線至醫院模擬場景）==="
exec gz sim -g
