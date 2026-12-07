"""When a Windows drive letter dies, Path.is_dir() raises OSError (errno 19, No such device)
instead of returning False. The Home page then showed "Internal Server Error" instead of the
card that names the missing folder. folder_reachable() treats that as unreachable, and
missing_card_page() still builds the card.
Run:  /home/gshar/venvs/hoops-tracker/bin/python -m pytest -q tests/test_missing_card.py
"""
import errno
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import config          # noqa: E402
import dash_common     # noqa: E402
import dashboard       # noqa: E402


@pytest.fixture
def five_folders(tmp_path, monkeypatch):
    """The five data folders, all present, with clips a symlink the way the laptop keeps it."""
    folders = {}
    for name in ("clips", "models", "data", "outputs", "crops"):
        folder = tmp_path / name
        if name == "clips":
            target = tmp_path / "hoops-videos"
            target.mkdir()
            try:
                folder.symlink_to(target)
            except OSError:            # Windows: making a link needs a privilege most accounts lack; a plain folder will do
                folder.mkdir()
        else:
            folder.mkdir()
        folders[name] = folder
    monkeypatch.setattr(config, "CLIPS_DIR", folders["clips"])
    monkeypatch.setattr(config, "MODELS_DIR", folders["models"])
    monkeypatch.setattr(config, "DATA_DIR", folders["data"])
    monkeypatch.setattr(config, "OUTPUTS_DIR", folders["outputs"])
    monkeypatch.setattr(config, "CROPS_DIR", folders["crops"])
    return folders


def _make_clips_dead(clips, monkeypatch):
    """Path.is_dir() raises OSError(ENODEV) for the clips folder only, like a stale /mnt/e."""
    original = Path.is_dir

    def wrapped(self, *args, **kwargs):
        if Path(self) == clips:
            raise OSError(errno.ENODEV, "No such device", str(self))
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Path, "is_dir", wrapped)


def test_folder_reachable_is_true_for_a_real_directory(tmp_path):
    folder = tmp_path / "data"
    folder.mkdir()
    assert dash_common.folder_reachable(folder) is True
    assert dash_common.folder_reachable(tmp_path / "missing") is False


def test_folder_reachable_treats_no_such_device_as_unreachable(five_folders, monkeypatch):
    clips = five_folders["clips"]
    assert dash_common.folder_reachable(clips) is True
    _make_clips_dead(clips, monkeypatch)
    assert dash_common.folder_reachable(clips) is False
    assert dash_common.sd_card_ok() is False
    assert dash_common.folder_reachable(five_folders["data"]) is True


def test_missing_card_page_names_clips_instead_of_raising(five_folders, monkeypatch):
    _make_clips_dead(five_folders["clips"], monkeypatch)
    page = dashboard.missing_card_page()
    assert "A data folder was not found" in page
    assert "clips" in page
    assert "this one" in page
    # the other four folders are still reachable, so they stay off the list
    assert "models" not in page.split("now:")[1].split("</p>")[0]


def test_home_page_is_the_card_not_internal_server_error(five_folders, monkeypatch):
    _make_clips_dead(five_folders["clips"], monkeypatch)
    from fastapi.testclient import TestClient
    # own_pages_only only answers 127.0.0.1 / localhost; TestClient defaults to "testserver".
    client = TestClient(dashboard.app, base_url="http://127.0.0.1", raise_server_exceptions=False)
    response = client.get("/")
    assert response.status_code == 503
    assert "A data folder was not found" in response.text
    assert "clips" in response.text
    assert response.text.strip() != "Internal Server Error"
    api = client.get("/api/pipeline")
    assert api.status_code == 503
    assert "cannot be reached" in api.json()["detail"]