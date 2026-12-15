"""The AI Review tab (web/review.html): the hand tags checked against the models (ai_review.py), worked out here.

    GET  /api/ai-review/{stem}?watching=    ai_review.flags(): {"flags", "open", "total", "gate_open", "summary", "counts"};
                                            each flag also has "watch_time", its moment in the video being watched
    GET  /api/ai-review/{stem}?count=1      only {"open", "checked"}: the saved count, for the tab badge (cheap)
    POST /api/ai-review/{stem}/resolve      body {"key", "choice": "mine" | "model" | "reopen"} -> the flags again
    POST /api/ai-review/{stem}/resolve-all  body {"kind"}: "mine is right" for every open flag of that kind -> the flags

"source" in the reply says whose calls are compared: "footage" (the Game Footage marks) or "tags" (a game from before).
A game that is not processed yet still answers (its marks have nothing to be compared with).
"""
from fastapi import APIRouter, HTTPException

import ai_review
import api_tag
import shots

router = APIRouter(prefix="/api/ai-review")


def with_watch_times(reply, video, watching):
    """Each flag's moment in the video being watched (the tracked copy has its own clock)."""
    try:
        moments = shots.load_moments(video)
    except (shots.Problem, SystemExit, OSError):
        moments = None
    for flag in reply["flags"]:
        flag["watch_time"] = (shots.look_time(moments, shots.look_at(moments, flag["time_s"]), watching)
                              if moments and watching == "tracked" else flag["time_s"])
    return reply


@router.get("/{stem}")
def get(stem: str, count: int = 0, watching: str = "game"):
    if count:
        return {"open": ai_review.open_count(stem), "checked": ai_review.load(stem).get("checked")}
    video = api_tag.need_video(stem)
    return with_watch_times(api_tag.plainly(lambda: ai_review.flags(stem, video)), video, watching)


@router.post("/{stem}/resolve")
def resolve(stem: str, body: dict):
    video = api_tag.need_video(stem)
    try:
        reply = api_tag.plainly(lambda: ai_review.resolve(stem, video, str(body.get("key") or ""), str(body.get("choice") or "")))
    except ai_review.Problem as problem:
        raise HTTPException(400, str(problem))
    return with_watch_times(reply, video, str(body.get("watching") or "game"))


@router.post("/{stem}/resolve-all")
def resolve_all(stem: str, body: dict):
    video = api_tag.need_video(stem)
    try:
        reply = api_tag.plainly(lambda: ai_review.resolve_all(stem, video, str(body.get("kind") or "")))
    except ai_review.Problem as problem:
        raise HTTPException(400, str(problem))
    return with_watch_times(reply, video, str(body.get("watching") or "game"))
