"""Coordinate an optional login service and interactive clients of the same user."""
import errno
import logging
import os
import sys
import time
from contextlib import contextmanager
from pathlib import Path

from . import transport
from .display import Display

LOG = logging.getLogger(__name__)


def state_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ["LOCALAPPDATA"])
    else:
        base = Path(os.getenv("XDG_STATE_HOME") or Path.home() / ".local/state")
        if not base.is_absolute():
            base = Path.home() / ".local/state"
    directory = base / "panorama-se"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    return directory


@contextmanager
def lock(name: str):
    """Closing the file releases the OS lock, including after process death."""
    with (state_dir() / (name + ".lock")).open("a+b") as handle:
        try:
            if sys.platform == "win32":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            if error.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                raise
            yield False
        else:
            yield True


def busy(name: str) -> bool:
    with lock(name) as acquired:
        return not acquired


@contextmanager
def foreground():
    with lock("foreground") as acquired:
        if not acquired:
            raise OSError("Close the other active panorama-se command first")
        deadline = time.monotonic() + 10
        while busy("usb"):
            if time.monotonic() > deadline:
                raise TimeoutError("Background process did not release USB")
            time.sleep(0.1)
        yield


def serve() -> None:
    """Reconnect without replaying uploads or configuration writes."""
    stop = state_dir() / "stop"
    with lock("service") as first:
        if not first:
            raise OSError("The login service is already running")
        stop.unlink(missing_ok=True)
        while not stop.exists():
            if busy("foreground"):
                time.sleep(0.25)
                continue
            try:
                with lock("usb") as acquired:
                    if not acquired or busy("foreground"):
                        continue
                    with transport.connect() as io:
                        display = Display(io)
                        display.begin()
                        display.activate()
                        LOG.info("Keeping display active")
                        display.hold(lambda: stop.exists() or busy("foreground"))
            except (OSError, ValueError) as error:
                LOG.warning("Waiting for display: %s", error)
                time.sleep(4)
