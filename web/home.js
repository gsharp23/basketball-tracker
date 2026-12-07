/* Home as the design draws it: the season's six numbers, the roster with each player's season totals beside the
   picked player's shot chart, and the season schedule with its month chips.
   Data: GET /api/seasons/<id>/players (the roster, each player's season numbers, the folded shot marks with the
   shooter's number, and the numbers the AI read that no roster player explains), GET /api/seasons/<id>/summary (the
   team's record and per-game numbers; only finished games count) and GET /api/pipeline?season=<id> (the schedule).
   Saving the roster: PUT /api/seasons/<id> {roster: {name, players {number: name}, squads, merges}} — the team name,
   squads and merges are sent back as they were, so editing numbers and names never loses them.
   The season is picked in the menu. Numbers that are not known show "—": nothing here is made up. */

renderSidebar('home');

const home = { season: null, players: null, summary: null, picked: '', editing: false, rows: [], month: 'all', schedule: [] };

function rosterNumbers() {
  return Object.keys(home.players.roster.players || {}).sort(function (a, b) { return Number(a) - Number(b); });
}

function statsOf(number) {
  return (home.players.players || []).find(function (player) { return player.number === number; }) || null;
}

function shown(value) { return value === null || value === undefined || value === '' ? '—' : String(value); }
// {made: 5, tried: 11} -> '5–11'; '—' when nothing was tried
function madeDash(pair) { return pair && pair.tried ? pair.made + '–' + pair.tried : '—'; }

// ---- the six season numbers ----

function kpi(label, value, sub, red) {
  return el('div', { class: 'hm-kpi' }, [el('span', { class: 'hm-kpi-label' }, label),
    el('span', { class: 'hm-kpi-value' + (red ? ' red' : '') }, value), el('span', { class: 'hm-kpi-sub' }, sub || '')]);
}

function showTeam() {
  const s = home.summary;
  const holder = byId('team-tiles');
  if (!s) { holder.replaceChildren(el('div', { class: 'hm-empty' }, 'No season numbers yet.')); return; }
  const games = s.points_by_game || [];
  const scored = games.filter(function (game) { return game.us !== null && game.us !== undefined; });
  const total = function (key) { return scored.reduce(function (sum, game) { return sum + (Number(game[key]) || 0); }, 0); };
  const pct = function (pair) { return pair && pair.tried ? (Math.round(1000 * pair.made / pair.tried) / 10).toFixed(1) + '%' : '—'; };
  const of = function (pair) { return pair && pair.tried ? pair.made + ' of ' + pair.tried : 'no shots tagged'; };
  holder.replaceChildren(
    kpi('Record', s.record && s.record.text ? s.record.text : '—', plural(scored.length, 'game') + ' with a score', true),
    kpi('Points a game', shown(s.points_per_game), scored.length ? total('us') + ' total' : ''),
    kpi('Allowed a game', shown(s.allowed_per_game), scored.length ? total('them') + ' total' : ''),
    kpi('Field goals', pct(s.field_goals), of(s.field_goals)),
    kpi('Threes', pct(s.threes), of(s.threes)),
    kpi('Free throws', pct(s.free_throws), of(s.free_throws)));
  const drafts = (s.drafts || []).length;
  byId('season-stats-note').textContent = plural(s.games_count || 0, 'game') + ' counted · ' + seasonName(home.players.season.name) +
    (drafts ? ' · ' + plural(drafts, 'game') + ' left out until ' + (drafts === 1 ? 'its' : 'their') + ' AI Review flags are resolved' : '') +
    (s.provisional ? ' · some shot spots are rough (stand-in court)' : '');
}

// ---- the roster: a table of season totals (click a row) and the edit rows ----

const ROSTER_HEAD = ['#', 'Player', 'GP', 'PTS', 'PPG', 'FG', '3P', 'FT'];

function rosterRow(number) {
  const name = home.players.roster.players[number];
  const p = statsOf(number) || {};
  const played = p.games || 0;
  const on = home.picked === number;
  return el('button', { type: 'button', class: 'hm-roster-row' + (on ? ' on' : ''), 'aria-pressed': on ? 'true' : 'false',
                        title: 'Show where ' + (name || 'number ' + number) + ' scored', onclick: function () { pickPlayer(number); } }, [
    el('span', { class: 'hm-num' }, number), el('span', { class: 'hm-name' }, name || el('span', { class: 'muted' }, 'No name')),
    el('span', { class: 'r dim' }, String(played)), el('span', { class: 'r strong' }, played ? String(p.points || 0) : '—'),
    el('span', { class: 'r dim' }, played ? shown(p.points_per_game) : '—'), el('span', { class: 'r' }, madeDash(p.field_goals)),
    el('span', { class: 'r' }, madeDash(p.threes)), el('span', { class: 'r' }, madeDash(p.free_throws))]);
}

function editRow(number, name) {
  const row = el('div', { class: 'hm-edit-row' }, [
    el('input', { class: 'hm-edit-num roster-no-input', type: 'text', inputmode: 'numeric', maxlength: 3, placeholder: '#', value: number || '', 'aria-label': 'Jersey number' }),
    el('input', { class: 'hm-edit-name roster-name-input', type: 'text', maxlength: 40, placeholder: 'Player name', value: name || '', 'aria-label': 'Player name' })]);
  row.appendChild(el('button', { class: 'hm-edit-remove', type: 'button', 'aria-label': 'Take this player off', onclick: function () { row.remove(); } }, '×'));
  return row;
}

function showRoster() {
  const grid = byId('roster-grid');
  const numbers = rosterNumbers();
  byId('roster-count').textContent = plural(numbers.length, 'player') + ' · season totals';
  if (home.editing) {
    const rows = numbers.map(function (number) { return editRow(number, home.players.roster.players[number]); });
    if (!rows.length) for (let i = 0; i < 12; i++) rows.push(editRow('', ''));
    grid.replaceChildren(el('div', { class: 'hm-edit-list', id: 'roster-edit-list' }, rows));
    const first = grid.querySelector('input'); if (first) first.focus();
  } else if (!numbers.length) {
    grid.replaceChildren(el('div', { class: 'hm-empty' }, 'No players yet. Press Edit roster to type the jersey numbers and names.'));
  } else {
    grid.replaceChildren(el('div', { class: 'hm-roster-row hm-roster-head', 'aria-hidden': 'true' },
                            ROSTER_HEAD.map(function (words, i) { return el('span', { class: i > 1 ? 'r' : null }, words); })),
                         el('div', {}, numbers.map(rosterRow)));
  }
  byId('roster-edit').hidden = home.editing;
  byId('roster-edit-buttons').hidden = !home.editing;
}

// The numbers the AI read that no roster player explains: "#23 · 2 games". The coach adds them to the roster
// (or ignores them); merging a misread number into a player stays on the Players page.
function showFlags() {
  const flags = (home.players.unmatched || []).filter(function (player) { return player.games; });
  const box = byId('roster-flags');
  box.hidden = !flags.length;
  if (!flags.length) { box.replaceChildren(); return; }
  box.replaceChildren(el('b', {}, plural(flags.length, 'number') + ' the AI read ' + (flags.length === 1 ? 'is' : 'are') + ' not on the roster: '),
    flags.map(function (player) { return '#' + player.number + ' (' + plural(player.games, 'game') + ')'; }).join(', ') + '. ',
    'Add them in Edit roster, or ', el('a', { href: withParams('players.html', { season: home.season }) }, 'match them to a player'), '.');
}

function readRoster() {
  const players = {};
  const problems = [];
  byId('roster-grid').querySelectorAll('.hm-edit-row').forEach(function (row) {
    const number = row.querySelector('.hm-edit-num').value.trim().replace(/^#/, '');
    const name = row.querySelector('.hm-edit-name').value.trim();
    if (!number && !name) return;
    if (!/^\d{1,3}$/.test(number)) { problems.push(name ? name + ' needs a jersey number (digits only).' : '"' + number + '" is not a jersey number.'); return; }
    if (players[number] !== undefined) { problems.push('Number ' + number + ' is listed twice.'); return; }
    players[number] = name;
  });
  return { players: players, problem: problems[0] || '' };
}

async function saveRoster() {
  const read = readRoster();
  if (read.problem) { toast(read.problem, 'bad'); return; }
  const old = home.players.roster;
  const roster = { name: old.name || '', players: read.players, squads: old.squads || {}, merges: old.merges || {} };
  const button = byId('roster-save');
  button.disabled = true;
  const saved = await tryToast(function () { return putJSON('/api/seasons/' + encodeURIComponent(home.season), { roster: roster }); });
  button.disabled = false;
  if (!saved) return;
  toast('Roster saved.', 'good');
  home.editing = false;
  await load();
}

byId('roster-edit').addEventListener('click', function () { home.editing = true; showRoster(); });
byId('roster-cancel').addEventListener('click', function () { home.editing = false; showRoster(); });
byId('roster-add').addEventListener('click', function () {
  const list = byId('roster-edit-list');
  if (!list) return;
  const row = editRow('', '');
  list.appendChild(row);
  row.querySelector('input').focus();
});
byId('roster-save').addEventListener('click', saveRoster);
byId('roster-grid').addEventListener('keydown', function (event) {
  if (!home.editing) return;
  if (event.key === 'Enter') saveRoster();
  if (event.key === 'Escape') { home.editing = false; showRoster(); }
});

// ---- the picked player's shot chart: their made field goals on a half court, hoop at the top ----

function pickPlayer(number) {
  home.picked = number;
  showRoster();
  showCourt();
}

// The design's court: 500 x 470 units for a 50 ft x 47 ft half court, baseline at the top.
function courtPicture(made, width) {
  const SVG = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(SVG, 'svg');
  svg.setAttribute('viewBox', '0 0 500 470');
  svg.setAttribute('class', 'hm-court-svg');
  svg.setAttribute('role', 'img');
  svg.setAttribute('aria-label', made.length ? plural(made.length, 'made shot') + ' on the court' : 'No made shots with a known spot');
  svg.innerHTML = '<g fill="none" stroke="#34343a" stroke-width="2"><rect x="1" y="1" width="498" height="468"></rect>' +
    '<rect x="190" y="1" width="120" height="189" fill="#17171a"></rect><circle cx="250" cy="190" r="60"></circle>' +
    '<path d="M30 1 L30 140 A220 220 0 0 0 470 140 L470 1"></path><line x1="220" y1="40" x2="280" y2="40" stroke="#5a5a62" stroke-width="3"></line>' +
    '<circle cx="250" cy="52.5" r="7.5" stroke="#d81e27"></circle><path d="M190 470 A60 60 0 0 1 310 470"></path></g>';
  const scale = 500 / (width || 50);
  made.forEach(function (mark) {
    const dot = document.createElementNS(SVG, 'circle');
    dot.setAttribute('cx', Math.max(5, Math.min(495, mark.across * scale)));
    dot.setAttribute('cy', Math.max(5, Math.min(465, mark.from_baseline * scale)));
    dot.setAttribute('r', 5);
    dot.setAttribute('fill', '#d81e27');
    svg.appendChild(dot);
  });
  return svg;
}

function showCourt() {
  const number = home.picked;
  const holder = byId('hm-court');
  const marks = (home.players.marks || []).filter(function (mark) {
    return String(mark.number) === String(number) && mark.made && mark.kind === 'field goal' && mark.across !== null && mark.across !== undefined;
  });
  if (!number) {
    byId('court-title').textContent = 'Shot chart';
    byId('court-sub').textContent = 'No shots tagged yet';
  } else {
    const name = home.players.roster.players[number];
    const p = statsOf(number) || {};
    byId('court-title').textContent = '#' + number + (name ? ' ' + name : '');
    byId('court-sub').textContent = p.games
      ? plural((p.field_goals || {}).made || 0, 'field goal') + ' made · ' + plural((p.threes || {}).made || 0, 'three') + ' · ' +
        plural((p.free_throws || {}).made || 0, 'free throw')
      : 'No shots tagged yet';
  }
  holder.replaceChildren(courtPicture(marks, (home.players.court || {}).width_ft));
}

// ---- the season schedule: month chips, then one row a game ----

// What the design shows for a game, from its schedule row (GET /api/pipeline): the state, the words and colours.
function stateOf(game) {
  if (game.done) return 'done';
  if (game.current === 1 && game.video.scheduled) return 'upcoming';
  if (game.current === 1 && (game.video.state === 'missing' || game.video.state === 'waiting' || game.video.state === 'failed')) return 'none';
  const key = game.steps[game.current - 1] ? game.steps[game.current - 1].key : '';
  if (['court', 'detections', 'reviewed'].indexOf(key) >= 0) return 'review';
  return 'processing';
}

function progressCellOf(game, state) {
  const words = state === 'done' ? 'Done' : state === 'upcoming' ? 'Scheduled' : state === 'none' ? 'Waiting on video' : (game.progress_words || game.status_label);
  const pill = el('span', { class: 'hm-pill hm-pill-' + state }, [el('span', { class: 'hm-pill-dot' }), words]);
  const dots = game.steps.map(function (step, i) {
    const number = i + 1;
    const kind = state === 'done' || step.state === 'done' ? 'did' : (state !== 'upcoming' && number === game.current ? 'now' : 'todo');
    return el('span', { class: 'hm-step hm-step-' + kind, title: step.label + ': ' + step.state });
  });
  const stepWords = state === 'done' ? 'Step 6 of 6' : state === 'upcoming' ? 'Not started' : 'Step ' + game.current + ' of 6';
  return el('div', { class: 'hm-progress' }, [pill, el('span', { class: 'hm-steps' }, dots.concat([el('span', { class: 'hm-step-words' }, stepWords)]))]);
}

function videoCellOf(game, state) {
  const video = game.video || {};
  let label, note;
  if (video.state === 'done') { label = 'Uploaded'; note = video.size_words ? 'video in, ' + video.size_words : 'video in'; }
  else if (video.state === 'downloading' || video.state === 'queued') { label = video.words || 'Downloading'; note = 'auto-pickup'; }
  else if (video.state === 'failed') { label = 'Download failed'; note = 'see the game'; }
  else { label = 'No video'; note = state === 'upcoming' ? 'after game day' : video.script_set ? 'auto-pickup' : 'nightly download'; }
  return el('div', { class: 'hm-video' }, [el('span', { class: 'hm-vpill' + (label === 'Uploaded' ? ' in' : '') }, label), el('span', { class: 'hm-note' }, note)]);
}

function nextCellOf(game, state) {
  const parts = [];
  const nextWords = state === 'done' ? 'View stats' : state === 'upcoming' ? 'Game day' : game.next.label;
  parts.push(el('span', { class: 'hm-note' }, ['Next: ', el('b', {}, nextWords)]));
  if (state === 'review') parts.push(el('a', { class: 'hm-go hm-go-red', href: game.next.url }, game.next.button));
  else if (state === 'none' && game.video.state === 'failed') {
    parts.push(el('button', { class: 'hm-go hm-go-red', type: 'button', onclick: function () { retryDownload(game, this); } }, 'Try again'));
  } else if (state === 'none') parts.push(el('a', { class: 'hm-go', href: game.next.url }, game.next.button));
  else if (state === 'done') parts.push(el('a', { class: 'hm-go', href: 'stats.html?game=' + encodeURIComponent(game.stem) }, 'View stats'));
  let note = '';
  if (state === 'review' && game.early) note = 'Early stats ready';
  else if (state === 'processing') note = game.video.active ? 'Auto-pickup in progress' : (game.steps[game.current - 1] || {}).detail || '';
  if (state === 'review' && game.early) parts.push(el('a', { class: 'hm-note hm-early', href: game.early.url, title: game.early.words }, note));
  else if (note) parts.push(el('span', { class: 'hm-note' }, note));
  return el('div', { class: 'hm-next' }, parts);
}

function schedRowOf(game) {
  const state = stateOf(game);
  const stem = game.stem || game.pending_stem;
  const name = (game.home === false ? '@ ' : 'vs ') + (game.opponent || game.title || stem);
  const link = withParams('stats.html', { game: stem });     // a game always opens on Game Stats
  const day = game.date_words || (game.date ? fmtDate(game.date) : '—');
  const result = resultCell(game);
  result.className = 'hm-result result-cell';
  const model = game.model && game.model.label ? game.model.label : '—';
  return el('div', { class: 'hm-sched-row', id: 'sched-' + stem, 'data-stem': stem }, [
    el('div', { class: 'hm-date' }, [el('span', { class: 'hm-day' }, day), el('span', { class: 'hm-note' }, game.time || '')]),
    el('a', { class: 'hm-opp', href: link }, name),
    el('span', { class: 'hm-loc' }, game.home === true ? 'Home' : game.home === false ? 'Away' : '—'),
    result,
    progressCellOf(game, state),
    videoCellOf(game, state),
    el('span', { class: 'hm-model' }, model),
    withDelete(nextCellOf(game, state), game)]);
}

// ---- add and delete games on the schedule ----

// Delete under the Next cell of every game that is on the schedule: the game comes off the season's schedule. A
// video already linked to it is kept (it stays in the season as a game with no schedule line).
function withDelete(cell, game) {
  if (STATIC || !game.fixture_id || !game.season_id) return cell;
  cell.appendChild(el('button', { class: 'hm-delete', type: 'button', title: 'Take this game off the schedule',
                                  onclick: function () { deleteGame(game, this); } }, 'Delete'));
  return cell;
}

async function deleteGame(game, button) {
  const words = (game.opponent ? (game.home === false ? '@ ' : 'vs ') + game.opponent : 'this game') + (game.date ? ' on ' + fmtDate(game.date) : '');
  const keeps = game.stem ? ' Its video and stats are kept: the game stays in the season, just not on the schedule.' : '';
  if (!confirm('Take ' + words + ' off the schedule?' + keeps)) return;
  button.disabled = true;
  const reply = await tryToast(function () {
    return api('/api/seasons/' + encodeURIComponent(game.season_id) + '/schedule/' + encodeURIComponent(game.fixture_id), { method: 'DELETE' });
  });
  button.disabled = false;
  if (!reply) return;
  toast('Taken off the schedule: ' + words + '.', 'good');
  loadSchedule().catch(function () {});
  renderSidebar('home');
}

function openAdd(open) {
  byId('sched-add').hidden = !open;
  byId('sched-add-open').hidden = open;
  if (!open) { byId('sched-add').reset(); return; }
  api('/api/teams').then(function (reply) {
    const names = (reply.teams || []).map(function (team) { return team.name; }).sort();
    byId('sched-team-names').replaceChildren.apply(byId('sched-team-names'), names.map(function (name) { return el('option', { value: name }); }));
  }).catch(function () {});
  byId('sched-add-date').focus();
}

async function addGame(event) {
  event.preventDefault();
  const where = byId('sched-add-home').value;
  const body = { date: byId('sched-add-date').value, time: byId('sched-add-time').value, opponent: byId('sched-add-opponent').value.trim(),
                 home: where === 'home' ? true : where === 'away' ? false : null };
  if (!body.date || !body.opponent) { toast('Give the date and the opponent.', 'bad'); return; }
  const button = byId('sched-add-save');
  button.disabled = true;
  const reply = await tryToast(function () { return postJSON('/api/seasons/' + encodeURIComponent(home.season) + '/schedule', body); });
  button.disabled = false;
  if (!reply) return;
  toast('Added: ' + (body.home === false ? '@ ' : 'vs ') + body.opponent + ' on ' + fmtDate(body.date) + '.', 'good');
  openAdd(false);
  loadSchedule().catch(function () {});
  renderSidebar('home');
}

if (!STATIC) {
  byId('sched-add-open').addEventListener('click', function () { openAdd(true); });
  byId('sched-add-cancel').addEventListener('click', function () { openAdd(false); });
  byId('sched-add').addEventListener('submit', addGame);
} else {
  byId('sched-add-open').hidden = true;
}

function monthKey(game) { return game.date ? game.date.slice(0, 7) : ''; }

function showChips() {
  const games = home.schedule;
  const months = [];
  games.forEach(function (game) { const key = monthKey(game); if (key && months.indexOf(key) < 0) months.push(key); });
  months.sort();
  const chip = function (key, words) {
    const on = home.month === key;
    return el('button', { type: 'button', class: 'hm-chip' + (on ? ' on' : ''), 'aria-pressed': on ? 'true' : 'false',
                          onclick: function () { home.month = key; showChips(); showSchedule(); } }, words);
  };
  byId('month-chips').replaceChildren.apply(byId('month-chips'), [chip('all', 'All dates · ' + games.length)].concat(months.map(function (key) {
    const count = games.filter(function (game) { return monthKey(game) === key; }).length;
    return chip(key, MONTHS[Number(key.slice(5, 7)) - 1] + ' · ' + count);
  })));
}

function showSchedule() {
  const games = home.schedule.filter(function (game) { return home.month === 'all' || monthKey(game) === home.month; });
  const holder = byId('sched-rows');
  if (!games.length) { holder.replaceChildren(el('div', { class: 'hm-empty' }, 'No games on this season\'s schedule yet.')); return; }
  holder.replaceChildren.apply(holder, games.map(schedRowOf));
}

async function loadSchedule() {
  const reply = await api('/api/pipeline?season=' + encodeURIComponent(home.season));
  home.schedule = reply.games.filter(function (game) { return !game.unattached; })
    .sort(function (a, b) { return (a.date || '').localeCompare(b.date || '') || (a.time || '').localeCompare(b.time || ''); });
  if (home.month !== 'all' && !home.schedule.some(function (game) { return monthKey(game) === home.month; })) home.month = 'all';
  showChips();
  showSchedule();
  Sched.watchDownloads(reply, function () { loadSchedule().catch(function () {}); });
}

async function load() {
  let season = await pickedSeason(false);
  // Home is a season's page: "No season" remembered from opening a game without one falls back to the current season
  // (it stays only when asked for in the address, ?season=unassigned, or when there is no season at all).
  if (season === 'unassigned' && urlParam('season') !== 'unassigned') {
    const choices = await seasonChoices();
    if (choices.current && choices.current !== 'unassigned') { season = choices.current; rememberSeason(season); }
  }
  home.season = season;
  const blocks = ['roster-card', 'season-stats', 'player-panel', 'schedule'];
  if (season === 'unassigned') {
    blocks.forEach(function (id) { byId(id).hidden = true; });
    toast('Games with no season have no roster. Pick a season in the menu.', 'bad');
    return;
  }
  blocks.forEach(function (id) { byId(id).hidden = false; });
  loadSchedule().catch(function (problem) { byId('sched-rows').replaceChildren(el('div', { class: 'hm-empty' }, problem.message)); });
  const got = await Promise.all([api('/api/seasons/' + encodeURIComponent(season) + '/players'),
                                 api('/api/seasons/' + encodeURIComponent(season) + '/summary').catch(function () { return null; })]);
  home.players = got[0];
  home.summary = got[1];
  if (home.picked && !home.players.roster.players[home.picked]) home.picked = '';
  if (!home.picked) home.picked = rosterNumbers()[0] || '';
  showRoster();
  showFlags();
  showTeam();
  showCourt();
}

onSeasonPicked(function () { home.picked = ''; home.editing = false; home.month = 'all'; load().catch(function (problem) { toast(problem.message, 'bad'); }); });

load().catch(function (problem) {
  toast(problem.message, 'bad');
  byId('roster-grid').replaceChildren(el('div', { class: 'callout callout-red' }, problem.message));
});
