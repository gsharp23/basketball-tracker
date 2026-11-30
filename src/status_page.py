"""data/_training/status.md: where the models and the games stand, on one page.

    python src/status_page.py        write it now

Rewritten by itself whenever a dataset version is built (training_versions.build_version), a model is scored
(model_score.score) and a game finishes (main.run). It lives in the data folder, which git never sees, because
the games are listed by their video names and those carry the opposing school's name: no school name goes to GitHub.

It holds no player names, no jersey numbers and no pictures: only the detector in use, every dataset version with
its picture count and scores per class, the games with the step each has reached, and the made/miss agreement on
the shots the coach reviewed. Game names are the video file names, as they are in the clips folder.
"""
import datetime

import config

STATUS_PATH = config.DATA_DIR / "_training" / "status.md"     # never in git (see above)


def percent(value):
    return "" if value is None else f"{round(float(value) * 100)}%"


def detector_line():
    try:
        import dash_common
        return dash_common.load_settings().get("detector_model") or "the downloaded model"
    except Exception:
        return "not known"


def version_rows():
    """[(version, pictures, test game, the model scored on it, map50, {class: score})], newest first."""
    import training_versions as tv
    rows = []
    for info in tv.list_versions():
        score = info.get("score") or {}
        counts = info.get("counts") or {}
        rows.append((info["number"], counts.get("pictures"), "yes" if info.get("test_game") else "no",
                     score.get("model") or "", score.get("map50"), score.get("per_class") or {}))
    return rows


def model_rows():
    """[(model, trained, dataset version, {class: score})] for the trained detectors in models/."""
    import training_versions as tv
    rows = []
    for model in tv.model_cards():
        card = model["card"]
        if not card.get("trained"):
            continue
        rows.append((model["name"], card.get("trained"), card.get("dataset_version"), card.get("scores") or {}))
    return rows


def game_rows():
    """[(game, step reached, steps done)] for every video in the clips folder that has been started."""
    import main
    rows = []
    for stem in sorted(path.name for path in config.DATA_DIR.iterdir() if path.is_dir() and not path.name.startswith("_")) \
            if config.DATA_DIR.is_dir() else []:
        if not (config.DATA_DIR / stem / "tracks.json").is_file():
            continue
        try:
            import library
            video = library.video_of(stem) or f"{config.CLIPS_DIR.name}/{stem}.mp4"
        except Exception:
            video = f"{config.CLIPS_DIR.name}/{stem}.mp4"
        done = []
        for stage in main.STAGES:
            try:
                state = main.stage_status(video, stage)
            except (SystemExit, OSError, KeyError, TypeError, ValueError):
                state = "unknown"
            if state == "done":
                done.append(stage)
        if len(done) == len(main.STAGES):
            step = "finished"
        else:
            next_stage = next(stage for stage in main.STAGES if stage not in done)
            step = f"next: {next_stage}"
        rows.append((stem, step, f"{len(done)} of {len(main.STAGES)}"))
    return rows


def agreement_line(stems):
    try:
        import shot_outcome
        return shot_outcome.agreement(stems).get("words") or "no reviewed shots yet"
    except Exception:
        return "not known"


def class_cells(scores, classes):
    return " | ".join(percent(scores.get(name)) for name in classes)


def render():
    versions, models, games = version_rows(), model_rows(), game_rows()
    classes = sorted({name for row in versions for name in row[5]} | {name for row in models for name in row[3]})
    lines = ["# Status", "",
             f"Written {datetime.datetime.now().strftime('%Y-%m-%d %H:%M')} by `src/status_page.py`. "
             "No player names or pictures are kept here.", "",
             f"**Detector in use:** {detector_line()}", "",
             f"**Made or missed from the ball track:** {agreement_line([row[0] for row in games])}", "",
             "## Dataset versions", ""]
    if versions:
        lines += ["| Version | Pictures | Test game kept aside | Scored model | mAP50 | " + " | ".join(classes) + " |",
                  "|---|---|---|---|---|" + "---|" * len(classes)]
        for number, pictures, kept, model, map50, per_class in versions:
            lines.append(f"| v{number} | {pictures if pictures is not None else ''} | {kept} | {model} | "
                         f"{'' if map50 is None else f'{map50:.2f}'} | {class_cells(per_class, classes)} |")
    else:
        lines.append("No dataset version has been built yet.")
    lines += ["", "## Trained detectors", ""]
    if models:
        lines += ["| Model | Trained | From version | " + " | ".join(classes) + " |", "|---|---|---|" + "---|" * len(classes)]
        for name, trained, version, scores in models:
            lines.append(f"| {name} | {trained} | {'' if version is None else f'v{version}'} | {class_cells(scores, classes)} |")
    else:
        lines.append("No detector has been trained yet.")
    lines += ["", "## Games", ""]
    if games:
        lines += ["| Game | Step | Steps done |", "|---|---|---|"]
        lines += [f"| {stem} | {step} | {done} |" for stem, step, done in games]
    else:
        lines.append("No game has been processed yet.")
    return "\n".join(lines) + "\n"


def write(path=None):
    """Rewrite the status page (STATUS_PATH). Never raises: a status page that cannot be written must not stop the real work."""
    import sys
    if path is None and "pytest" in sys.modules:
        return None                      # the tests build versions and run games on made-up data: keep the real page
    path = path or STATUS_PATH
    try:
        text = render()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path
    except Exception as problem:            # noqa: BLE001 - the page is a convenience
        print(f"  (the status page was not rewritten: {problem})")
        return None


if __name__ == "__main__":
    print(f"Wrote {write()}")
