/* Home: the season. The Season dropdown, the 12-slot roster and the season's stats under it.
   Data: GET /api/seasons/<id>/players (the roster, each player's season numbers, and the numbers the AI read that no
   roster player explains) and GET /api/seasons/<id>/summary (the team's record and per-game numbers).
   Saving the roster: PUT /api/seasons/<id> {roster: {name, players {number: name}, squads, merges}} — the team name,
   squads and merges are sent back as they were, so editing numbers and names never loses them.
   The schedule is on the Games page; the six game steps are under Home in the menu. */

renderSidebar('home');

const SLOTS = 12;
const home = { season: null, players: null, summary: null, picked: '', editing: false };

// The Season dropdown in the page head (the same choice as the sidebar's picker). Home is about one season, so
// "All videos" is not offered here: pickedSeason(false) gives the current season instead.
async function showSeasonPick(season) {
  const holder = byId('home-season');
  if (holder.dataset.done) return;
  holder.dataset.done = '1';
  const select = seasonSelect(await seasonChoices(), season, { id: 'home-season-pick' });
  Array.from(select.options).forEach(function (option) { if (option.value === ALL_VIDEOS) option.remove(); });
  holder.replaceChildren(el('label', { class: 'visually-hidden', for: 'home-season-pick' }, 'Season'), select);
}

function rosterNumbers() {
  return Object.keys(home.players.roster.players || {}).sort(function (a, b) { return Number(a) - Number(b); });
}

function statsOf(number) {
  return (home.players.players || []).find(function (player) { return player.number === number; }) || null;
}

// ---- the roster: view (click a player) and edit (type numbers and names) ----

function viewSlot(number) {
  const name = home.players.roster.players[number];
  const squad = (home.players.roster.squads || {})[number];
  const stats = statsOf(number);
  const line = stats && stats.games ? (stats.points_per_game === null ? '—' : stats.points_per_game) + ' pts a game · ' + plural(stats.games, 'game') : 'No games yet';
  return el('button', { type: 'button', class: 'roster-slot' + (home.picked === number ? ' on' : ''), 'aria-pressed': home.picked === number ? 'true' : 'false',
                        title: 'Show ' + (name || 'number ' + number) + '\'s season numbers', onclick: function () { pickPlayer(number); } }, [
    el('span', { class: 'roster-no' }, '#' + number),
    el('span', { class: 'roster-name' }, name || el('span', { class: 'muted' }, 'No name')),
    el('span', { class: 'roster-line' }, [line, squad && squad !== 'both' ? el('span', { class: 'chip chip-sm ' + (squad === 'red' ? 'chip-red' : 'chip-dark') }, squad === 'red' ? 'Red' : 'Black') : null])]);
}

function emptySlot() {
  return el('div', { class: 'roster-slot empty' }, [el('span', { class: 'roster-no' }, '#'), el('span', { class: 'roster-name muted' }, 'Empty slot')]);
}

function editSlot(number, name) {
  return el('div', { class: 'roster-slot editing' }, [
    el('input', { class: 'roster-no-input', type: 'text', inputmode: 'numeric', maxlength: 3, placeholder: '#', value: number || '', 'aria-label': 'Jersey number' }),
    el('input', { class: 'roster-name-input', type: 'text', maxlength: 40, placeholder: 'Name', value: name || '', 'aria-label': 'Player name' })]);
}

function showRoster() {
  const grid = byId('roster-grid');
  const numbers = rosterNumbers();
  const slots = Math.max(SLOTS, numbers.length + (home.editing ? 2 : 0));
  byId('roster-count').textContent = numbers.length + ' of ' + Math.max(SLOTS, numbers.length) + ' slots';
  const cells = [];
  for (let i = 0; i < slots; i++) {
    const number = numbers[i];
    if (home.editing) cells.push(editSlot(number, number ? home.players.roster.players[number] : ''));
    else cells.push(number ? viewSlot(number) : emptySlot());
  }
  grid.replaceChildren.apply(grid, cells);
  byId('roster-edit').hidden = home.editing;
  byId('roster-save').hidden = byId('roster-cancel').hidden = !home.editing;
  if (home.editing) { const first = grid.querySelector('input'); if (first) first.focus(); }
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
  byId('roster-grid').querySelectorAll('.roster-slot.editing').forEach(function (slot) {
    const number = slot.querySelector('.roster-no-input').value.trim().replace(/^#/, '');
    const name = slot.querySelector('.roster-name-input').value.trim();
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
byId('roster-save').addEventListener('click', saveRoster);
byId('roster-grid').addEventListener('keydown', function (event) {
  if (!home.editing) return;
  if (event.key === 'Enter') saveRoster();
  if (event.key === 'Escape') { home.editing = false; showRoster(); }
});

// ---- the season's stats: the team tiles, then the picked player (or every player) ----

function tile(label, value, line) {
  return el('div', { class: 'team-tile' }, [el('div', { class: 'eyebrow' }, label), el('div', { class: 'team-value' }, value), line ? el('div', { class: 'small muted' }, line) : null]);
}

function showTeam() {
  const s = home.summary;
  const holder = byId('team-tiles');
  if (!s) { holder.replaceChildren(el('div', { class: 'hint' }, 'No season numbers yet.')); return; }
  const shooting = function (pair) { return pair && pair.tried ? fmtPct(pair.pct) : '—'; };
  holder.replaceChildren(
    tile('Record', s.record && s.record.text ? s.record.text : '—', plural(s.points_by_game ? s.points_by_game.length : 0, 'game') + ' with a score'),
    tile('Points a game', s.points_per_game === null || s.points_per_game === undefined ? '—' : String(s.points_per_game)),
    tile('Allowed a game', s.allowed_per_game === null || s.allowed_per_game === undefined ? '—' : String(s.allowed_per_game)),
    tile('Field goals', shooting(s.field_goals), s.field_goals && s.field_goals.tried ? fmtMadeTried(s.field_goals) : 'no shots tagged'),
    tile('Threes', shooting(s.threes), s.threes && s.threes.tried ? fmtMadeTried(s.threes) : ''),
    tile('Free throws', shooting(s.free_throws), s.free_throws && s.free_throws.tried ? fmtMadeTried(s.free_throws) : ''));
  const drafts = (s.drafts || []).length;
  byId('season-stats-note').textContent = plural(s.games_count || 0, 'game') + ' counted' +
    (drafts ? ' · ' + plural(drafts, 'game') + ' left out until ' + (drafts === 1 ? 'its' : 'their') + ' AI Review flags are resolved' : '') +
    (s.provisional ? ' · some shot spots are rough (stand-in court)' : '');
}

function pickPlayer(number) {
  home.picked = home.picked === number ? '' : number;
  showRoster();
  showPlayer();
}

function shotLine(pair) { return pair && pair.tried ? fmtMadeTried(pair) + ' · ' + fmtPct(pair.pct) : '—'; }

// One player's season, or the whole roster's in a table when nobody is picked.
function showPlayer() {
  const panel = byId('player-panel');
  const players = (home.players.players || []).filter(function (p) { return !p.unmatched; })
    .sort(function (a, b) { return Number(a.number) - Number(b.number); });
  if (!home.picked) {
    if (!players.length) { panel.replaceChildren(el('div', { class: 'hint' }, 'Type the roster above; each player\'s season shows here.')); return; }
    const head = el('tr', {}, ['#', 'Player', 'Games', 'Points', 'Pts a game', 'Field goals', 'Threes', 'Free throws'].map(function (h) { return el('th', {}, h); }));
    const rows = players.map(function (p) {
      return el('tr', { class: 'clickable', onclick: function () { pickPlayer(p.number); } }, [
        el('td', { class: 'strong' }, '#' + p.number), el('td', {}, p.name || el('span', { class: 'muted' }, 'No name')),
        el('td', {}, String(p.games)), el('td', {}, p.games ? String(p.points) : '—'),
        el('td', {}, p.points_per_game === null || p.points_per_game === undefined ? '—' : String(p.points_per_game)),
        el('td', {}, shotLine(p.field_goals)), el('td', {}, shotLine(p.threes)), el('td', {}, shotLine(p.free_throws))]);
    });
    panel.replaceChildren(el('div', { class: 'small muted', style: 'margin: 6px 0 8px' }, 'Every player this season. Click a player (here or on the roster) for theirs alone.'),
                          el('div', { class: 'table-wrap' }, el('table', { class: 'table' }, [el('thead', {}, head), el('tbody', {}, rows)])));
    return;
  }
  const p = statsOf(home.picked) || { number: home.picked, name: home.players.roster.players[home.picked], games: 0 };
  const facts = [
    ['Games', String(p.games || 0)], ['Points', p.games ? String(p.points) : '—'],
    ['Points a game', p.points_per_game === null || p.points_per_game === undefined ? '—' : String(p.points_per_game)],
    ['Field goals', shotLine(p.field_goals)], ['Threes', shotLine(p.threes)], ['Free throws', shotLine(p.free_throws)],
    ['Distance a game', p.distance_per_game_ft ? fmtMiles(p.distance_per_game_ft) : '—']];
  panel.replaceChildren(
    el('div', { class: 'player-head' }, [el('span', { class: 'roster-no big' }, '#' + p.number), el('b', {}, p.name || 'No name'),
      el('a', { class: 'btn btn-outline btn-sm push', href: withParams('player.html', { season: home.season, number: p.number }) }, 'Game by game'),
      el('button', { class: 'btn btn-outline btn-sm', type: 'button', onclick: function () { pickPlayer(home.picked); } }, 'Every player')]),
    el('div', { class: 'team-tiles' }, facts.map(function (fact) { return tile(fact[0], fact[1]); })));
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
  showSeasonPick(season).catch(function () {});
  const card = byId('roster-card');
  if (season === 'unassigned') {
    card.hidden = byId('season-stats').hidden = true;
    byId('home-line').textContent = 'Games with no season have no roster. Pick a season above.';
    return;
  }
  card.hidden = byId('season-stats').hidden = false;
  const got = await Promise.all([api('/api/seasons/' + encodeURIComponent(season) + '/players'),
                                 api('/api/seasons/' + encodeURIComponent(season) + '/summary').catch(function () { return null; }),
                                 api('/api/branding').catch(function () { return {}; })]);
  home.players = got[0];
  home.summary = got[1];
  if (home.picked && !home.players.roster.players[home.picked]) home.picked = '';
  const who = [got[2].school_name, got[2].mascot].filter(Boolean).join(' ') || TEAM_WORDS;
  byId('home-line').textContent = who + ' · Season ' + seasonName(home.players.season.name);
  showRoster();
  showFlags();
  showTeam();
  showPlayer();
}

onSeasonPicked(function () { home.picked = ''; home.editing = false; load().catch(function (problem) { toast(problem.message, 'bad'); }); });

load().catch(function (problem) {
  toast(problem.message, 'bad');
  byId('roster-grid').replaceChildren(el('div', { class: 'callout callout-red' }, problem.message));
});
