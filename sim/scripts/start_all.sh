#!/usr/bin/env bash
# 一鍵啟動整套智慧送藥車模擬系統：
#   1. Gazebo Server（醫院走廊場景 + 送藥車 + YDLIDAR-X2L + IMU + ROS 2 橋接）
#   2. Gazebo 3D 畫面（gz sim -g）
#   3. Nav2 自主導航與即時避障堆疊（AMCL + DWB + Collision Monitor）
#   4. 護理站網頁派車控制台（http://127.0.0.1:8090）並自動開啟瀏覽器
#
# 選用參數：
#   --with-rviz   額外開啟 RViz2 視窗
#   --no-gui      僅背景跑模擬，不開 Gazebo 3D 視窗
#   --no-open     不自動彈出瀏覽器
#   --port 8090   指定護理站網頁埠號

set -eo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_ros_env.sh"

PORT=8090
WITH_RVIZ=0
WITH_GUI=1
AUTO_OPEN=1

while [[ $# -gt 0 ]]; do
  case "$1" in
    --with-rviz) WITH_RVIZ=1; shift ;;
    --no-gui)    WITH_GUI=0; shift ;;
    --no-open)   AUTO_OPEN=0; shift ;;
    --port)      PORT="$2"; shift 2 ;;
    *)           echo "未知參數：$1"; exit 1 ;;
  esac
done

LOG_DIR="${PROJECT_DIR}/logs/sim"
mkdir -p "${LOG_DIR}"

PIDS=()

cleanup() {
  echo ""
  echo "=========================================="
  echo "  正在安全關閉整套智慧送藥車模擬系統..."
  echo "=========================================="
  for pid in "${PIDS[@]:-}"; do
    if [[ -n "${pid}" ]] && kill -0 "${pid}" 2>/dev/null; then
      kill -INT "${pid}" 2>/dev/null || true
    fi
  done
  sleep 2
  bash "${SCRIPT_DIR}/stop_all.sh" >/dev/null 2>&1 || true
  echo "所有程序已關閉。"
}
trap cleanup INT TERM

echo "=========================================="
echo "  MEDBOT 3F｜智慧送藥車完整模擬系統啟動器"
echo "=========================================="
echo "專案路徑：${PROJECT_DIR}"
echo "日誌目錄：${LOG_DIR}"
echo ""

# 啟動前先清掉先前殘留的舊程序，避免埠號或場景衝突
echo "[0/4] 清理既有殘留程序..."
bash "${SCRIPT_DIR}/stop_all.sh" >/dev/null 2>&1 || true

# 1. 啟動 Gazebo Server + 送藥車 + ROS 2 橋接
echo "[1/4] 啟動醫院 3D 場景、送藥車與 YDLIDAR/IMU 橋接..."
ros2 launch "${SIM_DIR}/launch/medbot_sim.launch.py" > "${LOG_DIR}/gz_server.log" 2>&1 &
PIDS+=($!)

# 等待 /scan 與 /clock 就緒
for i in $(seq 1 25); do
  if ros2 topic list 2>/dev/null | grep -q "^/scan$"; then
    break
  fi
  sleep 0.5
done
echo "      ✓ Gazebo Server 與感測器橋接就緒"

# 2. 啟動 Gazebo 3D GUI（macOS 獨立程序執行）
if [[ "${WITH_GUI}" == "1" ]]; then
  echo "[2/4] 開啟 Gazebo 3D 模擬視窗..."
  gz sim -g > "${LOG_DIR}/gz_gui.log" 2>&1 &
  PIDS+=($!)
  sleep 1.5
else
  echo "[2/4] 略過 Gazebo 3D 視窗（--no-gui）"
fi

# 3. 啟動 Nav2 自主導航與即時避障
echo "[3/4] 啟動 Nav2 自主導航（AMCL 定位 + DWB 避障）..."
ros2 launch "${SIM_DIR}/launch/nav2.launch.py" > "${LOG_DIR}/nav2.log" 2>&1 &
PIDS+=($!)

# 等待 Nav2 Action Server (navigate_to_pose) 就緒
NAV_READY=0
for i in $(seq 1 40); do
  if ros2 action list 2>/dev/null | grep -q "/navigate_to_pose"; then
    NAV_READY=1
    break
  fi
  sleep 0.5
done
if [[ "${NAV_READY}" == "1" ]]; then
  echo "      ✓ Nav2 自主導航已激活就緒"
else
  echo "      ! Nav2 仍在啟動中（可查看 logs/sim/nav2.log）"
fi

# 選用：開啟 RViz2
if [[ "${WITH_RVIZ}" == "1" ]]; then
  echo "      開啟 RViz2 視窗..."
  rviz2 -d "${SIM_DIR}/config/medbot_sim.rviz" --ros-args -p use_sim_time:=true > "${LOG_DIR}/rviz.log" 2>&1 &
  PIDS+=($!)
fi

# 4. 啟動護理站網頁控制台
echo "[4/4] 啟動護理站派車網頁控制台（http://127.0.0.1:${PORT}）..."
"${ROS_PYTHON}" -m medbot_ai.nurse_station_server --host 0.0.0.0 --port "${PORT}" --ros2 --sim-time > "${LOG_DIR}/nurse_ui.log" 2>&1 &
PIDS+=($!)

for i in $(seq 1 20); do
  if curl -sSf "http://127.0.0.1:${PORT}/api/telemetry" >/dev/null 2>&1; then
    break
  fi
  sleep 0.4
done
echo "      ✓ 護理站網頁已就緒"

URL="http://127.0.0.1:${PORT}"
if [[ "${AUTO_OPEN}" == "1" ]] && command -v open >/dev/null 2>&1; then
  open "${URL}"
fi

echo ""
echo "=========================================="
echo "  整套智慧送藥車模擬系統已全面啟動！"
echo "  護理站控制台：${URL}"
echo "  按下 Ctrl+C 即可一鍵關閉全部系統"
echo "=========================================="

# 保持前景運行直到使用者按 Ctrl+C
wait
