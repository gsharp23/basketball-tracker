"""Item 11: public jersey crops mapped onto our classes, and court landmarks suggested by a model that save through
the same path as clicked ones. No model, no download, no video."""
import csv
import json
import sys
import zipfile
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import config                  # noqa: E402
import court_model             # noqa: E402
import court_suggest           # noqa: E402
import jersey_crops            # noqa: E402
import select_court_keypoints as sck  # noqa: E402


# ---------------------------------------------------------------- public jersey crops

def picture(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(path), np.full((40, 30, 3), 128, np.uint8))


def test_labels_map_onto_our_classes():
    ours = {"4", "10", "23"}
    assert jersey_crops.class_of("23", ours) == "23"
    assert jersey_crops.class_of("#4", ours) == "4"
    assert jersey_crops.class_of("7", ours) == jersey_crops.OTHER_NUMBER
    assert jersey_crops.class_of("00", ours) == jersey_crops.OTHER_NUMBER
    assert jersey_crops.class_of("Unreadable", ours) == jersey_crops.UNREADABLE
    assert jersey_crops.class_of("none", ours) == jersey_crops.UNREADABLE
    assert jersey_crops.class_of("referee", ours) is None
    assert jersey_crops.class_of("123", ours) is None


def test_imported_folder_crops_land_in_the_right_classes(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    source = tmp_path / "download"
    for split, label, name in [("train", "23", "a"), ("train", "23", "b"), ("valid", "7", "c"),
                               ("train", "unreadable", "d"), ("test", "referee", "e")]:
        picture(source / split / label / f"{name}.jpg")
    found = jersey_crops.import_public(source, ours={"4", "23"})
    assert found["per_class"] == {"23": 2, "other number": 1, "unreadable": 1}
    assert found["left_out"] == 1
    rows = list(csv.DictReader(open(jersey_crops.public_dir() / jersey_crops.PUBLIC_CSV, encoding="utf-8")))
    assert {row["class"] for row in rows} == {"23", "other number", "unreadable"}
    assert all((jersey_crops.public_dir() / row["path"]).is_file() for row in rows)
    assert jersey_crops.public_count() == 4


def test_a_classes_csv_export_is_read_too(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    source = tmp_path / "download" / "train"
    for name in ("a", "b", "c"):
        picture(source / f"{name}.jpg")
    (source / "_classes.csv").write_text("filename, 10, 4, unreadable\na.jpg,1,0,0\nb.jpg,0,0,1\nc.jpg,1,1,0\n")
    found = jersey_crops.import_public(tmp_path / "download", ours={"4"})
    assert found["per_class"] == {"other number": 1, "unreadable": 1}       # c has two labels: left out


def test_the_zip_carries_public_crops_under_public(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    own = jersey_crops.crops_dir()
    picture(own / "4" / "x.jpg")
    (own / jersey_crops.CSV_NAME).write_text("path,number,game,season,source\n4/x.jpg,4,g,s,game\n")
    picture(tmp_path / "download" / "4" / "p.jpg")
    jersey_crops.import_public(tmp_path / "download", ours={"4"})
    target = jersey_crops.zip_to(tmp_path / "out" / "jersey_crops.zip")
    names = zipfile.ZipFile(target).namelist()
    assert "4/x.jpg" in names and "crops.csv" in names
    assert any(name.startswith("public/4/") for name in names)


def test_a_windows_folder_is_read_as_the_ubuntu_one_from_wsl(monkeypatch):
    monkeypatch.setattr(jersey_crops.config, "ON_WINDOWS", False)
    assert jersey_crops.local_folder(r"D:\Downloads\jerseys") == Path("/mnt/d/Downloads/jerseys")


def test_on_windows_a_typed_folder_is_used_as_typed(monkeypatch):
    monkeypatch.setattr(jersey_crops.config, "ON_WINDOWS", True)
    assert jersey_crops.local_folder(' "D:\\Downloads\\jerseys" ') == Path(r"D:\Downloads\jerseys")    # quotes and spaces trimmed


# ---------------------------------------------------------------- suggested court landmarks

COURT = {"length_ft": 84, "width_ft": 50}


def to_pixel(court_ft):
    return 100 + court_ft[0] * 12, 650 - court_ft[1] * 12


def setup():
    return {"court": COURT, "width": 1280, "height": 720, "main_view": 100,
            "views": [{"frame": 100, "time": "0:03", "picture": "view_100.jpg", "to_main": np.eye(3).tolist()}]}


class FakeReader:
    """Every landmark where it really is, sure of all but the last two."""
    def points(self, _picture):
        model = court_model.landmarks(84, 50)
        names = list(model)
        return [(*to_pixel(model[name]["court_ft"]), 0.9 if i < len(names) - 2 else 0.2) for i, name in enumerate(names)]


def saved_in(tmp_path, monkeypatch, landmarks):
    monkeypatch.setattr(config, "data_dir", lambda video: tmp_path)
    monkeypatch.setattr(sck, "save_check_picture", lambda *args: tmp_path / "check.jpg")
    sck.save("clips/g.mp4", setup(), landmarks)
    return json.loads((tmp_path / "court_calibration.json").read_text())


def test_suggested_points_skip_the_unsure_ones():
    pictures = {100: np.zeros((720, 1280, 3), np.uint8)}
    found = court_suggest.suggest(setup(), pictures, FakeReader())
    assert len(found) == len(court_model.landmarks(84, 50)) - 2
    assert all(mark["source"] == "model" and mark["view"] == 100 for mark in found)


def test_the_coach_clicks_stay_when_points_are_suggested():
    model = court_model.landmarks(84, 50)
    first = next(iter(model))
    landmarks = [{"name": first, "view": 100, "px": [1.0, 2.0]}]
    added = court_suggest.merge(landmarks, court_suggest.suggest(setup(), {100: np.zeros((720, 1280, 3), np.uint8)}, FakeReader()))
    assert landmarks[0]["px"] == [1.0, 2.0] and "source" not in landmarks[0]
    assert added == len(model) - 3


def test_suggested_landmarks_save_through_the_click_path(tmp_path, monkeypatch):
    pictures = {100: np.zeros((720, 1280, 3), np.uint8)}
    suggested = court_suggest.suggest(setup(), pictures, FakeReader())
    from_model = saved_in(tmp_path, monkeypatch, [dict(m) for m in suggested])
    assert from_model["court_source"] == "model"
    assert from_model["fit"]["rms_ft"] < 0.1
    clicked = [{"name": m["name"], "view": m["view"], "px": m["px"]} for m in suggested]
    from_clicks = saved_in(tmp_path, monkeypatch, clicked)
    assert from_clicks["court_source"] == "clicks"
    assert set(from_model) == set(from_clicks)          # the same file, the same way
    assert [m["court_ft"] for m in from_model["landmarks"]] == [m["court_ft"] for m in from_clicks["landmarks"]]


def test_moving_a_suggested_point_makes_it_a_click():
    landmarks = [{"name": "a", "view": 100, "px": [5, 5], "source": "model"}]
    sck.add_landmark(landmarks, "a", 100, 7, 7)
    assert court_suggest.source_of(landmarks) == "clicks"


def test_the_button_says_so_when_there_is_no_model(monkeypatch):
    monkeypatch.setattr(court_suggest, "model_path", lambda: None)
    monkeypatch.setattr(sck, "refresh", lambda session, message, enlarged=None: message)
    session = {"zoom": None, "landmarks": [], "setup": setup(), "video": "clips/g.mp4"}
    assert "no court landmark model yet" in sck.suggest_session(session)
    said = sck.suggest_session(session, reader=FakeReader(), pictures={100: np.zeros((720, 1280, 3), np.uint8)})
    assert "The model placed 18 points" in said and len(session["landmarks"]) == 18


def test_the_export_writes_pose_labels(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    game = tmp_path / "g1"
    game.mkdir()
    (game / "court_setup.json").write_text(json.dumps(setup()))
    model = court_model.landmarks(84, 50)
    marks = [{"name": name, "view": 100, "px": list(to_pixel(model[name]["court_ft"]))} for name in list(model)[:6]]
    (game / "court_calibration.json").write_text(json.dumps({"court": COURT, "landmarks": marks}))
    found = court_suggest.export(tmp_path / "out" / "court_keypoints.zip",
                                 load_picture=lambda view: np.zeros((720, 1280, 3), np.uint8))
    assert found["pictures"] == 1 and found["games"] == 1 and Path(found["zip"]).is_file()
    parts = (tmp_path / "court_keypoints" / "labels" / "g1_100.txt").read_text().split()
    assert len(parts) == 5 + 3 * len(model) and parts[0] == "0"
    assert sum(1 for i in range(len(model)) if parts[5 + 3 * i + 2] == "2") == 6


# ---------------------------------------------------------------- the status page

def test_the_status_page_has_no_names_and_lists_the_games(tmp_path, monkeypatch):
    import status_page
    monkeypatch.setattr(status_page, "version_rows", lambda: [(2, 480, "yes", "detector_v2.pt", 0.61, {"Ball": 0.42, "Player": 0.9})])
    monkeypatch.setattr(status_page, "model_rows", lambda: [("detector_v2.pt", "2026-11-20", 2, {"Ball": 0.42, "Player": 0.9})])
    monkeypatch.setattr(status_page, "game_rows", lambda: [("game1", "finished", "7 of 7")])
    monkeypatch.setattr(status_page, "detector_line", lambda: "detector_v2.pt")
    monkeypatch.setattr(status_page, "agreement_line", lambda stems: "made/miss agreement 90% on 30 reviewed shots")
    path = status_page.write(tmp_path / "status.md")
    text = path.read_text()
    assert "| v2 | 480 | yes | detector_v2.pt | 0.61 | 42% | 90% |" in text
    assert "| game1 | finished | 7 of 7 |" in text
    assert "agreement 90%" in text and "Detector in use:** detector_v2.pt" in text


def test_the_status_page_is_left_alone_by_the_tests():
    import status_page
    assert status_page.write() is None
