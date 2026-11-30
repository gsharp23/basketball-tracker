"""Home answers quickly: inside one page request the clips folder is read once, big result files are not copied for
a caller that only looks, and yes/no questions about tracks.json and court_frames.json are answered from their head."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import config          # noqa: E402
import dash_common     # noqa: E402
import library         # noqa: E402
import main            # noqa: E402
from test_colab_gate import STEM, scratch   # noqa: E402,F401


def count_scans(monkeypatch):
    seen = []
    real = dash_common._scan_videos_now
    monkeypatch.setattr(dash_common, "_scan_videos_now", lambda: (seen.append(1), real())[1])
    return seen


def test_one_request_reads_the_clips_folder_once(scratch, monkeypatch):
    seen = count_scans(monkeypatch)
    with dash_common.one_look():
        first = dash_common.video_files()
        first.clear()                                   # a caller's own list: the kept one is not harmed
        assert [path.stem for path in dash_common.video_files()] == [STEM]
        assert dash_common.clips_warnings() == []
        assert len(seen) == 1
        (config.CLIPS_DIR / "new.mp4").write_bytes(b"x")
        assert len(dash_common.video_files()) == 1      # still the same look
        dash_common.forget_look()
        assert len(dash_common.video_files()) == 2
    assert len(seen) == 2


def test_outside_a_request_every_ask_reads_the_folder(scratch, monkeypatch):
    seen = count_scans(monkeypatch)
    dash_common.video_files()
    (config.CLIPS_DIR / "new.mp4").write_bytes(b"x")
    assert len(dash_common.video_files()) == 2 and len(seen) == 2


def test_get_requests_get_one_look_and_changes_do_not(scratch, monkeypatch):
    import dashboard
    from starlette.testclient import TestClient
    seen = []

    @dashboard.app.get("/api/_test_look")
    @dashboard.app.post("/api/_test_look")
    def look():
        seen.append(dash_common.noted("probe", lambda: len(seen)))
        return {"again": dash_common.noted("probe", lambda: -1)}

    client = TestClient(dashboard.app, base_url="http://127.0.0.1")
    assert client.get("/api/_test_look").json()["again"] == 0            # kept inside the request
    assert client.get("/api/_test_look").json()["again"] == 1            # a new request starts empty
    assert client.post("/api/_test_look", headers={"X-Hoops": "1"}).json()["again"] == -1     # nothing kept


def test_a_look_only_read_is_not_copied_and_a_normal_read_is(scratch):
    path = config.DATA_DIR / STEM / "teams.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"teams": {"0": {"label": "white", "color_bgr": [255, 255, 255]}}, "tracks": {}}), encoding="utf-8")
    mine = library.read_file(path, {})
    mine["teams"]["0"]["label"] = "changed"             # the caller's own copy
    assert library.team_labels(STEM) == ["white"]
    assert library.read_file(path, {}, own_copy=False) is library.read_file(path, {}, own_copy=False)


def test_has_stats_is_stats_of_without_the_copy(scratch):
    path = config.DATA_DIR / STEM / "stats.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    assert library.has_stats(STEM) is False
    path.write_text(json.dumps({"note": "no players key"}), encoding="utf-8")
    assert library.has_stats(STEM) is False and not library.stats_of(STEM)
    path.write_text(json.dumps({"players": [], "video": "x"}), encoding="utf-8")
    assert library.has_stats(STEM) is True and bool(library.stats_of(STEM))


def test_frames_and_complete_are_read_from_the_head(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "load_json", lambda path: (_ for _ in ()).throw(AssertionError("the whole file was read")))
    tracks = tmp_path / "tracks.json"
    tracks.write_text(json.dumps({"video": "v", "fps": 30, "frames": [{"frame": 0}]}))
    assert main.tracks_have_frames(tracks) is True
    tracks.write_text(json.dumps({"video": "v", "fps": 30, "frames": []}))
    assert main.tracks_have_frames(tracks) is False
    court = tmp_path / "court_frames.json"
    court.write_text(json.dumps({"video": "v", "court": {}, "complete": False, "frames": []}))
    assert main.court_frames_complete(court) is False
    court.write_text(json.dumps({"video": "v", "court": {}, "complete": True, "frames": []}, indent=1))
    assert main.court_frames_complete(court) is True


def test_an_unusual_layout_is_still_read_in_full(tmp_path):
    tracks = tmp_path / "tracks.json"
    tracks.write_text(json.dumps({"padding": "x" * (main.HEAD_BYTES + 10), "frames": [{"frame": 0}]}))
    assert main.tracks_have_frames(tracks) is True
