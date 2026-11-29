/* Home: the season at a glance and the game-to-stats pipeline. Data: GET /api/pipeline?season=<id> (pipeline.home()).
   The schedule and the summary cards are the chosen season's (the dropdown on the schedule, the same choice as the
   sidebar's picker); the strip and Next up stay on the game that needs the coach most, whatever its season.
   The three summary cards, the six-step strip of the current game, the one Next up action, the schedule of every
   game (the rows come from sched.js, shared with the full schedule) and the Colab line at the foot. */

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
  setCard(0, season.record || '0–0', [seasonName(season.name), plural(season.games, 'game')].filter(Boolean).join(' · '),
          season.margin_words ? el('span', { class: 'chip chip-green' }, season.margin_words) : null);
  if (summary.last) {
    setCard(1, summary.last.words, 'vs ' + summary.last.opponent + (summary.last.date_words ? ' · ' + summary.last.date_words : ''),
            el('a', { class: 'btn btn-outline btn-sm', href: summary.last.url }, 'Stats'));
  } else {
    setCard(1, '—', 'No final score typed yet');
  }
  const count = summary.pipeline.count;
  const game = home.current_game;
  setCard(2, count === 1 ? '1 game' : count + ' games', summary.pipeline.words || 'Nothing waiting',
          game && !game.done ? el('a', { class: 'btn btn-outline btn-sm', href: game.next.url }, game.next.button) : null);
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

function showSchedule(games) {
  const body = byId('schedule-rows');
  body.replaceChildren();
  if (!games.length && home.games_total) {
    body.appendChild(el('tr', {}, el('td', { colspan: 8, class: 'hint' }, 'No game in this season. Pick another season above.')));
    return;
  }
  if (!games.length) {
    body.appendChild(el('tr', {}, el('td', { colspan: 8, class: 'hint' }, ['No game yet. ', el('a', { href: 'settings.html#add-game' }, 'Add a game'), ' in Settings, or let the nightly download bring one.'])));
    return;
  }
  // Upcoming and recent first: the next three games, then every game played (newest first), then the rest of
  // the season's fixtures. The full list stays on Home; the rows are compact (see .sched-compact in app.css).
  const today = new Date().toISOString().slice(0, 10);
  const upcoming = games.filter(function (g) { return g.video.scheduled || (g.date && g.date > today); })
    .sort(function (a, b) { return (a.date || '').localeCompare(b.date || ''); });
  const played = games.filter(function (g) { return upcoming.indexOf(g) < 0; })
    .sort(function (a, b) { return (b.date || '').localeCompare(a.date || ''); });
  const groups = [['Up next', upcoming.slice(0, 3)], ['Recent', played], ['Later this season', upcoming.slice(3)]];
  groups.forEach(function (group) {
    if (!group[1].length) return;
    body.appendChild(el('tr', { class: 'sched-group' }, el('td', { colspan: 8 }, group[0] + ' · ' + group[1].length)));
    group[1].forEach(function (game) { body.appendChild(schedRow(game, true)); });
  });
}

function showColab(line) {
  const holder = byId('colab-line');
  holder.replaceChildren(el('span', { class: 'dot dot-' + (line.kind === 'green' ? 'green' : line.kind === 'red' ? 'red' : line.kind === 'blue' ? 'yellow' : 'grey') }),
                         el('span', {}, [el('b', {}, 'Colab: '), line.words]),
                         line.url ? el('a', { class: 'push', href: line.url, style: 'font-weight: 700' }, line.button + ' →') : null);
}

// New videos with no matching game on the schedule (the nightly file whose name did not match one):
// one line each with "Add this game", which opens Settings > Add a game with the video chosen.
function showNewVideos(items) {
  const card = document.getElementById('new-videos');
  card.hidden = !items.length;
  if (!items.length) { card.replaceChildren(); return; }
  const rows = items.map(function (item) {
    const name = item.video.replace(/^clips\//, '');
    const guess = item.opponent_guess
      ? 'vs ' + item.opponent_guess + (item.date_guess ? ' · ' + item.date_guess : '')
      : 'The name does not say the opponent and date';
    return el('tr', { id: 'new-' + item.stem }, [
      el('td', {}, name),
      el('td', { class: 'muted' }, guess),
      el('td', {}, el('a', { class: 'btn btn-red btn-sm', href: withParams('settings.html', { game: item.stem }) + '#add-game' }, 'Add this game'))]);
  });
  card.replaceChildren(
    el('div', { class: 'card-head' }, [
      el('h2', { class: 'card-title' }, 'New videos downloaded'),
      el('span', { class: 'card-note' }, items.length + (items.length === 1 ? ' video' : ' videos') + ' with no game on the schedule')]),
    el('div', { class: 'table-wrap' }, el('table', { class: 'table', style: 'width: 100%' }, el('tbody', {}, rows))));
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
  const season = await pickedSeason();
  home = await api('/api/pipeline?season=' + encodeURIComponent(season));
  showSeasonPick(season).catch(function () {});
  const brand = await api('/api/branding').catch(function () { return {}; });
  const who = [brand.school_name, brand.mascot].filter(Boolean).join(' ') || TEAM_WORDS;
  byId('home-line').textContent = 'Game-to-stats pipeline · ' + who + (home.summary.season.name ? ' · Season ' + seasonName(home.summary.season.name) : '');
  showSummary(home.summary);
  showStrip(home.current_game);
  showNextUp(home.next_up, home.current_game);
  showNewVideos(home.new_videos || []);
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
