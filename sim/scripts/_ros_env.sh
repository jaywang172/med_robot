#!/usr/bin/env bash
# 載入 ROS 2 Jazzy 環境（自動相容 macOS Finder 雙擊與 Ubuntu / Jetson）
set -e

if [ -d "/Library/Frameworks/Python.framework/Versions/3.11/bin" ]; then
  export PATH="/Library/Frameworks/Python.framework/Versions/3.11/bin:${PATH}"
fi
export PATH="${PATH}:/opt/homebrew/bin:/opt/homebrew/sbin:/usr/local/bin"

if [ -f "/opt/homebrew/opt/ros2-jazzy/setup.bash" ]; then
  # shellcheck disable=SC1091
  source "/opt/homebrew/opt/ros2-jazzy/setup.bash"
elif [ -f "/opt/ros/jazzy/setup.bash" ]; then
  # shellcheck disable=SC1091
  source "/opt/ros/jazzy/setup.bash"
elif [ -f "/opt/ros/humble/setup.bash" ]; then
  # shellcheck disable=SC1091
  source "/opt/ros/humble/setup.bash"
else
  echo "[錯誤] 找不到 ROS 2 環境，請確認已安裝 ros2-jazzy。" >&2
  exit 1
fi

# 優先採用與 ros2 CLI 相同的 Python 3.11 直譯器，確保 rclpy 與套件版本一致
ROS_PYTHON="$(head -n 1 "$(command -v ros2)" 2>/dev/null | sed 's/^#!//' || true)"
if [ -z "${ROS_PYTHON}" ] || [ ! -x "${ROS_PYTHON}" ]; then
  ROS_PYTHON="$(command -v python3)"
fi
export ROS_PYTHON

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SIM_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
PROJECT_DIR="$(cd "${SIM_DIR}/.." && pwd)"
export PYTHONPATH="${PROJECT_DIR}:${PYTHONPATH:-}"
