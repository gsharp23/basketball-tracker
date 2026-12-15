"""Training Film (web/random.html), and on Model Training (improve.html) the Training mix and "Your games in the
next build" (which of the coach's own games are left out, and the game kept for testing).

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

    GET  /api/training/film              the training videos, listed from the Model Training Games folder on Google
                                         Drive (training_film.films()): {"films", "folder", "connected", "message"}
    GET  /api/training/film/side         the same list, short, for the menu's Training Film tree: {"films": [{"stem",
                                         "name", "date", "date_words", "working"}]} (the ones being worked on first)
    GET  /api/training/film/{stem}       one training video and its copy from Drive: {"film", "copy"}; {"film": null}
                                         when the game is not a training video
    PUT  /api/training/film/{stem}       body any of {"level": "Varsity" | "MS" | "Other", "name", "notes"}: kept in the plan
    POST /api/training/film/{stem}/bring start copying the video from Drive to this computer (step 1 of its six steps)

Nothing here starts a training, touches Colab, or changes a model file: the game page does those. The only files
moved are a training video's own copy from Drive (bring) and, on the game page, its Clean up (api_archive.py).
"""
from pathlib import Path

from fastapi import APIRouter, HTTPException

import dash_common
import drive_link
import library
import main
import training_data as td
import training_film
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
    randoms = with_drive_films(randoms, labels, plan)
    return {"plan": plan, "test_game": test_game, "scs": scs, "random": randoms, "summary": plan_file.summary(scs, randoms, plan),
            "videos": videos, "levels": list(plan_file.LEVELS), "mixes": list(plan_file.MIXES),
            "random_folder": plan_file.RANDOM_FOLDER, "per_game": td.DEFAULT_FRAMES}


def with_drive_films(randoms, labels, plan):
    """The Training Film table: every row gets what the Drive folder says about it ("on_drive", "local", "cleaned",
    the name and date read from the file's name), and the videos that are only in the Model Training Games folder
    on Drive are added as rows of their own."""
    by_stem = {row["stem"]: row for row in randoms}
    counts = plan_file.picture_counts(labels)
    rows = []
    for film in training_film.films():
        row = by_stem.pop(film["stem"], None)
        if row is None:
            mine = counts.get(film["stem"], plan_file.EMPTY)
            row = {"stem": film["stem"], "video": "", "pictures": mine["pictures"], "confirmed": mine["checked"],
                   "unchecked": mine["unchecked"], "boxes": mine["boxes"], "used_in": [],
                   "selected": film["stem"] not in plan["left_out"], "notes": film["notes"],
                   "status": plan_file.random_status(film["stem"], mine, plan), "missing": False}
        row.update(name=film["name"], level=film["level"], date=film["date"], date_words=film["date_words"],
                   on_drive=film["on_drive"], local=film["local"], cleaned=film["cleaned"], bytes=film["bytes"],
                   working=film["working"],
                   source=training_film.FILM_FOLDER if film["on_drive"] else row.get("source", ""))
        if film["on_drive"] or film["cleaned"]:
            row["missing"] = False          # not on this computer, but kept on Drive: it can be copied back
        rows.append(row)
    for row in by_stem.values():            # (never happens: films() lists every one of them)
        rows.append(dict(row, on_drive=False, local=bool(row.get("video")), cleaned=False, bytes=None, date_words="",
                         working=bool(row.get("video"))))
    return rows


@router.get("/film")
def film_list():
    check = drive_link.connection()
    folder = training_film.film_dir()
    return {"films": training_film.films(), "connected": check["connected"], "message": check["message"],
            "folder": main.windows_path(folder) if folder else "",
            "folder_name": training_film.FILM_FOLDER, "levels": list(plan_file.LEVELS)}


@router.get("/film/side")
def film_side():
    return {"films": [{"stem": row["stem"], "name": row["name"], "date": row["date"], "date_words": row["date_words"],
                       "working": row["working"]} for row in training_film.films()]}


@router.get("/film/{stem}")
def film_one(stem: str):
    row = training_film.film(stem)
    if row is None:
        return {"film": None}       # a season game: the game page asks about every game, so this is not an error
    return {"film": row, "copy": training_film.bring_status(stem), "levels": list(plan_file.LEVELS),
            "folder_name": training_film.FILM_FOLDER}


@router.put("/film/{stem}")
def film_save(stem: str, body: dict):
    body = body if isinstance(body, dict) else {}
    row = plainly(lambda: training_film.save(stem, name=body.get("name"), level=body.get("level"), notes=body.get("notes")))
    return {"film": row}


@router.post("/film/{stem}/bring")
def film_bring(stem: str):
    try:
        return {"copy": training_film.bring(stem)}
    except library.Problem as problem:
        raise HTTPException(409, str(problem))
    except OSError as error:
        raise HTTPException(409, f"The video could not be copied: {error}")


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

    def keep(stem, game):
        games[stem] = {"current": game["current"], "done": game["done"], "status_label": game["status_label"],
                       "progress_words": game["progress_words"], "archived": bool(game["archived"]),
                       "results_back": game["steps"][2]["state"] == "done",
                       "steps": [{"label": step["label"], "state": step["state"]} for step in game["steps"]],
                       "next": game["next"]}

    for row in rows:
        if row["stem"] not in wanted and not plan_file.in_random_folder(row.get("video")):
            continue
        keep(row["stem"], pipeline.one(row))
    for film in training_film.films():          # the ones that are on Drive only: step 1 is the copy to this computer
        if film["stem"] not in games:
            pending = training_film.pending_row(film["stem"])
            if pending:
                keep(film["stem"], pipeline.one(pending))
    return {"games": games}


@router.delete("/random/{stem}")
def delete_random(stem: str):
    if not plan_file.remove_random(stem):
        raise HTTPException(404, "That video is not on the Training Film list.")
    return {"removed": stem}
