/* Game Library (03 · Game Library in the design): every game of every season, newest season first, each season with
   its game count and record. Chips filter by where each game is (library_state.js works that out from the game's
   row); the games show as cards (four a row) or as a table, and the choice is kept for the next visit.
   Data: GET /api/pipeline?season=all (pipeline.home(): every game, the seasons list, the Colab line and when the
   clips folder was last looked at). Clicking a game opens it; a finished game opens on its stats.
   Videos that are not a game yet sit in a quiet line under the chips, each with "Add this game". */

renderSidebar('games');

const lib = { reply: null, games: [], loose: [], show: 'all', view: remembered('library-view') === 'list' ? 'list' : 'grid' };

// ---- the header line and the chips ----

function showHeadLine() {
  const games = lib.games;
  const seasons = {};
  games.forEach(function (game) { if (game.season_id && game.season_id !== 'unassigned') seasons[game.season_id] = true; });
  const count = Object.keys(seasons).length;
  const current = (lib.reply.seasons || []).find(function (season) { return season.current; });
  const record = current ? libraryRecord(games.filter(function (game) { return game.season_id === current.id; })) : '';
  byId('games-line').textContent = plural(games.length, 'game') + (count > 1 ? ' over ' + count + ' seasons' : '') +
    (current && record ? ' · Season ' + seasonName(current.name) + ' is ' + record : '');
}

function showChips() {
  const counts = libraryCounts(lib.games);
  const holder = byId('gl-chips');
  holder.replaceChildren.apply(holder, LIBRARY_CHIPS.map(function (pair) {
    const key = pair[0];
    const on = lib.show === key;
    const red = key === 'review' && counts.review > 0;
    return el('button', { type: 'button', class: 'gl-chip' + (on ? ' on' : ''), 'data-show': key, 'aria-pressed': on ? 'true' : 'false',
                          onclick: function () { lib.show = key; showChips(); showGames(); } },
              [pair[1], el('span', { class: 'gl-chip-n' + (red ? ' red' : '') }, String(counts[key]))]);
  }));
}

// ---- cards and table rows ----

function sideWords(game) {
  const where = game.home === true ? 'Home' : game.home === false ? 'Away' : '—';
  return game.squad ? where + ' · ' + (game.squad === 'black' ? 'Black squad' : game.squad === 'red' ? 'Red squad' : game.squad) : where;
}

// The result line: "W 49–29"; a game not played yet shows its time; a played game with no score shows "—".
function resultParts(game, state) {
  const res = game.result || '';
  const score = fmtScore(game.score_us, game.score_them);
  const kind = res === 'W' ? 'win' : res === 'L' ? 'loss' : 'tie';
  return [el('span', { class: 'gl-res gl-res-' + kind }, res),
          el('span', { class: 'gl-score' }, score || (state === 'upcoming' ? '' : '—')),
          el('span', { class: 'gl-time' }, score ? '' : (game.time || ''))];
}

function statusParts(game, state) {
  const label = LIBRARY_CHIPS.find(function (pair) { return pair[0] === state; })[1];
  const step = (game.steps || [])[game.current - 1];
  return [el('span', { class: 'gl-dot' }),
          el('span', { class: 'gl-status-words', title: step && !game.done ? 'Step ' + game.current + ' of 6: ' + step.label : null }, label),
          el('span', { class: 'gl-note' }, libraryNote(game, state))];
}

function dateWords(game) { return game.date_words || (game.date ? fmtDate(game.date) : 'No date'); }
function nameOf(game) { return game.opponent || game.title || game.stem || game.pending_stem || 'Game'; }
function modelOf(game) { return game.model && game.model.label ? game.model.label : '—'; }

function gameCard(game) {
  const state = libraryState(game);
  const percent = state === 'processing' ? libraryPercent(game) : null;
  const foot = [el('div', { class: 'gl-status' }, statusParts(game, state))];
  if (percent !== null) foot.push(el('div', { class: 'gl-bar-track' }, el('div', { class: 'gl-bar-fill', style: 'width: ' + percent + '%' })));
  return el('a', { class: 'gl-card gl-s-' + state, href: libraryHref(game, state), 'data-stem': game.stem || game.pending_stem, 'data-state': state }, [
    el('div', { class: 'gl-card-top' }, [
      el('div', { class: 'gl-card-line' }, [el('span', { class: 'gl-date' }, dateWords(game)), el('span', { class: 'gl-model' }, modelOf(game))]),
      el('div', { class: 'gl-who' }, [el('span', { class: 'gl-opp' }, (game.home === false ? '@ ' : 'vs ') + nameOf(game)),
                                      el('span', { class: 'gl-ha' }, sideWords(game))]),
      el('div', { class: 'gl-result' }, resultParts(game, state))]),
    el('div', { class: 'gl-card-foot' }, foot)]);
}

function gameRow(game) {
  const state = libraryState(game);
  return el('a', { class: 'gl-row gl-s-' + state, href: libraryHref(game, state), 'data-stem': game.stem || game.pending_stem, 'data-state': state }, [
    el('span', { class: 'gl-row-date' }, [dateWords(game), game.time && fmtScore(game.score_us, game.score_them) ? el('span', { class: 'gl-row-time' }, game.time) : null]),
    el('span', { class: 'gl-row-opp' }, (game.home === false ? '@ ' : 'vs ') + nameOf(game)),
    el('span', { class: 'gl-row-ha' }, sideWords(game)),
    el('span', { class: 'gl-result' }, resultParts(game, state)),
    el('span', { class: 'gl-status' }, statusParts(game, state)),
    el('span', { class: 'gl-where' + (game.archived ? ' gl-where-drive' : '') }, libraryWhere(game)),
    el('span', { class: 'gl-model' }, modelOf(game))]);
}

// "Where" says where the game's files live: this laptop, or the Hoops Tracker folder on Google Drive (archived).
const TABLE_HEAD = ['Date', 'Opponent', 'Site', 'Result', 'Status', 'Where', 'Model'];

function showGames() {
  const holder = byId('gl-groups');
  holder.classList.toggle('gl-list-view', lib.view === 'list');
  if (!lib.games.length) {
    holder.replaceChildren(el('div', { class: 'gl-empty' }, ['No game yet. ', el('a', { href: 'settings.html#add-game' }, 'Add a game'),
                                                             ', or let the nightly download bring one.']));
    return;
  }
  const games = lib.games.filter(function (game) { return lib.show === 'all' || libraryState(game) === lib.show; });
  if (!games.length) {
    const label = LIBRARY_CHIPS.find(function (pair) { return pair[0] === lib.show; })[1];
    holder.replaceChildren(el('div', { class: 'gl-empty' }, 'No game is in "' + label + '" right now.'));
    return;
  }
  const groups = libraryGroups(games, lib.reply.seasons);
  holder.replaceChildren.apply(holder, groups.map(function (group) {
    const head = el('div', { class: 'gl-group-head' }, [el('span', { class: 'gl-group-label' }, group.label), el('span', { class: 'gl-group-sub' }, group.sub)]);
    const body = lib.view === 'list'
      ? el('div', { class: 'gl-table' }, [el('div', { class: 'gl-row gl-row-head', 'aria-hidden': 'true' }, TABLE_HEAD.map(function (words) { return el('span', {}, words); }))]
          .concat(group.games.map(gameRow)))
      : el('div', { class: 'gl-grid' }, group.games.map(gameCard));
    return el('section', { class: 'gl-group', 'data-season': group.id }, [head, body]);
  }));
}

// ---- cards or table ----

const VIEW_ICONS = {
  grid: '<rect x="4" y="4" width="7" height="7" rx="1.5"></rect><rect x="13" y="4" width="7" height="7" rx="1.5"></rect>' +
        '<rect x="4" y="13" width="7" height="7" rx="1.5"></rect><rect x="13" y="13" width="7" height="7" rx="1.5"></rect>',
  list: '<path d="M9 6h11"></path><path d="M9 12h11"></path><path d="M9 18h11"></path><path d="M4 6h.01"></path><path d="M4 12h.01"></path><path d="M4 18h.01"></path>',
};

function showViewButtons() {
  ['grid', 'list'].forEach(function (view) {
    const button = byId('gl-view-' + view);
    if (!button.firstChild) {
      button.innerHTML = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + VIEW_ICONS[view] + '</svg>';
      button.addEventListener('click', function () {
        lib.view = view;
        remember('library-view', view);
        showViewButtons();
        if (lib.reply) showGames();
      });
    }
    button.classList.toggle('on', lib.view === view);
    button.setAttribute('aria-pressed', lib.view === view ? 'true' : 'false');
  });
}
showViewButtons();

// ---- the quiet lines: new videos, the clips folder, Colab ----

// Videos in the clips folder that nobody has made a game yet: each gets "Add this game" (Settings > Add a game).
function showNewVideos(loose) {
  const line = byId('new-hidden');
  line.hidden = !loose.length;
  if (!loose.length) { line.replaceChildren(); return; }
  const parts = [plural(loose.length, 'new video') + (loose.length === 1 ? ' is' : ' are') + ' not a game yet: '];
  loose.forEach(function (game, i) {
    const stem = game.stem || game.pending_stem;
    const file = game.unattached && game.unattached.file ? String(game.unattached.file).split('/').pop() : stem;
    if (i) parts.push(' · ');
    parts.push(el('span', { class: 'gl-quiet-name' }, file + ' '));
    parts.push(el('a', { href: withParams('settings.html', { game: stem }) + '#add-game' }, 'Add this game'));
  });
  line.replaceChildren.apply(line, parts);
}

// "Clips folder last checked 3 min ago": this page never reads the clips drive itself; Refresh is in Settings > Add a game.
function showClipsChecked(checked) {
  const line = byId('clips-checked');
  if (!checked || !checked.stale) { line.hidden = true; return; }
  line.replaceChildren(checked.words + ' · ', el('a', { href: 'settings.html#add-game', title: 'Read the clips folder again (the Refresh button in Settings > Add a game)' }, 'Refresh'));
  line.hidden = false;
}

function showColab(line) {
  const holder = byId('colab-line');
  if (!line) { holder.replaceChildren(); return; }
  holder.replaceChildren(el('span', { class: 'gl-dot gl-colab-' + (line.kind || 'grey') }), el('span', {}, 'Colab: ' + line.words),
                         line.url ? el('a', { href: line.url }, line.button + ' →') : null);
}

async function load() {
  const reply = await api('/api/pipeline?season=' + ALL_VIDEOS);
  lib.reply = reply;
  lib.games = reply.games.filter(function (game) { return !game.unattached; });
  lib.loose = reply.games.filter(function (game) { return game.unattached; });
  showHeadLine();
  showChips();
  showGames();
  showNewVideos(lib.loose);
  showClipsChecked(reply.clips_checked);
  showColab(reply.colab);
  // While a video downloads, look again every few seconds; the game moves on once it is in.
  Sched.watchDownloads(reply, function () { load().catch(function () {}); });
}

load().catch(function (problem) {
  toast(problem.message, 'bad');
  byId('gl-groups').replaceChildren(el('div', { class: 'gl-empty gl-problem' }, problem.message));
  byId('games-line').textContent = 'The games could not be read.';
});
