"""The one Colab action and the game page's checklist (docs/workflow.md).

Every "Send to Colab" button (the Games list, the game page's checklist, Process a game) is the same server step:
api_process.steps_of lights step 3 with the one label, and GET /api/process/game/<stem> carries the Drive status
the checklist turns red on when Colab goes quiet. Uses the pretend laptop of test_colab_gate (a temp folder).
Run:  /home/gshar/venvs/hoops-tracker/bin/python -m pytest -q tests
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from test_colab_gate import STEM, mark_court, scratch   # noqa: E402,F401  (the fixture comes along with the import)

import api_process     # noqa: E402
import api_seasons     # noqa: E402
import library         # noqa: E402


def the_row():
    return api_seasons.with_status(library.game_row(library.list_games()[0]))


def step(steps, number):
    return steps[number - 1]


def test_step_3_waits_for_the_court_then_offers_the_one_button(scratch):
    not_sent = {"connected": True, "state": "not sent", "sent": None, "stale": False}
    steps = api_process.steps_of(the_row(), not_sent)
    assert step(steps, 2)["state"] == "live" and step(steps, 2)["button"] == "Mark the court"
    assert step(steps, 3)["state"] == "locked" and "court" in step(steps, 3)["locked_reason"]
    mark_court()
    steps = api_process.steps_of(the_row(), not_sent)
    assert step(steps, 2)["state"] == "done"
    assert step(steps, 3)["state"] == "live" and step(steps, 3)["button"] == "Send to Colab"
    assert step(steps, 3)["action"] == {"kind": "post", "path": f"/api/drive/send/{STEM}"}


def test_every_send_has_the_same_label(scratch):
    """After a failure, and when Colab waits for the court files, the button still says "Send to Colab"."""
    mark_court()
    failed = {"connected": True, "state": "failed", "sent": "2026-11-24 10:00:00", "stale": False, "message": "out of memory"}
    steps = api_process.steps_of(the_row(), failed)
    assert step(steps, 3)["button"] == "Send to Colab" and "out of memory" in step(steps, 3)["note"]
    needs_court = {"connected": True, "state": "needs_court", "sent": "2026-11-24 10:00:00", "stale": False}
    steps = api_process.steps_of(the_row(), needs_court)
    assert step(steps, 3)["state"] == "live" and step(steps, 3)["button"] == "Send to Colab"
    assert "court files" in step(steps, 3)["explanation"]


def test_a_quiet_colab_is_said_on_step_4(scratch):
    mark_court()
    quiet = {"connected": True, "state": "running", "sent": "2026-11-24 10:00:00", "stale": True,
             "message": "Colab has not reported since 10:40. The notebook may have stopped: open it and press Run all again.",
             "progress": {"how_far": 0.4, "stage_words": "mapping the court"}}
    steps = api_process.steps_of(the_row(), quiet)
    assert step(steps, 4)["state"] == "done" and "40%" in step(steps, 4)["explanation"]
    assert "not reported" in step(steps, 4)["note"]
    assert step(steps, 5)["state"] == "waiting"
    assert "no word for a while" in api_process.where_words(the_row(), steps, quiet)


def test_the_game_route_carries_the_drive_status(scratch):
    reply = api_process.game(STEM)
    assert reply["game"]["stem"] == STEM
    assert set(reply["game"]["drive"]) == {"state", "sent", "stale", "connected", "imported", "finished", "message", "error"}
    assert [s["number"] for s in reply["steps"]] == [1, 2, 3, 4, 5]
    assert reply["current"] == 2 and reply["where"] == "Step 2 of 5 · court not marked"
