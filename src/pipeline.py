"""The six-step pipeline of a game, worked out from the files that already exist.

    1 Downloads          the video is in the clips folder (downloader.py: "Uploaded", "Downloading 64%", "Waiting")
    2 Mark the court     court_setup.json and court_calibration.json are saved (court_mapper.setup_todo is empty)
    3 Colab processing   the results are back: every stage of main.py is done (the game's status is "finished");
                         until then the detail says where it is (sent, Run all, working 57%, failed), from
                         api_process.steps_of and drive_link.status
    4 Check detections   data/<stem>/detections_checked.json exists (the detector editor writes it in phase 2)
    5 Reviewed           the final stats are locked on Final Review (data/<stem>/final_review.json), the last of the
                         three review tabs: Game Footage (watch and mark the game), AI Review (settle where the
                         marks and the AI disagree), Final Review (lock). A game from before those tabs counts as
                         reviewed by its data/<stem>/review_done.json, or by shots.json saying {"reviewed": true}
    6 Stats              stats.json has players (library.stats_of)

"Early stats": Colab writes stats.json long before steps 4 and 5 are done. While stats.json has players but the
detections are not checked or the shots not reviewed, step 6 stays "todo" and the game gets an "early" link
(stats.html?game=<stem>&early=1) so the box score can be seen at once, with a banner saying it can change. Season
totals (/api/stats/season) leave those games out. ("Provisional" is a different idea: stand-in court clicks.)

A step is "done" only when its own files are there AND every step before it is done (Colab writes stats.json
long before the detections are checked; the strip reads in order). "current" is the first step not done;
the rest are "todo". Nothing here writes a file.

    game_pipeline(stem)   {"stem", "steps": [{key, number, label, state, detail, url, button}], "current" (1..6, 7 = all done),
                           "status_label", "status_kind", "video": downloader.status, "next": {words, url, button}, ...row}
    all_games()           every game that is not a test clip, newest first, each as game_pipeline gives it, plus the
                          scheduled games that have no video yet (waiting for their download)
    home()                what the Home page shows: the games, the current game, the summary cards, the next-up card
"""
import datetime

import api_process
import config
import dash_common
import downloader
import drive_link
import library
import main
import training_film

STEPS = [("downloads", "Downloads"), ("court", "Mark the court"), ("colab", "Colab processing"),
         ("detections", "Check detections"), ("reviewed", "Reviewed"), ("stats", "Stats")]
DETECTIONS_FLAG = "detections_checked.json"
REVIEW_FLAG = "review_done.json"

# What each step says while it is still to do (the strip's small line), and what the button on it says.
TODO_WORDS = {"downloads": "The game video comes to the laptop by itself.",
              "court": "Click 10 to 14 court landmarks so this game can be sent to Colab.",
              "colab": "Colab finds the ball, the players, the referees and the hoop.",
              "detections": "Confirm or fix the boxes on about 40 frames. Fixes train the next model.",
              "reviewed": "Watch the game on Game Footage and mark the shots and plays.",
              "stats": "Final box score and play-by-play."}
BUTTONS = {"downloads": "Open Games", "court": "Mark the court", "colab": "Send to Colab", "detections": "Check detections",
           "reviewed": "Mark the footage", "stats": "Open stats"}
SENT_STATES = ("copying", "waiting", "running", "done", "needs_court", "failed", "unknown")


def fmt_day(text):
    """"2026-11-17" -> "Nov 17"."""
    try:
        return datetime.date.fromisoformat(str(text or "")[:10]).strftime("%b %d").replace(" 0", " ")
    except ValueError:
        return ""


def is_future(text):
    """True for a game dated after today: a fixture on the schedule that has not been played yet."""
    try:
        return datetime.date.fromisoformat(str(text or "")[:10]) > datetime.date.today()
    except ValueError:
        return False


def step_url(key, stem):
    return {"downloads": "games.html", "court": f"game.html?game={stem}#court", "colab": f"game.html?game={stem}",
            "detections": f"game.html?game={stem}#detections", "reviewed": review_step(stem)["url"], "stats": f"stats.html?game={stem}"}[key]


def review_step(stem):
    """Where step 5 is, of its three tabs in order: {"url", "button", "detail"}.

    Game Footage until the game has a mark; then AI Review while it has differences to settle (or was never
    opened); then Final Review, where the final stats are locked (which is what makes step 5 done)."""
    folder = config.DATA_DIR / stem
    marks = dash_common.read_json(folder / "footage_marks.json", {})
    shots = dash_common.read_json(folder / "shots.json", {})
    marked = bool(isinstance(marks, dict) and marks.get("marks")) or bool(isinstance(shots, dict) and shots.get("shots"))
    if not marked:
        return {"url": f"footage.html?game={stem}", "button": BUTTONS["reviewed"], "detail": TODO_WORDS["reviewed"]}
    checked = dash_common.read_json(folder / "ai_review.json", {})
    left = checked.get("open") if isinstance(checked, dict) else None
    if left is None or left > 0:
        words = (f"{left} difference{'s' if left != 1 else ''} between your marks and the AI to settle, on AI Review." if left
                 else "Your marks are in. Next: settle where they and the AI disagree, on AI Review.")
        return {"url": f"review.html?game={stem}", "button": "AI review", "detail": words}
    return {"url": f"final.html?game={stem}", "button": "Final review", "detail": "Every difference is settled. Lock the final stats on Final Review."}


def flags(stem):
    folder = config.DATA_DIR / stem
    shots = dash_common.read_json(folder / "shots.json", {})
    final = dash_common.read_json(folder / "final_review.json", {})
    reviewed = ((folder / REVIEW_FLAG).is_file() or bool(isinstance(shots, dict) and shots.get("reviewed"))
                or bool(isinstance(final, dict) and final.get("locked")))
    return {"detections": (folder / DETECTIONS_FLAG).is_file(), "reviewed": reviewed,
            "stats": library.has_stats(stem)}


def early_of(stem):
    """The game's early stats: {"url", "missing": ["boxes not checked yet", "shots not reviewed yet"], "words"} when
    stats.json has players but step 4 or step 5 is not done; None otherwise (no stats yet, or both done)."""
    if not stem:
        return None
    found = flags(stem)
    if not found["stats"]:
        return None
    missing = []
    if not found["detections"]:
        missing.append("boxes not checked yet")
    if not found["reviewed"]:
        missing.append("shots not reviewed yet")
    if not missing:
        return None
    return {"url": f"stats.html?game={stem}&early=1", "missing": missing,
            "words": "Early stats: " + " and ".join(missing) + ". Numbers can change."}


def own_done(row, video, drive):
    """{step key: this step's own files are there}, before the in-order rule."""
    stem = row.get("stem")
    marker = row.get("archived") if isinstance(row.get("archived"), dict) else None
    finished = row.get("status") == "finished" or bool(marker and marker.get("finished"))
    if not stem:
        return {key: False for key, _ in STEPS}
    found = flags(stem)
    return {"downloads": video["state"] == "done" or marker is not None, "court": bool(row.get("court_marked")) or finished,
            "colab": finished, "detections": found["detections"], "reviewed": found["reviewed"], "stats": found["stats"]}


def colab_detail(row, drive):
    """Where step 3 is while it is not done: the one line the checklist uses, and whether the game has been sent."""
    state = drive.get("state") or ""
    sent = state in SENT_STATES
    if not row.get("stem"):
        return "", False
    try:
        steps = api_process.steps_of(row, drive)
        words = api_process.where_words(row, steps, drive)
    except (KeyError, TypeError, OSError):
        words, steps = "", []
    # "Step 3 of 5 · ready to send to Colab" -> "ready to send to Colab"
    detail = words.split("·", 1)[1].strip() if "·" in words else words
    if state == "failed":
        detail = drive.get("message") or "Colab stopped with an error."
    elif drive.get("stale"):
        detail = drive.get("message") or detail
    return detail[:1].upper() + detail[1:], sent


def steps_of(row, video, drive):
    """The six steps of one game in order (see the module docstring)."""
    stem = row.get("stem") or ""
    done = own_done(row, video, drive)
    steps, blocked = [], False
    for number, (key, label) in enumerate(STEPS, 1):
        if done[key] and not blocked:
            state = "done"
        elif not blocked:
            state, blocked = "current", True
        else:
            state = "todo"
        detail, button = TODO_WORDS[key], BUTTONS[key]
        if key == "downloads":
            if state == "done":
                detail = video["message"]
            else:
                detail = video["message"]
                button = "Try again" if video["state"] == "failed" else ("Add the video" if video["state"] in ("waiting", "missing") and not video.get("script_set") else "Open Games")
                if video.get("film"):
                    # A training video in Model Training Games on Drive: step 1 is the copy to this computer.
                    button = "Copying..." if video["state"] == "downloading" else "Copy to this computer"
        elif key == "court" and state == "done":
            detail = api_process.court_words(stem) or "Court marked"
        elif key == "colab":
            words, sent = colab_detail(row, drive)
            if state == "done":
                back = drive.get("imported") or drive.get("finished")
                detail = "Results back" + (f" {api_process.fmt_day(back)}" if back else "")
            elif words:
                detail = words
            if sent and state != "done":
                button = "Open the game"
        elif key == "detections" and state == "done":
            checked = dash_common.read_json(config.DATA_DIR / stem / DETECTIONS_FLAG, {})
            map50 = checked.get("map50") if isinstance(checked, dict) else None
            detail = "Boxes confirmed" + (f" · mAP50 {map50:.2f}" if isinstance(map50, (int, float)) else "")
        elif key == "reviewed" and state == "done":
            detail = "Reviewed · final stats locked" if (dash_common.read_json(config.DATA_DIR / stem / "final_review.json", {}) or {}).get("locked") else "Shots reviewed"
        elif key == "reviewed" and stem:
            where = review_step(stem)
            detail, button = where["detail"], where["button"]
        elif key == "stats" and state == "done":
            detail = "Box score ready"
        url = step_url(key, stem) if stem else "settings.html#add-game"
        if key == "downloads" and state != "done" and video["state"] in ("waiting", "missing", "failed") and not video.get("script_set"):
            url = "settings.html#add-game"
        if key == "downloads" and video.get("film"):
            url = f"game.html?game={video.get('film_stem') or stem}"
        steps.append({"key": key, "number": number, "label": label, "state": state, "detail": detail, "url": url, "button": button})
    return steps


def status_of(steps, video, drive):
    """The schedule's status label and its colour kind ("grey" | "red" | "blue" | "amber" | "green")."""
    current = next((step for step in steps if step["state"] == "current"), None)
    if current is None:
        return "Stats ready", "green", 7
    key = current["key"]
    if key == "downloads":
        if video.get("film") and video["state"] == "downloading":
            return "Copying from Drive", "amber", 1
        if video.get("film") and video["state"] == "drive":
            return "On Google Drive", "grey", 1
        if video["state"] == "downloading":
            return "Downloading", "amber", 1
        if video["state"] == "failed":
            return "Download failed", "red", 1
        if video.get("scheduled"):
            return "Scheduled", "grey", 1
        return "Waiting on video", "grey", 1
    if key == "court":
        return "Needs court", "red", 2
    if key == "colab":
        state = drive.get("state") or ""
        if state == "failed" or drive.get("stale"):
            return "Colab stopped", "red", 3
        if state in SENT_STATES:
            return "On Colab", "blue", 3
        return "Send to Colab", "red", 3
    if key == "detections":
        return "Needs detection check", "red", 4
    if key == "reviewed":
        return "Shots to review", "amber", 5
    return "Stats pending", "grey", 6


# The Progress column of the schedule: the stage in plain words, one per status (never a colour alone).
PROGRESS_WORDS = {"Scheduled": "Scheduled", "Waiting on video": "Waiting on video", "Downloading": "Downloading",
                  "Download failed": "Download failed", "Needs court": "Needs court", "Send to Colab": "Ready for Colab",
                  "On Colab": "In Colab", "Colab stopped": "Colab stopped", "Needs detection check": "Check detections",
                  "Shots to review": "Needs review", "Stats pending": "Stats pending", "Stats ready": "Stats ready",
                  "On Google Drive": "On Google Drive", "Copying from Drive": "Copying from Drive"}


def model_of(stem):
    """Which detector version processed a game, for the schedule's Model column: {"label", "known"}.

    "V6" when the run wrote it down (tracks.json "model_version", from detect_track.py); "Unknown" for a game
    processed before versions were recorded; "" for a game not processed yet. Read from the head of the file."""
    if not stem:
        return {"label": "", "known": False}
    path = config.DATA_DIR / stem / "tracks.json"
    if not path.is_file():
        return {"label": "", "known": False}
    found = main.head_answer(path, r'"model_version"\s*:\s*"(V\d+)"')
    return {"label": found.group(1), "known": True} if found else {"label": "Unknown", "known": False}


def one(row, drive=None):
    """One game's pipeline from an api_process ROW (or a pending fixture row with "stem": None)."""
    stem = row.get("stem") or row.get("pending_stem") or ""
    drive = drive if drive is not None else (row.get("drive_full") or row.get("drive") or {})
    video = downloader.status(stem) if stem else downloader.view("", None, None, 0)
    marker = row.get("archived") if isinstance(row.get("archived"), dict) else None
    if marker:
        # The video is on Google Drive with the rest of the game's heavy files: it is in, just not here.
        video = dict(video, state="done", words="On Google Drive", message="The video is on Google Drive with this game's results.")
    pending_film = row.get("film") if not row.get("stem") else None
    if pending_film:
        # A training video that is in Model Training Games on Drive and not on this computer yet.
        video = dict(training_film.video_view(stem, video), film_stem=stem)
    if not row.get("stem") and not pending_film and video["state"] == "missing" and is_future(row.get("date")):
        # A fixture for a game not played yet: nothing to download until then.
        video = dict(video, scheduled=True, words="Scheduled", message="Not played yet: the video comes after the game")
    steps = steps_of(row, video, drive)
    label, kind, current = status_of(steps, video, drive)
    step = steps[current - 1] if current <= 6 else steps[-1]
    result = row.get("result")
    score = f"{row.get('score_us')}–{row.get('score_them')}" if row.get("score_us") is not None and row.get("score_them") is not None else ""
    title = (row.get("title") or api_process.game_title(row)) if row.get("stem") else f"vs {row.get('opponent') or '?'}"
    # A training video (training_film.py): its own name in place of the teams; the pages drop the score head for it.
    film = ({"name": pending_film["name"], "level": pending_film["level"], "date": pending_film["date"]} if pending_film
            else training_film.light(row.get("stem"), row.get("video")))
    if film:
        title = film["name"]
    return {"stem": row.get("stem"), "pending_stem": stem if not row.get("stem") else None, "title": title,
            "opponent": row.get("opponent") or "", "opponent_id": row.get("opponent_id"), "date": row.get("date") or "",
            "date_words": fmt_day(row.get("date")), "date_is_guess": bool(row.get("date_is_guess")), "home": row.get("home"),
            "time": row.get("time") or "", "fixture_id": row.get("fixture_id"),
            "score_us": row.get("score_us"), "score_them": row.get("score_them"),
            "progress_words": PROGRESS_WORDS.get(label, label), "model": model_of(row.get("stem")),
            "unattached": unattached_of(row),
            "result": result, "score": score, "result_words": f"{result} {score}".strip() if result else "",
            "season_id": row.get("season_id"), "season_name": row.get("season_name") or "", "squad": row.get("squad") or "",
            "archived": marker, "film": film,
            "steps": steps, "current": current, "done": current == 7, "early": early_of(row.get("stem")) if current != 7 else None, "status_label": label, "status_kind": kind,
            "video": video, "next": {"label": step["label"], "button": step["button"], "url": step["url"], "detail": step["detail"]},
            "length_words": row.get("length_words") or "", "size_words": video.get("size_words") or row.get("size_words") or "",
            "court_marked": bool(row.get("court_marked")), "drive": {key: drive.get(key) for key in api_process.DRIVE_KEYS}}


def unattached_of(row):
    """For a video nobody has added as a game yet (api_process.is_new_video): {"file", "opponent_guess", "date_guess"},
    so its schedule row can say so and carry "Add this game". None for every other row."""
    if not row.get("stem") or not api_process.is_new_video(row):
        return None
    guess = library.guess_from_name(row["stem"])
    return {"file": str(row.get("video") or "").replace("clips/", "", 1), "opponent_guess": guess["opponent"], "date_guess": guess["date"]}


def game_pipeline(stem):
    """One game by its stem (a video in the clips folder, or a pending download's expected name). None when neither."""
    groups, rows = api_process.game_rows(keep_drive=True)
    row = next((r for r in rows if r["stem"] == stem), None)
    if row is not None:
        return one(row)
    for pending in pending_rows(groups):
        if pending["pending_stem"] == stem:
            return one(pending)
    film = training_film.pending_row(stem)
    return one(film) if film else None


def pending_rows(groups):
    """The scheduled games that have no video yet, as rows: each waits for its download (downloader.expected_stem)."""
    found = []
    for group in groups["seasons"]:
        try:
            schedule = library.schedule_rows(group["id"])
        except library.Problem:
            continue
        for row in schedule:
            if row.get("stem") or not row.get("date"):
                continue
            found.append(dict(row, pending_stem=downloader.expected_stem(row.get("opponent") or "Game", row["date"]),
                              season_name=group["name"], court_marked=False, drive={}, title=f"vs {row.get('opponent') or '?'}"))
    return found


def all_games():
    """Every game that is not a test clip, newest first, plus the scheduled games waiting for a video."""
    groups, rows = api_process.game_rows(keep_drive=True)
    games = [one(row) for row in rows if not row.get("test_clip")]
    games += [one(row) for row in pending_rows(groups)]
    # Newest first; the fixtures not played yet ("Scheduled") after every game that has or awaits a video.
    games.sort(key=lambda game: (game["date"] or "", game["stem"] or game["pending_stem"] or ""), reverse=True)
    games.sort(key=lambda game: bool(game["video"].get("scheduled")))
    return groups, rows, games


def by_date(games):
    """One flat list in date order, earliest first: the game's time breaks a tie on the same day, a game with no
    date goes to the end. This is the order the Home schedule shows."""
    return sorted(games, key=lambda game: (not game["date"], game["date"] or "", game.get("time") or "99:99",
                                           game["stem"] or game["pending_stem"] or ""))


def current_game(games):
    """The game the Home strip is about: the newest game with a video that needs the coach (its step is past the
    download); else the newest game whose download failed or waits with no command set; else the newest game with a
    video not done; else the newest game not done; else the newest game."""
    todo = [game for game in games if not game["done"]]
    with_video = [game for game in todo if game["stem"]]
    needs_me = [game for game in with_video if game["current"] != 1]
    stuck = [game for game in todo if game["video"]["state"] == "failed"
             or (game["video"]["state"] == "waiting" and not game["video"].get("script_set"))]
    for pool in (needs_me, stuck, with_video, todo, games):
        if pool:
            return pool[0]
    return None


def next_up(game):
    """The one card with one action: what to do next and where."""
    if game is None:
        return {"title": "Add the first game", "words": "Add a game in Settings; its video is fetched by itself.", "button": "Add a game",
                "url": "settings.html#add-game", "stem": None}
    step = game["steps"][game["current"] - 1] if game["current"] <= 6 else None
    who = game["opponent"] or game["title"]
    when = " · ".join(part for part in [game["date_words"], "Home" if game["home"] is True else "Away" if game["home"] is False else ""] if part)
    if step is None:
        return {"title": f"{who}: stats are ready", "words": when, "button": "Open stats", "url": game["next"]["url"], "stem": game["stem"]}
    titles = {"downloads": f"Waiting for the video of {who}", "court": f"Mark the court for {who}", "colab": f"Get {who} through Colab",
              "detections": f"Check the detections for {who}", "reviewed": f"Mark and review {who}", "stats": f"Build the stats for {who}"}
    title = titles[step["key"]]
    if step["key"] == "downloads" and game["video"]["state"] == "downloading":
        title = f"Downloading the video of {who} · {int(game['video']['percent'] or 0)}%"
    elif step["key"] == "downloads" and game["video"]["state"] == "failed":
        title = f"The download of {who} failed"
    return {"title": title, "words": " · ".join(part for part in [when, step["detail"]] if part), "button": step["button"],
            "url": step["url"], "stem": game["stem"] or game["pending_stem"], "step": step["key"]}


def season_choices():
    """Every season for the season pickers, newest first: [{"id", "name", "start", "current"}]."""
    seasons = library.load_seasons()["seasons"]
    listed = [{"id": key, "name": row["name"], "start": row["start"], "current": bool(row["current"])} for key, row in seasons.items()]
    listed.sort(key=lambda row: row["start"], reverse=True)
    return listed


def pick_season(season):
    """The season a page asked for: a season id, UNASSIGNED, or "all"/None (every game, the answer before seasons were
    split). An id that is no longer a season becomes the current season."""
    if season in (None, "", "all"):
        return "all"
    if season == library.UNASSIGNED:
        return season
    return season if season in library.load_seasons()["seasons"] else library.current_season_id()


def in_season(games, season):
    """The games (and fixtures) of one season; every game for "all". Never blends two seasons."""
    if season == "all":
        return list(games)
    return [game for game in games if (game.get("season_id") or library.UNASSIGNED) == season]


def summary(games, season_id=None):
    """The three cards at the top of Home: the season record, the last result, how many games are in the pipeline.
    season_id: the season the cards are about (default the current one); games should be that season's games."""
    current_id = season_id or library.current_season_id()
    try:
        schedule = library.schedule_rows(current_id)
    except library.Problem:
        schedule = []
    record = library.record_of(schedule)
    margins = [row["points_us"] - row["points_them"] for row in schedule if row.get("points_us") is not None and row.get("points_them") is not None]
    margin = round(sum(margins) / len(margins), 1) if margins else None
    season = library.load_seasons()["seasons"].get(current_id) or ({"name": "No season"} if current_id == library.UNASSIGNED else {})
    scored = [row for row in schedule if row.get("points_us") is not None and row.get("points_them") is not None]
    points = {"for": sum(row["points_us"] for row in scored), "against": sum(row["points_them"] for row in scored), "games": len(scored)}
    played = [game for game in games if game["result"]]
    last = played[0] if played else None
    in_pipeline = [game for game in games if not game["done"]]
    counts = {}
    for game in in_pipeline:
        counts[game["status_label"]] = counts.get(game["status_label"], 0) + 1
    breakdown = " · ".join(f"{count} {label[0].lower() + label[1:]}" for label, count in counts.items())
    return {"season": {"id": current_id, "name": season.get("name", ""), "record": record["text"], "games": len(schedule),
                       "margin": margin, "margin_words": (f"{'+' if margin > 0 else ''}{margin} avg margin" if margin is not None else ""),
                       "points": points},
            "last": {"words": last["result_words"], "opponent": last["opponent"], "date_words": last["date_words"], "stem": last["stem"],
                     "url": f"game.html?game={last['stem']}" if last["stem"] else "season.html"} if last else None,
            "pipeline": {"count": len(in_pipeline), "words": breakdown, "counts": counts}}


def home(season=None):
    """Everything the Home page shows in one answer.

    season: show one season's games (a season id or "unassigned"); None or "all" lists every game (the old answer).
    "games" and "summary" are that season's; the strip and Next up stay on the one game that needs the coach most,
    whatever its season, so a job waiting in another season is never hidden.
    It never links new clips itself (downloader.link_new_videos runs in the minute sweep and on Refresh in Settings):
    "clips_checked" says when the clips folder was last looked at, so Home answers at once when the drive sleeps."""
    groups, rows, games = all_games()
    game = current_game(games)
    chosen = pick_season(season)
    shown = in_season(games, chosen)
    hidden_new = [g for g in games if g["unattached"] and g not in shown]
    return {"games": by_date(shown), "season": chosen, "seasons": season_choices(), "games_total": len(games),
            "new_hidden": len(hidden_new),
            "duplicates": library.duplicate_games(),
            "current": game["stem"] or game["pending_stem"] if game else None, "current_game": game,
            "next_up": next_up(game), "summary": summary(shown, None if chosen == "all" else chosen),
            "downloading": any(g["video"]["active"] for g in games),
            "waiting": any(g["video"]["state"] in ("waiting", "queued") for g in games),
            "new_videos": api_process.new_videos(rows), "clips_folder": groups["clips_folder"], "clips_warnings": groups["clips_warnings"],
            "colab": colab_line(games), "colab_url": drive_link.PROCESS_NOTEBOOK_URL,
            "clips_checked": downloader.checked()}


def colab_line(games):
    """The footer line: what Colab is doing now, or the last game it finished."""
    for game in games:
        state = (game["drive"] or {}).get("state")
        if state == "running":
            return {"words": f"Colab is working on {game['opponent'] or game['title']}: {game['steps'][2]['detail']}", "kind": "blue",
                    "url": f"game.html?game={game['stem']}", "button": "Open the game"}
        if state == "failed" or (game["drive"] or {}).get("stale"):
            return {"words": f"Colab stopped on {game['opponent'] or game['title']}: {game['steps'][2]['detail']}", "kind": "red",
                    "url": f"game.html?game={game['stem']}", "button": "Open the game"}
    for game in games:
        if game["steps"][2]["state"] == "done" and not game["done"]:
            return {"words": f"Colab finished {game['opponent'] or game['title']} · {game['next']['label']} is next", "kind": "green",
                    "url": game["next"]["url"], "button": game["next"]["button"]}
    return {"words": "Colab is idle. A game goes to Colab once its court is marked.", "kind": "grey", "url": None, "button": None}


def side(season=None):
    """The sidebar's season line: the chosen season (default the current one) and its record (cheap: no Drive, no pipeline)."""
    chosen = pick_season(season)
    current_id = library.current_season_id() if chosen == "all" else chosen
    row = library.load_seasons()["seasons"].get(current_id) or ({"name": "No season"} if current_id == library.UNASSIGNED else {})
    try:
        rows = library.schedule_rows(current_id)
        record = library.record_of(rows)["text"]
    except library.Problem:
        rows, record = [], ""
    return {"season": row.get("name", ""), "season_id": current_id, "record": record, "games": side_games(rows)}


def side_games(rows):
    """The menu's Schedule list: every game of the season in date order, "Nov 10" and "vs Team A" / "@ Team A",
    with the stem its link opens (a game with no video yet gets the stem its download will have)."""
    games = []
    for row in rows:
        if not row.get("date"):
            continue
        opponent = row.get("opponent") or row.get("name") or "Game"
        stem = row.get("stem") or downloader.expected_stem(row.get("opponent") or "Game", row["date"])
        try:
            when = datetime.date.fromisoformat(row["date"])
            words = f"{when.strftime('%b')} {when.day}"
        except ValueError:
            words = row["date"]
        games.append({"stem": stem, "date": row["date"], "date_words": words,
                      "title": ("@ " if row.get("home") is False else "vs ") + opponent})
    games.sort(key=lambda game: game["date"])
    return games
