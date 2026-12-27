"""One parked listener per agent, room and set of channels, on one machine.

Nothing used to stop an agent arming `listen` twice. A second one is not
harmless: both wake the session for the same message, and both write one
heartbeat key (`listener/<agent_id>`), so the first to exit deletes the
heartbeat of the one still parked and the roster says nobody is listening.

The claim is an exclusive `flock` held for the life of the listener, so the
operating system drops it however the process ends. A heartbeat could not do
this job: it outlives a killed listener by up to its TTL, and refusing on it
would leave an agent unreachable for that long.

It is a claim on this machine only. A listener in another container is not
seen, and one in a container that has died can never block a new one.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import signal
import socket
import tempfile
import time
from collections.abc import Iterable
from pathlib import Path
from typing import IO, Any

#: How long `replace` waits for the listener it stopped to let go.
_REPLACE_WAIT = 5.0


class AlreadyParked(Exception):
    """This agent already has a listener here. `holder` is what it recorded."""

    def __init__(self, holder: dict[str, Any], why: str = "") -> None:
        super().__init__(why or "already parked")
        self.holder = holder
        self.why = why


def seat_path(url: str, workspace: str, agent_id: str,
              channels: Iterable[str] | None) -> Path:
    """The file whose lock is this listener's seat.

    Not in the key: `--until` and `--type`, which say how long and how
    selectively to wait rather than for what. A plain listener left running
    beside a do-not-disturb one would wake the session for everything.
    """
    key = json.dumps([url.rstrip("/"), workspace, agent_id, sorted(set(channels or ()))])
    tag = hashlib.sha256(key.encode("utf-8", "replace")).hexdigest()[:16]
    base = os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir()
    # Not beside the signer's sockets: nothing in that directory holds data,
    # and a test says so.
    return Path(base) / "switchboard" / "listen" / f"{tag}.lock"


class Seat:
    """The claim. A context manager: released on exit, or with the process."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._file: IO[str] | None = None
        #: The pid `take(replace=True)` stopped, for the caller to report.
        self.replaced: int | None = None

    def take(self, *, until: float | None = None, replace: bool = False) -> bool:
        """Claim the seat, or raise `AlreadyParked`.

        False where this platform or filesystem cannot lock: a listener with
        no guard is better than no listener.
        """
        try:
            import fcntl

            self.path.parent.mkdir(parents=True, exist_ok=True)
            os.chmod(self.path.parent, 0o700)
            file = open(self.path, "a+", encoding="utf-8")  # noqa: SIM115 - held
        except (OSError, ImportError):
            return False

        def locked() -> bool:
            try:
                fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return False
            return True

        try:
            if not locked():
                holder = _read(file)
                if not replace:
                    raise AlreadyParked(holder)
                self.replaced = _stop(holder)
                give_up = time.monotonic() + _REPLACE_WAIT
                while not locked():
                    if time.monotonic() > give_up:
                        raise AlreadyParked(holder, "it did not stop when asked")
                    time.sleep(0.05)
            file.seek(0)
            file.truncate()
            json.dump({"pid": os.getpid(), "host": socket.gethostname(),
                       "since": time.time(), "until": until}, file)
            file.flush()
        except AlreadyParked:
            file.close()
            raise
        except OSError:
            # A filesystem that cannot flock, or is full.
            file.close()
            return False
        self._file = file
        return True

    def __enter__(self) -> Seat:
        return self

    def __exit__(self, *_: object) -> None:
        if self._file is not None:
            # The file stays: unlinking it would let two listeners hold locks
            # on two different files of the same name.
            with contextlib.suppress(OSError):
                self._file.close()
            self._file = None


def _read(file: IO[str]) -> dict[str, Any]:
    try:
        file.seek(0)
        found = json.loads(file.read())
    except (OSError, ValueError):
        return {}                       # taken a moment ago, not yet written
    return found if isinstance(found, dict) else {}


def _stop(holder: dict[str, Any]) -> int | None:
    """Ask the recorded listener to end. Only ever called while its lock is held."""
    pid = holder.get("pid")
    if not isinstance(pid, int) or pid <= 1:
        raise AlreadyParked(holder, "it has not said which process it is")
    if holder.get("host") != socket.gethostname():
        # A pid from another container sharing this directory names some
        # other process here.
        raise AlreadyParked(holder, "it runs on another host")
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        return None
    except PermissionError:
        raise AlreadyParked(holder, "it belongs to another user") from None
    return pid
