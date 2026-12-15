"""AI Review, the tab after Game Footage: the coach's own calls lined up with the AI's, worked out on this computer.

Nothing here decides anything. Each place where the coach and the AI disagree becomes a FLAG with a short reason;
the coach steps through them and settles each one, either "mine is right" or "the AI is right" (which makes the
one change the flag names). The game's final stats wait until every flag is settled: until then Game Stats says
"Draft" and the season totals on Home leave the game out (or until the stats are locked on Final Review).

WHERE THE COACH'S CALLS COME FROM (source()):
    "footage"   the marks made on Game Footage (footage.py): every game marked there, and a game with nothing yet.
                "The AI is right" changes or adds a MARK, so Game Stats, the season totals and the training
                labels (which all read the marks) follow.
    "tags"      a game from before Game Footage: the shots tagged one by one (shots.json). Its flags work as they
                always did; "the AI is right" changes the tagged shot.

What is compared (every flag kind, its key, and what "the AI is right" does):
    missing_tag     a shot the ball track proposed (shot_proposals.json) with no shot of the coach near it and not
                    already turned down.                            key "missing_tag:p<proposal>" -> the shot is added
    missing_model   (tags only) a shot the coach tagged that no proposal is near. For a game marked on Game Footage
                    this is not a flag: the coach watched the whole game, so a shot the AI missed needs no decision.
                    Those are counted ("ai_missed") and told in the summary.
    made_miss       a shot of the coach's paired with a proposal whose made / missed call differs.
                                                                    key "made_miss:s<shot>"       -> made as the AI says
    shooter         a paired shot where the player nearest the ball has another number (same team).
                                                                    key "shooter:s<shot>"         -> the AI's number
    jersey          one of our shots whose number is not on the season's roster (never on a Training Film video:
                    its players are not the coach's).               key "jersey:s<shot>"          -> nothing to change
    two_three       a 2 or a 3 whose spot on the court says the other (a mark: the spot clicked on the court
                    picture, else where the AI saw the shooter stand).
                                                                    key "two_three:s<shot>"       -> the worth from the spot
    ai_steal, ai_turnover, ai_assist
                    a steal, turnover or assist the ball track saw (ball_possession.py) that the coach has not
                    marked and has not turned down. This is where the AI's plays are accepted or rejected.
                                                                    key "ai_<kind>:e<event>"      -> the play is added
"Mine is right" on a missing_tag or an ai_ play turns the AI's call down (review.json keeps that, so it is never
asked again and the AI's misses can be counted); the flag stays in the list, settled, and can be opened again.

A mark and an AI shot are the same shot when the mark is at most footage.MARK_EARLY_S before it or MARK_LATE_S after
it (the key is pressed a moment after the ball leaves the hand). A tagged shot: within SAME_SHOT_SECONDS.

Kept in data/<stem>/ai_review.json:
    {"resolved": {key: {"choice": "mine" | "model", "at"}}, "open": n, "total": n, "checked": "..."}
"open" is saved each time the flags are worked out, so the tab badge and the season totals can read it cheaply.

    flags(stem, video)                 {"flags": [...], "open", "total", "gate_open": bool, "summary": "...", "counts",
                                        "source", "ai_missed"}
    resolve(stem, video, key, choice)  the same, after the change
    open_count(stem)                   the saved count, or None when the game was never checked
    drafts(stems)                      the stems among these whose saved count says flags are still open
    ai_sides(stem, video, proposals)   what the AI says about each of its shots (shooter, points, spot)
"""
import datetime
import json
import math

import config
import footage
import library
import review
import shots
import suggestions

RECORD = "ai_review.json"
SAME_SHOT_SECONDS = suggestions.SAME_SHOT_SECONDS
KIND_WORDS = {"missing_tag": "Shot only the AI saw", "missing_model": "Shot the AI missed", "made_miss": "Made / missed",
              "shooter": "Shooter", "jersey": "Jersey number", "two_three": "2 vs 3",
              "ai_steal": "Steal only the AI saw", "ai_turnover": "Turnover only the AI saw", "ai_assist": "Assist only the AI saw"}
ORDER = list(KIND_WORDS)
EVENT_WORDS = {"steal": "steal", "turnover": "turnover", "assist": "assist"}


class Problem(Exception):
    """Something the coach can put right; the text says what."""


def now_text():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def path_of(stem):
    return config.DATA_DIR / stem / RECORD


def load(stem):
    try:
        data = json.loads(path_of(stem).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    data.setdefault("resolved", {})
    return data


def save(stem, data):
    path = path_of(stem)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    temp.replace(path)


def open_count(stem):
    data = load(stem)
    return data.get("open") if "open" in data else None


def drafts(stems):
    """The games among these whose last check left flags open (a game never checked is not a draft)."""
    return [stem for stem in stems if stem and (open_count(stem) or 0) > 0]


def clock(seconds):
    seconds = max(0, int(seconds or 0))
    return f"{seconds // 60}:{seconds % 60:02d}"


def made_words(made):
    return "made" if made is True else "missed" if made is False else "not sure"


def source(stem, video):
    """Where the coach's calls of this game are: "footage" (the Game Footage marks, and a game with nothing yet)
    or "tags" (a game from before, with tagged shots and no marks)."""
    if footage.has_marks(stem):
        return "footage"
    try:
        tagged = shots.load_shots(video).get("shots") or []
    except Exception:                       # not processed: no tagged shots either
        tagged = []
    return "tags" if tagged else "footage"


def side_names(stem):
    """{colour label of the AI: "us" | "them"}, as the marks name the two teams ({} when the colours are not known)."""
    try:
        who = library.sides(stem)
    except Exception:
        return {}
    names = {}
    for label in who.get("labels") or []:
        names[label] = "us" if label == who.get("our_team") else "them"
    return names


def team_word(team):
    return "Us" if team == "us" else "Them" if team == "them" else ""


# ---------------------------------------------------------------- what the two sides say

def proposals_of(stem):
    found = suggestions.read(config.DATA_DIR / stem / "shot_proposals.json", {})
    fps = found.get("fps") or 30
    return [dict(p, time_s=round(p["frame"] / fps, 2)) for p in found.get("proposals") or []], bool(found)


def rejected_keys(stem):
    done = review.load(stem).get("suggestions") or {}
    return {key for key, what in done.items() if isinstance(what, dict) and what.get("action") == "rejected"}


def roster_numbers(stem):
    info = library.game_info(stem) or {}
    season_id = info.get("season_id")
    try:
        names = library.roster_for(season_id) if season_id else {}
    except Exception:                       # no season, or a season that was deleted
        names = {}
    return set((names or {}).keys())


def our_team(stem):
    try:
        return library.sides(stem).get("our_team")
    except Exception:
        return None


def model_shooter(stem, video, proposal):
    """The player nearest the ball when the proposed shot started, as suggestions.accept_shot would choose: (team, number)."""
    try:
        moments = shots.load_moments(video)
        index = shots.look_at(moments, proposal["time_s"])
        player = suggestions.shooter_near(video, index, suggestions.ball_at(stem, proposal["frame"]))
    except Exception:                       # no positions for this game: the shooter cannot be compared
        return None
    return (player["team"], str(player["number"])) if player and player.get("number") else None


def match(tagged, proposals, same=None):
    """Pair each shot with a proposal: the one it came from (a model shot), else the nearest within SAME_SHOT_SECONDS.
    same(shot time, proposal time): another test for "the same shot" (footage.same_shot for Game Footage marks)."""
    same = same or (lambda shot_time, ai_time: abs(ai_time - shot_time) <= SAME_SHOT_SECONDS)
    paired, used = {}, set()
    by_key = {f"shot:{p['id']}": p for p in proposals}
    for shot in tagged:
        if shot.get("suggestion") in by_key:
            paired[shot["id"]] = by_key[shot["suggestion"]]
            used.add(by_key[shot["suggestion"]]["id"])
    for shot in sorted(tagged, key=lambda s: s.get("time_s") or 0):
        if shot["id"] in paired:
            continue
        near = [p for p in proposals if p["id"] not in used and same(shot.get("time_s") or 0, p["time_s"])]
        if near:
            best = min(near, key=lambda p: abs(p["time_s"] - shot["time_s"]))
            paired[shot["id"]] = best
            used.add(best["id"])
    return paired, used


# ---------------------------------------------------------------- what the AI says about its own shots and plays

def ai_sides(stem, video, proposals):
    """What the AI says about each of its shots: {proposal id: {"made", "hoop", "confidence", "team", "number",
    "worth", "spot"}}.

    The shooter is the player nearest the ball when the shot started, and the points come from where the shooter stood, the
    same way a proposal was always recorded (suggestions.accept_shot, shots.add_shot). "spot" is that place on one
    half court ({"across", "from_baseline"} in feet), for the shot chart. Each is None when it cannot be told (no
    positions, nobody near the ball).
    """
    try:
        moments, teams, court = shots.load_moments(video), shots.load_teams(video), shots.court_size(video)
    except Exception:                       # not processed far enough: only made / missed can be compared
        moments = teams = court = None
    ball = suggestions.read(config.DATA_DIR / stem / "ball.json", {}).get("frames") or []
    by_frame = {}
    for point in ball:
        by_frame.setdefault(point["frame"], point)
    sides = {}
    for proposal in proposals:
        side = {"made": proposal.get("made"), "hoop": proposal.get("hoop"), "confidence": proposal.get("confidence"),
                "team": None, "number": None, "worth": None, "spot": None}
        sides[proposal["id"]] = side
        if moments is None:
            continue
        try:
            index = shots.look_at(moments, proposal["time_s"])
            near = [by_frame[frame] for frame in range(proposal["frame"] - 6, proposal["frame"] + 7) if frame in by_frame]
            point = min(near, key=lambda p: abs(p["frame"] - proposal["frame"])) if near else None
            player = nearest_player(moments, teams, index, (point["x"], point["y"]) if point else None)
            if not player:
                continue
            side["team"], side["number"] = player["team"], player.get("number")
            spot = shots.find_position(moments, teams, index, player["tag"], player["team"], player.get("number"))
            view = shots.judge({"x_ft": spot[0], "y_ft": spot[1]}, court) if spot else None
            side["worth"] = view["worth"] if view else None
            if view:
                side["spot"] = {"across": round(view["across"], 1), "from_baseline": round(view["from_baseline"], 1)}
        except Exception:                   # one odd proposal does not stop the others
            continue
    return sides


def nearest_player(moments, teams, index, ball):
    """suggestions.shooter_near with the game's teams read once (load_teams reads big files on every call):
    the player with a team whose box is nearest the ball, as {"tag", "team", "number", "box"}, or None."""
    if ball is None:
        return None
    players = []
    for tag, *box in moments["boxes"][moments["frames"][index]]:
        team, number = teams["tags"].get(tag, (None, None))
        if team:
            players.append({"tag": tag, "team": team, "number": number, "box": box})

    def distance(player):
        x1, y1, x2, y2 = player["box"]
        return math.dist(ball, (min(max(ball[0], x1), x2), min(max(ball[1], y1), y2)))
    return min(players, key=distance) if players else None


def ai_events(stem):
    """The steals, turnovers and assists the ball track saw ([] before Colab has worked them out), each with
    "time_s", "key" ("steal:7") and "actor": the player the play is by (the one who took the ball for a steal,
    the one who lost it for a turnover, the passer for an assist)."""
    import ball_possession
    try:
        data = ball_possession.fresh(stem)
    except Exception:                       # the plays are a help, never a reason for the tab not to open
        return []
    fps = data.get("fps") or 30
    found = []
    for event in data.get("events") or []:
        if event.get("kind") not in ball_possession.KINDS_IN_REVIEW:
            continue
        actor = event["to"] if event["kind"] == "steal" else event["from"]
        found.append(dict(event, time_s=round(event["frame"] / fps, 2), key=f"{event['kind']}:{event['id']}", actor=actor))
    return found


def dealt_with(stem):
    """review.json's "suggestions": what the coach did with each of the AI's calls ({key: {"action", ...}})."""
    return review.load(stem).get("suggestions") or {}


def turn_down(stem, key, kind):
    """Keep that the coach turned one of the AI's calls down (never asked again; the AI's misses can be counted)."""
    record = review.load(stem)
    record.setdefault("accepted", [])
    record["suggestions"][key] = {"action": "rejected", "at": review.now_text(), "kind": kind, "on": "AI review"}
    review.save(stem, record)


def take_back(stem, key):
    """Forget what the coach did with one of the AI's calls (the flag was opened again)."""
    record = review.load(stem)
    if key in record["suggestions"]:
        record.setdefault("accepted", [])
        record["suggestions"].pop(key)
        review.save(stem, record)


def keep_accepted(stem, key, kind, more=None):
    record = review.load(stem)
    record.setdefault("accepted", [])
    record["suggestions"][key] = dict({"action": "accepted", "at": review.now_text(), "kind": kind, "on": "AI review"}, **(more or {}))
    review.save(stem, record)


# ---------------------------------------------------------------- the flags

def work_out(stem, video):
    """Every disagreement, settled or not, in game order: (flags, whether the ball track ran, facts).
    facts: {"source": "footage" | "tags", "ai_missed": the coach's shots the AI did not see (footage only)}."""
    if source(stem, video) == "footage":
        return work_out_marks(stem, video)
    return work_out_tags(stem, video)


def new_flag(found, kind, key, time_s, words, mine, model, fix, shot_id=None):
    found.append({"key": key, "kind": kind, "kind_words": KIND_WORDS[kind], "time_s": time_s, "clock": clock(time_s),
                  "words": words, "mine": mine, "model": model, "fix": fix, "shot_id": shot_id})


def who_of(person, names):
    """"#5 (Us)" for a player the AI names by colour label and number."""
    number = person.get("number")
    team = team_word(names.get(person.get("team")))
    return (f"#{number}" if number else "a player") + (f" ({team})" if team else "")


def work_out_marks(stem, video):
    """A game marked on Game Footage (or with nothing yet): the marks against the AI's shots and plays."""
    marks = footage.load(stem)["marks"]
    mine = [dict(mark, suggestion=mark.get("ai")) for mark in marks if mark["kind"] == "shot"]
    proposals, ran = proposals_of(stem)
    paired, used = match(mine, proposals, footage.same_shot)
    sides = ai_sides(stem, video, proposals) if proposals else {}
    names = side_names(stem)
    done = dealt_with(stem)
    resolved = load(stem)["resolved"]
    try:
        court = shots.court_size(video)
    except Exception:
        court = None
    import tag_learning
    import training_film
    low = tag_learning.min_confidence()          # the AI's shots under the learned cut-off are not asked about
    film = training_film.light(stem, video)
    roster = set() if film else roster_numbers(stem)
    found = []

    for proposal in proposals:
        key, flag_key = f"shot:{proposal['id']}", f"missing_tag:p{proposal['id']}"
        if proposal["id"] in used:
            continue
        settled = flag_key in resolved
        if not settled and (done.get(key, {}).get("action") == "rejected"
                            or (low is not None and float(proposal.get("confidence") or 0) < low)):
            continue
        side = sides.get(proposal["id"]) or {}
        team = names.get(side.get("team"))
        who = (f" by #{side['number']}" if side.get("number") else "") + (f" ({team_word(team)})" if team else "")
        new_flag(found, "missing_tag", flag_key, proposal["time_s"], "The AI saw a shot here that is not in your marks.",
                 "No shot marked", f"A shot, {made_words(proposal.get('made'))}{who}" + (f" at the {proposal['hoop']} hoop" if proposal.get("hoop") else ""),
                 {"action": "add_shot", "key": key})

    missed = 0
    for mark in mine:
        time_s, number = mark["time_s"], mark["number"]
        who = f"#{number or '?'}"
        proposal = paired.get(mark["id"])
        side = sides.get(proposal["id"]) if proposal is not None else None
        if proposal is None and ran and mark["worth"] != 1:
            missed += 1                         # the AI did not see it: nothing to settle, the mark stands
        if proposal is not None and not mark.get("ai"):
            if isinstance(proposal.get("made"), bool) and proposal["made"] != mark["made"]:
                new_flag(found, "made_miss", f"made_miss:s{mark['id']}", time_s, "Made or missed: you and the AI disagree.",
                         made_words(mark["made"]).capitalize(), made_words(proposal["made"]).capitalize() +
                         (f" ({proposal['called_by']})" if proposal.get("called_by") else ""),
                         {"action": "edit_mark", "changes": {"made": proposal["made"]}}, mark["id"])
            their = str(side["number"]) if side and side.get("number") else ""
            if number and their and names.get(side.get("team")) == mark["team"] and their != number and their.isdigit() and len(their) <= 2:
                new_flag(found, "shooter", f"shooter:s{mark['id']}", time_s, "Shooter: the AI has another number nearest the ball.",
                         f"{who} shot it", f"#{their} (nearest the ball)", {"action": "edit_mark", "changes": {"number": their}}, mark["id"])
        if roster and mark["team"] == "us" and number and number not in roster:
            new_flag(found, "jersey", f"jersey:s{mark['id']}", time_s, f"Jersey {who} is not on the season's roster.",
                     who, "A number on the roster", None, mark["id"])
        if mark["worth"] in (2, 3):
            from_spot = footage.spot_worth(mark, court) if court is not None else None
            if from_spot and from_spot != mark["worth"]:
                new_flag(found, "two_three", f"two_three:s{mark['id']}", time_s,
                         f"2 vs 3: you marked a {mark['worth']}, the spot you clicked says {from_spot}.",
                         f"{mark['worth']} points", f"{from_spot} points (from the spot)",
                         {"action": "edit_mark", "changes": {"worth": from_spot}}, mark["id"])
            elif not mark.get("spot") and not mark.get("ai") and side and side.get("worth") in (2, 3) and side["worth"] != mark["worth"]:
                new_flag(found, "two_three", f"two_three:s{mark['id']}", time_s,
                         f"2 vs 3: you marked a {mark['worth']}, where the AI saw the shooter stand says {side['worth']}.",
                         f"{mark['worth']} points", f"{side['worth']} points (from where the shooter stood)",
                         {"action": "edit_mark", "changes": {"worth": side["worth"]}}, mark["id"])

    for event in ai_events(stem):
        flag_key = f"ai_{event['kind']}:e{event['id']}"
        action = done.get(event["key"], {}).get("action")
        if action == "accepted" or (action == "rejected" and flag_key not in resolved):
            continue
        if any(mark["kind"] == event["kind"] and abs(mark["time_s"] - event["time_s"]) <= footage.EVENT_SECONDS for mark in marks):
            continue                            # the coach marked this play himself
        word = EVENT_WORDS[event["kind"]]
        new_flag(found, f"ai_{event['kind']}", flag_key, event["time_s"],
                 f"The AI saw {'an' if word[0] in 'aeiou' else 'a'} {word} here that is not in your marks.",
                 f"No {word} marked", f"{word.capitalize()} by {who_of(event['actor'], names)}",
                 {"action": "add_event", "key": event["key"]})
    found.sort(key=lambda f: (f["time_s"], ORDER.index(f["kind"])))
    return found, ran, {"source": "footage", "ai_missed": missed, "marked": len(mine)}


def work_out_tags(stem, video):
    """A game from before Game Footage: the tagged shots (shots.json) against the AI's shots and plays."""
    data = shots.load_shots(video)
    tagged = data.get("shots") or []
    court = shots.court_size(video)
    proposals, ran = proposals_of(stem)
    paired, used = match(tagged, proposals)
    rejected = rejected_keys(stem)
    roster = roster_numbers(stem)
    ours = our_team(stem)
    found = []

    def flag(kind, key, time_s, words, mine, model, fix, shot=None):
        new_flag(found, kind, key, time_s, words, mine, model, fix, shot["id"] if shot else None)

    for proposal in proposals:
        key = f"shot:{proposal['id']}"
        if proposal["id"] in used or key in rejected:
            continue
        flag("missing_tag", f"missing_tag:p{proposal['id']}", proposal["time_s"],
             "The model saw a shot here that is not in your tags.", "No shot tagged",
             f"A shot, {made_words(proposal.get('made'))}" + (f" at the {proposal['hoop']} hoop" if proposal.get("hoop") else ""),
             {"action": "accept_proposal", "key": key})

    for shot in tagged:
        time_s = shot.get("time_s") or 0
        who = f"#{shot.get('number') or '?'}"
        from_coach = shot.get("source", "coach") == "coach"
        proposal = paired.get(shot["id"])
        if from_coach and ran and proposal is None:
            flag("missing_model", f"missing_model:s{shot['id']}", time_s, "You tagged a shot the model did not see.",
                 f"{who} {made_words(shot.get('made'))}", "No shot", None, shot)
        if from_coach and proposal is not None:
            if isinstance(proposal.get("made"), bool) and proposal["made"] != shot.get("made"):
                flag("made_miss", f"made_miss:s{shot['id']}", time_s, "Made or missed: you and the model disagree.",
                     made_words(shot.get("made")).capitalize(), made_words(proposal["made"]).capitalize() +
                     (f" ({proposal['called_by']})" if proposal.get("called_by") else ""),
                     {"action": "edit", "changes": {"made": proposal["made"]}}, shot)
            them = model_shooter(stem, video, proposal)
            if them and them[0] == shot.get("team") and them[1] != str(shot.get("number") or ""):
                flag("shooter", f"shooter:s{shot['id']}", time_s, "Shooter: the player nearest the ball has another number.",
                     f"{who} shot it", f"#{them[1]} (nearest the ball)", {"action": "edit", "changes": {"number": them[1]}}, shot)
        if roster and ours and shot.get("team") == ours and str(shot.get("number") or "") not in roster:
            flag("jersey", f"jersey:s{shot['id']}", time_s, f"Jersey {who} is not on the season's roster.",
                 f"{who}", "A number on the roster", None, shot)
        if shot.get("kind") == "field goal" and shot.get("worth_from") == "coach":
            view = shots.judge(shot, court)
            if view and view["worth"] != shot.get("worth"):
                flag("two_three", f"two_three:s{shot['id']}", time_s, f"2 vs 3: you chose {shot.get('worth')}, its spot on the court says {view['worth']}.",
                     f"{shot.get('worth')} points", f"{view['worth']} points (from the spot)", {"action": "edit", "changes": {"worth": None}}, shot)

    # The AI's steals, turnovers and assists still waiting (they were accepted or rejected on Shot Review, which is
    # gone): "the AI is right" confirms one, "mine is right" takes it out of the box score.
    done = dealt_with(stem)
    resolved = load(stem)["resolved"]
    names = side_names(stem)
    for event in ai_events(stem):
        flag_key = f"ai_{event['kind']}:e{event['id']}"
        action = done.get(event["key"], {}).get("action")
        if action and flag_key not in resolved:
            continue
        word = EVENT_WORDS[event["kind"]]
        flag(f"ai_{event['kind']}", flag_key, event["time_s"],
             f"The model saw {'an' if word[0] in 'aeiou' else 'a'} {word} here. It counts from tracking until you say.",
             "Not confirmed", f"{word.capitalize()} by {who_of(event['actor'], names)}", {"action": "accept_event", "key": event["key"]})
    found.sort(key=lambda f: (f["time_s"], ORDER.index(f["kind"])))
    return found, ran, {"source": "tags", "ai_missed": 0, "marked": len(tagged)}


def summary_words(open_flags, total, ran, facts=None):
    """The summary at the top of the tab: plain counts, worked out here (no outside service)."""
    facts = facts or {"source": "tags", "ai_missed": 0, "marked": 0}
    mine = "marks" if facts["source"] == "footage" else "tags"
    missed = facts.get("ai_missed") or 0
    tail = (f" The AI missed {missed} of the {facts['marked']} shots you marked: nothing to do there, your marks stand "
            "and they teach the shot finder.") if missed else ""
    if not total:
        if facts["source"] == "footage" and not facts.get("marked") and not ran:
            return "Nothing to compare yet: mark the game on Game Footage, and get it through Colab for the AI's shots."
        if facts["source"] == "footage" and not ran:
            return ("The AI has not looked at this game yet (the ball track has not run), so there is nothing to compare "
                    "with your marks. Only jersey numbers and 2 vs 3 were checked. Nothing to settle.")
        return (f"No disagreements: your {mine} and the model agree." if ran
                else "The ball track has not run on this game, so only jersey numbers and 2 vs 3 were checked. Nothing to fix.") + tail
    if not open_flags:
        return ("The one flag is resolved." if total == 1 else f"All {total} flags resolved.") + " The stats are final." + tail
    counts = {}
    for flag in open_flags:
        counts[flag["kind_words"]] = counts.get(flag["kind_words"], 0) + 1
    parts = ", ".join(f"{n} {words[:1].lower() + words[1:]}" for words, n in counts.items())
    return f"{len(open_flags)} of {total} flags open: {parts}. The stats stay a draft until each one is resolved." + tail


def flags(stem, video):
    found, ran, facts = work_out(stem, video)
    data = load(stem)
    resolved = data["resolved"]
    for flag in found:
        flag["resolved"] = resolved.get(flag["key"])
    open_flags = [flag for flag in found if not flag["resolved"]]
    counts = {kind: sum(1 for f in open_flags if f["kind"] == kind) for kind in ORDER}
    if data.get("open") != len(open_flags) or data.get("total") != len(found):
        data.update({"open": len(open_flags), "total": len(found), "checked": now_text()})
        save(stem, data)
    return {"flags": found, "open": len(open_flags), "total": len(found), "gate_open": not open_flags,
            "ran": ran, "counts": counts, "summary": summary_words(open_flags, len(found), ran, facts),
            "source": facts["source"], "ai_missed": facts["ai_missed"], "marked": facts["marked"]}


# ---------------------------------------------------------------- settling a flag

def mark_from_proposal(stem, video, proposal):
    """The Game Footage mark for a shot only the AI saw: when, made or missed, who and from where, as the AI says."""
    side = ai_sides(stem, video, [proposal])[proposal["id"]]
    if not isinstance(side["made"], bool):
        raise Problem("The AI could not tell if this one went in: mark it on Game Footage instead.")
    team = side_names(stem).get(side["team"])
    if team is None:
        raise Problem("The AI could not tell who shot it: mark it on Game Footage instead.")
    number = str(side["number"] or "")
    marks = footage.load(stem)["marks"]
    return {"kind": "shot", "time_s": proposal["time_s"], "period": footage.period_at(marks, proposal["time_s"]), "team": team,
            "number": number if number.isdigit() and len(number) <= 2 else "", "made": side["made"],
            "worth": side["worth"] if side["worth"] in (2, 3) else 2, "spot": side["spot"], "ai": f"shot:{proposal['id']}"}


def add_ai_shot(stem, video, key):
    """Add the AI's shot to the marks ("the AI is right" on a shot only the AI saw). Returns the mark."""
    proposals, _ = proposals_of(stem)
    proposal = next((p for p in proposals if f"shot:{p['id']}" == key), None)
    if proposal is None:
        raise Problem("The AI's shot is not there any more. Reload the page.")
    try:
        mark = footage.add_mark(stem, mark_from_proposal(stem, video, proposal))
    except footage.Problem as problem:
        raise Problem(str(problem))
    keep_accepted(stem, key, "shot", {"mark_id": mark["id"], "made": mark["made"], "model_said": proposal.get("made"),
                                      "confidence": proposal.get("confidence")})
    return mark


def add_ai_event(stem, key):
    """Add the AI's steal, turnover or assist to the marks. Returns the mark."""
    event = next((e for e in ai_events(stem) if e["key"] == key), None)
    if event is None:
        raise Problem("The AI's play is not there any more. Reload the page.")
    team = side_names(stem).get(event["actor"].get("team"))
    if team is None:
        raise Problem("The AI could not tell which team this was: mark it on Game Footage instead.")
    number = str(event["actor"].get("number") or "")
    marks = footage.load(stem)["marks"]
    try:
        mark = footage.add_mark(stem, {"kind": event["kind"], "time_s": event["time_s"], "period": footage.period_at(marks, event["time_s"]),
                                       "team": team, "number": number if number.isdigit() and len(number) <= 2 else "", "ai": key})
    except footage.Problem as problem:
        raise Problem(str(problem))
    keep_accepted(stem, key, event["kind"], {"mark_id": mark["id"], "confidence": event.get("confidence")})
    return mark


def apply_fix(stem, video, flag):
    """Make the one change a flag names ("the AI is right")."""
    fix = flag["fix"]
    if not fix:
        raise Problem("There is nothing to change for this one: fix it on Game Footage, or keep yours.")
    try:
        if fix["action"] == "accept_proposal":
            suggestions.act(stem, video, fix["key"], "accept")
        elif fix["action"] == "accept_event":
            keep_accepted(stem, fix["key"], flag["kind"][3:])
        elif fix["action"] == "edit":
            shots.edit_shot(video, flag["shot_id"], fix["changes"])
        elif fix["action"] == "add_shot":
            add_ai_shot(stem, video, fix["key"])
        elif fix["action"] == "add_event":
            add_ai_event(stem, fix["key"])
        elif fix["action"] == "edit_mark":
            footage.edit_mark(stem, flag["shot_id"], fix["changes"])
    except (shots.Problem, review.Problem, footage.Problem) as problem:
        raise Problem(str(problem))


def resolve(stem, video, key, choice):
    """Settle one flag: "mine" keeps the coach's call as it is; "model" makes the flag's one change first;
    "reopen" opens a settled flag again (and takes back the turning down of an AI call)."""
    if choice not in ("mine", "model", "reopen"):
        raise Problem("Choose: mine is right, or the AI is right.")
    found, _, facts = work_out(stem, video)
    data = load(stem)
    flag = next((f for f in found if f["key"] == key), None)
    if choice == "reopen":
        was = data["resolved"].pop(key, None)
        save(stem, data)
        if flag is not None and was and was.get("choice") == "mine" and flag["fix"] and flag["fix"].get("key") \
                and (facts["source"] == "footage" or flag["kind"].startswith("ai_")):
            take_back(stem, flag["fix"]["key"])
        return flags(stem, video)
    if flag is None:
        raise Problem("That flag is not there any more (your marks changed). The list is up to date now.")
    if choice == "model":
        apply_fix(stem, video, flag)
    elif flag["kind"] == "missing_tag" or flag["kind"].startswith("ai_"):
        # The coach says it did not happen: the AI's call is turned down, and never asked again.
        if facts["source"] == "footage" or flag["kind"].startswith("ai_"):
            turn_down(stem, flag["fix"]["key"], "shot" if flag["kind"] == "missing_tag" else flag["kind"][3:])
        else:
            try:
                suggestions.act(stem, video, flag["fix"]["key"], "reject")
            except review.Problem:
                pass
    data = load(stem)
    data["resolved"][key] = {"choice": choice, "at": now_text()}
    save(stem, data)
    return flags(stem, video)


def resolve_all(stem, video, kind):
    """"Mine is right" for every open flag of one kind at once (the AI's steals, turnovers and assists come many at
    a time, and most are not real). Returns the flags after."""
    if kind not in KIND_WORDS:
        raise Problem("Which kind of flag?")
    reply = flags(stem, video)
    for flag in reply["flags"]:
        if flag["kind"] == kind and not flag["resolved"]:
            reply = resolve(stem, video, flag["key"], "mine")
    return reply
