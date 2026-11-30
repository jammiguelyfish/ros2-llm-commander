"""Nav2 on the physics-free loopback simulator, plus the command action server and the web panel.

    ros2 launch llm_commander_bringup sim.launch.py          # then open http://localhost:8080
    ros2 action send_goal --feedback /execute_command llm_commander_interfaces/action/ExecuteCommand "{command: 'go to the kitchen'}"
"""
import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription, SetEnvironmentVariable
from launch.conditions import IfCondition
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
from nav2_common.launch import RewrittenYaml


def generate_launch_description():
    bringup = get_package_share_directory("llm_commander_bringup")
    nav2 = get_package_share_directory("nav2_bringup")

    # Nav2's behaviour tree gives its planner and controller only 20 ms to acknowledge a goal. On a busy
    # machine (a laptop running Docker) that is too short and the first goal fails with "Timed out while
    # waiting for action server to acknowledge goal request". Raise just that value; keep every other default.
    nav2_params = RewrittenYaml(
        source_file=LaunchConfiguration("nav2_params_file"),
        param_rewrites={"default_server_timeout": LaunchConfiguration("server_timeout_ms")},
        convert_types=True,
    )

    return LaunchDescription([
        DeclareLaunchArgument("use_rviz", default_value="False", description="Open RViz"),
        DeclareLaunchArgument("nav2_params_file", default_value=os.path.join(nav2, "params", "nav2_params.yaml"),
                              description="Nav2 parameters to start from"),
        DeclareLaunchArgument("server_timeout_ms", default_value="500",
                              description="How long Nav2's behaviour tree waits for its servers to acknowledge a goal"),
        DeclareLaunchArgument("places_file", default_value=os.path.join(bringup, "config", "places.yaml")),
        DeclareLaunchArgument("model", default_value="", description="Ollama model (default: qwen2.5:1.5b-instruct)"),
        # Nav2 normally loads its nodes into one "composition" container through a ROS service. When that
        # service response is lost, the container stops loading nodes and navigation never starts (seen
        # intermittently under WSL). One process per node avoids the fragile step and starts reliably.
        DeclareLaunchArgument("use_composition", default_value="False", description="Run Nav2 nodes in one container"),
        DeclareLaunchArgument("use_web", default_value="True", description="Serve the web panel"),
        DeclareLaunchArgument("web_host", default_value="127.0.0.1",
                              description="Address the web panel listens on (0.0.0.0 inside a container)"),
        DeclareLaunchArgument("web_port", default_value="8080"),
        DeclareLaunchArgument("web_allowed_hosts", default_value="",
                              description="Extra host names the panel answers to, comma-separated"),
        SetEnvironmentVariable("TURTLEBOT3_MODEL", "waffle"),
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(os.path.join(nav2, "launch", "tb3_loopback_simulation.launch.py")),
            launch_arguments={
                "use_rviz": LaunchConfiguration("use_rviz"),
                "use_composition": LaunchConfiguration("use_composition"),
                "params_file": nav2_params,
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
        Node(
            package="llm_commander_web",
            executable="web_node",
            output="screen",
            condition=IfCondition(LaunchConfiguration("use_web")),
            parameters=[{
                "places_file": LaunchConfiguration("places_file"),
                "host": LaunchConfiguration("web_host"),
                "port": LaunchConfiguration("web_port"),
                "allowed_hosts": LaunchConfiguration("web_allowed_hosts"),
            }],
        ),
    ])
