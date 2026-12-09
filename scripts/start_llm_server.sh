#!/usr/bin/env bash
# 智慧送藥車 llama-server 啟動腳本（支援 Jetson CUDA + MTP A/B 實測）
#
# 常用範例：
#   1. Orin Nano 8GB 首選（UD-Q4_K_XL + MTP draft=2）：
#      bash scripts/start_llm_server.sh
#
#   2. 測試 UD-Q5_K_XL + MTP draft=4：
#      PROFILE=q5 DRAFT_N_MAX=4 bash scripts/start_llm_server.sh
#
#   3. 關閉 MTP 當對照組（A/B 測速）：
#      PROFILE=q4 DRAFT_N_MAX=0 bash scripts/start_llm_server.sh
#
#   4. 使用本機已下載好的 GGUF 檔案（離線環境）：
#      MODEL_PATH=/models/Qwen3.5-4B-MTP-UD-Q4_K_XL.gguf bash scripts/start_llm_server.sh

set -euo pipefail

LLAMA_SERVER_BIN="${LLAMA_SERVER_BIN:-llama-server}"
PROFILE="${PROFILE:-q4}"
MODEL_PATH="${MODEL_PATH:-}"
CONTEXT_SIZE="${CONTEXT_SIZE:-4096}"
DRAFT_N_MAX="${DRAFT_N_MAX:-2}"          # 設為 0 會關閉 MTP，方便 A/B 測試
GPU_LAYERS="${GPU_LAYERS:-99}"
PARALLEL_SLOTS="${PARALLEL_SLOTS:-1}"
HOST="${HOST:-127.0.0.1}"
PORT="${PORT:-8080}"
DISABLE_THINKING="${DISABLE_THINKING:-1}" # 1=關閉 Thinking（送藥車建議關閉）
KV_CACHE_TYPE="${KV_CACHE_TYPE:-}"        # 選填，如 q8_0 可再省一點 KV 記憶體
LOAD_MODE="${LOAD_MODE:-dio}"             # Jetson 統一記憶體強烈建議 dio (DirectIO) 繞過 page cache 雙倍佔用
BATCH_SIZE="${BATCH_SIZE:-512}"           # 縮小 prefill batch buffer，省下數百 MB 並讓 MTP context 穩載
UBATCH_SIZE="${UBATCH_SIZE:-256}"

if ! command -v "${LLAMA_SERVER_BIN}" >/dev/null 2>&1; then
  echo "[錯誤] 找不到 ${LLAMA_SERVER_BIN}，請先編譯或安裝支援 CUDA + MTP 的 llama.cpp。" >&2
  exit 1
fi

HF_REPO="unsloth/Qwen3.5-4B-MTP-GGUF"
case "${PROFILE}" in
  q3)  HF_QUANT="UD-Q3_K_XL" ;;
  q4m) HF_QUANT="Q4_K_M" ;;
  q4)  HF_QUANT="UD-Q4_K_XL" ;;
  q5)  HF_QUANT="UD-Q5_K_XL" ;;
  q6)  HF_QUANT="UD-Q6_K_XL" ;;
  q8)  HF_QUANT="Q8_0" ;;
  *)
    echo "[錯誤] 不支援的 PROFILE='${PROFILE}'，可選：q3 | q4m | q4 | q5 | q6 | q8" >&2
    exit 1
    ;;
esac

ARGS=(
  -ngl "${GPU_LAYERS}"
  -c "${CONTEXT_SIZE}"
  -b "${BATCH_SIZE}"
  -ub "${UBATCH_SIZE}"
  -fa on
  -np "${PARALLEL_SLOTS}"
  --no-mmproj
  --jinja
  --host "${HOST}"
  --port "${PORT}"
  --metrics
)

export LLAMA_ARG_LOAD_MODE="${LOAD_MODE}"

if [[ -n "${MODEL_PATH}" ]]; then
  ARGS+=(-m "${MODEL_PATH}")
  MODEL_DISPLAY="${MODEL_PATH}"
else
  ARGS+=(-hf "${HF_REPO}:${HF_QUANT}")
  MODEL_DISPLAY="${HF_REPO}:${HF_QUANT}"
fi

if [[ "${DISABLE_THINKING}" == "1" ]]; then
  ARGS+=(--chat-template-kwargs '{"enable_thinking": false}')
fi

if [[ "${DRAFT_N_MAX}" -gt 0 ]]; then
  ARGS+=(--spec-type draft-mtp --spec-draft-n-max "${DRAFT_N_MAX}")
  MTP_DISPLAY="開啟 (draft-n-max=${DRAFT_N_MAX})"
else
  MTP_DISPLAY="關閉 (基準對照組)"
fi

if [[ -n "${KV_CACHE_TYPE}" ]]; then
  ARGS+=(-ctk "${KV_CACHE_TYPE}" -ctv "${KV_CACHE_TYPE}")
fi

echo "=========================================="
echo "  啟動送藥車 llama-server"
echo "=========================================="
echo "模型       : ${MODEL_DISPLAY}"
echo "MTP        : ${MTP_DISPLAY}"
echo "Context    : ${CONTEXT_SIZE} (slots=${PARALLEL_SLOTS})"
echo "Thinking   : $([[ "${DISABLE_THINKING}" == "1" ]] && echo "關閉" || echo "開啟")"
echo "監聽位址   : http://${HOST}:${PORT}"
echo "完整參數   : ${LLAMA_SERVER_BIN} ${ARGS[*]}"
echo "=========================================="

exec "${LLAMA_SERVER_BIN}" "${ARGS[@]}"
