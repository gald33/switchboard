"""One definition of the managed hub's token, and the two things that read it.

`deploy/host_deploy.py` starts the hub with `MANAGED_HUB_TOKEN`, and `ci.yml` announces
each run with it. Both pull the value out of `config.py` with the same
expression rather than restating it, because a second copy is a copy that can go stale:
CI carried a private one in `secrets.SWITCHBOARD_TOKEN`, the hub's token moved,
and the announce 401'd for a day inside a green build (#96).

A `sed` against source is not a thing the type checker or the test suite would
otherwise notice breaking. Reformatting the constant — quotes, a type
annotation, a line break — leaves both workflows extracting an empty string,
and the failure mode is silence in both: a hub that admits anyone, and a CI
job that announces nothing. So the extraction is pinned here, by running the
same expression the workflows run against the same file they read.
"""

from __future__ import annotations

import re
from pathlib import Path

from switchboard.config import MANAGED_HUB_TOKEN, MANAGED_HUB_URL

ROOT = Path(__file__).resolve().parent.parent
CI = ROOT / ".github" / "workflows" / "ci.yml"
DEPLOY = ROOT / "deploy" / "host_deploy.py"

#: The Python spelling of `sed -n 's/^MANAGED_HUB_TOKEN = "\\([^"]*\\)".*/\\1/p'`,
#: which is what CI runs; the deploy script matches the same line.
EXTRACT = re.compile(r'^MANAGED_HUB_TOKEN = "([^"]*)"', re.MULTILINE)


def _extracted() -> list[str]:
    return EXTRACT.findall((ROOT / "src" / "switchboard" / "config.py").read_text())


def test_the_workflows_sed_finds_the_token() -> None:
    assert _extracted() == [MANAGED_HUB_TOKEN]


def test_the_token_is_not_empty() -> None:
    # An empty match is the dangerous outcome, not a missing one: the deploy script
    # refuses it, but a hub started with no token admits every caller.
    assert MANAGED_HUB_TOKEN


def test_both_read_the_token_rather_than_restating_it() -> None:
    for path in (CI, DEPLOY):
        text = path.read_text()
        assert "MANAGED_HUB_TOKEN" in text, f"{path.name} should read the constant"
        assert MANAGED_HUB_TOKEN not in text, (
            f"{path.name} restates the token instead of reading it from config.py"
        )


def test_ci_does_not_carry_a_private_copy_of_the_token() -> None:
    # The regression itself: a secret here is a second value nobody compares
    # against the hub's, and it fails in a way no build reports. Matched as an
    # expression rather than a bare name so the comment explaining why the
    # secret went away does not count as the secret coming back.
    assert not re.search(r"\$\{\{\s*secrets\.SWITCHBOARD_TOKEN", CI.read_text())


def test_the_announce_reports_its_own_failure() -> None:
    text = CI.read_text()
    announce = text[text.index("register-switchboard:") :]
    assert "|| true" not in announce, (
        "a swallowed failure is how the announce broke unnoticed; report instead"
    )
    assert "::error" in announce or "::warning" in announce, (
        "a failure the run does not mention is the thing #96 was about"
    )


def test_the_announce_cannot_redden_a_pull_request() -> None:
    """It gates, but only where the hub going down is the maintainer's problem.

    This step used to be forbidden from exiting non-zero at all, which made it
    a check that could not fail: it warned and went green even when the client
    could not reach the hub. Now it asserts a real round trip and exits 1 when
    that round trip does not come home.

    The old rule was protecting something real, though. This is the only job
    that depends on a server somebody has to keep running, and a hub reboot
    turning a contributor's pull request red — for a reason that has nothing
    to do with their change — is how a team learns to ignore a red tick.

    So the gate moved rather than went away: on `main` it fails the run, and on
    a pull request it does not run at all.
    """
    text = CI.read_text()
    announce = text[text.index("register-switchboard:") :]
    assert "exit 1" in announce, "the round trip must be able to fail the run"
    assert "if: github.event_name != 'pull_request'" in announce, (
        "a hub outage must not be able to fail somebody's pull request"
    )


def test_ci_announces_to_the_hub_the_token_belongs_to() -> None:
    # The token is only meaningful paired with its hub; pointing this job at a
    # different URL would send the published token somewhere it means nothing.
    assert MANAGED_HUB_URL in CI.read_text()
