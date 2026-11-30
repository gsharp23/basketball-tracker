"""A pretend training folder for the model-upgrade tests: checked pictures from three games, written as tiny files
(a version's zip does not look inside them), with Player, Ball and Hoop boxes. Nothing here touches the coach's data.
"""
import json
from pathlib import Path

import pytest

import config
import training_versions as tv


def make_labels(folder, games=("game1", "game2", "game3"), per_game=40, ball_every=2, status="checked"):
    """labels.json with per_game checked pictures per game; every ball_every-th picture has a Ball box."""
    entries = {}
    for game in games:
        (folder / "frames" / game).mkdir(parents=True, exist_ok=True)
        for number in range(per_game):
            frame = number * 30
            (folder / "frames" / game / f"{frame:06d}.jpg").write_bytes(b"pretend jpeg")
            boxes = [{"cls": "Player", "cx": 400, "cy": 300, "w": 60, "h": 160, "source": "coach", "conf": 1.0},
                     {"cls": "Hoop", "cx": 900, "cy": 200, "w": 60, "h": 50, "source": "coach", "conf": 1.0}]
            if number % ball_every == 0:
                boxes.append({"cls": "Ball", "cx": 500, "cy": 250, "w": 20, "h": 20, "source": "coach", "conf": 1.0})
            conditions = {"light": "dim" if number % 5 == 0 else "good", "blur": number % 7 == 0, "zoom": "normal"}
            entries[f"{game}/{frame}"] = {"game": game, "frame": frame, "size": [1920, 1080], "status": status,
                                          "boxes": boxes, "conditions": conditions, "queue_reason": ""}
    (folder / "labels.json").write_text(json.dumps({"frames": entries}), encoding="utf-8")
    return entries


@pytest.fixture
def training(tmp_path, monkeypatch):
    """HOOPS_TRAINING_DIR and HOOPS_MODELS_DIR in a temp folder, with 120 checked pictures from three games."""
    folder = tmp_path / "training"
    folder.mkdir()
    models = tmp_path / "models"
    models.mkdir()
    monkeypatch.setenv("HOOPS_TRAINING_DIR", str(folder))
    monkeypatch.setenv("HOOPS_MODELS_DIR", str(models))
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    (tmp_path / "data").mkdir()
    make_labels(folder)
    return folder


def build(augmentations=None):
    """Build the next version and return its version.json."""
    step = None
    for step in tv.build_version(augmentations):
        pass
    return step["result"]
