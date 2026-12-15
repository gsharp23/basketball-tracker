"""Game Footage: the coach watches the whole game and marks it from the keyboard (web/footage.html). No web code here.

Every mark is kept in data/<stem>/footage_marks.json:

    {"marks": [MARK, ...], "next_id": n, "updated": "2026-12-07 18:30:00"}

    MARK  {"id", "kind", "time_s", "period", "team", "number", "made", "worth", "spot", "at"} and, on a mark that
          came from the AI, "ai": the AI's own key for it ("shot:3", "steal:7"), set when the coach said "the AI is
          right" on AI Review or Final Review (so the mark and the AI's call stay paired)
          kind    "shot", "steal", "turnover", "assist" or "rebound"
          time_s  seconds into the game video
          period  "1" to "4", "OT", "OT2", "OT3"
          team    "us" or "them" (Tab switches it on the page)
          number  the jersey number typed ("" when not known)
          made    shots: True or False (M or X); None for the others
          worth   shots: 2, 3 or 1 (a free throw, F); None for the others
          spot    shots, optional: {"across", "from_baseline"} in feet on one half court (the click on the court
                  picture; the hoop is at the middle of the baseline), None when not clicked
          at      when the mark was made

What the marks are for:
    Game Stats   once a game has marks they are its box score, quarters and play-by-play (api_stats.py), and they
                 count in the season totals (library.shots_of).
    AI Review    the marks are lined up with the AI's shots and plays; where the two disagree the coach settles it
                 (ai_review.py), and "the AI is right" changes or adds a mark here. Final Review locks them.
    Training     every mark is a label: what happened, when, who. tag_learning.py reads them from every game, and
                 the made / missed training (shot_outcome.py) reads the shots among them.

The marks are the one place the coach's calls of a game are kept. A game from before Game Footage has its shots in
shots.json instead (tagged one by one on the Shot Review and Tags tabs, which are gone): source_of() says which.

    load(stem)                 {"marks": [...], "next_id", "updated"} (empty when the game has none)
    save(stem, marks)          check every mark and keep them, sorted by time; returns load(stem)
    rows(stem, court, names)   the marks' shots as Game Stats rows (api_stats.rows_of's shape)
    counts(marks)              {("us" | "them", number): {"reb", "ast", "stl", "to"}}
    source_of(stem)            "footage" (the marks; also a game with nothing yet) or "tags" (shots.json, from before)
    as_shots(stem, ours, theirs)   the shots among the marks in shots.json's shape, for the code that adds up seasons
    add_mark(stem, mark) / edit_mark(stem, id, changes) / remove_mark(stem, id)   one mark at a time (AI Review)
"""
import datetime

import config
import court_model
import shots

FILE = "footage_marks.json"
KINDS = ("shot", "steal", "turnover", "assist", "rebound")
PERIODS = ("1", "2", "3", "4", "OT", "OT2", "OT3")
TEAMS = ("us", "them")
COUNT_KEYS = {"rebound": "reb", "assist": "ast", "steal": "stl", "turnover": "to"}
MAX_MARKS = 2000
# A mark is made when the coach presses the key, which is a moment after the ball left the hand; the AI's shot is
# timed when the ball starts toward the hoop. So a mark is the same shot as an AI shot when it is at most this long
# before it, or this long after it (seconds).
MARK_EARLY_S = 2.0
MARK_LATE_S = 4.0
EVENT_SECONDS = 4.0          # a marked steal, turnover or assist this close to the AI's is the same play


def same_shot(mark_time, ai_time):
    """True when a mark at mark_time and an AI shot at ai_time are the same shot (see MARK_EARLY_S)."""
    gap = float(mark_time or 0) - float(ai_time or 0)
    return -MARK_EARLY_S <= gap <= MARK_LATE_S


class Problem(Exception):
    """Something the coach can put right; the text says what."""


def now_text():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def path_of(stem):
    return config.DATA_DIR / stem / FILE


def load(stem):
    try:
        saved = config.load_json(path_of(stem))
    except (OSError, ValueError, SystemExit):
        saved = {}
    saved = saved if isinstance(saved, dict) else {}
    marks = [mark for mark in (saved.get("marks") or []) if isinstance(mark, dict)]
    return {"marks": marks, "next_id": int(saved.get("next_id") or (max([m.get("id") or 0 for m in marks] or [0]) + 1)),
            "updated": str(saved.get("updated") or "")}


def check_number(value):
    text = str(value if value is not None else "").strip()
    if text and (not text.isdigit() or len(text) > 2):
        raise Problem(f"A jersey number is one or two digits, not {text}.")
    return str(int(text)) if text else ""


def check_spot(value):
    if value in (None, ""):
        return None
    if not isinstance(value, dict):
        raise Problem("A shot's spot is a click on the court picture.")
    try:
        across, from_baseline = float(value["across"]), float(value["from_baseline"])
    except (KeyError, TypeError, ValueError):
        raise Problem("A shot's spot is a click on the court picture.")
    if not (0 <= across <= 60 and 0 <= from_baseline <= 50):
        raise Problem("That spot is off the court.")
    return {"across": round(across, 1), "from_baseline": round(from_baseline, 1)}


def check_mark(mark, next_id):
    """One mark as the page sends it, checked and in the file's shape. Returns (mark, next_id)."""
    if not isinstance(mark, dict):
        raise Problem("A mark should be sent as an object.")
    kind = mark.get("kind")
    if kind not in KINDS:
        raise Problem("A mark is a shot, steal, turnover, assist or rebound.")
    try:
        time_s = round(float(mark.get("time_s")), 2)
    except (TypeError, ValueError):
        raise Problem("A mark needs the moment of the video it was made at.")
    if time_s < 0:
        raise Problem("A mark cannot be before the start of the video.")
    period = str(mark.get("period") or "1")
    if period not in PERIODS:
        raise Problem("The quarter is Q1 to Q4 or OT.")
    team = mark.get("team")
    if team not in TEAMS:
        raise Problem("A mark is ours or theirs.")
    made = worth = spot = None
    if kind == "shot":
        if not isinstance(mark.get("made"), bool):
            raise Problem("A shot is made (M) or missed (X).")
        made = mark["made"]
        if mark.get("worth") not in (1, 2, 3):
            raise Problem("A shot is a 2, a 3 or a free throw.")
        worth = mark["worth"]
        spot = check_spot(mark.get("spot")) if worth != 1 else None
    mark_id = mark.get("id")
    if not isinstance(mark_id, int) or mark_id <= 0:
        mark_id, next_id = next_id, next_id + 1
    row = {"id": mark_id, "kind": kind, "time_s": time_s, "period": period, "team": team,
           "number": check_number(mark.get("number")), "made": made, "worth": worth, "spot": spot,
           "at": str(mark.get("at") or now_text())}
    if isinstance(mark.get("ai"), str) and mark["ai"]:
        row["ai"] = mark["ai"][:40]           # the AI's call this mark came from (kept through every save)
    return row, max(next_id, mark_id + 1)


def save(stem, marks):
    if not isinstance(marks, list):
        raise Problem("Send the marks as a list.")
    if len(marks) > MAX_MARKS:
        raise Problem(f"A game holds at most {MAX_MARKS} marks.")
    next_id = load(stem)["next_id"]
    clean, seen = [], set()
    for mark in marks:
        row, next_id = check_mark(mark, next_id)
        if row["id"] in seen:
            row["id"], next_id = next_id, next_id + 1
        seen.add(row["id"])
        clean.append(row)
    clean.sort(key=lambda row: (row["time_s"], row["id"]))
    (config.DATA_DIR / stem).mkdir(parents=True, exist_ok=True)
    config.save_json(path_of(stem), {"marks": clean, "next_id": next_id, "updated": now_text()})
    return load(stem)


def has_marks(stem):
    return bool(load(stem)["marks"])


def tagged_shots(stem):
    """The shots of shots.json (a game from before Game Footage: tagged one by one), [] when there are none."""
    try:
        saved = config.load_json(config.DATA_DIR / stem / "shots.json")
    except (OSError, ValueError, SystemExit):
        return []
    found = saved.get("shots") if isinstance(saved, dict) else None
    return [shot for shot in found or [] if isinstance(shot, dict)]


def source_of(stem):
    """Where the coach's calls of this game are kept: "footage" (the Game Footage marks: every game marked there,
    and every game with nothing yet) or "tags" (a game from before, with tagged shots in shots.json and no marks)."""
    if has_marks(stem):
        return "footage"
    return "tags" if tagged_shots(stem) else "footage"


def shot_marks(stem):
    return [mark for mark in load(stem)["marks"] if mark["kind"] == "shot"]


def as_shots(stem, ours="us", theirs="them"):
    """The shots among the marks in shots.json's shape (library.shots_of): "team" is the label given for our team
    or theirs, "kind" is "field goal" or "free throw". The court position is not known in full-court feet (the
    spot is a click on one half court), so "x_ft" and "y_ft" are None: library.marks_of places them from the spot."""
    return [{"id": mark["id"], "team": ours if mark["team"] == "us" else theirs, "number": mark["number"] or None,
             "made": bool(mark["made"]), "worth": 1 if mark["worth"] == 1 else mark["worth"],
             "kind": "free throw" if mark["worth"] == 1 else "field goal", "period": mark["period"],
             "time_s": mark["time_s"], "frame": None, "x_ft": None, "y_ft": None, "source": "footage",
             "spot": mark.get("spot")} for mark in shot_marks(stem)]


def marks_from_tags(stem, ours, court):
    """The shots tagged one by one before Game Footage (shots.json), as marks: Game Footage opens an old game
    with them, and the first change there keeps them as its marks, so nothing tagged before is lost when the
    Shot Review and Tags tabs are gone. ours: the colour group that is our team (library.sides)."""
    found, used = [], set()
    for shot in sorted(tagged_shots(stem), key=lambda each: each.get("time_s") or 0):
        try:
            time_s = max(0.0, round(float(shot.get("time_s") or 0), 2))
        except (TypeError, ValueError):
            continue
        free = shot.get("kind") == "free throw"
        spot = None
        if not free and shot.get("x_ft") is not None and court is not None:
            try:
                view = shots.judge(shot, court)
            except (KeyError, TypeError, ValueError):
                view = None
            if view:
                spot = {"across": round(min(max(view["across"], 0), 60), 1),
                        "from_baseline": round(min(max(view["from_baseline"], 0), 50), 1)}
        mark_id = shot.get("id") if isinstance(shot.get("id"), int) and shot["id"] > 0 and shot["id"] not in used else None
        if mark_id is None:
            mark_id = max(used | {0}) + 1
        used.add(mark_id)
        period = str(shot.get("period") or "1")
        try:
            number = check_number(shot.get("number"))
        except Problem:
            number = ""
        found.append({"id": mark_id, "kind": "shot", "time_s": time_s, "period": period if period in PERIODS else "1",
                      "team": "us" if shot.get("team") == ours else "them", "number": number,
                      "made": bool(shot.get("made")), "worth": 1 if free else 3 if shot.get("worth") == 3 else 2,
                      "spot": spot, "at": now_text()})
    return found


def find_mark(stem, mark_id):
    return next((mark for mark in load(stem)["marks"] if mark["id"] == mark_id), None)


def add_mark(stem, mark):
    """Add one mark (checked like any other) and return it as saved."""
    marks = load(stem)["marks"]
    wanted = dict(mark)
    wanted.pop("id", None)
    before = {row["id"] for row in marks}
    saved = save(stem, marks + [wanted])["marks"]
    return next(row for row in saved if row["id"] not in before)


def edit_mark(stem, mark_id, changes):
    """Change one mark (any of "made", "worth", "number", "team", "period", "spot") and return it as saved."""
    marks = load(stem)["marks"]
    mark = next((row for row in marks if row["id"] == mark_id), None)
    if mark is None:
        raise Problem("That mark is not there any more.")
    mark.update({key: value for key, value in changes.items() if key in ("made", "worth", "number", "team", "period", "spot")})
    save(stem, marks)
    return find_mark(stem, mark_id)


def remove_mark(stem, mark_id):
    marks = load(stem)["marks"]
    kept = [row for row in marks if row["id"] != mark_id]
    if len(kept) == len(marks):
        raise Problem("That mark is not there any more.")
    save(stem, kept)


def period_at(marks, time_s):
    """The quarter a moment is in, as the marks say it: the quarter of the last mark at or before it ("1" before
    the first mark)."""
    earlier = [mark for mark in marks if mark["time_s"] <= time_s]
    return max(earlier, key=lambda mark: mark["time_s"])["period"] if earlier else (marks[0]["period"] if marks else "1")


def spot_worth(mark, court):
    """What a shot's clicked spot says it is worth, 2 or 3, or None when no spot was clicked or the spot is too
    near the line to say (a click on the small court picture is not that exact)."""
    view = view_of(mark.get("spot"), court)
    if not view or abs(view["outside_three_ft"]) <= shots.NEAR_LINE_FT:
        return None
    return 3 if view["outside_three_ft"] > 0 else 2


def half_of(period):
    return "1st" if period in ("1", "2") else "2nd" if period in ("3", "4") else "OT"


def view_of(spot, court):
    """A clicked spot as shots.judge would see it: {"from_baseline", "across", "from_hoop_ft", "outside_three_ft"}."""
    if not spot:
        return None
    width = court[1]
    import math
    from_baseline, across = spot["from_baseline"], min(spot["across"], width)
    outside = shots.feet_outside_three(from_baseline, across, width, getattr(court, "three", None))
    return {"from_baseline": from_baseline, "across": across, "outside_three_ft": outside,
            "from_hoop_ft": math.hypot(from_baseline - court_model.HOOP_FROM_BASELINE_FT, across - width / 2)}


def rows(stem, court, names):
    """The marked shots as Game Stats rows. names: {("us" | "them", number): name}."""
    found = []
    for mark in load(stem)["marks"]:
        if mark["kind"] != "shot":
            continue
        view = view_of(mark.get("spot"), court)
        free = mark["worth"] == 1
        zone = "Free throws" if free else (shots.area_name(view, court).capitalize() if view else None)
        found.append({"id": mark["id"], "team": mark["team"], "us": mark["team"] == "us", "number": mark["number"],
                      "name": names.get((mark["team"], mark["number"])), "made": bool(mark["made"]),
                      "worth": 1 if free else mark["worth"], "kind": "free throw" if free else "field goal",
                      "period": mark["period"], "half": half_of(mark["period"]), "time_s": mark["time_s"],
                      "watch_time": mark["time_s"], "across": view["across"] if view else None,
                      "from_baseline": view["from_baseline"] if view else None, "zone": zone, "source": "footage"})
    return found


def counts(marks):
    """Rebounds, assists, steals and turnovers per player, from the marks."""
    found = {}
    for mark in marks:
        key = COUNT_KEYS.get(mark["kind"])
        if not key:
            continue
        line = found.setdefault((mark["team"], mark["number"] or "?"), {"reb": 0, "ast": 0, "stl": 0, "to": 0})
        line[key] += 1
    return found


def events(marks):
    """The marks that are not shots, as play-by-play rows."""
    return [{"row_kind": mark["kind"], "time_s": mark["time_s"], "watch_time": mark["time_s"], "us": mark["team"] == "us",
             "team": mark["team"], "period": mark["period"], "confirmed": True, "from_number": mark["number"],
             "to_number": mark["number"], "event_key": f"footage:{mark['id']}"} for mark in marks if mark["kind"] != "shot"]
