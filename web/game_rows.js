/* What the Season page and the Settings page share: one game as a table row (date, opponent, result, status,
   the action to offer), "Send to Colab" (the shared sendGameToColab in app.js, through the Google Drive folder),
   "Redo the stats" (the one job still run on this laptop: seconds, after a roster change), and the "Add a game"
   panel: opponent, date, home or away, season, squad, and a video from the clips folder or none yet. The panel lives
   on the Settings page (settings.html#add-game is the one place a game is added or edited: ?game=<stem>#add-game
   edits one); a page without the panel links there instead. Saving posts to /api/pipeline/add, which saves the
   game's info and starts its download that moment (a video already in the folder counts as uploaded).
   The rows come from the seasons module (GET /api/seasons/<id>/summary or /api/seasons/games): each row is
   library.game_row() plus status_words, chip, action, progress_words and estimate.
   The page sets GameRows.reload (how it re-reads its data) and GameRows.clipsFolder before using the panel. */

const GameRows = {
  reload: async function () {},     // the page re-reads its data (after a run ends, a game is saved...)
  afterSave: null,                  // function (where, stem, saved): what the page does after "Save the game" (null = hide the panel and reload)
  allowNoVideo: false,              // the Settings page: "No video yet" is a choice, and the download fetches it
  defaultSeason: 'unassigned',      // the season a game is put in unless the coach picks another
  clipsFolder: '',                  // the clips folder as Windows names it, shown in the panel
  allGames: null,                   // GET /api/games, for the panel's list
  nameGuesses: {},                  // stem -> {opponent, date} read from a downloaded file's name (Opponent-A_2026-11-17.mp4);
                                    //   the Games page fills it from GET /api/process/games' new_videos
  homeChoice: null,                 // the Home / Away segment: true, false or null
  watchers: {},                     // stem -> stop function of a running game's poll
  importSeen: {},                   // stem -> the import time the page has already shown (see followColab)
};



// The row's API path, for a fresh copy while the game is processed.
function rowPath(row) {
  return '/api/seasons/' + encodeURIComponent(row.season_id || 'unassigned') + '/game/' + encodeURIComponent(row.stem);
}

/* ---- one row ---- */

// The game's date; the video file's day stands in (in grey) until the coach types the date.
function dateCell(row, extra) {
  if (!row.date) return el('td', { class: 'muted' }, 'no date yet' + (extra || ''));
  if (row.date_is_guess) return el('td', { class: 'muted', title: 'The day of the video file; type the game\'s date with Edit' }, fmtDate(row.date) + (extra || ''));
  return el('td', {}, fmtDate(row.date) + (extra || ''));
}

function gameLink(row, words, anchor) {
  return el('a', { href: withParams('game.html', { game: row.stem }) + (anchor || '') }, words);
}

function editLink(row) {
  // A page without the panel (the Season page) sends the coach to Settings > Add a game, with this game picked.
  if (!byId('add-panel')) return el('a', { href: withParams('settings.html', { game: row.stem }) + '#add-game', class: 'small' }, 'Edit');
  return el('a', { href: '#', class: 'small', onclick: function (event) { event.preventDefault(); openAddPanel(row.stem); } }, 'Edit');
}

// What a row offers. Processing happens on Colab: the laptop sets up the court first, then sends the game.
//   finished            Open
//   running (a job)     Progress
//   roster changed      Redo the stats (seconds, on this laptop: only the stats are older than the roster), Open
//   anything else       Set up the court (until the court is marked) · Send to Colab · Open (when some results exist)
function actionsFor(row) {
  const parts = [];
  if (row.action === 'open') parts.push(gameLink(row, 'Open'));
  else if (row.action === 'progress') parts.push(gameLink(row, 'Progress'));
  else if (row.roster_changed) {
    parts.push(el('button', { class: 'btn btn-red btn-sm', type: 'button', onclick: function () { runHere(row, this); } }, 'Redo the stats'));
    parts.push(gameLink(row, 'Open'));
  } else {
    if (!row.court_marked) parts.push(gameLink(row, 'Set up the court', '#court'));
    parts.push(colabButton(row));
    if (row.action === 'carry on' || row.action === 'mark court') parts.push(gameLink(row, 'Open'));
  }
  parts.push(editLink(row));
  return el('div', { class: 'actions' }, parts);
}

// What the court still needs, in one line: "The reference pictures of the court have not been chosen. The court
// landmarks have not been clicked." (the row's court_missing, from the same check the server refuses the send with).
function courtMissingWords(row) {
  return (row.court_missing || []).join(' ') || 'The court is not set up yet.';
}

// "Send to Colab" sends only when the court is set up. Until then the button is greyed and, pressed, says what is
// missing and offers the court set-up instead of sending (the server refuses such a send as well).
function colabButton(row) {
  if (row.court_marked) {
    return el('button', { class: 'btn btn-red btn-sm', type: 'button', onclick: function () { runOnColab(row, this); } }, 'Send to Colab');
  }
  return el('button', { class: 'btn btn-outline btn-sm', type: 'button', title: 'Not ready: ' + courtMissingWords(row),
                        onclick: function () { courtNotReady(row, this); } }, 'Send to Colab');
}

// The court is not set up: in place of the button, the words for what is missing and the "Set up the court" link.
function courtNotReady(row, button) {
  const note = el('span', { class: 'small text-orange' }, [
    'Not sent: ' + courtMissingWords(row) + ' ',
    gameLink(row, 'Set up the court', '#court'), ' first.']);
  button.replaceWith(note);
  toast(gameTitle(row) + ' was not sent: set up the court first.', 'bad');
}

// chip = true draws the words as a coloured chip (the Games page); the Season page shows plain words.
function statusCell(row, chip) {
  const cell = el('td', { class: 'status-cell' });
  // A game back from Colab whose roster changed since is not waiting on Colab: its words say "Roster changed".
  if (row.processed_on === 'colab' && row.status !== 'finished' && row.status !== 'running' && !row.roster_changed) {
    cell.replaceChildren(el('span', { class: 'chip chip-blue' }, 'On Colab'), el('span', { class: 'small muted' }, 'Asking Google Drive...'));
    followColab(row, cell);
    return cell;
  }
  cell.replaceChildren(chip ? el('span', { class: 'chip chip-' + row.chip }, row.status_words) : row.status_words);
  if (row.progress_words) cell.appendChild(el('span', { class: 'small muted' }, row.progress_words));
  return cell;
}

function opponentCell(row) {
  const opponent = row.opponent
    ? (row.opponent_id ? el('a', { href: withParams('team.html', { team: row.opponent_id }) }, row.opponent) : el('span', {}, row.opponent))
    : el('span', { class: 'muted' }, 'no opponent yet · ' + row.stem);
  return el('td', { class: 'strong' }, opponent);
}

// A row of the games table: Date · Opponent · Result · Status · actions. While the game is processed the row
// refreshes itself. chip = true draws the status as a chip.
function gameRow(row, chip) {
  const tr = el('tr', { id: 'row-' + row.stem }, [
    dateCell(row, row.home === true ? ' · home' : row.home === false ? ' · away' : ''),
    opponentCell(row),
    el('td', { class: resultClass(row) }, fmtResult(row)),
    statusCell(row, chip),
    el('td', {}, actionsFor(row))]);
  if (row.running) watchRun(row);
  return tr;
}

// While a game is processed, its row refreshes every few seconds: the job (GET /api/jobs/run_<stem>) says
// whether it is still going, the seasons route gives the row's words. When the run ends the page reloads its data.
function watchRun(row) {
  if (GameRows.watchers[row.stem]) return;
  GameRows.watchers[row.stem] = pollJob('run_' + row.stem, function (info) {
    const old = byId('row-' + row.stem);
    if (!info.running && !info.starting) {
      delete GameRows.watchers[row.stem];
      GameRows.reload().catch(function (problem) { toast(problem.message, 'bad'); });
      return;
    }
    if (info.starting) {
      if (old) old.querySelector('.status-cell').replaceChildren('Starting...');
      return;
    }
    const chip = !!(old && old.querySelector('.status-cell .chip'));
    api(rowPath(row)).then(function (fresh) { if (old && fresh.running) old.replaceWith(gameRow(fresh, chip)); }).catch(function () {});
  }, 3000);
}

/* ---- "Run here": main.py on this laptop, one game at a time ---- */

function gameTitle(row) { return row.opponent ? 'vs ' + row.opponent + ' (' + row.stem + ')' : row.stem; }

async function runHere(row, button) {
  const carryOn = row.action === 'carry on';
  const question = row.roster_changed
    ? 'Redo the stats of ' + gameTitle(row) + ' with the new roster? Every other step is done; this takes seconds.'
    : (carryOn ? 'Carry on processing ' : 'Process ') + gameTitle(row) + ' on this laptop?\n\n' +
    'It takes ' + row.estimate + ' for this video' + (carryOn ? ' from the start; what is finished is kept' : '') +
    '. Keep the laptop plugged in and awake, and the black Hoops Tracker window open. ' +
    'You can stop at any time and carry on later; nothing finished is lost.';
  if (!window.confirm(question)) return;
  button.disabled = true;
  const started = await tryToast(function () { return postJSON('/api/jobs/start', { kind: 'run', video: row.video }); });
  button.disabled = false;
  if (!started) return;
  putJSON('/api/games/' + encodeURIComponent(row.stem) + '/info', { processed_on: 'laptop' }).catch(function () {});
  toast('Started. The row shows how far it is.', 'good');
  // The program takes a moment to start; the row says so, then follows the run.
  const tr = byId('row-' + row.stem);
  if (tr) {
    tr.querySelector('.status-cell').replaceChildren('Starting...');
    tr.querySelectorAll('button').forEach(function (other) { other.disabled = true; });
  }
  watchRun(row);
}

/* ---- "Send to Colab": through the Google Drive folder (the Drive module's routes) ---- */

// What the Drive module answers about a game (GET /api/drive/status/<stem>), with "not connected" picked out.
async function colabStatus(stem) {
  try {
    const reply = await api('/api/drive/status/' + encodeURIComponent(stem));
    if (reply && reply.connected === false) return { not_connected: true, message: reply.message || 'Google Drive is not connected.' };
    return reply || {};
  } catch (problem) {
    if (/not connected/i.test(problem.message)) return { not_connected: true, message: problem.message };
    return { error: true, message: problem.message };
  }
}

function showNotConnected(message) {
  const note = byId('colab-note');
  if (!note) return;
  note.hidden = false;
  note.replaceChildren(message + ' ', el('a', { href: 'settings.html#drive' }, 'Connect Google Drive on the Settings page'), '.');
}

// The chip for what Colab says: "On Colab · 57%", "Done on Colab", "Back from Colab", "Needs the court", "Failed on Colab".
function colabChip(status, state) {
  const far = status.progress && typeof status.progress === 'object' ? status.progress.how_far : null;
  const percent = typeof far === 'number' ? ' · ' + Math.round(far * 100) + '%' : '';
  if (state === 'done') return el('span', { class: 'chip chip-green' }, status.imported ? 'Back from Colab' : 'Done on Colab');
  if (state === 'needs_court') return el('span', { class: 'chip chip-red' }, 'Needs the court');
  if (state === 'failed') return el('span', { class: 'chip chip-red' }, 'Failed on Colab');
  return el('span', { class: 'chip chip-blue' }, 'On Colab' + percent);
}

// The status cell of a game that was sent to Colab: the chip and the Drive module's words, asked again every
// 15 seconds until the results are here or Colab has failed. A finished game's results come back by themselves
// within a minute (the dashboard looks in the Drive folder), or now with "Import now"; the page reads its rows
// again ONCE when they have arrived (the import time changes), never in a loop.
async function followColab(row, cell) {
  const status = await colabStatus(row.stem);
  if (!document.body.contains(cell)) return;
  if (status.not_connected) showNotConnected(status.message);
  const state = String(status.state || '').toLowerCase();
  // The words are orange when Colab's heartbeat has stopped ("Colab seems to have stopped during ... at 10:40") or
  // Colab failed (the stage and the error the worker wrote down); grey otherwise.
  const trouble = status.stale || state === 'failed';
  cell.replaceChildren(colabChip(status, state), el('span', { class: 'small ' + (trouble ? 'text-orange' : 'muted') }, status.message || status.words || 'Sent to Colab'));
  if (state === 'failed' && status.error && status.error.traceback) {
    cell.appendChild(el('details', { class: 'small' }, [el('summary', { class: 'muted' }, 'What Colab printed'), el('pre', { class: 'log' }, status.error.traceback)]));
  }
  if (status.can_import) {
    cell.appendChild(el('button', { class: 'btn btn-outline btn-sm', type: 'button', onclick: function () { importNow(row, this); } }, 'Import now'));
  }
  if (status.imported && GameRows.importSeen[row.stem] !== status.imported) {
    GameRows.importSeen[row.stem] = status.imported;
    GameRows.reload().catch(function () {});
    return;
  }
  const keepAsking = !status.error && !status.not_connected && state !== 'failed' && !status.imported;
  if (keepAsking) setTimeout(function () { if (document.body.contains(cell)) followColab(row, cell); }, 15000);
}

// "Import now": bring a finished game's results back from the Drive folder without waiting for the next look.
async function importNow(row, button) {
  button.disabled = true;
  const reply = await tryToast(function () { return postJSON('/api/drive/import/' + encodeURIComponent(row.stem)); });
  if (!reply) { button.disabled = false; return; }
  toast(reply.message, reply.missing && reply.missing.length ? '' : 'good');
  await GameRows.reload();
}

// Only reached when the row says the court is set up (colabButton); the shared sendGameToColab (app.js) asks the
// question and posts, and the server checks the court again and refuses with plain words if it is not.
async function runOnColab(row, button) {
  button.disabled = true;
  const reply = await sendGameToColab({ stem: row.stem, title: gameTitle(row), court_marked: row.court_marked },
                                      { onNotConnected: showNotConnected });
  button.disabled = false;
  if (reply) await GameRows.reload();
}

/* ---- "Add a game": put a video in a season, name the opponent, the date, the score ---- */

function setHome(value) {
  GameRows.homeChoice = value;
  for (const button of byId('assign-home').querySelectorAll('button')) {
    button.classList.toggle('on', value !== null && String(value) === button.dataset.home);
  }
}

// A video nobody has added as a game yet: no opponent and no season (the "New videos downloaded" card's rule).
function isNewGame(stem) {
  const game = GameRows.allGames && GameRows.allGames.games.find(function (row) { return row.name === stem; });
  return !!game && !game.info.opponent && game.season_id === 'unassigned' && !game.info.test_clip;
}

// The words of the panel: "Add a game" for a new one, the game's name when editing (the Settings page's title row).
function sayPanelTitle(stem, game) {
  const title = byId('add-title'), words = byId('add-words'), save = byId('assign-save');
  const editing = !!(game && !isNewGame(stem));
  if (title) title.textContent = editing ? (game.info.opponent ? 'vs ' + game.info.opponent : stem) + (game.info.date && !game.info.date_is_guess ? ' · ' + fmtDate(game.info.date) : '') : 'Add a game';
  if (words) words.textContent = editing ? 'Change the game\'s details. The video stays the same unless you pick another.'
    : 'Use this only if a game isn\'t picked up automatically. Once added, it goes to Downloads and then straight to Mark the court.';
  if (save) save.textContent = editing ? 'Save the game' : 'Add game and mark the court';
}

function fillFormFrom(stem) {
  const game = GameRows.allGames.games.find(function (row) { return row.name === stem; });
  sayPanelTitle(stem, game);
  if (!game) {
    // No video yet: a blank form; the season is the current one.
    byId('assign-season').value = GameRows.defaultSeason;
    byId('assign-opponent').value = '';
    byId('assign-date').value = '';
    byId('assign-date').placeholder = '';
    byId('assign-us').value = '';
    byId('assign-them').value = '';
    byId('assign-test').checked = false;
    byId('assign-squad').value = '';
    setHome(null);
    return;
  }
  const info = game.info;
  // A downloaded file named <Opponent-Name>_<YYYY-MM-DD> says who and when: used while the coach has typed nothing.
  const guess = GameRows.nameGuesses[stem] || {};
  byId('assign-season').value = info.season_id || GameRows.defaultSeason;
  byId('assign-opponent').value = info.opponent || guess.opponent || '';
  byId('assign-date').value = info.date_is_guess ? (guess.date || '') : (info.date || '');
  byId('assign-date').placeholder = info.date_is_guess && !guess.date ? info.date : '';
  byId('assign-us').value = info.score_us === null ? '' : info.score_us;
  byId('assign-them').value = info.score_them === null ? '' : info.score_them;
  byId('assign-test').checked = !!info.test_clip;
  byId('assign-squad').value = info.squad || '';
  setHome(info.home);
}

// The panel's lists: every video in the clips folder (the unassigned ones first), the seasons, the team names.
async function fillGameList(chosen) {
  GameRows.allGames = await api('/api/games');
  const seasons = await api('/api/seasons');
  const all = GameRows.allGames;
  const select = byId('assign-game');
  const order = function (row) { return row.season_id === 'unassigned' ? 0 : row.season_id === GameRows.defaultSeason ? 1 : 2; };
  const games = all.games.slice().sort(function (a, b) { return order(a) - order(b) || a.name.localeCompare(b.name); });
  select.replaceChildren.apply(select, games.map(function (row) {
    const where = row.season_id === 'unassigned' ? 'not in a season' : 'in ' + seasonName(all.seasons[row.season_id] || row.season_id);
    return el('option', { value: row.name }, row.name + ' · ' + fmtLength(row.seconds) + ' · ' + where + (row.info.opponent ? ' · vs ' + row.info.opponent : ''));
  }));
  if (GameRows.allowNoVideo) select.insertBefore(el('option', { value: '' }, 'No video yet: download it when the game is added'), select.firstChild);
  const seasonBox = byId('assign-season');
  const current = seasons.seasons.find(function (row) { return row.id === seasons.current; });
  if (current && GameRows.defaultSeason === 'unassigned') GameRows.defaultSeason = current.id;
  seasonBox.replaceChildren.apply(seasonBox, seasons.seasons.map(function (row) { return el('option', { value: row.id }, seasonName(row.name)); })
    .concat([el('option', { value: 'unassigned' }, 'No season')]));
  const names = byId('team-names');
  names.replaceChildren.apply(names, Object.keys(all.teams).map(function (id) { return el('option', { value: all.teams[id].name }); }));
  if (!games.length && !GameRows.allowNoVideo) select.appendChild(el('option', { value: '' }, 'No video in the clips folder yet'));
  const known = chosen && games.some(function (row) { return row.name === chosen; });
  select.value = known ? chosen : (GameRows.allowNoVideo ? '' : (games[0] ? games[0].name : ''));
  fillFormFrom(select.value);
}

// Open the panel with a video chosen (or none). options.quiet: fill it without scrolling to it or taking the focus.
async function openAddPanel(stem, options) {
  options = options || {};
  const panel = byId('add-panel');
  panel.hidden = false;
  byId('clips-folder').textContent = GameRows.clipsFolder;
  await tryToast(function () { return fillGameList(stem); });
  if (options.quiet) return;
  panel.scrollIntoView({ behavior: 'smooth', block: 'start' });
  byId('assign-opponent').focus();
}

async function saveAssignment(event) {
  event.preventDefault();
  const stem = byId('assign-game').value;
  if (!stem && !GameRows.allowNoVideo) { toast('There is no video to add yet: copy one into the clips folder and press Refresh.', 'bad'); return; }
  const button = byId('assign-save');
  button.disabled = true;
  // The one add-game call: saves the game's info (or puts the game on the schedule when it has no video yet) and
  // starts its download that moment. The server says whether this was a new game and where to go next.
  const reply = await tryToast(function () {
    return postJSON('/api/pipeline/add', {
      stem: stem,
      season_id: byId('assign-season').value,
      opponent: byId('assign-opponent').value.trim(),
      date: byId('assign-date').value,
      home: GameRows.homeChoice,
      score_us: byId('assign-us').value.trim(),
      score_them: byId('assign-them').value.trim(),
      test_clip: byId('assign-test').checked,
      squad: byId('assign-squad').value,
    });
  });
  button.disabled = false;
  if (!reply) return;
  const where = byId('assign-season').value;
  if (GameRows.afterSave) { GameRows.afterSave(where, reply.stem, reply); return; }
  if (!reply.video) {
    // No video yet: the download has started (or waits for the nightly one). Home shows it coming in.
    const download = reply.download || {};
    toast('Added. ' + (download.state === 'waiting' ? download.message + '.' : 'The video is being downloaded.'), 'good');
    location.href = 'home.html';
    return;
  }
  // A game added just now goes straight to its next step: the game page's checklist, at "Mark the court" (the
  // court card). An edit of a game that was already added stays here.
  if (reply.new_game) { location.href = reply.next || (withParams('game.html', { game: reply.stem }) + '#court'); return; }
  toast('Saved: ' + reply.stem + (where === 'unassigned' ? ' (in no season)' : '') + '.', 'good');
  await GameRows.reload();
}

// The panel's own buttons; the page wires its "Add a game" button to openAddPanel() itself.
function wireAddPanel() {
  const close = byId('add-close');
  if (close && close.tagName === 'BUTTON') close.addEventListener('click', function () { byId('add-panel').hidden = true; });
  // Refresh reads the clips folder now (and links a nightly file to its scheduled game), then lists the videos again.
  byId('add-refresh').addEventListener('click', function () {
    tryToast(async function () {
      await postJSON('/api/pipeline/clips/refresh');
      return fillGameList(byId('assign-game').value);
    }).then(function () { toast('The clips folder was read again.', ''); });
  });
  byId('assign-game').addEventListener('change', function () { fillFormFrom(byId('assign-game').value); });
  byId('assign-home').addEventListener('click', function (event) {
    const button = event.target.closest('button');
    if (button) setHome(button.dataset.home === 'true');
  });
  byId('assign-form').addEventListener('submit', saveAssignment);
}
