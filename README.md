# basketball-tracker

Hoops Tracker turns a game video into a box score, a shot chart and a play-by-play for a youth basketball team, from a laptop with no GPU.

Drop the game video in a folder and the app takes it from there. It finds the video, has you click the court lines once, sends the game to a free Google Colab notebook that detects the players, referees, hoop and ball, and brings the results back. You then confirm the model's calls on a review screen (accept, fix or reject each suggested shot) and the stats are final. Every correction is kept and used to train a better detector on your own gym footage.

**What you get per game**

- Box score per player: points, rebounds, assists, steals, blocks, turnovers, fouls, FG / 3P / FT
- Shot chart with made and missed shots and the scoring zones
- Play-by-play, with a link from every stat and every shot to that moment in the video
- Season, team and player views, and a read-only export you can put on the web for parents

**What it is not**

- Not automatic end to end. Jersey numbers and made or miss are model suggestions that a coach confirms.
- Not live. A 72-minute game takes roughly 45 minutes on Colab after you press Run all.
- Not tracking the ball reliably yet. Shots are proposed by the model and confirmed by hand.

Python, Ultralytics YOLO, ByteTrack, OpenCV, EasyOCR, FastAPI, plain HTML/CSS/JS. Runs on Windows with WSL (Ubuntu); the heavy work runs on Colab.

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

Open `http://127.0.0.1:7860` (the Windows-native copy: 7870, see "Running on Windows itself" below). The dashboard answers only this computer's browser; nothing is uploaded from it. `python src/dashboard.py --make-shortcut` writes the desktop shortcut again after the project has moved.

**Set up Colab once.** Install Google Drive for desktop, make a folder `Hoops Tracker` in Drive, and type its path on the Settings screen (for example `G:\My Drive\Hoops Tracker`). Download `colab/process_games.ipynb` and keep it in Colab. The dashboard makes `inbox`, `outbox` and `models` inside the Drive folder as it needs them.

**Process a game.** Put the video in the clips folder, open Home, follow the Next up button. The only things Colab needs from you are the court clicks and pressing Run all in the notebook (choose a GPU under Runtime > Change runtime type first; try G4, then A100, then L4, then T4: the notebook says which card it got and stops when there is none). The app cannot press Run all for you.

**From the terminal instead.** The same pipeline runs with `python src/main.py --video clips/<game>.mp4`. Finished stages are skipped on a rerun, so a stopped run carries on where it was. `--force` redoes everything; `--from teams` redoes one stage and the ones after it. On this laptop a full game takes a day or more; that is what Colab is for.

---

## Running on Windows itself (no WSL)

The same code runs natively on Windows from `C:\HoopsTracker` with its own Python in `C:\HoopsTracker\.venv`:

```bat
cd C:\HoopsTracker
.venv\Scripts\python.exe src\dashboard.py
```

Open `http://127.0.0.1:7870` (the Windows copy answers at 7870, the Ubuntu one at 7860, so both can run on one
laptop). `python src\dashboard.py --make-shortcut` writes `Start Hoops Tracker.bat` into the project folder; double-click
it to start the dashboard with the browser opening by itself (make a desktop shortcut to it if you like).

Where the data lives is in `folders.json` next to this file (never in git): `data_root` is one plain folder holding
`clips`, `models`, `data`, `outputs` and `crops` (default `C:\HoopsTracker\data-root`, made at the first start), and
`videos` may name another folder for the game videos (for example `E:\hoops-videos`). The Settings screen's Storage
card shows and saves both; a change is used at the next start. No links are made on Windows, and the Google Drive
folder is used as Google Drive for desktop shows it (`G:\My Drive\Hoops Tracker`): nothing is mounted.

The locks the programs hold (one model at a time, one run per video) are files in the computer's temp folder
(`src/locks.py`), the same on both systems.

```bat
.venv\Scripts\python.exe -m pytest -q tests
```

---

## Archive to Drive

A finished game's video and heavy results can leave the laptop for the Hoops Tracker folder on Google Drive, so the
laptop keeps only the current season. On the game's page (its Pipeline tab) a finished game shows **Archive to
Drive**; the Game Library then lists it under the **On Drive** chip, the table's *Where* column says *Drive*, and the
game's page shows **Bring back**, which copies everything back (the copy on Drive stays as a backup).

What moves: the game video, `outputs/<game>` (the tracked and tactical videos, the check pictures), `crops/<game>` and
the picture folders inside `data/<game>`. What stays: every small result file (`stats.json`, `shots.json`,
`game_info.json`...), so the box score, the play-by-play and the season totals still count the game. A small
`data/<game>/archived.json` marks where the files went. Nothing is removed from the laptop until every file is on
Drive with the right size; a copy that stops part-way leaves the laptop as it was and can be pressed again.

In the Drive folder (the one set under Settings > Google Drive):

    Hoops Tracker/games/<season>/<game>/{data,outputs,crops}     the heavy results, by season
    Hoops Tracker/videos/<season>/<game>.mp4                       the game videos

Colab never reads these two folders. The routes are `GET/POST /api/archive/<game>` and `POST /api/archive/<game>/back`
(src/api_archive.py); the logic is in src/archive.py.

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

### Model upgrades (November 2026)

Each new call lands in the Camera review queue as a suggestion the coach accepts, fixes or rejects; nothing changes the stats on its own.

| Item | What it does | Where | Colab notebook (T4) |
|---|---|---|---|
| 1 to 4 | Detector settings, ball labels, ball stage, jersey digits model | `src/ball_stage.py`, `src/jersey_crops.py` | `train_detector.ipynb`, `train_jerseys.ipynb` (5 to 15 min) |
| 5 | A locked test set (60 pictures, 20 with the ball), so every version is scored on the same pictures; "Re-pick test set" on Dataset | `src/training_versions.py`, `src/model_score.py` | |
| 6 | Tiled ball search on Colab (640 tiles, 20% overlap, sent to the graphics card in batches by the detector itself); `tiled_ball.json` says how many more frames have the ball | `src/tiled_ball.py` | `process_games.ipynb` |
| 7 | Label assist on Colab with Grounding DINO: first boxes from words, marked GD on Annotate | `src/label_assist_colab.py` | `auto_label.ipynb` (10 to 30 min) |
| 8 | SAM 3 ball experiment on a 5-minute slice, with a decision rule | `docs/sam3_ball.md` | `sam3_ball_experiment.ipynb` (15 to 40 min) |
| 9 | Made or missed from the ball track (the rim rule), and a net classifier for the unsure ones | `src/shot_outcome.py` | `train_net_classifier.ipynb` (5 to 10 min) |
| 10 | Who has the ball: passes, turnovers, steals and assists, as AST, TO and STL "from tracking" until confirmed on Camera | `src/ball_possession.py` | |
| 11 | "Import public jersey crops" and "Suggest the landmarks" on Mark the court | `src/jersey_crops.py`, `src/court_suggest.py` | `train_court_keypoints.ipynb` (10 to 20 min) |

Every model output is a suggestion. Shots, turnovers, steals and assists
from tracking wait in the Camera review queue; a hand-tagged possession
always wins over a tracked one.

**Public datasets.** The four Roboflow Universe datasets named in the plan
(made_basket, hoop-shot-detection, basketball-jersey-numbers-ocr and
basketball-court-detection-2) were not downloaded, because their licences
could not be read. The code paths are there: read the licence on its
Universe page yourself, and only if it allows training use, download it and
point the import (or the notebook) at it.

**Not installed on the laptop:** `torch`, `autodistill` and SAM 3's
weights. They are installed on Colab by the notebooks (the list is
`config.COLAB_PACKAGES`). SAM 3's weights are gated: ask Meta for access on
Hugging Face with your own account.

**Status page.** `src/status_page.py` writes the detector in use and every version's scores to `data/_training/status.md` whenever a version is built or scored and whenever a game finishes. It stays out of git because it lists the games by their video names, and those carry the opposing school's name.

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
