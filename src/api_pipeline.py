"""The pipeline routes: the Home page, the full schedule, the downloads and "Add a game" (web/home.html, games.html,
settings.html#add-game).

    GET  /api/pipeline?season=<id>         pipeline.home(): "games" (one season's games, newest first, each with its six
                                           steps; every game with no ?season= or season=all), "season", "seasons",
                                           "duplicates" (videos hidden as copies of another game),
                                           "current", "next_up", "summary", "downloading", "new_videos", "colab"...
    GET  /api/pipeline/side                the sidebar's foot: {"season", "record"}
    GET  /api/pipeline/downloads           {"downloads": {stem: downloader.status}, "active": bool}  (Home polls this)
    GET  /api/pipeline/downloads/{stem}    one game's download state
    POST /api/pipeline/downloads/{stem}/start   start (again) the download of a game: "Try again"
    POST /api/pipeline/add                 add a game, the one way: body {"stem"? (a video in the clips folder), "opponent",
                                           "date", "home", "season_id", "squad", "score_us", "score_them", "test_clip"}.
                                           With a stem the game's info is saved as PUT /api/games/{stem}/info would
                                           (library.save_game_info) and its download settles at once ("Uploaded").
                                           Without one the game goes on the season's schedule (library.add_fixture) and
                                           its download starts that moment (downloader.start) under the name the nightly
                                           download would give it. Returns {"stem", "video", "new_game", "download", "next"}.
    POST /api/pipeline/clips/refresh       Refresh in Settings > Add a game: read the clips folder now and link a nightly
                                           file to its scheduled game (downloader.link_new_videos). Returns {"linked",
                                           "clips_checked"}. Home itself never does this (it only says when it was done).
    GET  /api/pipeline/{stem}              one game's pipeline (404 when there is no such game)
    GET  /api/pipeline/{stem}/model        the models this game may be found with (game_model.choices)
    PUT  /api/pipeline/{stem}/model        body {"model": name or ""}: this game's own model, before detection starts
"""
import threading

from fastapi import APIRouter, HTTPException

import downloader
import library
import pipeline

router = APIRouter(prefix="/api/pipeline")

# The downloads that were cut short last time start again, and a sweep looks for arrived videos every minute.
# In a thread: the clips folder is on a slow drive and the dashboard must answer at once.
router.add_event_handler("startup", lambda: threading.Thread(target=downloader.resume, daemon=True, name="download_resume").start())


def guard(action):
    try:
        return action()
    except library.Problem as error:
        raise HTTPException(400, str(error))
    except OSError:
        raise HTTPException(503, "The data folders cannot be read.")


@router.get("")
def home(season: str = None):
    return guard(lambda: pipeline.home(season))


@router.get("/side")
def side(season: str = None):
    return guard(lambda: pipeline.side(season))


@router.get("/downloads")
def downloads():
    statuses = guard(downloader.all_status)
    return {"downloads": statuses, "active": downloader.any_active(statuses)}


@router.get("/downloads/{stem}")
def download(stem: str):
    return guard(lambda: downloader.status(stem))


@router.post("/downloads/{stem}/start")
def start_download(stem: str):
    record = downloader.read_record(stem) or {}
    if not record and not library.video_of(stem):
        raise HTTPException(404, "That game has no download to start.")
    return guard(lambda: downloader.start(stem, record.get("opponent"), record.get("date"), record.get("season_id"), record.get("fixture_id")))


def is_new(stem):
    """A video nobody has added as a game yet: no opponent, no season, not a test clip (the Games page's rule)."""
    info = library.game_info(stem)
    return not info["opponent"] and not info["season_id"] and not info["test_clip"]


def same_fixture(season_id, opponent_id, date):
    """A fixture already on the schedule for that day and opponent without a video, or None."""
    season = library.load_seasons()["seasons"].get(season_id) or {}
    return next((row for row in season.get("schedule", []) if row["date"] == date and row["opponent_id"] == opponent_id and not row["stem"]), None)


def add_game(body):
    stem = str(body.get("stem") or "").strip()
    opponent = str(body.get("opponent") or "").strip()[:60]
    date = library.check_date(body.get("date"))
    season_id = body.get("season_id") or None
    if season_id == library.UNASSIGNED:
        season_id = None
    info = {key: body.get(key) for key in ("home", "squad", "score_us", "score_them", "test_clip") if key in body}
    if not stem and not opponent:
        raise library.Problem("Name the opponent.")
    if not stem and not date:
        raise library.Problem("Which day is the game? The video is named after it.")
    if not stem:
        guess = downloader.expected_stem(opponent, date)
        if library.video_of(guess):
            stem = guess                 # the nightly download already brought it
    if stem:
        if not library.video_of(stem):
            raise library.Problem("That video is not in the clips folder any more.")
        new_game = is_new(stem)
        changes = dict(info, season_id=season_id or library.UNASSIGNED, opponent=opponent, date=date)
        saved = library.save_game_info(stem, changes)
        # A fixture waiting for this game (added before the video came) takes the video.
        if season_id and saved["opponent_id"] and saved["date"]:
            fixture = same_fixture(season_id, saved["opponent_id"], saved["date"])
            if fixture:
                library.update_fixture(season_id, fixture["id"], {"stem": stem})
                pending = downloader.expected_stem(saved["opponent"], saved["date"])
                if pending != stem:
                    downloader.forget(pending)
        status = downloader.start(stem, saved["opponent"], saved["date"])
        return {"stem": stem, "video": library.video_of(stem), "new_game": new_game, "download": status,
                "next": f"game.html?game={stem}#court" if new_game and not saved["test_clip"] else f"game.html?game={stem}"}
    season_id = season_id or library.current_season_id()
    team_id = library.team_or_create(opponent)
    fixture = same_fixture(season_id, team_id, date)
    if fixture is None:
        fields = {"date": date, "opponent_id": team_id, "home": info.get("home"), "squad": info.get("squad") or "",
                  "score_us": info.get("score_us"), "score_them": info.get("score_them")}
        fixture = library.add_fixture(season_id, fields)
    else:
        fixture = library.update_fixture(season_id, fixture["id"], {key: info[key] for key in ("home", "squad", "score_us", "score_them") if key in info})
    stem = downloader.expected_stem(opponent, date)
    status = downloader.start(stem, opponent, date, season_id, fixture["id"])
    return {"stem": stem, "video": None, "new_game": True, "download": status, "fixture_id": fixture["id"], "next": "games.html"}


@router.post("/add")
def add(body: dict):
    return guard(lambda: add_game(body if isinstance(body, dict) else {}))


@router.post("/clips/refresh")
def refresh_clips():
    def look():
        linked = downloader.link_new_videos()
        downloader.forget_index()
        return {"linked": len(linked), "clips_checked": downloader.checked()}
    return guard(look)


@router.get("/{stem}/model")
def game_model_choices(stem: str):
    """The models this game may be processed with, the one chosen, and whether it is locked (game_model.py)."""
    import game_model
    try:
        return game_model.choices(stem)
    except game_model.Problem as problem:
        raise HTTPException(400, str(problem))


@router.put("/{stem}/model")
def choose_game_model(stem: str, body: dict):
    """body {"model": "detector_v8.pt"} or {"model": ""} (the usual model). 400 once detection has started."""
    import game_model
    try:
        return game_model.choose(stem, body.get("model"))
    except game_model.Problem as problem:
        raise HTTPException(400, str(problem))


@router.get("/{stem}")
def game(stem: str):
    found = guard(lambda: pipeline.game_pipeline(stem))
    if found is None:
        raise HTTPException(404, "That game is not in the clips folder and not on the schedule.")
    return found
