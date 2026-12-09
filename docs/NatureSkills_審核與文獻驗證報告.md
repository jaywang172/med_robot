# Nature Skills 全套審查與文獻交叉驗證報告（智慧送藥車 C802 計畫書）

本報告紀錄針對 [NSTC_C802_計畫書草稿.md](NSTC_C802_計畫書草稿.md) 套用 `nature-academic-search`、`nature-ref-verifier`、`nature-reviewer`、`nature-proposal-writer` 與 `nature-figure` 所執行的完整稽核與修正軌跡。

---

## 一、`nature-ref-verifier` 文獻多源交叉核驗結果

- **驗證總數**：**49 篇參考文獻**（全數於正文有對應引用）
  - **Crossref + OpenAlex 雙源驗證通過（`✅ Verified`）**：37 篇國際期刊／頂會與預印本論文（涵蓋 *Nature Medicine* 2025、*npj Digital Medicine* 2026、*Science Robotics* 2022、*IEEE RA-L* 2026、*ACM SIGKDD* 2025、*ACM THRI* 2025、*ACM TOIS* 2025、*ACM CSUR* 2023/2026、*BMJ Quality & Safety* 2021、*BMC Nursing* 2025、*BMC Medical Informatics* 2025、*DIGITAL HEALTH* 2026、*Journal of Hospital Infection* 2025、*Findings of ACL* 2024 等）
  - **官方與實地瀏覽器核驗來源（`✅ Verified`）**：12 筆（WHO 2017 官方報告 `WHO/HIS/SDS/2017.6`、衛生福利部 2024/2025/2026 三班護病比與護理人力政策公告、TFDA 資料集 9122、自由時報健康網 2026 中山附醫×仁寶報導，以及 Aethon / Relay / Keenon / Pudu / Robotomated 官方頁面）
- **成功攔截並修正之初稿錯誤**：
  1. 刪除無法核驗之初稿引文（舊 `Lee et al., 2024`、`Qwen Team 2025` 非正式標題），替換為 Crossref/OpenAlex 實查核驗之 `Yang et al. (2025) Qwen3 Technical Report`（`10.48550/arxiv.2505.09388`）、`Alameda-Pineda et al. (2025)`（`10.1007/s12369-025-01330-6`）與 `Pita et al. (2025)`（`10.1111/exsy.70112`）。
  2. 修正 `Kyrarini et al.` 年份由 `2023` 更正為正確出版年 **2021**（*Technologies*, 9(1), 8, `10.3390/technologies9010008`）。
  3. 修正 `Ravichandran et al.` 正確出版資訊為 *IEEE Robotics and Automation Letters*, **2026**, 11(4), 4649–4656（`10.1109/lra.2026.3667488`）。
  4. 攔截 RF2O DOI 張冠李戴錯誤（原查 `7487158` 實指向另一篇微操作論文），更正為 Crossref 正確 DOI `10.1109/icra.2016.7487647`（Jaimez et al., 2016, pp. 4479–4485）。
  5. 補齊正文提及但初稿漏列之 Swiss Cheese Model 原始出處 `Reason (2000), BMJ`（`10.1136/bmj.320.7237.768`）。

---

## 二、`nature-reviewer` ＋ `nature-proposal-writer` 程式碼與科學邏輯自審修正表

| 審查項目 | 初稿漏洞（對照實機程式碼與日誌） | 升級版修正處置 |
| :--- | :--- | :--- |
| 8GB 統一記憶體數據矛盾 | `configs/memory_budget.json` 標明 Linux 可用 RAM 為 **7,620 MB**；`5.88 GB` 為純 LLM 單模組基準，未含 ROS 2 (~1.1 GB) 與語音 (~0.45 GB) | 修正圖 6b 與內文以 **7,620 MB** 為上限，誠實呈現 7.43 GB 共存壓迫並明確規劃 `-c 2048` + KV `q8_0` 壓測，共存目標改為 `≤ 7.0 GB` |
| `care_jetson_20` 欄位與語意瑕疵 | 表 2 誤把完整回覆耗時 `2,156.4 ms` 置於 Warm TTFT、誤填未量測之 `< 6,000 MB`；人工複審抓出 #16「馬便」錯字與 #17「改天再來」不適切回覆 | 獨立註記 `care_jetson_20` 指標、刪除未量測記憶體宣稱、誠實揭露自動化規則盲區並於 WP5 導入護理／藥學專家語意複核 |
| `tc17` 多工具注入與 QR 未串接 | `controller.py` 僅截斷取 `tool_calls[0]` 而非拒絕；`scan_qr_from_image()` 已寫妥單元測試但尚未接進 `PatientCareSession` | 坦誠列為前期辨識缺口，於 WP2 實作 `len(tool_calls) > 1` 致動硬性 `DENY`、於 WP5 完成鏡頭 QR 串接 |
| 硬體規格與 C803 不一致 | §4.2 寫無編碼器 2 線馬達＋L298N，但表 C803 編列編碼器馬達＋TB6612FNG | 統一說明前期以 2 線＋L298N 驗證，表 C803 編列升級 6 線編碼器＋TB6612FNG＋MPU6050（啟用 `HAS_ENCODERS 1`） |
| 統計檢定力與倫理時程 | `N=24–30` 缺 G*Power 依據與順序控制；未說明 IRB 審查需 4–8 週前置 | 補上 G*Power 3.1（`α=0.05, 1−β=0.80, d=0.78 -> n≥15/組, N=30`）、AB/BA 平衡設計、M1 即送 IRB 與本機零留存隱私規範 |
| 過度宣稱收斂（Anti-Slop） | 籠統宣稱「100% 攔截率」、「急停零延遲」 | 限縮為「對 50 題紅隊集中策略定義未授權致動呼叫達 100% 硬性攔截」；區分 D9 毫秒級硬體急停與語音繞過 LLM 急停（含 ~0.7 s VAD+STT） |

---

## 三、`nature-figure` 科研圖表 QA 稽核結果

- **視覺與無障礙升級**：全數數據圖表改用色盲友善 Okabe-Ito／臨床專業色盤、300 DPI 高解析 PNG 並同步輸出向量 PDF（`pdf.fonttype = 42`）。
- **自動化對齊門禁（`audit_panel_alignment.py`）**：三面板實證圖 `fig6_eval_benchmarks` 通過對齊檢查（`verdict: PASS`, `fail: 0`, `warn: 0`）。
- **PDF 字級與間距檢查（`audit_pdf_text.py`）**：最小字級 `6.9 pt ≥ 5 pt`、`below minimum: 0`、`spacing issues: 0`（`verdict: PASS`）。
- **逐圖人工視覺覆核**：確認 7 張縮圖均無文字重疊、裁切或繁體缺字。
