"""The models' suggestions for the Camera screen's review queue, and what the coach did with each.

Every call a model makes about a game is a SUGGESTION until the coach accepts it, fixes it or rejects it. They are
listed least sure first, so the coach's time goes where the models are most likely wrong. What the coach did is kept
in review.json's "suggestions" (review.py): an accepted suggestion becomes a record (a shot, with source "model"), a
rejected one stays rejected and is never suggested again.

Kinds of suggestion (a new kind is a loader in LOADERS and an entry in ACCEPTERS):
    turnover, steal, assist   from ball_possession.py (ball_possessions.json). Accepting one marks it confirmed;
            rejecting it takes it out of the box score's AST, TO and STL.
    shot    a shot the ball track proposed (ball_stage.py: shot_proposals.json). Accepting it records a shot with
            source "model", "suggested_by": "ball_track" and the proposal's confidence. Made or missed is the
            track's own guess unless the coach says otherwise; the shooter is the player nearest the ball when it
            started toward the hoop. Made or missed is shot_outcome.py's call (the rim rule, or the net classifier),
            kept on the shot as "model_call" next to the coach's "made". A proposal the coach already tagged by hand (a coach shot within a second of it)
            is not suggested: the coach's own tag wins.

A suggestion, as the Camera screen gets it:
    {"key": "shot:3", "kind": "shot", "id": 3, "frame", "time_s", "confidence", "made", "hoop", "words"}
"""
import math

import config
import review
import shots

# A coach's shot this close in time to a proposal is the same shot (seconds).
SAME_SHOT_SECONDS = 1.5


def key_of(kind, number):
    return f"{kind}:{number}"


def read(path, default):
    try:
        value = config.load_json(path)
    except (OSError, ValueError, SystemExit):
        return default
    return value if isinstance(value, type(default)) else default


# ---------------------------------------------------------------- what the models suggest

def shot_suggestions(stem):
    """The ball track's shot proposals for one game, as suggestions."""
    found = read(config.DATA_DIR / stem / "shot_proposals.json", {})
    fps = found.get("fps") or 30
    import tag_learning
    cut = tag_learning.min_confidence()      # learned from the coach's marks (Model Training > Learn from your marks)
    listed = []
    for proposal in found.get("proposals") or []:
        if cut is not None and float(proposal.get("confidence") or 0) < cut:
            continue
        made = proposal.get("made")
        result = "made" if made is True else ("missed" if made is False else "made or missed not sure")
        if made is not None and proposal.get("called_by"):
            result += f" ({proposal['called_by']})"
        hoop = proposal.get("hoop")
        listed.append({"key": key_of("shot", proposal["id"]), "kind": "shot", "id": proposal["id"],
                       "frame": proposal["frame"], "time_s": round(proposal["frame"] / fps, 2),
                       "confidence": proposal.get("confidence", 0), "made": made, "hoop": hoop,
                       "call": proposal.get("call"), "called_by": proposal.get("called_by"),
                       "words": f"Shot at the {hoop} hoop, {result}" if hoop else f"Shot, {result}"})
    return listed


def tracking_suggestions(stem):
    """Turnovers, steals and assists from ball_possession.py, as suggestions (passes are not asked about)."""
    import ball_possession
    data = ball_possession.fresh(stem)          # worked out again when the coach's shots changed
    fps = data.get("fps") or 30
    listed = []
    for event in data.get("events") or []:
        if event["kind"] not in ball_possession.KINDS_IN_REVIEW:
            continue
        giver, taker = event["from"], event["to"]

        def name(person):
            return f"#{person['number']}" if person.get("number") else f"player {person['player']}"
        words = {"turnover": f"Turnover: {name(giver)} ({giver['team']}) lost it to {name(taker)} ({taker['team']})",
                 "steal": f"Steal: {name(taker)} ({taker['team']}) took it from {name(giver)} ({giver['team']})",
                 "assist": f"Assist: {name(giver)} to {name(taker)} ({taker['team']}), who scored"}[event["kind"]]
        listed.append({"key": key_of(event["kind"], event["id"]), "kind": event["kind"], "id": event["id"],
                       "frame": event["frame"], "time_s": round(event["frame"] / fps, 2),
                       "confidence": event.get("confidence", 0), "made": None, "words": words})
    return listed


LOADERS = {"shot": shot_suggestions, "tracking": tracking_suggestions}


def coach_shot_times(stem):
    data = read(config.DATA_DIR / stem / "shots.json", {})
    return [shot.get("time_s", 0) for shot in data.get("shots") or [] if shot.get("source", "coach") == "coach"]


def everything(stem):
    """Every suggestion for the game, whatever the coach did with it."""
    listed = []
    for loader in LOADERS.values():
        listed += loader(stem)
    return listed


def waiting(stem, done=None):
    """The suggestions the coach has not accepted or rejected yet, least sure first."""
    done = review.load(stem)["suggestions"] if done is None else done
    tagged = coach_shot_times(stem)
    left = []
    for suggestion in everything(stem):
        if suggestion["key"] in done:
            continue
        if suggestion["kind"] == "shot" and any(abs(time - suggestion["time_s"]) <= SAME_SHOT_SECONDS for time in tagged):
            continue
        left.append(suggestion)
    left.sort(key=lambda s: (s["confidence"], s["time_s"]))
    return left


def find(stem, key):
    for suggestion in everything(stem):
        if suggestion["key"] == key:
            return suggestion
    raise review.Problem("That suggestion is not there any more. Reload the page.")


# ---------------------------------------------------------------- accepting and rejecting

def ball_at(stem, frame):
    """(x, y) of the ball at a frame from ball.json (the nearest point within a few frames), or None."""
    points = read(config.DATA_DIR / stem / "ball.json", {}).get("frames") or []
    near = [point for point in points if abs(point["frame"] - frame) <= 6]
    if not near:
        return None
    point = min(near, key=lambda p: abs(p["frame"] - frame))
    return point["x"], point["y"]


def shooter_near(video, index, ball):
    """The player (from shots.players_at) whose box is nearest the ball, with a team; None when there is none."""
    players = [player for player in shots.players_at(video, index) if player["team"]]
    if not players or ball is None:
        return None

    def distance(player):
        x1, y1, x2, y2 = player["box"]
        return math.dist(ball, (min(max(ball[0], x1), x2), min(max(ball[1], y1), y2)))
    return min(players, key=distance)


def accept_shot(stem, video, suggestion, made=None):
    """Record the proposed shot. Returns the shot."""
    made = suggestion["made"] if made is None else bool(made)
    if made is None:
        raise review.Problem("The ball track could not tell if this one went in. Press Made or Missed.")
    moments = shots.load_moments(video)
    index = shots.look_at(moments, suggestion["time_s"])
    shooter = shooter_near(video, index, ball_at(stem, suggestion["frame"]))
    if shooter is None:
        raise review.Problem("No player with a team is near the ball here. Press Fix to tag who shot it.")
    shot = shots.add_shot(video, index, shooter["team"], shooter["number"], made, tag=shooter["tag"], source="model",
                          extra={"suggested_by": "ball_track", "confidence": suggestion["confidence"],
                                 "suggestion": suggestion["key"],
                                 # the model's call kept next to the coach's (shot_outcome.agreement)
                                 "model_call": suggestion.get("call"), "model_made": suggestion.get("made")})
    review.accept(stem, shot["id"])
    return shot


def accept_tracked(stem, video, suggestion, made=None):
    """A turnover, steal or assist the coach confirms: it is counted as confirmed (ball_possession.counted_events)."""
    return {}


ACCEPTERS = {"shot": accept_shot, "turnover": accept_tracked, "steal": accept_tracked, "assist": accept_tracked}


def act(stem, video, key, action, made=None):
    """Accept or reject one suggestion ("accept" / "reject"), or reject every one still waiting ("reject_rest").
    Returns what was recorded, as review.json keeps it."""
    record = review.load(stem)
    if action == "reject_rest":
        for suggestion in waiting(stem, record["suggestions"]):
            record["suggestions"][suggestion["key"]] = {"action": "rejected", "at": review.now_text(), "all": True}
        review.save(stem, record)
        return {"action": "rejected"}
    if action not in ("accept", "reject"):
        raise review.Problem("Accept or reject?")
    suggestion = find(stem, key)
    if key in record["suggestions"]:
        raise review.Problem("That suggestion was already dealt with. Reload the page.")
    entry = {"action": "rejected" if action == "reject" else "accepted", "at": review.now_text(),
             "kind": suggestion["kind"], "confidence": suggestion["confidence"]}
    if action == "accept":
        try:
            made_record = ACCEPTERS[suggestion["kind"]](stem, video, suggestion, made)
        except shots.Problem as problem:
            raise review.Problem(str(problem))
        if suggestion["kind"] == "shot":
            entry["shot_id"] = made_record.get("id")
            entry["made"] = made_record.get("made")
            entry["model_said"] = suggestion.get("made")
            record = review.load(stem)          # accept_shot saved review.json too
    record["suggestions"][key] = entry
    review.save(stem, record)
    return entry
