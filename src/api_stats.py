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
"""
from fastapi import APIRouter, HTTPException

import api_tag
import ball_possession
import config
import dash_common
import library
import possessions
import shot_chart
import shots

router = APIRouter(prefix="/api/stats")


@router.get("/games")
def games(season: str = None):
    found = []
    known = library.load_seasons()["seasons"]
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
        found.append({"stem": stem, "opponent": info.get("opponent") or "", "date": info.get("date") or "", "shots": count,
                      "season_id": season_id, "test_clip": bool(info.get("test_clip")),
                      "title": (f"vs {info['opponent']}" if info.get("opponent") else stem) + (f" · {info['date']}" if info.get("date") else "")})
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


def rows_of(stem, video):
    data, court = shots.load_shots(video), shots.court_size(video)
    try:
        moments = shots.load_moments(video)
    except (shots.Problem, SystemExit, OSError):
        moments = None
    watch = api_tag.watch_reply(stem, video)
    who = library.sides(stem)
    names = api_tag.names_of(stem, who)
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
        words = "AST, TO and STL confirmed on Shot Review"
    else:
        words = "AST, TO and STL from tracking until you confirm them on Shot Review"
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


@router.get("/{stem}")
def game(stem: str):
    video = api_tag.need_video(stem)
    try:
        rows, who, watch = rows_of(stem, video)
    except shots.Problem as problem:
        raise HTTPException(409, str(problem))
    info = library.game_info(stem)
    roster = library.roster_for(info.get("season_id") or library.current_season_id())
    ours = [row for row in rows if row["us"]]
    theirs = [row for row in rows if not row["us"]]
    pbp = shot_chart.play_by_play(rows, who["our_team"])
    tracked = tracked_parts(stem, who)
    team = library.load_teams()["teams"].get(info.get("opponent_id") or "")
    their_names = {number: name for number, name in (team["roster"] if team else {}).items() if name}
    box = {"us": shot_chart.box_score(ours, {str(k): v for k, v in roster.items()}),
           "them": shot_chart.box_score(theirs, their_names)}
    add_tracked(box["us"], tracked["counts"], who["our_team"])
    add_tracked(box["them"], tracked["counts"], who["their_team"])
    import pipeline
    return {"stem": stem, "early": pipeline.early_of(stem), "info": info, "title": (f"vs {info['opponent']}" if info.get("opponent") else stem),
            "court": library.court_of(stem), "watch": watch, "our_team": who["our_team"], "their_team": who["their_team"],
            "shots": rows, "quarters": shot_chart.quarters(rows), "zones": {"us": shot_chart.zones(ours), "them": shot_chart.zones(theirs)},
            "box": box, "tracking": {"events": len(tracked["events"]), "confirmed": tracked["confirmed"],
                                     "words": tracked["words"]},
            "play_by_play": with_events(pbp, tracked["events"], who), "score": {"us": pbp[-1]["score_us"] if pbp else 0, "them": pbp[-1]["score_them"] if pbp else 0,
                                           "typed_us": info.get("score_us"), "typed_them": info.get("score_them")}}


@router.get("/{stem}/opponent")
def opponent(stem: str):
    api_tag.need_video(stem)
    info = library.game_info(stem)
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
