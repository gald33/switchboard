#!/usr/bin/env python3
"""Deploy `main` on the host that runs the hub, started by a systemd timer.

Run from the checkout the running hub was started from. It fetches `main`,
deploys the hub if what runs was built from different sources, then puts the
image pinned in `deploy/bridge-image.env` on the bridge. A deploy that goes
wrong is rolled back and not tried again until there is something new to try.

It never prints a container's log or a command's output. See
docs/deployment.md, "Continuous deployment".
"""

from __future__ import annotations

import fcntl
import json
import os
import re
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bridge_deploy  # noqa: E402
import hub_preflight  # noqa: E402
from bridge_deploy import Refused, run, say  # noqa: E402

HUB = "switchboard"
IMAGE = "agent-switchboard"
HUB_PATHS = ("src", "Dockerfile", "docker-compose.yml", "pyproject.toml")
HEALTH_URL = "http://127.0.0.1:8787/health"
HEALTH_SECONDS = 60
ORIGIN = re.compile(r"https://github\.com/gald33/switchboard(\.git)?/?")


def git(*args: str) -> str:
    return run(["git", *args], what=f"git {args[0]}").strip()


def failed_marker(part: str) -> Path:
    return Path(".git") / f"deploy-failed-{part}"


def failed_before(part: str, what: str) -> None:
    marker = failed_marker(part)
    if marker.exists() and marker.read_text().strip() == what:
        raise Refused(f"{part}: this has failed to deploy before and is not retried; "
                      f"delete {marker} to try again")


def fetch() -> str:
    """The commit `main` is at on GitHub, fetched into a clean checkout of it."""
    if not ORIGIN.fullmatch(git("ls-remote", "--get-url", "origin")):
        raise Refused("origin is not this repository on github.com")
    if git("rev-parse", "--abbrev-ref", "HEAD") != "main":
        raise Refused("the checkout is not on main")
    if git("status", "--porcelain", "--untracked-files=no"):
        raise Refused("tracked files have local changes; reconcile them by hand")
    git("fetch", "--quiet", "origin", "main")
    return git("rev-parse", "FETCH_HEAD")


# -- the hub ------------------------------------------------------------------


def inspect(kind: str, name: str) -> dict:
    return json.loads(run(["docker", kind, "inspect", name], what=f"inspecting {name}"))[0]


def built_from(tags: list[str]) -> list[str]:
    return [m[1] for m in (re.fullmatch(IMAGE + r":([0-9a-f]{7,40})", t) for t in tags) if m]


def same_sources(commit: str, target: str) -> bool:
    try:
        git("diff", "--quiet", commit, target, "--", *HUB_PATHS)
    except Refused:
        return False
    return True


def sources(commit: str) -> str:
    """What the hub's image and container are made from, as of `commit`."""
    return git("ls-tree", commit, "--", *HUB_PATHS)


def healthy(image_id: str) -> bool:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    deadline = time.monotonic() + HEALTH_SECONDS
    while time.monotonic() < deadline:
        time.sleep(3)
        try:
            with opener.open(HEALTH_URL, timeout=5):
                pass
            container = inspect("container", HUB)
        except (OSError, Refused):
            continue
        if container["State"]["Running"] and container["Image"] == image_id:
            return True
    return False


def compose(*args: str) -> str:
    env = bridge_deploy.clean_env()
    env["SWITCHBOARD_TOKEN"] = os.environ["SWITCHBOARD_TOKEN"]
    return run(["docker", "compose", *args], env=env, what=f"docker compose {args[0]}")


def deploy_hub(target: str) -> None:
    container = inspect("container", HUB)
    old_id = container["Image"]
    old = inspect("image", old_id)
    if any(same_sources(commit, target) for commit in built_from(old.get("RepoTags") or [])):
        say("hub: nothing to deploy")
        return
    failed = sources(target)
    failed_before("hub", failed)

    # The managed hub runs with the token published in the source.
    found = re.search(r'^MANAGED_HUB_TOKEN = "([^"]*)"',
                      git("show", f"{target}:src/switchboard/config.py"), re.MULTILINE)
    if not found or not found[1]:
        raise Refused("hub: no MANAGED_HUB_TOKEN; it would admit anyone")
    os.environ["SWITCHBOARD_TOKEN"] = found[1]

    config = json.loads(compose("config", "--format", "json"))
    problems = hub_preflight.problems(container, old, config, os.getcwd())
    if problems:
        raise Refused("hub: " + "; ".join(problems))

    old_head = git("rev-parse", "HEAD")
    git("merge", "--quiet", "--ff-only", target)
    run(["docker", "tag", old_id, f"{IMAGE}:rollback"], what="tagging the running image")
    tag = f"{IMAGE}:{target[:12]}"
    say(f"hub: deploying {target[:12]}")
    try:
        compose("build", HUB)
        run(["docker", "tag", f"{IMAGE}:latest", tag], what="tagging the new image")
        run(["docker", "run", "--rm", "--entrypoint", "switchboard", tag, "--version"],
            what="starting the new image")
        new_id = inspect("image", tag)["Id"]
        compose("up", "-d", HUB)
        if not healthy(new_id):
            raise Refused("hub: the new container is not healthy")
    except BaseException:
        bridge_deploy.ignore_signals()
        say("hub: rolling back")
        try:
            run(["docker", "tag", old_id, f"{IMAGE}:latest"], what="restoring the old image")
            try:
                git("reset", "--quiet", "--keep", old_head)
            finally:
                compose("up", "-d", "--no-build", HUB)
                say("hub: rolled back" if healthy(old_id) else
                    "hub: ROLLBACK FAILED. The hub needs a person.")
        finally:
            # Last: a marker that cannot be written must not stop the way back.
            failed_marker("hub").write_text(failed + "\n")
        raise
    say(f"hub: deployed {target[:12]}")


# -- the bridge ---------------------------------------------------------------


def deploy_bridge() -> None:
    if not run(["docker", "ps", "-aq", "--filter", f"name=^{bridge_deploy.CONTAINER}$"],
               what="listing containers").strip():
        say("bridge: not on this host")
        return
    image, commit = bridge_deploy.parse_pin(Path("deploy/bridge-image.env").read_text())
    host = bridge_deploy.Host()
    about = host.about()
    if about and (about.get("commit"), about.get("image")) == (commit, image):
        say("bridge: nothing to deploy")
        return
    failed_before("bridge", image)
    # Marked only once it has cut over and is rolling back: a pull that fails,
    # or a check that refuses before that, is tried again next time.
    bridge_deploy.deploy(host, image, commit,
                         on_rollback=lambda: failed_marker("bridge").write_text(image + "\n"))


def main() -> int:
    os.chdir(Path(__file__).resolve().parents[1])
    bridge_deploy.catch_signals()
    # Read the public repository over HTTPS, whatever form origin takes.
    os.environ.update({
        "GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_COUNT": "2",
        "GIT_CONFIG_KEY_0": "url.https://github.com/.insteadOf",
        "GIT_CONFIG_VALUE_0": "git@github.com:",
        "GIT_CONFIG_KEY_1": "url.https://github.com/.insteadOf",
        "GIT_CONFIG_VALUE_1": "ssh://git@github.com/",
    })
    try:
        with open(Path(".git") / "deploy.lock", "w") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                say("another deploy is running")
                return 0
            target = fetch()
            deploy_hub(target)
            git("merge", "--quiet", "--ff-only", target)
            deploy_bridge()
    except Refused as exc:
        say(f"ERROR: {exc}")
        return 1
    except KeyboardInterrupt:
        say("ERROR: interrupted")
        return 1
    except Exception as exc:  # noqa: BLE001 - a traceback can quote .env
        say(f"ERROR: {type(exc).__name__}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
