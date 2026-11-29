# Hoops Tracker

Hoops Tracker is a basketball video analysis tool that turns recorded youth basketball games into player statistics, shot charts, and play-by-play reports. It runs from a standard Windows laptop without requiring a dedicated GPU.

Simply place a game video in the input folder, and Hoops Tracker handles the analysis workflow. The application processes the video using a Google Colab notebook, where computer vision models identify players, officials, the basket, and potential shots. Once processing is complete, the results are returned to the application for review.

Coaches can review each suggested shot, correct mistakes, and approve the final statistics. These corrections are saved to help improve future detection using footage from their own gym.

## Features

- **Player Statistics:** Points, rebounds, assists, steals, blocks, turnovers, fouls, and shooting percentages.
- **Shot Charts:** Visual breakdowns of made and missed shots by court location.
- **Play-by-Play:** Game events linked directly to their corresponding moments in the video.
- **Season Tracking:** Team, season, and individual player statistics.
- **Web Export:** Read-only game and season reports that can be shared with parents.

## Current Limitations

- **Human Review Required:** Jersey numbers and shot outcomes are model-generated suggestions that must be confirmed by a coach.
- **Processing Time:** Not a live-analysis tool. A 72-minute game takes approximately 45 minutes to process in Google Colab.
- **Ball Tracking:** Reliable ball tracking is still under development. Shot detection relies on model suggestions and manual verification.

## Technology Stack

Python, Ultralytics YOLO, ByteTrack, OpenCV, EasyOCR, FastAPI, HTML, CSS, and JavaScript.

Environment: Windows with WSL (Ubuntu). Video processing runs through a free Google Colab notebook.

---

## How a game flows through

Every game goes through the same six steps. Home shows where each game is and the one button to press next.

| Step | What happens | Who does it |
|---|---|---|
| 1 Downloads | The video lands in the clips folder (`E:\hoops-videos` or a season folder in it), named `<Opponent-Name>_<YYYY-MM-DD>.mp4`. A file that matches a scheduled game is linked to it by itself. | Nightly download, or you |
| 2 Mark the court | Click 10 to 14 court landmarks on a few frames. Takes about ten minutes. Everything outside these lines is ignored, so bench players and parents never reach the stats. | You |
| 3 Colab processing | The video and court files are copied to Drive; you open the notebook and press Run all. Colab runs detect, court, teams, jerseys, tactical and stats, checks in every 30 seconds, and the results come back by themselves. | Colab |
| 4 Check detections | Confirm or fix the model's boxes on about 40 frames. The fixes train the next model. | You |
| 5 Reviewed | On the Camera screen, accept, fix or reject each suggested shot. | You |
| 6 Stats | Box score, shot chart and play-by-play are final. | Done |

A step is done only when its own files exist and every step before it is done. Nothing is marked by hand; the app reads it from the files.

---

## The screens

- **Home** · the season at a glance, the six steps of the current game, one Next up button, the schedule, new videos waiting to be added, and the Colab status card (stage, last check-in, and a red flag if Colab has gone quiet for 10 minutes or failed).
- **Games** · every game with its status and the one action it needs.
- **Game page** · the six-step checklist, the court set-up card, the Colab check-in log, and links to Camera and Stats.
- **Camera** · the video with detections, a timeline of events, and the review queue with Accept, Fix and Reject. Fix and manual flags deep-link into the Tag shots screen at that moment.
- **Stats** · the box score (every number opens the plays behind it), the shot chart, play-by-play and clip playback. Season, team and player views are one click away.
- **Tag shots** · a full-size frame with a compact tagging grid; it never shares the screen with other panels.
- **Training** · the six steps to improve the detector: take pictures, confirm boxes, build a version, train on Colab, bring the model back and score it, use it.
- **Settings** · the clips folder, the Drive folder, the roster, the download command, and Add a game.

Seasons are kept apart: a season picker in the sidebar is remembered, and Home, Games and Stats show one season at a time. Test clips and scrimmages never count toward the record.

---

## Quick start

**Start the dashboard.** Double-click the Hoops Tracker shortcut on the Windows desktop, or in an Ubuntu terminal:

```bash
cd ~/aicloudops/basketball-tracker
source ~/venvs/hoops-tracker/bin/activate
python src/dashboard.py
```

Open `http://127.0.0.1:7860`. The dashboard answers only this computer's browser; nothing is uploaded from it. `python src/dashboard.py --make-shortcut` writes the desktop shortcut again after the project has moved.

**Set up Colab once.** Install Google Drive for desktop, make a folder `Hoops Tracker` in Drive, and type its path on the Settings screen (for example `G:\My Drive\Hoops Tracker`). Download `colab/process_games.ipynb` and keep it in Colab. The dashboard makes `inbox`, `outbox` and `models` inside the Drive folder as it needs them.

**Process a game.** Put the video in the clips folder, open Home, follow the Next up button. The only things Colab needs from you are the court clicks and pressing Run all in the notebook (choose the T4 GPU under Runtime > Change runtime type first). The app cannot press Run all for you.

**From the terminal instead.** The same pipeline runs with `python src/main.py --video clips/<game>.mp4`. Finished stages are skipped on a rerun, so a stopped run carries on where it was. `--force` redoes everything; `--from teams` redoes one stage and the ones after it. On this laptop a full game takes a day or more; that is what Colab is for.

---

## Training the detector

The detector starts from an official small model (`yolo11n`) that knows "person" and "sports ball". The Training screen teaches it Ball, Referee, Player and Hoop in your own gyms:

1. **Take pictures** from the games you choose (about 150 per batch); label assist draws the model's first boxes.
2. **Confirm the boxes**, one picture at a time. Space confirms, drag fixes, hard pictures come first.
3. **Build a version**: a numbered zip with a train / check / test split and optional variations (darker, blur, zoom, tilt, mirror, colour shift). Building is locked until enough pictures are confirmed, so a version never trains on guesses. Keeping one whole game aside for testing gives an honest score.
4. **Train on Colab**: `colab/train_detector.ipynb`, about an hour on a T4. Pictures are trained and run at 1280 wide so the ball stays about 20 pixels across instead of 10; the model's card records the size and the pipeline reads it back.
5. **Bring the model back and score it**: mAP50 overall and per class, stored with the version. The Dashboard chart reads these scores.
6. **Use it**: one click makes it the detector for every game.

Every Reject and Fix on the Camera screen is saved as a correction for the next batch. Jersey numbers are read by OCR, voted per tracked player, and snapped to the roster: a read that is not a roster number is matched to the nearest one or set aside as unmatched, so a misread never becomes a phantom player.

Players are found well (mAP50 about 0.8); the ball is the weak class. The plan to fix it is in `docs/ball_detection_plan.md`.

### What is being added

Work in progress, in this order. Each new call lands in the Camera review queue as a suggestion the coach accepts, fixes or rejects; nothing changes the stats on its own.

- **Detector**: a bigger base model (`yolo11m`) as a Colab option; a locked test set of 60 pictures that never trains, so every version is scored on the same pictures and the Dashboard chart is a fair comparison.
- **Ball**: `ball_track.py` (gap filling, smoothing, shot proposals) wired in as its own stage; tiled detection (SAHI) on Colab for the small ball; an experiment with Meta's SAM 3 prompted with "basketball" to track the ball through the video.
- **Jerseys**: a digit classifier trained on the team's own confirmed jersey crops, replacing OCR for our players, with a public jersey-number dataset folded in.
- **Labelling**: first boxes drawn by a large zero-shot model (Grounding DINO through autodistill) on Colab, so confirming a batch is correcting instead of drawing.
- **Shots and passes**: made or missed from the ball's path through the rim (plus a small ball-in-net classifier for the hidden cases); possession, passes, assists, steals and turnovers from the ball track and the team assignment, added to the box score and play-by-play as suggestions.
- **Court**: a court keypoint model that suggests the landmarks, so marking the court becomes checking it.
- **Status**: `docs/status.md`, rewritten by the app whenever a version is built or scored, with the detector in use and every version's scores.

---

## Limitations

- **Minutes are "seen", not played.** The camera follows the play, so off-screen players are not counted. Time on camera and distance are lower bounds.
- **The ball is unreliable.** No automatic possession or passes yet; shots are confirmed by hand.
- **Jersey numbers are read, not known.** Only a player who is large enough and facing the camera gets a read. Expect some wrong numbers; the roster snap and the review screen catch most.
- **Positions depend on the court clicks.** A landmark a few feet off moves every dot. The green overlay on the court check picture is the real test. Players whose feet are below the picture get no position.
- **A fixed or slowly panning camera.** Fast zooms and pans break the court mapping for those stretches; the run log lists them.

---

## Running the tests

```bash
python -m pytest -q tests
```

`tests/test_click_page_close.py` needs a headless browser and the dashboard's own environment; skip it elsewhere with `--ignore=tests/test_click_page_close.py`.

---

## Privacy

The players are children. The footage, the pictures and the names stay with the coach:

- The dashboard serves `127.0.0.1` only. Its outside contacts are two fonts, the map tiles for the Teams map, and Google Drive for desktop carrying files to Colab.
- `clips/`, `models/`, `data/`, `outputs/` and `crops/` are links to a folder outside the project. Git hooks in `.githooks/` refuse any commit that contains pictures, video, results or names.
- `roster.json` and the seasons' rosters live under `data/` on this computer and are never committed. The web export has a "first names and numbers only" option.
- Colab sees the video and the court files for the time it takes to process a game; "Delete each video from Drive once its results are back" is on the Settings screen.

---

## What is in the repo

```
src/            the pipeline (main.py) and the dashboard (dashboard.py, dash_*.py, api_*.py, library.py, pipeline.py)
web/            the dashboard's screens: plain HTML, CSS and JavaScript
colab/          process_games.ipynb (run by src/colab_worker.py) and train_detector.ipynb
docs/           workflow.md, drive_mount.md, drive_seasons.md, ball_detection_plan.md, history.md
tests/          pytest suite
experiments/    one-off scripts behind the model and ball experiments
roster.example.json   blank template: jersey number to player name
requirements.txt
.githooks/      the guards that keep pictures, video, results and names out of git
```

`docs/history.md` is the previous README: the full build log from the first CPU-only clip through every phase, with the measurements behind the limitations above.

---

## Install from scratch

```bash
python3 -m venv ~/venvs/hoops-tracker
source ~/venvs/hoops-tracker/bin/activate
pip install --no-cache-dir torch torchvision --index-url https://download.pytorch.org/whl/cpu
pip install --no-cache-dir -r requirements.txt

cd ~/aicloudops/basketball-tracker
for name in clips models data outputs crops; do
    mkdir -p ~/hoops-data/$name
    ln -sfn ~/hoops-data/$name $name
done
cp .githooks/pre-commit .githooks/pre-push .git/hooks/
```

The five links can point at any folder outside the project. Without them the programs stop with a message; they never create data folders inside the project. EasyOCR downloads its two model files (about 100 MB) into `models/easyocr` the first time jersey reading runs.

Every new terminal: `cd ~/aicloudops/basketball-tracker && source ~/venvs/hoops-tracker/bin/activate`.
