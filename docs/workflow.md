# The workflow: one place to add a game, one button to send it to Colab

For Guy to review. This is what changed on the `fixes/nov24-issues` branch for "the workflow feels disjointed":
about four places to add a game, two differently named Colab buttons, and no warning when Colab dies.

## Where you add a game

| Before | After |
| --- | --- |
| **Games screen** (Processing & training): "+ Add a game video" opens the panel (where to copy the video, Refresh, the video, season, opponent, date, home/away, score, squad, test clip). | **The one place.** The button says "+ Add a game". Every other screen links here: `games.html#add`. Edit on a game (`?game=<stem>#edit`) opens the same panel. |
| **Season screen**: "Add a game" opens its own form (a game on the schedule, with or without a video). | The "Add a game" button is a link to the Games screen's panel. The form stays only for **Edit** on a schedule row and, through a small link under the schedule ("put on the schedule"), for a future game with no video yet. **Question for Guy:** do you want that no-video schedule entry at all? If not, that link and the form's add path can go too. |
| **Season screen**: a second, hidden copy of the Games panel ("A video's game") that nothing opened any more. | Removed. (A game being processed on this laptop shows a row from the shared code; its Edit now links to the Games screen.) |
| **Upload** (training): "A new video? Copy it into the clips folder and press Refresh." | Links to "Add a game" on the Games screen; Refresh stays. |
| **Process a game** with no game: "Add a game video first (Games tab)." | A link: "No game yet. Add a game first." |
| **Dashboard** card when every game is done: "Add a game video". | "Add a game" (same link as before, `games.html#add`). |
| **Seasons** and **Squad** hints pointed at the Season screen's form. | Point at the Games screen. |

Not touched: the game page's own small forms (Name the opponent, Set final score, our team's colour) edit one
game; they do not add one.

## From download to Colab

Guy's real flow is a download, not a camera link: he downloads each game video himself, or the nightly job
downloads it from the camera's cloud, straight into `E:\hoops-videos`. That folder **is** the dashboard's clips
folder (`clips` is a link to it), so nothing is copied. The files are named `<Opponent-Name>_<YYYY-MM-DD>.mp4`
(`Crossroads-Christian_2026-11-17.mp4`), sometimes inside a season folder (`E:\hoops-videos\2026-2027\...`; videos
one folder down are listed like the others). Then:

1. **Download** · the file lands in `E:\hoops-videos` (or a season folder in it). Nothing to do in the app.
2. **It appears under "New videos downloaded"** · the card at the top of the Games screen lists every video in the
   clips folder that is not added as a game yet (no opponent, no season, not a test clip), newest first, with what
   the name says: "vs Crossroads Christian · 17 Nov 2026". A name that is not `<Opponent-Name>_<YYYY-MM-DD>` is listed
   too, with "The name does not say the opponent and date: type them." (Server: `new_videos` on
   `GET /api/process/games`; the name is read by `library.guess_from_name`, hyphens to spaces for the opponent.)
3. **Add this game** · opens the one Add a game panel with that video chosen and the opponent and date filled in
   from the name (blank when the name does not say). Check them, pick the season, home or away, save.
4. **Mark the court** · saving a new game opens the game page at the court card: the checklist shows step 2 as
   next. Click the court lines on a few pictures (about ten minutes). Editing a game that was already added stays
   on the Games screen as before.
5. **Send to Colab** · the checklist's step 3 button once the court is marked (the same button on the game's row).
6. **Run all in Colab** · step 4's "Open Colab"; press Run all there.
7. **Results back** · the app checks Drive every minute and pulls the stats in; the game shows up under Game analysis.

The Add panel's step 1 now says the nightly download already puts videos in this folder and a video downloaded by
hand goes there too (a season folder inside it is fine), then Refresh. Nothing camera-specific was written: the app
only reads the folder.

## The download step (v2, phase 1)

Home shows every game's six steps: **Downloads → Mark the court → Colab processing → Check detections → Reviewed →
Stats** (`src/pipeline.py`, `GET /api/pipeline`; each step's state is read from files that already exist: the video,
the court files, the stages of `main.py`, the flags `detections_checked.json` and `review_done.json`, `stats.json`).
The first step is automatic. There is no Download button anywhere.

**Where a game's video comes from** (`src/downloader.py`, in this order):

1. **It is already in the clips folder** (`E:\hoops-videos`, or a season folder one level down): the nightly download,
   or a file saved there by hand. The step is done at once: the pill says **Uploaded** with the file's size.
2. **A download command is set** in Settings › Downloads (`download_script` in the settings store). The moment a game
   is added it is run once, in the background, with the opponent, the date and where to write the file:
   `{opponent}`, `{date}`, `{dest}` and `{stem}` in the command are filled in; a command without them gets
   `--opponent X --date Y --dest Z` added. Any `NN%` in its output becomes the progress; without one, the size of the
   file it writes (or `<file>.part`) against a `Content-Length: N` or `total N` line it printed. The pill says
   **Downloading 64%** with a thin bar; Home asks every 2 seconds while anything downloads. The command must leave the
   file at `{dest}` (`E:\hoops-videos\<Opponent-Name>_<YYYY-MM-DD>.mp4`), or anywhere in the clips folder under that name.
3. **Neither**: the game **waits** for the nightly download, and the pill says so ("no download command set in
   Settings" when that is why). Every minute, and whenever a page asks, the app looks whether the file has turned up.

The state lives in the game's own folder, `data/<stem>/download.json` (`state`: queued, downloading, done, failed,
waiting; `percent`, `bytes`, `total`, `error`, `started`, `finished`, the command that ran), so a dashboard restart
loses nothing: a download that was cut short is said to be interrupted and started again when a command is set.
Once the video is there the game's current step is **Mark the court**.

**Adding a game** is in Settings › Add a game (`settings.html#add-game`), the manual fallback: opponent, game date,
home or away, season, squad, and the video: "No video yet" (the download fetches it) or a file already in the
clips folder (the "New videos downloaded" list, on the full schedule and in Settings, fills the form from the file's
name). Saving posts to `POST /api/pipeline/add`, the one add-game call: with a video it saves the game's info as
before (`library.save_game_info`, the same as `PUT /api/games/<stem>/info`) and the download settles at once;
without one it puts the game on the season's schedule (`library.add_fixture`) and starts the download for
`<Opponent-Name>_<YYYY-MM-DD>` that moment. When the file arrives the fixture takes the video and the game's info
is filled in from it. If the nightly download names the file differently, it shows under "New videos downloaded";
"Add this game" with the same opponent and date links it to the waiting fixture.

Old addresses keep working: `/` and `index.html` open Home, `dashboard.html` opens Home, `process.html?game=<stem>`
opens that game's page (its checklist is the Colab step), `games.html#add` and `games.html?game=<stem>#edit` open
Settings › Add a game.

## Which button sends to Colab

| Before | After |
| --- | --- |
| **Game rows** (shared code): "Run on Colab", its own question and its own call. | "Send to Colab", through the shared helper. |
| **Game page**: "Send to Colab" in the processing card plus an "Open Colab" link, and a second "Send to Colab" in the court card; its own question and call. The court check it used (`summary.court.ready`) did not exist, so this button always sent with the court gate overridden. | The processing card shows the **checklist** (below); its one button is the shared helper. The court card's button stays for a finished game whose court was redone, same helper, and now reads the real court state. "Open Colab" is the checklist's step 4 button, so it appears only when it is the next thing to do. |
| **Process a game**: step 3 "Send to Colab", "Send to Colab again" (after a failure) or "Send the court files" (Colab waiting for the court); posted with no question. | Always "Send to Colab"; the step's explanation carries the nuance. Uses the shared helper, so the same question is asked. |
| **Games list** (Processing & training): no Colab button; "Continue →" to Process a game. | A game at step 3 with the court marked gets "Send to Colab" on its row (plus a small "Steps" link). Other rows keep "Continue →". |

The one helper is `sendGameToColab(game, options)` in `web/app.js`. It asks the one question, posts to the one
endpoint (`POST /api/drive/send/<stem>`, which refuses a game whose court is not set up, from the Issue 2 change),
and shows the one set of words. Only the game page passes `allowAnyway`, so "Send anyway" (the `{anyway: true}`
override) is offered only where the court is marked; in practice that button shows for finished games only.
Server messages that said "Press Run on Colab" now say "Press Send to Colab".

## The checklist on the game page

In the "Processing this game" card, in order, each with its status; the one button sits on the next step:

1. **Video found** · the video's name, size, length, when it was added · Change video
2. **Court marked** · what was clicked and when · Redo, or the button **Mark the court**
3. **Sent to Colab** · "In Drive since 14:02", or **Send to Colab**; "Copying to Drive · 620 MB of 1.69 GB" while it copies
4. **Colab running** · "Colab is working on it: reading the jersey numbers · 57%", or **Open Colab** (press Run all there)
5. **Results back** · "Results back 11 Oct" · Open stats, or "Working"

The steps come from the same server code as Process a game (`GET /api/process/game/<stem>`,
`api_process.steps_of`), so the two screens cannot disagree. The list reads itself again every 3 seconds during
the copy and every 30 seconds while Colab works.

**When Colab dies:** the worker writes a heartbeat into `outbox/<game>/status.json` (and `worker.log`) every
30 seconds during every stage: the stage, the frame it is at and the time (UTC), whether or not main.py is
printing anything. After 10 minutes without one the server marks the game stale; the checklist's step 4 shows the
orange line ("Colab seems to have stopped during sorting the players into teams at 10:40 (frame 3,000 of
100,809) - open Colab and press Run all again (finished stages are kept)"), the card's chip turns red ("Step 5 of
5 · Colab is working · 3% · no word for a while"), and the Games list's row carries the same orange line. This is
the stall of 23 Nov (the teams stage, frame 3,000 of 100,809, and then nothing): the Colab runtime had dropped,
so nothing could log a failure; the silence itself is now the signal.

**When a stage fails:** every stage is wrapped. The worker writes the stage, the error and the traceback into
`status.json` (`"error": {"stage", "error", "traceback", "when"}`) and `worker.log`, and the status says failed.
The pages say it plainly ("Colab failed during reading the jersey numbers at 11:02: RuntimeError: CUDA out of
memory"), the chip turns red, "Send to Colab" lights again, and "What Colab printed" folds out the traceback.

## Files changed

- `web/app.js` (the helper), `web/game_rows.js`, `web/games.html`, `web/games.js`, `web/game.html`, `web/game.js`,
  `web/process.js`, `web/season.html`, `web/season.js`, `web/seasons.js`, `web/upload.html`, `web/squad.html`
- `src/api_process.py` (the labels, `drive` on the single-game reply), `src/drive_link.py` and `src/api_drive.py` (words only)
- `tests/test_workflow_checklist.py`, this file
- The download follow-up: `web/games.html`, `web/games.js` (the "New videos downloaded" card), `web/game_rows.js`
  (the name's guesses in the panel, the jump to the court step), `src/library.py` (`guess_from_name`),
  `src/api_process.py` (`new_videos`), `tests/test_new_videos.py`

Nothing was removed on the server: every endpoint the pages used still exists. The shot-tagging screen
(`web/tag.html`, `web/tag.js`) is untouched.
