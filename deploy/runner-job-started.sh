#!/usr/bin/env bash
# Job-started hook for the self-hosted runner: only a push to main, or a run
# started by hand on main, of this repository goes ahead. See
# docs/deployment.md, "Limiting what the runner runs".
#
# Install a copy on the host, outside the runner's directory and any checkout.
# Uses shell builtins only. UNTESTED on a real runner: see the docs before
# relying on it.
if [[ ${GITHUB_REPOSITORY-} == gald33/switchboard && ${GITHUB_REF-} == refs/heads/main ]]; then
  case ${GITHUB_EVENT_NAME-} in
    push | workflow_dispatch) exit 0 ;;
  esac
fi

echo "Refused: this runner takes pushes and manual runs on main only."
# Failing is not enough: stop the runner's worker, our parent, so that nothing
# later in the job runs.
kill -KILL "$PPID"
exit 1
