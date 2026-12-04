"""AI Review, the fifth tab of a game: the hand tags checked against the models, worked out on this computer.

Nothing here decides anything. Each place where the coach's tags and the models disagree becomes a FLAG with a short
reason; the coach steps through them and resolves each one, either "my tag is right" or "the model is right" (which
makes the one change the flag names, where there is one). The game's final stats wait until every flag is resolved:
until then Game Stats says "Draft" and the season totals on Home leave the game out.

What is compared (every flag kind, its key, and what "the model is right" does):
    missing_tag     a shot the ball track proposed (shot_proposals.json) with no tagged shot within SAME_SHOT_SECONDS
                    and not already rejected on Shot Review.      key "missing_tag:p<proposal>"  -> accept the proposal
    missing_model   a shot the coach tagged that no proposal is near (only once the ball track has run).
                                                                  key "missing_model:s<shot>"   -> nothing: open Tags
    made_miss       a coach-tagged shot matched to a proposal whose made/missed call differs.
                                                                  key "made_miss:s<shot>"       -> set made as the model
    shooter         a coach-tagged shot matched to a proposal where the player nearest the ball has another number.
                                                                  key "shooter:s<shot>"         -> set the model's number
    jersey          one of our shots whose number is not on the season's roster.
                                                                  key "jersey:s<shot>"          -> nothing: open Tags
    two_three       a field goal set to 2 or 3 by hand while its spot says the other.
                                                                  key "two_three:s<shot>"       -> worth from the spot
A shot the model itself put in (accepted on Shot Review) is the coach's decision already: only jersey and two_three
are checked on it.

Kept in data/<stem>/ai_review.json:
    {"resolved": {key: {"choice": "mine" | "model", "at"}}, "open": n, "total": n, "checked": "..."}
"open" is saved each time the flags are worked out, so the tab badge and the season totals can read it cheaply.

    flags(stem, video)                 {"flags": [...], "open", "total", "gate_open": bool, "summary": "...", "counts"}
    resolve(stem, video, key, choice)  the same, after the change
    open_count(stem)                   the saved count, or None when the game was never checked
    drafts(stems)                      the stems among these whose saved count says flags are still open
"""
import datetime
import json

import config
import library
import review
import shots
import suggestions

RECORD = "ai_review.json"
SAME_SHOT_SECONDS = suggestions.SAME_SHOT_SECONDS
KIND_WORDS = {"missing_tag": "Missing shot (your tags)", "missing_model": "Missing shot (the model)", "made_miss": "Made / missed",
              "shooter": "Shooter", "jersey": "Jersey number", "two_three": "2 vs 3"}
ORDER = list(KIND_WORDS)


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


def match(tagged, proposals):
    """Pair each shot with a proposal: the one it came from (a model shot), else the nearest within SAME_SHOT_SECONDS."""
    paired, used = {}, set()
    by_key = {f"shot:{p['id']}": p for p in proposals}
    for shot in tagged:
        if shot.get("suggestion") in by_key:
            paired[shot["id"]] = by_key[shot["suggestion"]]
            used.add(by_key[shot["suggestion"]]["id"])
    for shot in sorted(tagged, key=lambda s: s.get("time_s") or 0):
        if shot["id"] in paired:
            continue
        near = [p for p in proposals if p["id"] not in used and abs(p["time_s"] - (shot.get("time_s") or 0)) <= SAME_SHOT_SECONDS]
        if near:
            best = min(near, key=lambda p: abs(p["time_s"] - shot["time_s"]))
            paired[shot["id"]] = best
            used.add(best["id"])
    return paired, used


# ---------------------------------------------------------------- the flags

def work_out(stem, video):
    """Every disagreement, resolved or not, in game order."""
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
        found.append({"key": key, "kind": kind, "kind_words": KIND_WORDS[kind], "time_s": time_s, "clock": clock(time_s),
                      "words": words, "mine": mine, "model": model, "fix": fix,
                      "shot_id": shot["id"] if shot else None})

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
    found.sort(key=lambda f: (f["time_s"], ORDER.index(f["kind"])))
    return found, ran


def summary_words(open_flags, total, ran):
    """The summary at the top of the tab: plain counts, worked out here (no outside service)."""
    if not total:
        return ("No disagreements: your tags and the model agree." if ran
                else "The ball track has not run on this game, so only jersey numbers and 2 vs 3 were checked. Nothing to fix.")
    if not open_flags:
        return f"All {total} flags resolved. The stats are final."
    counts = {}
    for flag in open_flags:
        counts[flag["kind_words"]] = counts.get(flag["kind_words"], 0) + 1
    parts = ", ".join(f"{n} {words.lower()}" for words, n in counts.items())
    return f"{len(open_flags)} of {total} flags open: {parts}. The stats stay a draft until each one is resolved."


def flags(stem, video):
    found, ran = work_out(stem, video)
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
            "ran": ran, "counts": counts, "summary": summary_words(open_flags, len(found), ran)}


def resolve(stem, video, key, choice):
    """Resolve one flag: "mine" keeps the tag as it is; "model" makes the flag's one change first."""
    if choice not in ("mine", "model", "reopen"):
        raise Problem("Choose: my tag is right, or the model is right.")
    found, _ = work_out(stem, video)
    data = load(stem)
    if choice == "reopen":
        data["resolved"].pop(key, None)
        save(stem, data)
        return flags(stem, video)
    flag = next((f for f in found if f["key"] == key), None)
    if flag is None:
        raise Problem("That flag is not there any more (the tags changed). The list is up to date now.")
    if choice == "model":
        fix = flag["fix"]
        if not fix:
            raise Problem("There is nothing to change for this one: fix it on the Tags tab, or keep your tag.")
        try:
            if fix["action"] == "accept_proposal":
                suggestions.act(stem, video, fix["key"], "accept")
            elif fix["action"] == "edit":
                shots.edit_shot(video, flag["shot_id"], fix["changes"])
        except (shots.Problem, review.Problem) as problem:
            raise Problem(str(problem))
    elif flag["kind"] == "missing_tag":
        # The coach says there was no shot: the proposal is rejected, as Shot Review's Reject does.
        try:
            suggestions.act(stem, video, flag["fix"]["key"], "reject")
        except review.Problem:
            pass
    data["resolved"][key] = {"choice": choice, "at": now_text()}
    save(stem, data)
    return flags(stem, video)
