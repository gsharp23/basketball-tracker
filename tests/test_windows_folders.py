"""folders.json names where the data is kept: one plain data root (Windows: <project>/data-root by default) and,
when the game videos are on another drive, a separate videos folder. Nothing here touches the real folders.
Run:  python -m pytest -q tests/test_windows_folders.py
"""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import config          # noqa: E402
import main            # noqa: E402
import api_settings    # noqa: E402
from fastapi import HTTPException   # noqa: E402


@pytest.fixture
def folders_file(tmp_path, monkeypatch):
    file = tmp_path / "folders.json"
    monkeypatch.setattr(config, "FOLDERS_FILE", file)
    return file


def test_without_folders_json_windows_uses_data_root_and_linux_the_project_links(folders_file, monkeypatch):
    monkeypatch.setattr(config, "ON_WINDOWS", True)
    folders = config.data_folders()
    assert folders["root"] == config.PROJECT_ROOT / "data-root"
    assert folders["clips"] == folders["root"] / "clips"
    assert folders["data"] == folders["root"] / "data"
    monkeypatch.setattr(config, "ON_WINDOWS", False)
    assert config.data_folders()["root"] == config.PROJECT_ROOT
    assert config.data_folders()["models"] == config.PROJECT_ROOT / "models"


def test_folders_json_names_the_root_and_a_separate_videos_folder(folders_file, tmp_path):
    root, videos = tmp_path / "root", tmp_path / "videos"
    folders_file.write_text(json.dumps({"data_root": str(root), "videos": str(videos)}), encoding="utf-8")
    folders = config.data_folders()
    assert folders["root"] == root and folders["clips"] == videos
    assert folders["outputs"] == root / "outputs" and folders["crops"] == root / "crops"
    # only the root named: the videos sit inside it
    folders_file.write_text(json.dumps({"data_root": str(root)}), encoding="utf-8")
    assert config.data_folders()["clips"] == root / "clips"


def test_a_damaged_or_odd_folders_json_means_the_defaults(folders_file, monkeypatch):
    monkeypatch.setattr(config, "ON_WINDOWS", True)
    folders_file.write_text("{not json", encoding="utf-8")
    assert config.read_folders() == {}
    assert config.data_folders()["root"] == config.PROJECT_ROOT / "data-root"
    folders_file.write_text("[1, 2]", encoding="utf-8")
    assert config.read_folders() == {}


def test_video_path_points_into_the_videos_folder_wherever_it_is(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CLIPS_DIR", tmp_path / "videos")
    assert config.video_path("clips/test.mp4") == tmp_path / "videos" / "test.mp4"
    assert config.video_path("clips/2025-2026/game.mp4") == tmp_path / "videos" / "2025-2026" / "game.mp4"
    absolute = tmp_path / "somewhere" / "game.mp4"
    assert config.video_path(str(absolute)) == absolute
    assert config.video_path("other/x.mp4") == config.PROJECT_ROOT / "other" / "x.mp4"


def test_ensure_data_folders_makes_an_empty_root_but_never_a_videos_drive(tmp_path, monkeypatch):
    root, videos = tmp_path / "root", tmp_path / "elsewhere" / "videos"
    monkeypatch.setattr(config, "ON_WINDOWS", True)
    monkeypatch.setattr(config, "DATA_ROOT", root)
    for name in ("MODELS_DIR", "DATA_DIR", "OUTPUTS_DIR", "CROPS_DIR"):
        monkeypatch.setattr(config, name, root / name[:-4].lower())
    monkeypatch.setattr(config, "CLIPS_DIR", videos)
    config.ensure_data_folders()
    assert (root / "models").is_dir() and (root / "data").is_dir() and (root / "outputs").is_dir() and (root / "crops").is_dir()
    assert not videos.exists()
    # a videos folder inside the root is made with the rest
    monkeypatch.setattr(config, "CLIPS_DIR", root / "clips")
    config.ensure_data_folders()
    assert (root / "clips").is_dir()


def test_ensure_data_folders_does_nothing_on_linux(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "ON_WINDOWS", False)
    monkeypatch.setattr(config, "DATA_ROOT", tmp_path / "root")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "root" / "data")
    config.ensure_data_folders()
    assert not (tmp_path / "root").exists()


def test_windows_path_on_windows_is_the_path_itself(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "ON_WINDOWS", True)
    assert main.windows_path(tmp_path / "x.mp4") == str((tmp_path / "x.mp4").resolve())


def test_folders_api_saves_what_was_typed_and_refuses_bad_paths(folders_file, tmp_path, monkeypatch):
    root, videos = tmp_path / "root", tmp_path / "videos"
    videos.mkdir()
    reply = api_settings.save_folders({"data_root": str(root), "videos": str(videos)})
    assert json.loads(folders_file.read_text(encoding="utf-8")) == {"data_root": str(root), "videos": str(videos)}
    assert reply["data_root"] == str(root) and reply["videos"] == str(videos)
    assert reply["data_root_ok"] is False and reply["videos_ok"] is True     # the root is made at the next start
    assert reply["restart_needed"] is True and "start it again" in reply["message"]
    with pytest.raises(HTTPException) as refused:
        api_settings.save_folders({"data_root": "data-root"})
    assert refused.value.status_code == 400
    with pytest.raises(HTTPException) as refused:
        api_settings.save_folders({"videos": str(tmp_path / "not-there")})
    assert refused.value.status_code == 400
    # empty values mean the defaults
    api_settings.save_folders({"data_root": "", "videos": ""})
    assert json.loads(folders_file.read_text(encoding="utf-8")) == {}
    info = api_settings.folders_info()
    assert info["data_root"] == str(config.default_data_root())
