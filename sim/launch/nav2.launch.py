"""啟動 Nav2 自主導航與即時避障堆疊（AMCL 定位 + DWB 路徑跟隨 + 避障）。"""

from pathlib import Path

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration


def generate_launch_description():
    sim_dir = Path(__file__).resolve().parents[1]
    default_map = str(sim_dir / "maps" / "hospital_ward.yaml")
    default_params = str(sim_dir / "config" / "nav2_params.yaml")

    nav2_launch = str(
        Path(get_package_share_directory("nav2_bringup"))
        / "launch"
        / "bringup_launch.py"
    )

    map_yaml = LaunchConfiguration("map")
    params_file = LaunchConfiguration("params_file")

    return LaunchDescription(
        [
            DeclareLaunchArgument(
                "map",
                default_value=default_map,
                description="Nav2 使用的 2D 醫院地圖 YAML 路徑",
            ),
            DeclareLaunchArgument(
                "params_file",
                default_value=default_params,
                description="Nav2 參數 YAML 路徑",
            ),
            IncludeLaunchDescription(
                PythonLaunchDescriptionSource(nav2_launch),
                launch_arguments={
                    "map": map_yaml,
                    "params_file": params_file,
                    "use_sim_time": "true",
                    "autostart": "true",
                    "use_composition": "False",
                }.items(),
            ),
        ]
    )
