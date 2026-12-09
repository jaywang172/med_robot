# 智慧送藥車硬體接線與避坑指南（520 馬達 + Arduino Uno + L298N + YDLIDAR-X2L）

## 1. 硬體架構總覽

- **主控運算**：Jetson Orin Nano Super 8GB
- **底盤下位機**：Arduino Uno（USB 連接 Jetson `/dev/medbot_uno`，115200 baud）
- **馬達驅動**：L298N 雙 H 橋模組
- **驅動馬達**：2× 520 偏軸微型直流減速馬達（12V，後兩輪差速）＋ 前方自由輪（萬向輪）
- **2D 光達**：YDLIDAR-X2L（8m 測距、4000 次/秒，USB 連接 Jetson `/dev/ydlidar`，115200 baud）

---

## 2. Arduino Uno ↔ L298N ↔ 520 馬達接線表

> 腳位與 [`firmware/medbot_uno_l298n/medbot_uno_l298n.ino`](../firmware/medbot_uno_l298n/medbot_uno_l298n.ino) 完全一致。

| 功能 | Arduino Uno 腳位 | 連接目標 | 說明 |
| :--- | :---: | :--- | :--- |
| 左輪速度 PWM | `D6` (PWM) | L298N `ENA` | 務必拔掉 L298N 的 ENA 跳帽 |
| 左輪方向 A | `D7` | L298N `IN1` | 若轉向相反可調換馬達線或改韌體 `INVERT_LEFT_MOTOR` |
| 左輪方向 B | `D8` | L298N `IN2` | |
| 右輪速度 PWM | `D11` (PWM) | L298N `ENB` | 務必拔掉 L298N 的 ENB 跳帽 |
| 右輪方向 A | `D12` | L298N `IN3` | |
| 右輪方向 B | `D13` | L298N `IN4` | |
| 左輪編碼器 A 相（選配） | `D2` (`INT0`) | 左 520 馬達 Enc A | 若為 2 線無編碼器馬達則免接 |
| 左輪編碼器 B 相（選配） | `D4` | 左 520 馬達 Enc B | |
| 右輪編碼器 A 相（選配） | `D3` (`INT1`) | 右 520 馬達 Enc A | |
| 右輪編碼器 B 相（選配） | `D5` | 右 520 馬達 Enc B | |
| 藥格 1～4 開鎖（選配） | `A0`～`A3` | 繼電器／MOSFET IN | 韌體輸出 500ms 高電位脈衝 |
| 實體紅色急停按鈕（建議） | `D9` | 急停常開開關 → `GND` | 內部上拉；按下接地立刻硬體剎車並鎖定，需放開後送 `RESET_ESTOP` |
| MPU6050 IMU（強烈建議） | `A4` (SDA) / `A5` (SCL) | MPU6050 `SDA` / `SCL` + `5V` / `GND` | 無編碼器時補轉彎角速度，改 `#define HAS_MPU6050 1` 啟用 |
| 共地 | `GND` | L298N `GND` | **強制必接**，否則 PWM 訊號會亂飄 |

---

## 3. 必看的 5 個實務硬體坑點

1. **一定要共地（Common GND），但電源要分流**：
   - 12V 電池接 L298N `12V` 與 `GND`；**L298N `GND` 一定要拉一條線回 Arduino Uno `GND`**。
   - **千萬不要用 Jetson 的 USB 以外或同顆小電流升壓模組硬推馬達**；馬達啟動瞬間電流（堵轉可達 2–3A）容易讓 Jetson 掉壓重開機。建議 3S 鋰電池（11.1–12.6V）一路直接進 L298N，另一路經獨立 DC-DC 穩壓（19V 或 12V 足瓦）供電給 Jetson。
2. **L298N 的 2V 壓降與發熱**：
   - L298N 是舊式 BJT 橋式驅動，會有約 1.8–2.5V 壓降（12V 電池實際到 520 馬達約 9.5–10V），而且低 PWM（< 45）馬達可能只會嗡嗡響不會轉。
   - 韌體已內建 `MIN_EFFECTIVE_PWM = 45` 補償靜摩擦；若載藥變重推不動，可微調到 55–70。
   - 未來若覺得 L298N 太燙或電池掉電太快，可以直接無痛升級成 MOSFET 驅動（例如 **TB6612FNG** 或 **BTS7960**），程式不用大改。
3. **確認你的 520 馬達「有沒有帶編碼器」**：
   - **6 線版（有編碼器）**：把 `HAS_ENCODERS` 設為 `1`，直接用 D2/D4、D3/D5 讀雙輪編碼器輸出 `/odom`，Nav2 定位最準！
   - **2 線版（無編碼器）**：把 `HAS_ENCODERS` 設為 `0`，改由 **YDLIDAR-X2L** 搭配 ROS 2 的 `rf2o_laser_odometry`（雷射掃描匹配里程計）產生 `/odom`，再加一顆 MPU6050 IMU 效果會更穩。
4. **YDLIDAR-X2L 擺放高度與視野**：
   - X2L 最小測距約 12 cm，建議架設在**車體最上方無遮擋處**（至少高於藥箱頂面，避免立柱擋到掃描線）。
   - 若無法避免四根支撐柱，可用 `ignore_array` 濾掉遮擋角度。
5. **USB 埠固定別名**：
   - Arduino Uno 與 YDLIDAR-X2L 都是 USB 轉序列埠，重開機後 `/dev/ttyUSB0` 與 `/dev/ttyUSB1` 容易對調。請務必套用 [`hardware/99-medbot-usb.rules`](../hardware/99-medbot-usb.rules)。

---

## 4. 上車測試順序（建議照步驟來，最安全）

1. **燒錄韌體**：用 Arduino IDE 打開 `firmware/medbot_uno_l298n/medbot_uno_l298n.ino` 燒錄至 Uno。
2. **懸空測馬達**：把車輪架空，用序列埠監控視窗（115200 baud）輸入 `V 100 100`，確認兩輪都往前轉（若反轉改 `INVERT_LEFT_MOTOR` / `INVERT_RIGHT_MOTOR`），且 0.5 秒後會自動印出 `WARN WATCHDOG_STOP` 停機。
3. **測試 Python 驅動**：
   ```bash
   python3 -m medbot_ai.arduino_serial_driver --port /dev/medbot_uno --test-spin
   ```
4. **實測車體尺寸並更新**：量出輪胎半徑、輪距、光達高度，填入 [`hardware/medbot.urdf.xacro`](../hardware/medbot.urdf.xacro) 與 `DiffDriveParams`。
5. **啟動 YDLIDAR-X2L + SLAM 建圖**：套用 [`hardware/ydlidar_x2l_params.yaml`](../hardware/ydlidar_x2l_params.yaml) 後，在 RViz 確認 `/scan` 360° 雷射點雲方向正確（往前走時障礙物點雲往後退）。
