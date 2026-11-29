"""Item 8: the SAM 3 ball experiment is a clean notebook and a doc, and nothing in the pipeline reads its result."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_the_notebook_is_clean_and_writes_ball_sam3_json():
    notebook = json.loads((ROOT / "colab" / "sam3_ball_experiment.ipynb").read_text(encoding="utf-8"))
    assert all(cell.get("outputs", []) == [] for cell in notebook["cells"])
    code = "\n".join("".join(cell["source"]) for cell in notebook["cells"] if cell["cell_type"] == "code")
    assert 'PROMPT = "basketball"' in code and "MINUTES = 5" in code and "ball_sam3.json" in code
    assert '"gpu_minutes"' in code and '"seen_share"' in code
    text = "\n".join("".join(cell["source"]) for cell in notebook["cells"])
    assert "—" not in text and "katchon" not in text


def test_the_doc_has_the_decision_rule():
    doc = (ROOT / "docs" / "sam3_ball.md").read_text(encoding="utf-8")
    assert "15 points" in doc and "3 times" in doc


def test_nothing_in_the_pipeline_reads_it_yet():
    for path in (ROOT / "src").glob("*.py"):
        assert "ball_sam3" not in path.read_text(encoding="utf-8"), path.name
