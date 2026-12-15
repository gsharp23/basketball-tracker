/* Model Training: the detector's versions over time, then six steps, top to bottom, one live button at a time.
   Data: GET /api/process/improve. Step 1 opens the Upload options, step 2 the Annotate screen, step 3 the Dataset
   options, step 4 the Train options (Models screen); steps 5 and 6 post straight from here. The page refreshes itself
   while something runs. Step 3 also carries the Training mix (GET/PUT /api/training/plan); under the steps is "Your
   games in the next build" (improve_games.js: the games left out and the test game); and the bottom of the page
   the plain list of every version and model (GET /api/process/versions), with Score again and Use this one. */

renderSidebar('improve');

let timer = null;
let versionsTimer = null;
let plan = null;           // GET /api/training/plan: the mix, the SCS share and the game counts

const MIX_WORDS = { scs: 'SCS only', other: 'Other only', both: 'Both' };

function progressBar(progress) {
  const bar = el('div', { class: 'mt-bar' }, el('span', { style: 'width: ' + Math.round(100 * (progress.how_far || 0)) + '%' }));
  return el('div', { style: 'display: flex; flex-direction: column; gap: 8px' }, [bar, progress.words ? el('span', { class: 'mt-bar-words' }, progress.words) : null]);
}

async function post(action, button) {
  button.disabled = true;
  const words = button.textContent;
  button.textContent = 'Working...';
  const reply = await tryToast(function () { return postJSON(action.path, action.body || {}); });
  if (reply && reply.message) toast(reply.message, 'good');
  else if (reply && reply.job) toast('Started.', 'good');
  else if (reply) toast('Done.', 'good');
  button.disabled = false;
  button.textContent = words;
  await load();
  loadVersions().catch(function () {});
}

function actionNode(step, words, action, primary) {
  const cls = 'mt-btn' + (primary ? ' mt-btn-red' : '');
  if (!action) return el('button', { class: cls + ' greyed', type: 'button', disabled: true }, words);
  if (action.kind === 'link') return el('a', { class: cls, href: action.href }, words);
  if (action.kind === 'colab') return el('a', { class: cls, href: action.href, target: '_blank', rel: 'noopener' }, words);
  return el('button', { class: cls, type: 'button', onclick: function () { post(action, this); } }, words);
}

// The list of versions and models is on this page now: a link to versions.html scrolls down to it instead.
function doneHref(href) { return href === 'versions.html' ? '#all-versions' : href; }

// The Training mix: which games the next version trains on. SCS only, Other only (the Training Film videos) or Both, and
// with Both the share of SCS pictures. The test pictures always come from the held-out SCS games.
function mixBlock() {
  if (!plan) return null;
  const mix = plan.plan.mix, share = plan.plan.scs_share;
  const seg = el('span', { class: 'mt-seg', role: 'group', 'aria-label': 'Training mix', id: 'training-mix' }, ['scs', 'other', 'both'].map(function (key) {
    return el('button', { type: 'button', class: key === mix ? 'on' : null, 'aria-pressed': key === mix ? 'true' : 'false', 'data-mix': key,
      onclick: function () { saveMix({ mix: key }); } }, MIX_WORDS[key]);
  }));
  const words = el('span', { id: 'mix-share-words' }, share + '% SCS · ' + (100 - share) + '% Other');
  const slider = el('input', { type: 'range', min: '0', max: '100', step: '5', value: String(share), id: 'mix-share', disabled: mix !== 'both',
    'aria-label': 'Share of SCS pictures', style: '--share: ' + share + '%',
    title: 'The share is kept with the plan. The build uses every picture of the chosen games; it does not drop pictures to hit the share yet.',
    oninput: function () { this.style.setProperty('--share', this.value + '%'); words.textContent = this.value + '% SCS · ' + (100 - this.value) + '% Other'; },
    onchange: function () { saveMix({ scs_share: Number(this.value) }); } });
  return el('div', { class: 'mt-mix' }, [
    el('span', { class: 'mt-mix-label' }, 'Training mix'), seg,
    el('span', { class: 'mt-share' + (mix === 'both' ? '' : ' off') }, [slider, words]),
    el('span', { class: 'mt-mix-test' }, 'Test set: held-out SCS games only'),
    el('a', { class: 'mt-side-link', href: '#games' }, 'Choose games')]);
}

async function saveMix(changes) {
  const reply = await tryToast(function () { return putJSON('/api/training/plan', changes); });
  if (!reply) return;
  plan = reply;
  drawGames();
  toast(changes.mix ? 'Training mix: ' + MIX_WORDS[changes.mix] + '. The next version is built this way.' : 'Share saved.', 'good');
  await load();
}

function stepRow(step, current) {
  const done = step.state === 'done';
  const classes = ['mt-step', done ? 'done' : '', step.state === 'locked' ? 'locked' : '', step.number === current ? 'current' : ''].filter(Boolean).join(' ');
  const title = el('div', { class: 'mt-step-title-row' }, [el('span', { class: 'mt-step-title' }, 'Step ' + step.number + ' · ' + step.title),
    step.number === current ? el('span', { class: 'mt-here' }, 'You are here') : null]);
  const text = el('div', { class: 'mt-step-body' }, [title, el('span', { class: 'mt-step-text' }, step.explanation),
    step.progress ? progressBar(step.progress) : null,
    step.note ? el('span', { class: 'mt-step-note' }, step.note) : null,
    step.number === 3 ? mixBlock() : null]);
  const side = el('div', { class: 'mt-step-side' });
  if (done) {
    side.appendChild(el('span', { class: 'mt-done' }, 'Done'));
    if (step.done_link) {
      if (step.done_link.href.indexOf('#score-') === 0) {
        const number = Number(step.done_link.href.slice(7));
        side.appendChild(el('a', { class: 'mt-side-link', href: '#', onclick: function (event) { event.preventDefault(); post({ path: '/api/process/score', body: { version: number } }, this); } }, step.done_link.words));
      } else {
        side.appendChild(el('a', { class: 'mt-side-link', href: doneHref(step.done_link.href) }, step.done_link.words));
      }
    }
  } else if (step.state === 'busy') {
    side.appendChild(el('button', { class: 'mt-btn mt-btn-red greyed', type: 'button', disabled: true }, step.button));
  } else if (step.state === 'waiting') {
    side.appendChild(el('span', { class: 'mt-waiting' }, 'Waiting for Colab'));
  } else if (step.state === 'live') {
    side.appendChild(el('div', { class: 'mt-side-buttons' }, [
      step.second ? actionNode(step, step.second.words, step.second.action, false) : null,
      actionNode(step, step.button, step.action, true)]));
  } else {
    side.appendChild(actionNode(step, step.button, null, false));
    side.appendChild(el('div', { class: 'mt-locked-reason' }, step.locked_reason || 'Locked.'));
  }
  return el('div', { class: classes, id: 'step-' + step.number }, [el('span', { class: 'mt-circle' }, done ? '✓' : String(step.number)), text, side]);
}

// The detector over time: one tile per dataset version, oldest first. The version in use is outlined in red and says
// "In use"; a version with no model yet says "Not trained". A number nobody measured is a dash, never a guess.
function metric(name, value, asPercent) {
  const known = typeof value === 'number';
  const words = !known ? '—' : asPercent ? Math.round(100 * value) + '%' : value.toFixed(2);
  return [el('span', { class: 'k' }, name), el('span', { class: 'v' + (known ? '' : ' none'), title: known ? null : name + ' was never measured for this version' }, words)];
}

// What the scores were measured on: "Tested on 1,779 boxes · 150 pictures". A set much smaller than the others says
// so in words, because a score from a handful of boxes is not to be read against one from thousands.
function testedLine(row) {
  if (row.tested_boxes == null && row.test_pictures == null) return el('div', { class: 'mt-tested none' }, el('span', {}, row.model ? 'Test set size not recorded' : 'Not tested'));
  const parts = [row.tested_boxes != null ? row.tested_boxes.toLocaleString() + ' boxes' : null, row.test_pictures != null ? plural(row.test_pictures, 'picture') : null].filter(Boolean);
  return el('div', { class: 'mt-tested' + (row.small_test ? ' small-set' : '') }, [
    el('span', {}, 'Tested on ' + parts.join(' · ')),
    row.small_test ? el('b', { title: 'Far fewer test boxes than the other versions: do not compare its scores with theirs' }, 'Small test set') : null]);
}

function historyTile(row) {
  const state = row.state === 'in_use' ? 'In use' : row.state === 'trained' ? 'Trained' : 'Not trained';
  const data = [row.pictures != null ? plural(row.pictures, 'picture') : null, row.boxes != null ? row.boxes.toLocaleString() + ' boxes' : null].filter(Boolean).join(' · ');
  const lines = [
    el('span', {}, ['Dataset built ', el('b', {}, row.built_words || '—')]),
    el('span', {}, ['Model trained ', el('b', {}, row.trained_words || '—')]),
    el('span', {}, data || 'Dataset size not recorded'),
    row.model ? el('span', {}, row.model + (row.picture_size ? ' · ' + row.picture_size + ' px' : '')) : null];
  return el('li', { class: 'mt-ver ' + (row.state === 'in_use' ? 'in-use' : row.state), 'aria-current': row.in_use ? 'true' : null }, [
    el('div', { class: 'mt-ver-top' }, [el('span', { class: 'mt-ver-label' }, row.label), el('span', { class: 'mt-pill' }, state)]),
    el('div', { class: 'mt-ver-lines' }, lines),
    // the design's order: the three names in one row, the three numbers under them
    el('div', { class: 'mt-metrics' }, (function (cells) { return cells.map(function (c) { return c[0]; }).concat(cells.map(function (c) { return c[1]; })); })(
      [metric('mAP50', row.map50, false), metric('Precision', row.precision, true), metric('Recall', row.recall, true)])),
    testedLine(row)]);
}

function showHistory(rows) {
  const holder = byId('history');
  if (!rows || !rows.length) {
    holder.replaceChildren(el('li', { class: 'mt-hint' }, 'No detector version yet. The first one appears here after step 3.'));
    byId('history-note').textContent = '';
    return;
  }
  const using = rows.find(function (row) { return row.in_use; });
  byId('history-note').textContent = plural(rows.length, 'version') + (using ? ' · ' + using.label + ' in use' : ' · none of them in use');
  holder.replaceChildren.apply(holder, rows.map(historyTile));
  const current = holder.querySelector('.in-use');
  if (current && holder.scrollWidth > holder.clientWidth) holder.scrollLeft = Math.max(0, current.offsetLeft - holder.clientWidth / 2);
}

function showFacts(head) {
  const facts = [el('span', {}, head.confirmed), el('span', {}, head.versions), el('span', {}, head.models)];
  facts.push(el('span', { id: 'games-fact' }, plan ? plan.summary.games_words : ''));
  byId('head-counts').replaceChildren.apply(byId('head-counts'), facts);
}

async function load() {
  const data = await api('/api/process/improve');
  showHistory(data.history);
  byId('status-step').textContent = data.status_line;
  const block = byId('status-block');
  block.textContent = data.block.text;
  block.className = 'mt-status-line' + (data.block.ok ? '' : ' warn');
  showFacts(data.head);
  const holder = byId('steps');
  holder.replaceChildren.apply(holder, data.steps.map(function (step) { return stepRow(step, data.current); }));
  clearTimeout(timer);
  if (data.steps.some(function (step) { return step.state === 'busy' || step.state === 'waiting'; })) timer = setTimeout(function () { load().catch(function () {}); }, 5000);
}

// The plan is read on its own: the page shows the steps first and the mix as soon as the plan is in.
async function loadPlan() {
  plan = await api('/api/training/plan');
  const fact = byId('games-fact');
  if (fact) fact.textContent = plan.summary.games_words;
  const step3 = byId('step-3');
  if (step3 && !step3.querySelector('.mt-mix')) step3.querySelector('.mt-step-body').appendChild(mixBlock());
  drawGames();        // improve_games.js: Your games in the next build
}

// ---- All versions and models: the plain list (the same as versions.html) ----

function scoreWords(score) {
  if (!score || score.map50 === null || score.map50 === undefined) return el('span', { class: 'muted' }, 'Not scored yet');
  const per = score.per_class || {};
  return el('span', {}, [el('b', {}, score.map50.toFixed(2)), el('span', { class: 'small muted' }, ' · ' + Object.keys(per).map(function (k) { return k + ' ' + per[k].toFixed(2); }).join(' · '))]);
}

async function scoreAgain(number, button) {
  button.disabled = true;
  const reply = await tryToast(function () { return postJSON('/api/process/score', { version: number }); });
  if (reply) toast('Scoring v' + number + ' with ' + reply.model + '. A few minutes.', 'good');
  button.disabled = false;
  await loadVersions();
}

async function useModel(name) {
  const ok = await tryToast(function () { return postJSON('/api/models/use', { name: name }); });
  if (!ok) return;
  toast(name + ' is the detector in use.', 'good');
  loadVersions().catch(function () {});
  load().catch(function () {});
}

async function loadVersions() {
  const data = await api('/api/process/versions');
  const scoring = data.scoring && (data.scoring.running || data.scoring.starting);
  byId('scoring-note').textContent = scoring ? 'Scoring: ' + ((data.scoring.lines || ['']).slice(-1)[0] || 'starting') : plural(data.versions.length, 'version') + ' · ' + plural(data.models.length, 'model');
  const vbody = byId('version-rows');
  vbody.replaceChildren.apply(vbody, data.versions.slice().reverse().map(function (v) {
    const model = data.models.find(function (m) { return m.version === v.number; });
    return el('tr', {}, [
      el('td', {}, [el('b', {}, v.label || 'v' + v.number), v.size_words ? el('span', { class: 'small muted' }, ' · ' + v.size_words) : null]),
      el('td', {}, fmtDate((v.built || '').slice(0, 10)) || '—'),
      el('td', {}, String(v.pictures)),
      el('td', {}, v.test_game ? v.test_game + ' kept aside' : el('span', { class: 'muted' }, 'same games')),
      el('td', { class: 'small' }, v.variations || ''),
      el('td', {}, scoreWords(v.score)),
      el('td', {}, model && v.has_zip ? el('button', { class: 'mt-btn', type: 'button', disabled: !!scoring, onclick: function () { scoreAgain(v.number, this); } }, v.score ? 'Score again' : 'Score this version')
        : el('span', { class: 'small muted' }, model ? 'no zip' : 'no model yet'))]);
  }));
  if (!data.versions.length) vbody.appendChild(el('tr', {}, el('td', { colspan: 7, class: 'muted' }, 'No version built yet.')));
  const mbody = byId('model-rows');
  mbody.replaceChildren.apply(mbody, data.models.map(function (m) {
    return el('tr', {}, [
      el('td', {}, [el('b', {}, m.label), el('span', { class: 'small muted' }, ' (' + m.name + ')')]),
      el('td', {}, m.version ? 'v' + m.version : el('span', { class: 'muted' }, 'downloaded')),
      el('td', {}, m.trained ? fmtDate(String(m.trained).slice(0, 10)) : '—'),
      el('td', {}, m.map50 !== null && m.map50 !== undefined ? el('b', {}, m.map50.toFixed(2)) : el('span', { class: 'muted' }, 'Not scored yet')),
      el('td', {}, m.in_use ? el('span', { class: 'mt-in-use' }, 'In use') : ''),
      el('td', {}, m.in_use ? '' : el('button', { class: 'mt-btn', type: 'button', onclick: function () { useModel(m.name); } }, 'Use this one'))]);
  }));
  clearTimeout(versionsTimer);
  if (scoring) versionsTimer = setTimeout(function () { loadVersions().catch(function () {}); }, 5000);
}

load().catch(function (problem) { toast(problem.message, 'bad'); byId('status-step').textContent = problem.message; });
loadPlan().catch(function () { const fact = byId('games-fact'); if (fact) fact.textContent = ''; });
loadVersions().catch(function (problem) { byId('version-rows').replaceChildren(el('tr', {}, el('td', { colspan: 7, class: 'muted' }, problem.message))); });
