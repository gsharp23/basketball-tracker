"""Measure a court from the coach's landmark clicks.

Gyms are not all the same size, and their markings differ (a 10 ft lane, a shorter three-point
line). When the landmarks are clicked against the wrong court, every click lands a foot or two from
where the court model says it should be, in the same way on every picture. This module tries the
sizes and markings a court can have, keeps the combination that makes the clicks agree best, and
reports it with the error before and after. The clicks themselves are never changed.

    measure(setup, landmarks) -> {"court": the court dict to put in court_setup.json, "rms_ft", "before_rms_ft",
                                  "words": one plain sentence, "warnings": [...],
                                  "measured": [court keys the clicks decided], "assumed": {court key: why not}}
    Raises ValueError with a plain reason when the clicks cannot tell anything yet (fewer than 4 at either end).

ONE END IS ENOUGH. Many cameras show only half the gym. A court is the same at both ends, so the landmarks of the
end in view give the width and the markings, and the half-court line gives the length (the half-court line is
half the length from the baseline). Each number is measured only when the clicks can tell it (can_tell); the
others stay as chosen, and the words say which is which:
    length       a free-throw landmark (the ruler: 19 ft from the baseline) and 4+ landmarks at both ends, OR 4+ at
                 one end and 2 landmarks on the half-court line
    width        a landmark on a sideline (a corner, or the half-court line at a sideline) and a lane, three-point
                 or centre-circle landmark
    lane, three-point line     their own landmarks, MARKINGS_CLICKS clicks in all, and both centre-circle points
                 (or both kinds of marking clicked); see can_tell
    free-throw line            never: it is the ruler
"""
import court_mapper
import court_model

# What is tried. Sizes in feet; the markings as painted on US courts (high school, college, NBA, FIBA-ish).
LENGTHS = [x / 2 for x in range(140, 193)]          # 70 to 96 ft, every half foot
WIDTHS = [x / 2 for x in range(76, 105)]            # 38 to 52 ft
LANES = [10, 12, 14, 16]
FREE_THROWS = [18, 18.5, 19, 19.5, 20]
THREES = [19.75, 20.5, 21, 21.65, 22.15, 23.75]
GOOD_RMS_FT = 0.6                                     # below this the fit is as good as clicking gets
MARKINGS_CLICKS = 8                                   # with fewer clicks than this the markings would be guessed, not measured
PART_WORDS = {"length_ft": "length", "width_ft": "width", "lane_ft": "lane", "free_throw_ft": "free-throw line",
              "three_point_ft": "three-point line"}


def ends_clicked(landmarks):
    """Which ends have clicks: {"left": n, "right": n, "centre": n}."""
    counts = {"left": 0, "right": 0, "centre": 0}
    for mark in landmarks:
        name = mark["name"]
        counts["left" if name.startswith("left_") else "right" if name.startswith("right_") else "centre"] += 1
    return counts


def error_for(setup, landmarks, length, width, lane, free_throw, three):
    try:
        return court_mapper.solve_court(setup, landmarks, length, width, lane, free_throw, three)["rms_ft"]
    except ValueError:
        return None


def best_of(setup, landmarks, choices):
    """The (rms, choice) with the smallest error over choices = [(length, width, lane, free_throw, three)]."""
    best = None
    for choice in choices:
        rms = error_for(setup, landmarks, *choice)
        if rms is not None and (best is None or rms < best[0]):
            best = (rms, choice)
    return best


def can_tell(landmarks):
    """({court key: True when the clicks can measure it}, {court key: why not, in plain words}).

    A camera picture can be stretched along the court and across it separately, so clicks alone give only
    proportions. Each direction needs a RULER, a distance that is known:
        along the court    the free-throw line, 19 ft from the baseline in every US gym. So the free-throw distance
                           is never measured, and the length needs a free-throw landmark.
        across the court   the centre circle (its two points on the half-court line are 12 ft apart). Without both
                           of them the lane or the three-point line stands in as the ruler, as chosen.
    """
    counts = ends_clicked(landmarks)
    names = {mark["name"] for mark in landmarks}
    ends = [end for end in ("left", "right") if counts[end] >= 4]
    if not ends:
        raise ValueError("Measuring needs at least 4 landmarks at one end of the court "
                         f"(left end: {counts['left']}, right end: {counts['right']} so far).")

    def clicked(part):
        return any(part in name for name in names)
    free_throw_marks, three_marks = clicked("_freethrow_"), clicked("_three_")
    lane_marks = clicked("_lane_") or free_throw_marks
    circle = {"centre_circle_far", "centre_circle_near"} <= names
    enough = len(landmarks) >= MARKINGS_CLICKS
    few = f"needs {MARKINGS_CLICKS} clicks in all, there are {len(landmarks)}"
    yes, why = {}, {}
    # along the court
    why["free_throw_ft"] = "it is the ruler the length is measured with"
    if not free_throw_marks:
        why["length_ft"] = "click an end of the free-throw line: it is the ruler along the court"
    elif len(ends) == 2 or counts["centre"] >= 2:
        yes["length_ft"] = True                 # with one end: the court is twice as long as baseline to half-court line
    else:
        why["length_ft"] = "click two landmarks on the half-court line to measure it"
    # across the court
    ruler = "it is the ruler across the court; click both centre-circle points to measure it"
    for key, marks, missing in (("lane_ft", lane_marks, "click a lane or free-throw landmark to measure it"),
                                ("three_point_ft", three_marks, "click where the three-point line meets the baseline to measure it")):
        if not marks:
            why[key] = missing
        elif not enough:
            why[key] = few
        elif circle or (lane_marks and three_marks):
            yes[key] = True                     # no circle: the usual lane and three-point distances tell each other apart
        else:
            why[key] = ruler
    if not clicked("sideline"):
        why["width_ft"] = "click a corner or the half-court line at a sideline to measure it"
    elif circle or lane_marks or three_marks:
        yes["width_ft"] = True
    else:
        why["width_ft"] = "click a lane, three-point or centre-circle landmark as well to measure it"
    return yes, why


def measure(setup, landmarks):
    yes, why = can_tell(landmarks)
    if not yes:
        raise ValueError("These clicks cannot measure anything about the court yet: "
                         + "; ".join(f"{PART_WORDS[key]}: {reason}" for key, reason in why.items()) + ".")
    court = setup["court"]
    now = court_model.court_from(court)
    before = error_for(setup, landmarks, now[0], now[1], now.lane, now.free_throw, now.three)
    if before is None:
        raise ValueError("The clicks do not give a court yet (see the message above).")

    # What is tried for each number: the whole range when the clicks can tell it, else only what is chosen now.
    # What is chosen now comes first, so it wins when two courts fit the clicks equally well.
    def tried(key, values, chosen):
        return [chosen] + [value for value in values if value != chosen] if yes.get(key) else [chosen]
    lengths = tried("length_ft", LENGTHS, float(now[0]))
    widths = tried("width_ft", WIDTHS, float(now[1]))
    lanes = tried("lane_ft", LANES, now.lane)
    free_throws = tried("free_throw_ft", FREE_THROWS, now.free_throw)
    threes = tried("three_point_ft", THREES, now.three)

    # Across the court everything hangs together: the lane and the three-point marks are measured from the middle,
    # which is half the WIDTH. Along the court it is the LENGTH and the free-throw line. So the numbers are searched
    # in those two groups, each group all at once, in turn until nothing changes. (Fitting the size first and the
    # markings after settles on a wrong width when the lane is not the usual one.)
    L, W, lane, free_throw, three = float(now[0]), float(now[1]), now.lane, now.free_throw, now.three
    rms = before
    for _ in range(6):
        was = (L, W, lane, free_throw, three)
        found = best_of(setup, landmarks, [(L, w, la, free_throw, th) for w in widths for la in lanes for th in threes])
        if found is None:
            raise ValueError("The clicks do not give a court at any size. Check that every click is on the landmark named.")
        rms, (L, W, lane, free_throw, three) = found
        rms, (L, W, lane, free_throw, three) = best_of(setup, landmarks, [(l, W, lane, ft, three) for l in lengths for ft in free_throws])
        if (L, W, lane, free_throw, three) == was:
            break

    def plain(value):
        return int(value) if float(value).is_integer() else float(value)
    measured = {"length_ft": plain(L), "width_ft": plain(W), "lane_ft": plain(lane), "free_throw_ft": plain(free_throw),
                "three_point_ft": plain(three), "preset": "custom"}
    for name, size in court_model.PRESETS.items():
        if (L, W) == size and (lane, free_throw, three) == (court_model.LANE_WIDTH_FT, court_model.FREE_THROW_FT, court_model.THREE_POINT_FT):
            measured["preset"] = name
    warnings = []
    if rms > 1.0:
        warnings.append(f"Even the best-fitting court leaves a typical error of {rms:.2f} ft: some clicks are probably "
                        "on the wrong landmark. Check the ones marked in the table.")
    if rms > before - 0.05:
        warnings.append("Measuring did not improve on the size you chose: the clicks already agree with it.")
    order = ["length_ft", "width_ft", "lane_ft", "free_throw_ft", "three_point_ft"]
    told = ", ".join(f"{PART_WORDS[key]} {measured[key]:g} ft" for key in order if yes.get(key))
    words = f"Measured from your clicks: {told}."
    if yes.get("length_ft") and min(ends_clicked(landmarks)[end] for end in ("left", "right")) < 4:
        words += " (The length is twice the distance from the baseline to the half-court line.)"
    if why:
        words += " Kept as chosen: " + "; ".join(f"{PART_WORDS[key]} {measured[key]:g} ft ({why[key]})" for key in order if key in why) + "."
    words += f" Typical error {rms:.2f} ft (was {before:.2f} ft with the size chosen)."
    return {"court": measured, "rms_ft": round(rms, 2), "before_rms_ft": round(before, 2), "words": words,
            "warnings": warnings, "measured": [key for key in order if yes.get(key)], "assumed": dict(why)}
