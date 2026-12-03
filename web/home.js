/* Home: the season at a glance, the game-to-stats pipeline and the schedule of every game.
   Data: GET /api/pipeline?season=<id> (pipeline.home()); "all" is every game of every season ("All videos").
   The schedule and the summary cards are the chosen season's (the dropdown on the schedule, the same choice as the
   sidebar's picker); the strip and Next up stay on the game that needs the coach most, whatever its season.
   The schedule is one flat list, earliest game first (the server's order: date, then time, undated last), narrowed
   by the progress chips and the From/To dates. Its rows come from sched.js. */

renderSidebar('home');

let home = null;

function setCard(index, value, line, side) {
  const card = byId('sum-cards').children[index];
  card.querySelector('.sum-value').textContent = value;
  card.querySelector('.sum-line').textContent = line || '';
  const old = card.querySelector('.sum-side');
  if (old) old.remove();
  if (side) {
    const row = el('div', { class: 'sum-row' }, [card.querySelector('.sum-value'), el('span', { class: 'sum-side' }, side)]);
    card.insertBefore(row, card.querySelector('.sum-line'));
  }
}

function showSummary(summary) {
  const season = summary.season;
  const all = home.season === ALL_VIDEOS;
  const last = summary.last ? 'last: ' + summary.last.words + ' vs ' + summary.last.opponent : '';
  // "All videos" lists every season, but a record never adds two seasons together: the card stays on the current one.
  setCard(0, season.record || '0–0', [(all ? 'Current season ' : '') + seasonName(season.name), plural(season.games, 'game'), last].filter(Boolean).join(' · '),
          season.margin_words ? el('span', { class: 'chip chip-green' }, season.margin_words) : null);
  const points = season.points || { games: 0 };
  if (points.games) {
    const each = Math.round(10 * (points.for - points.against) / points.games) / 10;
    setCard(1, points.for + '–' + points.against, (each > 0 ? '+' : '') + each + ' per game · ' + plural(points.games, 'game') + ' with a score');
  } else {
    setCard(1, '—', 'No final score typed yet. Click a Result in the schedule to type one.');
  }
  const count = summary.pipeline.count;
  const game = home.current_game;
  setCard(2, String(count), count ? plural(count, 'game') + ' not finished · ' + summary.pipeline.words : 'Nothing waiting',
          game && !game.done ? el('a', { class: 'btn btn-outline btn-sm', href: game.next.url }, game.next.button) : null);
  const coming = home.games.filter(function (g) { return g.video.active; });
  const loose = home.games.filter(function (g) { return g.unattached; }).length + (home.new_hidden || 0);
  if (coming.length) {
    setCard(3, String(coming.length), (coming[0].opponent || coming[0].title) + ' · ' + Math.round(coming[0].video.percent || 0) + '%');
  } else {
    setCard(3, loose ? String(loose) : '0', loose ? plural(loose, 'new video') + ' not on the schedule yet' : 'Nothing downloading');
  }
}

function showStrip(game) {
  const strip = byId('pipe-strip');
  byId('strip-title').textContent = game ? 'Pipeline · ' + (game.opponent || game.title) + (game.date_words ? ' · ' + game.date_words : '') : 'Pipeline';
  if (!game) {
    strip.replaceChildren(el('li', { class: 'hint', style: 'grid-column: 1 / -1' }, 'No game yet. Add one in Settings: its video is fetched by itself.'));
    return;
  }
  strip.replaceChildren.apply(strip, game.steps.map(function (step) {
    const words = step.state === 'done' ? 'Done' : step.state === 'current' ? 'Current' : 'Not started';
    const head = el('div', { class: 'pipe-state' }, [
      el('span', { class: 'pipe-no' }, step.state === 'done' ? icon('check', 13) : String(step.number)), words]);
    const body = [head, el('div', { class: 'pipe-label' }, step.label), el('div', { class: 'pipe-detail' }, step.detail)];
    const tag = step.state === 'todo' ? 'li' : 'a';
    const node = el(tag, { class: 'pipe-step ' + step.state, href: tag === 'a' ? step.url : null }, body);
    return tag === 'a' ? el('li', { style: 'display: contents' }, node) : node;
  }));
}

function showNextUp(next, game) {
  const card = byId('next-up');
  card.querySelector('.next-title').textContent = next.title;
  card.querySelector('.next-words').textContent = next.words || '';
  const side = card.querySelector('.next-side');
  side.replaceChildren();
  if (game && game.stem) side.appendChild(el('a', { class: 'btn btn-outline', href: withParams('settings.html', { game: game.stem }) + '#add-game' }, 'Edit details'));
  if (game && game.video.state === 'failed' && game.current === 1) {
    side.appendChild(el('button', { class: 'btn btn-red btn-big', type: 'button', onclick: function () { retryDownload(game, this); } }, 'Try again'));
  } else if (next.url) {
    side.appendChild(el('a', { class: 'btn btn-red btn-big', href: next.url }, next.button));
  }
}

// What narrows the list: one progress chip ('all' or the stage in words) and the From/To dates (empty = every date).
const shown = { stage: 'all', from: '', to: '' };

function passes(game) {
  if (shown.stage !== 'all' && (game.progress_words || game.status_label) !== shown.stage) return false;
  if ((shown.from || shown.to) && !game.date) return false;       // a game with no date cannot be inside a date range
  if (shown.from && game.date < shown.from) return false;
  if (shown.to && game.date > shown.to) return false;
  return true;
}

// The chips: "All 26" and one per stage that some game is at, in pipeline order, each with its count.
const STAGE_ORDER = ['Scheduled', 'Waiting on video', 'Downloading', 'Download failed', 'Needs court', 'Ready for Colab', 'In Colab',
                     'Colab stopped', 'Check detections', 'Needs review', 'Stats pending', 'Stats ready'];

function showFilters(games) {
  const counts = {};
  games.forEach(function (game) { const words = game.progress_words || game.status_label; counts[words] = (counts[words] || 0) + 1; });
  if (shown.stage !== 'all' && !counts[shown.stage]) shown.stage = 'all';
  const stages = Object.keys(counts).sort(function (a, b) { return (STAGE_ORDER.indexOf(a) + 100) % 100 - (STAGE_ORDER.indexOf(b) + 100) % 100; });
  const chips = [['all', 'All', games.length]].concat(stages.map(function (stage) { return [stage, stage, counts[stage]]; }));
  const holder = byId('sched-filters');
  holder.replaceChildren.apply(holder, chips.map(function (chip) {
    return el('button', { type: 'button', class: 'filter-chip' + (shown.stage === chip[0] ? ' on' : ''), 'aria-pressed': shown.stage === chip[0] ? 'true' : 'false',
                          onclick: function () { shown.stage = chip[0]; showFilters(home.games); showSchedule(home.games); } }, chip[1] + ' ' + chip[2]);
  }));
}

function showSchedule(games) {
  const body = byId('schedule-rows');
  body.replaceChildren();
  if (!games.length && home.games_total) {
    body.appendChild(el('tr', {}, el('td', { colspan: 8, class: 'hint' }, 'No game in this season. Pick another season above, or "All videos" for every game.')));
    return;
  }
  if (!games.length) {
    body.appendChild(el('tr', {}, el('td', { colspan: 8, class: 'hint' }, ['No game yet. ', el('a', { href: 'settings.html#add-game' }, 'Add a game'), ' in Settings, or let the nightly download bring one.'])));
    return;
  }
  // One flat list in the order the server gives: earliest date first, the time breaks a tie, undated games last.
  const rows = games.filter(passes);
  if (!rows.length) {
    body.appendChild(el('tr', {}, el('td', { colspan: 8, class: 'hint' }, 'No game matches the progress and dates chosen above. Press "Clear dates" or the "All" chip.')));
    return;
  }
  const compact = home.season !== ALL_VIDEOS;       // every season listed: each row says its season
  rows.forEach(function (game) { body.appendChild(schedRow(game, compact)); });
}

// The From/To dates: empty means every date of the season. "Clear dates" empties both.
function wireDates() {
  const from = byId('date-from'), to = byId('date-to');
  function changed() {
    shown.from = from.value;
    shown.to = to.value;
    if (shown.from && shown.to && shown.from > shown.to) toast('"From" is after "To", so no game can match.', 'bad');
    if (home) showSchedule(home.games);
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
  holder.replaceChildren(seasonSelect(await seasonChoices(), season, { id: 'home-season-pick' }));
}

onSeasonPicked(function () { load().catch(function (problem) { toast(problem.message, 'bad'); }); });

// "Clips folder last checked 3 min ago": Home never reads the clips drive itself; Refresh is in Settings > Add a game.
function showClipsChecked(checked) {
  const line = byId('clips-checked');
  if (!checked || !checked.stale) { line.hidden = true; return; }
  line.replaceChildren(checked.words + ' · ', el('a', { href: 'settings.html#add-game', title: 'Read the clips folder again (the Refresh button in Settings > Add a game)' }, 'Refresh'));
  line.hidden = false;
}

async function load() {
  const season = await pickedSeason(true);
  home = await api('/api/pipeline?season=' + encodeURIComponent(season));
  showSeasonPick(season).catch(function () {});
  const brand = await api('/api/branding').catch(function () { return {}; });
  const who = [brand.school_name, brand.mascot].filter(Boolean).join(' ') || TEAM_WORDS;
  byId('home-line').textContent = 'Game-to-stats pipeline · ' + who + (season === ALL_VIDEOS ? ' · All videos' : home.summary.season.name ? ' · Season ' + seasonName(home.summary.season.name) : '');
  showSummary(home.summary);
  showStrip(home.current_game);
  showNextUp(home.next_up, home.current_game);
  showNewHidden(home.new_hidden || 0);
  showFilters(home.games);
  showSchedule(home.games);
  showColab(home.colab);
  showClipsChecked(home.clips_checked);
  Sched.watchDownloads(home, function () { load().catch(function () {}); });
}

load().catch(function (problem) {
  toast(problem.message, 'bad');
  byId('next-up').querySelector('.next-title').textContent = problem.message;
  byId('schedule-rows').replaceChildren(el('tr', {}, el('td', { colspan: 8, class: 'callout callout-red' }, problem.message)));
});
