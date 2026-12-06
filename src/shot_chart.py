"""Court-first Stats (web/stats.html): the tagged shots of a game as the shot chart, the zones by FG%, the box
score and the play-by-play. Pure functions on shots already judged (shots.judge / possessions.area_of); no files.

    half_of(period)                       "1"/"2" -> "1st", "3"/"4" -> "2nd", anything else -> "OT"
    zones(rows)                           [{"zone", "made", "attempts", "pct"}] of the field goals with a known spot
    box_score(rows, names)                {"players": [...most points first], "totals": {...}} for one team's rows
    play_by_play(rows, our_team)          the shots in game order with the running score
    quarters(rows)                        the points of each team in each quarter (Game stats' box score card)
A row: {"id", "team", "number", "name", "made", "worth", "kind", "period", "half", "time_s", "watch_time",
        "across", "from_baseline", "zone"}.
"""

HALVES = {"1": "1st", "2": "1st", "3": "2nd", "4": "2nd"}


def half_of(period):
    return HALVES.get(str(period or "").strip(), "OT")


def points(row):
    if not row.get("made"):
        return 0
    return 1 if row.get("kind") == "free throw" else int(row.get("worth") or 2)


def pct(made, attempts):
    return round(made / attempts, 3) if attempts else None


def zones(rows):
    found = {}
    for row in rows:
        if row.get("kind") == "free throw" or not row.get("zone") or row.get("across") is None:
            continue
        zone = found.setdefault(row["zone"], {"zone": row["zone"], "made": 0, "attempts": 0, "x": 0.0, "y": 0.0})
        zone["attempts"] += 1
        zone["made"] += 1 if row.get("made") else 0
        zone["x"] += row["across"]
        zone["y"] += row["from_baseline"]
    out = []
    for zone in found.values():
        n = zone["attempts"]
        out.append({"zone": zone["zone"], "made": zone["made"], "attempts": n, "pct": pct(zone["made"], n),
                    "across": round(zone["x"] / n, 2), "from_baseline": round(zone["y"] / n, 2)})
    return sorted(out, key=lambda zone: (-zone["attempts"], zone["zone"]))


def empty_line(number, name):
    return {"number": number, "name": name, "pts": 0, "fgm": 0, "fga": 0, "tpm": 0, "tpa": 0, "ftm": 0, "fta": 0}


def finish_line(line):
    line["fg_pct"] = pct(line["fgm"], line["fga"])
    line["tp_pct"] = pct(line["tpm"], line["tpa"])
    line["ft_pct"] = pct(line["ftm"], line["fta"])
    return line


def box_score(rows, names=None):
    names = names or {}
    players = {}
    total = empty_line("", "Totals")
    for row in rows:
        number = str(row.get("number") or "?")
        line = players.setdefault(number, empty_line(number, names.get(number) or row.get("name") or ""))
        for target in (line, total):
            target["pts"] += points(row)
            if row.get("kind") == "free throw":
                target["fta"] += 1
                target["ftm"] += 1 if row.get("made") else 0
            else:
                target["fga"] += 1
                target["fgm"] += 1 if row.get("made") else 0
                if int(row.get("worth") or 2) == 3:
                    target["tpa"] += 1
                    target["tpm"] += 1 if row.get("made") else 0
    for number, name in names.items():               # the roster: a player with no shot still has a line
        players.setdefault(str(number), empty_line(str(number), name))
    ordered = sorted(players.values(), key=lambda line: (-line["pts"], -line["fga"], int(line["number"]) if line["number"].isdigit() else 999))
    return {"players": [finish_line(line) for line in ordered], "totals": finish_line(total)}


def play_by_play(rows, our_team):
    us = them = 0
    out = []
    for row in sorted(rows, key=lambda r: (r.get("time_s") or 0, r.get("id") or 0)):
        gained = points(row)
        if row.get("team") == our_team:
            us += gained
        else:
            them += gained
        out.append(dict(row, points=gained, score_us=us, score_them=them))
    return out


PERIODS = ("1", "2", "3", "4")


def quarters(rows):
    """{"periods": ["1", "2", "3", "4"] plus "OT" (and "OT2"...) when a shot was tagged there, "us": {period: points},
    "them": {period: points}, "us_total", "them_total"}, from the tagged shots (row "us" says whose). Every listed
    period has a number for both teams, 0 when nobody scored in it."""
    periods = list(PERIODS)
    for row in rows:
        period = str(row.get("period") or "1")
        if period not in periods:
            periods.append(period)
    extra = sorted(periods[len(PERIODS):], key=lambda period: (len(period), period))
    periods = list(PERIODS) + extra
    reply = {"periods": periods, "us": {period: 0 for period in periods}, "them": {period: 0 for period in periods}}
    for row in rows:
        side = "us" if row.get("us") else "them"
        reply[side][str(row.get("period") or "1")] += points(row)
    reply["us_total"] = sum(reply["us"].values())
    reply["them_total"] = sum(reply["them"].values())
    return reply
