# 智慧送藥車 AI 控制與 Jetson 部署套件

以 **Jetson Orin Nano 8GB** 為部署基準（並向下/向上相容 Orin NX 16GB 與 AGX Orin 32GB），整合 `llama.cpp`（`Qwen3.5-4B-MTP-GGUF`）、Function Calling 評測基準、確定性安全護欄與 ROS 2 / Nav2 橋接的完整專案骨架。

## 目錄結構

```text
.
├── configs/
│   ├── hospital_map.json          # 病房白名單、同音別名、Nav2 座標與安全策略
│   └── memory_budget.json         # 各型號 Jetson 統一記憶體配額建議
├── deploy/
│   └── medbot-llm.service         # Jetson 開機自啟 llama-server systemd 服務
├── docs/
│   └── architecture_and_budget.md # 系統架構圖、記憶體預算表與 8GB 無桌面優化清單
├── eval/
│   ├── test_cases.json            # 18 題繁中送藥車 Function Calling 測試集（含 ASR 雜訊與防注入）
│   └── benchmark_fc.py            # 準確率、Cold/Warm TTFT、tok/s 與記憶體壓測工具
├── medbot_ai/
│   ├── config.py                  # 地圖白名單與別名正規化
│   ├── tools_schema.py            # 固定 System Prompt（最大化 KV Cache 命中）與 7 個工具 Schema
│   ├── safety_guard.py            # 確定性安全護欄（房號白名單、移動鎖、低電量鎖、二次確認）
│   ├── llm_client.py              # llama-server OpenAI 相容客戶端 + 離線模擬客戶端
│   ├── ros2_bridge.py             # ROS 2 (rclpy + Nav2) 實機橋接與本地模擬底盤
│   ├── controller.py              # 急停快速通道 + 二次確認狀態機主控制器
│   └── cli.py                     # 互動式測試終端
├── scripts/
│   ├── check_jetson.sh            # Jetson 硬體、JetPack、開機模式與記憶體診斷
│   └── start_llm_server.sh        # 支援 PROFILE / MTP A/B 測試的 llama-server 啟動腳本
└── tests/
    └── test_medbot.py             # 安全護欄、狀態機與評測工具單元測試
```

## 快速開始

### 1. 在 Mac / PC 本地模擬體驗（無需 GPU 或 ROS 2）

```bash
# 執行單元測試
python3 -m unittest discover -s tests -v

# 啟動離線互動送藥車控制台（體驗二次確認、急停穿透、低電量攔截）
python3 -m medbot_ai.cli --mock

# 乾跑 Function Calling 評測流程
python3 eval/benchmark_fc.py --mock --tag dryrun
```

### 2. 在 Jetson 上診斷硬體與啟動 LLM

```bash
# Step 1：確認 Jetson 型號、桌面狀態與可用記憶體
bash scripts/check_jetson.sh

# Step 2：啟動 llama-server（預設 UD-Q4_K_XL + MTP draft=2 + 關閉 Thinking + --jinja）
bash scripts/start_llm_server.sh
```

### 3. A/B 實測不同量化版本與 MTP 參數

```bash
# 實驗 A：UD-Q4_K_XL + MTP draft=2
PROFILE=q4 DRAFT_N_MAX=2 bash scripts/start_llm_server.sh
# 另開終端執行評測
python3 eval/benchmark_fc.py --base-url http://127.0.0.1:8080 --tag q4_mtp2

# 實驗 B：UD-Q4_K_XL 關閉 MTP（對照組）
PROFILE=q4 DRAFT_N_MAX=0 bash scripts/start_llm_server.sh
python3 eval/benchmark_fc.py --base-url http://127.0.0.1:8080 --tag q4_nomtp

# 實驗 C：UD-Q5_K_XL + MTP draft=2（檢查 8GB 記憶體是否吃得下）
PROFILE=q5 DRAFT_N_MAX=2 bash scripts/start_llm_server.sh
python3 eval/benchmark_fc.py --base-url http://127.0.0.1:8080 --tag q5_mtp2
```

評測完成後會在 `eval/results/` 產出對應的 `.md` 與 `.json` 報告，直接對比準確率、Cold/Warm TTFT、Decode 速度與尖峰 RSS。

### 4. 在 Jetson 串接真實 ROS 2 + Nav2

```bash
source /opt/ros/humble/setup.bash   # 依實際 ROS 2 版本調整
python3 -m medbot_ai.cli --base-url http://127.0.0.1:8080 --ros2
```
