/* The Dataset screen (3 · Dataset): the split, the variations checklist, "Build version N" and the versions table.
   Everything comes from GET /api/models/dataset?season=<id> (src/api_models.py); the build runs inside the dashboard
   and the page asks every second how far it is.
   A version is built from ONE season's checked pictures, or from "All seasons". The season box above the games list
   picks it; it starts on the season picked in the sidebar (or on All seasons when that season has too few checked
   pictures to build and every season together has enough). A single season needs data.min_season_pictures checked
   pictures: fewer and the Build button stays locked, with the reason under it (data.plan.locked_reason). */

renderSidebar('dataset');


let data = null;            // the last answer of /api/models/dataset
let buildSeason = null;     // the season the next version is built from: a season id, 'unassigned' or 'all'
let stopPolling = null;

/* ---- the split card ---- */

function showSplit() {
  const counts = data.plan.split.counts;
  const total = counts.train + counts.val + counts.test;
  const bar = byId('split-bar');
  const parts = [['part-train', 'Train', counts.train], ['part-val', 'Check', counts.val], ['part-test', 'Test', counts.test]];
  bar.replaceChildren(...parts.map(function (part) {
    const share = total ? Math.round(100 * part[2] / total) : (part[1] === 'Train' ? 70 : 15);
    return el('div', { class: part[0], style: 'flex: ' + Math.max(share, 1), title: plural(part[2], 'picture') }, part[1] + ' ' + share + '%');
  }));
  const split = data.plan.split;
  const words = byId('split-words');
  if (split.by_game) {
    const game = data.games.find(function (row) { return row.game === split.test_game; });
    words.replaceChildren('The test pictures come from one game kept aside: ', el('b', {}, game ? game.words : split.test_game),
                          '. The model never sees it in training, so its score is honest.');
  } else {
    words.textContent = split.explanation;
  }
  // the locked test set: the same pictures score every version
  const locked = data.test_set || {};
  byId('test-set-line').textContent = locked.words
    ? locked.words + (data.test_set_locked ? '.' : '. The first build locks these test pictures.') : '';
  byId('test-set-row').hidden = !data.test_set_locked;
  // the checkbox and the game list
  const keep = byId('keep-game');
  keep.checked = Boolean(data.project.test_game);
  const field = byId('test-game-field');
  field.hidden = !keep.checked;
  const select = byId('test-game');
  select.replaceChildren(...data.games.filter(function (row) { return row.checked > 0 || row.game === data.project.test_game; })
    .map(function (row) {
      return el('option', { value: row.game, selected: row.game === data.project.test_game },
                row.words + (row.date ? ', ' + fmtDate(row.date) : '') + ' (' + plural(row.checked, 'checked picture') + ')');
    }));
}

// Without a choice, keep the game with the fewest checked pictures: that leaves the most for training.
function smallestGame() {
  const games = data.games.filter(function (row) { return row.checked > 0; });
  games.sort(function (a, b) { return a.checked - b.checked; });
  return games.length ? games[0].game : null;
}

async function saveTestGame(game) {
  await tryToast(async function () {
    data = await putJSON('/api/models/test-game', { game: game });
    showAll();
  });
}

byId('repick-test-set').addEventListener('click', async function () {
  if (!confirm('Pick new test pictures? Versions scored before this cannot be compared with new ones any more.')) return;
  await tryToast(async function () {
    data = await postJSON('/api/models/test-set/repick', {});
    showAll();
    toast('New test set: ' + data.test_set.words + '.', 'good');
  });
});

byId('keep-game').addEventListener('change', function () {
  if (byId('keep-game').checked) {
    const game = smallestGame();
    if (!game) {
      toast('No game has checked pictures yet. Check some on 2 · Annotate first.', 'bad');
      byId('keep-game').checked = false;
      return;
    }
    saveTestGame(game);
  } else {
    saveTestGame(null);
  }
});
byId('test-game').addEventListener('change', function () { saveTestGame(byId('test-game').value); });

/* ---- the variations ---- */

function tickedVariations() {
  return Array.from(document.querySelectorAll('#variations input:checked')).map(function (box) { return box.value; });
}

function showVariations() {
  // start from what the last version used, else the usual four
  const last = data.versions.length ? data.versions[0].augmentations : null;
  const box = byId('variations');
  box.replaceChildren(...data.variations.map(function (item) {
    const on = last ? last.indexOf(item.key) >= 0 : item.on;
    const input = el('input', { type: 'checkbox', value: item.key, checked: on });
    input.addEventListener('change', showPicturesLine);
    return el('label', { class: 'check check-box' }, [input, item.label]);
  }));
  showPicturesLine();
}

function showPicturesLine() {
  const ticked = tickedVariations().length;
  const train = data.plan.split.counts.train;
  const about = train * (1 + ticked);
  // The zip holds the checked pictures only; the variations are made on Colab while it trains, from the list in the version.
  byId('pictures-line').textContent = 'Version ' + data.plan.number + ' would hold ' + plural(data.plan.checked, 'checked picture') +
    (ticked ? '. The ' + plural(ticked, 'variation') + ' ticked are made on Colab while it trains (the zip stays ' + plural(data.plan.checked, 'picture') +
              '), so the model sees about ' + about.toLocaleString() + ' training pictures.' : ', with no variations.');
}

/* ---- the build ---- */

function showBuild(state) {
  const card = byId('build-card');
  const running = state && state.running;
  card.hidden = !running && !(state && state.error);
  const locked = data.plan.locked_reason;
  byId('build-button').disabled = Boolean(running || locked);
  byId('build-button').textContent = running ? 'Building...' : 'Build version ' + data.plan.number + ' · ' + seasonWords(data.plan.season);
  byId('build-lock').textContent = locked || '';
  byId('build-lock').hidden = !locked || Boolean(running);
  if (!state) return;
  if (running) {
    const share = state.total ? state.done / state.total : 0;
    byId('build-bar').style.width = Math.round(100 * (state.checking ? 1 : share)) + '%';
    byId('build-title').textContent = state.checking ? 'Checking the zip reads back...' : 'Building version ' + data.plan.number + '...';
    byId('build-detail').textContent = state.total ? state.done + ' of ' + state.total + ' pictures packed' : 'Starting...';
    byId('build-left').textContent = state.checking ? '' : state.seconds_left === null || state.seconds_left === undefined ? ''
      : (state.seconds_left < 60 ? 'under a minute left' : 'about ' + Math.round(state.seconds_left / 60) + ' min left');
  } else if (state.error) {
    byId('build-title').textContent = 'The version was not built';
    byId('build-detail').textContent = state.error;
    byId('build-left').textContent = '';
    byId('build-bar').style.width = '0%';
  }
}

async function startBuild() {
  if (data.plan.locked_reason) { toast(data.plan.locked_reason, 'bad'); return; }
  const ok = await tryToast(function () { return postJSON('/api/models/build', { augmentations: tickedVariations(), season: data.plan.season }); });
  if (!ok) return;
  watchBuild();
}

function watchBuild() {
  if (stopPolling) stopPolling();
  let announced = false;
  stopPolling = pollUntil('/api/models/build', function (state) {
    showBuild(state);
    if (!state.running && state.result && !announced) {
      announced = true;             // pollUntil calls this once more with the final state: one toast, not two
      toast('Version ' + state.result.number + ' built: ' + plural(state.result.pictures, 'picture') + ', ' + state.result.megabytes + ' MB.', 'good');
      load();
    }
  }, function (state) { return !state.running; }, 1000);
}

byId('build-button').addEventListener('click', startBuild);

/* ---- the versions table ---- */

function showVersions() {
  const rows = byId('version-rows');
  byId('versions-empty').hidden = data.versions.length > 0;
  rows.replaceChildren(...data.versions.map(function (version) {
    const model = version.model
      ? el('a', { href: 'models.html' }, 'Model ' + version.model.label + (version.model.ball === null ? '' : ' · ' + version.model.ball + '%'))
      : el('span', { class: 'muted' }, 'Not trained');
    const built = version.built ? fmtDate(version.built.slice(0, 10)) : '';
    const test = version.test_set_size
      ? el('div', { class: 'small muted' }, 'scored on ' + plural(version.test_set_size, 'picture'))
      : (version.test_game ? el('div', { class: 'small muted' }, 'test game kept aside') : null);
    return el('tr', {}, [
      el('td', { class: 'num' }, [version.label || 'v' + version.number, version.imgsz ? el('div', { class: 'small muted' }, version.imgsz + ' px') : null]),
      el('td', {}, built),
      el('td', {}, [String(version.pictures), test]),
      el('td', { title: (version.games || []).join(', ') }, (version.games || []).length + ' · ' + (version.gyms === null || version.gyms === undefined ? '?' : version.gyms)),
      el('td', {}, (version.seasons || []).map(seasonWords).join(', ') || '—'),
      el('td', {}, version.variations),
      el('td', {}, model),
      el('td', {}, version.zip_url
        ? el('a', { class: 'btn btn-outline btn-sm', href: version.zip_url, download: 'dataset_v' + version.number + '.zip', title: version.zip_path || '' }, 'Download zip')
        : el('span', { class: 'muted small' }, 'zip missing')),
    ]);
  }));
}

/* ---- the games and their seasons: the season box picks what the next version is built from ---- */

function seasonWords(id) {
  if (!id || id === 'all') return 'All seasons';
  if (id === 'unassigned') return 'No season';
  const season = (data.seasons || []).find(function (row) { return row.id === id; });
  return seasonName(season ? season.name : id);
}

function showGames() {
  const select = byId('ds-season');
  const wanted = data.plan.season || 'all';
  const options = [el('option', { value: 'all' }, 'All seasons')].concat((data.seasons || []).map(function (season) {
    return el('option', { value: season.id }, 'Season ' + seasonName(season.name));
  }));
  if (data.games.some(function (row) { return row.season_id === 'unassigned'; })) options.push(el('option', { value: 'unassigned' }, 'No season'));
  select.replaceChildren(...options);
  select.value = Array.from(select.options).some(function (option) { return option.value === wanted; }) ? wanted : 'all';
  const shown = data.games.filter(function (row) { return select.value === 'all' || row.season_id === select.value; });
  const rows = shown.map(function (row) {
    return el('tr', {}, [
      el('td', {}, [row.words, row.is_test ? el('span', { class: 'chip chip-red', style: 'margin-left: 6px' }, 'test game') : null]),
      el('td', {}, seasonWords(row.season_id)),
      el('td', {}, row.date ? fmtDate(row.date) : ''),
      el('td', { class: 'num' }, String(row.checked)),
      el('td', { class: 'num' }, row.test_set ? el('span', { class: 'chip chip-red', title: 'Pictures of this game in the locked test set' }, 'Test set ' + row.test_set) : '—'),
      el('td', { class: 'num' }, String(row.unchecked)), el('td', { class: 'num' }, String(row.boxes))]);
  });
  byId('ds-games').replaceChildren(...(rows.length ? rows : [el('tr', {}, el('td', { colspan: 7, class: 'hint' }, 'No game of this season has pictures yet.'))]));
  const checked = shown.reduce(function (sum, row) { return sum + row.checked; }, 0);
  const all = data.games.reduce(function (sum, row) { return sum + row.checked; }, 0);
  byId('ds-games-line').textContent = select.value === 'all'
    ? plural(data.games.length, 'game') + ' · ' + plural(all, 'checked picture') + '. The next version uses every season together.'
    : plural(shown.length, 'game') + ' · ' + plural(checked, 'checked picture') + ' in this season, of ' + all + ' in all. The next version uses this season only.';
}

// Another season for the next version: read the plan again for it (the counts, the split and the lock change).
byId('ds-season').addEventListener('change', function () { buildSeason = byId('ds-season').value || 'all'; load(); });

/* ---- the page ---- */

function showAll() {
  showSplit();
  showGames();
  showVariations();
  showVersions();
  showBuild(data.build);
  if (data.build.running) watchBuild();
}

async function load() {
  try {
    const opening = buildSeason === null;
    if (opening) buildSeason = await pickedSeason(true).catch(function () { return 'all'; });
    data = await getJSON(withParams('/api/models/dataset', { season: buildSeason }));
    // The screen opens on the sidebar's season. When that season cannot be built yet (too few checked pictures) and
    // every season together can, it opens on All seasons instead: a greyed-out button is no place to start.
    if (opening && buildSeason !== 'all' && data.plan.locked_reason) {
      const everything = await getJSON(withParams('/api/models/dataset', { season: 'all' }));
      if (!everything.plan.locked_reason) { buildSeason = 'all'; data = everything; }
    }
  } catch (problem) {
    toast(problem.message, 'bad');
    byId('split-words').textContent = problem.message;
    return;
  }
  showAll();
}

load();
