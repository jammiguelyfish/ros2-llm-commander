from setuptools import find_packages, setup

package_name = "llm_commander_web"

setup(
    name=package_name,
    version="0.1.0",
    packages=find_packages(exclude=["test"]),
    package_data={package_name: ["static/*.html", "static/*.js", "static/*.css"]},
    data_files=[
        ("share/ament_index/resource_index/packages", ["resource/" + package_name]),
        ("share/" + package_name, ["package.xml"]),
    ],
    install_requires=["setuptools"],
    zip_safe=False,
    maintainer="Miguel Anthony Mendoza",
    maintainer_email="noreply@example.com",
    description="Web panel: a live map of the robot and a command box, served from a ROS 2 node.",
    license="MIT",
    tests_require=["pytest"],
    entry_points={
        "console_scripts": [
            "web_node = llm_commander_web.web_node:main",
        ],
    },
)
