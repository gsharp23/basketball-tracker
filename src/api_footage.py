"""Game Footage, the tab after Pipeline (web/footage.html): watch the whole game and mark it from the keyboard.
The marks are kept by footage.py; Game Stats reads them (api_stats.py) and the training step learns from them
(tag_learning.py).

    GET /api/footage/{stem}    {"stem", "title", "info", "has_video", "watch" {"url", "kind"}, "marks", "updated",
                               "roster" {number: name} (ours, the season's), "their_roster" {number: name},
                               "court" {"width_ft", "length_ft"}, "periods", "fps" (for the frame-by-frame
                               buttons; 30 when the video does not say), "film" (True for a Training Film video),
                               "from_tags" (how many of the marks are shots tagged before Game Footage, brought
                               over from shots.json: they are kept as marks with the first change)}
                               A scheduled game with no video yet answers with "has_video": false and no marks.
                               A Training Film video has no rosters: its players are not the coach's, so the
                               marks show jersey numbers only.
    PUT /api/footage/{stem}    body {"marks": [...]}: every mark of the game (footage.py's MARK), checked and kept.
                               Returns the same as GET.
"""
from fastapi import APIRouter, HTTPException

import api_tag
import config
import footage
import library
import shots
import training_film

router = APIRouter(prefix="/api/footage")

_fps = {}       # video -> frames per second, read once from the file's header


def fps_of(video):
    """Frames per second of the game video (for stepping one frame at a time); 30 when it cannot be read."""
    if video not in _fps:
        found = None
        try:
            import api_game
            found = api_game.video_fps(config.video_path(video))
        except Exception:               # noqa: BLE001 - a header that cannot be read only costs the exact frame length
            found = None
        if not found:
            return 30.0
        _fps[video] = round(float(found), 3)
    return _fps[video]


def answer(stem):
    video = library.video_of(stem)
    if not video:
        import api_stats
        found = api_stats.scheduled(stem)
        if found is None:
            raise HTTPException(400, "That game is not in the clips folder and not on the schedule.")
        team = found[2]
        return {"stem": stem, "title": f"vs {team.get('name')}" if team.get("name") else stem, "info": {"date": found[1]["date"]},
                "has_video": False, "watch": {"url": None, "kind": None}, "marks": [], "updated": "", "roster": {},
                "their_roster": {}, "court": None, "periods": list(footage.PERIODS)}
    info = library.game_info(stem)
    team = library.load_teams()["teams"].get(info.get("opponent_id") or "") or {}
    court = library.court_of(stem)
    saved = footage.load(stem)
    marks, from_tags = saved["marks"], 0
    if footage.source_of(stem) == "tags":
        # A game from before Game Footage: its tagged shots open here as marks, and the first change keeps them.
        try:
            marks = footage.marks_from_tags(stem, library.sides(stem)["our_team"], shots.court_size(video))
        except (shots.Problem, SystemExit, OSError):
            marks = footage.marks_from_tags(stem, library.sides(stem)["our_team"], None)
        from_tags = len(marks)
    film = training_film.light(stem, video)
    title = film["name"] if film else f"vs {info['opponent']}" if info.get("opponent") else stem
    return {"stem": stem, "title": title, "info": info, "has_video": True,
            "watch": api_tag.watch_reply(stem, video), "marks": marks, "updated": saved["updated"], "from_tags": from_tags,
            # A training video's players are not the coach's: no names, only the numbers that are marked.
            "roster": {} if film else library.roster_for(info.get("season_id") or library.current_season_id()),
            "their_roster": {} if film else {number: name for number, name in (team.get("roster") or {}).items()},
            "court": court, "periods": list(footage.PERIODS), "fps": fps_of(video), "film": bool(film)}


@router.get("/{stem}")
def get_marks(stem: str):
    return answer(stem)


@router.put("/{stem}")
def put_marks(stem: str, body: dict):
    if not library.video_of(stem):
        raise HTTPException(400, "This game has no video yet: it can be marked once the video is in.")
    try:
        footage.save(stem, (body or {}).get("marks") if isinstance(body, dict) else None)
    except footage.Problem as problem:
        raise HTTPException(400, str(problem))
    return answer(stem)
