/* What the Home page and the full schedule (games.html) share: one game of GET /api/pipeline as a table row (date,
   opponent, home or away, result, the six dots, the video pill, the status pill, the jump to its current step),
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

// One row of the schedule. compact=true (Home) leaves the season name out.
function schedRow(game, compact) {
  const stem = game.stem || game.pending_stem;
  const name = game.opponent || game.title || stem;
  const opponent = game.stem ? el('a', { href: 'game.html?game=' + encodeURIComponent(game.stem) }, name) : el('span', {}, name);
  const under = [];
  if (!compact && game.season_name) under.push(game.season_name);
  if (game.squad) under.push(game.squad === 'black' ? 'Black squad' : 'Red squad');
  if (game.date_is_guess) under.push('date from the file');
  const result = game.result_words ? el('span', { class: game.result === 'W' ? 'win' : game.result === 'L' ? 'loss' : 'strong' }, game.result_words) : el('span', { class: 'muted' }, '—');
  return el('tr', { id: 'sched-' + stem, 'data-stem': stem, class: game.pending_stem ? 'pending' : null }, [
    el('td', { class: 'opp' }, [opponent, under.length ? el('span', { class: 'small muted' }, under.join(' · ')) : null]),
    el('td', { class: game.date_is_guess ? 'muted' : null }, game.date_words || (game.date ? fmtDate(game.date) : '—')),
    el('td', {}, homeWords(game)),
    el('td', {}, result),
    el('td', {}, dotsOf(game)),
    el('td', { class: 'video-cell' }, videoPill(game.video)),
    el('td', {}, statusPill(game)),
    nextCell(game)]);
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
