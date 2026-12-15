"""Final Review, the last tab of a game: the coach's calls matched against the AI's shots, one moment at a time.

A MOMENT is one shot as either side saw it: a shot of the coach's and the ball track's shot proposal near it
(shot_proposals.json), paired exactly as AI Review pairs them (ai_review.match). The coach's shots are the ones
marked on Game Footage (footage.py); for a game from before Game Footage, the ones tagged one by one (shots.json).
A proposal with no shot of the coach's near it is a moment with the coach's side missing.

A moment MATCHES when both sides saw the shot and agree on made or missed, on the points (2 or 3; free throws are
not compared, the AI cannot tell one) and on the shooter when both know who it was. Otherwise it DIFFERS, and the coach
decides which to keep:
    "mine"  the coach's call stays as it is (nothing changes; a shot the coach did not mark stays out)
    "ai"    the AI's call is used: a shot only the AI saw is added to the coach's marks (ai_review.add_ai_shot), a
            marked shot gets the AI's made / points / shooter (footage.edit_mark), so the stats follow. For a
            game from before, the tagged shots are changed the same way (suggestions.act, shots.edit_shot).
A shot the coach marked that the AI did not see is "mine_only": the coach watched the whole game, so there is
nothing to decide and the mark stands. (For a game from before, with tags, it still asks, as it always did.)
A decision made earlier counts here too: an AI Review flag settled as "mine is right" (or, for a game from before,
a proposal rejected on Shot Review) is the coach's "mine" already.
When the ball track has not run on the game there is nothing to match: the coach's shots are listed "not checked".

Once every difference has a decision the coach LOCKS the final stats. A locked game counts in the season totals even
while AI Review still has open flags (library.season_summary), and its step 5, Reviewed, is done (pipeline.py);
unlocking takes it back to ready for review.

Kept in data/<stem>/final_review.json:
    {"decisions": {moment key: {"use": "mine" | "ai", "at"}}, "locked": bool, "locked_at", "unlocked_at"}
A moment's key is "p<proposal id>" when the AI saw it, else "s<shot id>", so it stays the same after "Use AI" adds
the shot.

    work_out(stem, video)          every moment, in game order, with its status and decision, and the counts
    decide(stem, video, key, use)  the same, after the decision (and the change it makes)
    lock(stem, video) / unlock(stem)
    locked(stem)                   True once the coach locked the final stats (cheap: one small file)
    compare(mine, ai)              what differs between the two sides of a moment (a pure function)
"""
import datetime
import json
import math

import ai_review
import config
import footage
import review
import shots
import suggestions

RECORD = "final_review.json"
USES = ("mine", "ai")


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
    if not isinstance(data.get("decisions"), dict):
        data["decisions"] = {}
    return data


def save(stem, data):
    path = path_of(stem)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    temp.replace(path)


def locked(stem):
    return bool(stem) and bool(load(stem).get("locked"))


# ---------------------------------------------------------------- the two sides of a moment

def made_word(made):
    return "Made" if made is True else "Missed" if made is False else "Not sure"


def compare(mine, ai):
    """What differs between the coach's side and the AI's side of a moment: a list of words, empty when they match.

    mine   {"made", "worth", "team", "number", "kind"} of the tagged shot, or None when the coach did not tag one
    ai     {"made", "worth", "team", "number"} of the AI's shot (None where it does not know), or None when it saw none
    """
    if mine is None and ai is None:
        return []
    if mine is None:
        return ["not in your tags"]
    if ai is None:
        return ["the AI saw no shot"]
    found = []
    if ai.get("made") != mine.get("made"):
        found.append("made or missed")
    if mine.get("kind") != "free throw" and mine.get("worth") and ai.get("worth") and mine["worth"] != ai["worth"]:
        found.append("2 or 3")
    if mine.get("number") and ai.get("number") and (mine.get("team"), str(mine["number"])) != (ai.get("team"), str(ai["number"])):
        found.append("shooter")
    return found


# What the AI says about each of its shots, and the player nearest the ball: worked out by AI Review (ai_review.py).
ai_sides = ai_review.ai_sides
nearest_player = ai_review.nearest_player


def named_sides(stem, sides):
    """The AI's sides with its colour labels turned into "us" / "them", as Game Footage marks name the teams (a
    colour nobody can place becomes None, so the shooter is then not compared)."""
    names = ai_review.side_names(stem)
    return {key: dict(side, team=names.get(side.get("team"))) for key, side in sides.items()}


def marked_shots(stem):
    """The shots marked on Game Footage, in the shape the tagged shots have here."""
    return [{"id": mark["id"], "time_s": mark["time_s"], "made": mark["made"], "worth": mark["worth"], "team": mark["team"],
             "number": mark["number"] or None, "kind": "free throw" if mark["worth"] == 1 else "field goal",
             "suggestion": mark.get("ai"), "spot": mark.get("spot")} for mark in footage.shot_marks(stem)]


def mine_of(shot):
    return {"made": shot.get("made"), "worth": shot.get("worth"), "team": shot.get("team"),
            "number": shot.get("number"), "kind": shot.get("kind")}


def who_words(side, ours):
    """"#3", with the team's colour for the other team ("#3 (black)", "#3 (Them)" for a Game Footage mark); "" when
    the number is not known."""
    if not side or not side.get("number"):
        return ""
    other = "Them" if side.get("team") == "them" else side.get("team")
    return f"#{side['number']}" + (f" ({other})" if side.get("team") and ours and side["team"] != ours else "")


def points_words(side):
    if side.get("kind") == "free throw":
        return "FT"
    return f"{side['worth']}PT" if side.get("worth") in (2, 3) else ""


def mine_words(shot, ours):
    """The coach's side: (in the table, big word, small line)."""
    if shot is None:
        return "Not tagged", "Not tagged", None
    side = mine_of(shot)
    big = " ".join(part for part in (made_word(side["made"]), points_words(side)) if part)
    who = who_words(side, ours)
    return " · ".join(part for part in (big, who) if part), big, who or "Shooter not known"


def ai_words(side, ours):
    """The AI's side: (in the table, big word, small line)."""
    if side is None:
        return "No shot", "No shot", "The AI saw no shot here"
    big = " ".join(part for part in (made_word(side["made"]), points_words(side)) if part)
    hoop = f"{side['hoop']} hoop" if side.get("hoop") else ""
    sure = f"{round(side['confidence'] * 100)}%" if isinstance(side.get("confidence"), (int, float)) else ""
    table = " · ".join(part for part in (big, who_words(side, ours), hoop, sure) if part)
    small = " · ".join(part for part in (who_words(side, ours), hoop.capitalize(), sure + " sure" if sure else "") if part)
    return table, big, small


def title_of(shot, side, court):
    """"Shot at the left hoop" (free throw, when the coach tagged one); the hoop from the AI, else from the spot."""
    kind = "Free throw" if shot and shot.get("kind") == "free throw" else "Shot"
    hoop = side.get("hoop") if side else None
    if not hoop and shot and shot.get("x_ft") is not None and court is not None:
        view = shots.judge(shot, court)
        hoop = view["end"] if view else None
    return f"{kind} at the {hoop} hoop" if hoop else kind


# ---------------------------------------------------------------- the moments

def earlier_mine(shot, proposal, rejected, resolved):
    """Where the coach already said "mine is right" for this moment: "AI review", "Shot review" (a game from before)
    or None."""
    keys = []
    if proposal is not None:
        keys.append(f"missing_tag:p{proposal['id']}")
    if shot is not None:
        keys += [f"{kind}:s{shot['id']}" for kind in ("missing_model", "made_miss", "shooter", "two_three")]
    if any((resolved.get(key) or {}).get("choice") == "mine" for key in keys):
        return "AI review"
    if proposal is not None and shot is None and f"shot:{proposal['id']}" in rejected:
        return "Shot review"
    return None


def work_out(stem, video):
    """Every moment in game order, its status and decision, the counts, and whether the stats are locked."""
    source = ai_review.source(stem, video)          # "footage": the Game Footage marks; "tags": a game from before
    proposals, ran = ai_review.proposals_of(stem)
    if source == "footage":
        tagged = marked_shots(stem)
        paired, used = ai_review.match(tagged, proposals, footage.same_shot)
        sides = named_sides(stem, ai_sides(stem, video, proposals)) if proposals else {}
        ours = "us"
    else:
        tagged = shots.load_shots(video).get("shots") or []
        paired, used = ai_review.match(tagged, proposals)
        sides = ai_sides(stem, video, proposals) if proposals else {}
        ours = ai_review.our_team(stem)
    rejected = ai_review.rejected_keys(stem)
    resolved = ai_review.load(stem).get("resolved") or {}
    mine_word = "marks" if source == "footage" else "tags"
    try:
        court = shots.court_size(video)
    except Exception:
        court = None
    data = load(stem)
    decisions = data["decisions"]
    pairs = [(shot, paired.get(shot["id"])) for shot in tagged]
    low = None
    if source == "footage":
        import tag_learning
        low = tag_learning.min_confidence()          # as on AI Review: the AI's shots under the learned cut-off are left out
    pairs += [(None, proposal) for proposal in proposals if proposal["id"] not in used
              and not (low is not None and float(proposal.get("confidence") or 0) < low
                       and f"missing_tag:p{proposal['id']}" not in resolved and f"p{proposal['id']}" not in decisions)]
    found = []
    for shot, proposal in pairs:
        side = sides.get(proposal["id"]) if proposal is not None else None
        key = f"p{proposal['id']}" if proposal is not None else f"s{shot['id']}"
        time_s = proposal["time_s"] if shot is None else (shot.get("time_s") or 0)
        differences = compare(mine_of(shot) if shot else None, side)
        status = "unchecked" if not ran else "differs" if differences else "match"
        if source == "footage" and ran and shot is not None and side is None:
            # The coach watched the whole game and marked this shot; the AI did not see it. Nothing to decide:
            # the mark stands (and teaches the shot finder).
            status, differences = "mine_only", []
        decision, decided_on = None, None
        own = decisions.get(key) if isinstance(decisions.get(key), dict) else None
        if status == "differs":
            if own and own.get("use") in USES:
                decision, decided_on = own["use"], "you"
            else:
                decided_on = earlier_mine(shot, proposal, rejected, resolved)
                decision = "mine" if decided_on else None
        mine_table, mine_big, mine_small = mine_words(shot, ours)
        ai_table, ai_big, ai_small = ai_words(side, ours) if ran else ("Not checked", "Not checked", "The AI has not looked at this game")
        found.append({"key": key, "time_s": time_s, "clock": ai_review.clock(time_s),
                      "type": "Free throw" if shot and shot.get("kind") == "free throw" else "Shot",
                      "title": title_of(shot, side, court), "status": status, "differences": differences,
                      "mine": mine_table, "mine_big": mine_big,
                      "mine_small": mine_small or f"Nothing in your {mine_word} at {ai_review.clock(time_s)}",
                      "ai": ai_table, "ai_big": ai_big, "ai_small": ai_small,
                      "decision": decision, "decided_on": decided_on,
                      # the AI's call was used and the two agree now
                      "used_ai": status == "match" and bool(own) and own.get("use") == "ai",
                      "shot_id": shot["id"] if shot else None,
                      "proposal": f"shot:{proposal['id']}" if proposal is not None else None,
                      # "Use AI" can do something: add the AI's shot, or give the tag the AI's made / points / shooter
                      "can_use_ai": status == "differs" and side is not None})
    found.sort(key=lambda moment: moment["time_s"])
    differ = [moment for moment in found if moment["status"] == "differs"]
    decided = [moment for moment in differ if moment["decision"]]
    reply = {"moments": found, "count": len(found), "match": sum(1 for m in found if m["status"] == "match"),
             "mine_only": sum(1 for m in found if m["status"] == "mine_only"), "source": source,
             "differ": len(differ), "decided": len(decided), "open": len(differ) - len(decided), "ran": ran,
             "locked": bool(data.get("locked")), "locked_at": data.get("locked_at"),
             "can_lock": not data.get("locked") and len(decided) == len(differ)}
    reply["words"] = summary_words(reply)
    return reply


def summary_words(reply):
    if reply["locked"]:
        return (f"The final stats are locked ({reply['locked_at'] or 'date not known'}). "
                f"{plural(reply['count'], 'moment')} · {reply['match']} match · {reply['differ']} differ, every one decided.")
    mine = "marks" if reply.get("source") == "footage" else "tags"
    if not reply["count"]:
        return f"No shots yet: nothing in your {mine} and nothing from the AI. Mark the game on Game Footage first."
    if not reply["ran"]:
        return (f"{plural(reply['count'], 'moment')}. The AI has not looked at this game (the ball track has not run), "
                f"so there is nothing to match: lock the final stats once your {mine} are done.")
    missed = f" · {reply['mine_only']} the AI missed" if reply.get("mine_only") else ""
    return (f"{plural(reply['count'], 'moment')} · {reply['match']} match{missed} · {reply['differ']} differ · "
            f"{reply['decided']} decided. The stats are final once every difference has a decision.")


def plural(count, word):
    return f"{count} {word}" + ("" if count == 1 else "s")


# ---------------------------------------------------------------- the coach's decisions

def decide(stem, video, key, use):
    """Keep the coach's tag ("mine") or use the AI's call ("ai", which changes the tags first)."""
    if use not in USES:
        raise Problem("Choose: use mine, or use the AI's.")
    data = load(stem)
    if data.get("locked"):
        raise Problem("The final stats are locked. Unlock them first to change a decision.")
    moment = next((m for m in work_out(stem, video)["moments"] if m["key"] == key), None)
    if moment is None:
        raise Problem("That moment is not there any more (your marks changed). The list is up to date now.")
    if moment["status"] != "differs":
        raise Problem("You and the AI agree on this one: there is nothing to decide.")
    if use == "ai":
        use_ai(stem, video, moment)
    data = load(stem)
    data["decisions"][key] = {"use": use, "at": now_text()}
    save(stem, data)
    return work_out(stem, video)


def use_ai_on_marks(stem, video, moment, proposal):
    """"Use AI" for a game marked on Game Footage: a shot only the AI saw becomes a mark; a marked shot gets the
    AI's made / shooter / points."""
    try:
        if moment["shot_id"] is None:
            ai_review.take_back(stem, moment["proposal"])        # turned down earlier: the coach has changed his mind
            ai_review.add_ai_shot(stem, video, moment["proposal"])
            return
        side = named_sides(stem, ai_sides(stem, video, [proposal]))[proposal["id"]]
        mark = footage.find_mark(stem, moment["shot_id"])
        if mark is None:
            raise Problem("That mark is not there any more. Reload the page.")
        changes = {}
        if isinstance(side["made"], bool) and side["made"] != mark["made"]:
            changes["made"] = side["made"]
        number = str(side["number"] or "")
        if number.isdigit() and len(number) <= 2 and side["team"] and (side["team"], number) != (mark["team"], mark["number"]):
            changes.update(team=side["team"], number=number)
        if mark["worth"] != 1 and side["worth"] in (2, 3) and side["worth"] != mark["worth"]:
            changes["worth"] = side["worth"]
        if not changes:
            raise Problem("The AI is not sure enough here to change your mark: fix it on Game Footage, or keep yours.")
        footage.edit_mark(stem, moment["shot_id"], changes)
    except (ai_review.Problem, footage.Problem) as problem:
        raise Problem(str(problem))


def use_ai(stem, video, moment):
    """Make the coach's marks (or, for a game from before, tags) say what the AI says for one moment."""
    if not moment["can_use_ai"]:
        raise Problem("The AI saw no shot here. To take yours out, remove the mark on Game Footage.")
    proposals, _ = ai_review.proposals_of(stem)
    proposal = next((p for p in proposals if f"shot:{p['id']}" == moment["proposal"]), None)
    if proposal is None:
        raise Problem("The AI's shot is not there any more. Reload the page.")
    if ai_review.source(stem, video) == "footage":
        use_ai_on_marks(stem, video, moment, proposal)
        return
    try:
        if moment["shot_id"] is None:
            if not isinstance(proposal.get("made"), bool):
                raise Problem("The AI could not tell if this one went in.")
            # A shot only the AI saw: recorded as Shot Review's Accept records it (shots.add_shot), so the stats follow.
            # One the coach rejected there earlier is taken back first: the coach has changed their mind.
            record = review.load(stem)
            done = record["suggestions"].get(moment["proposal"])
            if done and done.get("action") == "rejected":
                record["suggestions"].pop(moment["proposal"])
                review.save(stem, record)
            suggestions.act(stem, video, moment["proposal"], "accept")
            return
        side = ai_sides(stem, video, [proposal])[proposal["id"]]
        shot = shots.find_shot(shots.load_shots(video), moment["shot_id"])
        changes = {}
        if isinstance(side["made"], bool) and side["made"] != shot.get("made"):
            changes["made"] = side["made"]
        if side["number"] and (side["team"], str(side["number"])) != (shot.get("team"), str(shot.get("number") or "")):
            changes.update(team=side["team"], number=side["number"])
        if shot.get("kind") != "free throw" and side["worth"] in (2, 3) and side["worth"] != shot.get("worth"):
            changes["worth"] = side["worth"]
        if not changes:
            raise Problem("The AI is not sure enough here to change your tag: keep yours.")
        shots.edit_shot(video, moment["shot_id"], changes)
    except (shots.Problem, review.Problem) as problem:
        raise Problem(str(problem))


def lock(stem, video):
    """Lock the final stats: only once every difference has a decision."""
    reply = work_out(stem, video)
    if reply["locked"]:
        return reply
    if reply["open"]:
        raise Problem(f"{plural(reply['open'], 'difference')} still {'needs' if reply['open'] == 1 else 'need'} a decision "
                      "before the stats can be locked.")
    data = load(stem)
    data.update({"locked": True, "locked_at": now_text()})
    save(stem, data)
    return work_out(stem, video)


def unlock(stem):
    """Take the lock off: the game is back to ready for review (the decisions are kept)."""
    data = load(stem)
    data.update({"locked": False, "unlocked_at": now_text()})
    save(stem, data)
