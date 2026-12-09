"""送藥車互動測試 CLI（支援 --mock 離線模式、接真實 llama-server，以及 --ros2 實機模式）。

用法：
  # 本地免 GPU 模擬體驗（Mac / PC 直接跑）
  python3 -m medbot_ai.cli --mock

  # 連線至 Jetson / 本機 llama-server，但底盤使用模擬器
  python3 -m medbot_ai.cli --base-url http://127.0.0.1:8080

  # Jetson 實機（同時接 llama-server 與 ROS 2 Nav2）
  python3 -m medbot_ai.cli --base-url http://127.0.0.1:8080 --ros2
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Optional

from medbot_ai.config import load_hospital_config
from medbot_ai.controller import MedBotController
from medbot_ai.llm_client import LlamaServerClient, RuleBasedMockLLMClient
from medbot_ai.ros2_bridge import MockRobotBridge, Ros2Nav2Bridge


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="智慧送藥車互動控制台")
    parser.add_argument("--config", type=Path, default=None, help="hospital_map.json 路徑")
    parser.add_argument("--base-url", default="http://127.0.0.1:8080", help="llama-server 位址")
    parser.add_argument("--mock", action="store_true", help="使用內建模擬 LLM（免啟動 llama-server）")
    parser.add_argument("--ros2", action="store_true", help="啟用真實 ROS 2 Nav2 橋接（Gazebo 模擬或 Jetson 實機）")
    parser.add_argument("--sim-time", action="store_true", help="搭配 Gazebo 模擬時啟用 ROS 2 use_sim_time")
    args = parser.parse_args(argv)

    config = load_hospital_config(args.config)
    llm = RuleBasedMockLLMClient() if args.mock else LlamaServerClient(base_url=args.base_url)
    bridge = Ros2Nav2Bridge(config, use_sim_time=args.sim_time) if args.ros2 else MockRobotBridge()
    controller = MedBotController(config=config, llm_client=llm, bridge=bridge)

    print("==========================================")
    print("  智慧送藥車 AI 控制台已啟動")
    print(f"  LLM 模式  : {'Mock 離線模擬' if args.mock else args.base_url}")
    print(f"  底盤模式  : {'ROS 2 Nav2 實機' if args.ros2 else 'Mock 模擬底盤'}")
    print("  特殊指令  : /arrive (模擬抵達)、/reset (解除急停)、/battery 15 (調電量)、/quit (離開)")
    print("==========================================")

    while True:
        try:
            user_input = input("\n護理師 > ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n結束控制台。")
            break

        if not user_input:
            continue
        if user_input in ("/quit", "/exit", "exit", "quit"):
            break
        if user_input == "/arrive" and isinstance(bridge, MockRobotBridge):
            print(f"系統   > {bridge.arrive_for_simulation()}")
            continue
        if user_input == "/reset":
            print(f"系統   > {bridge.reset_emergency_stop()}")
            continue
        if user_input.startswith("/battery ") and isinstance(bridge, MockRobotBridge):
            try:
                val = float(user_input.split()[1])
                bridge.state.battery_pct = val
                print(f"系統   > [模擬] 電量已設為 {val:.0f}%")
            except ValueError:
                print("系統   > 格式錯誤，範例：/battery 15")
            continue

        reply = controller.handle_utterance(user_input)
        print(f"送藥車 > {reply}")

    if isinstance(bridge, Ros2Nav2Bridge):
        bridge.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
