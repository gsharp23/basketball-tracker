"""The clips-folder watcher (downloader.link_new_videos): the nightly download drops <Opponent>_<YYYY-MM-DD>.mp4 in
the clips folder; a file matching a scheduled game is linked to it with no button, one that matches nothing stays a
new video. Temp folders only (the pretend laptop of test_colab_gate).
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from test_colab_gate import scratch   # noqa: E402,F401

import config          # noqa: E402
import dash_common     # noqa: E402
import downloader      # noqa: E402
import library         # noqa: E402


@pytest.fixture
def quiet_jobs(monkeypatch):
    monkeypatch.setattr(downloader, "_jobs", {})


def drop(stem):
    path = config.CLIPS_DIR / f"{stem}.mp4"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\\0" * 64)
    downloader.forget_index()
    return path


def test_names_match_loosely():
    assert downloader.same_opponent("Crossroads Christian", ["crossroads-christian-school"])
    assert downloader.same_opponent("Crossroads-Christian-School", ["Crossroads Christian"])
    assert not downloader.same_opponent("Cary Christian", ["crossroads-christian-school"])
    assert not downloader.same_opponent("", ["anything"])


def test_a_dropped_file_joins_its_scheduled_game(scratch, quiet_jobs):
    season_id = library.current_season_id()
    fixture = library.add_fixture(season_id, {"date": "2026-11-17", "opponent": "Crossroads Christian School", "home": True, "squad": "black"})
    stem = "Crossroads-Christian_2026-11-17"
    drop(stem)
    linked = downloader.link_new_videos()
    assert linked == [(stem, season_id, fixture["id"])]
    row = next(r for r in library.load_seasons()["seasons"][season_id]["schedule"] if r["id"] == fixture["id"])
    assert row["stem"] == stem
    info = library.game_info(stem)
    assert info["season_id"] == season_id and info["date"] == "2026-11-17" and info["home"] is True
    assert downloader.status(stem)["state"] == "done"
    assert downloader.link_new_videos() == []            # once only


def test_a_file_on_another_day_or_opponent_stays_new(scratch, quiet_jobs):
    season_id = library.current_season_id()
    library.add_fixture(season_id, {"date": "2026-11-17", "opponent": "Crossroads Christian School", "home": True})
    drop("Crossroads-Christian_2026-11-18")
    drop("Cary-Christian_2026-11-17")
    drop("game9")
    assert downloader.link_new_videos() == []
    assert "Cary-Christian_2026-11-17" in downloader.unclaimed_videos()


def test_a_waiting_download_record_is_settled_by_the_dropped_file(scratch, quiet_jobs):
    season_id = library.current_season_id()
    fixture = library.add_fixture(season_id, {"date": "2026-11-20", "opponent": "Cary Christian", "home": True})
    stem = downloader.expected_stem("Cary Christian", "2026-11-20")
    downloader.start(stem, "Cary Christian", "2026-11-20", season_id, fixture["id"])
    assert downloader.status(stem)["state"] == "waiting"
    drop(stem)
    downloader.sweep()
    assert downloader.status(stem)["state"] == "done"
    row = next(r for r in library.load_seasons()["seasons"][season_id]["schedule"] if r["id"] == fixture["id"])
    assert row["stem"] == stem
