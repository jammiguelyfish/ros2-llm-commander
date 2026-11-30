"""Nav2 on the physics-free loopback simulator, plus the command action server.

    ros2 launch llm_commander_bringup sim.launch.py
    ros2 action send_goal --feedback /execute_command llm_commander_interfaces/action/ExecuteCommand "{command: 'go to the kitchen'}"
"""
import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription, SetEnvironmentVariable
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description():
    bringup = get_package_share_directory("llm_commander_bringup")
    nav2 = get_package_share_directory("nav2_bringup")

    return LaunchDescription([
        DeclareLaunchArgument("use_rviz", default_value="False", description="Open RViz"),
        DeclareLaunchArgument("places_file", default_value=os.path.join(bringup, "config", "places.yaml")),
        DeclareLaunchArgument("model", default_value="", description="Ollama model (default: qwen2.5:1.5b-instruct)"),
        # Nav2 normally loads its nodes into one "composition" container through a ROS service. When that
        # service response is lost, the container stops loading nodes and navigation never starts (seen
        # intermittently under WSL). One process per node avoids the fragile step and starts reliably.
        DeclareLaunchArgument("use_composition", default_value="False", description="Run Nav2 nodes in one container"),
        SetEnvironmentVariable("TURTLEBOT3_MODEL", "waffle"),
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(os.path.join(nav2, "launch", "tb3_loopback_simulation.launch.py")),
            launch_arguments={
                "use_rviz": LaunchConfiguration("use_rviz"),
                "use_composition": LaunchConfiguration("use_composition"),
            }.items(),
        ),
        Node(
            package="llm_commander_executor",
            executable="commander_node",
            output="screen",
            parameters=[{
                "places_file": LaunchConfiguration("places_file"),
                "model": LaunchConfiguration("model"),
                "publish_initial_pose": True,  # the loopback simulator has no AMCL to localise the robot
                "initial_place": "dock",
            }],
        ),
    ])
