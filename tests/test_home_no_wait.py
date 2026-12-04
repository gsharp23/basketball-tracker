"""Item 4: Home never waits on the clips drive. downloader.link_new_videos (which reads the clips folder, on a drive
that may be asleep or unplugged) runs only in the minute sweep and on Refresh in Settings > Add a game, never inside
pipeline.home(). Home says when the folder was last looked at once that is more than 2 minutes ago.
Everything happens in a temp folder (the pretend laptop of test_colab_gate)."""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from test_colab_gate import scratch   # noqa: E402,F401

import api_pipeline    # noqa: E402
import config          # noqa: E402
import downloader      # noqa: E402
import pipeline        # noqa: E402

WEB = Path(__file__).resolve().parent.parent / "web"


def test_home_answers_at_once_with_no_clips_folder_and_never_links(scratch, monkeypatch, tmp_path):
    monkeypatch.setattr(downloader, "_jobs", {})
    monkeypatch.setattr(config, "CLIPS_DIR", tmp_path / "no-such-drive" / "hoops-videos")
    called = []
    monkeypatch.setattr(downloader, "link_new_videos", lambda: called.append(1) or [])
    downloader.forget_index()
    started = time.monotonic()
    reply = pipeline.home()
    assert time.monotonic() - started < 1.0
    assert called == []
    assert "clips_checked" in reply


def test_the_last_look_is_kept_and_goes_stale(scratch, monkeypatch):
    monkeypatch.setattr(downloader, "_checked_at", None)
    assert downloader.checked() == {"seconds_ago": None, "stale": True, "words": "Clips folder not checked yet"}
    downloader.link_new_videos()                    # the clips folder of the pretend laptop is there
    now = downloader.checked()
    assert now["stale"] is False and now["words"] == "Clips folder last checked just now"
    monkeypatch.setattr(downloader, "_checked_at", time.time() - 3 * 60)
    old = downloader.checked()
    assert old["stale"] is True and old["words"] == "Clips folder last checked 3 min ago"


def test_a_missing_folder_does_not_count_as_a_look(scratch, monkeypatch, tmp_path):
    monkeypatch.setattr(downloader, "_checked_at", None)
    monkeypatch.setattr(config, "CLIPS_DIR", tmp_path / "unplugged")
    downloader.link_new_videos()
    assert downloader.checked()["seconds_ago"] is None


def test_refresh_in_settings_links_the_clips(scratch, monkeypatch):
    called = []
    monkeypatch.setattr(downloader, "link_new_videos", lambda: called.append(1) or [])
    reply = api_pipeline.refresh_clips()
    assert called == [1] and reply["linked"] == 0 and "clips_checked" in reply


def test_the_pages_wire_refresh_and_the_grey_line():
    assert "/api/pipeline/clips/refresh" in (WEB / "game_rows.js").read_text(encoding="utf-8")
    games = (WEB / "games.js").read_text(encoding="utf-8")
    assert "clips_checked" in games and "settings.html#add-game" in games
    assert 'id="clips-checked"' in (WEB / "games.html").read_text(encoding="utf-8")
    assert "link_new_videos" not in Path(pipeline.__file__).read_text(encoding="utf-8").split("def home(", 1)[1].split("def colab_line", 1)[0].split('"""', 2)[2]
