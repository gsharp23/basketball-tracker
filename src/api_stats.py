"""Court-first Stats (web/stats.html, pipeline step 6). Built from the tagged shots (shots.json) and the game's info.

    GET /api/stats/games          the games that have a video, newest first, with how many shots are tagged and their
                                  "season_id" (?season=<id> for one season's games; copies of another game left out)
    GET /api/stats/season/{id}    one season's totals, never blended with another season: record, points, shooting,
                                  and every player's season line (library.season_summary; "unassigned" allowed)
                                  Games with early stats (pipeline.early_of: stats.json is back but the boxes or
                                  the shots are not checked yet) are not counted: "early" {"count", "games"} lists them
    GET /api/stats/{stem}         the game: "early" (pipeline.early_of, None when the stats are checked), court, video to play clips from, every shot as a row (shot_chart),
                                  zones and box score per team, play-by-play, the score from the tagged shots.
                                  The box score's AST, TO and STL and the play-by-play's passes and turnovers come
                                  from the ball track (ball_possession.py), "from tracking" until the coach confirms
                                  them on Camera; the coach's hand-tagged possessions win where both exist.
                                  "quarters" (shot_chart.quarters) is the points per quarter for the box score card.
    GET /api/stats/{stem}/opponent  Game stats' "roster & colors" card: the opponent ({"id", "name", "roster",
                                  "jersey", "our_jersey"}, or null when the game has no opponent yet), "colours"
                                  (library.JERSEY_COLOURS) and "last_game" ({"stem", "date"}: the newest other game
                                  against them, the one the saved roster was carried over from; null for a first
                                  meeting). The card saves with PUT /api/teams/{id} {roster, jersey, our_jersey}.

A game on the schedule with no video yet (its stem is the name its download will have, downloader.expected_stem) has
the same page: "no_video" true, no shots, our roster in the box score, the quarters and final as typed on its fixture
("fixture": {"season_id", "id"}: Game stats saves them with PUT /api/seasons/<id>/schedule/<fixture>).
"typed_quarters" is the quarter scores typed in (library.check_quarters), for a game with a video too.

A game marked on Game Footage (footage.py) takes its numbers from those marks: the shots, the quarters, the
play-by-play and every player's REB, AST, STL and TO ("from": "footage"). Otherwise they come from the tagged
shots and the ball track ("from": "tags").

A Training Film video ("film": True, its title is the video's name) has the same page with two teams, ours and the
opponent, and no roster names: its players are not the coach's, so each box score lists only the jersey numbers
the model read on that team (library.jersey_numbers) and the numbers that are marked. One that is only on Google
Drive so far (not copied to this computer) answers with the empty page, never with another game's stats.
"""
from fastapi import APIRouter, HTTPException

import api_tag
import ball_possession
import config
import dash_common
import footage
import library
import possessions
import shot_chart
import shots
import training_film
import training_plan as plan_file

router = APIRouter(prefix="/api/stats")


def scheduled(stem):
    """(season_id, fixture, team) of the scheduled game with no video whose download will be named `stem`, else None."""
    import downloader
    teams = library.load_teams()["teams"]
    for season_id, season in library.load_seasons()["seasons"].items():
        for row in season["schedule"]:
            if row["stem"] and library.video_of(row["stem"]):
                continue
            team = teams.get(row["opponent_id"] or "") or {}
            try:
                if row["date"] and downloader.expected_stem(team.get("name") or "Game", row["date"]) == stem:
                    return season_id, row, team
            except library.Problem:
                continue
    return None


def scheduled_games(season=None):
    """The games on the schedule with no video yet, as /games lists them ("no_video": True)."""
    import downloader
    teams = library.load_teams()["teams"]
    found = []
    for season_id, row in library.load_seasons()["seasons"].items():
        if season and season != "all" and season_id != season:
            continue
        for fixture in row["schedule"]:
            if (fixture["stem"] and library.video_of(fixture["stem"])) or not fixture["date"]:
                continue
            name = (teams.get(fixture["opponent_id"] or "") or {}).get("name") or ""
            try:
                stem = downloader.expected_stem(name or "Game", fixture["date"])
            except library.Problem:
                continue
            found.append({"stem": stem, "opponent": name, "date": fixture["date"], "shots": 0, "season_id": season_id,
                          "test_clip": False, "no_video": True, "fixture_id": fixture["id"],
                          "title": (f"vs {name}" if name else "Scheduled game") + f" · {fixture['date']}"})
    return found


@router.get("/games")
def games(season: str = None):
    found = []
    known = library.load_seasons()["seasons"]
    plan = plan_file.load_plan()
    for path in dash_common.video_files():
        stem = path.stem
        info = library.game_info(stem)
        if info.get("duplicate_of"):
            continue                    # a second copy of a game: its stats are the other game's
        season_id = info.get("season_id") if info.get("season_id") in known else library.UNASSIGNED
        if season and season != "all" and season_id != season:
            continue
        data = dash_common.read_json(config.DATA_DIR / stem / "shots.json", {})
        count = len(data.get("shots", [])) if isinstance(data, dict) else 0
        marked = [mark for mark in footage.load(stem)["marks"] if mark["kind"] == "shot"]
        if marked:                      # marked on Game Footage: the game's stats are those marks (stats() below), so
            count = len(marked)         # its shots count here too, and the season's shot chart and heat map draw them
        film = training_film.light(stem, dash_common.clip_name(path), plan)
        title = film["name"] if film else f"vs {info['opponent']}" if info.get("opponent") else stem
        if film and film.get("date") and info.get("date_is_guess"):
            info = dict(info, date=film["date"])       # a training video's day is in its name
        found.append({"stem": stem, "opponent": info.get("opponent") or "", "date": info.get("date") or "", "shots": count,
                      "season_id": season_id, "test_clip": bool(info.get("test_clip")),
                      # a training video is not one of the season's games: the picker lists it only when it is open
                      "film": bool(film), "title": title + (f" · {info['date']}" if info.get("date") else "")})
    listed = {game["stem"] for game in found}
    for game in scheduled_games(season):
        if game["stem"] not in listed:       # two games on one day against one team share a name: listed once
            listed.add(game["stem"])
            found.append(game)
    found.sort(key=lambda game: (game["shots"] > 0, game["date"]), reverse=True)
    return {"games": found}


@router.get("/season/{season_id}")
def season_totals(season_id: str):
    """One season's totals (Stats > Season totals). Only that season's games count; test clips and copies never do."""
    import pipeline
    try:
        early = [{"stem": game["name"], "opponent": game["info"].get("opponent") or "", "date": game["info"].get("date") or ""}
                 for game in library.games_in(season_id=season_id) if pipeline.early_of(game["name"])]
        summary = library.season_summary(season_id, leave_out=[game["stem"] for game in early])
    except library.Problem as error:
        raise HTTPException(400, str(error))
    roster = summary["season"].get("roster") or {}
    names = roster.get("players") or {}
    players = [dict(player) for player in summary["players"]]
    seen = {player["number"] for player in players}
    for number, name in names.items():          # the whole roster is listed, a player with no game yet too
        if number not in seen:
            players.append({"number": number, "name": name, "games": 0, "points": 0, "points_per_game": None,
                            "field_goals": {"made": 0, "tried": 0, "pct": None}, "threes": {"made": 0, "tried": 0, "pct": None},
                            "free_throws": {"made": 0, "tried": 0, "pct": None}, "seen_s": 0, "distance_ft": 0,
                            "distance_per_game_ft": None})
    games = [{"stem": row["stem"], "date": row["date"], "opponent": row["opponent"], "result": row["result"],
              "points_us": row["points_us"], "points_them": row["points_them"], "points_from": row["points_from"]}
             for row in summary["games"]]
    return {"season": {key: summary["season"].get(key) for key in ("id", "name", "start", "current")},
            "games": games, "games_count": summary["games_count"], "record": summary["record"],
            "points_per_game": summary["points_per_game"], "allowed_per_game": summary["allowed_per_game"],
            "field_goals": summary["field_goals"], "threes": summary["threes"], "free_throws": summary["free_throws"],
            "tagged_points": sum(player["points"] for player in summary["players"]),
            "players": players, "leaders": summary["leaders"], "provisional": summary["provisional"],
            "early": {"count": len(early), "games": early}}


def film_of(stem, video=None):
    """{"name", "level", "date"} when the game is a Training Film video, else None. One with no video on this
    computer is looked up in the Drive folder's list (training_film.films)."""
    found = training_film.light(stem, video)
    if found or video:
        return found
    if training_film.cleaned(stem):
        name, date = training_film.name_and_date(stem)
        return {"name": name, "level": "", "date": date}
    try:
        row = training_film.film(stem)
    except Exception:               # noqa: BLE001 - Drive not connected: then it is no training video we know of
        row = None
    return {"name": row["name"], "level": row["level"], "date": row["date"]} if row else None


def film_info(stem, film):
    """A training video's game info: the day in its name stands in until a date is typed (not the file's own day)."""
    info = library.game_info(stem)
    if film.get("date") and (info.get("date_is_guess") or not info.get("date")):
        info = dict(info, date=film["date"], date_is_guess=False)
    return info


def film_numbers(stem, who):
    """The jersey numbers the model read on each team of a training video, as box score names with no name:
    {"us": {number: ""}, "them": {number: ""}}. Nothing before Colab has read the jerseys."""
    read = library.jersey_numbers(stem)
    return {side: {number: "" for number in sorted(read.get(who.get(key)) or (), key=lambda n: int(n) if n.isdigit() else 999)}
            for side, key in (("us", "our_team"), ("them", "their_team"))}


def film_frame(stem, film, has_video):
    """Game stats of a training video with nothing to count yet (not on this computer, or not processed): the
    page's framework with the numbers the model has read so far, never another game's stats."""
    info = film_info(stem, film)
    numbers = film_numbers(stem, library.sides(stem))
    box = {"us": shot_chart.box_score([], numbers["us"]), "them": shot_chart.box_score([], numbers["them"])}
    for side in box.values():
        side["totals"].update({"ast": 0, "to": 0, "stl": 0})
    watch = {"url": None, "kind": None}
    if has_video:
        try:
            watch = api_tag.watch_reply(stem, library.video_of(stem))
        except Exception:           # noqa: BLE001 - the working copy is gone (cleaned up): no clips to play
            pass
    return {"stem": stem, "film": True, "no_video": not has_video, "fixture": None, "early": None, "info": info, "title": film["name"],
            "court": {"length_ft": config.COURT_LENGTH_FT, "width_ft": config.COURT_WIDTH_FT},
            "watch": watch, "our_team": None, "their_team": None, "shots": [], "from": "footage",
            "quarters": shot_chart.quarters([]), "typed_quarters": info.get("quarters"),
            "zones": {"us": shot_chart.zones([]), "them": shot_chart.zones([])}, "box": box,
            "tracking": {"events": 0, "confirmed": 0, "words": ""}, "play_by_play": [],
            "score": {"us": 0, "them": 0, "typed_us": info.get("score_us"), "typed_them": info.get("score_them")}}


def rows_of(stem, video, named=True):
    data, court = shots.load_shots(video), shots.court_size(video)
    try:
        moments = shots.load_moments(video)
    except (shots.Problem, SystemExit, OSError):
        moments = None
    watch = api_tag.watch_reply(stem, video)
    who = library.sides(stem)
    names = api_tag.names_of(stem, who) if named else {}      # a training video's players are numbers only
    rows = []
    for shot in data["shots"]:
        view = shots.judge(shot, court)
        if shot["kind"] == "free throw":
            zone = "Free throws"
        elif view is None:
            zone = None
        else:
            zone = possessions.area_of(view, court[1])
        watch_time = shot["time_s"]
        if moments is not None:
            try:
                watch_time = shots.look_time(moments, shots.look_at(moments, shot["time_s"]), watch["kind"])
            except (KeyError, IndexError, ValueError, TypeError):
                pass
        rows.append({"id": shot["id"], "team": shot["team"], "us": shot["team"] == who["our_team"], "number": str(shot.get("number") or ""),
                     "name": names.get((shot["team"], shot.get("number"))), "made": bool(shot["made"]), "worth": shot.get("worth") or 2,
                     "kind": shot["kind"], "period": str(shot.get("period") or "1"), "half": shot_chart.half_of(shot.get("period")),
                     "time_s": shot["time_s"], "watch_time": watch_time,
                     "across": view["across"] if view else None, "from_baseline": view["from_baseline"] if view else None, "zone": zone})
    return rows, who, watch


def tracked_parts(stem, who):
    """The ball track's events the box score counts, and the words that say where AST, TO and STL come from."""
    events = ball_possession.counted_events(stem)
    counts = ball_possession.box_counts(stem)
    confirmed = sum(1 for event in events if event["confirmed"])
    review_kinds = [event for event in events if event["kind"] in ball_possession.KINDS_IN_REVIEW]
    if not review_kinds:
        words = ""
    elif confirmed >= len(review_kinds):
        words = "AST, TO and STL confirmed on AI Review"
    else:
        words = "AST, TO and STL from tracking until you confirm them on AI Review"
    return {"events": events, "counts": counts, "confirmed": confirmed, "words": words}


def add_tracked(box, counts, team):
    """Put AST, TO and STL on a box score's lines (and its totals) for one team."""
    totals = {"ast": 0, "to": 0, "stl": 0}
    have = {str(line["number"] or "?") for line in box["players"]}
    for (label, number) in counts:
        if label == team and number not in have:           # a player with a turnover but no shot still has a line
            box["players"].append(shot_chart.finish_line(shot_chart.empty_line(number, "")))
            have.add(number)
    for line in box["players"]:
        found = counts.get((team, str(line["number"] or "?")), {})
        for key in totals:
            line[key] = found.get(key, 0)
    for (label, number), found in counts.items():
        if label == team:
            for key in totals:
                totals[key] += found[key]
    box["totals"].update(totals)


def with_events(pbp, events, who):
    """The play-by-play with the tracked passes, turnovers, steals and assists between the shots, each with the
    score as it stood."""
    rows = [dict(row, row_kind="shot") for row in pbp]
    for event in events:
        team = event["to"]["team"] if event["kind"] == "steal" else event["from"]["team"]
        rows.append({"row_kind": event["kind"], "time_s": event["time_s"], "watch_time": event["time_s"],
                     "us": team == who["our_team"], "team": team, "period": None, "confirmed": event["confirmed"],
                     "from_number": event["from"].get("number"), "to_number": event["to"].get("number"),
                     "event_key": f"{event['kind']}:{event['id']}"})
    rows.sort(key=lambda row: (row.get("time_s") or 0, row["row_kind"] != "shot"))
    us = them = 0
    for row in rows:
        if row["row_kind"] == "shot":
            us, them = row["score_us"], row["score_them"]
        else:
            row["score_us"], row["score_them"] = us, them
    return rows


def without_video(stem):
    """Game stats of a scheduled game that has no video yet: the framework of the page, our roster, the typed scores."""
    found = scheduled(stem)
    if found is None:
        raise HTTPException(400, "That game is not in the clips folder and not on the schedule.")
    season_id, fixture, team = found
    info = dict(library.INFO_DEFAULTS, season_id=season_id, opponent_id=fixture["opponent_id"], opponent=team.get("name") or "",
                date=fixture["date"], home=fixture["home"], score_us=fixture["score_us"], score_them=fixture["score_them"],
                squad=fixture["squad"], quarters=fixture.get("quarters"), date_is_guess=False, time=fixture["time"])
    roster = library.roster_for(season_id)
    their_names = {number: name for number, name in (team.get("roster") or {}).items() if name}
    box = {"us": shot_chart.box_score([], {str(k): v for k, v in roster.items()}), "them": shot_chart.box_score([], their_names)}
    for side in box.values():
        side["totals"].update({"ast": 0, "to": 0, "stl": 0})
    return {"stem": stem, "film": False, "no_video": True, "fixture": {"season_id": season_id, "id": fixture["id"]}, "early": None, "info": info,
            "title": f"vs {info['opponent']}" if info["opponent"] else "Scheduled game",
            "court": {"length_ft": config.COURT_LENGTH_FT, "width_ft": config.COURT_WIDTH_FT},
            "watch": {"url": None, "kind": None}, "our_team": None, "their_team": None, "shots": [],
            "quarters": shot_chart.quarters([]), "typed_quarters": info["quarters"],
            "zones": {"us": shot_chart.zones([]), "them": shot_chart.zones([])}, "box": box,
            "tracking": {"events": 0, "confirmed": 0, "words": ""}, "play_by_play": [],
            "score": {"us": 0, "them": 0, "typed_us": info["score_us"], "typed_them": info["score_them"]}}


@router.get("/{stem}")
def game(stem: str):
    video = library.video_of(stem)
    film = film_of(stem, video)
    if not video:
        return film_frame(stem, film, False) if film else without_video(stem)
    if film:
        return film_game(stem, video, film)
    if footage.has_marks(stem):         # marked on Game Footage: no need for the tagged shots, nor for Colab to have run
        info = library.game_info(stem)
        roster = library.roster_for(info.get("season_id") or library.current_season_id())
        return from_footage(stem, video, info, roster, api_tag.watch_reply(stem, video))
    try:
        rows, who, watch = rows_of(stem, video)
    except shots.Problem as problem:
        raise HTTPException(409, str(problem))
    info = library.game_info(stem)
    roster = library.roster_for(info.get("season_id") or library.current_season_id())
    team = library.load_teams()["teams"].get(info.get("opponent_id") or "")
    their_names = {number: name for number, name in (team["roster"] if team else {}).items() if name}
    return from_tags(stem, info, rows, who, watch, {str(k): v for k, v in roster.items()}, their_names)


def film_game(stem, video, film):
    """Game stats of a training video on this computer: its own marks or tagged shots, two teams, numbers only."""
    info = film_info(stem, film)
    numbers = film_numbers(stem, library.sides(stem))
    try:
        if footage.has_marks(stem):
            reply = from_footage(stem, video, info, {}, api_tag.watch_reply(stem, video), numbers)
        else:
            rows, who, watch = rows_of(stem, video, named=False)
            reply = from_tags(stem, info, rows, who, watch, numbers["us"], numbers["them"])
    except (shots.Problem, HTTPException, SystemExit, OSError):
        return film_frame(stem, film, True)         # not processed yet (or cleaned up): the empty page, its own
    return dict(reply, film=True, title=film["name"])


def from_tags(stem, info, rows, who, watch, our_names, their_names):
    """Game stats from the shots tagged one by one (shots.json) and the ball track: a game from before Game Footage."""
    ours = [row for row in rows if row["us"]]
    theirs = [row for row in rows if not row["us"]]
    pbp = shot_chart.play_by_play(rows, who["our_team"])
    tracked = tracked_parts(stem, who)
    box = {"us": shot_chart.box_score(ours, our_names),
           "them": shot_chart.box_score(theirs, their_names)}
    add_tracked(box["us"], tracked["counts"], who["our_team"])
    add_tracked(box["them"], tracked["counts"], who["their_team"])
    import pipeline
    return {"stem": stem, "film": False, "early": pipeline.early_of(stem), "info": info, "title": (f"vs {info['opponent']}" if info.get("opponent") else stem),
            "court": library.court_of(stem), "watch": watch, "our_team": who["our_team"], "their_team": who["their_team"],
            "shots": rows, "quarters": shot_chart.quarters(rows), "typed_quarters": info.get("quarters"), "no_video": False, "from": "tags",
            "fixture": fixture_ref(stem), "zones": {"us": shot_chart.zones(ours), "them": shot_chart.zones(theirs)},
            "box": box, "tracking": {"events": len(tracked["events"]), "confirmed": tracked["confirmed"],
                                     "words": tracked["words"]},
            "play_by_play": with_events(pbp, tracked["events"], who), "score": {"us": pbp[-1]["score_us"] if pbp else 0, "them": pbp[-1]["score_them"] if pbp else 0,
                                           "typed_us": info.get("score_us"), "typed_them": info.get("score_them")}}


def from_footage(stem, video, info, roster, watch, numbers=None):
    """Game stats from the Game Footage marks (footage.py): the coach's own full markup of the game.
    numbers: for a training video, the numbers the model read on each team (film_numbers()): no names."""
    import pipeline
    marks = footage.load(stem)["marks"]
    if numbers is not None:
        our_names, their_names = numbers["us"], numbers["them"]
    else:
        team = library.load_teams()["teams"].get(info.get("opponent_id") or "")
        our_names = {str(number): name for number, name in roster.items()}
        their_names = {number: name for number, name in (team["roster"] if team else {}).items() if name}
    names = {("us", str(number)): name for number, name in our_names.items()}
    names.update({("them", str(number)): name for number, name in their_names.items()})
    court = shots.court_size(video)
    rows = footage.rows(stem, court, names)
    ours = [row for row in rows if row["us"]]
    theirs = [row for row in rows if not row["us"]]
    box = {"us": shot_chart.box_score(ours, our_names), "them": shot_chart.box_score(theirs, their_names)}
    counts = footage.counts(marks)
    for side, label in (("us", "us"), ("them", "them")):
        add_counts(box[side], counts, label, names)
    pbp = shot_chart.play_by_play(rows, "us")
    play = [dict(row, row_kind="shot") for row in pbp] + footage.events(marks)
    play.sort(key=lambda row: (row.get("time_s") or 0, row["row_kind"] != "shot"))
    us = them = 0
    for row in play:
        if row["row_kind"] == "shot":
            us, them = row["score_us"], row["score_them"]
        else:
            row["score_us"], row["score_them"] = us, them
    return {"stem": stem, "film": False, "early": pipeline.early_of(stem), "info": info, "title": (f"vs {info['opponent']}" if info.get("opponent") else stem),
            "court": library.court_of(stem), "watch": watch, "our_team": "us", "their_team": "them",
            "shots": rows, "quarters": shot_chart.quarters(rows), "typed_quarters": info.get("quarters"), "no_video": False,
            "from": "footage", "fixture": fixture_ref(stem),
            "zones": {"us": shot_chart.zones(ours), "them": shot_chart.zones(theirs)}, "box": box,
            "tracking": {"events": sum(1 for mark in marks if mark["kind"] != "shot"), "confirmed": 0,
                         "words": "REB, AST, STL and TO marked on Game Footage"},
            "play_by_play": play, "score": {"us": pbp[-1]["score_us"] if pbp else 0, "them": pbp[-1]["score_them"] if pbp else 0,
                                            "typed_us": info.get("score_us"), "typed_them": info.get("score_them")}}


def add_counts(box, counts, label, names):
    """Put REB, AST, STL and TO from the marks on a box score's lines and its totals."""
    totals = {"reb": 0, "ast": 0, "stl": 0, "to": 0}
    have = {str(line["number"] or "?") for line in box["players"]}
    for (team, number) in counts:
        if team == label and number not in have:
            box["players"].append(shot_chart.finish_line(shot_chart.empty_line(number, names.get((team, number)) or "")))
            have.add(number)
    for line in box["players"]:
        found = counts.get((label, str(line["number"] or "?")), {})
        for key in totals:
            line[key] = found.get(key, 0)
            totals[key] += line[key]
    box["totals"].update(totals)


def fixture_ref(stem):
    season_id, fixture = library.fixture_of_stem(stem)
    return {"season_id": season_id, "id": fixture["id"]} if fixture else None


@router.get("/{stem}/opponent")
def opponent(stem: str):
    if library.video_of(stem):
        info = library.game_info(stem)
    else:
        found = scheduled(stem)
        if found is None:
            raise HTTPException(400, "That game is not in the clips folder and not on the schedule.")
        info = {"opponent_id": found[1]["opponent_id"], "date": found[1]["date"]}
    team_id = info.get("opponent_id") or ""
    team = library.load_teams()["teams"].get(team_id)
    reply = {"team": None, "colours": list(library.JERSEY_COLOURS), "last_game": None}
    if not team:
        return reply
    reply["team"] = {"id": team_id, "name": team["name"], "roster": team["roster"],
                     "jersey": team["jersey"], "our_jersey": team["our_jersey"]}
    reply["last_game"] = last_game_against(stem, team_id, info.get("date") or "")
    return reply


def last_game_against(stem, team_id, date):
    """The newest game against the team other than this one ({"stem", "date"}), preferring one played before this
    game's date; None when this is the first meeting on record."""
    others = [game for game in library.games_in(team_id=team_id) if game["name"] != stem]
    before = [game for game in others if date and game["info"]["date"] and game["info"]["date"] < date]
    chosen = (before or others)[-1:]
    return {"stem": chosen[0]["name"], "date": chosen[0]["info"]["date"]} if chosen else None
