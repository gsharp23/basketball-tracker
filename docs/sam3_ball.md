# Experiment: SAM 3 for the ball

An experiment, November 2026 (item 8 of the model upgrades). Nothing in the pipeline reads its result yet.

## Why

The ball is the hardest thing to find. Meta's SAM 3 can be given a word ("basketball") and follow what it finds
through a video. A public project reported the ball found in about 93% of frames that way, where YOLO and
YOLO-World fell short. That project has no licence, so none of its code is used: `colab/sam3_ball_experiment.ipynb`
is our own.

## How to run it

1. Ask Meta for access to SAM 3's weights on Hugging Face with your own account (this means accepting Meta's
   licence terms, so it is yours to do). Download `sam3.pt` and put it in the Drive folder's `models/` folder.
2. Process one game on Colab first (so its `ball.json` and, with tiling on, `tiled_ball.json` are in
   `outbox/<game>/data/`).
3. Open `colab/sam3_ball_experiment.ipynb` in Colab, set `GAME` and `START_MINUTE` in step 1, pick a T4 GPU
   (or faster), and Run all. About 15 to 40 minutes of graphics card time for the 5-minute slice on a T4.

It writes `ball_sam3.json` next to the game's results, in the shape of `ball.json` (`frames`: frame, x, y,
source "sam3", conf) plus `summary`: the frames looked at, the share with a ball (`seen_share`) and the
graphics card minutes (`gpu_minutes`).

## What to compare, on the same 5 minutes

Step 7 of the notebook prints these side by side:

| | Where it comes from |
|---|---|
| Ball stage, detected only | `ball.json` (item 3): frames where the detector itself saw the ball |
| Ball stage, with gaps filled | `ball.json`: detected plus the short gaps it filled in |
| Tiled ball search | `tiled_ball.json` (item 6): ball seen with and without tiles, whole game |
| SAM 3 | `ball_sam3.json`: frames with a ball, and the graphics card minutes |

Compare SAM 3 with the **tiled** detector's "detected" share on the same game, since tiling is what Colab runs
now. Also look at a minute of `ball_sam3.json` against the video: a high share means nothing if it follows a head
or a shoe. Pick a busy stretch (a fast break, a crowded paint), not a free throw.

Write down the time per game too: SAM 3's minutes for 5 minutes of video, times the game's length in minutes
divided by 5, against how long the detect stage took on Colab for the whole game (in `run_log.txt`).

## The decision rule

Make SAM 3 the ball stage (as the next item after these) only if **both** hold on the same slice:

- it finds the ball in **at least 15 points more** of the frames than tiled YOLO does (for example 78% against 63%), and
- it needs **less than 3 times** the graphics card time that tiled YOLO needs for the same video.

Otherwise keep tiled YOLO plus the ball stage's gap filling, and try SAM 3 again when a faster version comes out.
Either way, note the result in `docs/ball_detection_plan.md`.
