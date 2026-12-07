/* Training Film: videos that are not the coach's games, used only to train the detector. Data: GET /api/training/plan
   ("random" rows, the videos the picker offers). Add and take pictures: POST /api/training/random, which adds the
   video to the list and starts the Upload screen's picture-taking job on it. Ticks are saved by Use in next build
   (PUT /api/training/plan). Each video is also a game of its own, with the same six steps as an SCS game
   (GET /api/training/random/pipeline): its name opens its game page, where it is sent to Colab, its boxes are
   checked, it is marked on Game Footage and, once Colab's results are back, archived to Google Drive. */

renderSidebar('random');

let data = null;
let ticked = new Set();
let watching = null;       // stops the polling of a picture-taking job
let steps = {};            // stem -> its six steps (GET /api/training/random/pipeline), once read

const MONTH_NAMES = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

function shortDate(text) {
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(text || '');
  return match ? MONTH_NAMES[Number(match[2]) - 1] + ' ' + Number(match[3]) + ', ' + match[1] : '—';
}

// The status as it will be once the page's ticks are saved.
function statusOf(row) {
  if (!row.pictures) return 'Take pictures';
  if (!ticked.has(row.stem) || (data && data.plan.mix === 'scs')) return 'Left out';
  if (row.unchecked) return 'Needs confirming';
  return 'In training';
}

async function takePictures(row, button) {
  button.disabled = true;
  const reply = await tryToast(function () { return postJSON('/api/training/upload', { games: [row.stem], per_game: data.per_game, assist: true }); });
  button.disabled = false;
  if (!reply) return;
  toast('Taking pictures from ' + row.name + '. Watch it on the Upload screen.', 'good');
  watch(reply.name);
}

function statusCell(row) {
  const words = statusOf(row);
  if (words === 'Take pictures') {
    if (row.missing) return el('span', { class: 'mt-state quiet', title: 'The video is no longer in the clips folder' }, 'Video missing');
    return el('button', { class: 'mt-state todo', type: 'button', style: 'cursor: pointer', title: 'Take ' + data.per_game + ' pictures from it (the Upload screen\'s job)',
      onclick: function () { takePictures(row, this); } }, 'Take pictures');
  }
  if (words === 'Needs confirming') return el('a', { class: 'mt-state todo', href: 'annotate.html?game=' + encodeURIComponent(row.stem) }, words);
  return el('span', { class: 'mt-state' + (words === 'Left out' ? ' quiet' : '') }, words);
}

function tickBox(row) {
  const on = ticked.has(row.stem);
  return el('button', { class: 'mt-tick' + (on ? ' on' : ''), type: 'button', role: 'checkbox', 'aria-checked': on ? 'true' : 'false',
    'aria-label': 'Use ' + row.name + ' in the next build',
    onclick: function () { if (ticked.has(row.stem)) ticked.delete(row.stem); else ticked.add(row.stem); show(); } }, on ? '✓' : '');
}

// The six steps under the name, as the SCS games have them: "Step 3 of 6 · Through Colab", the dots, and Archive to
// Drive once Colab's results are back (the heavy files go to the Drive folder; Bring back is on the game page).
function pipelineLine(row) {
  const game = steps[row.stem];
  if (row.missing) return null;
  if (!game) return el('span', { class: 'mt-game-sub' }, 'Reading its steps...');
  const words = game.archived ? 'On Google Drive' : game.done ? 'All 6 steps done' : 'Step ' + game.current + ' of 6 · ' + (game.progress_words || game.status_label);
  const parts = [el('span', { class: 'dots' }, game.steps.map(function (step) { return el('i', { class: step.state, title: step.label + ': ' + step.state }); })),
                 el('span', {}, words)];
  if (!game.done && !game.archived && game.next && game.next.url) parts.push(el('a', { href: game.next.url }, game.next.button || game.next.label));
  if (game.results_back && !game.archived) {
    parts.push(el('button', { class: 'mt-link-btn', type: 'button', title: 'Move its video and heavy results to the Hoops Tracker folder on Google Drive',
                              onclick: function () { archive(row, this); } }, 'Archive to Drive'));
  }
  return el('span', { class: 'mt-game-sub mt-film-steps' }, parts);
}

async function archive(row, button) {
  if (!confirm('Move ' + row.name + ' (its video and heavy results) to Google Drive? Bring it back any time from its game page.')) return;
  button.disabled = true;
  const reply = await tryToast(function () { return postJSON('/api/archive/' + encodeURIComponent(row.stem), {}); });
  button.disabled = false;
  if (!reply) return;
  toast('Archiving ' + row.name + ' to Google Drive. Its game page shows how far.', 'good');
  loadSteps();
}

async function loadSteps() {
  try { steps = (await api('/api/training/random/pipeline')).games || {}; } catch (problem) { steps = {}; return; }
  if (data) show();
}

function videoRow(row) {
  const name = row.missing ? el('span', { class: 'mt-game', style: 'display: block; text-decoration: none', title: row.video || row.stem }, row.name)
    : el('a', { class: 'mt-game', style: 'display: block', href: 'game.html?game=' + encodeURIComponent(row.stem), title: 'Open its game page: ' + (row.video || row.stem) }, row.name);
  return el('div', { class: 'mt-grid mt-random-grid', 'data-game': row.stem }, [
    tickBox(row),
    el('span', { style: 'min-width: 0' }, [name, pipelineLine(row),
      row.notes ? el('span', { class: 'mt-game-sub', title: row.notes }, row.notes) : null]),
    el('span', { class: 'dim' }, row.level || '—'),
    el('span', { class: 'dim' }, row.source),
    el('span', { class: 'dim' }, shortDate(row.date)),
    el('span', { class: 'num' }, String(row.pictures)),
    el('span', { class: 'num' }, row.confirmed ? row.boxes.toLocaleString() : '—'),
    el('span', { class: 'dim' }, row.used_in.length ? row.used_in.join(', ') : '—'),
    statusCell(row)]);
}

function show() {
  const rows = data.random;
  const holder = byId('random-rows');
  holder.replaceChildren.apply(holder, rows.length ? rows.map(videoRow)
    : [el('div', { class: 'mt-empty' }, 'No training videos yet. Put one in the clips folder\'s ' + data.random_folder + ' folder, or add any video above.')]);
  const pictures = rows.reduce(function (sum, row) { return sum + row.pictures; }, 0);
  const inTraining = rows.filter(function (row) { return statusOf(row) === 'In training'; }).length;
  const left = rows.filter(function (row) { return statusOf(row) === 'Left out'; }).length;
  const facts = [el('span', {}, plural(rows.length, 'training video') + ' · ' + plural(pictures, 'picture')),
    el('span', {}, inTraining + ' in training · ' + left + ' left out')];
  if (data.plan.mix === 'scs') facts.push(el('span', {}, 'Training mix is SCS only: none of these is used'));
  byId('random-facts').replaceChildren.apply(byId('random-facts'), facts);
  const chosen = rows.filter(function (row) { return ticked.has(row.stem) && row.pictures; });
  byId('random-picked').replaceChildren(el('b', {}, plural(chosen.length, 'video')), ' selected · ' + plural(chosen.reduce(function (sum, row) { return sum + row.pictures; }, 0), 'picture'));
}

function showPicker() {
  const pick = byId('add-video');
  const chosen = pick.value;
  const inFolder = data.videos.filter(function (v) { return v.in_folder; });
  const others = data.videos.filter(function (v) { return !v.in_folder; });
  const groups = [el('option', { value: '' }, data.videos.length ? 'Pick a video' : 'No video left in the clips folder')];
  if (inFolder.length) groups.push(el('optgroup', { label: data.random_folder + ' folder' }, inFolder.map(function (v) { return el('option', { value: v.video }, v.stem); })));
  if (others.length) groups.push(el('optgroup', { label: 'Elsewhere in the clips folder' }, others.map(function (v) { return el('option', { value: v.video }, v.video.replace(/^clips\//, '')); })));
  pick.replaceChildren.apply(pick, groups);
  pick.value = chosen;
  byId('add-note').textContent = 'Takes ' + data.per_game + ' pictures and draws first boxes on this laptop. Then open it to send it through Colab like an SCS game.';
}

function take(reply) {
  data = reply;
  const out = new Set(reply.plan.left_out);
  ticked = new Set(reply.random.filter(function (row) { return !out.has(row.stem); }).map(function (row) { return row.stem; }));
  showPicker();
  show();
}

async function reload() { take(await api('/api/training/plan')); loadSteps(); }

// Follow the picture-taking job and refresh the table when it ends.
function watch(name) {
  if (!name) return;
  if (watching) watching();
  byId('add-hint').textContent = 'Taking pictures... this page updates when it is done.';
  watching = pollJob(name, function (info) {
    if (info.running || info.starting) return;
    byId('add-hint').textContent = 'The pictures are in. Confirm their boxes on the Annotate screen.';
    reload().catch(function () {});
  }, 5000);
}

async function add(button) {
  const video = byId('add-video').value;
  if (!video) { toast('Pick a video first.', 'bad'); return; }
  const body = { video: video, name: byId('add-name').value.trim(), level: levelPicked(), notes: byId('add-notes').value.trim(), take_pictures: true };
  button.disabled = true;
  const reply = await tryToast(function () { return postJSON('/api/training/random', body); });
  button.disabled = false;
  if (!reply) return;
  toast(reply.message, reply.job ? 'good' : '');
  byId('add-form').reset();
  await reload();
  watch(reply.job);
}

async function save(button) {
  const mine = new Set(data.random.map(function (row) { return row.stem; }));
  const others = data.plan.left_out.filter(function (stem) { return !mine.has(stem); });
  const body = { left_out: others.concat(data.random.filter(function (row) { return !ticked.has(row.stem); }).map(function (row) { return row.stem; })) };
  button.disabled = true;
  const reply = await tryToast(function () { return putJSON('/api/training/plan', body); });
  button.disabled = false;
  if (!reply) return;
  take(reply);
  toast('Saved. The next version built on Model Training follows these ticks.', 'good');
}

byId('add-go').addEventListener('click', function () { add(this); });
byId('random-save').addEventListener('click', function () { save(this); });

reload().catch(function (problem) {
  toast(problem.message, 'bad');
  byId('random-rows').replaceChildren(el('div', { class: 'mt-empty' }, problem.message));
});

// Level, as the design's switch: Varsity / MS / Other, Varsity on.
function levelPicked() { const on = byId('add-level').querySelector('button.on'); return on ? on.dataset.level : 'Varsity'; }
byId('add-level').addEventListener('click', function (event) {
  const b = event.target.closest('button');
  if (!b) return;
  for (const other of byId('add-level').querySelectorAll('button')) other.classList.toggle('on', other === b);
});
