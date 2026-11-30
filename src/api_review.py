"""The Camera screen (web/camera.html, step 5 Reviewed): its review state. The video, the shots and their edits
are the Tag screen's own routes (/api/tag/{stem}/setup, /shots, PUT and DELETE /shots/{id}); Fix and + Made /
+ Miss open the Tag screen itself (tag.html?game=&t=&from=camera), the one place a shot's spot and jersey are set.

    GET  /api/review/{stem}                 review.state(): accepted, pending, done, counts
    POST /api/review/{stem}/accept          body {"id", "on": true|false}
    POST /api/review/{stem}/done            body {"done": true|false}: the game is reviewed (step 5) or not
    POST /api/review/{stem}/suggestion      body {"key": "shot:3", "action": "accept"|"reject"|"reject_rest",
                                                  "made": true|false (optional)}: a model's suggestion (suggestions.py)
"""
from fastapi import APIRouter, HTTPException

import api_tag
import review
import shots
import suggestions

router = APIRouter(prefix="/api/review")


def game_shots(stem):
    video = api_tag.need_video(stem)
    return api_tag.plainly(lambda: shots.load_shots(video))["shots"]


@router.get("/{stem}")
def get(stem: str):
    return review.state(stem, game_shots(stem))


@router.post("/{stem}/accept")
def accept(stem: str, body: dict):
    found = game_shots(stem)
    try:
        shot_id = int(body.get("id"))
    except (TypeError, ValueError):
        raise HTTPException(400, "Which shot? Choose one in the list.")
    if not any(int(shot["id"]) == shot_id for shot in found):
        raise HTTPException(404, "That shot is not in this game any more. Reload the page.")
    review.accept(stem, shot_id, body.get("on", True) is not False)
    return review.state(stem, found)


@router.post("/{stem}/done")
def done(stem: str, body: dict):
    try:
        return review.set_done(stem, body.get("done", True) is not False, game_shots(stem))
    except review.Problem as problem:
        raise HTTPException(400, str(problem))


@router.post("/{stem}/suggestion")
def suggestion(stem: str, body: dict):
    video = api_tag.need_video(stem)
    made = body.get("made")
    try:
        suggestions.act(stem, video, str(body.get("key") or ""), str(body.get("action") or ""),
                        None if made is None else bool(made))
    except review.Problem as problem:
        raise HTTPException(400, str(problem))
    return review.state(stem, game_shots(stem))
