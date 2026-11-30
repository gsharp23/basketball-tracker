"""Item 10: who has the ball, and the passes, turnovers, steals and assists, from the ball track
(src/ball_possession.py). A made-up 200-frame sequence; no model and no video."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import config            # noqa: E402
import ball_possession as bp  # noqa: E402

# Players: 1 and 2 are ours (#4 and #10), 3 and 4 are theirs (#5 and #23). Court feet.
TEAMS = {"teams": {"0": {"label": "Blue"}, "1": {"label": "White"}}, "tracks": {"1": 0, "2": 0, "3": 1, "4": 1}}
JERSEYS = {"tracks": {"1": {"number": "4"}, "2": {"number": "10"}, "3": {"number": "5"}, "4": {"number": "23"}}}
SPOTS = {1: (10, 10), 2: (30, 10), 3: (60, 30), 4: (34, 12)}


def sequence():
    """Frames 0-199. 1 holds, passes to 2 (pass). 2 loses it to 4 standing right beside him (steal). 4 throws it
    away to 1, far off (turnover, since 1 is 20+ ft from 4). 1 passes to 2, who scores at frame 185 (pass + assist)."""
    plan = [(0, 30, 1), (40, 70, 2), (75, 100, 4), (115, 140, 1), (150, 199, 2)]
    frames = []
    for frame in range(200):
        holder = next((who for start, end, who in plan if start <= frame <= end), None)
        players = [{"id": pid, "x": x, "y": y} for pid, (x, y) in SPOTS.items()]
        if holder:
            hx, hy = SPOTS[holder]
            ball = {"x": hx + 1, "y": hy}
        else:
            ball = {"x": 45, "y": 45}                     # in the air, far from everyone
        frames.append({"frame": frame, "players": players, "ball": ball})
    return {"frames": frames}


SHOTS = {"proposals": [{"id": 1, "frame": 185, "made": True}]}


def result():
    return bp.build(sequence(), TEAMS, JERSEYS, SHOTS, fps=30, stride=1)


def kinds(events):
    return sorted(event["kind"] for event in events)


def test_each_event_is_found_once_and_nothing_else():
    events = result()["events"]
    assert kinds(events) == ["assist", "pass", "pass", "steal", "turnover"]


def test_the_events_are_the_right_players():
    by_kind = {}
    for event in result()["events"]:
        by_kind.setdefault(event["kind"], []).append((event["from"]["number"], event["to"]["number"]))
    assert by_kind["steal"] == [("10", "23")]
    assert by_kind["turnover"] == [("23", "4")]
    assert by_kind["assist"] == [("4", "10")]
    assert sorted(by_kind["pass"]) == [("4", "10"), ("4", "10")]


def test_a_shot_in_between_is_a_rebound_not_a_turnover():
    shots = {"proposals": [{"id": 1, "frame": 72, "made": False}]}       # 2 shoots and misses, 4 rebounds
    events = bp.build(sequence(), TEAMS, JERSEYS, shots)["events"]
    assert "steal" not in kinds(events) and "assist" not in kinds(events)


def test_no_ball_means_no_holds_and_no_events():
    frames = [{"frame": f, "players": [{"id": 1, "x": 10, "y": 10}]} for f in range(50)]
    found = bp.build({"frames": frames}, TEAMS, JERSEYS, {})
    assert found["holds"] == [] and found["events"] == []


def test_a_short_touch_is_not_a_possession():
    frames = sequence()["frames"]
    for entry in frames[100:105]:                       # 3 touches it for 5 frames while the ball is loose
        entry["ball"] = {"x": 61, "y": 30}
    events = bp.build({"frames": frames}, TEAMS, JERSEYS, SHOTS)["events"]
    assert kinds(events) == ["assist", "pass", "pass", "steal", "turnover"]


def write_game(tmp_path, monkeypatch, review=None, possessions=None):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    folder = tmp_path / "g1"
    folder.mkdir()
    data = dict(result(), video="clips/g1.mp4")
    (folder / "ball_possessions.json").write_text(json.dumps(data))
    if review is not None:
        (folder / "review.json").write_text(json.dumps(review))
    if possessions is not None:
        (folder / "possessions.json").write_text(json.dumps(possessions))
    return data


def test_box_counts_from_tracking(tmp_path, monkeypatch):
    write_game(tmp_path, monkeypatch)
    counts = bp.box_counts("g1")
    assert counts[("Blue", "4")]["ast"] == 1
    assert counts[("Blue", "10")]["to"] == 1
    assert counts[("White", "23")] == {"ast": 0, "to": 1, "stl": 1}
    events = bp.counted_events("g1")
    assert all(not event["confirmed"] for event in events)


def test_rejected_events_are_not_counted_and_accepted_ones_are_confirmed(tmp_path, monkeypatch):
    data = result()
    steal = next(e for e in data["events"] if e["kind"] == "steal")
    assist = next(e for e in data["events"] if e["kind"] == "assist")
    review = {"suggestions": {f"steal:{steal['id']}": {"action": "rejected"},
                              f"assist:{assist['id']}": {"action": "accepted"}}}
    write_game(tmp_path, monkeypatch, review=review)
    events = bp.counted_events("g1")
    assert "steal" not in kinds(events)
    assert next(e for e in events if e["kind"] == "assist")["confirmed"] is True
    assert bp.box_counts("g1")[("White", "23")]["stl"] == 0


def test_the_hand_tag_wins_over_a_tracked_turnover(tmp_path, monkeypatch):
    # The coach tagged frames 60-110 (2 to 3.7 s) as one possession that ended in a missed shot.
    write_game(tmp_path, monkeypatch, possessions={"possessions": [{"start_s": 2.0, "end_s": 3.7, "outcome": "missed shot"}]})
    events = bp.counted_events("g1")
    assert "steal" not in kinds(events) and "turnover" in kinds(events)
    # Tagged as a turnover: the tracked one stays.
    (tmp_path / "g1" / "possessions.json").write_text(json.dumps(
        {"possessions": [{"start_s": 2.0, "end_s": 3.7, "outcome": "turnover"}]}))
    assert "steal" in kinds(bp.counted_events("g1"))


def test_run_writes_an_empty_file_without_positions(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "data_dir", lambda video: tmp_path)
    found = bp.run("clips/none.mp4")
    assert found["events"] == [] and (tmp_path / "ball_possessions.json").exists()


def test_the_stats_page_gets_tracked_columns_and_events():
    import api_stats
    box = {"players": [{"number": "4", "pts": 2}], "totals": {"pts": 2}}
    api_stats.add_tracked(box, {("Blue", "4"): {"ast": 1, "to": 0, "stl": 0}, ("Blue", "10"): {"ast": 0, "to": 1, "stl": 0}}, "Blue")
    assert box["totals"]["ast"] == 1 and box["totals"]["to"] == 1
    assert {line["number"] for line in box["players"]} == {"4", "10"}
    pbp = [{"id": 1, "time_s": 6.0, "score_us": 2, "score_them": 0}]
    event = {"kind": "turnover", "id": 3, "time_s": 4.0, "confirmed": False,
             "from": {"team": "Blue", "number": "10"}, "to": {"team": "White", "number": "5"}}
    rows = api_stats.with_events(pbp, [event], {"our_team": "Blue"})
    assert [row["row_kind"] for row in rows] == ["turnover", "shot"]
    assert rows[0]["watch_time"] == 4.0 and rows[0]["score_us"] == 0 and rows[0]["us"] is True


# ---------------------------------------------------------------- the coach's shots come first

def shot_files(folder, shots=None, review=None, proposals=None):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "shot_proposals.json").write_text(json.dumps(proposals or SHOTS))
    if shots is not None:
        (folder / "shots.json").write_text(json.dumps({"shots": shots}))
    if review is not None:
        (folder / "review.json").write_text(json.dumps(review))
    return folder


def events_around(folder):
    return bp.build(sequence(), TEAMS, JERSEYS, {"proposals": bp.shots_known(folder, 30)}, fps=30, stride=1)["events"]


def test_a_proposal_counts_until_the_coach_deals_with_it(tmp_path):
    assert bp.shots_known(shot_files(tmp_path / "a"), 30) == [{"frame": 185, "made": True}]
    assert "assist" in kinds(events_around(tmp_path / "a"))


def test_no_assist_for_a_made_shot_the_coach_rejected(tmp_path):
    folder = shot_files(tmp_path / "b", review={"suggestions": {"shot:1": {"action": "rejected"}}})
    assert bp.shots_known(folder, 30) == []
    assert "assist" not in kinds(events_around(folder))


def test_the_coachs_made_or_missed_wins_over_the_ball_tracks(tmp_path):
    # The coach tagged the same shot (frame 190, within 1.5 s of the proposal at 185) as a MISS.
    folder = shot_files(tmp_path / "c", shots=[{"id": 1, "frame": 190, "made": False, "source": "coach"}])
    assert bp.shots_known(folder, 30) == [{"frame": 190, "made": False}]
    assert "assist" not in kinds(events_around(folder))


def test_a_rebound_after_a_shot_only_the_coach_tagged_is_not_a_turnover(tmp_path):
    # 2 shoots at frame 72 and misses; 4 gets the rebound. The ball track proposed nothing there.
    with_tag = shot_files(tmp_path / "d", shots=[{"id": 1, "frame": 72, "made": False, "source": "coach"}])
    without = shot_files(tmp_path / "e")
    assert "steal" in kinds(events_around(without))
    assert "steal" not in kinds(events_around(with_tag))


def test_the_events_are_worked_out_again_when_the_coachs_shots_change(tmp_path, monkeypatch):
    import library
    folder = shot_files(tmp_path / "g9")
    (folder / "positions.json").write_text(json.dumps(sequence()))
    (folder / "teams.json").write_text(json.dumps(TEAMS))
    (folder / "jerseys.json").write_text(json.dumps(JERSEYS))
    (folder / "tracks.json").write_text(json.dumps({"video": "v", "fps": 30, "stride": 1, "frames": []}))
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "data_dir", lambda video: folder)
    monkeypatch.setattr(library, "video_of", lambda stem: "clips/g9.mp4")
    bp.run("clips/g9.mp4", quiet=True)
    assert "assist" in kinds(bp.fresh("g9")["events"])
    (folder / "review.json").write_text(json.dumps({"suggestions": {"shot:1": {"action": "rejected"}}}))
    assert "assist" not in kinds(bp.fresh("g9")["events"])           # rebuilt: the shot was rejected
    saved = json.loads((folder / "ball_possessions.json").read_text())
    assert saved["shots_used"] == [] and "assist" not in kinds(saved["events"])


def test_an_events_number_is_its_frame_so_decisions_stay_put():
    events = result()["events"]
    assert all(event["id"] == event["frame"] for event in events)
