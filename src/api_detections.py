"""Check detections, per game (pipeline step 4; see detection_check.py). The Game page's card and its button.

    GET  /api/detections/{stem}         detection_check.status(): how many of the ~40 pictures are confirmed, the score
    POST /api/detections/{stem}/start   start the check: take more pictures of this game if it has too few (the
                                        existing pick_frames job, with label assist), then fill the check
The editor itself is the Annotate screen (annotate.html?game=<stem>&check=1), unchanged but for its queue keeping to
the check's pictures.
"""
from fastapi import APIRouter, HTTPException

import api_training
import detection_check
import library
import training_data as td

router = APIRouter(prefix="/api/detections")


def running():
    job = api_training.job_state()
    return bool(job["running"] or job["starting"])


@router.get("/{stem}")
def get(stem: str):
    labels = api_training.plainly(td.load_labels)
    try:
        return detection_check.status(stem, labels, running())
    except OSError as problem:
        raise HTTPException(503, f"The data folder cannot be read ({problem}).")


@router.post("/{stem}/start")
def start(stem: str):
    video = library.video_of(stem)
    if not video:
        raise HTTPException(400, "This game's video is not in the clips folder, so there are no pictures to check yet.")
    with api_training.plainly(td.labels_lock):
        labels = api_training.plainly(td.load_labels)
        check = detection_check.read(stem) or detection_check.new_record(stem)
        detection_check.write(stem, check)
        check = detection_check.refresh(stem, labels, check)
    job = None
    if not running():
        needed = detection_check.pictures_needed(stem, labels, check)
        if needed:
            job = api_training.start_pick([video], ["--frames", str(needed)])
        elif len(check["frames"]) < check["target"] and td.frames_without_assist(labels, stem):
            job = api_training.start_pick([video], ["--assist-only"])
    reply = detection_check.status(stem, labels, running() or bool(job))
    reply["job"] = job
    return reply
