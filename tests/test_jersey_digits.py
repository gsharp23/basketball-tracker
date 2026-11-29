"""Item 4: the jersey crops export (src/jersey_crops.py) and the jersey digits model in jersey_id.py.
No model is loaded: the digits model and EasyOCR are both stand-ins."""
import csv
import json
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import config            # noqa: E402
import drive_link        # noqa: E402
import jersey_crops      # noqa: E402
import jersey_id         # noqa: E402
import training_data     # noqa: E402
import training_versions as tv   # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def folders(tmp_path, monkeypatch):
    for name in ("data", "crops", "models"):
        (tmp_path / name).mkdir()
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "CROPS_DIR", tmp_path / "crops")
    monkeypatch.setattr(config, "MODELS_DIR", tmp_path / "models")
    monkeypatch.setenv("HOOPS_TRAINING_DIR", str(tmp_path / "data" / "_training"))
    monkeypatch.setenv("HOOPS_MODELS_DIR", str(tmp_path / "models"))
    return tmp_path


def picture(path, size=(1080, 1920)):
    path.parent.mkdir(parents=True, exist_ok=True)
    image = np.full((*size, 3), 90, np.uint8)
    cv2.rectangle(image, (380, 240), (420, 300), (255, 255, 255), -1)
    assert cv2.imwrite(str(path), image)


def labels_with_numbers(status="checked"):
    """Two checked pictures of game1: Player boxes with 4, 23 and no number; one unchecked picture with a 5."""
    frames = {}
    for frame, numbered, state in ((0, ["4", None], status), (30, ["23", "4"], status), (60, ["5"], "unchecked")):
        boxes = []
        for index, number in enumerate(numbered):
            box = {"cls": "Player", "cx": 400 + 200 * index, "cy": 300, "w": 80, "h": 200, "source": "coach", "conf": None}
            if number:
                box["number"] = number
            boxes.append(box)
        boxes.append({"cls": "Ball", "cx": 900, "cy": 500, "w": 20, "h": 20, "source": "coach", "conf": None})
        frames[f"game1/{frame}"] = {"game": "game1", "frame": frame, "size": [1920, 1080], "status": state,
                                    "boxes": boxes, "conditions": {}, "queue_reason": ""}
        picture(training_data.frame_path("game1", frame))
    folder = training_data.training_dir()
    (folder / "labels.json").write_text(json.dumps({"version": 3, "frames": frames}), encoding="utf-8")


def test_the_export_writes_one_folder_per_number_and_skips_boxes_with_none(folders):
    labels_with_numbers()
    found = jersey_crops.export()
    out = config.DATA_DIR / "jersey_crops"
    assert sorted(path.name for path in out.iterdir() if path.is_dir()) == ["23", "4"]
    assert len(list((out / "4").glob("*.jpg"))) == 2 and len(list((out / "23").glob("*.jpg"))) == 1
    assert cv2.imread(str(next((out / "4").glob("*.jpg")))).shape == (64, 64, 3)
    rows = list(csv.DictReader(open(out / "crops.csv", encoding="utf-8")))
    assert [row["number"] for row in rows] == ["4", "23", "4"]
    assert set(rows[0]) == {"path", "number", "game", "season", "source"}
    assert found["words"] == "3 crops · 2 numbers"


def test_the_export_starts_again_each_time(folders):
    labels_with_numbers()
    jersey_crops.export()
    stale = config.DATA_DIR / "jersey_crops" / "99" / "old.jpg"
    stale.parent.mkdir()
    stale.write_bytes(b"x")
    jersey_crops.export()
    assert not stale.parent.exists()


def test_a_number_given_on_a_box_survives_the_save():
    clean = training_data.check_boxes([{"cls": "Player", "cx": 100, "cy": 100, "w": 40, "h": 90, "number": "23"},
                                       {"cls": "Player", "cx": 300, "cy": 100, "w": 40, "h": 90, "number": "abc"},
                                       {"cls": "Ball", "cx": 500, "cy": 100, "w": 10, "h": 10, "number": "4"}],
                                      (1920, 1080), training_data.CLASSES)
    assert [box.get("number") for box in clean] == ["23", None, None]


def test_game_looks_become_numbers_and_unreadable(folders, monkeypatch):
    digits = config.CROPS_DIR / "game2" / "digits"
    digits.mkdir(parents=True)
    rows = ["track,frame,read,conf,reader", "7,3,23,0.910,OCR", "7,6,,0.000,OCR", "7,9,28,0.800,OCR",
            "9,3,11,0.900,OCR"]
    (digits / "digits.csv").write_text("\n".join(rows) + "\n")
    for track, frame in ((7, 3), (7, 6), (7, 9), (9, 3)):
        picture(digits / f"{track:05d}_{frame:07d}.jpg", (64, 64))
    monkeypatch.setattr(jersey_crops, "known_numbers", lambda stem: {7: "23"})      # 9 is not one of ours
    found = jersey_crops.export()
    assert found["per_number"] == {"23": 1, "unreadable": 1}            # the misread 28 is left out
    assert found["words"] == "2 crops · 1 number"


# ---------------------------------------------------------------- who reads which number

class FakeDigits:
    def __init__(self, path):
        self.path = path

    def read(self, picture):
        return "23", 0.95


def test_our_team_is_read_by_the_digits_model_and_the_opponent_by_ocr():
    started = []

    def ocr():
        started.append(True)
        return "the ocr"
    readers = jersey_id.Readers(ours={7}, digits_path=Path("jersey_v2.pt"), ocr_loader=ocr, digits_loader=FakeDigits)
    assert readers.read(7, np.zeros((10, 10, 3), np.uint8)) == ("23", 0.95, "digits model")
    assert not started                                                   # EasyOCR not started for our team
    original = jersey_id.read_number
    try:
        jersey_id.read_number = lambda reader, pic: ("11", 0.8) if reader == "the ocr" else (None, 0.0)
        assert readers.read(9, np.zeros((10, 10, 3), np.uint8)) == ("11", 0.8, "OCR")
    finally:
        jersey_id.read_number = original
    assert started == [True]


def test_with_no_digits_model_everyone_is_read_by_ocr(folders, monkeypatch):
    monkeypatch.setattr(jersey_id, "our_track_ids", lambda video: {7})
    readers = jersey_id.make_readers("clips/x.mp4")
    assert readers.digits is None and readers.reader_for(7) == "OCR"


def test_the_newest_digits_model_is_picked_when_there_is_one(folders, monkeypatch):
    for name in ("jersey_v1.pt", "jersey_v3.pt", "jersey_vx.pt"):
        (config.MODELS_DIR / name).write_bytes(b"pretend")
    assert config.jersey_model_path().name == "jersey_v3.pt"
    monkeypatch.setattr(jersey_id, "our_track_ids", lambda video: {7})
    monkeypatch.setattr(jersey_id, "DigitsReader", FakeDigits)
    readers = jersey_id.make_readers("clips/x.mp4")
    assert readers.digits.path.name == "jersey_v3.pt" and readers.reader_for(7) == "digits model"
    assert readers.reader_for(8) == "OCR"


def test_jerseys_json_says_which_reader_found_the_number(folders):
    readers = jersey_id.Readers(ours={7}, digits_path=Path("jersey_v1.pt"), digits_loader=FakeDigits,
                                ocr_loader=lambda: None)
    readings = [readers.read(7, np.zeros((4, 4, 3), np.uint8))[:2] for _ in range(3)]
    result = jersey_id.vote(readings, set())
    result["reader"] = readers.reader_for(7)
    assert result["number"] == "23" and result["reader"] == "digits model"


def test_the_players_page_shows_the_reader_on_hover():
    script = (ROOT / "web" / "players.js").read_text(encoding="utf-8")
    assert "read_by" in script and "Number read by" in script


# ---------------------------------------------------------------- the models folder and Drive

def test_jersey_models_are_not_listed_as_detectors(folders):
    for name in ("detector_v2.pt", "jersey_v1.pt"):
        (config.MODELS_DIR / name).write_bytes(b"pretend")
    assert [row["name"] for row in tv.model_cards()] == ["detector_v2.pt"]


def test_the_jersey_model_goes_to_drive_with_a_game(folders, monkeypatch):
    (config.MODELS_DIR / "jersey_v2.pt").write_bytes(b"pretend")
    (config.MODELS_DIR / "jersey_v2.json").write_text("{}")
    clips = folders / "clips"
    clips.mkdir()
    (clips / "g.mp4").write_bytes(b"video")
    monkeypatch.setattr(config, "CLIPS_DIR", clips)
    monkeypatch.setattr(drive_link, "video_for", lambda stem: "clips/g.mp4")
    drive = folders / "drive"
    drive.mkdir()
    _, todo = drive_link.send_plan("g", drive)
    names = [target.name for _, target in todo]
    assert "jersey_v2.pt" in names and "jersey_v2.json" in names
    (drive / "models").mkdir()
    (drive / "models" / "jersey_v2.pt").write_bytes(b"pretend")
    _, todo = drive_link.send_plan("g", drive)
    assert "jersey_v2.pt" not in [target.name for _, target in todo]


def test_the_training_notebook_is_clean_and_writes_the_card():
    notebook = json.loads((ROOT / "colab" / "train_jerseys.ipynb").read_text(encoding="utf-8"))
    code = "\n".join("".join(cell["source"]) for cell in notebook["cells"] if cell["cell_type"] == "code")
    assert all(cell.get("outputs", []) == [] for cell in notebook["cells"])
    assert "yolov8n-cls.pt" in code and "PICTURE_SIZE = 64" in code and "EPOCHS = 20" in code
    assert "HELD_OUT = 0.15" in code and "jersey_v{number}" in code and '"per_number"' in code
    text = "\n".join("".join(cell["source"]) for cell in notebook["cells"])
    assert "—" not in text


def test_the_upload_screen_has_the_export_button():
    page = (ROOT / "web" / "upload.html").read_text(encoding="utf-8")
    assert 'id="export-crops"' in page and "Export jersey crops" in page
