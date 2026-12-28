"""The hub deploy's preflight, and that its public log carries no hub log lines."""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("hub_preflight",
                                               ROOT / "deploy" / "hub_preflight.py")
hub_preflight = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hub_preflight)


def _host(directory, **env):
    running = {"SWITCHBOARD_TOKEN": "old", "SWITCHBOARD_DB": "/data/s.db", **env}
    container = {
        "State": {"Running": True},
        "Config": {"Env": [f"{k}={v}" for k, v in running.items()], "Labels": {
            "com.docker.compose.project": "switchboard",
            "com.docker.compose.service": "switchboard",
            "com.docker.compose.project.working_dir": str(directory)}},
        "Mounts": [{"Type": "volume", "Destination": "/data", "Name": "switchboard_data"}],
    }
    config = {"name": "switchboard", "volumes": {"data": {"name": "switchboard_data"}},
              "services": {"switchboard": {
                  "environment": {"SWITCHBOARD_TOKEN": "new",
                                  "SWITCHBOARD_DB": "/data/s.db"},
                  "volumes": [{"type": "volume", "source": "data", "target": "/data"}]}}}
    return container, {"Config": {"Env": []}}, config


def test_the_checkout_that_serves_the_hub_passes_with_a_new_token(tmp_path):
    assert hub_preflight.problems(*_host(tmp_path), str(tmp_path)) == []


def test_another_checkout_or_env_is_refused_without_values(tmp_path):
    assert hub_preflight.problems(*_host(tmp_path / "other"), str(tmp_path))
    found = hub_preflight.problems(*_host(tmp_path, SWITCHBOARD_DB="hunter2"),
                                   str(tmp_path))
    assert "SWITCHBOARD_DB" in found[0] and "hunter2" not in found[0]


def test_hub_log_lines_stay_out_of_the_workflow_log():
    workflow = (ROOT / ".github" / "workflows" / "deploy.yml").read_text()
    assert "export -f docker" in workflow and "set -o pipefail" in workflow
    assert "| sed -u '/HTTP\\/[0-9]/d'" in workflow
    assert "docker logs" not in (ROOT / "scripts" / "deploy.sh").read_text()
