#!/usr/bin/env bash
# Job-started hook for the self-hosted runner: only a push to main, or a run
# started by hand on main, of this repository goes ahead. See
# docs/deployment.md, "Limiting what the runner runs".
#
# Install a copy on the host, outside the runner's directory and any checkout.
# Uses shell builtins only, and reads only variables the runner sets itself.
if [[ ${GITHUB_REPOSITORY-} == gald33/switchboard && ${GITHUB_REF-} == refs/heads/main ]]; then
  case ${GITHUB_EVENT_NAME-} in
    push | workflow_dispatch) exit 0 ;;
  esac
fi

echo "Refused: this runner takes pushes and manual runs on main only."
# A failing hook fails the job but still lets steps marked `if: always()` run,
# so stop the process that would run them: the runner's worker, our parent.
kill -KILL "$PPID"
exit 1
