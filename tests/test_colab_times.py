"""A Colab session that carries on from the outbox must find the finished stages finished.

On 2026-11-30 a game's ball and court stages were done again (about three hours) after a session dropped: Google
Drive gives a file the moment it was copied, so the copy of tracks.json came out newer than the results made from
it. And the court stage's last step rewrites tracks.json, which made the ball stage look undone in every game.
"""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import colab_worker     # noqa: E402
import court_filter     # noqa: E402
import main             # noqa: E402


def make(path, text="x", when=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    if when is not None:
        os.utime(path, (when, when))
    return path


def test_times_come_back_after_a_copy_that_lost_them(tmp_path):
    local, outbox, fresh = tmp_path / "local", tmp_path / "outbox", tmp_path / "fresh"
    tracks = make(local / "data" / "tracks.json", when=1000)
    ball = make(local / "data" / "ball.json", when=2000)
    court = make(local / "data" / "court_frames.json", when=3000)
    assert main.up_to_date([tracks], [ball, court])
    colab_worker.note_times(outbox, {"data": local / "data", "outputs": local / "outputs"})
    # Drive's copy: the results first, tracks.json last, each with the moment it was copied.
    for name, when in (("ball.json", 5000), ("court_frames.json", 5001), ("tracks.json", 5002)):
        make(fresh / "data" / name, when=when)
    assert not main.up_to_date([fresh / "data" / "tracks.json"], [fresh / "data" / "ball.json"])
    assert colab_worker.put_times_back(outbox, {"data": fresh / "data", "outputs": fresh / "outputs"}) == 3
    assert main.up_to_date([fresh / "data" / "tracks.json"],
                           [fresh / "data" / "ball.json", fresh / "data" / "court_frames.json"])
    assert (fresh / "data" / "tracks.json").stat().st_mtime == 1000


def test_no_list_or_a_broken_one_changes_nothing(tmp_path):
    file = make(tmp_path / "data" / "tracks.json", when=1234)
    assert colab_worker.put_times_back(tmp_path / "outbox", {"data": tmp_path / "data"}) == 0
    make(tmp_path / "outbox" / colab_worker.TIMES_FILE, "not json")
    assert colab_worker.put_times_back(tmp_path / "outbox", {"data": tmp_path / "data"}) == 0
    make(tmp_path / "outbox" / colab_worker.TIMES_FILE, json.dumps({"data/gone.json": 5, "other/x": 6, "data/tracks.json": "?"}))
    assert colab_worker.put_times_back(tmp_path / "outbox", {"data": tmp_path / "data"}) == 0
    assert file.stat().st_mtime == 1234


def test_ball_files_stay_done_when_the_court_step_rewrites_the_tracks(tmp_path):
    tracks = make(tmp_path / "tracks.json", when=1000)
    ball = make(tmp_path / "ball.json", when=2000)
    shots = make(tmp_path / "shot_proposals.json", when=2000)
    files = court_filter.fresh_ball_files(tmp_path, tracks)
    assert files == [ball, shots]
    os.utime(tracks, (9000, 9000))                      # the rewrite
    assert not main.up_to_date([tracks], [ball, shots])
    court_filter.keep_fresh(files, tracks)
    assert main.up_to_date([tracks], [ball, shots])


def test_ball_files_that_were_out_of_date_stay_out_of_date(tmp_path):
    tracks = make(tmp_path / "tracks.json", when=3000)
    make(tmp_path / "ball.json", when=2000)
    make(tmp_path / "shot_proposals.json", when=3500)
    assert court_filter.fresh_ball_files(tmp_path, tracks) == []
    (tmp_path / "ball.json").unlink()
    assert court_filter.fresh_ball_files(tmp_path, tracks) == []
