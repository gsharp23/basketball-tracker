# Finding the ball: why it is missed, and the plan to fix it

Issue 3, November 2026. The v5 detector finds about 37 percent of the balls on the test pictures, so the
Tag page still needs every shot tagged by hand, and the scoring heat maps come from those hand tags. This
document says why the ball is missed, what to build, in what order, and how each step is measured. Nothing
here has been trained or run on the laptop; the numbers marked *estimate* must be measured on Colab first.

What exists already from this plan: `src/ball_track.py` (the gap filler, smoother and shot proposer, with
`tests/test_ball_track.py`), wired into the pipeline as the ball stage (`src/ball_stage.py`, section 3c, done).
Section 6 lists what was added in November 2026 (tiles, Grounding DINO labels, the SAM 3 experiment).

---

## 1. What "37 percent" is

Two scores exist and they do not measure the same thing:

- **The notebook's "found"** (`colab/train_detector.ipynb`, cell 14, `score()`): on the test pictures, the share of
  the coach's Ball boxes that got a model Ball box over them with at least half overlap (IoU 0.5), at the pipeline's
  threshold (conf 0.25). This is recall at one fixed threshold. It is written into `models/detector_v5.json` under
  `scores.Ball.recall` and is the "found ball 37%" in the Colab line.
- **`src/model_score.py`**: Ultralytics' own `model.val` on the same test split, mAP50 per class, written into the
  version's `version.json` and the model's card. mAP50 sweeps every threshold, so it is usually a little kinder
  than "found at 0.25".

Both only mean something when the version kept a **whole game aside** (`project.json` "test_game",
`training_versions.split_entries`). Otherwise the test pictures are stretches of the games the model trained on and
the real number on a new game is lower still.

One more thing to know about both scores: IoU 0.5 is a hard bar for a 20-pixel object. A model box that is 4 pixels
off on a 20-pixel ball has IoU about 0.5 already, so a few pixels of label looseness turn found balls into "missed"
ones. Section 3e adds a "found at all" count at IoU 0.3 next to the strict one, so we can tell *not found* from
*found but boxed loosely*.

## 2. Why the ball is missed

Read from `src/detect_track.py`, `src/training_data.py`, `src/training_versions.py`, `src/model_score.py` and the
notebook, plus the ball experiment in README.md (section "3. Ball detection experiment").

1. **The ball is tiny for the model.** The game video is 1920 by 1080 from a sideline XbotGo camera that follows the
   play by cropping and zooming inside its wide picture, so the file is often already an enlargement. The ball is
   about 30 pixels across when the play is near, 15 to 20 at the far end. The pipeline shrinks every frame to
   `PICTURE_SIZE = 640` wide for the downloaded `player_detector.pt` (`detect_track.detect`), which makes the ball
   5 to 10 pixels: one or two cells of the model's finest grid. A dashboard-trained model with a card is run at its
   card's `picture_size` (1280), where the ball is 10 to 20 pixels. Better, but still at the bottom of what a
   detector sees, and the training notebook trains at 1280 with `yolo11n.pt`, the smallest model.

2. **The training pictures hold few balls, and the easy ones.** `training_data.pick_frames` takes 150 pictures per
   game spread evenly in time, so most show the ball in someone's hands or hidden. Label assist
   (`training_data.Detector.boxes`) runs the detector at **640 wide, whatever the model's card says**, so on these
   pictures it proposes almost no ball boxes, and the coach has to draw every ball from nothing. The balls that do
   get boxes are the ones the old detector could see: large, in the open, held or dribbled. The ball in flight,
   blurred, against the crowd, is nearly absent from the labels. The model learns the easy ball.

3. **Four classes in one model, one of them rare.** Each training picture has about ten Player boxes, two Referee
   boxes, one Hoop and, at best, one Ball. The loss is dominated by players; a small model at 1280 has little
   capacity left for a 20-pixel class seen once per picture.

4. **Motion blur.** A shot or pass at 30 frames a second in a gym (long exposure) smears the ball into a streak
   of 20 to 60 pixels. The notebook's motion-blur variation (albumentations, 3 pictures in 10) helps a little, but
   nothing teaches the model the real smear, because almost no training picture shows one (see 2).

5. **Elbows, heads and shoes.** The ball experiment found the false boxes at 0.70 to 0.89 confidence on forearms
   and lower legs. A confidence threshold cannot separate them from the ball: they are the same size and colour
   on the same background. The pipeline keeps any ball box at or over `OBJECT_CONF = 0.25` and never looks at the
   frame before or after, so an elbow for one frame is "the ball" for one frame.

6. **Every 3rd frame, and no memory between frames.** The stride (`config.FRAME_STRIDE = 3`, about 10 looks a
   second) is fine for players. For the ball it means a shot's flight of a second is ten dots, and the ball crosses
   the hoop (a zone two rim widths tall, 60 to 100 pixels) in two or three frames of video, so at stride 3 it is
   often never seen inside the hoop at all. Without a track between looks, nothing can tell "the ball went in" from
   "the ball was near the hoop".

In short: the ball is at the resolution limit of a small four-class model trained mostly on balls at rest, run
with no temporal reasoning, at a stride that skips the moments that matter. Each part of the plan takes one of
these away.

## 3. The plan

### 3a. A dedicated single-class ball model at 1280 (Colab T4)

**Dataset.** A new kind of version, built by `training_versions.build_version` with a `classes=["Ball"]` option
(`data.yaml` with one name, label lines for Ball only, the Player, Referee and Hoop lines left out). It keeps every
**checked** picture: one with a Ball box is a positive; a checked picture without one is a negative (the coach
looked and there was no ball to see), which is exactly the picture full of elbows the model must learn to leave
alone. "Skipped" pictures stay out, as now. The version's `version.json` gets `"classes": ["Ball"]` so the Models
list can say which kind of model a version made.

Ball boxes should be **tight** on the ball, and on a blurred ball they should cover the whole streak: that is what
the ball looks like in that frame, and that is what we want found.

**Model.** `yolo11s.pt` (fresh). Reasons: `yolo11n` is what v5 used and is too small for a 20-pixel class;
`yolo11m` at 1280 does not fit a T4 at a useful batch and would be too slow on the laptop for the crop-based
inference in 3b. (YOLOv8s is an equal choice if 11s gives trouble with the pinned `ultralytics==8.4.172`.)

**Training settings** (one new cell in `colab/train_detector.ipynb`, chosen when the dataset's classes are
`["Ball"]`; the four-class path stays as it is):

```python
model = YOLO("yolo11s.pt")
model.train(
    data=str(DATA), imgsz=1280, epochs=80, patience=20, batch=8, workers=2, cache="ram",
    optimizer="auto", lr0=0.01, cos_lr=True, warmup_epochs=3,
    mosaic=1.0, close_mosaic=10,          # mosaic puts several pictures' balls in one: more balls per batch
    scale=0.5, translate=0.1, degrees=0.0, fliplr=0.5,
    hsv_h=0.015, hsv_s=0.6, hsv_v=0.4,    # dim gyms, other kits
    mixup=0.0, copy_paste=0.0,
    box=7.5, cls=0.5, dfl=1.5,            # the defaults; written out so a change is a deliberate one
    plots=False, project=f"{WORK_FOLDER}/runs", name=f"ball_v{VERSION}", exist_ok=True)
```

plus the notebook's motion-blur patch (albumentations `MotionBlur(blur_limit=(3, 9), p=0.3)`), raised to `p=0.5`
for the ball model. `cache="ram"` holds the pictures in Colab's memory (a few hundred JPEGs at 1280 fit) so the
graphics card is not waiting on the disk. *Estimate:* 600 pictures, 80 rounds, `yolo11s` at 1280 on a T4 is about
2 minutes a round, so about 2.5 hours; `patience=20` usually stops it sooner. If Colab says out of memory, halve
`batch` to 4. The model is saved as `ball_v<n>.pt` with a card like the others, with `"classes": ["Ball"]` and
`"picture_size": 1280`, so `detect_track.picture_size_of` and the Models screen understand it.

The test cell's "found / right" counts work unchanged on a one-class dataset; section 3e adds the looser count.

### 3b. Looking at full resolution: tiles when searching, a crop when following

A frame at 1280 wide still halves the ball. The ball model should see the ball at **native** size (the frame's own
pixels), and the cheap way to do that is to run it on pieces of the frame.

Two modes, chosen per frame by whether the track (3c) knows where the ball was a moment ago:

- **Following** (the ball was seen within `MAX_GAP_FRAMES`): cut one 640 by 640 crop centred on where the track
  predicts the ball will be (last position plus speed), clamped to the frame, and run the model on that crop at
  `imgsz=640`. The ball is 15 to 30 pixels in a 640 picture: the easiest case the model sees. *Estimate:* about
  25 ms on the T4, about 0.3 s on the laptop's CPU with `yolo11s`.
- **Searching** (the ball is lost, or it is a new segment): SAHI-style tiles. Cut the 1920 by 1080 frame into
  2 by 2 overlapping tiles of 1088 by 640 (overlap 128 pixels sideways, 100 down) and run each at `imgsz=1088`
  (or 1024 with a touch of shrink), then put the boxes back into frame coordinates and run non-maximum suppression
  across the tiles so a ball on an overlap is one box, not two. Four tiles cost about the same as one full frame at
  1280, and the ball keeps its full size. Only every stride-th frame needs a search; the hoop crops below cover the
  moments that matter in between.
- **The hoop crops, every frame.** Whenever the ball is within about 400 pixels of a hoop, or was lost near one,
  run the model on a 640 by 640 crop centred on that rim (`court_mapper.hoops_in_frame` gives the rim's pixels in
  every mapped frame, hoop by hoop) on **every** frame, not every third. This is where a shot is decided, and
  where the pipeline's stride loses it today.

Keep the model's own threshold **low** here (`conf=0.15`) and hand every candidate to `ball_track`: the elbows are
sorted out by how they move (3c), which a threshold cannot do (section 2, point 5).

Where this runs: on Colab in `colab/process_games.ipynb` (the pipeline already runs there via `colab_worker.py`),
as a new stage; the laptop can run it too, slowly, with the following mode doing most of the work.
*Estimate for a 50-minute game on the T4:* 90,000 frames; a search every 3rd frame (30,000 by 4 tiles) plus a
crop on every frame the ball is followed on, about 25 to 35 minutes. The laptop would take about a day, so the
Colab route is the practical one, and the laptop route is for a short clip.

### 3c. A track between the frames: `src/ball_track.py` (done)

Done, November 2026: wired in as the pipeline's "ball" stage (`src/ball_stage.py`), which writes `ball.json` and
the shot proposals, with made or missed from `src/shot_outcome.py`. What it does (`fill_track`):

1. Links the detections into chains by motion: a detection joins the chain whose predicted position (last point
   carried on at its speed) it is nearest to, within `MAX_SPEED_PX = 80` pixels per frame times the frames between,
   plus `SLACK_PX = 25`. Otherwise it starts a chain. Unlike a threshold, this keeps a 0.3-confidence ball that
   moves like a ball and drops a 0.9-confidence elbow that appears once.
2. Drops chains with fewer than `MIN_POINTS = 2` detections; where chains share frames the one with more
   confidence in it wins those frames (the ball is one object).
3. Fills gaps of up to `MAX_GAP_FRAMES = 15` (half a second) by a straight line at constant speed; a longer gap
   starts a new segment.
4. Smooths each segment with a constant-speed Kalman filter forward and a Rauch-Tung-Striebel pass backward, so
   the jitter of the boxes' middles goes without the track lagging behind the ball.

The defaults are for 1920 by 1080 at 30 frames a second (a hard pass moves the ball about 60 pixels a frame).
They scale with the picture: for a 1280-wide video multiply the pixel numbers by two thirds.

**How it will be wired.** A new pipeline stage `ball` in `src/main.py` (`STAGES` becomes `detect, court, ball,
teams, jerseys, tactical, stats`; `ball` needs `tracks.json` and the court files for the hoops, and skips itself
with a note when `hoops.json` is missing, as the court stages do). Its program, `src/ball_stage.py`, will:

1. open the video and the ball model (`models/ball_v<n>.pt`, chosen on the Settings screen like the detector), and
   run 3b frame by frame, keeping the parts-and-resume scheme of `detect_track.py` (`SAVE_EVERY`, `--resume`,
   Ctrl+C saves), writing `data/<video>/ball_detections.json`: `{"fps", "width", "height", "frames": [{"frame",
   "ball": [{"bbox", "conf"}]}]}`, the same shape as the ball list in `tracks.json`;
2. call `ball_track.detections_from_tracks` then `ball_track.fill_track(..., step=1)` and write
   `data/<video>/ball_track.json`: `{"fps", "points": [{"frame", "x", "y", "vx", "vy", "conf", "seen", "segment"}]}`
   (about 5 MB for a full game: fine);
3. call `propose_shots` (3d) and write `data/<video>/shot_suggestions.json`.

Why a stage of its own and not more work inside `detect`: the detect stage takes hours, and the ball will be redone
several times as the model improves. `main.py --from ball` redoes only the ball.

Until the ball model exists, the stage can already run on the ball boxes in `tracks.json`
(`detections_from_tracks(tracks)` then `fill_track(..., step=3)`): a way to see the tracker on real data, not a
result to trust.

### 3d. Shots proposed from the hoop, confirmed on the Tag page

`ball_track.propose_shots(track, hoops)` reads the track and reports every time the ball **comes down into a hoop
box from above**: the hoop box is built from the marked rim (`hoop_box_from_rim`: a quarter rim width past each
end, 0.6 widths above the rim, 1.2 below, so it fits a near and a far hoop), and the camera's panning is handled
by passing a function `frame -> hoop boxes` built from `court_mapper.hoops_in_frame`. Each proposal has:

- `frame`: the top of the ball's arc on its way in, the moment the Tag page should jump to (the release is about
  half a second earlier; the page already has a −5 s button);
- `through_frame`, `end` ("left" or "right"), `x`, `y`;
- `made`: True when the ball came out at the bottom of the box, False when it went back up above the rim (a
  rim-out), None when the track lost it in the hoop;
- `confidence`: the share of the approach that was seen rather than filled in.

A pass that flies past the hoop, a rebound tapped up through the box, and a second entry within two seconds of the
first are not proposals (tests cover each).

**On the Tag page** (`web/tag.html`, `web/tag.js`, `src/api_tag.py`):

- `GET /api/tag/{stem}/suggestions` returns `shot_suggestions.json` with each suggestion's `status`
  ("new", "tagged", "not a shot") and the time in the watched video (`shots.look_time`).
- Under the video, a strip of **suggestion chips** in time order: "4:12 · left hoop · looks made · 80%". Clicking
  one pauses the video a second before `frame`, shows the boxes as now, and pre-fills MADE or MISSED from `made`
  (left open when None). The coach clicks the shooter and presses the button, as today: the suggestion's status
  becomes "tagged" and the shot is saved by `shots.add_shot` with `"source": "coach"` (the coach confirmed it) and a
  new key `"suggested_by": "ball_track"`, so later we can count how many shots the tracker proposed.
- "Not a shot" on a chip sets status "not a shot" (kept, so it is not shown again and so it can be counted as a
  false proposal).
- The shooter can be proposed too: the player whose box held the ball track in the second before `frame`
  (`shots.load_moments` has every player's box per look). Offered as the highlighted box, never saved unclicked.
- `PUT /api/tag/{stem}/suggestions/{n}` writes the status; the file is small and written with `config.save_json`.

Nothing is tagged without the coach; the page gets shorter, not different.

### 3e. Labels from the shots already tagged, targets, and how to measure

**Bootstrapping from `shots.json`.** Every hand-tagged shot says: at frame *f* a player at a known position
released the ball toward a hoop whose rim pixels we know in every frame. For the next second the ball is **in the
air, unheld and near the line from the shooter's box to the rim**. That is the ball the model has never seen enough
of (section 2, points 2 and 4). A new picking mode in `training_data.py`:

```
python src/training_data.py --video clips/game1.mp4 --from-shots
```

takes, for each tagged shot, the frames *f*+6, *f*+12, *f*+18, *f*+24 and *f*+30 (five pictures over the flight),
saves them as training pictures with `"queue_reason": "ball in flight"` (first in the hard-pictures queue), and
runs label assist **on a crop along the shooter-to-rim corridor at full resolution** (the following mode of 3b with
whatever ball model exists, else the v5 model on the crop) so most of these come with a box to confirm, not to
draw. Add two pictures per shot from the second *before* *f* with the ball in the shooter's hands, for the held
ball. Also take, for every tagged shot, one picture of each hoop region with no ball in it (ten seconds away from
any shot) as hoop negatives. A game with 100 tagged shots gives about 700 pictures, most with the ball flying.
The dashboard's Annotate page can take them as it takes any picture; the box editor's "No ball here" already
exists.

Also fix label assist to run at the model's card size (`Detector.boxes`: `imgsz=640` hard-coded) so the ordinary
pictures get ball boxes proposed too.

**Targets** (on a held-out game, `test_game` set; measured by `model_score.py`):

| What | Now (v5) | Target | Measured by |
|---|---|---|---|
| Ball recall at IoU 0.5, conf 0.25 | about 0.37 | **≥ 0.70** | `model_score.py` (new "recall50" per class) and the notebook's "found" |
| Ball recall at IoU 0.3 ("found at all") | not measured | ≥ 0.80 | `model_score.py` (new) |
| Ball precision at conf 0.25 | low (elbows) | ≥ 0.60 before tracking | `model_score.py` (new "precision50") |
| mAP50 Ball | in v5's card | ≥ 0.60 | `model_score.py` (exists) |
| Track coverage: frames in the second after each tagged shot with a track point | nothing | ≥ 85% | new `ball_stage.py --check` against `shots.json` |
| Shot proposals: tagged shots with a proposal within 2 s | nothing | ≥ 80% | the same check |
| False proposals per game | nothing | ≤ 10 | the same check (and later the "not a shot" count on the Tag page) |
| made/missed agreement where the proposal says made or missed | nothing | ≥ 85% | the same check |

**Changes to `model_score.py`.** `model.val` already returns per-class precision and recall at the confidence that
maximises F1 (`result.box.p`, `result.box.r`, in `ap_class_index` order); store them as `"precision"` and
`"recall"` per class next to `map50`. For the fixed-threshold numbers the pipeline really runs at, run
`model.val(..., conf=0.25, iou=0.7)` a second time and store `"recall_at_0.25"`, and once more with the match
threshold lowered (Ultralytics matches at IoU 0.5 for AP50; the "found at all" count needs the notebook's own
`score()` with `min_overlap=0.3`, which is 30 lines and can move into `model_score.py` as `found_at`). Keep the
`picture_size` from the card, and add `"tiles": true` to the score when the model was scored in tile mode (3b), so
a tiled score is never compared with a plain one.

**The check against the coach's shots** (`ball_stage.py --check`, reading `shots.json`, `ball_track.json` and
`shot_suggestions.json`) is the number that matters to Guy: it says how much tagging the tracker will save. Run it
on a game Guy has already tagged fully; every game tagged from now on grows the test set.

## 4. Order of work

Each step is useful on its own and measured before the next.

1. **Measure what we have** (laptop, no training). `ball_stage.py` on the ball boxes in `tracks.json` of a tagged
   game: coverage, proposals, false proposals. Expect poor numbers; this is the baseline and shakes out the wiring.
   Fix label assist's picture size at the same time.
2. **Pictures from the tagged shots** (`--from-shots`) on two or three tagged games; Guy confirms them on Annotate
   (five seconds a picture, so a game's 700 pictures is about an hour). Keep one game aside as `test_game`.
3. **Ball-only version and the ball model on Colab** (3a). Score it (3e). Target: recall ≥ 0.70 at IoU 0.5.
   If it lands at 0.5 to 0.7, the usual answer is more flight pictures from more games, not a bigger model.
4. **The ball stage with crops and tiles on Colab** (3b and 3c), `ball_track.json`, the check against the coach's
   shots. Tune `MAX_SPEED_PX`, `MAX_GAP_FRAMES` and the hoop box sizes on real tracks (they are module constants
   for that reason).
5. **Suggestions on the Tag page** (3d). Measured by the "tagged" and "not a shot" counts over the next games.
6. Later, when the ball track is trusted: possessions from who held the ball, passes, and the ball stats
   `stats.py` leaves out today.

## 5. Risks and limits

- **Colab time.** A 2.5-hour training plus a 30-minute ball stage per game is within the free tier's session, but
  not with margin; `cache="ram"` and `patience` are there to keep it short. If sessions are cut, train for fewer
  rounds from the previous ball model (`BASE`), as the notebook already allows.
- **Occlusion.** A ball in a crowd under the hoop is invisible to any detector. The track fills half a second; a
  longer loss ends the segment and `made` becomes None, which the Tag page shows as "went in?" for the coach to
  answer. That is still one click less than tagging from nothing.
- **Two balls.** A warm-up ball on the sideline or a ball on the bench makes a second chain. `accepted_points`
  keeps the stronger chain per frame, which is usually the game ball (seen more, moving more). The court filter's
  idea (a thing outside the court plus a margin is not in the game) can be applied to the ball track later with
  the court mapping; `ball_track` leaves that to the stage.
- **The hoop box depends on the court mapping.** Where `court_homography` is None (no mapping for that frame) the
  hoops function returns no boxes and no shot is proposed there. Guy sees those stretches on the Game screen's
  live court already (the panel says when positions are missing).
- **Label quality.** Loose ball boxes cap the IoU-0.5 score whatever the model does; the Annotate page's box
  editor zoom should be used for the ball. The IoU-0.3 count tells us when this, not the model, is the limit.
- **Picture size on the laptop.** A `yolo11s` model at 1280 makes the laptop's full-frame pipeline about four
  times slower than the 640 player model; the plan keeps the ball off the laptop's full-frame path (crops and
  Colab) for that reason. The Settings screen should say so next to the ball model.

## 6. Added in November 2026 (model upgrades, items 6 to 8)

- **Item 6, tiles when searching (3b, the search half).** `src/tiled_ball.py`: on Colab, with
  `config.COLAB_TILED_BALL` on, each frame is also searched in 640-pixel tiles with 20% overlap (first with the `sahi` package; since the Colab speed-up by the detector itself, in batches, see `docs/colab_speed.md`), and the
  ball boxes are merged with the whole-frame ones. `data/<game>/tiled_ball.json` says the share of frames with a
  ball without tiles and with them, so the gain is measured per game. The laptop never tiles (too slow).
- **Item 7, labels from a big model.** `src/label_assist_colab.py` and `colab/auto_label.ipynb`: Grounding DINO
  draws the first boxes from words ("basketball", "referee in striped shirt") on the unchecked training pictures.
  They come back unconfirmed, marked GD on Annotate; a confirmed picture is never changed.
- **Item 8, SAM 3 experiment.** `colab/sam3_ball_experiment.ipynb` follows the ball with SAM 3 on a 5-minute
  slice and compares it with the ball stage and the tiled search. `docs/sam3_ball.md` has the decision rule:
  switch only if it finds the ball in 15 points more of the frames at under 3 times the graphics card time. Not
  run yet: SAM 3's weights are gated and need the coach's own access request.
