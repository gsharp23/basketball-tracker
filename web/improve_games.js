/* Model Training > Your games in the next build: the coach's own games (from the Game Library) that train and test
   the detector. This was the SCS Training screen; its two controls live here now:
     Leave out    a game whose box is ticked is left out of the next build (every game is in until ticked, as on
                  Training Film). Saved at once: PUT /api/training/plan {"left_out": [...]}.
     Test game    the one game held back for testing, never trained on. Saved at once: PUT /api/training/plan
                  {"test_game": "<game>" or null}.
   Data: GET /api/training/plan ("scs" rows, the plan, the test game), read by improve.js into `plan`; this file
   draws the card from it (drawGames, called when the plan is in and after every save). */

const GAME_MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
let gamesSaving = Promise.resolve();      // one save at a time, in the order of the clicks

// "2025-12-09" -> "Dec 9, 2025"; a dash when no date was typed.
function gameDate(text) {
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(text || '');
  return match ? GAME_MONTHS[Number(match[2]) - 1] + ' ' + Number(match[3]) + ', ' + match[1] : '—';
}

function gameStatus(row) {
  const words = row.status;
  const cls = 'mt-state' + (words === 'Held out for testing' ? ' test' : words === 'Left out' || words === 'No pictures' ? ' quiet' : words === 'Needs confirming' ? ' todo' : '');
  if (words === 'Needs confirming') return el('a', { class: cls, href: 'annotate.html?game=' + encodeURIComponent(row.stem), title: 'Confirm its boxes on the Annotate screen' }, words);
  if (words === 'No pictures') return el('a', { class: cls, href: 'upload.html', title: 'Take pictures from it on the Upload screen' }, words);
  return el('span', { class: cls }, words);
}

// Send one change of the plan and draw what comes back (the rows' statuses are worked out by the server).
function saveGames(changes, words) {
  const note = byId('games-saved');
  note.textContent = 'Saving...';
  note.classList.remove('bad');
  gamesSaving = gamesSaving.then(async function () {
    try {
      plan = await putJSON('/api/training/plan', changes(plan));
      note.textContent = 'Saved';
      if (words) toast(words, 'good');
    } catch (problem) {
      note.textContent = 'Not saved: ' + problem.message;
      note.classList.add('bad');
      toast(problem.message, 'bad');
    }
    drawGames();
    const fact = byId('games-fact');
    if (fact && plan) fact.textContent = plan.summary.games_words;
  });
  return gamesSaving;
}

function gameTick(row) {
  const isTest = row.test_game;
  const out = !row.selected && !isTest;
  return el('button', { class: 'mt-tick' + (out ? ' on' : ''), type: 'button', role: 'checkbox', 'aria-checked': out ? 'true' : 'false',
    'aria-label': 'Leave ' + row.title + ' out of the next build', disabled: isTest,
    title: isTest ? 'The test game is never trained on' : out ? 'Left out of training. Click to use it again.' : 'In training. Tick to leave it out.',
    onclick: function () {
      saveGames(function (now) {
        const left = now.plan.left_out.filter(function (stem) { return stem !== row.stem; });
        return { left_out: out ? left : left.concat([row.stem]) };
      });
    } }, out ? '✓' : '');
}

function gameLine(row) {
  return el('div', { class: 'mt-grid mt-scs-grid' + (!row.selected && !row.test_game ? ' left-out' : ''), 'data-game': row.stem }, [
    gameTick(row),
    el('a', { class: 'mt-game', href: 'game.html?game=' + encodeURIComponent(row.stem), title: row.video }, row.title),
    el('span', { class: 'dim' }, gameDate(row.date)),
    el('span', { class: 'dim' }, row.season_name ? row.season_name.replace('-', '–') : '—'),
    el('span', { class: 'num' }, String(row.pictures)),
    el('span', { class: 'dim' }, row.pictures ? row.confirmed + ' of ' + row.pictures : '—'),
    el('span', { class: 'dim' }, row.used_in.length ? row.used_in.join(', ') : '—'),
    gameStatus(row)]);
}

function drawGames() {
  if (!plan) return;
  const rows = plan.scs;
  const holder = byId('games-rows');
  holder.replaceChildren.apply(holder, rows.length ? rows.map(gameLine)
    : [el('div', { class: 'mt-empty' }, 'No games in the Game Library yet. Add a game there, then take pictures from it (step 1).')]);
  // The test game: the games with confirmed pictures, and the one chosen now whatever it has.
  const pick = byId('test-game');
  const choices = rows.filter(function (row) { return row.confirmed || row.stem === plan.test_game; });
  pick.replaceChildren.apply(pick, [el('option', { value: '' }, 'None (test pictures from every game)')].concat(choices.map(function (row) {
    return el('option', { value: row.stem }, row.title + (row.date ? ' · ' + gameDate(row.date) : ''));
  })));
  pick.value = plan.test_game || '';
  const training = rows.filter(function (row) { return row.status === 'In training' || row.status === 'New'; }).length;
  const out = rows.filter(function (row) { return !row.selected && !row.test_game; }).length;
  byId('games-note').textContent = plural(rows.length, 'game') + ' · ' + training + ' in training' + (out ? ' · ' + out + ' left out' : '') +
    (plan.test_game ? ' · 1 held out for testing' : '');
}

byId('test-game').addEventListener('change', function () {
  const game = this.value || null;
  saveGames(function () { return { test_game: game }; }, game ? 'Test game saved. It is never trained on.' : 'No test game: the test pictures come from every game.');
});
