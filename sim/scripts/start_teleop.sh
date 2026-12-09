#!/usr/bin/env bash
# 鍵盤遙控送藥車（i=前進, j=左轉, l=右轉, k=停止, ,=後退）
set -e
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/_ros_env.sh"

exec ros2 run teleop_twist_keyboard teleop_twist_keyboard --ros-args -p speed:=0.30 -p turn:=0.65
