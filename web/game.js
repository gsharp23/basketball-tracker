/* The Pipeline tab of a game (?game=<name>): processing only. The head (score, opponent, our colour), the six
   steps, what to do now and Colab's check-in by stage (game_pipeline.js), Check detections, the processing card and
   the court set-up. The video, the live court, the score tiles, the players and the heat map left this page: the
   game's numbers are its Game Stats tab. Its API is src/api_game.py; the shared pieces are in src/dash_api.py. */

renderHeader('game');

let current = null;        // {video, name, game} from currentGame()
let summary = null;        // GET /api/game/<stem>/summary
let brand = {};            // GET /api/branding (the mascot goes in the title)
let stopWatching = null, stopPageWatch = null, wasRunning = false, courtOpened = false;
let courtReady = false;    // GET /api/game/<stem>/court says the court is marked (the Send to Colab question depends on it)
let checklist = null;      // GET /api/process/game/<stem>: the five steps and where the game is (see the checklist below)
let checklistTimer = null;
let film = null;           // GET /api/training/film/<stem>: a training video (its name, level, where it is), else null

function enc(text) { return encodeURIComponent(text); }
function slug(text) { return String(text || '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, ''); }
function ourTeam() { return summary && summary.teams.our_team; }
function theirTeam() { return summary && summary.teams.their_team; }

/* ================================ start ================================ */

// A game on the schedule with no video yet (its address is the name its download will have): the same page, its
// six steps and what to do now (game_pipeline.js reads GET /api/pipeline/<stem>, which knows scheduled games), its
// tabs; the court, detections and processing cards wait for the video.
async function scheduledOnly(stem) {
  const listed = await api('/api/games');
  if (listed.games.some(function (game) { return game.name === stem; })) return null;
  try { return await api('/api/pipeline/' + enc(stem)); } catch (problem) { return null; }
}

/* ================================ a training video: its own head, no teams and no score ================================ */

// Training Film (the Model Training Games folder on Google Drive): the same six steps, but the head says the
// video's name, its date and its level. The process matters here, not the teams.
async function loadFilm(stem) {
  try { film = (await api('/api/training/film/' + enc(stem))).film; } catch (problem) { film = null; }
  return film;
}

function filmLevelPicker() {
  const holder = el('span', { class: 'film-level', role: 'group', 'aria-label': 'Level' });
  ['Varsity', 'MS', 'Other'].forEach(function (level) {
    holder.appendChild(el('button', { type: 'button', class: film.level === level ? 'on' : null, onclick: async function () {
      const saved = await tryToast(function () { return putJSON('/api/training/film/' + enc(film.stem), { level: level }); });
      if (!saved) return;
      film = saved.film;
      toast('Level saved: ' + level + '.', 'good');
      showFilmHead();
    } }, level));
  });
  return holder;
}

function showFilmHead(extra) {
  const back = byId('back-link');
  back.textContent = '← Training Film';
  back.href = 'random.html';
  byId('game-title').textContent = film.name;
  document.title = film.name + ' · Training Film · Hoops Tracker';
  const facts = [film.date ? fmtDate(film.date) : '', film.bytes ? fmtBytes(film.bytes) : ''].concat(extra || []).filter(Boolean);
  const line = [facts.join(' · '), facts.length ? ' · ' : '', 'Level ', filmLevelPicker(), ' · ',
    el('a', { href: '#', onclick: function (event) { event.preventDefault(); byId('film-name').value = film.name; openForm('film-form', 'film-name'); } }, 'Rename')];
  byId('game-line').replaceChildren.apply(byId('game-line'), line);
  byId('provisional').hidden = !(summary && summary.stand_in_court);
}

async function saveFilmName(event) {
  event.preventDefault();
  const name = byId('film-name').value.trim();
  if (!name) { toast('Type a name first.', 'bad'); return; }
  const saved = await tryToast(function () { return putJSON('/api/training/film/' + enc(film.stem), { name: name }); });
  if (!saved) return;
  film = saved.film;
  closeForms();
  toast('Renamed.', 'good');
  showFilmHead(filmFacts());
  const sideFilm = document.getElementById('side-film');        // the menu's Training Film list (app.js): the new name
  if (sideFilm) fillSideFilm(sideFilm, film.stem);
}

// What the head's line says about a training video that is on this computer: its length and where it was processed.
function filmFacts() {
  if (!summary) return [film.on_drive ? 'In Model Training Games on Google Drive' : ''];
  const facts = [fmtLength(summary.seconds)];
  if (summary.info.processed_on) facts.push('processed on ' + (summary.info.processed_on === 'colab' ? 'Colab' : 'the laptop'));
  if (film.on_drive) facts.push('kept in Model Training Games on Google Drive');
  return facts;
}

function showScheduled(stem, game) {
  fillGameTabs(stem, 'pipeline');
  if (film) {
    // On Drive, not on this computer yet: the steps and "what now" (Copy to this computer) show; the rest waits.
    showFilmHead(['In Model Training Games on Google Drive', 'not on this computer yet']);
    ['court', 'detections', 'processing', 'model-card'].forEach(function (id) { byId(id).hidden = true; });
    return;
  }
  api('/api/branding').catch(function () { return {}; }).then(function (branding) {
    const us = (branding && branding.mascot) || 'Us';
    const typed = game.score_us !== null && game.score_us !== undefined && game.score_them !== null && game.score_them !== undefined;
    byId('game-title').textContent = us + (typed ? ' ' + game.score_us + ' · ' + game.score_them + ' ' : ' vs ') + (game.opponent || '?');
  });
  document.title = (game.opponent ? 'vs ' + game.opponent : stem) + ' · Hoops Tracker';
  const where = game.home === true ? 'Home' : game.home === false ? 'Away' : '';
  byId('game-line').textContent = [game.date ? fmtDate(game.date) : '', game.time, where,
    game.video && game.video.scheduled ? 'Not played yet: the video comes after the game' : 'No video yet'].filter(Boolean).join(' · ');
  if (game.season_id) {
    byId('back-link').href = withParams('games.html', { season: game.season_id });
  }
  ['court', 'detections', 'processing', 'model-card'].forEach(function (id) { byId(id).hidden = true; });
}

async function setup() {
  const asked = urlParam('game');
  if (asked) {
    const [waiting] = await Promise.all([scheduledOnly(asked), loadFilm(asked)]);
    if (waiting) { showScheduled(asked, waiting); return; }
  }
  current = await currentGame();
  if (current && !asked) await loadFilm(current.name);
  if (!current) {
    byId('game-title').textContent = 'No game chosen';
    byId('game-line').replaceChildren('Choose a game on the ', el('a', { href: 'games.html' }, 'Games'), ' screen first.');
    document.querySelectorAll('main > .now-grid, #court, #detections, #pipeline-card').forEach(function (part) { part.hidden = true; });
    return;
  }
  fillGameTabs(current.name, 'pipeline');
  const [reply, branding] = await Promise.all([
    api('/api/game/' + enc(current.name) + '/summary'),
    api('/api/branding').catch(function () { return {}; })]);
  summary = reply;
  brand = branding || {};
  showAll();
  fillTeamNames();
  watchProcessing();
  loadCourt();
  loadChecklist();
  loadModelChoice();
}

/* ================================ this game's model ================================ */

// GET /api/pipeline/<stem>/model: the usual model or one of the trained ones, chosen before the game is processed
// (src/game_model.py). Locked once players are being found in it.
async function loadModelChoice() {
  let reply;
  try { reply = await api('/api/pipeline/' + enc(current.name) + '/model'); } catch (problem) { return; }
  drawModelChoice(reply);
}

function drawModelChoice(reply) {
  const pick = byId('model-pick');
  const usual = el('option', { value: '' }, 'The usual model (' + reply.usual.label + ', player_detector.pt on Drive)');
  pick.replaceChildren.apply(pick, [usual].concat(reply.models.map(function (model) {
    return el('option', { value: model.name }, model.label + ' · ' + model.name + (model.on_drive ? '' : ' (goes to Drive when the game is sent)'));
  })));
  pick.value = reply.chosen || '';
  pick.disabled = reply.locked;
  byId('model-note').textContent = reply.locked ? reply.why_locked
    : 'Choose before the game goes to Colab. The usual model file is never replaced, so other games are not affected.';
  byId('model-card').hidden = false;
}

byId('model-pick').addEventListener('change', async function () {
  const pick = this;
  pick.disabled = true;
  const reply = await tryToast(function () { return putJSON('/api/pipeline/' + enc(current.name) + '/model', { model: pick.value }); });
  if (reply) {
    toast(pick.value ? 'This game will be processed with ' + pick.value + '.' : 'This game will use the usual model.', 'good');
    drawModelChoice(reply);
  } else {
    loadModelChoice();
  }
});

// Everything drawn from the summary (again after a change: the score, our team, a finished run).
function showAll() {
  showHead();
  tell('game:summary', summary);
}

// Say that something this page read is here (or changed): game_pipeline.js draws the "what now" panel and the
// Colab check-in from the summary and the checklist, so neither is asked for twice.
function tell(name, detail) { document.dispatchEvent(new CustomEvent(name, { detail: detail })); }

async function reload() {
  summary = await api('/api/game/' + enc(current.name) + '/summary');
  showAll();
}

/* ================================ the head ================================ */

function showHead() {
  const info = summary.info, row = summary.row;
  if (film) { showFilmHead(filmFacts()); return; }
  const back = byId('back-link');
  if (summary.season) {
    back.textContent = '← Games · ' + seasonName(summary.season.name);
    back.href = withParams('games.html', { season: summary.season.id });
  } else if (/(^|\/)training videos\//i.test(current.video || '')) {
    back.textContent = '← Training Film';      // a training video: its game page, same steps, back to its list
    back.href = 'random.html';
  } else {
    back.textContent = '← Games';
    back.href = 'games.html';
  }
  const us = brand.mascot || (summary.season && summary.season.roster.name) || 'Us';
  // The title as the mockup has it: "[MASCOT] 58 · 49 [OPPONENT]" once the score is typed, else "[MASCOT] vs [OPPONENT]";
  // with no opponent yet, the one thing to do is in its place.
  const opponent = summary.opponent
    ? el('a', { href: withParams('team.html', { team: summary.opponent.id }) }, summary.opponent.name)
    : el('a', { href: '#', class: 'name-opponent', onclick: function (event) { event.preventDefault(); openForm('opponent-form', 'opponent-name'); } }, 'Name the opponent');
  const typed = info.score_us !== null && info.score_them !== null;
  byId('game-title').replaceChildren(typed ? us + ' ' + info.score_us + ' · ' + info.score_them + ' ' : us + ' vs ', opponent);
  document.title = (summary.opponent ? 'vs ' + summary.opponent.name : current.name) + ' · Hoops Tracker';

  // One line under the title, with the small links that open the forms.
  const parts = [info.date ? fmtDate(info.date) + (info.date_is_guess ? ' (the file’s date)' : '') : 'Date not set'];
  if (info.home === true) parts.push('Home');
  if (info.home === false) parts.push('Away');
  parts.push(fmtLength(summary.seconds));
  if (info.processed_on) parts.push('processed on ' + (info.processed_on === 'colab' ? 'Colab' : 'the laptop'));
  if (row.points_from === 'tags') parts.push('score from the tagged shots');
  if (summary.ball) parts.push(summary.ball.words);
  const line = [parts.join(' · '), ' · ',
    el('a', { href: '#', onclick: function (event) { event.preventDefault(); openForm('score-form', 'score-us'); } }, typed ? 'Change the final score' : 'Set final score')];
  const labels = summary.teams.labels;
  if (labels.length >= 2) {
    line.push(' · we wear ' + (ourTeam() || '?') + (summary.teams.guessed ? ' (a guess: check it)' : '') + ' · ');
    line.push(el('a', { href: '#', onclick: function (event) { event.preventDefault(); openForm('our-team-row', 'our-team'); } }, 'change'));
  }
  byId('game-line').replaceChildren.apply(byId('game-line'), line);
  byId('score-us').value = typed ? info.score_us : '';
  byId('score-them').value = typed ? info.score_them : '';
  const select = byId('our-team');
  select.replaceChildren.apply(select, labels.map(function (label) { return el('option', { value: label, selected: label === ourTeam() }, label); }));
  byId('opponent-name').value = info.opponent || '';

  byId('provisional').hidden = !summary.stand_in_court;
}

// Show one of the small forms under the title line (the others close) and put the cursor in its first field.
const HEAD_FORMS = ['score-form', 'our-team-row', 'opponent-form', 'film-form'];

function openForm(id, field) {
  HEAD_FORMS.forEach(function (other) { byId(other).hidden = other !== id; });
  byId(field).focus();
}

function closeForms() {
  HEAD_FORMS.forEach(function (id) { byId(id).hidden = true; });
}

async function saveScore(event) {
  event.preventDefault();
  const saved = await tryToast(function () {
    return putJSON('/api/games/' + enc(current.name) + '/info', { score_us: byId('score-us').value, score_them: byId('score-them').value });
  });
  if (!saved) return;
  closeForms();
  toast('Final score saved.', 'good');
  reload().catch(function (problem) { toast(problem.message, 'bad'); });
}

async function chooseOurTeam() {
  const saved = await tryToast(function () {
    return putJSON('/api/games/' + enc(current.name) + '/info', { our_team: byId('our-team').value });
  });
  if (!saved) return;
  closeForms();
  toast('Our team is the ' + saved.our_team + ' team in this game.', 'good');
  reload().catch(function (problem) { toast(problem.message, 'bad'); });
}

// "Name the opponent": a new name makes a team on the Teams screen, as the Games screen's Edit does.
async function saveOpponent(event) {
  event.preventDefault();
  const name = byId('opponent-name').value.trim();
  if (!name) { toast('Type the opponent\'s name first.', 'bad'); return; }
  const saved = await tryToast(function () { return putJSON('/api/games/' + enc(current.name) + '/info', { opponent: name }); });
  if (!saved) return;
  closeForms();
  toast('Saved: vs ' + saved.opponent + '.', 'good');
  reload().catch(function (problem) { toast(problem.message, 'bad'); });
}

// The team names the opponent box offers (the datalist), from the library.
async function fillTeamNames() {
  const all = await api('/api/games').catch(function () { return null; });
  if (!all) return;
  const names = byId('team-names');
  names.replaceChildren.apply(names, Object.keys(all.teams).map(function (id) { return el('option', { value: all.teams[id].name }); }));
}

// What each stage of main.py does, in words (game_pipeline.js reads it too).
const STEP_WORDS = { detect: 'Finding the players', ball: 'Following the ball', court: 'Mapping the court', teams: 'Sorting the players into teams',
                     jerseys: 'Reading the jersey numbers', tactical: 'Drawing the court view', stats: 'Working out the stats' };

function watchProcessing() {
  if (stopWatching) stopWatching();
  stopWatching = pollJob('run_' + current.name, function (info) { showProcessing(info, summary.game.status); }, 2000);
}

function showProcessing(info, status) {
  const card = byId('processing'), progress = info.progress || {};
  const running = info.running || info.starting;
  const broke = info.exit_code !== null && info.exit_code !== undefined && info.exit_code !== 0;
  // A finished game that is not running hides the card: the results speak for themselves.
  card.hidden = !running && status === 'finished' && !broke;
  syncCourtButtons();
  const words = { 'finished': ['chip-green', 'Finished'], 'running': ['chip-blue', 'Running here'],
                  'needs the court marked': ['chip-red', 'Needs the court marked'], 'not started': ['chip-grey', 'Not started'],
                  'stopped part-way': ['chip-dark', 'Stopped part-way'] };
  const which = running ? words.running : (words[status] || ['chip-grey', '']);
  byId('processing-chip').className = 'chip ' + which[0];
  byId('processing-chip').textContent = which[1];
  if (!running) showChecklistChip();        // a game on Colab says so, not "Not started"
  byId('processing-progress').hidden = !running;
  byId('process-stop').hidden = !running;
  const text = byId('processing-text');
  if (running) {
    const step = progress.step ? (STEP_WORDS[progress.step] || progress.step) : 'Starting up';
    const percent = progress.how_far === null || progress.how_far === undefined ? null : Math.round(100 * progress.how_far);
    byId('processing-step').textContent = step;
    byId('processing-left').textContent = progress.left || '';
    byId('processing-bar').style.width = (percent === null ? 3 : Math.max(3, percent)) + '%';
    byId('processing-detail').textContent = (progress.step_count ? 'Step ' + progress.step_number + ' of ' + progress.step_count : 'Getting ready: loading the programs (about half a minute)') +
      (percent === null ? '' : ' · ' + percent + '%') + (progress.detail ? ' · ' + progress.detail : '');
    text.textContent = 'The results appear here when every step is done. You can close this page; the processing goes on while the black Hoops Tracker window is open.';
  } else if (progress.ended === 'court' || status === 'needs the court marked') {
    text.textContent = 'The players, teams and jersey numbers are done. Mark the court below, then press "Send to Colab" in the checklist: the court files go up and Colab finishes the positions and stats.';
  } else if (progress.ended === 'stopped' || status === 'stopped part-way') {
    text.textContent = 'Stopped part-way. What was finished is kept: "Send to Colab" picks it up from there.';
  } else if (summary.game.roster_changed) {
    text.textContent = 'The roster changed after the stats were made. "Redo the stats" on the Games screen redoes only the stats, with the new names, in seconds.';
  } else if (progress.ended === 'finished') {
    text.textContent = 'Every step is done.' + (status === 'finished' ? '' : ' (The files have changed since, so some steps would be done again.)');
    if (status === 'finished') card.hidden = true;
  } else if (broke && info.lines.length) {
    text.textContent = 'The last run broke off: ' + info.lines[info.lines.length - 1];
    byId('processing-log').hidden = false;
  } else {
    text.textContent = status === 'not started'
      ? 'Colab finds the players, sorts them into teams, reads the jersey numbers, maps the court and works out the stats: 3 to 4 hours for a full game. The checklist says what to do next.'
      : 'Press "Send to Colab" in the checklist to run the steps that are not done yet.';
  }
  const flags = byId('processing-flags');
  flags.hidden = !(info.flagged && info.flagged.length);
  flags.textContent = (info.flagged || []).join(' ');
  byId('processing-log').textContent = (info.lines || []).join('\n') || '(nothing printed yet)';
  if (info.error) text.textContent = info.error;
  if (!running && wasRunning) {
    // The run just ended: show the new results and the game's new status.
    wasRunning = false;
    reload().then(function () { watchProcessing(); loadCourt(); }).catch(function (problem) { toast(problem.message, 'bad'); });
  }
  if (running) wasRunning = true;
}

let courtHint = '';

// The court panel's own "Send to Colab" shows only when the processing card above (and its checklist) is hidden,
// that is for a finished game whose court was redone: its court files go to Colab and it redoes the positions and stats.
function syncCourtButtons() {
  const above = !byId('processing').hidden;
  byId('court-colab').hidden = above;
  byId('court-hint').textContent = above ? 'Then press "Send to Colab" in the checklist above.' : courtHint;
}

// The one way a game is processed: the video (once) and the court files go to the Drive folder, and Colab,
// once its notebook is running, does the rest. A game already on Colab sends only the court files.
// The shared sendGameToColab (app.js) asks the question and posts; the server refuses a game whose court is not
// marked, and this page (where the court is marked) is the one that may offer "Send anyway" ({anyway: true}).
async function sendToColab(button) {
  const title = film ? film.name : summary && summary.opponent ? 'vs ' + summary.opponent.name : current.name;
  button.disabled = true;
  const reply = await sendGameToColab({ stem: current.name, title: title, court_marked: courtReady }, { allowAnyway: true, noOpponent: !!film });
  button.disabled = false;
  if (reply) { await reload(); watchProcessing(); loadChecklist(); }
}

/* ================================ the checklist: the five steps of getting the game processed ================================ */

// The words of the checklist, by step number. The server's steps (api_process.steps_of, shared with Process a
// game) are to-do rows ("Mark the court"); here each row says what the state is once it is done.
const CHECKLIST_WORDS = { 1: 'Video found', 2: 'Court marked', 3: 'Sent to Colab', 4: 'Colab running', 5: 'Results back' };

// Read the five steps and draw them. While the copy to Drive or Colab is going, the list reads itself again
// (every 3 seconds during the copy, every 30 seconds while Colab works), as Process a game does.
async function loadChecklist() {
  clearTimeout(checklistTimer);
  const holder = byId('checklist');
  try {
    checklist = await api('/api/process/game/' + enc(current.name));
  } catch (problem) {
    holder.replaceChildren(el('div', { class: 'small text-orange' }, problem.message));
    return;
  }
  holder.replaceChildren.apply(holder, checklist.steps.map(function (step) { return checklistRow(step, checklist.current); }));
  showChecklistChip();
  tell('game:checklist', checklist);
  const copying = checklist.steps[2].state === 'busy';
  const busy = copying || checklist.steps.some(function (step) { return step.state === 'waiting'; });
  if (busy) checklistTimer = setTimeout(function () { loadChecklist().catch(function () {}); }, copying ? 3000 : 30000);
}

// The card's chip for a game that is not running on this laptop: where it is ("Step 5 of 5 · Colab is working · 57%"),
// red when Colab has gone quiet or has failed. Before the checklist is read the laptop's words stay.
function showChecklistChip() {
  if (!checklist || summary.game.status === 'finished') return;
  const drive = checklist.game.drive || {};
  const trouble = drive.stale || drive.state === 'failed' || drive.state === 'copy failed';
  const chip = byId('processing-chip');
  chip.textContent = checklist.where;
  chip.className = 'chip ' + (trouble ? 'chip-red' : checklist.current >= 4 ? 'chip-blue' : 'chip-grey');
}

// What Colab printed when it failed (the traceback the worker wrote into status.json), folded under step 3's
// orange line so the coach can show it to whoever looks into it. Nothing when Colab has not failed.
function colabErrorDetails(step) {
  const error = (checklist && checklist.game && checklist.game.drive && checklist.game.drive.error) || null;
  if (step.number !== 3 || !error || !error.traceback) return null;
  return el('details', { class: 'small' }, [el('summary', { class: 'muted' }, 'What Colab printed'), el('pre', { class: 'log' }, error.traceback)]);
}

// One row: the circle (green when done, red for the next step, grey for later), the words, the status on the
// right with the one button when this is the next step. An orange line carries the step's warning (Colab's
// heartbeat stopped, Colab failed, the copy failed) or why it is locked.
function checklistRow(step, currentNumber) {
  const done = step.state === 'done', next = step.number === currentNumber;
  const circle = el('div', { class: 'step-number' + (done ? ' done' : next ? ' next' : ' later') }, done ? '✓' : String(step.number));
  const text = el('div', { class: 'step-text' }, [
    el('div', { class: 'step-title' }, CHECKLIST_WORDS[step.number] || step.title),
    step.explanation ? el('div', { class: 'small muted' }, step.explanation) : null,
    step.note ? el('div', { class: 'small text-orange' }, step.note) : null,
    step.note ? colabErrorDetails(step) : null,
    !done && next && step.state === 'locked' ? el('div', { class: 'small text-orange' }, step.locked_reason || 'Locked.') : null]);
  const side = el('div', { class: 'step-side' });
  if (done) {
    side.appendChild(el('span', { class: 'text-green' }, 'Done'));
    if (step.done_link) side.appendChild(el('a', { class: 'small', href: step.done_link.href, target: step.done_link.href.indexOf('http') === 0 ? '_blank' : null, rel: 'noopener' }, step.done_link.words));
  } else if (step.state === 'busy') {
    side.appendChild(el('span', { class: 'muted strong' }, step.button || 'Working...'));
  } else if (step.state === 'waiting') {
    side.appendChild(el('span', { class: 'muted strong' }, 'Working'));
  } else if (next && step.state === 'live') {
    side.appendChild(checklistButton(step));
  } else {
    side.appendChild(el('span', { class: 'small muted' }, next ? 'Next' : 'Later'));
  }
  return el('div', { class: 'court-step' }, [circle, text, side]);
}

// The one button of the next step: "Mark the court" (the court card below), "Send to Colab" (the shared action),
// "Open Colab" (the notebook, in a new tab; Run all is pressed there).
function checklistButton(step) {
  const action = step.action || {};
  if (action.kind === 'colab') return el('a', { class: 'btn btn-red btn-sm', href: action.href, target: '_blank', rel: 'noopener' }, step.button);
  if (action.kind === 'link') return el('a', { class: 'btn btn-red btn-sm', href: action.href, onclick: function () { courtOpened = true; loadCourt(); } }, step.button);
  return el('button', { class: 'btn btn-red btn-sm', type: 'button', onclick: function () { sendToColab(this); } }, step.button);
}

async function startProcessing(button) {
  if (!window.confirm('Process this game on this laptop? It takes ' + summary.estimate + '. Keep the laptop plugged in and awake, and the black Hoops Tracker window open. You can stop at any time; nothing finished is lost.')) return;
  button.disabled = true;
  const started = await tryToast(function () { return postJSON('/api/jobs/start', { kind: 'run', video: current.video }); });
  button.disabled = false;
  if (started) { toast('Started.', 'good'); await reload(); watchProcessing(); }
}

async function stopProcessing(button) {
  if (!window.confirm('Stop the processing? What is finished is kept, and "Carry on" continues later.')) return;
  button.disabled = true;
  button.textContent = 'Stopping...';
  await tryToast(function () { return postJSON('/api/jobs/run_' + enc(current.name) + '/stop'); });
  button.disabled = false;
  button.textContent = 'Stop';
  await reload();
  watchProcessing();
}

/* ================================ court set-up (the three click pages) ================================ */

async function loadCourt() {
  let court;
  try {
    court = await api('/api/game/' + enc(current.name) + '/court');
  } catch (problem) {
    byId('court-chip').textContent = problem.message;
    return;
  }
  courtReady = !!court.ready;
  const chip = byId('court-chip');
  chip.className = 'chip ' + (court.ready ? (court.stand_in_court ? 'chip-red' : 'chip-green') : 'chip-grey');
  chip.textContent = court.ready ? (court.stand_in_court ? 'Stand-in clicks' : 'Marked') : 'Not marked yet';
  if (court.open_page) courtOpened = true;
  byId('court-folded').hidden = !court.ready || courtOpened;
  byId('court-body').hidden = court.ready && !courtOpened;
  byId('court-folded-words').textContent = (court.stand_in_court
    ? 'Court marked with stand-in clicks: every position is provisional until you do step 2 yourself.'
    : 'Court marked' + (court.court_source === 'model' ? ', with landmarks the model suggested and you checked' : '') + '. Every position-based number uses it.')
    + (court.ignored !== null && court.ignored !== undefined ? ' Ignored ' + court.ignored.toLocaleString() + ' detections outside the court.' : '');
  byId('court-provisional').hidden = !court.stand_in_court;
  showCamera(court);
  const holder = byId('court-steps');
  holder.replaceChildren();
  court.steps.forEach(function (step) { holder.appendChild(courtStep(step, court)); });
  courtHint = court.ready
    ? 'The court is marked: Colab runs every step, including the positions and the stats.'
    : 'Do steps 1 and 2 first. A game sent now does the long steps on Colab, then waits for the court.';
  syncCourtButtons();
  byId('court-check').hidden = !court.court_check_url;
  byId('court-check-picture').dataset.src = court.court_check_url || '';
  if (court.open_page) watchClickPage(court.open_page.kind);
}

// The camera this game was filmed with, picked before the lines are marked: XbotGo or Veo. Each shows the court's
// lines a little differently, and the words beside the choice say what to watch for when marking. A game with no
// choice yet waits for it (the steps open once it is made); the last game's camera is said, to pick it in one click.
function showCamera(court) {
  const camera = court.camera || { choices: [] };
  const holder = byId('camera-choices');
  holder.replaceChildren.apply(holder, camera.choices.map(function (choice) {
    return el('button', { type: 'button', class: choice.id === camera.camera ? 'on' : null, title: choice.tip, 'aria-pressed': choice.id === camera.camera ? 'true' : 'false',
                          onclick: function () { pickCamera(choice.id, this); } }, choice.name);
  }));
  byId('camera-pick').classList.toggle('todo', !camera.camera);
  const lastName = (camera.choices.find(function (choice) { return choice.id === camera.last; }) || {}).name;
  byId('camera-words').textContent = camera.camera ? camera.tip
    : 'Pick the camera first: XbotGo and Veo show the court\'s lines a little differently.' + (lastName ? ' The last game was filmed with ' + lastName + '.' : '');
}

async function pickCamera(id, button) {
  button.disabled = true;
  const saved = await tryToast(function () { return putJSON('/api/game/' + enc(current.name) + '/camera', { camera: id }); });
  button.disabled = false;
  if (!saved) return;
  toast('Camera saved: ' + (saved.choices.find(function (choice) { return choice.id === id; }) || {}).name + '.', 'good');
  loadCourt();
}

function courtStep(step, court) {
  const side = el('div', { class: 'step-side' });
  const open = court.open_page && court.open_page.kind === step.kind;
  const noCamera = !(court.camera && court.camera.camera);
  const button = el('button', { class: 'btn ' + (step.done ? 'btn-outline' : 'btn-red'), type: 'button', id: 'step-' + step.kind,
                                title: noCamera ? 'Pick the camera (XbotGo or Veo) first' : null,
                                onclick: function () { startClickPage(step, this); } }, step.done ? 'Do it again' : 'Open step ' + step.number);
  button.disabled = !!court.open_page || noCamera;
  side.appendChild(button);
  side.appendChild(el('div', { class: 'small muted', id: 'step-word-' + step.kind },
    open ? 'This page is open now.' : (step.done ? 'Done' : (step.number === 3 ? 'Optional' : 'To do'))));
  if (open) side.appendChild(el('button', { class: 'btn btn-light close-page', type: 'button', onclick: function () { closeClickPage(this); } }, 'Close without saving'));
  const text = el('div', { class: 'step-text' }, el('div', { class: 'step-title' }, step.title));
  if (!step.done) text.appendChild(el('div', { class: 'hint' }, step.guidance));
  if (step.picture_url) text.appendChild(el('a', { class: 'small', href: step.picture_url, target: '_blank', rel: 'noopener' }, 'See the check picture'));
  return el('div', { class: 'court-step' }, [
    el('div', { class: 'step-number' + (step.done ? ' done' : '') }, step.done ? '✓' : String(step.number)), text, side]);
}

async function startClickPage(step, button) {
  button.disabled = true;
  const started = await tryToast(function () { return postJSON('/api/jobs/start', { kind: step.kind, video: current.video }); });
  if (!started) { button.disabled = false; return; }
  byId('step-word-' + step.kind).textContent = 'Starting the page (about 10 seconds)...';
  // The browser allows a new tab only straight after a click: open it now, and send it to the page's address once known.
  const tab = window.open('', '_blank');
  if (tab) tab.document.write('<title>Hoops Tracker</title><p style="font-family: sans-serif; font-size: 18px; padding: 24px">Starting the page, about 10 seconds...</p>');
  watchClickPage(step.kind, tab);
}

async function closeClickPage(button) {
  if (!window.confirm('Close the page without saving? Clicks made on it are lost.')) return;
  button.disabled = true;
  button.textContent = 'Closing...';
  await tryToast(function () { return postJSON('/api/jobs/click_page/stop'); });
}

function watchClickPage(kind, tab) {
  if (stopPageWatch) stopPageWatch();
  let sent = false;
  document.querySelectorAll('#court-steps button:not(.close-page)').forEach(function (button) { button.disabled = true; });
  stopPageWatch = pollJob('click_page', function (info) {
    const word = byId('step-word-' + kind);
    if (info.address && !sent) {
      sent = true;
      if (tab) tab.location = info.address;
    }
    if (info.address && word && !word.querySelector('a')) word.replaceChildren('Open: ', el('a', { href: info.address, target: '_blank', rel: 'noopener' }, info.address));
    if (!info.running && !info.starting) {
      if (tab && !sent) tab.close();
      const last = (info.lines || []).slice(-1)[0] || '';
      if (info.error) toast(info.error, 'bad');
      else if (info.exit_code === 0) toast('The page was closed. Saved.', 'good');
      else if (/without saving|cancelled/i.test(last)) toast('The page was closed without saving. Nothing was changed.', '');
      else toast('The page closed: ' + (last || 'see the step'), 'bad');
      loadCourt();
      loadChecklist().catch(function () {});
      reload().then(watchProcessing).catch(function () {});
    }
  }, 1500);
}

/* ================================ wiring ================================ */

byId('score-cancel').addEventListener('click', closeForms);
byId('score-form').addEventListener('submit', saveScore);
byId('our-team').addEventListener('change', chooseOurTeam);
byId('our-team-cancel').addEventListener('click', closeForms);
byId('opponent-form').addEventListener('submit', saveOpponent);
byId('opponent-cancel').addEventListener('click', closeForms);
byId('film-form').addEventListener('submit', saveFilmName);
byId('film-cancel').addEventListener('click', closeForms);
byId('court-colab').addEventListener('click', function () { sendToColab(this); });
byId('process-stop').addEventListener('click', function () { stopProcessing(this); });
byId('log-toggle').addEventListener('click', function () {
  const log = byId('processing-log');
  log.hidden = !log.hidden;
  this.textContent = log.hidden ? 'Details' : 'Hide the details';
});
byId('court-unfold').addEventListener('click', function () { courtOpened = true; loadCourt(); });
byId('court-check-toggle').addEventListener('click', function () {
  const holder = byId('court-check-holder'), picture = byId('court-check-picture');
  holder.hidden = !holder.hidden;
  if (!holder.hidden && picture.dataset.src && !picture.src) picture.src = picture.dataset.src;
  this.textContent = holder.hidden ? 'Show the court check picture' : 'Hide the court check picture';
});

setup().catch(function (problem) { toast(problem.message, 'bad'); byId('game-line').textContent = problem.message; });
