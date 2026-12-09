"""無編碼器送藥車專用：使用 YDLIDAR-X2L + rf2o_laser_odometry 產生 /odom 與 odom->base_footprint TF。

前置安裝（ROS 2 Humble）：
  git clone https://github.com/Adlink-ROS/rf2o_laser_odometry.git src/rf2o_laser_odometry
  colcon build --packages-select rf2o_laser_odometry

啟動方式：
  ros2 launch hardware/rf2o_laser_odometry.launch.py
"""

from launch import LaunchDescription
from launch_ros.actions import Node


def generate_launch_description():
    return LaunchDescription(
        [
            Node(
                package="rf2o_laser_odometry",
                executable="rf2o_laser_odometry_node",
                name="rf2o_laser_odometry",
                output="screen",
                parameters=[
                    {
                        "laser_scan_topic": "/scan",
                        "odom_topic": "/odom",
                        "publish_tf": True,
                        "base_frame_id": "base_footprint",
                        "odom_frame_id": "odom",
                        "init_pose_from_topic": "",
                        # 搭配 YDLIDAR-X2L (約 6 Hz) 設為 6.0 ~ 8.0 Hz
                        "freq": 6.0,
                    }
                ],
            )
        ]
    )
