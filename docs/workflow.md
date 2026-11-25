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

**When Colab dies:** Colab writes its status every minute while it runs. After 20 minutes of silence the server
marks the game stale; the checklist's step 4 shows the orange line ("Colab has not reported since 10:40. The
notebook may have stopped: open it and press Run all again; it carries on where it stopped"), the card's chip
turns red ("Step 5 of 5 · Colab is working · 40% · no word for a while"), and the Games list's row already said
"No word from Colab for a while". A failed run turns the chip red too and lights "Send to Colab" again.

## Files changed

- `web/app.js` (the helper), `web/game_rows.js`, `web/games.html`, `web/games.js`, `web/game.html`, `web/game.js`,
  `web/process.js`, `web/season.html`, `web/season.js`, `web/seasons.js`, `web/upload.html`, `web/squad.html`
- `src/api_process.py` (the labels, `drive` on the single-game reply), `src/drive_link.py` and `src/api_drive.py` (words only)
- `tests/test_workflow_checklist.py`, this file

Nothing was removed on the server: every endpoint the pages used still exists. The shot-tagging screen
(`web/tag.html`, `web/tag.js`) is untouched.
