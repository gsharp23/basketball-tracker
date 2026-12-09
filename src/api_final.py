"""The Final Review tab (web/final.html): the coach's tags matched against the AI's shots (final_review.py).

    GET  /api/final/{stem}?watching=          final_review.work_out(): {"moments", "count", "match", "differ", "decided",
                                              "open", "locked", "locked_at", "can_lock", "words"}; each moment also has
                                              "watch_time", its moment in the video being watched
    GET  /api/final/{stem}?brief=1            only {"locked", "locked_at"} (cheap: for the other tabs)
    PUT  /api/final/{stem}/moments/{key}      body {"use": "mine" | "ai", "watching"} -> the moments again
    POST /api/final/{stem}/lock               lock the final stats (refused while a difference has no decision)
    POST /api/final/{stem}/unlock             back to ready for review
"""
from fastapi import APIRouter, HTTPException

import api_ai_review
import api_tag
import final_review

router = APIRouter(prefix="/api/final")


def answer(stem, action, watching="game"):
    """Run a final_review call for this game; its Problem becomes a plain 400. Adds each moment's watch time."""
    video = api_tag.need_video(stem)
    try:
        reply = api_tag.plainly(lambda: action(video))
    except final_review.Problem as problem:
        raise HTTPException(400, str(problem))
    # the watch times are worked out as AI Review's are (the tracked copy of the video has its own clock)
    api_ai_review.with_watch_times({"flags": reply["moments"]}, video, watching)
    return reply


@router.get("/{stem}")
def get(stem: str, watching: str = "game", brief: int = 0):
    if brief:
        data = final_review.load(stem)
        return {"locked": bool(data.get("locked")), "locked_at": data.get("locked_at")}
    return answer(stem, lambda video: final_review.work_out(stem, video), watching)


@router.put("/{stem}/moments/{key}")
def decide(stem: str, key: str, body: dict):
    use = str(body.get("use") or "")
    return answer(stem, lambda video: final_review.decide(stem, video, key, use), str(body.get("watching") or "game"))


@router.post("/{stem}/lock")
def lock(stem: str, body: dict = None):
    return answer(stem, lambda video: final_review.lock(stem, video), str((body or {}).get("watching") or "game"))


@router.post("/{stem}/unlock")
def unlock(stem: str, body: dict = None):
    def action(video):
        final_review.unlock(stem)
        return final_review.work_out(stem, video)
    return answer(stem, action, str((body or {}).get("watching") or "game"))
