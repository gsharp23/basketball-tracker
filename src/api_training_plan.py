"""SCS Training and Training Film (web/scs.html, random.html), and the Training mix of Model Training (improve.html).

The work is done by training_plan.py; this file only answers the pages. Everything is under /api/training:

    GET  /api/training/plan              both tables, the plan (games left out, the mix, the SCS share), the game kept
                                         for testing, the header lines, and the videos the Training Film picker offers
    PUT  /api/training/plan              body any of {"left_out": [...], "mix": "both" | "scs" | "other",
                                         "scs_share": 70, "test_game": "<game>" or null}: saved to data/_training/plan.json
                                         (the test game to project.json, as the Dataset screen does)
    POST /api/training/random            body {"video": "clips/Training Videos/x.mp4", "name", "level", "notes",
                                         "take_pictures": true}: add a random game, then start the usual picture-taking
                                         job of the Upload screen on it (POST /api/training/upload). Nothing on Colab.
    DELETE /api/training/random/{stem}   take a game off the random list (its pictures are kept)
    GET  /api/training/tags              the last "Learn from your marks" (tag_learning.last()), or {"result": null}
    POST /api/training/tags/learn        collect every game's marks as labels, check the shot finder against them and
                                         learn its confidence cut-off (tag_learning.learn); returns {"result": ...}
    GET  /api/training/random/pipeline   each Training Film video's six steps, as the SCS games have them
                                         (pipeline.one): {"games": {stem: {"current", "done", "steps", "status_label",
                                         "progress_words", "next", "archived", "results_back"}}}. Every step, Colab and
                                         Archive to Drive included, runs on the video's own game page (game.html).

Nothing here starts a training, touches Colab or Drive, or changes a model file: the game page does those.
"""
from pathlib import Path

from fastapi import APIRouter, HTTPException

import dash_common
import library
import training_data as td
import training_plan as plan_file
import training_versions as tv

router = APIRouter(prefix="/api/training")


def plainly(action):
    try:
        return action()
    except (plan_file.Problem, td.Problem, library.Problem) as problem:
        raise HTTPException(400, str(problem))


def season_names():
    try:
        return {key: row["name"] for key, row in library.load_seasons()["seasons"].items()}
    except (OSError, ValueError, library.Problem):
        return {}


def game_list():
    """Every video in the clips folder as training_plan.rows_for wants it: title ("vs Team A" / "@ Team A", or the file
    name when no opponent was typed), the typed date (none when it is only the file's date), the season."""
    names = season_names()
    games = []
    for path in dash_common.video_files():
        stem = path.stem
        try:
            info = library.game_info(stem)
        except (OSError, ValueError, library.Problem):
            info = {"opponent": "", "home": None, "date": "", "date_is_guess": True, "season_id": None,
                    "test_clip": False, "duplicate_of": None}
        title = (("@ " if info.get("home") is False else "vs ") + info["opponent"]) if info.get("opponent") else stem
        season = info.get("season_id") if info.get("season_id") in names else None
        games.append({"stem": stem, "video": dash_common.clip_name(path), "title": title,
                      "date": "" if info.get("date_is_guess") else str(info.get("date") or "")[:10],
                      "season": season, "season_name": names.get(season, ""),
                      "skip": bool(info.get("test_clip") or info.get("duplicate_of")),
                      # a game with a season or an opponent is one of the coach's own: the Training Film picker leaves it out
                      "own": bool(season or info.get("opponent"))})
    return games


def plan_answer():
    plan = plan_file.load_plan()
    labels = plainly(td.load_labels)
    test_game = td.load_project()["test_game"]
    games = game_list()
    scs, randoms = plan_file.rows_for(games, labels, tv.list_versions(), test_game, plan)
    taken = {row["stem"] for row in randoms}
    # The Training Film picker: the videos not listed as random yet that are not the coach's own games (no season, no
    # opponent), the Training Videos folder first.
    videos = [{"stem": game["stem"], "video": game["video"], "in_folder": plan_file.in_random_folder(game["video"])}
              for game in games if game["stem"] not in taken and not game["skip"]
              and (plan_file.in_random_folder(game["video"]) or not game["own"])]
    videos.sort(key=lambda row: (not row["in_folder"], row["video"].lower()))
    return {"plan": plan, "test_game": test_game, "scs": scs, "random": randoms, "summary": plan_file.summary(scs, randoms, plan),
            "videos": videos, "levels": list(plan_file.LEVELS), "mixes": list(plan_file.MIXES),
            "random_folder": plan_file.RANDOM_FOLDER, "per_game": td.DEFAULT_FRAMES}


@router.get("/plan")
def get_plan():
    return plan_answer()


@router.put("/plan")
def put_plan(body: dict):
    body = body if isinstance(body, dict) else {}
    changes = {key: body[key] for key in ("left_out", "mix", "scs_share") if key in body}
    if changes:
        plainly(lambda: plan_file.save_plan(changes))
    if "test_game" in body:
        game = body["test_game"]
        if game is not None and not isinstance(game, str):
            raise HTTPException(400, "Which game is the test game?")
        plainly(lambda: td.set_test_game(game or None))
    return plan_answer()


@router.post("/random")
def add_random(body: dict):
    body = body if isinstance(body, dict) else {}
    video = str(body.get("video") or "")
    if not dash_common.is_clip_video(video):
        raise HTTPException(400, "Pick a video from the clips folder.")
    stem = Path(video).stem
    if library.video_of(stem) != video:
        raise HTTPException(400, f"{video} is not listed in the clips folder (another video has the same name).")
    row = plainly(lambda: plan_file.add_random(stem, body.get("name"), body.get("level") or "Other", body.get("notes") or "", video))
    answer = {"added": row, "job": None, "message": f"{row['name']} is on the Training Film list."}
    if body.get("take_pictures", True):
        import api_training      # the Upload screen's own picture-taking job, unchanged
        try:
            started = api_training.upload({"games": [stem], "per_game": td.DEFAULT_FRAMES, "assist": True})
            answer["job"] = started.get("name")
            answer["message"] += " Taking pictures now: watch it on the Upload screen."
        except HTTPException as problem:
            answer["message"] += f" The pictures were not started: {problem.detail}"
    return answer


@router.get("/tags")
def tags_result():
    import tag_learning
    return {"result": tag_learning.last()}


@router.post("/tags/learn")
def tags_learn():
    import tag_learning
    try:
        return {"result": tag_learning.learn(say=lambda words: None)}
    except OSError as error:
        raise HTTPException(503, f"The marks could not be read: {error}")


@router.get("/random/pipeline")
def random_pipeline():
    """Where each Training Film video is in the six steps (the same steps as an SCS game). Read from the whole game
    list at once (api_process.game_rows), which looks at Drive: the page asks for it after drawing the table."""
    import api_process
    import pipeline
    plan = plan_file.load_plan()
    wanted = {row["stem"] for row in plan["random"]}
    try:
        _, rows = api_process.game_rows(keep_drive=True)
    except OSError:
        raise HTTPException(503, "The data folders cannot be read.")
    games = {}
    for row in rows:
        if row["stem"] not in wanted and not plan_file.in_random_folder(row.get("video")):
            continue
        game = pipeline.one(row)
        games[row["stem"]] = {"current": game["current"], "done": game["done"], "status_label": game["status_label"],
                              "progress_words": game["progress_words"], "archived": bool(game["archived"]),
                              "results_back": game["steps"][2]["state"] == "done",
                              "steps": [{"label": step["label"], "state": step["state"]} for step in game["steps"]],
                              "next": game["next"]}
    return {"games": games}


@router.delete("/random/{stem}")
def delete_random(stem: str):
    if not plan_file.remove_random(stem):
        raise HTTPException(404, "That video is not on the Training Film list.")
    return {"removed": stem}
