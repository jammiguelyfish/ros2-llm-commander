from setuptools import find_packages, setup

package_name = "llm_commander_executor"

setup(
    name=package_name,
    version="0.1.0",
    packages=find_packages(exclude=["test"]),
    data_files=[
        ("share/ament_index/resource_index/packages", ["resource/" + package_name]),
        ("share/" + package_name, ["package.xml"]),
    ],
    install_requires=["setuptools"],
    zip_safe=True,
    maintainer="Miguel Anthony Mendoza",
    maintainer_email="noreply@example.com",
    description="Action server that plans a plain-English command and runs it through Nav2.",
    license="MIT",
    tests_require=["pytest"],
    entry_points={
        "console_scripts": [
            "commander_node = llm_commander_executor.commander_node:main",
            "ask = llm_commander_executor.ask:main",
        ],
    },
)
