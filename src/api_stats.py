"""Court-first Stats (web/stats.html, pipeline step 6). Built from the tagged shots (shots.json) and the game's info.

    GET /api/stats/games          the games that have a video, newest first, with how many shots are tagged
    GET /api/stats/{stem}         the game: court, video to play clips from, every shot as a row (shot_chart),
                                  zones and box score per team, play-by-play, the score from the tagged shots
"""
from fastapi import APIRouter, HTTPException

import api_tag
import config
import dash_common
import library
import possessions
import shot_chart
import shots

router = APIRouter(prefix="/api/stats")


@router.get("/games")
def games():
    found = []
    for path in dash_common.video_files():
        stem = path.stem
        info = library.game_info(stem)
        data = dash_common.read_json(config.DATA_DIR / stem / "shots.json", {})
        count = len(data.get("shots", [])) if isinstance(data, dict) else 0
        found.append({"stem": stem, "opponent": info.get("opponent") or "", "date": info.get("date") or "", "shots": count,
                      "title": (f"vs {info['opponent']}" if info.get("opponent") else stem) + (f" · {info['date']}" if info.get("date") else "")})
    found.sort(key=lambda game: (game["shots"] > 0, game["date"]), reverse=True)
    return {"games": found}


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
    return {"stem": stem, "info": info, "title": (f"vs {info['opponent']}" if info.get("opponent") else stem),
            "court": library.court_of(stem), "watch": watch, "our_team": who["our_team"], "their_team": who["their_team"],
            "shots": rows, "zones": {"us": shot_chart.zones(ours), "them": shot_chart.zones(theirs)},
            "box": {"us": shot_chart.box_score(ours, {str(k): v for k, v in roster.items()}), "them": shot_chart.box_score(theirs)},
            "play_by_play": pbp, "score": {"us": pbp[-1]["score_us"] if pbp else 0, "them": pbp[-1]["score_them"] if pbp else 0,
                                           "typed_us": info.get("score_us"), "typed_them": info.get("score_them")}}
