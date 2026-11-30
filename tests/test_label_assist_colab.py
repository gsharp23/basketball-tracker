"""Item 7: Label assist with Grounding DINO on Colab (src/label_assist_colab.py). No model runs here."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import label_assist_colab as lac     # noqa: E402
import training_data as td           # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def folder(tmp_path, monkeypatch):
    training = tmp_path / "training"
    monkeypatch.setenv("HOOPS_TRAINING_DIR", str(training))
    frames = {}
    for frame, status, boxes in ((0, "unchecked", []),
                                 (30, "checked", [{"cls": "Player", "cx": 100, "cy": 100, "w": 40, "h": 90, "source": "coach", "conf": None}]),
                                 (60, "unchecked", [{"cls": "Ball", "cx": 50, "cy": 50, "w": 10, "h": 10, "source": "coach", "conf": None}]),
                                 (90, "unchecked", [{"cls": "Player", "cx": 9, "cy": 9, "w": 9, "h": 9, "source": "model", "conf": 0.9}])):
        path = td.frame_path("game1", frame)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"pretend jpeg")
        frames[f"game1/{frame}"] = {"game": "game1", "frame": frame, "size": [1000, 500], "status": status, "boxes": boxes,
                                    "conditions": {"light": "good", "blur": False, "zoom": "normal"}, "queue_reason": ""}
    (training / "labels.json").write_text(json.dumps({"version": 3, "frames": frames}), encoding="utf-8")
    return tmp_path / "drive"


def write_labels(home, frame, text):
    target = home / "label_assist" / "labels" / "game1" / f"{frame}.txt"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text)


def test_send_copies_only_pictures_without_first_boxes(folder):
    sent = lac.send(folder)
    assert sent["pictures"] == 2                      # frames 0 and 60; 30 is confirmed, 90 has our detector's boxes
    names = sorted(p.name for p in (folder / "label_assist" / "pictures" / "game1").iterdir())
    assert names == ["0.jpg", "60.jpg"]
    request = json.loads((folder / "label_assist" / "request.json").read_text())
    assert request["prompts"]["referee in striped shirt"] == "Referee" and request["confidence"] == 0.35


def test_imported_boxes_are_unconfirmed_first_boxes_with_their_source(folder):
    lac.send(folder)
    write_labels(folder, 0, "0 0.5 0.5 0.02 0.04 0.81\n2 0.2 0.4 0.05 0.3 0.60\n1 0.1 0.1 0.1 0.1 0.20\n")
    write_labels(folder, 60, "3 0.9 0.2 0.05 0.05 0.70\n")
    done = lac.bring(folder)
    assert done == {"pictures": 2, "boxes": 3, "kept_confirmed": 0, "missing": 0}     # the 0.20 box is dropped
    frames = td.load_labels()["frames"]
    first = frames["game1/0"]
    assert first["status"] == "unchecked"
    assert [(box["cls"], box["source"], box["conf"]) for box in first["boxes"]] == [("Ball", "grounding-dino", 0.81),
                                                                                    ("Player", "grounding-dino", 0.6)]
    assert first["boxes"][0]["cx"] == 500.0 and first["boxes"][0]["h"] == 20.0
    kept = frames["game1/60"]["boxes"]
    assert [box["source"] for box in kept] == ["coach", "grounding-dino"]                # the coach's box stays


def test_a_confirmed_picture_is_never_overwritten(folder):
    before = td.load_labels()["frames"]["game1/30"]
    write_labels(folder, 30, "0 0.5 0.5 0.02 0.04 0.9\n")
    done = lac.bring(folder)
    assert done["kept_confirmed"] == 1 and done["pictures"] == 0
    assert td.load_labels()["frames"]["game1/30"] == before


def test_the_source_survives_the_annotate_save_and_counts_as_a_first_box():
    clean = td.check_boxes([{"cls": "Ball", "cx": 10, "cy": 10, "w": 5, "h": 5, "source": "grounding-dino", "conf": 0.5},
                            {"cls": "Ball", "cx": 30, "cy": 10, "w": 5, "h": 5, "source": "anything", "conf": None}],
                           (100, 100), td.CLASSES)
    assert [box["source"] for box in clean] == ["grounding-dino", "coach"]
    assert td.is_model_box(clean[0]) and not td.is_model_box(clean[1])


def test_nothing_back_yet_says_what_to_do(folder):
    with pytest.raises(td.Problem, match="auto_label.ipynb"):
        lac.bring(folder)


def test_the_upload_screen_and_notebook():
    page = (ROOT / "web" / "upload.html").read_text(encoding="utf-8")
    assert "Label assist: big model on Colab" in page and 'id="assist-send"' in page and 'id="assist-bring"' in page
    notebook = json.loads((ROOT / "colab" / "auto_label.ipynb").read_text(encoding="utf-8"))
    assert all(cell.get("outputs", []) == [] for cell in notebook["cells"])
    code = "\n".join("".join(cell["source"]) for cell in notebook["cells"] if cell["cell_type"] == "code")
    assert "GroundingDINO" in code and "CONFIDENCE = 0.35" in code and '"basketball hoop": "Hoop"' in code
    assert "—" not in "\n".join("".join(cell["source"]) for cell in notebook["cells"])


def test_training_data_keeps_the_locked_test_set_when_the_test_game_changes(tmp_path, monkeypatch):
    monkeypatch.setenv("HOOPS_TRAINING_DIR", str(tmp_path))
    (tmp_path / "project.json").write_text(json.dumps({"classes": list(td.CLASSES), "test_set": ["g/1"]}))
    monkeypatch.setattr(td, "games_with_frames", lambda: ["g"])
    td.set_test_game("g")
    saved = json.loads((tmp_path / "project.json").read_text())
    assert saved["test_set"] == ["g/1"] and saved["test_game"] == "g"


def test_a_label_file_is_brought_in_once(folder):
    """A second Bring read the same files again and put the old Grounding DINO boxes back over newer first boxes."""
    lac.send(folder)
    write_labels(folder, 0, "0 0.5 0.5 0.02 0.04 0.81\n")
    assert lac.bring(folder)["pictures"] == 1
    assert not list((folder / "label_assist" / "labels").glob("*/*.txt"))
    assert (folder / "label_assist" / "labels_imported" / "game1" / "0.txt").is_file()
    # our own detector draws newer first boxes on the same, still unchecked, picture
    with td.labels_lock():
        labels = td.load_labels()
        labels["frames"]["game1/0"]["boxes"] = [{"cls": "Player", "cx": 9, "cy": 9, "w": 9, "h": 9, "source": "model", "conf": 0.9}]
        td.save_labels(labels)
    with pytest.raises(td.Problem):
        lac.bring(folder)                                           # nothing new is back
    assert [box["source"] for box in td.load_labels()["frames"]["game1/0"]["boxes"]] == ["model"]


def test_a_new_send_sets_the_old_batchs_label_files_aside(folder):
    lac.send(folder)
    write_labels(folder, 60, "3 0.9 0.2 0.05 0.05 0.70\n")           # back from Colab, never brought in
    lac.send(folder)
    assert not list((folder / "label_assist" / "labels").glob("*/*.txt"))
    assert (folder / "label_assist" / "labels_imported" / "game1" / "60.txt").is_file()
