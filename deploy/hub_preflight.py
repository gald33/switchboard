#!/usr/bin/env python3
"""Refuse a hub deploy from anything but the checkout serving the hub.

Run in the checkout about to be deployed from, with the environment the deploy
will use. Prints names of variables, never their values: the log is public.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys

CONTAINER = "switchboard"
SERVICE = "switchboard"
#: The workflow sets this from the commit being deployed, so it may change.
MAY_CHANGE = {"SWITCHBOARD_TOKEN"}


def env_of(pairs: list[str] | None) -> dict[str, str]:
    return dict(pair.split("=", 1) for pair in pairs or [] if "=" in pair)


def problems(container: dict, image: dict, config: dict, directory: str) -> list[str]:
    """Why `directory` is not where the running hub came from. Empty if it is."""
    if not container["State"]["Running"]:
        return ["the hub container is not running"]
    labels = container["Config"]["Labels"] or {}
    found = []
    made_in = labels.get("com.docker.compose.project.working_dir", "")
    if os.path.realpath(made_in) != os.path.realpath(directory):
        return ["the running hub was started from another directory than this checkout"]
    if (labels.get("com.docker.compose.project"),
            labels.get("com.docker.compose.service")) != (config["name"], SERVICE):
        found.append("the running hub belongs to another compose project or service")
    service = config["services"][SERVICE]
    running = env_of(container["Config"]["Env"])
    image_env = env_of(image["Config"]["Env"])
    wanted = {name: "" if value is None else value.replace("$$", "$")
              for name, value in (service.get("environment") or {}).items()}
    differ = {name for name, value in wanted.items() if running.get(name) != value}
    differ |= {name for name, value in running.items()
               if name not in wanted and image_env.get(name) != value}
    if differ - MAY_CHANGE:
        found.append(".env and the compose files would change these variables: "
                     + ", ".join(sorted(differ - MAY_CHANGE)))
    mounted = {m["Destination"]: m.get("Name") for m in container["Mounts"]
               if m["Type"] == "volume"}
    volumes = {v["target"]: config["volumes"][v["source"]]["name"]
               for v in service.get("volumes") or [] if v.get("type") == "volume"}
    if mounted != volumes:
        found.append("the compose files would mount other volumes than the running hub's")
    return found


def docker(*args: str) -> str:
    # Output is not passed on: compose can quote .env in an error.
    return subprocess.run(["docker", *args], capture_output=True, text=True, check=True,
                          timeout=120).stdout


def main() -> int:
    try:
        container = json.loads(docker("inspect", "--type", "container", CONTAINER))[0]
        image = json.loads(docker("image", "inspect", container["Image"]))[0]
        config = json.loads(docker("compose", "config", "--format", "json"))
        found = problems(container, image, config, os.getcwd())
    except Exception as exc:  # noqa: BLE001 - a traceback can quote .env
        found = [f"could not inspect the running hub ({type(exc).__name__})"]
    for problem in found:
        print(f"ERROR: {problem}", file=sys.stderr)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
