"""啟動 SLAM Toolbox 即時非同步建圖（搭配 Gazebo 模擬時間）。"""

from pathlib import Path

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import IncludeLaunchDescription
from launch.launch_description_sources import PythonLaunchDescriptionSource


def generate_launch_description():
    sim_dir = Path(__file__).resolve().parents[1]
    slam_params = str(sim_dir / "config" / "slam_toolbox_params.yaml")
    slam_launch = str(
        Path(get_package_share_directory("slam_toolbox"))
        / "launch"
        / "online_async_launch.py"
    )

    return LaunchDescription(
        [
            IncludeLaunchDescription(
                PythonLaunchDescriptionSource(slam_launch),
                launch_arguments={
                    "slam_params_file": slam_params,
                    "use_sim_time": "true",
                }.items(),
            )
        ]
    )
