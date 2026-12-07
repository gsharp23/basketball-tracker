"""Archive to Drive and Bring back (used by game.html through game_pipeline.js, and by the Game Library).

    GET  /api/archive                 {"games": archive.archived_list(), "connected": bool}
    GET  /api/archive/{stem}          archive.status(stem): {"archived", "marker", "job" {kind, state, how_far, words...}, "connected"}
    POST /api/archive/{stem}          move the game's heavy files to the Drive folder (a thread; GET shows how far)
                                      body {"keep": ["video"]} leaves that kind's laptop copy in place
    POST /api/archive/{stem}/back     copy them back from Drive (the Drive copy stays)
    Refusals are a 409 with plain words (not connected, being processed, copied right now, already on Drive).
The logic is all in archive.py; nothing here touches the files.
"""
from fastapi import APIRouter, HTTPException

import archive
import drive_link
from library import Problem

router = APIRouter(prefix="/api/archive")


@router.get("")
def archived():
    return {"games": archive.archived_list(), "connected": drive_link.is_connected()}


@router.get("/{stem}")
def status(stem: str):
    return archive.status(stem)


@router.post("/{stem}")
def to_drive(stem: str, body: dict = None):
    keep = body.get("keep") if isinstance(body, dict) and isinstance(body.get("keep"), list) else []
    try:
        return archive.archive_game(stem, keep=tuple(str(kind) for kind in keep))
    except Problem as error:
        raise HTTPException(409, str(error))
    except OSError as error:
        raise HTTPException(409, f"The game could not be archived: {error}")


@router.post("/{stem}/back")
def back(stem: str):
    try:
        return archive.bring_back(stem)
    except Problem as error:
        raise HTTPException(409, str(error))
    except OSError as error:
        raise HTTPException(409, f"The game could not be brought back: {error}")
