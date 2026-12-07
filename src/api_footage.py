"""Game Footage, the tab after Pipeline (web/footage.html): watch the whole game and mark it from the keyboard.
The marks are kept by footage.py; Game Stats reads them (api_stats.py) and the training step learns from them
(tag_learning.py).

    GET /api/footage/{stem}    {"stem", "title", "info", "has_video", "watch" {"url", "kind"}, "marks", "updated",
                               "roster" {number: name} (ours, the season's), "their_roster" {number: name},
                               "court" {"width_ft", "length_ft"}, "periods"}
                               A scheduled game with no video yet answers with "has_video": false and no marks.
    PUT /api/footage/{stem}    body {"marks": [...]}: every mark of the game (footage.py's MARK), checked and kept.
                               Returns the same as GET.
"""
from fastapi import APIRouter, HTTPException

import api_tag
import footage
import library

router = APIRouter(prefix="/api/footage")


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
    return {"stem": stem, "title": f"vs {info['opponent']}" if info.get("opponent") else stem, "info": info, "has_video": True,
            "watch": api_tag.watch_reply(stem, video), "marks": saved["marks"], "updated": saved["updated"],
            "roster": library.roster_for(info.get("season_id") or library.current_season_id()),
            "their_roster": {number: name for number, name in (team.get("roster") or {}).items()},
            "court": court, "periods": list(footage.PERIODS)}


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
