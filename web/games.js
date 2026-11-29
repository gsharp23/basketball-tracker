/* The full schedule: every game (newest first) with its date, opponent, home or away, result, the six dots, the video
   pill, the status and the jump to its current step, for the chosen season (the sidebar's picker, remembered).
   Data: GET /api/pipeline?season=<id> (the same answer as Home); the rows
   come from sched.js. Above the table, "New videos downloaded" lists the videos in the clips folder that are not a
   game yet; "Add this game" opens Settings > Add a game with that video chosen. The old games.html#add and #edit
   go to Settings too. */

// Adding and editing a game live in Settings now: the old addresses still work.
if (location.hash === '#add' || location.hash === '#edit') {
  location.replace(withParams('settings.html', { game: urlParam('game') }) + '#add-game');
}

renderSidebar('games');

let reply = null;
let filter = 'all';
let searchText = (urlParam('q') || '').toLowerCase();

// The filter chips group the games by their status label; "Stats ready" is every finished game.
const FILTERS = [['all', 'All'], ['Downloading', 'Downloading'], ['Waiting on video', 'Waiting on video'], ['Needs court', 'Needs court'],
                 ['Send to Colab', 'Send to Colab'], ['On Colab', 'On Colab'], ['Needs detection check', 'Check detections'],
                 ['Shots to review', 'Shots to review'], ['Stats ready', 'Stats ready']];

function matches(game) {
  if (filter !== 'all' && game.status_label !== filter && !(filter === 'On Colab' && game.status_label === 'Colab stopped')) return false;
  if (!searchText) return true;
  return [game.opponent, game.stem, game.title, game.date, game.status_label, game.season_name].join(' ').toLowerCase().indexOf(searchText) >= 0;
}

function setCard(index, value, line) {
  const card = byId('sum-cards').children[index];
  card.querySelector('.sum-value').textContent = value;
  card.querySelector('.sum-line').textContent = line || '';
}

function showCards() {
  const summary = reply.summary, season = summary.season;
  setCard(0, season.record || '0–0', plural(season.games, 'game') + (season.games ? ' on the schedule' : ''));
  const points = season.points || { for: 0, against: 0, games: 0 };
  setCard(1, points.games ? points.for + '–' + points.against : '—',
          points.games ? ((points.for - points.against) / points.games >= 0 ? '+' : '') + ((points.for - points.against) / points.games).toFixed(1) + ' per game' : 'No final score typed yet');
  setCard(2, String(summary.pipeline.count), summary.pipeline.words || 'Nothing waiting');
  const incoming = reply.games.filter(function (game) { return game.video.active; });
  const waiting = reply.games.filter(function (game) { return game.video.state === 'waiting' || game.video.state === 'queued'; });
  if (incoming.length) {
    const first = incoming[0];
    setCard(3, String(incoming.length), (first.opponent || first.pending_stem || first.stem) + (first.video.percent !== null && first.video.percent !== undefined ? ' · ' + Math.round(first.video.percent) + '%' : ''));
  } else if (waiting.length) {
    setCard(3, String(waiting.length), 'waiting for the nightly download');
  } else {
    setCard(3, '0', 'Nothing downloading');
  }
}

function showChips() {
  const holder = byId('chips');
  holder.replaceChildren();
  FILTERS.forEach(function (pair) {
    const count = pair[0] === 'all' ? reply.games.length
      : reply.games.filter(function (game) { return game.status_label === pair[0] || (pair[0] === 'On Colab' && game.status_label === 'Colab stopped'); }).length;
    if (!count && pair[0] !== 'all') return;
    holder.appendChild(el('button', { type: 'button', 'data-filter': pair[0], class: filter === pair[0] ? 'on' : null }, pair[1] + ' ' + count));
  });
}

// "New videos downloaded": the videos in the clips folder that are not added as a game yet (reply.new_videos,
// newest first). "Add this game" opens Settings > Add a game with the video chosen; the opponent and date the
// file's name says (Crossroads-Christian_2026-11-17.mp4) are filled in there.
function newVideoLine(item) {
  const name = item.video.replace(/^clips\//, '');
  const guess = item.opponent_guess
    ? el('span', {}, 'vs ' + item.opponent_guess + (item.date_guess ? ' · ' + fmtDate(item.date_guess) : ''))
    : el('span', { class: 'muted' }, 'The name does not say the opponent and date: type them.');
  return el('tr', { id: 'new-' + item.stem }, [
    el('td', {}, [el('div', {}, name), item.added_words ? el('div', { class: 'small muted' }, 'downloaded ' + item.added_words) : null]),
    el('td', {}, guess),
    el('td', { class: 'muted' }, item.length_words + ' · ' + item.size_words),
    el('td', {}, el('div', { class: 'actions' },
      el('a', { class: 'btn btn-red btn-sm', href: withParams('settings.html', { game: item.stem }) + '#add-game' }, 'Add this game')))]);
}

function showNewVideos() {
  const card = byId('new-videos');
  const items = reply.new_videos || [];
  card.hidden = !items.length;
  if (!items.length) { card.replaceChildren(); return; }
  const table = el('table', { class: 'table', style: 'width: 100%' }, [
    el('thead', {}, el('tr', {}, [el('th', {}, 'Video file'), el('th', {}, 'What the name says'), el('th', {}, 'Video'), el('th', {}, '')])),
    el('tbody', {}, items.map(newVideoLine))]);
  card.replaceChildren(
    el('div', { class: 'card-head' }, [
      el('h2', { class: 'card-title' }, 'New videos downloaded'),
      el('span', { class: 'card-note' }, plural(items.length, 'video') + ' not added as a game yet')]),
    el('div', { class: 'note' }, 'These are in the clips folder (the nightly download, or one you saved there) but have no game yet. Press "Add this game", check the opponent and date, save, and the game page takes you to the court step.'),
    el('div', { class: 'table-wrap' }, table));
}

function showRows() {
  const body = byId('schedule-rows');
  body.replaceChildren();
  const shown = reply.games.filter(matches);
  shown.forEach(function (game) {
    const row = schedRow(game, false);
    // The full schedule puts the date first, as the design draws it.
    row.insertBefore(row.children[1], row.children[0]);
    row.querySelector('td.opp').appendChild(el('span', { class: 'small' }, game.stem
      ? el('a', { class: 'muted', href: withParams('settings.html', { game: game.stem }) + '#add-game' }, 'Edit') : null));
    body.appendChild(row);
  });
  if (!reply.games.length && !reply.games_total) {
    body.appendChild(el('tr', {}, el('td', { colspan: 8, class: 'hint' }, ['No game yet. The nightly download puts the videos in the clips folder; or ', el('a', { href: 'settings.html#add-game' }, 'add a game'), ' in Settings.'])));
  } else if (!shown.length && !searchText && filter === 'all') {
    body.appendChild(el('tr', {}, el('td', { colspan: 8, class: 'hint' }, 'No game in this season. Pick another season above or in the sidebar.')));
  } else if (!shown.length) {
    body.appendChild(el('tr', {}, el('td', { colspan: 8, class: 'hint' }, searchText ? 'No game matches "' + searchText + '".' : 'No game in this group.')));
  }
  const wanted = urlParam('game');
  const row = wanted && byId('sched-' + wanted);
  if (row) { row.classList.add('hilite'); row.scrollIntoView({ block: 'center' }); }
}

// The videos hidden because they are a second copy of another game (kept on disk).
function showDuplicates() {
  const note = byId('dup-note');
  const items = reply.duplicates || [];
  note.hidden = !items.length;
  note.replaceChildren(...(items.length ? [el('span', {}, 'Hidden as copies of another game (the videos are kept): ')].concat(items.map(function (item, index) {
    return el('span', {}, (index ? ' · ' : '') + item.stem + ' = ' + item.duplicate_of);
  })) : []));
}

async function showSeasonPick(season) {
  const holder = byId('games-season');
  if (!holder || holder.dataset.done) return;
  holder.dataset.done = '1';
  holder.replaceChildren(seasonSelect(await seasonChoices(), season, { id: 'games-season-pick' }));
}

onSeasonPicked(function () { filter = 'all'; load().catch(function (problem) { toast(problem.message, 'bad'); }); });

async function load() {
  const season = await pickedSeason();
  reply = await api('/api/pipeline?season=' + encodeURIComponent(season));
  showSeasonPick(season).catch(function () {});
  showDuplicates();
  const brand = await api('/api/branding').catch(function () { return {}; });
  const who = [brand.school_name, brand.mascot].filter(Boolean).join(' ') || TEAM_WORDS;
  byId('games-line').textContent = who + (reply.summary.season.name ? ' · Season ' + seasonName(reply.summary.season.name) : '') + ' · ' + plural(reply.games.length, 'game');
  showCards();
  showChips();
  showNewVideos();
  showRows();
  const clipsNote = byId('clips-note');
  const warnings = reply.clips_warnings || [];
  clipsNote.hidden = !warnings.length;
  clipsNote.replaceChildren(...warnings.map(function (words) { return el('div', {}, words); }));
  Sched.watchDownloads(reply, function () { load().catch(function () {}); });
  if (reply.games.some(function (game) { return (game.drive || {}).state === 'running' || (game.drive || {}).state === 'copying'; })) {
    setTimeout(function () { load().catch(function () {}); }, 30000);
  }
}

byId('refresh').addEventListener('click', function () { tryToast(load); });
byId('chips').addEventListener('click', function (event) {
  const button = event.target.closest('button[data-filter]');
  if (!button) return;
  filter = button.dataset.filter;
  showChips();
  showRows();
});
load().catch(function (problem) {
  toast(problem.message, 'bad');
  byId('schedule-rows').replaceChildren(el('tr', {}, el('td', { colspan: 8, class: 'callout callout-red' }, problem.message)));
});
