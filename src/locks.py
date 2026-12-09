"""The file locks the programs hold, the same way on Linux and on Windows (the filelock package).

    LOCK_DIR               the folder the lock files are in: the computer's temp folder (HOOPS_LOCK_DIR overrides)
    HEAVY_LOCK             the lock for "one program loads a model at a time on this laptop"
    video_lock_path(stem)  the lock for one video: main.py and the long stages hold it while they work
    acquire(path, wait)    hold the lock at `path`; None when wait=False and someone else holds it
    is_held(path)          True when some program holds the lock at `path` (looked at, never kept)

A held lock is let go when release() is called, at the end of a `with` block, or when the program ends, however
it ends (the operating system drops it with the program). On Linux the lock is the same flock(2) the `flock`
command uses, so a job started from a terminal with `flock <lock file> ...` waits for it too.
"""
import os
import tempfile
from pathlib import Path

from filelock import FileLock, Timeout

LOCK_DIR = Path(os.environ.get("HOOPS_LOCK_DIR") or tempfile.gettempdir())
HEAVY_LOCK = LOCK_DIR / "hoops-heavy.lock"
VIDEO_LOCK_PREFIX = "hoops-video-"


def video_lock_path(stem):
    """The lock file for one video, by its name without the extension ("game1")."""
    return LOCK_DIR / f"{VIDEO_LOCK_PREFIX}{stem}.lock"


class Held:
    """A lock this program holds. Keep it (the lock lasts as long as the program) or use it as `with`."""

    def __init__(self, lock):
        self._lock = lock

    def __enter__(self):
        return self

    def __exit__(self, *problem):
        self.release()

    def release(self):
        """Let the lock go. Harmless when it was let go already."""
        if self._lock is not None:
            self._lock.release(force=True)
            self._lock = None


def _fresh(path):
    # A lock object of its own each time: two objects on one file in one program do conflict, like two programs
    # would, so is_held() tells the truth even about a lock this very program holds.
    return FileLock(str(path), is_singleton=False, thread_local=False)


def acquire(path, wait=True):
    """Hold the lock at `path`. With wait=False, return None at once when another program holds it."""
    lock = _fresh(path)
    try:
        lock.acquire(timeout=-1 if wait else 0)
    except Timeout:
        return None
    return Held(lock)


def is_held(path):
    """True when some program holds the lock at `path`. The lock is tried and let go at once, never kept."""
    lock = _fresh(path)
    try:
        lock.acquire(timeout=0)
    except Timeout:
        return True
    lock.release(force=True)
    return False
