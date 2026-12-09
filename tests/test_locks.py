"""The file locks (src/locks.py) behave the same on Linux and Windows: one holder at a time, a second program
sees the lock as held, a lock let go (or a program that ended) frees it, and the dashboard's running_videos()
finds the videos being worked on from the lock files alone. Everything happens in a temp folder.
Run:  python -m pytest -q tests/test_locks.py
"""
import subprocess
import sys
import time
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parent.parent / "src"
sys.path.insert(0, str(SRC))
import config          # noqa: E402
import locks           # noqa: E402
import dash_common     # noqa: E402


@pytest.fixture
def lock_dir(tmp_path, monkeypatch):
    folder = tmp_path / "locks"
    folder.mkdir()
    monkeypatch.setattr(locks, "LOCK_DIR", folder)
    monkeypatch.setattr(locks, "HEAVY_LOCK", folder / "hoops-heavy.lock")
    monkeypatch.setattr(config, "_video_locks", {})
    return folder


def test_a_held_lock_is_seen_as_held_until_it_is_let_go(lock_dir):
    path = lock_dir / "one.lock"
    assert locks.is_held(path) is False
    held = locks.acquire(path, wait=False)
    assert held is not None
    assert locks.is_held(path) is True
    assert locks.acquire(path, wait=False) is None          # a second try in the same program does not get it
    held.release()
    assert locks.is_held(path) is False
    held.release()                                          # twice is harmless


def test_with_block_lets_the_lock_go_at_the_end(lock_dir):
    path = lock_dir / "labels.lock"
    with locks.acquire(path):
        assert locks.is_held(path) is True
    assert locks.is_held(path) is False


def test_lock_video_stops_when_another_program_has_the_video(lock_dir):
    other = locks.acquire(locks.video_lock_path("game1"), wait=False)
    with pytest.raises(SystemExit) as stopped:
        config.lock_video("clips/game1.mp4")
    assert "Another run on clips/game1.mp4" in str(stopped.value)
    other.release()
    config.lock_video("clips/game1.mp4")
    config.lock_video("clips/game1.mp4")                    # asking twice in one program is harmless
    assert dash_common.running_videos() == ["game1"]
    config._video_locks["game1"].release()
    assert dash_common.running_videos() == []


def test_running_videos_ignores_files_left_behind(lock_dir):
    (lock_dir / "hoops-video-old.lock").write_text("", encoding="utf-8")
    (lock_dir / "hoops-video-older.lock").write_text("", encoding="utf-8")
    assert dash_common.running_videos() == []


HOLDER = """
import sys, time
sys.path.insert(0, sys.argv[1])
import locks
held = locks.acquire(sys.argv[2], wait=False)
print("held" if held else "busy", flush=True)
time.sleep(60)
"""


def test_a_second_program_sees_the_lock_and_frees_it_when_it_ends(lock_dir):
    path = locks.video_lock_path("game2")
    holder = subprocess.Popen([sys.executable, "-c", HOLDER, str(SRC), str(path)],
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        assert holder.stdout.readline().strip() == "held"
        assert locks.is_held(path) is True
        assert locks.acquire(path, wait=False) is None
        assert dash_common.running_videos() == ["game2"]
    finally:
        holder.kill()
        holder.wait(timeout=20)
    for _ in range(50):                                     # the operating system lets the lock go with the program
        if not locks.is_held(path):
            break
        time.sleep(0.1)
    assert locks.is_held(path) is False
    assert dash_common.running_videos() == []
