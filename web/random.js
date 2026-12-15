/* Training Film: videos that are not the coach's games, used only to train the model. Nothing is typed in: the rows
   come from the Model Training Games folder on Google Drive (GET /api/training/plan "random" rows, each with
   "on_drive", "local", "cleaned" and "working"; GET /api/training/film says where the folder is and whether Drive is
   connected). The videos being worked on come first (the server's order). Every video is in the next build unless
   its box is ticked: a tick LEAVES THE VIDEO OUT, and is saved at once (PUT /api/training/plan "left_out"); there
   is no button to press. Each video is also a game of its own, with the same
   six steps as an SCS game (GET /api/training/random/pipeline): its name opens its page, where it is copied to this
   computer, its court is marked, it is sent to Colab, its boxes are checked, it is marked on Game Footage and, once
   Colab's results are back, cleaned up (everything kept on Google Drive, the working copy of the video deleted).
   Its level (Varsity / MS / Other) is set on its own page. */

renderSidebar('random');

let data = null;
let leftOut = new Set();          // the videos whose box is ticked: left out of the next build
let saving = Promise.resolve();   // one save at a time, in the order the boxes were ticked
let watching = null;       // stops the polling of a picture-taking job
let folderWords = '';      // where the Model Training Games folder is on this computer, once read
let steps = {};            // stem -> its six steps (GET /api/training/random/pipeline), once read

const MONTH_NAMES = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

function shortDate(text) {
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(text || '');
  return match ? MONTH_NAMES[Number(match[2]) - 1] + ' ' + Number(match[3]) + ', ' + match[1] : '—';
}

// The status as the page's ticks say it.
function statusOf(row) {
  if (!row.pictures) return 'Take pictures';
  if (leftOut.has(row.stem) || (data && data.plan.mix === 'scs')) return 'Left out';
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
    // On Google Drive only: its page copies it to this computer first (step 1 of its six steps).
    if (!row.local && (row.on_drive || row.cleaned)) {
      return el('a', { class: 'mt-state quiet', href: filmLink(row), title: row.cleaned ? 'Cleaned up: everything is kept in Model Training Games on Google Drive' : 'Open it to copy it to this computer' },
                row.cleaned ? 'Cleaned up' : 'On Google Drive');
    }
    if (row.missing) return el('span', { class: 'mt-state quiet', title: 'The video is no longer in the clips folder' }, 'Video missing');
    return el('button', { class: 'mt-state todo', type: 'button', style: 'cursor: pointer', title: 'Take ' + data.per_game + ' pictures from it (the Upload screen\'s job)',
      onclick: function () { takePictures(row, this); } }, 'Take pictures');
  }
  if (words === 'Needs confirming') return el('a', { class: 'mt-state todo', href: 'annotate.html?game=' + encodeURIComponent(row.stem) }, words);
  return el('span', { class: 'mt-state' + (words === 'Left out' ? ' quiet' : '') }, words);
}

// The box of one video: empty = in the next build (as every video is until told otherwise), ticked = left out.
// A click saves at once.
function tickBox(row) {
  const out = leftOut.has(row.stem);
  return el('button', { class: 'mt-tick' + (out ? ' on' : ''), type: 'button', role: 'checkbox', 'aria-checked': out ? 'true' : 'false',
    'aria-label': 'Leave ' + row.name + ' out of the next build', title: out ? 'Left out of training. Click to use it again.' : 'In training. Tick to leave it out.',
    onclick: function () { if (leftOut.has(row.stem)) leftOut.delete(row.stem); else leftOut.add(row.stem); show(); save(); } }, out ? '✓' : '');
}

// The six steps under the name, as the SCS games have them: "Step 3 of 6 · Through Colab", the dots, and Archive to
// Drive once Colab's results are back (the heavy files go to the Drive folder; Bring back is on the game page).
function pipelineLine(row) {
  const game = steps[row.stem];
  if (row.missing) return null;
  if (!game) return el('span', { class: 'mt-game-sub' }, 'Reading its steps...');
  const words = game.archived ? 'Cleaned up · kept on Google Drive' : game.done ? 'All 6 steps done' : 'Step ' + game.current + ' of 6 · ' + (game.progress_words || game.status_label);
  const parts = [el('span', { class: 'dots' }, game.steps.map(function (step) { return el('i', { class: step.state, title: step.label + ': ' + step.state }); })),
                 el('span', {}, words)];
  if (!game.done && !game.archived && game.next && game.next.url) parts.push(el('a', { href: game.next.url }, game.next.button || game.next.label));
  if (game.results_back && !game.archived) {
    parts.push(el('button', { class: 'mt-link-btn', type: 'button', title: 'Keep everything in Model Training Games on Google Drive, then delete only the working copy of the video from this computer',
                              onclick: function () { archive(row, this); } }, 'Clean up'));
  }
  return el('span', { class: 'mt-game-sub mt-film-steps' }, parts);
}

async function archive(row, button) {
  if (!confirm('Clean up ' + row.name + '?\n\nThe video and every result are copied into Model Training Games on Google Drive and checked; they stay there for good. ' +
               'Only then the working copy of the video is deleted from this computer. The results, marks and labels stay here too.')) return;
  button.disabled = true;
  const reply = await tryToast(function () { return postJSON('/api/archive/' + encodeURIComponent(row.stem), {}); });
  button.disabled = false;
  if (!reply) return;
  toast('Cleaning up ' + row.name + '. Its page shows how far.', 'good');
  loadSteps();
}

async function loadSteps() {
  try { steps = (await api('/api/training/random/pipeline')).games || {}; } catch (problem) { steps = {}; return; }
  if (data) show();
}

function filmLink(row) { return 'game.html?game=' + encodeURIComponent(row.stem); }

// Where the video is: in the Drive folder (kept for good), on this computer (the working copy), or both.
function whereWords(row) {
  if (row.cleaned) return 'Google Drive · cleaned up';
  if (row.on_drive && row.local) return 'Google Drive + this computer';
  if (row.on_drive) return 'Google Drive';
  if (row.local) return 'This computer only';
  return 'Missing';
}

function videoRow(row) {
  const reachable = row.local || row.on_drive || row.cleaned;
  const name = !reachable ? el('span', { class: 'mt-game', style: 'display: block; text-decoration: none', title: row.video || row.stem }, row.name)
    : el('a', { class: 'mt-game', style: 'display: block', href: filmLink(row), title: 'Open its page: ' + row.stem }, row.name);
  const level = row.level ? el('span', { class: 'dim' }, row.level)
    : reachable ? el('a', { class: 'dim', href: filmLink(row), title: 'Set Varsity or MS on its page' }, 'Set level') : el('span', { class: 'dim' }, '—');
  return el('div', { class: 'mt-grid mt-random-grid' + (leftOut.has(row.stem) ? ' left-out' : '') + (row.working ? ' working' : ''), 'data-game': row.stem }, [
    tickBox(row),
    el('span', { style: 'min-width: 0' }, [name, row.working ? el('span', { class: 'mt-working', title: 'Its working copy is on this computer' }, 'Working on it') : null, pipelineLine(row),
      row.notes ? el('span', { class: 'mt-game-sub', title: row.notes }, row.notes) : null]),
    level,
    el('span', { class: 'dim' }, whereWords(row)),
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
    : [el('div', { class: 'mt-empty' }, 'No training videos yet. Put a video in the Model Training Games folder on Google Drive and it is listed here by itself.')]);
  const pictures = rows.reduce(function (sum, row) { return sum + row.pictures; }, 0);
  const inTraining = rows.filter(function (row) { return statusOf(row) === 'In training'; }).length;
  const left = rows.filter(function (row) { return statusOf(row) === 'Left out'; }).length;
  const facts = [el('span', {}, plural(rows.length, 'training video') + ' · ' + plural(pictures, 'picture')),
    el('span', {}, inTraining + ' in training · ' + left + ' left out')];
  if (data.plan.mix === 'scs') facts.push(el('span', {}, 'Training mix is SCS only: none of these is used'));
  if (folderWords) facts.push(el('span', { title: 'The list is read from this folder' }, folderWords));
  byId('random-facts').replaceChildren.apply(byId('random-facts'), facts);
  const chosen = rows.filter(function (row) { return !leftOut.has(row.stem) && row.pictures; });
  const out = rows.filter(function (row) { return leftOut.has(row.stem); }).length;
  byId('random-picked').replaceChildren(el('b', {}, plural(chosen.length, 'video')), ' in the next build · ' + plural(chosen.reduce(function (sum, row) { return sum + row.pictures; }, 0), 'picture') +
    (out ? ' · ' + out + ' left out' : ''));
}

function take(reply) {
  data = reply;
  const mine = new Set(reply.random.map(function (row) { return row.stem; }));
  leftOut = new Set(reply.plan.left_out.filter(function (stem) { return mine.has(stem); }));
  show();
}

// Where the Drive folder is, and a plain card when Google Drive is not connected (the list then shows only the
// videos on this computer).
async function showFolder() {
  let reply;
  try { reply = await api('/api/training/film'); } catch (problem) { return; }
  const card = byId('film-drive');
  card.hidden = reply.connected;
  byId('film-drive-note').textContent = reply.connected ? '' : (reply.message || '') + ' Until then only the videos on this computer are listed.';
  folderWords = reply.connected ? reply.folder || '' : '';
  if (data) show();
}

async function reload() { take(await api('/api/training/plan')); showFolder(); loadSteps(); }

// Follow the picture-taking job and refresh the table when it ends.
function watch(name) {
  if (!name) return;
  if (watching) watching();
  byId('film-hint').textContent = 'Taking pictures... this page updates when it is done.';
  watching = pollJob(name, function (info) {
    if (info.running || info.starting) return;
    byId('film-hint').textContent = 'The pictures are in. Confirm their boxes on the Annotate screen.';
    reload().catch(function () {});
  }, 5000);
}

// Save the ticks as they are now. left_out also holds the coach's own games (Model Training): those are kept as
// they are, only the training videos' ticks change here. Saves run one after another, so the last tick wins.
function save() {
  const note = byId('random-saved');
  note.textContent = 'Saving...';
  note.classList.remove('bad');
  saving = saving.then(async function () {
    const mine = new Set(data.random.map(function (row) { return row.stem; }));
    const others = data.plan.left_out.filter(function (stem) { return !mine.has(stem); });
    try {
      const reply = await putJSON('/api/training/plan', { left_out: others.concat(Array.from(leftOut)) });
      data.plan = reply.plan;
      note.textContent = 'Saved';
    } catch (problem) {
      note.textContent = 'Not saved: ' + problem.message;
      note.classList.add('bad');
    }
  });
  return saving;
}

reload().catch(function (problem) {
  toast(problem.message, 'bad');
  byId('random-rows').replaceChildren(el('div', { class: 'mt-empty' }, problem.message));
});
