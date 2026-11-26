/* The Games library of Processing & training: every game video, grouped by season, with where each one is in
   the five steps and what to do next. Data: GET /api/process/games. A game whose court is marked and is waiting
   to go gets the one "Send to Colab" button (sendGameToColab in app.js, the same as the game page's); "Continue"
   opens Process a game with the game picked; "+ Add a game" and Edit use the shared panel in game_rows.js.
   Above the seasons, "New videos downloaded" lists the videos that are not added as a game yet (reply.new_videos). */

let reply = null;
let filter = 'all';
let searchText = (urlParam('q') || '').toLowerCase();

renderSidebar('games');

function matches(row) {
  if (filter === 'mine' && (row.done || row.step === 5)) return false;
  if (filter === 'done' && !row.done) return false;
  if (!searchText) return true;
  return [row.opponent, row.stem, row.title, row.date, row.where].join(' ').toLowerCase().indexOf(searchText) >= 0;
}

// The row is at step 3 with the court marked: the same rule Process a game lights its "Send to Colab" button with.
function readyToSend(row) {
  const drive = row.drive || {};
  return row.step === 3 && row.court_marked && drive.connected !== false && drive.state !== 'copying';
}

async function sendRow(row, button) {
  button.disabled = true;
  const reply = await sendGameToColab({ stem: row.stem, title: row.title, court_marked: row.court_marked });
  button.disabled = false;
  if (reply) await load();
}

function actions(row) {
  const parts = [];
  if (row.done) parts.push(el('a', { class: 'btn btn-outline btn-sm', href: withParams('game.html', { game: row.stem }) }, 'Open stats →'));
  else if (readyToSend(row)) {
    parts.push(el('button', { class: 'btn btn-red btn-sm', type: 'button', onclick: function () { sendRow(row, this); } }, 'Send to Colab'));
    parts.push(el('a', { href: withParams('process.html', { game: row.stem }), class: 'small' }, 'Steps'));
  } else parts.push(el('a', { class: 'btn btn-yellow btn-sm', href: withParams('process.html', { game: row.stem }) }, 'Continue →'));
  if (row.running) parts.push(el('span', { class: 'small muted' }, 'processing'));
  else parts.push(el('a', { href: '#', class: 'small', onclick: function (event) { event.preventDefault(); openAddPanel(row.stem); } }, 'Edit'));
  return el('div', { class: 'actions' }, parts);
}

// The orange line under "Where it is": Colab's heartbeat has stopped ("Colab seems to have stopped during ... at
// 10:40 - open Colab and press Run all again"), or Colab failed (the stage and the error the worker wrote down).
function colabTrouble(row) {
  const drive = row.drive || {};
  if (drive.stale) return el('div', { class: 'small text-orange' }, drive.message || 'No word from Colab for a while');
  if (drive.state === 'failed') return el('div', { class: 'small text-orange' }, drive.message || 'Colab stopped with an error.');
  return null;
}

function gameRowLine(row) {
  const where = el('td', {}, [row.where, colabTrouble(row)]);
  return el('tr', { id: 'row-' + row.stem }, [
    el('td', {}, row.title),
    el('td', { class: row.date_is_guess ? 'muted' : null }, fmtDate(row.date)),
    el('td', { class: 'muted' }, row.length_words + ' · ' + row.size_words),
    where,
    el('td', {}, actions(row))]);
}

function groupCard(group, rows) {
  const title = el('h2', { class: 'card-title' }, [seasonName(group.name), group.current ? el('span', { class: 'chip chip-green', style: 'margin-left: 10px' }, 'Current') : null]);
  const table = el('table', { class: 'table', style: 'width: 100%' }, [
    el('thead', {}, el('tr', {}, [el('th', {}, 'Game'), el('th', {}, 'Date'), el('th', {}, 'Video'), el('th', {}, 'Where it is'), el('th', {}, '')])),
    el('tbody', {}, rows.map(gameRowLine))]);
  return el('section', { class: 'card', id: 'group-' + group.id }, [
    el('div', { class: 'card-head' }, [title, el('span', { class: 'card-note' }, plural(rows.length, 'game'))]),
    rows.length ? el('div', { class: 'table-wrap' }, table) : el('div', { class: 'hint' }, 'No games here yet.')]);
}

// "New videos downloaded": the videos in the clips folder that are not added as a game yet (reply.new_videos,
// newest first). "Add this game" opens the one Add a game panel with the video chosen; the opponent and date the
// file's name says (Crossroads-Christian_2026-11-17.mp4) are filled in by the panel (GameRows.nameGuesses).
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
      el('button', { class: 'btn btn-yellow btn-sm', type: 'button', onclick: function () { openAddPanel(item.stem); } }, 'Add this game')))]);
}

function showNewVideos() {
  const card = byId('new-videos');
  const items = reply.new_videos || [];
  GameRows.nameGuesses = {};
  items.forEach(function (item) { GameRows.nameGuesses[item.stem] = { opponent: item.opponent_guess, date: item.date_guess }; });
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

function showGroups() {
  showNewVideos();
  const holder = byId('season-groups');
  holder.replaceChildren();
  let shown = 0;
  reply.groups.forEach(function (group) {
    const rows = group.games.filter(matches);
    shown += rows.length;
    if (rows.length || (filter === 'all' && !searchText)) holder.appendChild(groupCard(group, rows));
  });
  if (!reply.games_total) {
    holder.appendChild(el('div', { class: 'callout callout-grey' }, 'No game video yet. The nightly download puts them in the clips folder; press "+ Add a game" to see where that is.'));
  } else if (!shown) {
    holder.appendChild(el('div', { class: 'hint' }, filter === 'mine' ? 'Nothing needs you right now.' : filter === 'done' ? 'No game has results yet.' : 'No game matches "' + searchText + '".'));
  }
  byId('games-line').textContent = 'Every game video you have added. ' + plural(reply.games_total, 'game') + ' · ' + plural(reply.seasons_total, 'season') + '.' + (reply.busy ? ' ' + reply.busy : '');
  // Videos one folder down (clips\2025-2026\game1.mp4) are listed like the others; one with the same name as a
  // video in the clips folder itself is left out, and this says so.
  const clipsNote = byId('clips-note');
  const warnings = reply.clips_warnings || [];
  clipsNote.hidden = !warnings.length;
  clipsNote.replaceChildren(...warnings.map(function (words) { return el('div', {}, words); }));
  const wanted = urlParam('game');
  const row = wanted && byId('row-' + wanted);
  if (row) { row.classList.add('hilite'); row.scrollIntoView({ block: 'center' }); }
}

async function load() {
  reply = await api('/api/process/games');
  GameRows.clipsFolder = reply.clips_folder;
  const current = reply.groups.find(function (group) { return group.current; });
  GameRows.defaultSeason = current ? current.id : 'unassigned';
  showGroups();
  if (reply.groups.some(function (group) { return group.games.some(function (row) { return row.running || row.step === 5; }); })) {
    setTimeout(function () { load().catch(function () {}); }, 30000);
  }
}

GameRows.reload = load;
wireAddPanel();
byId('add-game').addEventListener('click', function () { openAddPanel(urlParam('game')); });
byId('refresh').addEventListener('click', function () { tryToast(load); });
byId('chips').addEventListener('click', function (event) {
  const button = event.target.closest('button[data-filter]');
  if (!button) return;
  filter = button.dataset.filter;
  for (const each of byId('chips').children) each.classList.toggle('on', each === button);
  showGroups();
});
load().catch(function (problem) {
  toast(problem.message, 'bad');
  byId('season-groups').replaceChildren(el('div', { class: 'callout callout-red' }, problem.message));
});
if (location.hash === '#add' || location.hash === '#edit') openAddPanel(urlParam('game'));
