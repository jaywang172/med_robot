"""Jetson ↔ Arduino Uno (L298N + 520 馬達) 差速底盤序列埠驅動與里程計解算。

特色：
  - 差速運動學轉換：將線速度 vx (m/s) 與角速度 wz (rad/s) 轉為左右輪 PWM (-255~255)
  - 編碼器里程計解算：由左右輪 ticks 差值計算 (x, y, yaw)
  - 內建免硬體模擬埠（DryRunTransport），方便單元測試與無車體驗證
  - 支援直接單機測試底盤馬達，也可加上 `--ros2` 作為 ROS 2 `/cmd_vel` -> `/odom` 驅動節點

用法：
  # 1. 離線測試運動學計算
  python3 -m medbot_ai.arduino_serial_driver --dry-run

  # 2. 在 Jetson 上接上 Arduino Uno 進行單機馬達前進/停止測試
  python3 -m medbot_ai.arduino_serial_driver --port /dev/medbot_uno --test-spin

  # 3. 作為 ROS 2 差速底盤驅動節點啟動
  python3 -m medbot_ai.arduino_serial_driver --port /dev/medbot_uno --ros2
"""

from __future__ import annotations

import argparse
import math
import time
from dataclasses import dataclass
from typing import Protocol, Tuple


@dataclass(frozen=True)
class DiffDriveParams:
    wheel_radius_m: float = 0.0325       # 例：65mm 輪胎半徑
    wheel_separation_m: float = 0.24     # 左右輪中心距（公尺）
    max_wheel_speed_mps: float = 0.45    # 12V 520 馬達滿 PWM 時預估最大輪速（請實測校正）
    ticks_per_rev: float = 330.0         # 編碼器輪子轉一圈的脈衝數（例：11 PPR * 30 減速比 = 330）
    max_pwm: int = 220                   # 送藥車保留上限避免急衝打翻藥品


@dataclass
class OdomPose:
    x: float = 0.0
    y: float = 0.0
    yaw: float = 0.0
    vx: float = 0.0
    wz: float = 0.0


class LineTransport(Protocol):
    def send_and_readline(self, line: str) -> str: ...
    def close(self) -> None: ...


class PySerialTransport:
    def __init__(self, port: str, baudrate: int = 115200, timeout: float = 0.5) -> None:
        try:
            import serial  # type: ignore
        except ImportError as exc:
            raise RuntimeError("請安裝 pyserial：`pip install pyserial` 或 `sudo apt install python3-serial`") from exc
        self._ser = serial.Serial(port=port, baudrate=baudrate, timeout=timeout)
        # Arduino Uno 開啟 Serial 會自動 reset，等待 2 秒就緒
        time.sleep(2.0)
        self._ser.reset_input_buffer()

    def send_and_readline(self, line: str) -> str:
        payload = (line.strip() + "\n").encode("ascii")
        self._ser.write(payload)
        self._ser.flush()
        return self._ser.readline().decode("ascii", errors="replace").strip()

    def close(self) -> None:
        self._ser.close()


class DryRunTransport:
    """無實體 Arduino 時用的模擬序列埠。"""

    def __init__(self) -> None:
        self.sent: list[str] = []
        self.left_ticks = 0
        self.right_ticks = 0

    def send_and_readline(self, line: str) -> str:
        cmd = line.strip()
        self.sent.append(cmd)
        if cmd == "PING":
            return "PONG"
        if cmd == "STOP":
            return "OK STOP"
        if cmd == "ENC":
            return f"ENC {self.left_ticks} {self.right_ticks}"
        if cmd == "RSTENC":
            self.left_ticks = 0
            self.right_ticks = 0
            return "OK RSTENC"
        if cmd.startswith("V "):
            return "OK V"
        if cmd.startswith("BOX "):
            return f"OK {cmd}"
        return "ERR UNKNOWN"

    def close(self) -> None:
        pass


class ArduinoDiffDrive:
    def __init__(self, transport: LineTransport, params: DiffDriveParams | None = None) -> None:
        self.transport = transport
        self.params = params or DiffDriveParams()
        self.pose = OdomPose()
        self._last_ticks: Tuple[int, int] | None = None
        self._last_odom_time = time.monotonic()

    def twist_to_wheel_pwm(self, vx: float, wz: float) -> Tuple[int, int]:
        """將差速底盤線速度 vx (m/s) 與角速度 wz (rad/s) 換算為左右輪 PWM。"""
        v_left = vx - (wz * self.params.wheel_separation_m / 2.0)
        v_right = vx + (wz * self.params.wheel_separation_m / 2.0)

        scale = self.params.max_pwm / max(self.params.max_wheel_speed_mps, 1e-6)
        raw_l = v_left * scale
        raw_r = v_right * scale

        # 若單側超過 max_pwm，等比例縮放以保持正確轉彎半徑
        peak = max(abs(raw_l), abs(raw_r), float(self.params.max_pwm))
        ratio = self.params.max_pwm / peak
        pwm_l = int(round(raw_l * ratio))
        pwm_r = int(round(raw_r * ratio))
        return pwm_l, pwm_r

    def set_twist(self, vx: float, wz: float) -> Tuple[int, int, str]:
        pwm_l, pwm_r = self.twist_to_wheel_pwm(vx, wz)
        reply = self.transport.send_and_readline(f"V {pwm_l} {pwm_r}")
        return pwm_l, pwm_r, reply

    def stop(self) -> str:
        return self.transport.send_and_readline("STOP")

    def open_box(self, compartment_id: int) -> str:
        return self.transport.send_and_readline(f"BOX {int(compartment_id)}")

    def ping(self) -> bool:
        return self.transport.send_and_readline("PING") == "PONG"

    def read_encoders(self) -> Tuple[int, int]:
        reply = self.transport.send_and_readline("ENC")
        parts = reply.split()
        if len(parts) == 3 and parts[0] == "ENC":
            return int(parts[1]), int(parts[2])
        raise ValueError(f"無效的編碼器回傳：{reply!r}")

    def update_odometry(self, now: float | None = None) -> OdomPose:
        """讀取左右輪編碼器並積分更新 2D 里程計（odom -> base_footprint）。"""
        ts = now if now is not None else time.monotonic()
        l_ticks, r_ticks = self.read_encoders()
        if self._last_ticks is None:
            self._last_ticks = (l_ticks, r_ticks)
            self._last_odom_time = ts
            return self.pose

        dt = max(ts - self._last_odom_time, 1e-6)
        dl_ticks = l_ticks - self._last_ticks[0]
        dr_ticks = r_ticks - self._last_ticks[1]
        self._last_ticks = (l_ticks, r_ticks)
        self._last_odom_time = ts

        meters_per_tick = (2.0 * math.pi * self.params.wheel_radius_m) / max(self.params.ticks_per_rev, 1.0)
        d_left = dl_ticks * meters_per_tick
        d_right = dr_ticks * meters_per_tick

        d_center = 0.5 * (d_left + d_right)
        d_theta = (d_right - d_left) / max(self.params.wheel_separation_m, 1e-6)

        mid_yaw = self.pose.yaw + 0.5 * d_theta
        self.pose.x += d_center * math.cos(mid_yaw)
        self.pose.y += d_center * math.sin(mid_yaw)
        self.pose.yaw = math.atan2(math.sin(self.pose.yaw + d_theta), math.cos(self.pose.yaw + d_theta))
        self.pose.vx = d_center / dt
        self.pose.wz = d_theta / dt
        return self.pose


def run_ros2_node(driver: ArduinoDiffDrive, publish_encoder_odom: bool = False) -> None:
    """作為 ROS 2 差速底盤驅動節點。

    無編碼器模式（預設 publish_encoder_odom=False）：
      僅訂閱 /cmd_vel 與 /medbot/open_compartment，將 /odom 與 TF 交給 YDLIDAR-X2L 的 rf2o_laser_odometry。
    """
    import rclpy
    from geometry_msgs.msg import Twist
    from nav_msgs.msg import Odometry
    from std_msgs.msg import Int32

    rclpy.init()
    node = rclpy.create_node("medbot_arduino_driver")
    odom_pub = node.create_publisher(Odometry, "/odom", 10) if publish_encoder_odom else None

    # 持續心跳：讓 Arduino 的 500ms Watchdog 在穩定速度行駛時不會誤觸發停機
    last_twist = {"vx": 0.0, "wz": 0.0, "active": False, "ts": 0.0}

    def on_cmd_vel(msg: Twist) -> None:
        now = time.monotonic()
        if abs(msg.linear.x) < 1e-4 and abs(msg.angular.z) < 1e-4:
            last_twist["active"] = False
            driver.stop()
        else:
            last_twist.update(vx=msg.linear.x, wz=msg.angular.z, active=True, ts=now)
            driver.set_twist(msg.linear.x, msg.angular.z)

    def on_open_box(msg: Int32) -> None:
        res = driver.open_box(int(msg.data))
        node.get_logger().info(f"藥格 {msg.data} 回應：{res}")

    def keepalive_tick() -> None:
        # 若 /cmd_vel 超過 0.4s 沒更新就交給 Arduino Watchdog 停車；否則每 150ms 重送確保順暢
        if last_twist["active"] and (time.monotonic() - last_twist["ts"] < 0.4):
            driver.set_twist(last_twist["vx"], last_twist["wz"])

    def publish_odom() -> None:
        if odom_pub is None:
            return
        try:
            pose = driver.update_odometry()
        except Exception as e:
            node.get_logger().warning(f"讀取編碼器失敗：{e}")
            return
        msg = Odometry()
        msg.header.stamp = node.get_clock().now().to_msg()
        msg.header.frame_id = "odom"
        msg.child_frame_id = "base_footprint"
        msg.pose.pose.position.x = pose.x
        msg.pose.pose.position.y = pose.y
        msg.pose.pose.orientation.z = math.sin(pose.yaw / 2.0)
        msg.pose.pose.orientation.w = math.cos(pose.yaw / 2.0)
        msg.twist.twist.linear.x = pose.vx
        msg.twist.twist.angular.z = pose.wz
        odom_pub.publish(msg)

    node.create_subscription(Twist, "/cmd_vel", on_cmd_vel, 10)
    node.create_subscription(Int32, "/medbot/open_compartment", on_open_box, 10)
    node.create_timer(0.15, keepalive_tick)
    if publish_encoder_odom:
        node.create_timer(0.05, publish_odom)  # 20 Hz

    node.get_logger().info(
        f"medbot_arduino_driver 已啟動（encoder_odom={'ON' if publish_encoder_odom else 'OFF / 使用雷射里程計'}）"
    )
    try:
        rclpy.spin(node)
    finally:
        driver.stop()
        node.destroy_node()
        rclpy.shutdown()


def main() -> int:
    parser = argparse.ArgumentParser(description="送藥車 Arduino Uno + L298N 差速底盤驅動")
    parser.add_argument("--port", default="/dev/medbot_uno", help="Arduino 序列埠裝置")
    parser.add_argument("--baud", type=int, default=115200)
    parser.add_argument("--dry-run", action="store_true", help="離線模擬測試運動學與指令")
    parser.add_argument("--test-spin", action="store_true", help="實機低速點動測試（前進 0.6 秒後停止）")
    parser.add_argument("--ros2", action="store_true", help="啟動 ROS 2 /cmd_vel 驅動節點")
    parser.add_argument("--with-encoder-odom", action="store_true", help="僅在馬達有編碼器時開啟，由本節點發佈 /odom")
    args = parser.parse_args()

    transport: LineTransport = DryRunTransport() if args.dry_run else PySerialTransport(args.port, args.baud)
    driver = ArduinoDiffDrive(transport)

    try:
        print("PING Arduino:", driver.ping())
        if args.dry_run:
            for vx, wz in [(0.2, 0.0), (0.0, 0.8), (0.15, -0.5)]:
                l, r, rep = driver.set_twist(vx, wz)
                print(f"twist(vx={vx}, wz={wz}) -> PWM=({l}, {r}), reply={rep}")
            print("STOP ->", driver.stop())
            return 0

        if args.test_spin:
            print("請先將車輪懸空！即將低速前進 0.6 秒...")
            time.sleep(1.0)
            print("發送前進：", driver.set_twist(0.15, 0.0))
            time.sleep(0.6)
            print("發送停止：", driver.stop())
            return 0

        if args.ros2:
            run_ros2_node(driver, publish_encoder_odom=args.with_encoder_odom)
            return 0
    finally:
        transport.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
