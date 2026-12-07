"""The code runs natively on Windows: nothing Linux-only is imported or read at module level, and with
config.ON_WINDOWS set the paths, messages, locks and the launcher come out the Windows way. The remaining
Linux-only lines (the WSL shortcut, /mnt conversions, the remount message) sit in branches that only run on
Linux, and this test lists the files they are allowed in.
Run:  python -m pytest -q tests/test_windows_native.py
"""
import re
import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parent.parent / "src"
sys.path.insert(0, str(SRC))
import config          # noqa: E402
import dash_common     # noqa: E402
import dashboard       # noqa: E402
import drive_link      # noqa: E402
import jersey_crops    # noqa: E402
import locks           # noqa: E402
import main            # noqa: E402

# Things that must be gone from the whole of src/: each one broke Windows outright.
GONE = ["import fcntl", "/proc/locks", '"/tmp/', "'/tmp/", "fcntl.flock"]
# Linux-only words that may still appear, and the only files they may appear in (branches that run on Linux only).
ALLOWED = {"wsl.exe": {"dashboard.py", "drive_link.py", "remount_drive.py"},
           "wslpath": {"dashboard.py"},
           "/mnt/": {"config.py", "dashboard.py", "dash_common.py", "drive_link.py", "jersey_crops.py", "main.py",
                     "remount_drive.py"},
           "drvfs": {"config.py", "dashboard.py", "drive_link.py", "remount_drive.py", "colab_worker.py"},
           "sudo": {"config.py", "drive_link.py", "remount_drive.py"},
           "cmd.exe": {"dashboard.py"},
           "os.readlink(": {"dashboard.py", "dash_common.py"},
           "signal.SIGHUP": {"dashboard.py"},
           # Popen ignores start_new_session on Windows (it only ever applied to Linux), so these are harmless there
           "start_new_session": {"dash_common.py", "detect_track.py", "tactical_view.py"}}


def source_files():
    return sorted(SRC.glob("*.py"))


@pytest.mark.parametrize("needle", GONE)
def test_nothing_linux_only_is_left_at_module_level(needle):
    found = [path.name for path in source_files() if needle in path.read_text(encoding="utf-8")]
    assert found == [], f"{needle!r} is back in {found}"


@pytest.mark.parametrize("needle", sorted(ALLOWED))
def test_linux_only_words_stay_in_their_linux_branches(needle):
    found = {path.name for path in source_files() if needle in path.read_text(encoding="utf-8")}
    assert found <= ALLOWED[needle], f"{needle!r} appeared in a new file: {sorted(found - ALLOWED[needle])}"


def test_lock_files_live_in_the_temp_folder_not_tmp():
    assert locks.LOCK_DIR.is_absolute()
    assert locks.HEAVY_LOCK.parent == locks.LOCK_DIR
    assert locks.video_lock_path("game1").name == "hoops-video-game1.lock"


@pytest.fixture
def on_windows(monkeypatch):
    monkeypatch.setattr(config, "ON_WINDOWS", True)


def test_the_help_text_fits_the_system_it_runs_on():
    # SD_CARD_HELP is chosen once, when config loads, for the system this very test runs on
    if sys.platform == "win32":
        assert "sudo" not in config.SD_CARD_HELP and "folders.json" in config.SD_CARD_HELP
    else:
        assert "README.md" in config.SD_CARD_HELP


def test_the_windows_launcher_runs_this_pythons_dashboard(on_windows, monkeypatch):
    monkeypatch.setattr(config, "PROJECT_ROOT", Path(r"C:\HoopsTracker") if sys.platform == "win32" else Path("/c/HoopsTracker"))
    text = dashboard.shortcut_text()
    assert "wsl.exe" not in text and "bash" not in text and "ATTACH_CARD" not in text
    assert sys.executable in text
    assert "src\\dashboard.py --open-browser" in text
    assert f"http://127.0.0.1:{dashboard.PORT}" in text
    assert dashboard.shortcut_path() == config.PROJECT_ROOT / "Start Hoops Tracker.bat"
    assert "Desktop" not in str(dashboard.shortcut_path())


def test_the_wsl_launcher_is_still_there_for_ubuntu(monkeypatch):
    monkeypatch.setattr(config, "ON_WINDOWS", False)
    monkeypatch.setattr(config, "DATA_DIR", Path("/home/someone/project/data"))
    text = dashboard.shortcut_text()
    assert "wsl.exe -d" in text and "src/dashboard.py --open-browser" in text


def test_a_drive_folder_typed_on_windows_is_kept_as_typed(on_windows, tmp_path):
    (tmp_path / "Hoops Tracker").mkdir()
    check = dash_common.check_drive_folder(f' "{tmp_path / "Hoops Tracker"}" ')
    assert check["ok"] and check["path"] == str(tmp_path / "Hoops Tracker")
    with pytest.raises(ValueError) as refused:
        dash_common.check_drive_folder("My Drive/Hoops Tracker")
    assert "G:\\My Drive\\Hoops Tracker" in str(refused.value) and "/mnt/" not in str(refused.value)
    assert jersey_crops.local_folder(r"D:\Downloads\x") == Path(r"D:\Downloads\x")


def test_windows_path_on_windows_is_the_real_path(on_windows, tmp_path):
    assert main.windows_path(tmp_path) == str(tmp_path.resolve())
    assert "wsl.localhost" not in main.windows_path(tmp_path)


def test_storage_info_on_windows_needs_no_links(on_windows, tmp_path, monkeypatch):
    root = tmp_path / "data-root"
    for name in ("clips", "models", "data", "outputs", "crops"):
        (root / name).mkdir(parents=True)
    monkeypatch.setattr(config, "DATA_ROOT", root)
    for name in ("CLIPS_DIR", "MODELS_DIR", "DATA_DIR", "OUTPUTS_DIR", "CROPS_DIR"):
        monkeypatch.setattr(config, name, root / name[:-4].lower())
    info = dash_common.storage_info()
    assert info["attached"] is True and info["folder"] == str(root.resolve())
    assert info["videos"] == str((root / "clips").resolve()) and info["videos_ok"] is True
    assert info["total"] is None or info["total"] > 0


def test_the_missing_folder_card_on_windows_points_at_settings(on_windows, tmp_path, monkeypatch):
    for name in ("CLIPS_DIR", "MODELS_DIR", "DATA_DIR", "OUTPUTS_DIR", "CROPS_DIR"):
        monkeypatch.setattr(config, name, tmp_path / name[:-4].lower())
    (tmp_path / "clips").mkdir()
    page = dashboard.missing_card_page()
    assert "models" in page and "Settings &gt; Storage" in page
    assert "links have to be made" not in page
    assert str(tmp_path / "models") in page.replace("&#x27;", "'")
