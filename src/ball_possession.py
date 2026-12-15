"""Who has the ball, from the ball track: possession, passes, turnovers, steals and assists (item 10). No new model.

    python src/ball_possession.py --video clips/test.mp4

(The spec named this src/possessions.py, but that file already holds the possessions the coach tags by hand on the
Tag page. This is the tracked side, kept apart: it writes ball_possessions.json, not possessions.json.)

From data/<video>/positions.json (court feet: the players and, from the ball stage, the ball), teams.json (who is
on which team), jerseys.json (their numbers) and shot_proposals.json (the shots, with made or missed from
shot_outcome.py), it works out:

    POSSESSION   the player whose foot point is nearest the ball, with the ball within HOLD_FT (4 ft), for at
                 least HOLD_FRAMES (10) frames in a row. Loose ball otherwise. One player's holds with breaks of
                 DRIBBLE_BREAK_FRAMES (20) frames or less between them are one possession (dribbling).
    PASS         the ball goes from one player to a teammate, with no shot in between.
    TURNOVER     it goes to a player of the other team, with no shot in between.
    STEAL        a turnover where the player who took it was within STEAL_FT (6 ft) of the one who lost it.
    ASSIST       a pass whose receiver scores (a made shot) within ASSIST_FRAMES (90) frames of the catch, holding
                 the ball until the shot with no break longer than DRIBBLE_BREAK_FRAMES.

Writes data/<video>/ball_possessions.json
    {"video", "fps", "made_by": "ball_track",
     "holds": [{"player", "team", "number", "start", "end"}]              (frames of the game video)
     "events": [{"id", "frame", "kind": "pass" | "turnover" | "steal" | "assist",
                 "from": {"player", "team", "number"}, "to": {...}, "confidence"}]}
Every event is a SUGGESTION: the box score's AST, TO and STL count them "from tracking" until the coach confirms
or rejects them in the Camera review queue (turnovers, steals and assists are listed there). Where the coach
tagged a possession by hand with an outcome (possessions.json), the hand tag wins: a tracked turnover inside a hand
possession that the coach says was scored or missed is not counted.
"""
import argparse
import math

import config

HOLD_FT = 4.0
HOLD_FRAMES = 10
DRIBBLE_BREAK_FRAMES = 20
STEAL_FT = 6.0
ASSIST_FRAMES = 90
KINDS_IN_REVIEW = ("turnover", "steal", "assist")


def read(path, default):
    try:
        value = config.load_json(path)
    except (OSError, ValueError, SystemExit):
        return default
    return value if isinstance(value, type(default)) else default


# ---------------------------------------------------------------- who holds the ball

def nearest_holder(entry):
    """(player id, distance) of the player nearest the ball in one positions.json frame, or None."""
    ball = entry.get("ball")
    players = entry.get("players") or []
    if not ball or not players:
        return None
    best = min(players, key=lambda p: math.dist((p["x"], p["y"]), (ball["x"], ball["y"])))
    return best["id"], math.dist((best["x"], best["y"]), (ball["x"], ball["y"]))


def holds_of(frames, stride=1, hold_ft=HOLD_FT, hold_frames=HOLD_FRAMES, break_frames=DRIBBLE_BREAK_FRAMES):
    """The possessions: [{"player", "start", "end"}] in frame order, holds of one player with short breaks joined."""
    runs = []
    current = None
    for entry in sorted(frames, key=lambda e: e["frame"]):
        found = nearest_holder(entry)
        holder = found[0] if found and found[1] <= hold_ft else None
        frame = entry["frame"]
        if current and holder == current["player"] and frame - current["end"] <= stride:
            current["end"] = frame
            continue
        if current:
            runs.append(current)
        current = {"player": holder, "start": frame, "end": frame} if holder is not None else None
    if current:
        runs.append(current)
    runs = [run for run in runs if run["end"] - run["start"] + stride >= hold_frames]
    joined = []
    for run in runs:
        if joined and joined[-1]["player"] == run["player"] and run["start"] - joined[-1]["end"] <= break_frames:
            joined[-1]["end"] = run["end"]
        else:
            joined.append(dict(run))
    return joined


def spot_of(frames_by_number, player, frame):
    entry = frames_by_number.get(frame) or {}
    for spot in entry.get("players") or []:
        if spot["id"] == player:
            return spot["x"], spot["y"]
    return None


# ---------------------------------------------------------------- the events

def events_of(holds, team_of, number_of, shots, frames_by_number, assist_frames=ASSIST_FRAMES,
              break_frames=DRIBBLE_BREAK_FRAMES, steal_ft=STEAL_FT):
    """Passes, turnovers, steals and assists from the holds. shots: [{"frame", "made"}] (the moment the ball left
    the shooter's hands, from shot_proposals.json)."""
    def who(player):
        return {"player": player, "team": team_of(player), "number": number_of(player)}

    events = []
    for before, after in zip(holds, holds[1:]):
        if before["player"] == after["player"]:
            continue                        # the same player again after a long loose ball: nothing changed hands
        if any(before["start"] <= shot["frame"] <= after["start"] for shot in shots):
            continue                        # a shot came in between: a rebound, not a pass or a turnover
        giver, taker = who(before["player"]), who(after["player"])
        if giver["team"] is None or taker["team"] is None:
            continue
        gap = after["start"] - before["end"]
        sure = round(max(0.3, 1 - gap / 60), 2)          # a long loose ball between the two: less sure
        if giver["team"] == taker["team"]:
            event = {"frame": after["start"], "kind": "pass", "from": giver, "to": taker, "confidence": sure}
            made = [shot for shot in shots if shot.get("made") is True
                    and after["start"] <= shot["frame"] <= min(after["start"] + assist_frames, after["end"] + break_frames)]
            events.append(event)
            if made:
                events.append({"frame": made[0]["frame"], "kind": "assist", "from": giver, "to": taker,
                               "confidence": round(sure * 0.9, 2)})
            continue
        lost_at, taken_at = spot_of(frames_by_number, before["player"], before["end"]), \
            spot_of(frames_by_number, after["player"], before["end"])
        close = lost_at is not None and taken_at is not None and math.dist(lost_at, taken_at) <= steal_ft
        events.append({"frame": after["start"], "kind": "steal" if close else "turnover", "from": giver, "to": taker,
                       "confidence": sure})
    events.sort(key=lambda e: (e["frame"], e["kind"]))
    # An event's "id" is its frame (not its place in the list): the coach's confirm or reject is kept under
    # "<kind>:<id>", and this file is written again whenever the stats run or a shot is tagged.
    used = set()
    for event in events:
        number = int(event["frame"])
        while (event["kind"], number) in used:
            number += 1
        used.add((event["kind"], number))
        event["id"] = number
    return events


SAME_SHOT_SECONDS = 1.5         # a tagged shot this close to a proposal is the same shot (as in suggestions.py)


def shots_known(folder, fps=30):
    """The shots the events are worked out around: [{"frame", "made"}], in frame order.

    What the coach says comes first: every shot marked on Game Footage (footage_marks.json), or for a game from
    before every shot in shots.json (tagged by hand, or a suggestion accepted), with the coach's made or missed. A proposal of the ball track counts only while the coach has not dealt with it:
    not rejected (review.json), and no tagged shot within SAME_SHOT_SECONDS of it. So a rebound after a shot the
    ball track missed is not a turnover, and no assist is given for a "made" shot the coach rejected or called a miss.
    """
    tagged = [shot for shot in read(folder / "shots.json", {}).get("shots") or []
              if isinstance(shot, dict) and isinstance(shot.get("frame"), (int, float))]
    marks = read(folder / "footage_marks.json", {}).get("marks") or []
    if marks:
        # Marked on Game Footage (footage.py): those marks are the coach's shots, each at its moment of the video.
        tagged = [{"frame": int(round(float(mark["time_s"]) * fps)), "made": bool(mark.get("made"))} for mark in marks
                  if isinstance(mark, dict) and mark.get("kind") == "shot" and isinstance(mark.get("time_s"), (int, float))]
    done = read(folder / "review.json", {}).get("suggestions") or {}
    shots = [{"frame": int(shot["frame"]), "made": bool(shot.get("made"))} for shot in tagged]
    for proposal in read(folder / "shot_proposals.json", {}).get("proposals") or []:
        if f"shot:{proposal.get('id')}" in done:
            continue                    # accepted (then it is in shots.json) or rejected (then it was no shot)
        if any(abs(shot["frame"] - proposal["frame"]) <= SAME_SHOT_SECONDS * fps for shot in tagged):
            continue
        shots.append({"frame": int(proposal["frame"]), "made": proposal.get("made")})
    return sorted(shots, key=lambda shot: shot["frame"])


def build(positions, teams, jerseys, proposals, fps=30, stride=1):
    """ball_possessions.json's contents from the four files' contents. No files. proposals: {"proposals": [{"frame",
    "made"}]}, the shots to work around (run() gives shots_known in this shape)."""
    frames = positions.get("frames") or []
    by_number = {entry["frame"]: entry for entry in frames}
    labels = {str(k): (v or {}).get("label") for k, v in (teams.get("teams") or {}).items()}

    def team_of(player):
        side = (teams.get("tracks") or {}).get(str(player))
        return labels.get(str(side)) if side is not None else None

    def number_of(player):
        entry = (jerseys.get("tracks") or {}).get(str(player))
        return (entry or {}).get("number") if isinstance(entry, dict) else None

    holds = holds_of(frames, stride)
    shots = [{"frame": p["frame"], "made": p.get("made")} for p in proposals.get("proposals") or []]
    events = events_of(holds, team_of, number_of, shots, by_number)
    return {"fps": fps, "made_by": "ball_track",
            "holds": [dict(hold, team=team_of(hold["player"]), number=number_of(hold["player"])) for hold in holds],
            "events": events}


def head_numbers(tracks_file):
    """(fps, stride) from the first bytes of tracks.json (tens of megabytes for a full game; its small keys come
    first). (30, 1) when they cannot be read."""
    import re
    try:
        with open(tracks_file, "r", encoding="utf-8", errors="replace") as file:
            head = file.read(4096)
    except OSError:
        return 30, 1
    fps, stride = re.search(r'"fps"\s*:\s*([0-9.]+)', head), re.search(r'"stride"\s*:\s*([0-9]+)', head)
    return (float(fps.group(1)) if fps else 30), (int(stride.group(1)) if stride else 1)


def fresh(stem):
    """ball_possessions.json's contents, worked out again first when the shots it was made around are not the ones
    known now (the coach tagged, accepted, rejected or deleted a shot since). {} before the stats stage."""
    folder = config.DATA_DIR / stem
    data = read(folder / "ball_possessions.json", {})
    if not data or data.get("note") == "no positions":
        return data
    if data.get("shots_used") != shots_known(folder, data.get("fps") or 30):
        try:
            import library
            video = library.video_of(stem)
            if video:
                data = run(video, quiet=True)
        except Exception as problem:            # noqa: BLE001 - the old events are better than a broken screen
            print(f"  (the ball possessions of {stem} were not worked out again: {problem})")
    return data


def run(video=config.DEFAULT_VIDEO, quiet=False):
    folder = config.data_dir(video)
    positions = read(folder / "positions.json", {})
    if not positions.get("frames"):
        print("  No positions yet: who had the ball is worked out after the court view (tactical) stage.")
        empty = {"video": video, "made_by": "ball_track", "holds": [], "events": [], "note": "no positions"}
        config.save_json(folder / "ball_possessions.json", empty, indent=1)
        return empty
    fps, stride = head_numbers(folder / "tracks.json")
    shots = shots_known(folder, fps)
    result = build(positions, read(folder / "teams.json", {}), read(folder / "jerseys.json", {}),
                   {"proposals": shots}, fps=fps, stride=stride)
    result["video"] = video
    result["shots_used"] = shots             # fresh() works the events out again when the coach's shots change
    config.save_json(folder / "ball_possessions.json", result, indent=1)
    counts = {kind: sum(1 for e in result["events"] if e["kind"] == kind) for kind in ("pass", "turnover", "steal", "assist")}
    if quiet:
        return result
    print(f"  Ball possession from tracking: {len(result['holds'])} holds, {counts['pass']} passes, "
          f"{counts['turnover'] + counts['steal']} turnovers ({counts['steal']} steals), {counts['assist']} assists")
    return result


# ---------------------------------------------------------------- what the screens use

def hand_windows(stem):
    """The coach's hand-tagged possessions with an outcome: [(start_s, end_s, outcome)]."""
    found = read(config.DATA_DIR / stem / "possessions.json", {}).get("possessions") or []
    return [(p.get("start_s", 0), p.get("end_s", 0), p.get("outcome")) for p in found if p.get("outcome")]


def counted_events(stem):
    """The tracked events the box score counts: not rejected by the coach, and not over-ruled by a hand-tagged
    possession. Each with "time_s" and "confirmed" (accepted in the review queue)."""
    import review
    data = fresh(stem)
    fps = data.get("fps") or 30
    done = review.load(stem).get("suggestions") or {}
    windows = hand_windows(stem)
    kept = []
    for event in data.get("events") or []:
        key = f"{event['kind']}:{event['id']}"
        if done.get(key, {}).get("action") == "rejected":
            continue
        time_s = round(event["frame"] / fps, 2)
        if event["kind"] in ("turnover", "steal"):
            if any(start <= time_s <= end and outcome != "turnover" for start, end, outcome in windows):
                continue                       # the coach says this possession was a shot: the hand tag wins
        kept.append(dict(event, time_s=time_s, confirmed=done.get(key, {}).get("action") == "accepted"))
    return kept


def box_counts(stem):
    """{(team, number): {"ast", "to", "stl"}} from the counted events."""
    counts = {}

    def line(person):
        return counts.setdefault((person["team"], str(person.get("number") or "?")), {"ast": 0, "to": 0, "stl": 0})
    for event in counted_events(stem):
        if event["kind"] == "assist":
            line(event["from"])["ast"] += 1
        elif event["kind"] in ("turnover", "steal"):
            line(event["from"])["to"] += 1
            if event["kind"] == "steal":
                line(event["to"])["stl"] += 1
    return counts


def parse_args():
    parser = argparse.ArgumentParser(description="Possession, passes, turnovers, steals and assists from the ball track.")
    parser.add_argument("--video", default=config.DEFAULT_VIDEO, help="video file (default clips/test.mp4)")
    return parser.parse_args()


if __name__ == "__main__":
    run(parse_args().video)
