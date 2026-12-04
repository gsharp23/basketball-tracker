/* Games: the schedule of every game of the chosen season, earliest first, with the detector model under each game.
   Data: GET /api/pipeline?season=<id> (pipeline.home()); "all" is every game of every season ("All videos").
   The season is the dropdown on the schedule, the same choice as the sidebar's picker. The list is narrowed only by
   the From/To dates. Its rows come from sched.js; clicking a game opens its five tabs (game.html). */

renderSidebar('games');

let page = null;

// What narrows the list: the From/To dates (empty = every date).
const shown = { from: '', to: '' };

function passes(game) {
  if ((shown.from || shown.to) && !game.date) return false;       // a game with no date cannot be inside a date range
  if (shown.from && game.date < shown.from) return false;
  if (shown.to && game.date > shown.to) return false;
  return true;
}

const COLUMNS = 7;

function showSchedule(games) {
  const body = byId('schedule-rows');
  body.replaceChildren();
  if (!games.length && page.games_total) {
    body.appendChild(el('tr', {}, el('td', { colspan: COLUMNS, class: 'hint' }, 'No game in this season. Pick another season above, or "All videos" for every game.')));
    return;
  }
  if (!games.length) {
    body.appendChild(el('tr', {}, el('td', { colspan: COLUMNS, class: 'hint' }, ['No game yet. ', el('a', { href: 'settings.html#add-game' }, 'Add a game'), ' in Settings, or let the nightly download bring one.'])));
    return;
  }
  // One flat list in the order the server gives: earliest date first, the time breaks a tie, undated games last.
  const rows = games.filter(passes);
  if (!rows.length) {
    body.appendChild(el('tr', {}, el('td', { colspan: COLUMNS, class: 'hint' }, 'No game between the dates chosen above. Press "Clear dates".')));
    return;
  }
  Sched.modelsOf(games);
  const compact = page.season !== ALL_VIDEOS;       // every season listed: each row says its season
  rows.forEach(function (game) { body.appendChild(schedRow(game, compact)); });
}

// The From/To dates: empty means every date of the season. "Clear dates" empties both.
function wireDates() {
  const from = byId('date-from'), to = byId('date-to');
  function changed() {
    shown.from = from.value;
    shown.to = to.value;
    if (shown.from && shown.to && shown.from > shown.to) toast('"From" is after "To", so no game can match.', 'bad');
    if (page) showSchedule(page.games);
  }
  from.addEventListener('change', changed);
  to.addEventListener('change', changed);
  byId('date-clear').addEventListener('click', function () { from.value = ''; to.value = ''; changed(); });
}
wireDates();

// Videos that are not a game yet belong to no season, so a season's list leaves them out; this line says they exist.
function showNewHidden(count) {
  const line = byId('new-hidden');
  line.hidden = !count;
  if (!count) { line.replaceChildren(); return; }
  line.replaceChildren(plural(count, 'new video') + (count === 1 ? ' is' : ' are') + ' not on the schedule yet. ',
    el('button', { class: 'btn btn-outline btn-sm', type: 'button', onclick: function () { pickSeason(ALL_VIDEOS); } }, 'Show all videos'));
}

function showColab(line) {
  const holder = byId('colab-line');
  holder.replaceChildren(el('span', { class: 'dot dot-' + (line.kind === 'green' ? 'green' : line.kind === 'red' ? 'red' : line.kind === 'blue' ? 'yellow' : 'grey') }),
                         el('span', {}, [el('b', {}, 'Colab: '), line.words]),
                         line.url ? el('a', { class: 'push', href: line.url, style: 'font-weight: 700' }, line.button + ' →') : null);
}

// The season dropdown on the schedule card (made once; pickSeason keeps it and the sidebar's picker the same).
async function showSeasonPick(season) {
  const holder = byId('sched-season');
  if (!holder || holder.dataset.done) return;
  holder.dataset.done = '1';
  holder.replaceChildren(seasonSelect(await seasonChoices(), season, { id: 'games-season-pick' }));
}

onSeasonPicked(function () { load().catch(function (problem) { toast(problem.message, 'bad'); }); });

// "Clips folder last checked 3 min ago": this page never reads the clips drive itself; Refresh is in Settings > Add a game.
function showClipsChecked(checked) {
  const line = byId('clips-checked');
  if (!checked || !checked.stale) { line.hidden = true; return; }
  line.replaceChildren(checked.words + ' · ', el('a', { href: 'settings.html#add-game', title: 'Read the clips folder again (the Refresh button in Settings > Add a game)' }, 'Refresh'));
  line.hidden = false;
}

async function load() {
  const season = await pickedSeason(true);
  page = await api('/api/pipeline?season=' + encodeURIComponent(season));
  showSeasonPick(season).catch(function () {});
  const waiting = page.summary && page.summary.pipeline ? page.summary.pipeline.count : 0;
  byId('games-line').textContent = 'Every game in date order' + (season === ALL_VIDEOS ? ' · All videos' : page.summary.season.name ? ' · Season ' + seasonName(page.summary.season.name) : '') +
    ' · ' + plural(page.games.filter(function (g) { return !g.unattached; }).length, 'game') + (waiting ? ' · ' + waiting + ' not finished' : '');
  showNewHidden(page.new_hidden || 0);
  showSchedule(page.games);
  showColab(page.colab);
  showClipsChecked(page.clips_checked);
  Sched.watchDownloads(page, function () { load().catch(function () {}); });
}

load().catch(function (problem) {
  toast(problem.message, 'bad');
  byId('schedule-rows').replaceChildren(el('tr', {}, el('td', { colspan: COLUMNS, class: 'callout callout-red' }, problem.message)));
});
