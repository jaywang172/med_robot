#!/usr/bin/env bash
# Jetson Orin Nano (Ubuntu 22.04 / JetPack 6) 一鍵安裝：
#   1. ROS 2 Humble (ros-base + Nav2 + slam_toolbox + robot-localization + xacro)
#   2. Python 序列埠與輕量語音套件 (pyserial, sherpa-onnx, soundfile)
#   3. 離線中文語音模型 (SenseVoice int8 + Matcha TTS + Silero VAD)
#
# 用法：bash scripts/setup_jetson_ros2_and_voice.sh

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "=== [1/4] 安裝基礎依賴與 ROS 2 Humble apt 軟體源 ==="
sudo apt-get update
sudo apt-get install -y curl gnupg lsb-release software-properties-common python3-serial alsa-utils fswebcam

if [[ ! -f /usr/share/keyrings/ros-archive-keyring.gpg ]]; then
  sudo curl -sSL https://raw.githubusercontent.com/ros/rosdistro/master/ros.key \
    -o /usr/share/keyrings/ros-archive-keyring.gpg
fi

if [[ ! -f /etc/apt/sources.list.d/ros2.list ]]; then
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/usr/share/keyrings/ros-archive-keyring.gpg] http://packages.ros.org/ros2/ubuntu $(. /etc/os-release && echo "${UBUNTU_CODENAME}") main" \
    | sudo tee /etc/apt/sources.list.d/ros2.list >/dev/null
fi

echo "=== [2/4] 安裝 ROS 2 Humble + Nav2 + SLAM Toolbox + EKF ==="
sudo apt-get update
sudo apt-get install -y \
  ros-humble-ros-base \
  ros-humble-navigation2 \
  ros-humble-nav2-bringup \
  ros-humble-slam-toolbox \
  ros-humble-robot-localization \
  ros-humble-xacro \
  ros-humble-robot-state-publisher \
  python3-colcon-common-extensions

if ! grep -q "/opt/ros/humble/setup.bash" "$HOME/.bashrc"; then
  echo "source /opt/ros/humble/setup.bash" >> "$HOME/.bashrc"
fi

echo "=== [3/4] 安裝 sherpa-onnx 與音訊套件 ==="
python3 -m pip install --user --upgrade sherpa-onnx soundfile pyserial

echo "=== [4/4] 下載離線語音模型 (SenseVoice int8 + Matcha TTS + Silero VAD) ==="
bash "${SCRIPT_DIR}/install_voice_models.sh"

echo ""
echo "=========================================="
echo "  ROS 2 Humble + 語音模型安裝完成！"
echo "=========================================="
echo "後續接上 YDLIDAR-X2L 時，建議建置光達與雷射里程計工作區："
echo "  mkdir -p ~/ros2_ws/src && cd ~/ros2_ws/src"
echo "  git clone https://github.com/YDLIDAR/ydlidar_ros2_driver.git"
echo "  git clone https://github.com/Adlink-ROS/rf2o_laser_odometry.git"
echo "  source /opt/ros/humble/setup.bash && cd ~/ros2_ws && colcon build --symlink-install"
