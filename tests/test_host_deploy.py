"""The host's timer-driven deploy, with git real and Docker stood in."""

from __future__ import annotations

import importlib.util
import json
import signal
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="runs on the Linux host")


@pytest.fixture
def deploy(monkeypatch):
    spec = importlib.util.spec_from_file_location("host_deploy",
                                                  ROOT / "deploy" / "host_deploy.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module.bridge_deploy, "ignore_signals", lambda: None)
    return module


def _git(*args):
    return subprocess.run(["git", "-c", "user.email=t@example.com", "-c", "user.name=t", *args],
                          check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def checkout(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    _git("init", "-q", "-b", "main")
    Path("src/switchboard").mkdir(parents=True)
    Path("src/switchboard/config.py").write_text('MANAGED_HUB_TOKEN = "t"\n')
    Path("README").write_text("one\n")
    _git("add", ".")
    _git("commit", "-qm", "one")
    old = _git("rev-parse", "HEAD")
    Path("src/code.py").write_text("two\n")
    _git("add", ".")
    _git("commit", "-qm", "two")
    new = _git("rev-parse", "HEAD")
    _git("reset", "-q", "--hard", old)
    return old, new


class _Docker:
    """The calls a hub deploy makes, against one pretend container."""

    def __init__(self, module, old_commit, healthy_new=True):
        self.module, self.healthy_new = module, healthy_new
        self.running, self.latest = "old", "old"
        self.old_tags = [f"agent-switchboard:{old_commit[:7]}"]
        self.calls = []

    def inspect(self, kind, name):
        if kind == "container":
            return {"Image": self.running}
        which = "old" if name == "old" else "new"
        return {"Id": which, "RepoTags": self.old_tags if which == "old" else []}

    def run(self, args, **kwargs):
        if args[0] != "docker":
            return self.module.bridge_deploy.run(args, **kwargs)
        self.calls.append(" ".join(args[1:4]))
        if args[1:3] == ["compose", "config"]:
            return json.dumps({})
        if args[1:3] == ["compose", "build"]:
            self.latest = "new"
        if args[1] == "tag" and args[2] == "old" and args[3].endswith(":latest"):
            self.latest = "old"
        if args[1:3] == ["compose", "up"]:
            self.running = self.latest
        return ""

    def install(self, monkeypatch):
        monkeypatch.setattr(self.module, "inspect", self.inspect)
        monkeypatch.setattr(self.module, "run", self.run)
        monkeypatch.setattr(self.module.hub_preflight, "problems", lambda *a: [])
        monkeypatch.setattr(self.module, "healthy",
                            lambda image: image == "old" or self.healthy_new)
        monkeypatch.setenv("SWITCHBOARD_TOKEN", "")


def test_a_change_to_the_hub_is_deployed(deploy, checkout, monkeypatch):
    old, new = checkout
    docker = _Docker(deploy, old)
    docker.install(monkeypatch)
    deploy.deploy_hub(new)
    assert docker.running == "new" and _git("rev-parse", "HEAD") == new


def test_nothing_is_built_when_the_hubs_sources_are_the_same(deploy, checkout, monkeypatch):
    old, _ = checkout
    docker = _Docker(deploy, old)
    docker.install(monkeypatch)
    Path("README").write_text("docs only\n")
    _git("commit", "-qam", "docs")
    deploy.deploy_hub(_git("rev-parse", "HEAD"))
    assert docker.calls == []


def test_a_bad_deploy_is_undone_and_not_repeated(deploy, checkout, monkeypatch, capsys):
    old, new = checkout
    docker = _Docker(deploy, old, healthy_new=False)
    docker.install(monkeypatch)
    with pytest.raises(deploy.Refused, match="not healthy"):
        deploy.deploy_hub(new)
    assert docker.running == "old" and _git("rev-parse", "HEAD") == old
    assert "rolled back" in capsys.readouterr().out
    docker.calls.clear()
    # A later commit that leaves the hub's sources alone is the same deploy.
    _git("reset", "-q", "--hard", new)
    Path("README").write_text("docs after the break\n")
    _git("commit", "-qam", "docs")
    later = _git("rev-parse", "HEAD")
    _git("reset", "-q", "--hard", old)
    with pytest.raises(deploy.Refused, match="not retried"):
        deploy.deploy_hub(later)
    assert docker.calls == []


def test_the_way_back_does_not_wait_for_the_marker(deploy, checkout, monkeypatch):
    old, new = checkout
    docker = _Docker(deploy, old, healthy_new=False)
    docker.install(monkeypatch)
    monkeypatch.setattr(deploy, "failed_marker", lambda part: Path("no/such/dir"))
    with pytest.raises(OSError):
        deploy.deploy_hub(new)
    assert docker.running == "old" and _git("rev-parse", "HEAD") == old


def test_a_hangup_unwinds_and_a_dead_terminal_does_not_stop_it(deploy, monkeypatch):
    caught = {}
    monkeypatch.setattr(deploy.bridge_deploy.signal, "signal",
                        lambda number, handler: caught.__setitem__(number, handler))
    deploy.bridge_deploy.catch_signals()
    with pytest.raises(KeyboardInterrupt):
        caught[signal.SIGHUP]()

    def gone(*args, **kwargs):
        raise OSError("terminal gone")

    monkeypatch.setattr("builtins.print", gone)
    deploy.say("still going")


def test_only_a_clean_main_of_this_repository_is_deployed(deploy, checkout, monkeypatch):
    _git("remote", "add", "origin", "https://github.com/someone/else")
    with pytest.raises(deploy.Refused, match="origin"):
        deploy.fetch()
    _git("remote", "set-url", "origin", "https://github.com/gald33/switchboard")
    _git("checkout", "-q", "-b", "other")
    with pytest.raises(deploy.Refused, match="not on main"):
        deploy.fetch()
    _git("checkout", "-q", "main")
    Path("README").write_text("edited\n")
    with pytest.raises(deploy.Refused, match="local changes"):
        deploy.fetch()
