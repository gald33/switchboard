#!/usr/bin/env python3
"""Put the pinned hosted-bridge image on this host, or leave it as it was.

Usage: python3 deploy/bridge_deploy.py deploy/bridge-image.env
(`host_deploy.py` calls this from its timer.)

The running container says which compose files and directory it was started
from, and those are used as they are. The one thing changed is BRIDGE_IMAGE in
that directory's `.env`. Everything that can be checked is checked before that;
anything that fails after it puts the old `.env` back and restarts the old image.
If it is stopped part way, `.env` is put back first.

It never prints a value from `.env`, the compose configuration or the
container's environment, only their names.
"""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

REPOSITORY = "ghcr.io/gald33/switchboard-bridge"
CONTAINER = "switchboard-bridge"
PROJECT = "switchboard"
SERVICE = "bridge"
PORT = "8788/tcp"
HEALTH_SECONDS = 90

#: Copies the sign-in database with sqlite's own backup, so it is consistent.
BACKUP = (
    "import sqlite3,sys,os\n"
    "src,dst=sys.argv[1],sys.argv[1]+'.before-deploy'\n"
    "if os.path.exists(src):\n"
    "    os.close(os.open(dst,os.O_WRONLY|os.O_CREAT,0o600))\n"
    "    a=sqlite3.connect(src); b=sqlite3.connect(dst); a.backup(b); b.close(); a.close()\n"
)


class Refused(Exception):
    """A check failed. The message is safe to print."""


def say(text: str) -> None:
    try:
        print(text, flush=True)
    except OSError:
        pass  # the terminal is gone; a rollback must go on


def interrupted(*_: object) -> None:
    raise KeyboardInterrupt


def catch_signals() -> None:
    """A stop, or a terminal that hangs up, unwinds through the rollback."""
    for name in ("SIGTERM", "SIGHUP"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), interrupted)


def ignore_signals() -> None:
    """A second signal must not stop the way back."""
    for name in ("SIGINT", "SIGTERM", "SIGHUP"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), signal.SIG_IGN)


def parse_pin(text: str) -> tuple[str, str]:
    values = dict(
        line.split("=", 1) for line in (raw.strip() for raw in text.splitlines())
        if line and not line.startswith("#") and "=" in line)
    image, commit = values.get("BRIDGE_IMAGE", ""), values.get("BRIDGE_COMMIT", "")
    if not re.fullmatch(re.escape(REPOSITORY) + r"@sha256:[0-9a-f]{64}", image):
        raise Refused(f"BRIDGE_IMAGE must be {REPOSITORY}@sha256:<64 hex digits>")
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise Refused("BRIDGE_COMMIT must be a full commit hash")
    return image, commit


def set_image(env_text: str, image: str) -> str:
    """`.env` with BRIDGE_IMAGE set to `image` and every other line as it was."""
    lines = env_text.splitlines(keepends=True)
    kept = [line for line in lines
            if not re.match(r"\s*(export\s+)?BRIDGE_IMAGE\s*=", line)]
    text = "".join(kept)
    if text and not text.endswith("\n"):
        text += "\n"
    return text + f"BRIDGE_IMAGE={image}\n"


def differing(wanted: dict, running: dict, image_env: dict) -> list[str]:
    """Names of variables compose would give the container differently."""
    names = {name for name, value in wanted.items()
             if running.get(name) != ("" if value is None else value.replace("$$", "$"))}
    # Set on the container by something compose no longer says.
    names |= {name for name, value in running.items()
              if name not in wanted and image_env.get(name) != value}
    return sorted(names)


def as_env(pairs: list[str] | None) -> dict[str, str]:
    return dict(pair.split("=", 1) for pair in pairs or [] if "=" in pair)


def run(args: list[str], *, env: dict | None = None, what: str = "") -> str:
    """Run a command. Its output is returned, never printed: compose and docker
    can quote `.env` in an error."""
    done = subprocess.run(args, capture_output=True, text=True, env=env, timeout=600,
                          start_new_session=True)
    if done.returncode != 0:
        raise Refused(f"{what or args[0]} failed (exit {done.returncode}; its output is "
                      "withheld, run it on the host to see it)")
    return done.stdout


def clean_env() -> dict[str, str]:
    # A variable in this process's environment would win over `.env`.
    return {name: value for name, value in os.environ.items()
            if not name.startswith(("BRIDGE_", "SWITCHBOARD_", "COMPOSE_"))}


class Host:
    def __init__(self) -> None:
        run(["docker", "version"], what="docker version")
        run(["docker", "compose", "version"], what="docker compose version")
        self.container = self.inspect()
        labels = self.container["Config"]["Labels"] or {}
        if (labels.get("com.docker.compose.project"),
                labels.get("com.docker.compose.service")) != (PROJECT, SERVICE):
            raise Refused(f"{CONTAINER} is not the {SERVICE!r} service of the compose "
                          f"project {PROJECT!r}")
        self.directory = Path(labels.get("com.docker.compose.project.working_dir", ""))
        self.files = [f for f in labels.get(
            "com.docker.compose.project.config_files", "").split(",") if f]
        if not self.directory.is_absolute() or not self.files:
            raise Refused(f"{CONTAINER} does not say which compose files it came from")
        self.env_file = self.directory / ".env"
        named = labels.get("com.docker.compose.project.environment_file")
        if named and Path(named) != self.env_file:
            raise Refused(f"{CONTAINER} was started with an env file other than .env")
        for path in [*map(Path, self.files), self.env_file]:
            if not os.access(path, os.R_OK):
                raise Refused(f"cannot read {path.name} in the bridge's compose directory")
        if not os.access(self.env_file, os.W_OK):
            raise Refused("cannot write .env in the bridge's compose directory")

    def inspect(self) -> dict:
        return json.loads(run(["docker", "inspect", "--type", "container", CONTAINER],
                              what=f"inspecting the {CONTAINER} container"))[0]

    def image(self, reference: str) -> dict:
        return json.loads(run(["docker", "image", "inspect", reference],
                              what="inspecting an image"))[0]

    def compose(self, *args: str, image: str | None = None) -> str:
        command = ["docker", "compose", "-p", PROJECT, "--project-directory",
                   str(self.directory), "--env-file", str(self.env_file)]
        for path in self.files:
            command += ["-f", path]
        env = clean_env()
        if image is not None:
            env["BRIDGE_IMAGE"] = image
        return run([*command, "--profile", "bridge", *args], env=env,
                   what=f"docker compose {args[0]}")

    def config(self, image: str | None = None) -> tuple[dict, dict]:
        config = json.loads(self.compose("config", "--format", "json", image=image))
        return config, config["services"][SERVICE]

    def about(self) -> dict | None:
        """What the running bridge says about itself, asked on this host."""
        try:
            bound = self.inspect()["NetworkSettings"]["Ports"][PORT][0]["HostPort"]
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            base = f"http://127.0.0.1:{int(bound)}"
            with opener.open(base + "/health", timeout=5):
                pass
            with opener.open(base + "/.well-known/switchboard-bridge", timeout=5) as reply:
                return json.load(reply)
        except (OSError, ValueError, KeyError, IndexError, TypeError, Refused):
            return None

    def config_hash(self) -> str:
        """Compose's digest of the whole service: ports and networks too."""
        return self.compose("config", "--hash", SERVICE).split()[-1]

    def public_commit(self) -> tuple[bool, str | None]:
        """Whether the bridge answers at its public address, and the commit it
        reports there."""
        url = as_env(self.container["Config"]["Env"]).get("SWITCHBOARD_BRIDGE_URL", "")
        if not url.startswith(("https://", "http://")):
            return False, None
        address = (url.rstrip("/")
                   + f"/.well-known/switchboard-bridge?t={time.monotonic_ns()}")
        # Named: a front proxy can refuse Python's default, and a refused check
        # is a skipped one.
        request = urllib.request.Request(
            address, headers={"User-Agent": "switchboard-bridge-deploy"})
        try:
            with urllib.request.urlopen(request, timeout=15) as reply:
                return True, json.load(reply).get("commit")
        except (OSError, ValueError, AttributeError):
            return False, None

    def up(self) -> None:
        self.compose("up", "-d", "--no-deps", "--no-build", "--pull", "never", SERVICE)


def preflight(host: Host, target: str) -> tuple[dict, str, str]:
    """Refuse unless changing BRIDGE_IMAGE would change the image and no more.

    Returns what the bridge says now, the image ID it runs, and a reference
    that names that image.
    """
    if not host.container["State"]["Running"]:
        raise Refused(f"{CONTAINER} is not running; there is nothing to roll back to")
    old_id = host.container["Image"]
    old_image = host.image(old_id)
    before = host.about()
    if before is None:
        raise Refused("the running bridge does not answer /health and /.well-known")

    labels = host.container["Config"]["Labels"]
    created_from = labels.get("com.docker.compose.config-hash")
    config, service = host.config()
    if host.image(service["image"])["Id"] != old_id:
        raise Refused("the compose files and .env name a different image from the one "
                      "running; reconcile them by hand first")
    drift = differing(service.get("environment") or {},
                      as_env(host.container["Config"]["Env"]),
                      as_env(old_image["Config"]["Env"]))
    if drift:
        raise Refused("restarting from the compose files and .env would change these "
                      "variables: " + ", ".join(drift))
    mounted = {m["Destination"]: m.get("Name") for m in host.container["Mounts"]
               if m["Type"] == "volume"}
    wanted = {v["target"]: config["volumes"][v["source"]]["name"]
              for v in service.get("volumes") or [] if v.get("type") == "volume"}
    if "/data" not in wanted or mounted != wanted:
        raise Refused("the compose files would not mount the running bridge's /data volume")
    # Last of these checks: the ones above say more about what differs.
    if host.config_hash() != created_from:
        raise Refused(
            "the running container was not created from the compose files and .env "
            "as they are (config hash differs: ports, networks or another setting, or "
            "a newer Compose). On the host, run `docker compose --profile bridge up -d "
            "bridge` there, check the bridge, then run this again")

    _, pinned = host.config(image=target)
    changed = dict(service.get("environment") or {}, SWITCHBOARD_BUILD_IMAGE=target)
    if pinned["image"] != target or pinned.get("environment") != changed:
        raise Refused("BRIDGE_IMAGE does not set both the image and "
                      "SWITCHBOARD_BUILD_IMAGE in the host's compose files; they are "
                      "out of date")
    digests = [d for d in old_image.get("RepoDigests") or []
               if d.startswith(REPOSITORY + "@")]
    return before, old_id, digests[0] if digests else old_id


def healthy(host: Host, image_id: str, expected: dict) -> str | None:
    """Wait for the bridge to be what `expected` says. None, or why not."""
    why = "it did not answer"
    deadline = time.monotonic() + HEALTH_SECONDS
    while time.monotonic() < deadline:
        time.sleep(3)
        about = host.about()
        if about is None:
            why = "it did not answer"
            continue
        if host.inspect()["Image"] != image_id:
            why = "another image is running"
            continue
        wrong = [name for name, value in expected.items() if about.get(name) != value]
        if not wrong:
            return None
        why = "/.well-known differs in: " + ", ".join(wrong)
    return why


def kept(about: dict) -> dict:
    """What a new image must still say about how this host runs it."""
    return {"operator": about.get("operator"), "hubs": about.get("hubs"),
            "sign_in": about.get("sign_in")}


def deploy(host: Host, target: str, commit: str, on_rollback=lambda: None) -> None:
    before, old_id, old_reference = preflight(host, target)
    say(f"Running now: {old_reference} (commit {before.get('commit')})")
    if before.get("commit") == commit and before.get("image") == target:
        say("The pinned image is already running. Nothing changed.")
        return

    run(["docker", "pull", "--quiet", target], what="pulling the pinned image")
    new = host.image(target)
    built = as_env(new["Config"]["Env"]).get("SWITCHBOARD_BUILD_COMMIT")
    if built != commit:
        raise Refused(f"the pinned image was built from {built!r}, not {commit}")

    public, _ = host.public_commit()
    if not public:
        say("WARNING: the public address does not answer from this host, so it "
            "cannot be checked after the cutover")

    original = host.env_file.read_bytes()
    # One name, overwritten each time: .env holds secrets, so copies must not pile up.
    backup = host.directory / ".env.bak.bridge"
    with os.fdopen(os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as out:
        os.fchmod(out.fileno(), 0o600)
        out.write(original)
    say(f"Backed up .env to {backup.name}. Previous image: {old_reference}")
    store = as_env(host.container["Config"]["Env"]).get("SWITCHBOARD_BRIDGE_STORE")
    if store:
        run(["docker", "exec", CONTAINER, "python", "-c", BACKUP, store],
            what="backing up the sign-in database")
        say("Backed up the sign-in database beside itself, on its volume.")

    say(f"Cutting over to {target}")
    try:
        host.env_file.write_bytes(set_image(original.decode(), target).encode())
        host.up()
        why = healthy(host, new["Id"], {"commit": commit, "image": target, **kept(before)})
        if why:
            raise Refused(f"the new bridge is not right: {why}")
        if public and not public_healthy(host, commit):
            raise Refused("the public address answered before the cutover and does not "
                          "report the new commit after it")
    except BaseException:
        ignore_signals()
        say("Rolling back.")
        try:
            host.env_file.write_bytes(original)
            roll_back(host, old_id, old_reference, before)
        except Exception as exc:  # noqa: BLE001 - say so, whatever it was
            say(f"ROLLBACK FAILED ({type(exc).__name__}). The bridge needs a person: "
                f"previous image {old_reference}.")
        on_rollback()
        raise
    say(f"Deployed {target}, commit {commit}.")


def roll_back(host: Host, old_id: str, old_reference: str, before: dict) -> None:
    host.up()
    why = healthy(host, old_id, kept(before))
    if why:
        # `.env` as it was no longer resolves to the old image: name it.
        host.env_file.write_bytes(
            set_image(host.env_file.read_text(), old_reference).encode())
        host.up()
        why = healthy(host, old_id, kept(before))
    if why:
        say(f"ROLLBACK FAILED: {why}. The bridge needs a person: previous image "
            f"{old_reference}.")
    else:
        say(f"Rolled back to {old_reference}, and it answers.")


def public_healthy(host: Host, commit: str) -> bool:
    deadline = time.monotonic() + HEALTH_SECONDS
    while time.monotonic() < deadline:
        if host.public_commit() == (True, commit):
            say("The public address reports the deployed commit.")
            return True
        time.sleep(3)
    return False


def main(argv: list[str]) -> int:
    catch_signals()
    try:
        target, commit = parse_pin(Path(argv[0]).read_text())
        deploy(Host(), target, commit)
    except Refused as exc:
        say(f"ERROR: {exc}")
        return 1
    except Exception as exc:  # noqa: BLE001 - a traceback can quote .env
        say(f"ERROR: {type(exc).__name__}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
