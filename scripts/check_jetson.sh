#!/usr/bin/env bash
# Jetson 硬體資訊檢測與送藥車 LLM 記憶體預算建議腳本
# 用法：在 Jetson 上透過 SSH 執行 `bash scripts/check_jetson.sh`

set -euo pipefail

echo "=========================================="
echo "  智慧送藥車 - Jetson 硬體與記憶體診斷"
echo "=========================================="

# 1. 硬體型號
if [[ -r /proc/device-tree/model ]]; then
  MODEL="$(tr -d '\0' < /proc/device-tree/model)"
else
  MODEL="非 Jetson 環境 ($(uname -s) $(uname -m))"
fi
echo "[硬體型號] ${MODEL}"

# 2. L4T / JetPack 版本
if [[ -r /etc/nv_tegra_release ]]; then
  echo "[L4T 版本] $(head -n 1 /etc/nv_tegra_release)"
else
  echo "[L4T 版本] 未偵測到 /etc/nv_tegra_release"
fi

# 3. CUDA 與 llama-server
if command -v nvcc >/dev/null 2>&1; then
  echo "[CUDA 版本] $(nvcc --version | grep release | sed 's/.*release //')"
else
  echo "[CUDA 版本] nvcc 未在 PATH 中 (可檢查 /usr/local/cuda/bin/nvcc)"
fi

if command -v llama-server >/dev/null 2>&1; then
  echo "[llama-server] $(command -v llama-server)"
  llama-server --version 2>&1 | head -n 3 || true
else
  echo "[llama-server] 尚未安裝或未加入 PATH"
fi

# 4. 電源模式
if command -v nvpmodel >/dev/null 2>&1; then
  echo "[電源模式] $(nvpmodel -q 2>/dev/null | head -n 2 | tr '\n' ' ')"
fi

# 5. 桌面環境檢查（8GB 裝置非常關鍵）
BOOT_TARGET="unknown"
if command -v systemctl >/dev/null 2>&1; then
  BOOT_TARGET="$(systemctl get-default 2>/dev/null || echo unknown)"
fi
echo "[開機模式] ${BOOT_TARGET}"

# 6. 記憶體狀態
echo ""
echo "--- 記憶體使用狀況 ---"
if command -v free >/dev/null 2>&1; then
  free -h
  TOTAL_MB="$(free -m | awk '/^Mem:/ {print $2}')"
  AVAIL_MB="$(free -m | awk '/^Mem:/ {print $7}')"
  SWAP_MB="$(free -m | awk '/^Swap:/ {print $2}')"
else
  # macOS fallback 僅供本地測試
  TOTAL_MB="$(( $(sysctl -n hw.memsize 2>/dev/null || echo 0) / 1024 / 1024 ))"
  AVAIL_MB="0"
  SWAP_MB="0"
  echo "Total RAM: ${TOTAL_MB} MB (macOS 本地預覽)"
fi

echo ""
echo "=========================================="
echo "  建議部署配置"
echo "=========================================="

if [[ "${TOTAL_MB}" -lt 5000 ]]; then
  echo "偵測到總記憶體約 ${TOTAL_MB} MB (4GB 等級裝置)："
  echo "  - 不建議本機跑 Qwen3.5-4B，容易 OOM。"
  echo "  - 建議改用 Qwen3.5-2B 4-bit，或由區網主機提供 LLM API。"
elif [[ "${TOTAL_MB}" -lt 10000 ]]; then
  echo "偵測到總記憶體約 ${TOTAL_MB} MB (8GB 等級，如 Orin Nano / NX 8GB)："
  if [[ "${BOOT_TARGET}" == "graphical.target" ]]; then
    echo "  [警告] 目前為桌面模式 (graphical.target)，會多佔約 600–900 MB 記憶體！"
    echo "  建議切換無桌面模式：sudo systemctl set-default multi-user.target && sudo reboot"
    echo "  - 若保留桌面：優先測 Q4_K_M + -c 2048，先不要直接上 UD-Q5_K_XL。"
  else
    echo "  - 建議首選：unsloth/Qwen3.5-4B-MTP-GGUF:UD-Q4_K_XL"
    echo "  - 建議啟動：PROFILE=q4 CONTEXT_SIZE=4096 DRAFT_N_MAX=2 bash scripts/start_llm_server.sh"
  fi
  if [[ "${AVAIL_MB}" -gt 0 && "${AVAIL_MB}" -lt 5200 ]]; then
    echo "  [注意] 目前可用記憶體僅 ${AVAIL_MB} MB；啟動 ROS 2 + Nav2 + LLM 後餘裕會非常緊，請先關閉非必要常駐程式。"
  fi
  if [[ "${SWAP_MB}" -lt 2048 ]]; then
    echo "  [建議] 目前 Swap 僅 ${SWAP_MB} MB，建議設定 4GB zram 防止系統尖峰瞬間 OOM。"
  fi
elif [[ "${TOTAL_MB}" -lt 20000 ]]; then
  echo "偵測到總記憶體約 ${TOTAL_MB} MB (16GB 等級，如 Orin NX 16GB)："
  echo "  - 建議首選：unsloth/Qwen3.5-4B-MTP-GGUF:UD-Q5_K_XL（並對照 UD-Q6_K_XL）"
  echo "  - 建議啟動：PROFILE=q5 CONTEXT_SIZE=8192 DRAFT_N_MAX=3 bash scripts/start_llm_server.sh"
else
  echo "偵測到總記憶體約 ${TOTAL_MB} MB (32GB+ 等級，如 AGX Orin)："
  echo "  - 建議首選：unsloth/Qwen3.5-4B-MTP-GGUF:Q8_0"
  echo "  - 建議啟動：PROFILE=q8 CONTEXT_SIZE=8192 DRAFT_N_MAX=4 bash scripts/start_llm_server.sh"
fi

echo ""
echo "提示：可接著執行 scripts/start_llm_server.sh 與 python3 eval/benchmark_fc.py 進行實測。"
