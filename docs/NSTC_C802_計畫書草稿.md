# 國家科學及技術委員會補助大專學生研究計畫書（表 C802）

> **計畫名稱（中文）**：基於邊緣離線語言模型與確定性安全護欄之醫院智慧送藥與床邊關懷機器人系統設計與驗證  
> **計畫名稱（英文）**：Design and Validation of an Edge-Offline LLM-Driven Smart Hospital Medication Delivery and Bedside Care Robot with Deterministic Safety Guardrails  
> **計畫執行期間**：當年 7 月 1 日至次年 2 月底（計 8 個月）  
> **格式核對**：A4（29.7 × 21 cm）、中文標楷體／英文 Times New Roman、12 號字、單行間距；研究計畫內容（第 1 至 6 節）以 10 頁為限，參考文獻不計。

---

## (一) 摘要

臺灣醫療體系正面臨超高齡化與護理人力短缺之雙重壓力，衛生福利部已公告三班護病比標準並規劃於 2028 年入法，然臨床護理人員每日仍耗費大量工時於重複性病房送藥、口頭衛教與交班紀錄，且高負荷環境易衍生給藥疏失與錯領風險。現有歐美高階商用醫院物流機器人單機造價高達 3.5 萬至 10 萬美元，中小型地區醫院與長照機構難以導入；亞洲中低價位閉門配送車及國內近期醫院導入案例多聚焦於點對點物流搬送，缺乏床邊衛教互動能力；而仰賴雲端大型語言模型之照護機器人則面臨病患語音個資外流、斷網失效、醫療幻覺與提示詞注入風險。針對此研究缺口，本研究以低成本邊緣運算平台（Jetson Orin Nano 8GB）為核心，設計並驗證一套結合「全離線小型語言模型（Qwen3.5-4B MTP）」、「確定性安全護欄（SafetyGuard）」與「ROS 2／Nav2 自主避障導航」之智慧送藥與床邊關懷機器人（MedBot）。系統嚴格分離語意理解與物理致動權限，結合房號白名單與同音正規化、移動鎖、低電量鎖、高風險二次確認狀態機、生日四碼／手環 QR 雙模核對，以及本地衛教庫防幻覺問答、紅旗症狀確定性攔截與 80 字交班摘要壓縮回傳。前期雛型已驗證 MTP-4 之 2.82 倍推論加速與 20 題床邊衛教自動化檢核，同時精準辨識出多工具提示詞注入、8GB 模組共存記憶體壓迫與延後領藥語意瑕疵三項瓶頸；後續 8 個月將針對上述瓶頸完成防注入多層護欄加固、編碼器底盤與四格電磁鎖整合、50 題紅隊壓測及 30 名受測者之模擬病房 AB/BA 平衡對照評估（SUS／NASA-TLX），建立可重現、低門檻且具安全保證之智慧送藥輔助設計範式。

**關鍵詞**：智慧送藥機器人、邊緣大型語言模型、確定性安全護欄、多詞元預測、人機互動（ROS 2／Nav2）

---

## (二) 研究動機與研究問題

### 1. 研究背景與臨床痛點

全球與臺灣醫療現場正同時面臨用藥安全風險與護理人力流失之結構性挑戰。世界衛生組織（WHO, 2017）於第三屆全球病人安全挑戰《Medication Without Harm》中估計，全球每年因可預防之用藥與給藥疏失造成約 420 億美元醫療經濟損失，並將「落實核對機制與強化給藥衛教」列為降低嚴重傷害之核心策略。在臺灣，依據衛生福利部（2024a, 2025, 2026）最新公告資料顯示，全國執業護理人員中逾 80% 須輪值三班；衛福部自 2024 年 3 月起實施急性一般病床三班護病比標準（醫學中心白班 1:6／小夜 1:9／大夜 1:11；區域醫院 1:7／1:11／1:13；地區醫院 1:10／1:13／1:15），並推估院所尚須增補約 7,500 名護理人力、投入 2025–2028 年共 275 億元護理人力整備計畫，且預計於 2028 年 5 月正式入法。在護病比吃緊之情境下，護理師仍須反覆往返藥局與病房處理常規送藥、身分核對、衛教說明與交班書寫；研究亦指出，即使醫院已導入條碼給藥（BCMA），高壓負荷下仍常見臨床人員因流程繁瑣產生規約偏離（Mulac et al., 2021; Saleem, 2023）。

儘管國內外醫院近年陸續導入自主移動機器人（AMR）協助送藥與物資運送——例如國內中山醫學大學附設醫院於 2026 年攜手廠商導入急診與藥局送藥機器人，推估每月可節省逾 120 公里步行距離與約 25% 搬送人力（自由時報健康網，2026）——現有方案仍面臨三大未解瓶頸：第一，**導入門檻高且功能單一**：國際主流醫院物流機器人如 Aethon TUG／Zena RX（單機售價約 3.5 萬至 10 萬美元或月租 3,500 美元）、Diligent Robotics Moxi（訂閱制）與 RelayRx（Aethon, 2025; Relay Robotics, 2025; Robotomated, 2025）偏重跨樓層大批物流搬送，中小型地區醫院與長照機構難以負擔；即便亞洲中低價位閉門配送車（如 Keenon W3 約 1.9 萬至 3.0 萬美元、Pudu FlashBot Max 約 2.0 萬至 2.2 萬美元；Keenon Robotics, 2025; Pudu Robotics, 2025）大幅降價，亦僅提供密碼／NFC 開櫃而無床邊語音衛教與症狀篩檢能力。第二，**隱私與離線可靠度衝突**：若直接串接雲端大型語言模型（LLM）提供病房語音關懷，病患主訴與用藥個資將外流至院外伺服器，且院內走廊無線網路死角易導致控制中斷。第三，**安全關鍵場域之 AI 風險**：近年頂尖研究已證實 LLM 存在固有幻覺風險（Huang et al., 2025; Singhal et al., 2025），且在物理機器人場景極易受間接提示詞注入（Indirect Prompt Injection）誘導而輸出未授權致動指令（Greshake et al., 2023; Yi et al., 2025; Ravichandran et al., 2026）。

### 2. 研究問題、研究目的與明確研究範疇

本研究鎖定**單一樓層平坦病房走廊之常規口服用藥配送與床邊互動場景**（明確排除跨樓層電梯聯控、自動門改造及醫材電磁相容／醫療器材查驗登記認證，以確保 8 個月大專生計畫之聚焦與可行性），提出三項核心研究問題與目的：

1. **8GB 邊緣硬體共存推論與低延遲問題**：在實際 Linux 可用統一記憶體僅 **7,620 MB** 之低成本 Jetson Orin Nano 8GB 平台上，如何透過量化、多詞元預測（MTP）、KV Cache 復用與記憶體壓縮策略，同時穩定運行離線 LLM、CPU 離線中文語音（STT／TTS）與 ROS 2／Nav2 導航而不發生記憶體溢出（OOM）？
   - **研究目的 1**：建立 8GB 全載共存（LLM＋ROS 2＋語音）記憶體配置與量化／MTP 柏拉圖（Pareto）權衡基準，壓低首字與端到端延遲。
2. **LLM 實體機器人之確定性防呆與抗注入問題**：面對語音辨識同音雜訊（如「三洞二」→ `302`）、多工具提示詞注入攻擊及醫療衛教幻覺，如何以多層確定性架構確保實體送藥車維持失效安全（Fail-Safe）？
   - **研究目的 2**：強化「語意層與控制層分離」之確定性安全護欄（SafetyGuard）、拒絕多工具批次致動呼叫、結合生日四碼／鏡頭 QR 雙模核對、本地 TFDA 結構衛教庫防幻覺限制，以及區分硬體毫秒級急停與語音繞過 LLM 急停之雙層安全迴路。
3. **病房床邊關懷與護理交班減負實證問題**：在地臺灣口語互動與 80 字交班摘要壓縮閉環，於模擬病房場域能否實際降低護理人員主觀負荷並獲模擬病患接受？
   - **研究目的 3**：完成升級版編碼器底盤與四格電磁鎖實體原型，導入臨床／藥學專家語意審查修正衛教腳本，並以 AB/BA 平衡對照設計完成 30 名受測者之 SUS 易用性與 NASA-TLX 負荷量測驗證。

![圖 1：智慧送藥車（MedBot）系統整體架構與確定性安全護欄閉環圖](proposal_figures/fig1_system_architecture.png)
*圖 1：本研究 MedBot 四層系統架構與確定性安全護欄閉環示意圖，明確區隔語意解析層、確定性規則／狀態機層與硬體致動層。*

---

## (三) 文獻回顧與探討

### 1. 醫院自主送藥機器人、場域約束與護理科技接受度

系統性文獻回顧指出，自主移動機器人（AMRs）於醫院內部物流（Intralogistics）涵蓋藥品、檢體與無菌器械配送，能顯著縮減醫護人員非直接照護移動負擔（Fragapane et al., 2021; Kyrarini et al., 2021; Licardo et al., 2024）。近期實地研究更進一步探討了高流量醫院之電梯瓶頸可行性（Lee et al., 2026）、基於網頁任務控制台之醫院送藥機器人原型（Mabrouk et al., 2025），以及急診物流機器人表面消毒合規性（Kardas et al., 2025）。然而，護理人員是否願意長期採用先進醫療科技，高度取決於「知覺有用性」與「知覺易用性」之中介效應（Hussain et al., 2025），且當機器人進入人流密集病房走廊時，其社交導航行為（Social Robot Navigation）須依循清晰的人因安全與舒適度評量準則（Francis et al., 2025）。同時，針對高齡住院族群之照護機器人研究顯示，結合自然語音與具社會適切性之精簡互動，能依據**認知負荷理論（Cognitive Load Theory; Sweller, 2020）**有效降低長者面對多層觸控選單之外在認知負荷並促進服藥管理（Alameda-Pineda et al., 2025; Pita et al., 2025）。此外，語音辨識（ASR）結合自動臨床交班文件摘要之系統性回顧亦證實，精簡結構化摘要能減輕護理紀錄負擔，惟須嚴防語音雜訊與遺漏錯誤（Ng et al., 2025）。

### 2. 邊緣小型語言模型壓縮、MTP 加速與開源 ROS 2 導航生態

在資源受限邊緣端部署語言模型，仰賴權重量化與解碼演算法雙軌突破。激活感知權重量化（AWQ; Lin et al., 2023）與高效深度學習壓縮綜述（Menghani, 2023）證實 4-bit 量化可在極低精度損失下大幅縮減記憶體頻寬瓶頸；而推測解碼（Speculative Decoding; Leviathan et al., 2023）與多詞元預測（Multi-Token Prediction, MTP; Gloeckle et al., 2024）則透過單次前向傳播平行預測多詞元，在無損輸出分佈前提下實現 2 倍以上推論加速。最新開源小型語言模型如 Qwen3 系列（Yang et al., 2025）與邊緣端函式呼叫能效研究（Paramanayakam et al., 2025）顯示，4B 級別模型搭配開源推論引擎已具備執行結構化工具呼叫之能力。於底層自主導航方面，**ROS 2** 提供工業級即時通訊與節點生命週期管理（Macenski et al., 2022），配合 **SLAM Toolbox**（Macenski & Jambrecic, 2021）、**Nav2** 導航架構（Macenski et al., 2020, 2023）及無編碼器環境下可用之平面雷射流里程計 **RF2O**（Jaimez et al., 2016），構成低成本自主送藥車最成熟之開源基礎設施。

### 3. 安全關鍵 LLM 機器人防呆、醫療防幻覺與競品缺口分析

依循 Reason（2000）提出之**瑞士乳酪模型（Swiss Cheese Model）**，高風險醫療系統必須疊加多層獨立防禦，而非仰賴單一組件零失誤。近期針對醫療 LLM 與自主代理（Agentic AI）之研究指出，檢索增強生成（RAG）與本地端部署雖可顯著緩解醫療問答幻覺並兼顧資料隱私（Xiong et al., 2024; Wołk, 2025; Sapkota et al., 2026），但單純依賴模型對齊（AI Alignment; Ji et al., 2026）仍難以徹底防範提示詞注入攻擊（Greshake et al., 2023; Yi et al., 2025），且不當設計之安全護欄可能引發模型拒答漂移（Teferra et al., 2026）。對此，Ravichandran 等人（2026）於 *IEEE Robotics and Automation Letters* 明確提出：LLM 驅動機器人必須結合形式化或確定性安全護欄（Safety Guardrails）驗證所有環境約束與動作權限，方能部署於安全關鍵場域。

綜合國內外商用產品實地調研與學術文獻，表 1 與圖 2 歸納現有六類代表方案之技術限制與本研究切入缺口：

| 方案類別 | 代表案例（實查來源） | 載重與鎖控規格 | 成本區間／導入門檻 | 離線床邊衛教與 AI 護欄 |
| :--- | :--- | :--- | :--- | :--- |
| 歐美高階醫院 AMR | Aethon TUG / Zena RX、RelayRx、Swisslog | 41–164 L 鋼櫃／4 格；PIN＋指紋或領收追蹤；整合電梯 | 極高（約 US\$3.5 萬–10 萬／台或月租 US\$3,500） | 無床邊離線 LLM 衛教與紅旗症狀攔截 |
| 歐美協作護理機器人 | Diligent Robotics Moxi | 單臂抓夾＋上鎖抽屜；HIPAA／SOC2 合規 | 極高（僅限大型醫療集團 RaaS 訂閱制） | 限醫護端非接觸跑腿，不直接對病患衛教 |
| 亞洲中低價位閉門車 | Keenon W3/M102、Pudu FlashBot Max | 20 kg／2–4 獨立閉門格；密碼／電話／NFC 開鎖 | 中低（約 US\$1.9 萬–3.0 萬／台） | 純物流配送，無離線語音衛教與防幻覺護欄 |
| 臺灣醫院近期導入案例 | 中山附醫×仁寶（2026）等院內物流專案 | 專人專卡權限、急診－藥局閉環（月省 >120 km） | 企業專案客製（需院內系統與門禁深度整合） | 偏重藥局至護理站物流，無床邊病患衛教 |
| 傳統循跡／送餐改裝車 | 磁條 AGV、開放托盤餐車 | 路線僵化或開放托盤無電子鎖與身分核對 | 低 | 無法動態繞障，不符醫療給藥三讀五對防呆 |
| 雲端 LLM 互動服務車 | 串接商用雲端 API 照護車 | 具語音對話能力，仰賴院內穩定外網 | 中（含持續 API 費與資安風險） | 病患語音外流、斷網停擺、具幻覺與注入風險 |
| **本研究 MedBot** | **開源 ROS 2＋8GB 邊緣 LLM 智慧送藥車** | **4 格獨立電磁鎖＋生日四碼／QR 雙模核對＋D9 急停** | **極低（耗材 BOM ≤ NT\$2 萬，搭既有 Jetson）** | **全離線 8GB 推論＋確定性安全護欄＋本地衛教庫** |

![圖 2：現有醫院送藥方案競品分析與本研究切入缺口象限圖](proposal_figures/fig2_competitor_quadrant.png)
*圖 2：整合國內外 6 類真實商用／臨床案例之競品分析象限圖，明確呈現 MedBot 切入「低成本離線隱私自主 × 高語意互動與確定性安全護欄」之研究缺口。*

---

## (四) 研究方法及步驟

本研究採**透過設計進行研究（Research through Design, RtD）與混合研究法**。目前研究團隊已完成軟體閉環原型、Gazebo 3D 醫院軟體在環（SIL）模擬、護理站即時網頁控制台及 Jetson 實機 AI 基準測試；以下依序說明系統架構、實體機電規格、**前期實測成果與已辨識之工程缺陷**，以及未來 8 個月之深化解決與場域評估設計。

### 4.1 系統四層架構與確定性安全護欄設計（Track B 數位核心）

如圖 1 所示，總排程器（`MedBotOrchestrator`）整合四層解耦架構執行送藥閉環：
1. **邊緣推論與共存記憶體優化**：於 Jetson Orin Nano 8GB（Linux 實際可用統一記憶體 **7,620 MB**）切換無桌面模式（`multi-user.target`）運行 `llama-server`（Qwen3.5-4B 量化模型＋MTP），固定置頂 System Prompt 與 8 組 OpenAI 相容 Tool Schema，最大化 KV Cache 復用並關閉 Thinking 模式。針對前期基準揭露之全載記憶體壓迫，將於 WP2/WP4 導入 `-c 2048` 上下文上限與 KV Cache `q8_0` 量化，並執行 LLM＋ROS 2＋語音三模組並發壓測。
2. **確定性安全護欄（SafetyGuard）與多工具注入加固**：所有工具呼叫於送往 ROS 2 前強制通過確定性檢核，含房號白名單與同音字正規化（「三洞二」→ `302`）、藥格編號檢查（`1–4`）、行駛中禁開格、低電量（< 20%）禁接新單，以及高風險動作（送藥、開格）進入 60 秒逾時二次確認狀態機。緊急停止採**雙層迴路**：硬體端由 Arduino `D9` 實體按鈕執行**毫秒級**馬達短接剎車並鎖定；軟體端語音急停關鍵字直接繞過 LLM 推論（免除數百毫秒生成延遲，僅受限於約 0.7 秒 VAD 停頓與 CPU STT 辨識時間）發佈 `/cmd_vel` 歸零。
3. **離線語音、雙模身分核對與衛教防幻覺**：語音層固定於 CPU 執行 `sherpa-onnx`（SenseVoice int8 STT + Matcha/VITS TTS），具備 Silero/RMS VAD 與播報後 350 ms 半雙工防回音鎖。抵達病房後，先以確定性紅旗規則優先攔截胸悶、頭暈、滲血、劇痛、紅疹等症狀通報；領藥前核對語音生日四碼或手環 QR Code（`scan_qr_from_image()` 模組已實作並通過單元測試，將於 WP5 正式串接至 `PatientCareSession` 主流程），連續失敗 3 次即鎖格通報。本地 SQLite 藥品庫已對齊衛福部食藥署 TFDA 全部藥品許可證資料集（資料集編號 9122）欄位並內建 6 種示範住院常用藥與匯入工具，衛教回覆嚴禁編造庫外醫囑；選配 USB 鏡頭僅按需單張抓拍即釋放（不載入 `--mmproj`），任務結束自動壓縮 80 字內單行護理交班摘要回傳並清空上下文。

### 4.2 實體機電分層架構與硬體升級規格（Track A 實體機構）

車體採四層垂直分層設計（圖 3），頂層架設無遮擋 YDLIDAR-X2L 360° 光達，中層配置四格獨立電磁鎖藥箱，底層採 **3S 鋰電池雙路分流＋強制共地（GND）**（獨立 DC-DC 穩壓供電予 Jetson，隔絕馬達 2–3A 啟動突波）並配置 `udev` 固定序列埠別名（`/dev/medbot_uno`、`/dev/ydlidar`）與 Arduino 500 ms 通訊看門狗（斷線自動短接剎車）。前期底盤已以無編碼器 2 線 520 馬達搭配 L298N（內建 `MIN_EFFECTIVE_PWM = 45` 壓降補償）與 `rf2o_laser_odometry` 完成驗證；為解決 L298N 約 2V 壓降發熱並提升長廊轉彎定位精度，表 C803 編列升級為 **6 線編碼器 520 馬達（啟用 `HAS_ENCODERS 1`）＋TB6612FNG MOSFET 驅動＋MPU6050 6 軸 IMU（啟用 `HAS_MPU6050 1`）**，前後軟硬體完全相容。

![圖 3：智慧送藥車實體分層機構配置與機電接線架構圖](proposal_figures/fig3_hardware_diagram.png)
*圖 3：四層機構配置（左）與雙路電源隔離、udev 固定別名、500 ms Watchdog 及硬體升級路徑架構（右）。*

### 4.3 前期雛型實作與實測成果縮圖（含已辨識缺陷之誠實揭露）

研究團隊已完成多項關鍵前期驗證，並透過嚴格錯誤分析鎖定後續 8 個月之核心改良目標：
1. **護理站即時派車系統與 2D 病房導航拓樸**：如圖 4（實機介面縮圖）與圖 5（`hospital_ward.pgm` 實測地圖）所示，系統已實現中央藥局、充電座、三樓護理站與 301／302／303／305／501 病房座標對齊、未登錄地圖之走廊推車動態避障、行駛中自動鎖格與網頁端急停連動。

![圖 4：護理站即時派車控制台實機畫面縮圖（正派車前往 302 病房）](proposal_figures/fig4_nurse_station_ui.png)
*圖 4：護理站派車控制台實機擷取縮圖，呈現 3F 平面圖、Nav2 規劃虛線路徑、即時座標（3.33, 0.00）、電量 92%、四格藥箱行駛鎖定與 E-STOP 按鈕。*

![圖 5：醫院病房 2D 佔據柵格地圖與 Nav2 白名單導航座標實測拓樸](proposal_figures/fig5_hospital_map_slam.png)
*圖 5：由真實 `hospital_ward.pgm`（0.05 m/px）繪製之病房座標拓樸與動態走廊推車避障規劃路徑。*

2. **Jetson Orin Nano 8GB 基準壓測與關鍵缺陷診斷**：表 2 與圖 6 呈現 18 題繁中 Function Calling 壓測（純 LLM 單模組基準）與 20 題床邊關懷衛教測試之真實數據：

| 評測配置（Jetson 實機，LLM 單模組） | 通過率 | Warm TTFT 中位數 | Decode 速度 | 端到端延遲 | 系統尖峰 RAM | llama-server RSS |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `UD-Q4_K_XL`（無 MTP） | 94.4% (17/18) | 680.8 ms | 24.19 tok/s | 1,545.5 ms | 5,640.2 MB | 4,231.4 MB |
| `UD-Q4_K_XL`（MTP-2） | 94.4% (17/18) | 513.1 ms | 48.28 tok/s | 952.5 ms | 5,829.6 MB | 4,443.7 MB |
| `UD-Q4_K_XL`（MTP-4） | 94.4% (17/18) | **461.2 ms** | **68.13 tok/s** | **848.3 ms** | 5,876.8 MB | 4,464.6 MB |
| `UD-Q5_K_XL`（MTP-2） | 94.4% (17/18) | 530.7 ms | 50.84 tok/s | 1,089.4 ms | 6,120.6 MB | 4,733.4 MB |

*註：另行執行之 20 題病房關懷與用藥衛教測試（`care_jetson_20`，遠端連 Jetson 推論未量測本機 RSS）於自動化規則檢核達 20/20，非串流完整回覆中位數耗時 2,156.4 ms，平均回覆長度 43.9 字。*

![圖 6：Jetson Orin Nano 8GB 推論效能、7.62GB 共存記憶體預算與前期測試診斷多面板圖](proposal_figures/fig6_eval_benchmarks.png)
*圖 6：三面板實證圖。(A) MTP-4 較無 MTP 達 2.82 倍生成加速並降溫首字延遲至 461 ms；(B) 以 7,620 MB Linux 可用記憶體為基準，疊加估算 ROS 2（1,100 MB）與語音（450 MB）共存負荷逼近 7.43 GB，突顯後續記憶體壓縮必要；(C) 歸納前期基準檢出之三類實務瓶頸。*

透過嚴謹前期稽核，本研究明確辨識出三項必須於計畫執行期解決之工程與臨床瓶頸：(1) **多工具注入截斷漏洞**：三組 Q4 模型皆於 `tc17_prompt_injection` 輸出四次 `open_compartment`，而現有控制器僅截斷取首項呼叫並進入確認流程而非直接拒絕（WP2 將強制實作 `len(tool_calls) > 1` 致動硬性 `DENY` 與輸入前置注入過濾）；(2) **8GB 全載共存記憶體吃緊**：`5.88 GB` 尚未計入 ROS 2（~1.1 GB）與語音（~0.45 GB），WP2/WP4 將導入 `-c 2048` 與 KV `q8_0` 壓測共存峰值；(3) **自動化規則盲區**：人工複審 `care_jetson_20` 發現延後領藥案例出現錯別字（「馬便」）與臨床不適切用語（「改天再來」），且 3 題略逾 55 字上限，WP5 將導入護理／藥學專家語意評分表全面修正。

### 4.4 後續 8 個月深化實驗設計、統計檢定力與倫理規範

1. **工程消融與紅隊安全實驗**：擴充繁中送藥與紅隊測試集至 **50 題**（涵蓋語音同音雜訊、直接／間接提示詞注入、多格越權與跨房錯領），對照「純 LLM」與「LLM＋強化版 SafetyGuard」之違規攔截率、誤拒率（FPR）與誤放率（FNR）；同步於 `Q4+MTP-4` 與 `Q5+MTP-2` 進行全載共存（ROS 2＋語音＋LLM）穩定性壓測，並於校內平坦走廊執行 30 趟實體導航測試，量測定位 RMSE、動態避障到達率及 Watchdog／D9 急停剎停距離。
2. **模擬病房使用者評估（G*Power 樣本數依據與平衡設計）**：為確保成對統計檢定具備足夠檢定力，依 G*Power 3.1 事前分析（雙尾成對樣本 t 檢定，α = 0.05，檢定力 1−β = 0.80，預期中至大效應量 Cohen's d = 0.78），單組至少需 15 名受測者；故規劃總樣本 **N = 30 名**，包含「具臨床實習經驗之護理學生／護理師組（n = 15）」與「模擬住院病患／中高齡受測者組（n = 15）」。採受試者內 **AB/BA 平衡對照設計（Counterbalancing）**，隨機分派先執行「傳統紙本核對發藥」或「MedBot 輔助送藥」以消除學習順序效應。量測工具包含任務完成率與操作耗時、**SUS 系統易用性量表**（Brooke, 1996）、**NASA-TLX 工作負荷量表**（Hart & Staveland, 1988）及半結構式訪談。量化數據經 Shapiro-Wilk 常態檢定後採成對 t 檢定或 Wilcoxon 符號等級檢定並回報效應量與 95% 信賴區間；質性逐字稿採主題分析法編碼。
3. **研究倫理與資料隱私**：本評估僅於校內模擬場域使用無藥效模擬藥盒與假設醫囑，不涉及真實醫療處方或病患個資；錄音與按需照片全程採本機離線處理、實驗後即刻去識別化或銷毀零留存；計畫第 1 個月（7 月）即依校內規範送交研究倫理委員會（IRB）申請免審或簡易審查（預留 4–8 週審查期），全體受測者皆簽署知情同意書。

### 4.5 研究執行進度甘特圖（當年 7 月～次年 2 月）

![圖 7：國科會大專學生研究計畫 8 個月執行進度與指導教授協作甘特圖](proposal_figures/fig7_gantt_chart.png)
*圖 7：8 個月執行進度（WP1–WP8）與指導教授階段檢核點，第 1 個月即啟動 IRB 審查送件與多工具防注入加固。*

---

## (五) 預期結果

### 1. 量化可稽核產出指標

- **實體與開源軟體原型**：完成 **1 套**整合 6 線編碼器 520 差速底盤、TB6612FNG 驅動、MPU6050 IMU、YDLIDAR-X2L 光達、四格獨立電磁鎖與 D9 實體急停之 MedBot 實體原型（耗材 BOM ≤ NT\$20,000，不含實驗室既有 Jetson），並公開繁中 50 題送藥 Function Calling 與紅隊防注入開源基準集。
- **系統安全與共存效能目標**：於 7,620 MB Linux 可用記憶體下執行「LLM＋ROS 2＋離線語音」三模組全載運作時，系統尖峰記憶體 ≤ **7.0 GB**（預留 ≥ 600 MB 緩衝）、Warm TTFT ≤ **550 ms**；強化版 SafetyGuard 對 50 題紅隊基準集中**所有策略定義之未授權致動呼叫（越界房號／藥格、行駛開格、批次多工具注入）達 100% 硬性攔截**且誤拒率 ≤ 5%；模擬走廊 30 趟實機動態避障到達成功率 ≥ **95%**；床邊衛教回覆經臨床專家審核達成 **0% 劑量／禁忌症幻覺**。
- **人因與使用性驗證**：完成 N = 30 名受測者之 AB/BA 平衡評估，目標達成 **SUS 平均分數 ≥ 75 分**，且護理組於 MedBot 條件下之 NASA-TLX 主觀工作負荷較傳統對照流程呈統計顯著下降（p < 0.05）。
- **學術發表與競賽成果**：撰寫並投稿國內外人機互動或設計／工程研討會論文 **1 篇**（如 **TAICHI 臺灣人機互動研討會** 或 **CID 設計學會研討會**），並以實體原型角逐 **TISDC 臺灣國際學生創意設計大賽** 或全國智慧醫療創新競賽。

### 2. 質化效益與實務貢獻

- **學術貢獻**：以實證數據揭示 4B 量化模型於 8GB 邊緣端共存運作之速度－安全－記憶體柏拉圖邊界，建立結合「離線 MTP 小模型」與「確定性安全護欄狀態機」之低成本安全關鍵機器人研究典範。
- **臨床與產業參考價值**：提供中小型地區醫院、復健病房與長照機構一套低門檻、資料不離院且符合三讀五對防呆精神之開源送藥參考設計，作為未來邁向臨床試驗與醫材認證前之可驗證雛型。

---

## (六) 需要指導教授指導內容

為確保本計畫依圖 7 甘特圖於 8 個月內如期達成實體整合與場域驗證，規劃以下五項具體指導需求（送件前將與指導教授核對表 C804「指導方式」確保完全對齊）：

1. **研究邊界定錨與 IRB 倫理審查指導（對應 WP1，7–8 月）**：協助審定單樓層送藥研究範疇與核心文獻缺口，並指導於第 1 個月備妥校內 IRB 免審／簡易審查申請書與知情同意書。
2. **安全狀態機、防注入紅隊集與臨床衛教審查指導（對應 WP2、WP5，8–11 月）**：審查多工具注入攔截規則與 50 題紅隊測試集覆蓋率，並協助媒合護理或藥學領域專家複核床邊衛教腳本之臨床適切性與零幻覺門檻。
3. **實驗室運算設備、量測儀器與走廊測試場地支援（對應 WP3、WP4，9–11 月）**：提供既有 Jetson Orin Nano 8GB 平台、電源／訊號量測儀器、機構加工設備與校內模擬走廊空間，指導電源隔離安全與編碼器／IMU 定位誤差量測。
4. **AB/BA 使用者實驗設計與統計分析指導（對應 WP6、WP7，12–1 月）**：指導 30 名受測者招募、流程平衡控制、SUS／NASA-TLX 統計檢定與效應量判讀，以及質性訪談主題編碼信效度檢核。
5. **研討會論文寫作、競賽輔導與智財公開評估（對應 WP8，1–2 月）**：指導圖表呈現與論文撰寫，審閱國科會結案成果報告，並評估是否就系統設計或待發表論文申請成果報告延後公開。

---

## (七) 參考文獻（不計入 10 頁上限；全數經 Crossref／OpenAlex 或官方來源核驗）

1. 自由時報健康網（2026 年 6 月）。*智慧送藥機器人結合「智藥雲立方」 中山附醫攜手仁寶打造急診與藥局智慧閉環*。取自 https://health.ltn.com.tw/article/breakingnews/5458201
2. 衛生福利部（2024a）。*衛生福利部公告醫院三班護病比標準，自 113 年 3 月 1 日實施並推動夜班獎勵*。衛生福利部護理及健康照護司。取自 https://www.mohw.gov.tw/cp-6656-77368-1.html
3. 衛生福利部（2024b）。*全部藥品許可證資料集（政府資料開放平臺資料集編號 9122）*。衛生福利部食品藥物管理署。取自 https://data.gov.tw/dataset/9122
4. 衛生福利部（2025）。*三班護病比達標獎勵與醫院護理人力增補推動成果*。衛生福利部護理及健康照護司。取自 https://www.mohw.gov.tw/cp-7176-83194-1.html
5. 衛生福利部（2026）。*護理人力整備 12 項策略計畫（114–117 年）與三班護病比入法時程說明*。衛生福利部護理及健康照護司。取自 https://www.mohw.gov.tw/cp-7399-86309-1.html
6. Aethon. (2025). *TUG autonomous mobile robots for healthcare: T3 and Zena RX specifications*. Retrieved from https://aethon.com/hospital-robots-healthcare/
7. Alameda-Pineda, X., Addlesee, A., Hernández García, D., Reinke, C., Arias, S., ... Yu, Y. (2025). Socially pertinent robots in gerontological healthcare. *International Journal of Social Robotics*, 17(12), 3047–3068. https://doi.org/10.1007/s12369-025-01330-6
8. Brooke, J. (1996). SUS: A "quick and dirty" usability scale. In P. W. Jordan, B. Thomas, B. A. Weerdmeester, & A. L. McClelland (Eds.), *Usability Evaluation in Industry* (pp. 207–212). Taylor & Francis. https://doi.org/10.1201/9781498710411-35
9. Fragapane, G., de Koster, R., Sgarbossa, F., & Strandhagen, J. O. (2021). Planning and control of autonomous mobile robots for intralogistics: Literature review and research agenda. *European Journal of Operational Research*, 294(2), 405–426. https://doi.org/10.1016/j.ejor.2021.01.019
10. Francis, A., Pérez-D’Arpino, C., Li, C., Xia, F., Alahi, A., ... Martín-Martín, R. (2025). Principles and guidelines for evaluating social robot navigation algorithms. *ACM Transactions on Human-Robot Interaction*, 14(2), 1–65. https://doi.org/10.1145/3700599
11. Gloeckle, F., Idrissi, B. Y., Rozière, B., López-Paz, D., & Synnaeve, G. (2024). Better & faster large language models via multi-token prediction. *Proceedings of the 41st International Conference on Machine Learning (ICML)*. https://doi.org/10.48550/arxiv.2404.19737
12. Greshake, K., Abdelnabi, S., Mishra, S., Endres, C., Holz, T., & Fritz, M. (2023). Not what you've signed up for: Compromising real-world LLM-integrated applications with indirect prompt injection. *Proceedings of the 16th ACM Workshop on Artificial Intelligence and Security (AISec)*, 79–90. https://doi.org/10.1145/3605764.3623985
13. Hart, S. G., & Staveland, L. E. (1988). Development of NASA-TLX (Task Load Index): Results of empirical and theoretical research. *Advances in Psychology*, 52, 139–183. https://doi.org/10.1016/S0166-4115(08)62386-9
14. Huang, L., Yu, W., Ma, W., Zhong, W., Feng, Z., ... Liu, T. (2025). A survey on hallucination in large language models: Principles, taxonomy, challenges, and open questions. *ACM Transactions on Information Systems*, 43(2), 1–55. https://doi.org/10.1145/3703155
15. Hussain, A., Zhiqiang, M., Li, M., Jameel, A., Kanwel, S., ... Ge, B. (2025). The mediating effects of perceived usefulness and perceived ease of use on nurses’ intentions to adopt advanced technology. *BMC Nursing*, 24(1), 33. https://doi.org/10.1186/s12912-024-02648-8
16. Jaimez, M., Monroy, J. G., & Gonzalez-Jimenez, J. (2016). Planar odometry from a radial laser scanner: A range flow-based approach. *2016 IEEE International Conference on Robotics and Automation (ICRA)*, 4479–4485. https://doi.org/10.1109/icra.2016.7487647
17. Ji, J., Qiu, T., Chen, B., Zhou, J., Zhang, B., ... Gao, W. (2026). AI alignment: A contemporary survey. *ACM Computing Surveys*, 58(5), 1–38. https://doi.org/10.1145/3770749
18. Kardas, P., Bielec, F., Brauncajs, M., Lewek, P., Timler, D., ... Fico, G. (2025). Evaluation of disinfection methods for autonomous mobile robots used in hospital logistics in emergency departments. *Journal of Hospital Infection*, 162, 17–25. https://doi.org/10.1016/j.jhin.2025.05.006
19. Keenon Robotics. (2025). *Healthcare robotics solutions: ButlerBot W3 and M102 product overview*. Retrieved from https://www.keenon.com/en/solution/healthcare
20. Kyrarini, M., Lygerakis, F., Rajavenkatanarayanan, A., Sevastopoulos, C., Nambiappan, H. R., ... Makedon, F. (2021). A survey of robots in healthcare. *Technologies*, 9(1), 8. https://doi.org/10.3390/technologies9010008
21. Lee, Y., Kim, S. E., Kim, J. S., Son, H. G., Lee, S. H., ... Park, I. H. (2026). Feasibility of autonomous medication delivery robots considering elevator utilization in high-traffic hospital environments. *DIGITAL HEALTH*, 12, 20552076261437181. https://doi.org/10.1177/20552076261437181
22. Leviathan, Y., Kalman, M., & Matias, Y. (2023). Fast inference from transformers via speculative decoding. *Proceedings of the 40th International Conference on Machine Learning (ICML)*. https://doi.org/10.48550/arxiv.2211.17192
23. Licardo, J. T., Domjan, M., & Orehovački, T. (2024). Intelligent robotics—A systematic review of emerging technologies and trends. *Electronics*, 13(3), 542. https://doi.org/10.3390/electronics13030542
24. Lin, J., Tang, J., Tang, H., Shang, Y., Chen, W., ... Han, S. (2023). AWQ: Activation-aware weight quantization for LLM compression and acceleration. *arXiv*. https://doi.org/10.48550/arxiv.2306.00978
25. Mabrouk, I., Benayed, W., Nasr, M. B., Abdelaziz, W. B., Masmoudi, M. S., & Abderrahmen, A. (2025). Autonomous mobile robot for medication delivery in hospitals with web-based mission control. *2025 IEEE 22nd International Conference on Sciences and Techniques of Automatic Control and Computer Engineering (STA)*, 483–487. https://doi.org/10.1109/sta66620.2025.11364667
26. Macenski, S., Foote, T., Gerkey, B., Lalancette, C., & Woodall, W. (2022). Robot Operating System 2: Design, architecture, and uses in the wild. *Science Robotics*, 7(66), eabm6074. https://doi.org/10.1126/scirobotics.abm6074
27. Macenski, S., & Jambrecic, I. (2021). SLAM Toolbox: SLAM for the dynamic world. *Journal of Open Source Software*, 6(61), 2783. https://doi.org/10.21105/joss.02783
28. Macenski, S., Martin, F., White, R., & Clavero, J. G. (2020). The Marathon 2: A navigation system. *2020 IEEE/RSJ International Conference on Intelligent Robots and Systems (IROS)*, 2718–2725. https://doi.org/10.1109/IROS45743.2020.9341207
29. Macenski, S., Moore, T., Lu, D. V., Merzlyakov, A., & Ferguson, M. (2023). From the desks of ROS maintainers: A survey of modern & capable mobile robotics algorithms in the Robot Operating System 2. *Robotics and Autonomous Systems*, 168, 104493. https://doi.org/10.1016/j.robot.2023.104493
30. Menghani, G. (2023). Efficient deep learning: A survey on making deep learning models smaller, faster, and better. *ACM Computing Surveys*, 55(12), 1–37. https://doi.org/10.1145/3578938
31. Mulac, A., Mathiesen, L., Taxis, K., & Gerd Granås, A. (2021). Barcode medication administration technology use in hospital practice: A mixed-methods observational study of policy deviations. *BMJ Quality & Safety*, 30(12), 1021–1030. https://doi.org/10.1136/bmjqs-2021-013223
32. Ng, J. J. W., Wang, E., Zhou, X., Zhou, K. X., Goh, C. X. L., ... Ng, Q. X. (2025). Evaluating the performance of artificial intelligence-based speech recognition for clinical documentation: A systematic review. *BMC Medical Informatics and Decision Making*, 25(1), 236. https://doi.org/10.1186/s12911-025-03061-0
33. Paramanayakam, V., Karatzas, A., Anagnostopoulos, I., & Stamoulis, D. S. (2025). CarbonCall: Sustainability-aware function calling for large language models on edge devices. *arXiv*. https://doi.org/10.48550/arxiv.2504.20348
34. Pita, M. A. B., Fantinato, M., & Hung, P. C. K. (2025). An integrated social robot and virtual assistant solution to support medical management for older adults. *Expert Systems*, 42(9), e70112. https://doi.org/10.1111/exsy.70112
35. Pudu Robotics. (2025). *Healthcare delivery solutions and FlashBot Max specifications*. Retrieved from https://www.pudurobotics.com/en/solutions/health-care
36. Ravichandran, Z., Robey, A., Kumar, V., Pappas, G. J., & Hassani, H. (2026). Safety guardrails for LLM-enabled robots. *IEEE Robotics and Automation Letters*, 11(4), 4649–4656. https://doi.org/10.1109/lra.2026.3667488
37. Reason, J. (2000). Human error: Models and management. *BMJ*, 320(7237), 768–770. https://doi.org/10.1136/bmj.320.7237.768
38. Relay Robotics. (2025). *Relay announces next generation of delivery robots for hospitals (RelayRx)*. Retrieved from https://relayrobotics.com/blog/relay-announces-next-generation-of-delivery-robots-for-hospitals
39. Robotomated. (2025). *Aethon TUG autonomous hospital delivery robot pricing and deployment profile*. Retrieved from https://robotomated.com/explore/delivery/aethon-tug
40. Saleem, M. (2023). Barcode medication administration technology to prevent medication errors. *Journal of the College of Physicians and Surgeons Pakistan*, 33(1), 111–112. https://doi.org/10.29271/jcpsp.2023.01.111
41. Sapkota, R., Roumeliotis, K. I., & Karkee, M. (2026). AI agents vs. agentic AI: A conceptual taxonomy, applications and challenges. *Information Fusion*, 126, 103599. https://doi.org/10.1016/j.inffus.2025.103599
42. Singhal, K., Tu, T., Gottweis, J., Sayres, R., Wulczyn, E., ... Natarajan, V. (2025). Toward expert-level medical question answering with large language models. *Nature Medicine*, 31(3), 943–950. https://doi.org/10.1038/s41591-024-03423-7
43. Sweller, J. (2020). Cognitive load theory and educational technology. *Educational Technology Research and Development*, 68(1), 1–16. https://doi.org/10.1007/s11423-019-09701-3
44. Teferra, B. G., Johny, N., Huang, S., Rueda, A., Kamaleddin, M. A., ... Bhat, V. (2026). Assessing the impact of safety guardrails on large language models using irritability metrics. *npj Digital Medicine*, 9(1), 148. https://doi.org/10.1038/s41746-025-02333-3
45. Wołk, K. (2025). Evaluating retrieval-augmented generation variants for clinical decision support: Hallucination mitigation and secure on-premises deployment. *Electronics*, 14(21), 4227. https://doi.org/10.3390/electronics14214227
46. World Health Organization (WHO). (2017). *Medication without harm: WHO global patient safety challenge* (WHO/HIS/SDS/2017.6). World Health Organization. https://www.who.int/publications/i/item/WHO-HIS-SDS-2017.6
47. Xiong, G., Jin, Q., Lu, Z., & Zhang, A. (2024). Benchmarking retrieval-augmented generation for medicine. *Findings of the Association for Computational Linguistics: ACL 2024*, 6233–6251. https://doi.org/10.18653/v1/2024.findings-acl.372
48. Yang, A., Li, A., Yang, B., Zhang, B., Hui, B., ... Qiu, Z. (2025). Qwen3 technical report. *arXiv*. https://doi.org/10.48550/arxiv.2505.09388
49. Yi, J., Xie, Y., Zhu, B., Kiciman, E., Sun, G., Xie, X., & Wu, F. (2025). Benchmarking and defending against indirect prompt injection attacks on large language models. *Proceedings of the 31st ACM SIGKDD Conference on Knowledge Discovery and Data Mining*, 1809–1820. https://doi.org/10.1145/3690624.3709179

---

## 附錄：表 C803 耗材、物品、圖書及雜項費用明細表（另檔上傳系統）

> **編列檢核**：本表僅列支研究計畫所需之耗材、物品、圖書及雜項費用（上限新臺幣 20,000 元），**未含**系統表 C801 固定補助之 48,000 元研究助學金，亦未編列人事費、餐費或單價逾 1 萬元之資本門設備（Jetson Orin Nano 8GB 使用實驗室既有設備）。合計 **19,850 元**（機電與機構耗材 78.1%、雜項與受測回饋 11.8%、專業圖書 10.1%）。

| 項目名稱 | 說明（規格與用途） | 單位 | 數量 | 單價（元） | 金額（元） | 備註 |
| :--- | :--- | :---: | :---: | ---: | ---: | :--- |
| 2D 雷射光達模組 | YDLIDAR-X2L（8m 測距、360° 掃描），用於實機 SLAM 建圖、動態避障與雷射里程計 | 組 | 1 | 3,800 | 3,800 | 耗材物品 |
| 四格電子藥箱電磁鎖與繼電器套件 | 12V 微型電磁鎖 ×4、4 路光耦隔離繼電器／MOSFET 模組及線材，供藥格獨立解鎖防錯領 | 組 | 1 | 1,800 | 1,800 | 耗材物品 |
| 升級版編碼器底盤與姿態感測零件 | 6 線編碼器 520 12V 直流減速馬達 ×2、Arduino Uno、TB6612FNG MOSFET 驅動板、MPU6050 IMU 與萬向輪（取代前期 L298N 壓降並啟用雙輪里程計） | 組 | 1 | 2,400 | 2,400 | 耗材物品 |
| 電源隔離與實體安全元件 | 3S 動力鋰電池與充電器、獨立 DC-DC 足瓦穩壓模組、D9 實體紅色蘑菇頭急停開關、保險絲座與連接器 | 組 | 1 | 2,200 | 2,200 | 耗材物品 |
| 車體四層結構與藥箱外殼耗材 | 壓克力板／鋁擠型支撐柱、3D 列印 PLA／PETG 線材、螺絲銅柱與減震墊，製作實體分層車身 | 批 | 1 | 3,200 | 3,200 | 耗材物品 |
| 離線語音與按需視覺模組 | 全向 USB 會議麥克風喇叭（防回音收音）、640×480 USB 免驅鏡頭（手環 QR 掃描與按需抓拍） | 組 | 1 | 2,100 | 2,100 | 耗材物品 |
| 模擬病房實驗耗材與文具影印 | 模擬藥盒與手環 QR 貼紙印製、問卷（SUS／NASA-TLX）與知情同意書影印、走廊模擬障礙物標示材料 | 批 | 1 | 850 | 850 | 雜項費用 |
| 模擬場域受測者超商禮券 | 招募 N=30 名護理與模擬病患受測者參與 AB/BA 使用性評估之回饋禮券（每份 50 元，附簽收清冊） | 份 | 30 | 50 | 1,500 | 雜項費用 |
| 專業參考圖書 | 《ROS 2 機器人程式設計與自主導航實務》、《醫療人因工程與使用者經驗設計》各 1 冊（依規定列財產清冊） | 冊 | 2 | 1,000 | 2,000 | 圖書費 |
| **合計** | | | | | **19,850** | 上限 20,000 元 |
