/* The Games schedule's rows: one game of GET /api/pipeline as a table row (date, opponent, home or away, the result
   (click to type the score), the progress in words, the video pill, the jump; the detector model is a badge under the game to its current step),
   and the live refresh of the video pills from GET /api/pipeline/downloads while a download is going.
   The page calls Sched.watchDownloads(reply, reloadPage) after drawing; it polls every 2 seconds while anything is
   downloading, redraws the pills in place and reloads the page's data once a download is done. */

const Sched = {
  timer: null,
  stop: function () { clearTimeout(Sched.timer); Sched.timer = null; },
};

function homeWords(game) { return game.home === true ? 'Home' : game.home === false ? 'Away' : '—'; }

// The six dots: green for done, red for the current step, grey for the rest.
function dotsOf(game) {
  return el('span', { class: 'dots', title: game.steps.map(function (step) { return step.label + ': ' + step.state; }).join(' · ') },
            game.steps.map(function (step) { return el('i', { class: step.state }); }));
}

// The video pill: green "Uploaded" with the size, amber "Downloading 64%" with a thin bar, grey "Waiting", red "Download failed".
function videoPill(video) {
  const state = video.state;
  const kind = state === 'done' ? 'up' : (state === 'downloading' || state === 'queued') ? 'down' : state === 'failed' ? 'fail' : 'wait';
  const parts = [];
  const label = el('span', { class: 'pillw' }, [kind === 'up' ? icon('check', 12) : null, video.words || state]);
  parts.push(label);
  if (kind === 'down') parts.push(el('span', { class: 'thin' }, el('span', { style: 'width: ' + Math.max(2, Math.round(video.percent || 0)) + '%' })));
  if (kind === 'up') parts.push(el('span', { class: 'under' }, video.size_words ? 'video in, ' + video.size_words : 'video in'));
  else if (kind === 'wait') parts.push(el('span', { class: 'under' }, video.scheduled ? 'after the game' : video.script_set ? 'auto-pickup' : 'nightly download'));
  else if (kind === 'fail') parts.push(el('span', { class: 'under', title: video.message }, 'see the game'));
  return el('span', { class: 'vpill vpill-' + kind, 'data-stem': video.stem }, parts);
}

function statusPill(game) {
  return el('span', { class: 'spill spill-' + game.status_kind }, game.status_label);
}

// The jump: "Next: Mark the court" and the button that goes to that step (red when the coach has to act).
function nextCell(game) {
  const next = game.next;
  const mine = ['court', 'detections', 'reviewed'].indexOf(game.steps[game.current - 1] ? game.steps[game.current - 1].key : '') >= 0 || game.video.state === 'failed';
  const parts = [el('span', { class: 'nxt' }, ['Next: ', el('b', {}, game.done ? 'Stats' : next.label)])];
  if (game.done) {
    parts.push(el('span', { class: 'row', style: 'gap: 6px; justify-content: flex-end' }, [
      el('a', { class: 'btn btn-outline btn-sm', href: 'camera.html?game=' + encodeURIComponent(game.stem) }, 'Review'),
      el('a', { class: 'btn btn-outline btn-sm', href: next.url }, 'Stats')]));
  } else if (game.current === 1 && game.video.scheduled) {
    parts.push(el('span', { class: 'small muted' }, 'Not played yet'));
  } else if (game.current === 1 && game.video.state !== 'failed' && game.video.state !== 'waiting' && game.video.state !== 'missing') {
    parts.push(el('span', { class: 'small muted' }, 'Auto-pickup in progress'));
  } else if (game.current === 1 && game.video.state === 'failed') {
    parts.push(el('button', { class: 'btn btn-red btn-sm', type: 'button', onclick: function () { retryDownload(game, this); } }, 'Try again'));
  } else {
    parts.push(el('a', { class: 'btn btn-sm ' + (mine ? 'btn-red' : 'btn-outline'), href: next.url }, next.button));
  }
  // Colab's box score is back but the boxes or the shots are not checked yet: a second, quieter link to see it now.
  if (game.early) parts.push(el('a', { class: 'small', href: game.early.url, title: game.early.words }, 'Early stats'));
  return el('td', {}, el('div', { class: 'next-cell' }, parts));
}

async function retryDownload(game, button) {
  button.disabled = true;
  const stem = game.stem || game.pending_stem;
  const reply = await tryToast(function () { return postJSON('/api/pipeline/downloads/' + encodeURIComponent(stem) + '/start'); });
  button.disabled = false;
  if (reply) { toast('Download started again.', 'good'); if (Sched.reload) Sched.reload(); }
}

// The Progress cell: the stage in plain words first ("Needs court"), then "Step 2 of 6" and the six dots under it.
// The words carry the meaning; the colour and the dots only repeat it.
function progressCell(game) {
  const step = game.done ? 'All 6 steps done' : 'Step ' + game.current + ' of 6';
  return el('td', { class: 'progress-cell' }, [
    el('span', { class: 'spill spill-' + game.status_kind }, game.progress_words || game.status_label),
    el('span', { class: 'progress-under' }, [dotsOf(game), el('span', {}, step)])]);
}

// The model badge under each game: the detector version that processed it ("V6"), "Unknown" when the game was
// processed before versions were written down, nothing when it has not been processed. The newest version on the
// list is red, older ones blue (Sched.newestModel, set by modelsOf).
function modelPill(game) {
  const model = game.model || {};
  if (!model.label) return null;
  if (!model.known) return el('span', { class: 'model-pill', title: 'Processed before the tracker wrote the detector version down' }, 'Unknown');
  const newest = model.label === Sched.newestModel;
  return el('span', { class: 'model-pill ' + (newest ? 'v-newest' : 'v-older'), title: 'Found by detector ' + model.label }, model.label);
}

// Note the newest model version among the games (V8 over V6), so its badge stands out.
function modelsOf(games) {
  const numbers = games.map(function (game) { return game.model && game.model.known ? Number(String(game.model.label).replace(/\D/g, '')) : 0; });
  const top = Math.max.apply(null, [0].concat(numbers.filter(function (n) { return n > 0; })));
  Sched.newestModel = top ? 'V' + top : null;
}
Sched.modelsOf = modelsOf;

// The Result cell: click it to type the final score in place. Saving goes to the game (PUT /api/games/<stem>/info)
// or, for a game with no video yet, to its line on the schedule (PUT /api/seasons/<id>/schedule/<fixture>); the
// page then reads its games again, so the record and the cards follow. Both boxes empty takes the score away.
function resultCell(game) {
  const cell = el('td', { class: 'result-cell' });
  const canEdit = !game.unattached && (game.stem || (game.fixture_id && game.season_id));
  function show() {
    const words = game.result_words
      ? el('span', { class: game.result === 'W' ? 'win' : game.result === 'L' ? 'loss' : 'strong' }, game.result_words)
      : el('span', { class: 'muted' }, canEdit ? 'Add score' : '—');
    if (!canEdit) { cell.replaceChildren(words); return; }
    cell.replaceChildren(el('button', { class: 'result-edit', type: 'button', title: 'Click to type the final score', onclick: edit },
                            [words, icon('pencil', 12)]));
  }
  function edit() {
    const us = el('input', { type: 'number', min: 0, max: 300, inputmode: 'numeric', class: 'score-box', 'aria-label': 'Our score', placeholder: 'Us', value: game.score_us == null ? '' : game.score_us });
    const them = el('input', { type: 'number', min: 0, max: 300, inputmode: 'numeric', class: 'score-box', 'aria-label': 'Their score', placeholder: 'Them', value: game.score_them == null ? '' : game.score_them });
    const save = el('button', { class: 'btn btn-red btn-sm', type: 'button' }, 'Save');
    const cancel = el('button', { class: 'btn btn-outline btn-sm', type: 'button', onclick: show }, 'Cancel');
    async function send() {
      const one = us.value.trim(), two = them.value.trim();
      if ((one === '') !== (two === '')) { toast('Type both scores, or leave both empty to take the score away.', 'bad'); return; }
      const body = { score_us: one === '' ? null : Number(one), score_them: two === '' ? null : Number(two) };
      save.disabled = true;
      const path = game.stem ? '/api/games/' + encodeURIComponent(game.stem) + '/info'
        : '/api/seasons/' + encodeURIComponent(game.season_id) + '/schedule/' + encodeURIComponent(game.fixture_id);
      const reply = await tryToast(function () { return putJSON(path, body); });
      save.disabled = false;
      if (!reply) return;
      toast(one === '' ? 'Score taken away.' : 'Score saved.', 'good');
      if (Sched.reload) Sched.reload(); else show();
    }
    save.addEventListener('click', send);
    [us, them].forEach(function (box) {
      box.addEventListener('keydown', function (event) {
        if (event.key === 'Enter') send();
        if (event.key === 'Escape') show();
      });
    });
    cell.replaceChildren(el('span', { class: 'score-edit' }, [us, el('span', { class: 'muted' }, '–'), them, save, cancel]));
    us.focus();
    us.select();
  }
  show();
  return cell;
}

// One row of the schedule. compact=true (one season listed) leaves the season name out, except when every season is listed.
// A video that is not a game yet (game.unattached) says so and carries "Add this game".
function schedRow(game, compact) {
  const stem = game.stem || game.pending_stem;
  const loose = game.unattached;
  const name = loose ? loose.file || stem : game.opponent || game.title || stem;
  // A finished game opens on Game Stats (its first tab); one still in the pipeline opens on its Pipeline tab.
  const opponent = game.stem ? el('a', { href: (game.done ? 'stats.html' : 'game.html') + '?game=' + encodeURIComponent(game.stem) }, name) : el('span', {}, name);
  const under = [];
  if (loose) {
    under.push('New video · not on the schedule yet');
    if (loose.opponent_guess) under.push('looks like vs ' + loose.opponent_guess);
  }
  if (!compact && game.season_name) under.push(seasonName(game.season_name));
  if (game.squad) under.push(game.squad === 'black' ? 'Black squad' : 'Red squad');
  if (game.date_is_guess) under.push('date from the file');
  // Every season listed together: the year goes with the date, so last November is not taken for this one.
  const day = (game.date_words || (game.date ? fmtDate(game.date) : '—')) + (!compact && game.date ? ', ' + game.date.slice(0, 4) : '');
  const date = [day, game.time ? el('span', { class: 'small muted' }, game.time) : null];
  const next = loose
    ? el('td', {}, el('div', { class: 'next-cell' }, [
        el('span', { class: 'nxt' }, ['Next: ', el('b', {}, 'Add this game')]),
        el('a', { class: 'btn btn-red btn-sm', href: withParams('settings.html', { game: game.stem }) + '#add-game' }, 'Add this game')]))
    : nextCell(game);
  return el('tr', { id: 'sched-' + stem, 'data-stem': stem, class: [game.pending_stem ? 'pending' : '', loose ? 'loose' : ''].filter(Boolean).join(' ') || null }, [
    el('td', { class: 'date-cell' + (game.date_is_guess ? ' muted' : '') }, date),
    el('td', { class: 'opp' }, [opponent, under.length ? el('span', { class: 'small muted' }, under.join(' · ')) : null, modelPill(game)]),
    el('td', {}, homeWords(game)),
    resultCell(game),
    progressCell(game),
    el('td', { class: 'video-cell' }, videoPill(game.video)),
    next]);
}

// While anything downloads, ask for the downloads every 2 seconds and redraw the pills in place. A download that
// reaches "done" (or fails) makes the page read its games again, so the step moves on to Mark the court.
function watchDownloads(reply, reload) {
  Sched.stop();
  Sched.reload = reload;
  const active = reply.games.filter(function (game) { return game.video.active; });
  const waiting = reply.games.some(function (game) { return game.video.state === 'waiting' || game.video.state === 'queued'; });
  if (!active.length) {
    if (waiting) Sched.timer = setTimeout(function () { reload(); }, 30000);     // the nightly file may turn up
    return;
  }
  async function ask() {
    let downloads;
    try { downloads = await api('/api/pipeline/downloads'); } catch (problem) { return; }
    let settled = false;
    active.forEach(function (game) {
      const stem = game.stem || game.pending_stem;
      const now = downloads.downloads[stem];
      if (!now) return;
      const cell = document.querySelector('#sched-' + CSS.escape(stem) + ' .video-cell');
      if (cell) cell.replaceChildren(videoPill(now));
      const title = document.querySelector('#next-up .next-title');
      if (title && reply.current === stem && now.state === 'downloading') title.textContent = 'Downloading the video of ' + (game.opponent || stem) + ' · ' + Math.round(now.percent || 0) + '%';
      if (!now.active) settled = true;
    });
    if (settled) { reload(); return; }
    Sched.timer = setTimeout(ask, 2000);
  }
  Sched.timer = setTimeout(ask, 2000);
}
Sched.watchDownloads = watchDownloads;
