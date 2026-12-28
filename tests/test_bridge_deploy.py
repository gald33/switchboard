"""The parts of deploy/bridge_deploy.py that need no Docker."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("bridge_deploy",
                                               ROOT / "deploy" / "bridge_deploy.py")
bridge_deploy = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bridge_deploy)

DIGEST = "ghcr.io/gald33/switchboard-bridge@sha256:" + "a" * 64


def test_the_committed_pin_is_a_digest_and_a_commit():
    image, commit = bridge_deploy.parse_pin((ROOT / "deploy" / "bridge-image.env").read_text())
    assert image.startswith(bridge_deploy.REPOSITORY + "@sha256:") and len(commit) == 40


@pytest.mark.parametrize("image", [
    "ghcr.io/gald33/switchboard-bridge:latest",
    "ghcr.io/somebody/else@sha256:" + "a" * 64,
])
def test_only_this_repository_by_digest(image):
    with pytest.raises(bridge_deploy.Refused):
        bridge_deploy.parse_pin(f"BRIDGE_IMAGE={image}\nBRIDGE_COMMIT={'b' * 40}\n")


def test_only_the_image_line_of_env_changes():
    before = "A=1\nexport BRIDGE_IMAGE=old\nSEAL=x y\nBRIDGE_IMAGE = older"
    assert bridge_deploy.set_image(before, DIGEST) == (
        f"A=1\nSEAL=x y\nBRIDGE_IMAGE={DIGEST}\n")


def test_variables_that_would_change_are_named_without_values():
    image_env = {"PATH": "/bin"}
    running = {"PATH": "/bin", "A": "1", "B": "old", "C": "$x", "GONE": "v"}
    wanted = {"A": "1", "B": "new", "C": "$$x"}
    assert bridge_deploy.differing(wanted, running, image_env) == ["B", "GONE"]


def test_the_workflow_runs_only_for_main():
    text = (ROOT / ".github" / "workflows" / "deploy-bridge.yml").read_text()
    triggers = text.split("\non:\n")[1].split("\nconcurrency:")[0]
    assert "pull_request" not in triggers
    assert "branches:\n      - main" in triggers
    assert "if: github.ref == 'refs/heads/main'" in text


class _Host:
    """Enough of a host to reach the cutover and come back."""

    def __init__(self, directory):
        self.directory, self.env_file = directory, directory / ".env"
        self.env_file.write_bytes(b"SEAL=secret\n")
        self.container = {"Config": {"Env": []}}
        self.started = []

    def image(self, reference):
        return {"Id": "new", "Config": {"Env": ["SWITCHBOARD_BUILD_COMMIT=" + "c" * 40]}}

    def public_commit(self):
        return True, "b" * 40

    def up(self):
        self.started.append(self.env_file.read_bytes())


@pytest.mark.parametrize("public_ok", [True, False])
def test_the_cutover_is_undone_if_the_public_address_stops_answering(
        tmp_path, monkeypatch, public_ok):
    monkeypatch.setattr(bridge_deploy, "preflight",
                        lambda host, target: ({"commit": "b" * 40}, "old", "old-ref"))
    monkeypatch.setattr(bridge_deploy, "run", lambda *a, **k: "")
    monkeypatch.setattr(bridge_deploy, "healthy", lambda *a: None)
    monkeypatch.setattr(bridge_deploy, "public_healthy", lambda *a: public_ok)
    monkeypatch.setattr(bridge_deploy.signal, "signal", lambda *a: None)
    host = _Host(tmp_path)
    for _ in range(2):
        if public_ok:
            bridge_deploy.deploy(host, DIGEST, "c" * 40)
        else:
            with pytest.raises(bridge_deploy.Refused):
                bridge_deploy.deploy(host, DIGEST, "c" * 40)
    assert [p.name for p in tmp_path.glob(".env.bak*")] == [".env.bak.bridge"]
    assert host.env_file.read_bytes().startswith(b"SEAL=secret\n")
    assert (b"BRIDGE_IMAGE" in host.env_file.read_bytes()) is public_ok


def test_the_public_check_names_itself(monkeypatch):
    seen = []

    def urlopen(request, timeout):
        seen.append(request.get_header("User-agent"))
        raise OSError

    monkeypatch.setattr(bridge_deploy.urllib.request, "urlopen", urlopen)
    host = bridge_deploy.Host.__new__(bridge_deploy.Host)
    host.container = {"Config": {"Env": ["SWITCHBOARD_BRIDGE_URL=https://bridge.example"]}}
    assert host.public_commit() == (False, None)
    assert seen == ["switchboard-bridge-deploy"]
