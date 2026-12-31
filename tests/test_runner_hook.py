"""The self-hosted runner's job-started hook."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parents[1] / "deploy" / "runner-job-started.sh"
ALLOWED = {"GITHUB_REPOSITORY": "gald33/switchboard", "GITHUB_REF": "refs/heads/main",
           "GITHUB_EVENT_NAME": "push"}

pytestmark = pytest.mark.skipif(sys.platform == "win32" or not shutil.which("bash"),
                                reason="needs bash and signals")


def _run(env: dict) -> subprocess.CompletedProcess:
    """Run the hook as the runner does, under a parent standing in for its worker."""
    worker = 'bash --noprofile --norc -e -o pipefail "$0"; echo "worker carried on $?"'
    return subprocess.run(["bash", "-c", worker, str(HOOK)], env={"PATH": "/usr/bin:/bin", **env},
                          capture_output=True, text=True, timeout=30)


@pytest.mark.parametrize("event", ["push", "workflow_dispatch"])
def test_main_goes_ahead(event):
    done = _run({**ALLOWED, "GITHUB_EVENT_NAME": event})
    assert done.stdout == "worker carried on 0\n"


@pytest.mark.parametrize("change", [
    {"GITHUB_EVENT_NAME": "pull_request", "GITHUB_REF": "refs/pull/1/merge"},
    {"GITHUB_EVENT_NAME": "pull_request_target"},
    {"GITHUB_EVENT_NAME": "schedule"},
    {"GITHUB_REF": "refs/heads/other"},
    {"GITHUB_REF": "refs/tags/v1"},
    {"GITHUB_REPOSITORY": "someone/switchboard"},
    {"GITHUB_REF": ""},
])
def test_anything_else_stops_the_worker(change):
    done = _run({**ALLOWED, **change})
    assert done.returncode == -9
    assert "Refused" in done.stdout and "carried on" not in done.stdout


def test_no_variables_at_all_is_refused():
    assert _run({}).returncode == -9
