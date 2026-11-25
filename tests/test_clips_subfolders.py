"""Videos one folder down in the clips folder (clips/2025-2026/game1.mp4, a season folder) are games too.

Yesterday the dashboard could not open a game because its video sat in a season folder. Now
dash_common.video_files() looks one level down as well; the game id is still the file name without
its extension; two files with the same name keep the one in the clips folder itself and say so in
dash_common.clips_warnings(). Everything happens in a temp folder (monkeypatched config.CLIPS_DIR).
Run:  /home/gshar/venvs/hoops-tracker/bin/python -m pytest -q tests
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import config          # noqa: E402
import dash_common     # noqa: E402
import library         # noqa: E402


def video(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"not really a video, but a few bytes")
    return path


@pytest.fixture
def clips(tmp_path, monkeypatch):
    """A pretend project: PROJECT_ROOT/clips with one video at the top and a season folder with two more."""
    folder = tmp_path / "clips"
    folder.mkdir()
    monkeypatch.setattr(config, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(config, "CLIPS_DIR", folder)
    video(folder / "test.mp4")
    video(folder / "2025-2026" / "opponent-a.mp4")
    video(folder / "2025-2026" / "sampleton.MOV")
    video(folder / "2025-2026" / "notes.txt")                        # not a video: never listed
    video(folder / "2025-2026" / "deeper" / "too_deep.mp4")           # two levels down: not looked at
    video(folder / "_scratch" / "hidden.mp4")                         # "_" folders are not looked into
    return folder


def test_videos_one_folder_down_are_listed(clips):
    names = [dash_common.clip_name(path) for path in dash_common.video_files()]
    assert names == ["clips/2025-2026/opponent-a.mp4", "clips/2025-2026/sampleton.MOV", "clips/test.mp4"]
    assert dash_common.clips_warnings() == []


def test_game_id_is_the_file_stem_and_resolves_to_the_subfolder(clips):
    assert library.video_of("opponent-a") == "clips/2025-2026/opponent-a.mp4"
    assert library.video_of("sampleton") == "clips/2025-2026/sampleton.MOV"
    assert library.video_of("test") == "clips/test.mp4"
    assert library.video_of("too_deep") is None
    assert library.video_of("hidden") is None
    # the name the dashboard gives the video points at the real file
    assert config.video_path(library.video_of("opponent-a")).is_file()
    assert config.video_stem(library.video_of("opponent-a")) == "opponent-a"


def test_is_clip_video_accepts_one_folder_down_only(clips):
    assert dash_common.is_clip_video("clips/test.mp4")
    assert dash_common.is_clip_video("clips/2025-2026/opponent-a.mp4")
    assert not dash_common.is_clip_video("clips/2025-2026/deeper/too_deep.mp4")
    assert not dash_common.is_clip_video("clips/2025-2026/notes.txt")
    assert not dash_common.is_clip_video("clips/2025-2026/missing.mp4")
    assert dash_common.is_clip_video("clips/2025-2026/../test.mp4")       # the real path counts: this is clips/test.mp4
    assert not dash_common.is_clip_video("clips/2025-2026/../../clips.mp4")   # a path that leads out of the clips folder


def test_same_name_keeps_the_top_level_file_and_warns(clips):
    video(clips / "2025-2026" / "test.mp4")                            # the same name as clips/test.mp4
    listed = {path.stem: path for path in dash_common.video_files()}
    assert listed["test"] == clips / "test.mp4"                         # the one in the clips folder itself wins
    assert library.video_of("test") == "clips/test.mp4"
    assert len(dash_common.video_files()) == 3                          # not listed twice
    warnings = dash_common.clips_warnings()
    assert len(warnings) == 1
    assert "clips/2025-2026/test.mp4" in warnings[0] and "clips/test.mp4" in warnings[0]
    # the left-out file is not a game the browser may name
    assert not dash_common.is_clip_video("clips/2025-2026/test.mp4")
    assert dash_common.is_clip_video("clips/test.mp4")


def test_missing_clips_folder_is_an_empty_list(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(config, "CLIPS_DIR", tmp_path / "clips")       # does not exist
    assert dash_common.video_files() == []
    assert dash_common.clips_warnings() == []
