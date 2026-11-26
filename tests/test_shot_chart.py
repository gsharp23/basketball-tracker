"""Court-first Stats (src/shot_chart.py): halves, zones by FG%, the box score from tagged shots, the play-by-play."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import shot_chart as sc   # noqa: E402


def row(i, number="5", made=True, worth=2, kind="field goal", team="white", zone="Paint", across=25.0, depth=10.0, period="1"):
    return {"id": i, "team": team, "number": number, "made": made, "worth": worth, "kind": kind, "zone": zone,
            "across": across, "from_baseline": depth, "period": period, "time_s": i * 10.0}


def test_halves():
    assert [sc.half_of(p) for p in ("1", "2", "3", "4", "OT", None)] == ["1st", "1st", "2nd", "2nd", "OT", "OT"]


def test_zones_count_field_goals_with_a_spot():
    rows = [row(1), row(2, made=False), row(3, zone="Left wing", worth=3, across=5, depth=20), row(4, kind="free throw", zone="Free throws"),
            row(5, zone=None, across=None, depth=None)]
    zones = {z["zone"]: z for z in sc.zones(rows)}
    assert set(zones) == {"Paint", "Left wing"}
    assert zones["Paint"]["made"] == 1 and zones["Paint"]["attempts"] == 2 and zones["Paint"]["pct"] == 0.5
    assert zones["Left wing"]["pct"] == 1.0 and zones["Left wing"]["across"] == 5


def test_box_score_points_and_lines():
    rows = [row(1, "5"), row(2, "5", worth=3), row(3, "5", made=False, worth=3), row(4, "5", kind="free throw"),
            row(5, "11", made=False), row(6, "11", kind="free throw", made=False)]
    box = sc.box_score(rows, {"5": "M. Reeves", "3": "J. Carter"})
    first = box["players"][0]
    assert first["number"] == "5" and first["name"] == "M. Reeves"
    assert (first["pts"], first["fgm"], first["fga"], first["tpm"], first["tpa"], first["ftm"], first["fta"]) == (6, 2, 3, 1, 2, 1, 1)
    assert abs(first["fg_pct"] - 0.667) < 1e-9
    numbers = [line["number"] for line in box["players"]]
    assert "3" in numbers                               # on the roster with no shot: still listed
    assert box["totals"]["pts"] == 6 and box["totals"]["fga"] == 4 and box["totals"]["fta"] == 2
    eleven = next(line for line in box["players"] if line["number"] == "11")
    assert eleven["fg_pct"] == 0.0 and eleven["ft_pct"] == 0.0


def test_play_by_play_running_score():
    rows = [row(2, team="dark", worth=3), row(1), row(3, kind="free throw", made=True), row(4, made=False)]
    pbp = sc.play_by_play(rows, "white")
    assert [r["id"] for r in pbp] == [1, 2, 3, 4]
    assert [(r["score_us"], r["score_them"]) for r in pbp] == [(2, 0), (2, 3), (3, 3), (3, 3)]
