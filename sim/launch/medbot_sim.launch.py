"""啟動智慧送藥車 Gazebo Harmonic (gz-sim8) 模擬環境與 ROS 2 Jazzy 橋接。"""

from pathlib import Path
import sys

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, ExecuteProcess, TimerAction
from launch.conditions import IfCondition
from launch.substitutions import Command, LaunchConfiguration
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue


def generate_launch_description():
    sim_dir = Path(__file__).resolve().parents[1]
    urdf_file = str(sim_dir / "urdf" / "medbot_sim.urdf.xacro")
    world_file = str(sim_dir / "worlds" / "hospital_ward.sdf")
    bridge_cfg = str(sim_dir / "config" / "ros_gz_bridge.yaml")

    start_gz_server = LaunchConfiguration("start_gz_server")
    spawn_x = LaunchConfiguration("spawn_x")
    spawn_y = LaunchConfiguration("spawn_y")
    spawn_yaw = LaunchConfiguration("spawn_yaw")

    robot_description = ParameterValue(
        Command(["xacro ", urdf_file]),
        value_type=str,
    )

    # macOS 專用：獨立啟動 Gazebo Server (-s) 並直接開始物理模擬 (-r)
    # 3D 視覺介面請另開終端執行 `bash sim/scripts/start_gz_gui.sh`（或 `gz sim -g`）
    gz_server_proc = ExecuteProcess(
        condition=IfCondition(start_gz_server),
        cmd=["gz", "sim", "-r", "-s", world_file],
        output="screen",
    )

    robot_state_publisher = Node(
        package="robot_state_publisher",
        executable="robot_state_publisher",
        name="robot_state_publisher",
        output="screen",
        parameters=[
            {
                "use_sim_time": True,
                "robot_description": robot_description,
            }
        ],
    )

    ros_gz_bridge = Node(
        package="ros_gz_bridge",
        executable="parameter_bridge",
        name="ros_gz_bridge",
        output="screen",
        arguments=[
            "/world/hospital_ward/set_pose@ros_gz_interfaces/srv/SetEntityPose",
        ],
        parameters=[
            {
                "use_sim_time": True,
                "config_file": bridge_cfg,
                "qos_overrides./tf_static.publisher.durability": "transient_local",
            }
        ],
    )

    spawn_medbot = TimerAction(
        period=2.5,
        actions=[
            Node(
                package="ros_gz_sim",
                executable="create",
                name="spawn_medbot",
                output="screen",
                arguments=[
                    "-world",
                    "hospital_ward",
                    "-name",
                    "medbot",
                    "-topic",
                    "robot_description",
                    "-x",
                    spawn_x,
                    "-y",
                    spawn_y,
                    "-z",
                    "0.05",
                    "-Y",
                    spawn_yaw,
                ],
            )
        ],
    )

    pedestrian_ctrl = TimerAction(
        period=3.5,
        actions=[
            ExecuteProcess(
                cmd=[sys.executable, str(sim_dir / "scripts" / "pedestrian_controller.py")],
                output="screen",
            )
        ],
    )

    return LaunchDescription(
        [
            DeclareLaunchArgument(
                "start_gz_server",
                default_value="true",
                description="是否一併啟動 Gazebo Server (gz sim -r -s)",
            ),
            DeclareLaunchArgument("spawn_x", default_value="0.0", description="出生點 X（預設中央藥局 0.0）"),
            DeclareLaunchArgument("spawn_y", default_value="0.0", description="出生點 Y（預設中央藥局 0.0）"),
            DeclareLaunchArgument("spawn_yaw", default_value="0.0", description="出生點朝向弧度"),
            gz_server_proc,
            robot_state_publisher,
            ros_gz_bridge,
            spawn_medbot,
            pedestrian_ctrl,
        ]
    )
