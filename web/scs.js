/* SCS Training: the coach's own games that train and test the detector. Data: GET /api/training/plan ("scs" rows,
   the plan, the test game). Ticking a game and changing the test game only change the page; Use in next build saves
   both with PUT /api/training/plan, and the next version built on Model Training follows them. */

renderSidebar('scs');

let data = null;           // the last GET /api/training/plan
let ticked = new Set();    // the games ticked on the page (saved or not)
let testGame = null;       // the test game picked on the page

const MONTH_NAMES = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

// "2025-12-09" -> "Dec 9, 2025"; a dash when no date was typed.
function shortDate(text) {
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(text || '');
  return match ? MONTH_NAMES[Number(match[2]) - 1] + ' ' + Number(match[3]) + ', ' + match[1] : '—';
}

// "2025-26" -> "2025–26", as the design writes a season.
function seasonWords(row) { return row.season_name ? row.season_name.replace('-', '–') : '—'; }

function gameWords(row) { return row.title + (row.date ? ' · ' + shortDate(row.date) : ''); }

// The status as it will be once the page's ticks and test game are saved.
function statusOf(row) {
  if (row.stem === testGame) return 'Held out for testing';
  if (!row.pictures) return 'No pictures';
  if (row.unchecked) return 'Needs confirming';
  if (!ticked.has(row.stem) || (data && data.plan.mix === 'other')) return 'Left out';
  return row.used_in.length ? 'In training' : 'New';
}

function statusPill(row) {
  const words = statusOf(row);
  const cls = 'mt-state' + (words === 'Held out for testing' ? ' test' : words === 'Left out' || words === 'No pictures' ? ' quiet' : words === 'Needs confirming' ? ' todo' : '');
  if (words === 'Needs confirming') return el('a', { class: cls, href: 'annotate.html?game=' + encodeURIComponent(row.stem), title: 'Confirm its boxes on the Annotate screen' }, words);
  if (words === 'No pictures') return el('a', { class: cls, href: 'upload.html', title: 'Take pictures from it on the Upload screen' }, words);
  return el('span', { class: cls }, words);
}

function tickBox(row) {
  const isTest = row.stem === testGame;
  const on = ticked.has(row.stem) && !isTest;
  return el('button', { class: 'mt-tick' + (on ? ' on' : ''), type: 'button', role: 'checkbox', 'aria-checked': on ? 'true' : 'false',
    'aria-label': 'Use ' + row.title + ' in the next build', disabled: isTest, title: isTest ? 'The test game is never trained on' : null,
    onclick: function () { if (ticked.has(row.stem)) ticked.delete(row.stem); else ticked.add(row.stem); show(); } }, on ? '✓' : '');
}

function gameRow(row) {
  return el('div', { class: 'mt-grid mt-scs-grid', 'data-game': row.stem }, [
    tickBox(row),
    el('a', { class: 'mt-game', href: 'game.html?game=' + encodeURIComponent(row.stem), title: row.video }, row.title),
    el('span', { class: 'dim' }, shortDate(row.date)),
    el('span', { class: 'dim' }, seasonWords(row)),
    el('span', { class: 'num' }, String(row.pictures)),
    el('span', { class: 'dim' }, row.pictures ? row.confirmed + ' of ' + row.pictures : '—'),
    el('span', { class: 'dim' }, row.used_in.length ? row.used_in.join(', ') : '—'),
    statusPill(row)]);
}

function showTestPick() {
  const pick = byId('test-game');
  const choices = data.scs.filter(function (row) { return row.confirmed || row.stem === testGame; });
  const options = [el('option', { value: '' }, 'None (test pictures from every game)')].concat(choices.map(function (row) {
    return el('option', { value: row.stem, selected: row.stem === testGame }, gameWords(row));
  }));
  pick.replaceChildren.apply(pick, options);
  pick.value = testGame || '';
}

function show() {
  const rows = data.scs;
  const holder = byId('scs-rows');
  holder.replaceChildren.apply(holder, rows.length ? rows.map(gameRow)
    : [el('div', { class: 'mt-empty' }, 'No games in the Game Library yet. Add a game there, then take pictures from it on Model Training.')]);
  const inTraining = rows.filter(function (row) { const s = statusOf(row); return s === 'In training' || s === 'New'; }).length;
  const held = rows.filter(function (row) { return row.stem === testGame; }).length;
  const pictures = rows.reduce(function (sum, row) { return sum + row.pictures; }, 0);
  byId('scs-facts').replaceChildren(el('span', {}, plural(rows.length, 'SCS game') + ' · ' + plural(pictures, 'picture')),
    el('span', {}, inTraining + ' in training · ' + held + ' held out for testing'));
  const chosen = rows.filter(function (row) { return ticked.has(row.stem) && row.stem !== testGame && row.pictures; });
  const count = chosen.reduce(function (sum, row) { return sum + row.pictures; }, 0);
  byId('scs-picked').replaceChildren(el('b', {}, plural(chosen.length, 'game')), ' selected · ' + plural(count, 'picture'));
}

function changed() {
  const savedOut = new Set(data.plan.left_out);
  const tickChanged = data.scs.some(function (row) { return ticked.has(row.stem) === savedOut.has(row.stem); });
  return tickChanged || (testGame || null) !== (data.test_game || null);
}

function take(reply) {
  data = reply;
  const out = new Set(reply.plan.left_out);
  ticked = new Set(reply.scs.filter(function (row) { return !out.has(row.stem); }).map(function (row) { return row.stem; }));
  testGame = reply.test_game;
  showTestPick();
  show();
}

async function save(button) {
  // left_out keeps the Training Film videos' own choices: only the SCS rows change here.
  const scsStems = new Set(data.scs.map(function (row) { return row.stem; }));
  const others = data.plan.left_out.filter(function (stem) { return !scsStems.has(stem); });
  const body = { left_out: others.concat(data.scs.filter(function (row) { return !ticked.has(row.stem); }).map(function (row) { return row.stem; })) };
  if ((testGame || null) !== (data.test_game || null)) body.test_game = testGame || null;
  button.disabled = true;
  const reply = await tryToast(function () { return putJSON('/api/training/plan', body); });
  button.disabled = false;
  if (!reply) return;
  take(reply);
  toast('Saved. The next version built on Model Training uses ' + plural(reply.summary.selected_games, 'game') + '.', 'good');
}

byId('test-game').addEventListener('change', function () { testGame = this.value || null; show(); });
byId('scs-save').addEventListener('click', function () { save(this); });
window.addEventListener('beforeunload', function (event) { if (data && changed()) { event.preventDefault(); event.returnValue = ''; } });

api('/api/training/plan').then(take).catch(function (problem) {
  toast(problem.message, 'bad');
  byId('scs-rows').replaceChildren(el('div', { class: 'mt-empty' }, problem.message));
});
