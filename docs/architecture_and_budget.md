# 智慧送藥車 AI 控制架構與 Jetson 記憶體預算指南

## 1. 系統整體架構

送藥車屬於安全關鍵（safety-critical）場域，**LLM 只負責語意理解與結構化工具呼叫（Function Calling），絕不直接控制馬達或直接解鎖藥格**。所有高風險指令都必須經過確定性的「安全護欄（Safety Guard）」與「二次確認狀態機」後，才送往 ROS 2 / Nav2。

```mermaid
flowchart LR
    U["護理師 / 病人語音或觸控"] --> ASR["輕量 ASR (sherpa-onnx)"]
    ASR --> CTRL["MedBotController (狀態機)"]
    CTRL <--> LLM["llama-server (Qwen3.5-4B MTP)"]
    CTRL --> GUARD["SafetyGuard (白名單 / 電量 / 移動鎖 / 二次確認)"]
    GUARD -->|"高風險指令需確認"| U
    GUARD -->|"緊急停止直接穿透"| ESTOP["/cmd_vel 歸零 + Cancel Nav2"]
    GUARD -->|"驗證通過"| ROS["Ros2Nav2Bridge (rclpy)"]
    ROS --> NAV["Nav2 NavigateToPose"]
    ROS --> BOX["藥格電磁鎖 Service"]
```

### 核心設計原則
1. **固定 System Prompt + Tool Schema 置頂**：最大化 `llama-server` 的 Prompt Cache（KV cache reuse），把短指令的體感延遲（TTFT）壓到最低。
2. **關閉 Thinking（`enable_thinking: false`）**：避免 Qwen3.5 輸出冗長 `<think>` 區塊造成延遲與 token 截斷。
3. **確定性安全護欄（SafetyGuard）**：
   - 房號白名單驗證（並支援常見 ASR 同音別名正規化，例如「三洞二」→ `302`）。
   - 藥格編號範圍檢查（`1..4`）。
   - 行駛中禁止開啟藥格；低電量（< 20%）禁止接新送藥任務。
   - **高風險動作二次確認**：`deliver_medicine` 與 `open_compartment` 進入 `AWAITING_CONFIRMATION`，需護理師明確確認（語音「確認」或觸控按鈕）才執行。
   - **緊急停止零延遲穿透**：`emergency_stop` 甚至可在不依賴 LLM 的關鍵字快速通道直接觸發，立即取消導航並發佈零速度 `/cmd_vel`。

---

## 2. Jetson 記憶體預算表（統一記憶體 Unified Memory）

Jetson 的 CPU 與 GPU 共用同一塊實體記憶體，估算時必須扣掉 OS、ROS 2、Nav2、ASR 與安全餘裕，不能只看 GGUF 權重檔大小。

| 模組 | Orin Nano 8GB（無桌面，推薦） | Orin Nano 8GB（含桌面） | Orin NX 16GB | AGX Orin 32GB |
| :--- | :---: | :---: | :---: | :---: |
| 推薦量化模型 | `UD-Q4_K_XL` (2.99 GB) | `Q4_K_M` (2.83 GB) | `UD-Q5_K_XL` (3.30 GB) | `Q8_0` (4.61 GB) |
| Context / MTP draft | `4096` / `2` | `2048` / `2` | `8192` / `3` | `8192` / `4` |
| Ubuntu + JetPack OS | ~700 MB | ~1,500 MB | ~1,400 MB | ~1,800 MB |
| ROS 2 + Nav2 + AMCL | ~1,100 MB | ~1,100 MB | ~1,600 MB | ~2,000 MB |
| ASR (sherpa-onnx) + TTS | ~450 MB | ~450 MB | ~1,500 MB (含輕量視覺) | ~2,500 MB |
| `llama-server`（權重 + CUDA + KV） | ~4,100 MB | ~3,700 MB | ~5,200 MB | ~6,500 MB |
| 控制節點與其他服務 | ~250 MB | ~250 MB | ~400 MB | ~500 MB |
| **預留安全餘裕** | **~1,020 MB** | **~620 MB（偏緊）** | **~5,500 MB** | **~17,900 MB** |

> 完整設定檔見 [`configs/memory_budget.json`](../configs/memory_budget.json)。

---

## 3. Jetson Orin Nano 8GB 部署前優化清單

1. **切換無桌面模式（最重要，省 600–900 MB）**：
   ```bash
   sudo systemctl set-default multi-user.target
   sudo reboot
   ```
2. **鎖定效能模式與時脈**（確保推論與導航延遲穩定）：
   ```bash
   sudo nvpmodel -m 0      # MAXN / 最高效能模式（請依散熱與電池續航評估）
   sudo jetson_clocks
   ```
3. **停用多模態 Projector（`--no-mmproj`）**：
   - 目前 MTP 與 `--mmproj` 混用在不同版本 `llama.cpp` 仍有相容性限制，且視覺編碼器會額外佔用記憶體。
   - 送藥車避障建議由 Nav2 Costmap + LiDAR / 深度攝影機負責，不要靠 LLM 看畫面避障。
4. **先跑診斷與評測再決定最終量化版本**：
   ```bash
   bash scripts/check_jetson.sh
   PROFILE=q4 DRAFT_N_MAX=2 bash scripts/start_llm_server.sh
   python3 eval/benchmark_fc.py --base-url http://127.0.0.1:8080 --tag q4_mtp2
   ```
