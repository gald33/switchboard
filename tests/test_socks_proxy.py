"""Starting up where `ALL_PROXY` names a SOCKS proxy.

httpx reads the proxy while a client is being built and imports its SOCKS
support then, so without the `socks` extra the command died with an ImportError
before it did anything.
"""

from __future__ import annotations

import os
import subprocess
import sys

import pytest


@pytest.mark.parametrize("variable", ["ALL_PROXY", "all_proxy"])
def test_the_cli_starts_with_a_socks_proxy_set(tmp_path, variable):
    env = {k: v for k, v in os.environ.items() if not k.lower().endswith("_proxy")}
    env.update({variable: "socks5://127.0.0.1:1", "HOME": str(tmp_path)})
    run = subprocess.run(
        [sys.executable, "-m", "switchboard.cli", "--url", "http://hub.invalid",
         "--workspace", "w", "agents"],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60)
    # No proxy is listening, so it fails: as a command that could not reach its
    # hub, not as a crash on the way up.
    assert run.returncode != 0
    assert "Traceback" not in run.stderr and "ImportError" not in run.stderr, run.stderr
