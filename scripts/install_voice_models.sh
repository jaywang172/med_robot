#!/usr/bin/env bash
# 在 Jetson 上下載並安裝輕量離線中文 STT (SenseVoice int8) 與 TTS (Matcha-zh-baker) 模型
# 總硬碟約 350 MB，純 CPU 執行不與 llama-server 搶 GPU 記憶體

set -euo pipefail

VOICE_DIR="${VOICE_DIR:-$HOME/medbot/models/voice}"
mkdir -p "${VOICE_DIR}"
cd "${VOICE_DIR}"

echo "=== 1/2 下載 STT：SenseVoice int8 (228 MB, 支援中/英/粵與標點) ==="
STT_PKG="sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17.tar.bz2"
if [[ ! -d "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17" ]]; then
  curl -L --fail --continue-at - -o "${STT_PKG}" \
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/${STT_PKG}"
  tar -xjf "${STT_PKG}"
  rm -f "${STT_PKG}"
fi

echo "=== 2/2 下載 TTS：Matcha-zh-baker (72 MB) + Vocos 22kHz Vocoder (51 MB) ==="
TTS_PKG="matcha-icefall-zh-baker.tar.bz2"
if [[ ! -d "matcha-icefall-zh-baker" ]]; then
  curl -L --fail --continue-at - -o "${TTS_PKG}" \
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/${TTS_PKG}"
  tar -xjf "${TTS_PKG}"
  rm -f "${TTS_PKG}"
fi

if [[ ! -f "matcha-icefall-zh-baker/vocos-22khz-univ.onnx" ]]; then
  curl -L --fail --continue-at - -o "matcha-icefall-zh-baker/vocos-22khz-univ.onnx" \
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/vocoder-models/vocos-22khz-univ.onnx"
fi

echo "=== 3/3 下載 VAD：Silero VAD ONNX (~2 MB，自動偵測人聲起訖斷句) ==="
if [[ ! -f "silero_vad.onnx" ]]; then
  curl -L --fail --continue-at - -o "silero_vad.onnx" \
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/silero_vad.onnx"
fi

echo ""
echo "語音模型下載完成！目錄內容："
ls -lh "${VOICE_DIR}"
echo "若尚未安裝 Python 套件請執行：pip install sherpa-onnx soundfile"
