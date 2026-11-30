# The Nav2 loopback simulator, the commander and the ask tool in one image. Ollama runs separately
# (see docker-compose.yml). Talk to the robot with `ask`, or open the web panel on port 8080.
FROM ros:jazzy-ros-base

RUN apt-get update && apt-get install -y --no-install-recommends \
      ros-jazzy-navigation2 ros-jazzy-nav2-bringup \
      ros-jazzy-nav2-minimal-tb3-sim ros-jazzy-nav2-loopback-sim \
      python3-colcon-common-extensions python3-yaml \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /ws
COPY src ./src
RUN . /opt/ros/jazzy/setup.sh && colcon build

COPY docker/entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh \
    && useradd --create-home --shell /bin/bash robot \
    && chown -R robot:robot /ws

USER robot
ENV TURTLEBOT3_MODEL=waffle
ENTRYPOINT ["/entrypoint.sh"]
EXPOSE 8080
# Inside the container the panel must listen on all interfaces; docker-compose.yml publishes it on the
# host's localhost only.
CMD ["ros2", "launch", "llm_commander_bringup", "sim.launch.py", "web_host:=0.0.0.0"]
