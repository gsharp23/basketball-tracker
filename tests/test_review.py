"""Step 5 on the Camera screen (src/review.py): which shots wait, accepting them, and the reviewed flag pipeline.py reads."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import config   # noqa: E402
import review   # noqa: E402

STEM = "gate_game"


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    return tmp_path


def shot(i, made=True, source="coach"):
    return {"id": i, "made": made, "source": source, "time_s": i * 10.0}


def test_the_coaches_own_shots_are_accepted_and_suggestions_wait(data):
    shots = [shot(1), shot(2, False), shot(3, source="model"), shot(4, False, source="model")]
    st = review.state(STEM, shots)
    assert st["accepted"] == [1, 2] and st["pending"] == [3, 4]
    assert {key: st["counts"][key] for key in ("shots", "made", "missed", "pending")} == {"shots": 4, "made": 2, "missed": 2, "pending": 2}
    assert st["counts"]["suggestions"] == 0 and st["suggestions"] == []
    assert not st["done"]


def test_accept_and_unaccept(data):
    shots = [shot(3, source="model")]
    review.accept(STEM, 3)
    assert review.state(STEM, shots)["pending"] == []
    review.accept(STEM, 3, on=False)
    assert review.state(STEM, shots)["pending"] == [3]


def test_done_refused_while_shots_wait(data):
    with pytest.raises(review.Problem, match="1 shot is still waiting"):
        review.set_done(STEM, True, [shot(3, source="model")])
    assert not (config.DATA_DIR / STEM / review.DONE).exists()


def test_done_writes_the_flag_the_pipeline_reads_and_can_be_undone(data):
    import pipeline
    assert review.DONE == pipeline.REVIEW_FLAG
    st = review.set_done(STEM, True, [shot(1), shot(2, False)])
    assert st["done"] and st["done_at"]
    assert (config.DATA_DIR / STEM / review.DONE).is_file()
    st = review.set_done(STEM, False, [shot(1)])
    assert not st["done"] and not (config.DATA_DIR / STEM / review.DONE).exists()


def test_a_game_with_no_shots_can_be_marked_reviewed(data):
    assert review.set_done(STEM, True, [])["done"]


def test_a_damaged_record_reads_as_empty(data):
    path = config.DATA_DIR / STEM / review.RECORD
    path.parent.mkdir(parents=True)
    path.write_text("{not json")
    assert review.load(STEM)["accepted"] == []
