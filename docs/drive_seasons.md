# The Drive folder, by season

The Hoops Tracker folder in Google Drive has one folder per season, named from the season's id on the
Seasons screen: `2026-27 season`, `2025-26 season`. Each has the same subfolders as the old top level:

    Hoops Tracker/
      inbox/  outbox/  models/  training/  worker.log     the old top level (still read; nothing was moved)
      2026-27 season/   inbox/  outbox/  models/  training/  decks/
      2025-26 season/   inbox/  outbox/  models/  training/  decks/
      layout.json       written by the Colab notebooks, see "When it starts"

`src/drive_layout.py` has the names; `drive_link.drive_season_dir(season_id)` is the one call that gives (and, with
`create=True`, makes) a season's folder. A new season gets its folder within a minute of being made (the watcher).

## Where things go

* **A game video sent to Colab** goes into the inbox of the season the game is assigned to (court files too).
  A game with no season stays at the top level. A game that is in Drive already (a video in an inbox, or a
  status.json in an outbox) stays where it is: a game waiting in the old inbox is never moved.
* **Results** are read from where the game is: its season folder, else the old top level. The worker writes a
  game's results into the `outbox/` next to the `inbox/` the game was in.
* **Datasets and models** go to the **current** season's `training/` and `models/`. `request.json` records
  `"season"` and `"seasons_included"` (a dataset can have games of several seasons); the laptop's
  `versions/v<n>/version.json` gets `"seasons"`. Models are looked for in every `models/` folder, status and
  request in the newest `training/` file anywhere.
* **Shared at the top:** `models/player_detector.pt`, `models/easyocr/`, `worker.log`.

## When it starts (the safety rule)

The Colab notebooks run the code on GitHub, so a laptop that started writing into `2026-27 season/inbox` before
the notebook there knows about it would leave the game waiting for ever. So in the default setting
(`drive_season_folders` = `auto`) the laptop keeps using the old top level until `layout.json` says the notebook
has run the new code: the process notebook writes `"process"` when its worker starts, the training notebook
writes `"train"` when it picks a dataset. Settings file values: `auto`, `on` (always season folders), `off`
(never; the old layout only).

To turn it on: push this work to GitHub, open the two notebooks from the repo in Colab again, and run them once.

## Not moved

Nothing that was in the Drive folder before was moved. The files at the top level that could be moved into
season folders later (when no Colab run is using them) are the 2026-27 and 2025-26 game folders in `inbox/` and
`outbox/`, the `dataset_v*.zip` files and `request.json`/`status.json` in `training/`, and the trained
`detector_v*.pt/.json` files in `models/`.
