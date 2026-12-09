#!/usr/bin/env python3
"""產生與 configs/hospital_map.json 座標完全對齊的醫院走廊 Gazebo SDF 與 2D 地圖。

包含：
  - 建築結構：中央藥局、充電座、三樓護理站、301 / 302 / 303 / 305 / 501 病房與病床傢俱
  - 動態巡邏人員（2 位，未登錄靜態地圖，支援 ROS 2 即時移動與禮讓）：
      * walking_nurse_1   ：巡房護理師，於走廊 (4.8,-0.45) <-> (11.6,-0.45) 來回巡房
      * walking_visitor_1 ：家屬訪客，於走廊 (13.4,0.35) <-> (17.2,0.35) 來回行走
  - 靜態站立人員（3 位，未登錄靜態地圖，由 YDLIDAR 即時偵測避障）：
      * standing_doctor_1  ：三樓護理站旁白袍醫師 (2.40, 0.55)
      * standing_nurse_2   ：301/302 病房外護理師 (7.55, 1.15)
      * standing_patient_1 ：走廊南側病患 (12.60, -1.05)
  - 醫院臨時障礙物（4 件，未登錄靜態地圖，展示 Nav2 即時避障）：
      * unmapped_supply_cart    ：橘色醫療補給推車 (7.80, 0.65)
      * unmapped_wheelchair     ：走廊輪椅 (2.45, -1.05)
      * unmapped_iv_stand       ：移動點滴架 (10.75, 0.95)
      * unmapped_wet_floor_cone ：黃色清潔警示錐 (14.20, -0.90)

產出：
  - sim/worlds/hospital_ward.sdf  (Gazebo Harmonic / gz-sim8 3D 醫院場景)
  - sim/maps/hospital_ward.pgm    (Nav2 靜態基準佔據柵格地圖，僅含建築與固定傢俱)
  - sim/maps/hospital_ward.yaml   (Nav2 map_server 地圖描述檔)
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import List, Tuple

ROOT = Path(__file__).resolve().parents[2]
WORLD_OUT = ROOT / "sim" / "worlds" / "hospital_ward.sdf"
MAP_PGM_OUT = ROOT / "sim" / "maps" / "hospital_ward.pgm"
MAP_YAML_OUT = ROOT / "sim" / "maps" / "hospital_ward.yaml"


@dataclass
class BoxItem:
    name: str
    cx: float
    cy: float
    cz: float
    sx: float
    sy: float
    sz: float
    color: Tuple[float, float, float, float]
    in_static_map: bool = True
    static: bool = True


def build_layout() -> List[BoxItem]:
    """定義醫院走廊、藥局、護理站、病房（301/302/303/305/501）與固定傢俱。"""
    items: List[BoxItem] = []

    WALL_H = 2.4
    WALL_T = 0.16
    WALL_COLOR = (0.90, 0.92, 0.94, 1.0)
    ACCENT_WALL = (0.76, 0.86, 0.90, 1.0)
    DESK_COLOR = (0.20, 0.52, 0.62, 1.0)
    BED_COLOR = (0.85, 0.92, 0.98, 1.0)
    BED_FRAME = (0.35, 0.42, 0.50, 1.0)
    WOOD_COLOR = (0.72, 0.56, 0.38, 1.0)
    CHARGER_COLOR = (0.18, 0.72, 0.38, 1.0)
    PILLAR_COLOR = (0.78, 0.80, 0.83, 1.0)

    def add_wall_x(name: str, x1: float, x2: float, y: float, color=WALL_COLOR) -> None:
        length = abs(x2 - x1)
        if length < 0.05:
            return
        items.append(BoxItem(name, (x1 + x2) / 2.0, y, WALL_H / 2.0, length, WALL_T, WALL_H, color))

    def add_wall_y(name: str, x: float, y1: float, y2: float, color=WALL_COLOR) -> None:
        length = abs(y2 - y1)
        if length < 0.05:
            return
        items.append(BoxItem(name, x, (y1 + y2) / 2.0, WALL_H / 2.0, WALL_T, length, WALL_H, color))

    # --- 1. 主走廊與藥局外框（x: -2.4 .. 20.2, y: -1.6 .. 1.6） ---
    add_wall_y("wall_west_pharmacy", -2.4, -1.68, 1.68, ACCENT_WALL)
    add_wall_y("wall_east_corridor", 20.2, -1.68, 1.68, ACCENT_WALL)

    # 走廊北側牆（門洞：301 @ 6.0, 302 @ 9.2, 303 @ 12.4, 501 @ 18.0）
    add_wall_x("wall_north_seg0", -2.4, 5.3, 1.6)
    add_wall_x("wall_north_seg1", 6.7, 8.5, 1.6)
    add_wall_x("wall_north_seg2", 9.9, 11.7, 1.6)
    add_wall_x("wall_north_seg3", 13.1, 17.2, 1.6)
    add_wall_x("wall_north_seg4", 18.8, 20.2, 1.6)

    # 走廊南側牆（門洞：305 @ 15.6）
    add_wall_x("wall_south_seg0", -2.4, 14.9, -1.6)
    add_wall_x("wall_south_seg1", 16.3, 20.2, -1.6)

    # --- 2. 北側病房（301, 302, 303）y: 1.6 .. 5.2 ---
    add_wall_x("wall_wards_north_outer", 4.4, 14.0, 5.2)
    add_wall_y("wall_301_west", 4.4, 1.6, 5.28)
    add_wall_y("wall_301_302", 7.6, 1.6, 5.28)
    add_wall_y("wall_302_303", 10.8, 1.6, 5.28)
    add_wall_y("wall_303_east", 14.0, 1.6, 5.28)

    for room_id, cx in [("301", 6.0), ("302", 9.2), ("303", 12.4)]:
        items.append(BoxItem(f"bed_{room_id}", cx + 0.65, 4.15, 0.35, 1.15, 1.75, 0.70, BED_COLOR))
        items.append(BoxItem(f"nightstand_{room_id}", cx - 0.85, 4.45, 0.35, 0.55, 0.55, 0.70, WOOD_COLOR))

    # --- 3. 南側 305 病房（目標點 15.6, -2.4）---
    add_wall_x("wall_305_south", 14.0, 17.2, -5.2)
    add_wall_y("wall_305_west", 14.0, -5.28, -1.6)
    add_wall_y("wall_305_east", 17.2, -5.28, -1.6)
    items.append(BoxItem("bed_305", 16.25, -4.15, 0.35, 1.15, 1.75, 0.70, BED_COLOR))
    items.append(BoxItem("nightstand_305", 14.75, -4.45, 0.35, 0.55, 0.55, 0.70, WOOD_COLOR))

    # --- 4. 東北側 501 VIP 病房（目標點 18.0, 3.0）---
    add_wall_x("wall_501_north", 16.0, 20.0, 5.6)
    add_wall_y("wall_501_west", 16.0, 1.6, 5.68)
    add_wall_y("wall_501_east", 20.0, 1.6, 5.68)
    items.append(BoxItem("bed_501", 18.95, 4.45, 0.35, 1.25, 1.85, 0.70, BED_COLOR))
    items.append(BoxItem("cabinet_501", 16.85, 4.75, 0.45, 0.70, 0.60, 0.90, WOOD_COLOR))

    # --- 5. 藥局櫃檯、充電座、三樓護理站與走廊固定特徵 ---
    items.append(BoxItem("charging_dock_unit", -2.15, 0.50, 0.28, 0.26, 0.55, 0.56, CHARGER_COLOR))
    items.append(BoxItem("pharmacy_counter", -0.60, -1.20, 0.50, 2.20, 0.55, 1.00, DESK_COLOR))
    items.append(BoxItem("nurse_station_desk", 3.20, 1.15, 0.52, 2.10, 0.60, 1.04, DESK_COLOR))

    items.append(BoxItem("corridor_bench_1", 4.60, -1.25, 0.30, 1.40, 0.45, 0.60, WOOD_COLOR))
    items.append(BoxItem("corridor_pillar_1", 7.60, -1.28, 1.20, 0.36, 0.36, 2.40, PILLAR_COLOR))
    items.append(BoxItem("corridor_bench_2", 10.60, -1.25, 0.30, 1.40, 0.45, 0.60, WOOD_COLOR))
    items.append(BoxItem("corridor_cabinet_1", 14.70, 1.22, 0.55, 1.10, 0.48, 1.10, BED_FRAME))
    items.append(BoxItem("corridor_bench_3", 18.60, -1.25, 0.30, 1.30, 0.45, 0.60, WOOD_COLOR))

    return items


def render_human_model(
    name: str,
    x: float,
    y: float,
    yaw: float,
    shirt_rgb: Tuple[float, float, float],
    pants_rgb: Tuple[float, float, float],
    mobile: bool = False,
    has_cap: bool = False,
) -> str:
    """產生 3D 人形模型（含光達高度碰撞圓柱；mobile=True 時附掛 VelocityControl + PosePublisher）。"""
    sr, sg, sb = shirt_rgb
    pr, pg, pb = pants_rgb
    cap_xml = ""
    if has_cap:
        cap_xml = """
        <visual name="nurse_cap">
          <pose>0 0 1.66 0 0 0</pose>
          <geometry><box><size>0.12 0.16 0.05</size></box></geometry>
          <material><ambient>0.95 0.97 0.98 1</ambient><diffuse>0.98 0.99 1.0 1</diffuse></material>
        </visual>"""

    # 所有人形模型均採 static=true（零 DART 傾倒與數值發散風險，100% 穩定觸發光達碰撞），
    # 動態巡邏人員由 pedestrian_controller.py 透過 Gazebo set_pose 服務平滑移動！
    return f"""    <model name="{name}">
      <static>true</static>
      <pose>{x:.3f} {y:.3f} 0.000 0 0 {yaw:.3f}</pose>
      <link name="body">
        <!-- 供 YDLIDAR-X2L (z=0.25m) 與避障碰撞偵測用的身體圓柱 -->
        <collision name="person_collision">
          <pose>0 0 0.80 0 0 0</pose>
          <geometry>
            <cylinder><radius>0.21</radius><length>1.60</length></cylinder>
          </geometry>
        </collision>
        <!-- 左腿 / 右腿 -->
        <visual name="leg_left">
          <pose>0 0.085 0.39 0 0 0</pose>
          <geometry><cylinder><radius>0.068</radius><length>0.78</length></cylinder></geometry>
          <material><ambient>{pr*0.75:.2f} {pg*0.75:.2f} {pb*0.75:.2f} 1</ambient><diffuse>{pr:.2f} {pg:.2f} {pb:.2f} 1</diffuse></material>
        </visual>
        <visual name="leg_right">
          <pose>0 -0.085 0.39 0 0 0</pose>
          <geometry><cylinder><radius>0.068</radius><length>0.78</length></cylinder></geometry>
          <material><ambient>{pr*0.75:.2f} {pg*0.75:.2f} {pb*0.75:.2f} 1</ambient><diffuse>{pr:.2f} {pg:.2f} {pb:.2f} 1</diffuse></material>
        </visual>
        <!-- 軀幹（制服 / 白袍 / 病患服） -->
        <visual name="torso">
          <pose>0 0 1.07 0 0 0</pose>
          <geometry><box><size>0.24 0.36 0.58</size></box></geometry>
          <material><ambient>{sr*0.8:.2f} {sg*0.8:.2f} {sb*0.8:.2f} 1</ambient><diffuse>{sr:.2f} {sg:.2f} {sb:.2f} 1</diffuse></material>
        </visual>
        <!-- 雙臂 -->
        <visual name="arm_left">
          <pose>0.02 0.22 1.04 0 0.12 0</pose>
          <geometry><cylinder><radius>0.048</radius><length>0.48</length></cylinder></geometry>
          <material><ambient>{sr*0.75:.2f} {sg*0.75:.2f} {sb*0.75:.2f} 1</ambient><diffuse>{sr:.2f} {sg:.2f} {sb:.2f} 1</diffuse></material>
        </visual>
        <visual name="arm_right">
          <pose>0.02 -0.22 1.04 0 0.12 0</pose>
          <geometry><cylinder><radius>0.048</radius><length>0.48</length></cylinder></geometry>
          <material><ambient>{sr*0.75:.2f} {sg*0.75:.2f} {sb*0.75:.2f} 1</ambient><diffuse>{sr:.2f} {sg:.2f} {sb:.2f} 1</diffuse></material>
        </visual>
        <!-- 頭部與方向指示（面朝 +X） -->
        <visual name="head">
          <pose>0 0 1.50 0 0 0</pose>
          <geometry><sphere><radius>0.125</radius></sphere></geometry>
          <material><ambient>0.82 0.68 0.58 1</ambient><diffuse>0.92 0.78 0.68 1</diffuse></material>
        </visual>
        <visual name="hair">
          <pose>-0.02 0 1.54 0 0 0</pose>
          <geometry><sphere><radius>0.122</radius></sphere></geometry>
          <material><ambient>0.16 0.14 0.13 1</ambient><diffuse>0.22 0.19 0.17 1</diffuse></material>
        </visual>{cap_xml}
      </link>
    </model>"""


def render_hospital_obstacles() -> str:
    """產生未登錄於靜態地圖的醫院實體障礙物（醫療推車、輪椅、點滴架、清潔警示錐）。"""
    return """    <!-- 未登錄於靜態地圖的臨時障礙物 1：橘色醫療補給推車 (7.80, 0.65) -->
    <model name="unmapped_supply_cart">
      <static>true</static>
      <pose>7.800 0.650 0 0 0 0</pose>
      <link name="link">
        <collision name="collision">
          <pose>0 0 0.44 0 0 0</pose>
          <geometry><box><size>0.50 0.42 0.88</size></box></geometry>
        </collision>
        <visual name="lower_tray">
          <pose>0 0 0.22 0 0 0</pose>
          <geometry><box><size>0.48 0.40 0.24</size></box></geometry>
          <material><ambient>0.72 0.42 0.12 1</ambient><diffuse>0.92 0.55 0.15 1</diffuse></material>
        </visual>
        <visual name="upper_tray">
          <pose>0 0 0.72 0 0 0</pose>
          <geometry><box><size>0.50 0.42 0.16</size></box></geometry>
          <material><ambient>0.75 0.45 0.14 1</ambient><diffuse>0.95 0.58 0.18 1</diffuse></material>
        </visual>
        <visual name="post_1">
          <pose>0.21 0.17 0.45 0 0 0</pose>
          <geometry><cylinder><radius>0.018</radius><length>0.82</length></cylinder></geometry>
          <material><ambient>0.6 0.62 0.65 1</ambient><diffuse>0.78 0.80 0.82 1</diffuse></material>
        </visual>
        <visual name="post_2">
          <pose>-0.21 0.17 0.45 0 0 0</pose>
          <geometry><cylinder><radius>0.018</radius><length>0.82</length></cylinder></geometry>
          <material><ambient>0.6 0.62 0.65 1</ambient><diffuse>0.78 0.80 0.82 1</diffuse></material>
        </visual>
        <visual name="post_3">
          <pose>0.21 -0.17 0.45 0 0 0</pose>
          <geometry><cylinder><radius>0.018</radius><length>0.82</length></cylinder></geometry>
          <material><ambient>0.6 0.62 0.65 1</ambient><diffuse>0.78 0.80 0.82 1</diffuse></material>
        </visual>
        <visual name="post_4">
          <pose>-0.21 -0.17 0.45 0 0 0</pose>
          <geometry><cylinder><radius>0.018</radius><length>0.82</length></cylinder></geometry>
          <material><ambient>0.6 0.62 0.65 1</ambient><diffuse>0.78 0.80 0.82 1</diffuse></material>
        </visual>
      </link>
    </model>

    <!-- 未登錄障礙物 2：走廊輪椅 (2.45, -1.05) -->
    <model name="unmapped_wheelchair">
      <static>true</static>
      <pose>2.450 -1.050 0 0 0 0.25</pose>
      <link name="link">
        <collision name="collision">
          <pose>0 0 0.45 0 0 0</pose>
          <geometry><box><size>0.62 0.56 0.90</size></box></geometry>
        </collision>
        <visual name="seat">
          <pose>0.02 0 0.46 0 0 0</pose>
          <geometry><box><size>0.44 0.44 0.06</size></box></geometry>
          <material><ambient>0.14 0.22 0.34 1</ambient><diffuse>0.18 0.30 0.46 1</diffuse></material>
        </visual>
        <visual name="backrest">
          <pose>-0.20 0 0.72 0 0 0</pose>
          <geometry><box><size>0.06 0.44 0.48</size></box></geometry>
          <material><ambient>0.14 0.22 0.34 1</ambient><diffuse>0.18 0.30 0.46 1</diffuse></material>
        </visual>
        <visual name="wheel_l">
          <pose>-0.06 0.26 0.28 1.5708 0 0</pose>
          <geometry><cylinder><radius>0.27</radius><length>0.04</length></cylinder></geometry>
          <material><ambient>0.15 0.16 0.18 1</ambient><diffuse>0.22 0.24 0.26 1</diffuse></material>
        </visual>
        <visual name="wheel_r">
          <pose>-0.06 -0.26 0.28 1.5708 0 0</pose>
          <geometry><cylinder><radius>0.27</radius><length>0.04</length></cylinder></geometry>
          <material><ambient>0.15 0.16 0.18 1</ambient><diffuse>0.22 0.24 0.26 1</diffuse></material>
        </visual>
      </link>
    </model>

    <!-- 未登錄障礙物 3：移動點滴架 (10.75, 0.95) -->
    <model name="unmapped_iv_stand">
      <static>true</static>
      <pose>10.750 0.950 0 0 0 0</pose>
      <link name="link">
        <collision name="collision">
          <pose>0 0 0.85 0 0 0</pose>
          <geometry><cylinder><radius>0.20</radius><length>1.70</length></cylinder></geometry>
        </collision>
        <visual name="base">
          <pose>0 0 0.08 0 0 0</pose>
          <geometry><cylinder><radius>0.22</radius><length>0.08</length></cylinder></geometry>
          <material><ambient>0.55 0.58 0.62 1</ambient><diffuse>0.72 0.75 0.78 1</diffuse></material>
        </visual>
        <visual name="pole">
          <pose>0 0 0.95 0 0 0</pose>
          <geometry><cylinder><radius>0.02</radius><length>1.80</length></cylinder></geometry>
          <material><ambient>0.7 0.74 0.78 1</ambient><diffuse>0.85 0.88 0.92 1</diffuse></material>
        </visual>
        <visual name="iv_bag">
          <pose>0.08 0 1.62 0 0 0</pose>
          <geometry><box><size>0.05 0.10 0.18</size></box></geometry>
          <material><ambient>0.70 0.88 0.95 0.9</ambient><diffuse>0.80 0.94 0.98 0.9</diffuse></material>
        </visual>
      </link>
    </model>

    <!-- 未登錄障礙物 4：黃色清潔警示錐 (14.20, -0.90) -->
    <model name="unmapped_wet_floor_cone">
      <static>true</static>
      <pose>14.200 -0.900 0 0 0 0</pose>
      <link name="link">
        <collision name="collision">
          <pose>0 0 0.34 0 0 0</pose>
          <geometry><cylinder><radius>0.18</radius><length>0.68</length></cylinder></geometry>
        </collision>
        <visual name="base">
          <pose>0 0 0.04 0 0 0</pose>
          <geometry><box><size>0.34 0.34 0.08</size></box></geometry>
          <material><ambient>0.78 0.62 0.06 1</ambient><diffuse>0.96 0.78 0.10 1</diffuse></material>
        </visual>
        <visual name="cone_body">
          <pose>0 0 0.38 0 0 0</pose>
          <geometry><box><size>0.22 0.16 0.62</size></box></geometry>
          <material><ambient>0.82 0.66 0.06 1</ambient><diffuse>0.98 0.80 0.12 1</diffuse></material>
        </visual>
      </link>
    </model>"""


def render_sdf(items: List[BoxItem]) -> str:
    models_xml = []
    for item in items:
        r, g, b, a = item.color
        static_flag = "true" if item.static else "false"
        models_xml.append(
            f"""    <model name="{item.name}">
      <static>{static_flag}</static>
      <pose>{item.cx:.3f} {item.cy:.3f} {item.cz:.3f} 0 0 0</pose>
      <link name="link">
        <collision name="collision">
          <geometry>
            <box>
              <size>{item.sx:.3f} {item.sy:.3f} {item.sz:.3f}</size>
            </box>
          </geometry>
        </collision>
        <visual name="visual">
          <geometry>
            <box>
              <size>{item.sx:.3f} {item.sy:.3f} {item.sz:.3f}</size>
            </box>
          </geometry>
          <material>
            <ambient>{r*0.75:.2f} {g*0.75:.2f} {b*0.75:.2f} {a:.2f}</ambient>
            <diffuse>{r:.2f} {g:.2f} {b:.2f} {a:.2f}</diffuse>
            <specular>0.15 0.15 0.15 1.0</specular>
          </material>
        </visual>
      </link>
    </model>"""
        )

    # 地板目標點半透明標記（無碰撞）
    markers = [
        ("marker_pharmacy", 0.0, 0.0, 0.15, 0.72, 0.35),
        ("marker_charging", -1.2, 0.5, 0.15, 0.65, 0.85),
        ("marker_nurse", 3.5, 0.0, 0.12, 0.55, 0.72),
        ("marker_301", 6.0, 2.4, 0.25, 0.50, 0.90),
        ("marker_302", 9.2, 2.4, 0.25, 0.50, 0.90),
        ("marker_303", 12.4, 2.4, 0.25, 0.50, 0.90),
        ("marker_305", 15.6, -2.4, 0.25, 0.50, 0.90),
        ("marker_501", 18.0, 3.0, 0.55, 0.35, 0.85),
    ]
    for name, mx, my, r, g, b in markers:
        models_xml.append(
            f"""    <model name="{name}">
      <static>true</static>
      <pose>{mx:.3f} {my:.3f} 0.002 0 0 0</pose>
      <link name="link">
        <visual name="visual">
          <geometry>
            <cylinder>
              <radius>0.26</radius>
              <length>0.004</length>
            </cylinder>
          </geometry>
          <material>
            <ambient>{r:.2f} {g:.2f} {b:.2f} 0.65</ambient>
            <diffuse>{r:.2f} {g:.2f} {b:.2f} 0.65</diffuse>
          </material>
        </visual>
      </link>
    </model>"""
        )

    # 加入 2 位動態行走人員 + 3 位靜態站立醫護/病患
    people_xml = "\n".join(
        [
            # 動態巡房護理師（走廊中段南側車道）
            render_human_model(
                "walking_nurse_1",
                x=5.0,
                y=-0.45,
                yaw=0.0,
                shirt_rgb=(0.20, 0.68, 0.74),
                pants_rgb=(0.18, 0.34, 0.44),
                mobile=True,
                has_cap=True,
            ),
            # 動態訪客（走廊東段北側車道）
            render_human_model(
                "walking_visitor_1",
                x=13.5,
                y=0.35,
                yaw=0.0,
                shirt_rgb=(0.56, 0.50, 0.66),
                pants_rgb=(0.22, 0.24, 0.30),
                mobile=True,
                has_cap=False,
            ),
            # 站立白袍醫師（護理站西側）
            render_human_model(
                "standing_doctor_1",
                x=2.40,
                y=0.55,
                yaw=-1.30,
                shirt_rgb=(0.94, 0.96, 0.98),
                pants_rgb=(0.24, 0.28, 0.34),
                mobile=False,
                has_cap=False,
            ),
            # 站立護理師（301/302 病房門外牆邊）
            render_human_model(
                "standing_nurse_2",
                x=7.55,
                y=1.15,
                yaw=-1.57,
                shirt_rgb=(0.18, 0.64, 0.68),
                pants_rgb=(0.18, 0.34, 0.44),
                mobile=False,
                has_cap=True,
            ),
            # 站立病患（走廊南側）
            render_human_model(
                "standing_patient_1",
                x=12.60,
                y=-1.05,
                yaw=1.57,
                shirt_rgb=(0.64, 0.80, 0.92),
                pants_rgb=(0.56, 0.70, 0.82),
                mobile=False,
                has_cap=False,
            ),
        ]
    )

    obstacles_xml = render_hospital_obstacles()
    models_block = "\n".join(models_xml)

    return f"""<?xml version="1.0"?>
<sdf version="1.8">
  <world name="hospital_ward">

    <physics name="4ms" type="dart">
      <max_step_size>0.004</max_step_size>
      <real_time_factor>1.0</real_time_factor>
      <real_time_update_rate>250</real_time_update_rate>
    </physics>

    <plugin filename="gz-sim-physics-system" name="gz::sim::systems::Physics"/>
    <plugin filename="gz-sim-user-commands-system" name="gz::sim::systems::UserCommands"/>
    <plugin filename="gz-sim-scene-broadcaster-system" name="gz::sim::systems::SceneBroadcaster"/>
    <plugin filename="gz-sim-sensors-system" name="gz::sim::systems::Sensors">
      <render_engine>ogre2</render_engine>
    </plugin>
    <plugin filename="gz-sim-imu-system" name="gz::sim::systems::Imu"/>

    <scene>
      <ambient>0.65 0.68 0.72 1.0</ambient>
      <background>0.82 0.87 0.92 1.0</background>
      <shadows>false</shadows>
    </scene>

    <light type="directional" name="hospital_light">
      <cast_shadows>false</cast_shadows>
      <pose>8 0 12 0 0 0</pose>
      <diffuse>0.9 0.92 0.95 1</diffuse>
      <specular>0.2 0.2 0.2 1</specular>
      <direction>-0.25 0.15 -0.95</direction>
    </light>

    <model name="hospital_floor">
      <static>true</static>
      <link name="link">
        <collision name="collision">
          <geometry>
            <plane>
              <normal>0 0 1</normal>
              <size>40 24</size>
            </plane>
          </geometry>
          <surface>
            <friction>
              <ode><mu>1.0</mu><mu2>1.0</mu2></ode>
            </friction>
          </surface>
        </collision>
        <visual name="visual">
          <geometry>
            <plane>
              <normal>0 0 1</normal>
              <size>40 24</size>
            </plane>
          </geometry>
          <material>
            <ambient>0.80 0.83 0.85 1</ambient>
            <diffuse>0.84 0.87 0.89 1</diffuse>
            <specular>0.05 0.05 0.05 1</specular>
          </material>
        </visual>
      </link>
    </model>

{models_block}

{obstacles_xml}

{people_xml}

  </world>
</sdf>
"""


def render_map_pgm_and_yaml(items: List[BoxItem], resolution: float = 0.05) -> None:
    """將靜態建築結構柵格化為標準 ROS 2 Nav2 PGM + YAML 地圖（排除臨時障礙物與人員，讓 Nav2 靠光達即時避障）。"""
    x_min, x_max = -3.4, 21.2
    y_min, y_max = -6.2, 6.6

    width = int(math.ceil((x_max - x_min) / resolution))
    height = int(math.ceil((y_max - y_min) / resolution))

    grid = bytearray([205] * (width * height))

    def fill_rect(rx1: float, rx2: float, ry1: float, ry2: float, val: int) -> None:
        c1 = max(0, int(math.floor((rx1 - x_min) / resolution)))
        c2 = min(width - 1, int(math.ceil((rx2 - x_min) / resolution)))
        r1 = max(0, int(math.floor((ry1 - y_min) / resolution)))
        r2 = min(height - 1, int(math.ceil((ry2 - y_min) / resolution)))
        for gy in range(r1, r2 + 1):
            img_row = height - 1 - gy
            row_offset = img_row * width
            for gx in range(c1, c2 + 1):
                grid[row_offset + gx] = val

    fill_rect(-2.4, 20.2, -1.6, 1.6, 254)
    fill_rect(4.4, 14.0, 1.6, 5.2, 254)
    fill_rect(14.0, 17.2, -5.2, -1.6, 254)
    fill_rect(16.0, 20.0, 1.6, 5.6, 254)

    for item in items:
        if not item.in_static_map:
            continue
        fill_rect(
            item.cx - item.sx / 2.0,
            item.cx + item.sx / 2.0,
            item.cy - item.sy / 2.0,
            item.cy + item.sy / 2.0,
            0,
        )

    MAP_PGM_OUT.parent.mkdir(parents=True, exist_ok=True)
    header = f"P5\n{width} {height}\n255\n".encode("ascii")
    MAP_PGM_OUT.write_bytes(header + bytes(grid))

    yaml_text = (
        f"image: {MAP_PGM_OUT.name}\n"
        f"mode: trinary\n"
        f"resolution: {resolution:.3f}\n"
        f"origin: [{x_min:.3f}, {y_min:.3f}, 0.0]\n"
        f"negate: 0\n"
        f"occupied_thresh: 0.65\n"
        f"free_thresh: 0.25\n"
    )
    MAP_YAML_OUT.write_text(yaml_text, encoding="utf-8")


def main() -> None:
    items = build_layout()
    WORLD_OUT.parent.mkdir(parents=True, exist_ok=True)
    WORLD_OUT.write_text(render_sdf(items), encoding="utf-8")
    render_map_pgm_and_yaml(items)
    print(f"Generated Gazebo world (with 5 people & 4 obstacles): {WORLD_OUT}")
    print(f"Generated Nav2 static map:                            {MAP_PGM_OUT} & {MAP_YAML_OUT}")


if __name__ == "__main__":
    main()
