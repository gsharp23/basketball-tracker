# Colab speed-up (December 2026)

A full game took 19 hours on Colab: 10.7 h finding players and the ball, 4.9 h mapping the court, 1.6 h making the
top-down video, 82 min reading jersey numbers. The rule for every change here: **the same results, sooner**. Anything
that would change a result is off unless asked for.

## What changed

| Change | Where | Results |
|---|---|---|
| The detector looks at several frames in one go (8 on a T4 or L4, 16 on an A100, 32 on a G4) instead of one at a time | `detect_track.Detector`, `config.GPU_TIERS` | The same boxes |
| Half precision (16-bit numbers) on a graphics card | `config.half_precision`, `HOOPS_HALF=0` turns it off | The same boxes to within a rounding of the confidence |
| The ball tiles of a batch of frames go to the card together, through the same model; the `sahi` package and its second copy of the model are gone | `tiled_ball.Tiler` | The same boxes `sahi` gives when it is handed the right colours (12 of 12 test pictures) |
| **Bug fixed:** the old tiles saw every frame with red and blue swapped (OpenCV frames handed to `sahi`, which expects the other order), so an orange ball was looked for as a blue one | `tiled_ball.Tiler.balls` | Better: the tiled ball boxes now sit on the ball. Ball boxes differ from earlier runs for this reason |
| The court stage compares details on the graphics card (idle during that stage) | `court_mapper.clear_pairs`, `HOOPS_COURT_GPU=0` turns it off | Identical pairs (checked against OpenCV) |
| The top-down video reads the game video in a background thread | `frame_reader.py` | The video is identical, frame for frame (a small gain: 7% on two cores) |
| With no graphics card the notebook stops at step 5 and the worker refuses to start | `colab_worker.py --need-gpu` | Two earlier sessions ran for hours on the CPU by mistake |
| The run log names the card, the CPU cores and which card to pick next time | `config.gpu_advice` | |

## Which card

Colab decides which card a session gets; the code cannot choose. In **Runtime > Change runtime type** try them in
this order: **G4, A100, L4, T4**. When one is not available, pick the next. A faster card uses more compute units
per hour but finishes sooner. The court stage and the top-down video run on the CPU, so the number of CPU cores
matters as much as the card for them: the 19-hour game ran on a machine with few cores (court at 2 frames a second),
earlier games on a bigger machine did the same stage in 28 to 53 minutes.

## Off unless asked for (they change results)

- `config.COLAB_TILE_SKIP_CONF = 0.4`: skip the tiles of a frame whose full-frame ball is already that sure. About
  a third to a half of the tile work, but a second ball candidate on those frames is lost.
- `HOOPS_COURT_STILL=1`: a frame in which the camera has not moved takes the court matrix of the last matched frame
  instead of being matched itself. Tested on a made-up video only (the positions stayed within the 0.6 ft that two
  matchings of one still picture differ by); not yet tried on a whole real game.
- `TOP_DOWN_VIDEO = False` in the notebook: leave `tactical.mp4` out. Nothing else needs it; the stage still counts
  as done (`outputs/<game>/tactical.skipped`).

## Not changed

- Jersey numbers (82 min). Skipping players seen for under a second would be faster but changes which tracking IDs
  get a number and which training crops are kept.
- The picture width (1280), the stride (every 3rd frame), the tile size and overlap, every threshold.

## Not measured yet

None of this has run on a real graphics card or a whole real game: the checks were made on the CPU with real court
pictures and a short made-up video. The first Colab run will show the real speed in `run_log.txt` (frames per
second in each stage, the card and the cores).

## Copies to and from Google Drive (9 Dec)

A game that finished on Colab never reached Drive: the worker was busy copying tens of thousands of small jersey
pictures (`crops/<game>/digits`), the heartbeat and the result files waited for that copy, the dashboard said
"Colab stopped", and the session ended first. The next session was silent for an hour bringing those pictures back.

What changed in `src/colab_worker.py` (the results themselves are the same files as before):

- Files are copied 8 at a time (`COPY_THREADS`), which is what Google Drive needs for small files.
- The heartbeat has a thread of its own (`Pulse`): it ticks every 30 seconds while files are copied in and out too.
- While a game runs, the result files go to Drive every minute and the jersey pictures follow on the side
  (`PictureSender`). When the game ends, the result files are sent first and the pictures after them.
- Bringing an earlier session's results back says what it is doing and how far it is.

## Saving in stages (10 Dec)

A dropped Colab session should cost minutes, not a stage. What each stage keeps, and the worker copies to Drive
within a minute:

| Stage | Saved part-way | Lost at most |
|---|---|---|
| detect | a part every 200 frames (`tracks_parts/`, `tracked_parts/`) | a few minutes |
| court | every 1000 frames (`court_frames.json`) | a few minutes |
| jerseys | every 50 players read, and at least every 2 minutes (`jerseys_partial.json`) | 2 minutes |
| tactical | the positions first, then the top-down video in parts of 1800 frames (`tactical_parts/`) | about 5 minutes |
| ball, teams, stats | not saved part-way (17, 12 and under 1 minute on the slowest game measured) | the stage |

The top-down video used to be made in one piece (up to 1.6 hours) and started again from nothing. A part is only
used again when everything the video is drawn from is unchanged; the joined video has the same pictures as one
made in one go (tests/test_topdown_parts.py).

## Waiting for Google Drive (10 Dec)

Colab writes to Drive through a waiting line that uploads in the background. On 10 Dec a game printed "Every stage
is done" and its last results never arrived: the line was about 25 minutes behind (tens of thousands of jersey
pictures) and the notebook released the machine 15 minutes later. Now the notebook calls
`drive.flush_and_unmount()` and only then releases the machine, and the worker sends the jersey pictures once,
after the jersey stage, so the result files are not queued behind them while the numbers are read.
If a session drops while the jersey numbers are being read, that session's small jersey pictures (training
material, not results) are not in Drive; the numbers read so far are.
