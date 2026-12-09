# 智慧送藥車 Gazebo + ROS 2 Jazzy 模擬套件

本模擬套件在 macOS（Homebrew `ros2-jazzy` + Gazebo Harmonic `gz-sim8`）上提供完整送藥車軟體在環（SIL）環境，座標與 [`configs/hospital_map.json`](../configs/hospital_map.json) 及 [`medbot_ai/ros2_bridge.py`](../medbot_ai/ros2_bridge.py) 100% 對齊。

## 包含項目

| 檔案 | 功能 |
| :--- | :--- |
| [`urdf/medbot_sim.urdf.xacro`](urdf/medbot_sim.urdf.xacro) | MedBot 差速底盤（2x 520 後驅動輪 + 前萬向輪 + 四格藥箱）＋ YDLIDAR-X2L (360°, 6Hz, 8m) ＋ MPU6050 IMU (50Hz) |
| [`worlds/hospital_ward.sdf`](worlds/hospital_ward.sdf) | 醫院走廊與病房 3D 場景（中央藥局、充電座、三樓護理站、301/302/303/305/501 病房 + 未登錄於靜態地圖的走廊推車供避障展示） |
| [`maps/hospital_ward.yaml`](maps/hospital_ward.yaml) | 與 3D 醫院場景毫米級對齊的 2D 佔據柵格地圖 |
| [`config/ros_gz_bridge.yaml`](config/ros_gz_bridge.yaml) | `/clock`, `/cmd_vel`, `/odom`, `/tf`, `/joint_states`, `/scan`, `/imu` 雙向橋接 |
| [`config/slam_toolbox_params.yaml`](config/slam_toolbox_params.yaml) | SLAM Toolbox 即時建圖參數（依 YDLIDAR-X2L 調校） |
| [`config/nav2_params.yaml`](config/nav2_params.yaml) | Nav2 自主導航與動態避障參數（AMCL + DWB + Collision Monitor） |
| [`config/medbot_sim.rviz`](config/medbot_sim.rviz) | RViz2 預先設定畫面（點雲、地圖、Costmap、規劃路徑） |

---

## 一鍵啟動整套系統（最推薦）

直接在 Finder 打開專案資料夾，**雙擊 [`啟動智慧送藥車模擬.command`](../啟動智慧送藥車模擬.command)**（或在終端執行 `bash sim/scripts/start_all.sh`），系統會自動依序完成：
1. 啟動醫院 3D 場景、送藥車模型與 YDLIDAR-X2L / IMU 橋接
2. 開啟 Gazebo 3D 模擬視窗
3. 啟動 Nav2 自主導航與即時避障
4. 啟動護理站派車網頁控制台並自動開啟瀏覽器（`http://127.0.0.1:8090`）

> 想要同時開 RViz2 可執行：`bash sim/scripts/start_all.sh --with-rviz`  
> 要關閉全部程序，在啟動視窗按 `Ctrl+C` 或雙擊 [`停止智慧送藥車模擬.command`](../停止智慧送藥車模擬.command)。

---

## 分終端手動操作步驟（開發／除錯用）

> 若先前有開過範例的 `shapes.sdf`，請先在原終端按 `Ctrl+C` 關閉，以免 Gazebo 場景重疊。

### 階段 A：啟動醫院場景與送藥車

- **終端 1（Gazebo Server + MedBot + ROS 2 橋接）**：
  ```bash
  bash sim/scripts/start_sim.sh
  ```
- **終端 2（開啟 Gazebo 3D 畫面）**：
  ```bash
  bash sim/scripts/start_gz_gui.sh
  ```
- **終端 3（開啟 RViz2 檢視光達點雲與地圖）**：
  ```bash
  bash sim/scripts/start_rviz.sh
  ```

---

### 階段 B：SLAM Toolbox 自動建圖（擇一：建圖時不要開 Nav2）

- **終端 4（啟動 SLAM Toolbox）**：
  ```bash
  bash sim/scripts/start_slam.sh
  ```
- **終端 5（鍵盤遙控開車繞醫院走廊與病房）**：
  ```bash
  bash sim/scripts/start_teleop.sh
  ```
- 建圖完成後存檔（會存成 `sim/maps/my_hospital_map.pgm` 與 `.yaml`）：
  ```bash
  bash sim/scripts/save_map.sh my_hospital_map
  ```

---

### 階段 C：Nav2 自主導航與即時避障（關閉 SLAM 後執行）

- **終端 4（啟動 Nav2，預設載入 `sim/maps/hospital_ward.yaml`）**：
  ```bash
  bash sim/scripts/start_nav2.sh
  ```
  > 若要使用自己剛才 SLAM 建的地圖：`bash sim/scripts/start_nav2.sh map:=$PWD/sim/maps/my_hospital_map.yaml`

- **終端 5（用病房名稱派發送藥任務）**：
  ```bash
  source /opt/homebrew/opt/ros2-jazzy/setup.zsh
  # 查看所有病房座標
  python3 sim/scripts/send_ward_goal.py --list
  # 前往三樓護理站
  python3 sim/scripts/send_ward_goal.py 三樓護理站
  # 前往 302 病房（途中會自動繞開未登錄於地圖的橘色走廊推車！）
  python3 sim/scripts/send_ward_goal.py 302
  # 返回中央藥局
  python3 sim/scripts/send_ward_goal.py 藥局
  ```

- **或直接串接本專案的 AI 語音／文字控制台**：
  ```bash
  source /opt/homebrew/opt/ros2-jazzy/setup.zsh
  python3 -m medbot_ai.cli --mock --ros2 --sim-time
  ```
