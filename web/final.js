/* Final Review, the last tab of a game (?game=<stem>). The coach's Game Footage marks matched against the AI's shots,
   one moment at a time (src/final_review.py): GET /api/final/<stem>?watching= gives every moment with its status
   (match, differs, mine_only: a shot the AI missed, not checked) and decision; PUT /api/final/<stem>/moments/<key>
   {use: mine | ai} decides one difference ("Use AI" changes the marks: a shot only the AI saw is added to them);
   POST .../lock locks the final stats once every difference has a decision, POST .../unlock takes the lock off again.
   A mark is fixed by hand on Game Footage (the link opens it at that moment). */

renderHeader('final');

const BEFORE = 4, AFTER = 2;
const fr = { stem: urlParam('game') || urlParam('name') || '', watch: { url: '', kind: 'game' }, reply: null, at: -1, clipTo: null, ourSeek: false };
const video = byId('video');

function enc(text) { return encodeURIComponent(text); }
function momentsOf() { return fr.reply ? fr.reply.moments : []; }
function watchAt(moment) { return moment.watch_time !== undefined && moment.watch_time !== null ? moment.watch_time : moment.time_s; }
function base() { return '/api/final/' + enc(fr.stem); }

async function start() {
  if (!fr.stem) { empty('Open a game first: Game Library › a game › Final review.'); return; }
  fillGameTabs(fr.stem, 'final');
  let setup;
  try {
    setup = await api('/api/footage/' + enc(fr.stem));
  } catch (problem) {
    empty(problem.message);
    return;
  }
  if (!setup.has_video) { empty('This game has no video yet. Once it is in, mark it on Game Footage; the final check with the AI is done here.'); return; }
  const info = setup.info || {};
  fr.watch = setup.watch;
  video.src = setup.watch.url;
  byId('fr-line').textContent = setup.title + (info.date ? ' · ' + fmtDate(info.date) : '') +
    ' · your marks matched against the AI\'s, one moment at a time';
  document.title = 'Final Review · ' + setup.title + ' · Hoops Tracker';
  if (setup.film) { byId('back-link').textContent = '← Training Film'; byId('back-link').href = 'random.html'; }
  else if (info.season_id) byId('back-link').href = withParams('games.html', { season: info.season_id });
  fr.reply = await api(base() + '?watching=' + enc(fr.watch.kind));
  // Open on the first difference still to decide (or the one asked for: ?t= from another tab), else the first moment.
  const wantT = parseFloat(urlParam('t'));
  const moments = momentsOf();
  let first = moments.findIndex(function (m) { return m.status === 'differs' && !m.decision; });
  if (!isNaN(wantT) && moments.length) {
    first = moments.reduce(function (best, m, i) { return Math.abs(m.time_s - wantT) < Math.abs(moments[best].time_s - wantT) ? i : best; }, 0);
  }
  fr.at = first >= 0 ? first : (moments.length ? 0 : -1);
  draw();
  if (fr.at >= 0) cue(momentsOf()[fr.at]);
}

function empty(text) {
  byId('fr-empty-text').textContent = text;
  byId('fr-empty').hidden = false;
  byId('fr-body').hidden = true;
  byId('fr-bar').hidden = true;
  byId('fr-table').hidden = true;
}

function draw() {
  drawBar();
  drawMoment();
  drawTable();
}

// The counts, and the lock (red once every difference has a decision; Unlock once locked).
function drawBar() {
  const r = fr.reply;
  byId('fr-words').textContent = r.words;
  const button = byId('fr-lock');
  button.classList.toggle('fr-unlock', !!r.locked);
  button.textContent = r.locked ? 'Unlock' : 'Lock final stats';
  button.disabled = !r.locked && !r.can_lock;
  button.title = r.locked ? 'Take the lock off: the game goes back to ready for review'
    : r.can_lock ? 'Lock the final stats: the game counts in the season totals'
    : plural(r.open, 'difference') + ' still to decide';
}

function statusWords(moment) {
  return moment.status === 'match' ? '✓ Match' : moment.status === 'differs' ? '● Differs'
    : moment.status === 'mine_only' ? '✓ AI missed it' : '— Not checked';
}

function decidedWords(moment) {
  if (!moment.decision) return '';
  const whose = moment.decision === 'ai' ? 'the AI\'s call' : 'your mark';
  return 'Decided: ' + whose + (moment.decided_on && moment.decided_on !== 'you' ? ' (on ' + moment.decided_on + ')' : '') + '.';
}

// Game Footage at this moment (a few seconds before it), with the mark lit: where a mark is fixed by hand.
function footageLink(moment) {
  return withParams('footage.html', { game: fr.stem, t: Math.max(0, watchAt(moment) - BEFORE).toFixed(2),
                                      mark: moment.shot_id === null ? null : String(moment.shot_id) });
}

// The moment being looked at: what it is, the two sides, and the three ways to settle it.
function drawMoment() {
  const moment = momentsOf()[fr.at];
  const card = byId('fr-moment');
  if (!moment) {
    card.hidden = true;
    return;
  }
  card.hidden = false;
  const label = byId('fr-label');
  label.textContent = 'Moment ' + moment.clock + ' · ' + (moment.status === 'match' ? 'Match' : moment.status === 'differs' ? 'Differs'
    : moment.status === 'mine_only' ? 'The AI missed it' : 'Not checked');
  label.classList.toggle('fr-agree', moment.status !== 'differs');
  byId('fr-title').textContent = moment.title;
  byId('fr-mine-big').textContent = moment.mine_big;
  byId('fr-mine-small').textContent = moment.mine_small;
  byId('fr-ai-big').textContent = moment.ai_big;
  byId('fr-ai-small').textContent = moment.ai_small;
  const locked = fr.reply.locked, differs = moment.status === 'differs';
  const mine = byId('fr-use-mine'), ai = byId('fr-use-ai');
  mine.disabled = locked || !differs;
  ai.disabled = locked || !moment.can_use_ai;
  // The decision taken is lit; before one is taken Use AI is lit, as the design draws it.
  mine.classList.toggle('fr-on', differs && moment.decision === 'mine');
  ai.classList.toggle('fr-on', differs && (moment.decision === 'ai' || (!moment.decision && moment.can_use_ai)));
  ai.title = moment.can_use_ai ? (moment.shot_id === null ? 'Add the AI\'s shot to your marks' : 'Change your mark to the AI\'s call')
                               : 'The AI saw no shot here: take your mark away on Game Footage if it should go';
  byId('fr-fix').href = footageLink(moment);
  byId('fr-note').textContent = locked ? 'The final stats are locked: unlock them to change a decision.'
    : !differs ? (moment.status === 'match' ? 'You and the AI agree' + (moment.used_ai ? ' (the AI\'s call was used).' : '.')
                  : moment.status === 'mine_only' ? 'You marked this shot and the AI did not see it: your mark counts, nothing to decide.'
                  : 'The AI has not looked at this game.')
    : decidedWords(moment) || (moment.differences.length ? 'They differ on ' + moment.differences.join(', ') + '.' : '');
}

// Every moment: time, type, the two sides, the status and the decision (Mine / AI / Edit for a difference).
function drawTable() {
  const rows = byId('fr-rows');
  if (!momentsOf().length) {
    rows.replaceChildren(el('div', { class: 'fr-table-none' }, 'No moments yet: nothing marked on Game Footage and nothing from the AI.'));
    return;
  }
  const locked = fr.reply.locked;
  rows.replaceChildren.apply(rows, momentsOf().map(function (moment, index) {
    let final;
    if (moment.status === 'differs') {
      final = [
        el('button', { type: 'button', class: 'fr-chip' + (moment.decision === 'mine' ? ' fr-on' : ''), disabled: locked || null,
                       title: 'Use your mark', onclick: function (event) { event.stopPropagation(); decide(moment, 'mine', this); } }, 'Mine'),
        el('button', { type: 'button', class: 'fr-chip' + (moment.decision === 'ai' ? ' fr-on' : ''), disabled: locked || !moment.can_use_ai || null,
                       title: moment.can_use_ai ? 'Use the AI\'s call' : 'The AI saw no shot here', onclick: function (event) { event.stopPropagation(); decide(moment, 'ai', this); } }, 'AI'),
        el('a', { class: 'fr-chip', href: footageLink(moment), title: 'Fix it by hand on Game Footage', onclick: function (event) { event.stopPropagation(); } }, 'Edit')];
    } else {
      final = [el('span', { class: 'fr-agreed' }, moment.status === 'match' ? (moment.used_ai ? 'Agreed · AI' : 'Agreed') : 'Yours')];
    }
    return el('div', { class: 'fr-row fr-rows-item' + (index === fr.at ? ' fr-current' : ''), onclick: function () { go(index); } }, [
      el('span', { class: 'fr-time' }, moment.clock),
      el('span', { class: 'fr-type' }, moment.type),
      el('span', { class: 'fr-text' + (moment.shot_id === null ? ' fr-none' : ''), title: moment.mine }, moment.mine),
      el('span', { class: 'fr-text' + (moment.proposal === null ? ' fr-none' : ''), title: moment.ai }, moment.ai),
      el('span', { class: 'fr-status' + (moment.status === 'differs' ? ' fr-differs' : moment.status === 'unchecked' ? ' fr-unchecked' : '') },
         statusWords(moment)),
      el('span', { class: 'fr-final' }, final)]);
  }));
}

function go(index) {
  if (index < 0 || index >= momentsOf().length) return;
  fr.at = index;
  drawMoment();
  drawTable();
  play(momentsOf()[index]);
}

// Put the video at a moment without playing it (on opening the page), or play it: 4 seconds before, 2 after.
function cue(moment) {
  if (!moment || !video.src) return;
  const at = Math.max(0, watchAt(moment) - BEFORE);
  fr.ourSeek = true;
  if (video.readyState >= 1) video.currentTime = at;
  else video.addEventListener('loadedmetadata', function () { fr.ourSeek = true; video.currentTime = at; }, { once: true });
}

function play(moment) {
  if (!moment || !video.src) return;
  const at = watchAt(moment);
  fr.clipTo = at + AFTER;
  fr.ourSeek = true;
  video.currentTime = Math.max(0, at - BEFORE);
  video.play().catch(function () {});
}

async function decide(moment, use, button) {
  if (button) button.disabled = true;
  const reply = await tryToast(function () { return putJSON(base() + '/moments/' + enc(moment.key), { use: use, watching: fr.watch.kind }); });
  if (button) button.disabled = false;
  if (!reply) return;
  fr.reply = reply;
  fillGameTabs(fr.stem, 'final');
  toast(use === 'ai' ? (moment.shot_id === null ? 'The AI\'s shot is in your marks now.' : 'Your mark has the AI\'s call now.') : 'Kept your mark.', 'good');
  const again = momentsOf().findIndex(function (m) { return m.key === moment.key; });
  fr.at = again >= 0 ? again : fr.at;
  draw();
  nextDifference();
}

// The next difference after this one, the undecided ones first (round to the start at the end).
function nextDifference() {
  const moments = momentsOf();
  const order = [];
  for (let step = 1; step <= moments.length; step++) order.push((fr.at + step + moments.length) % moments.length);
  const open = order.find(function (i) { return moments[i].status === 'differs' && !moments[i].decision; });
  const any = order.find(function (i) { return moments[i].status === 'differs'; });
  const index = open !== undefined ? open : any;
  if (index === undefined) { toast('No differences: you and the AI agree on every moment.', ''); return; }
  go(index);
}

async function lockOrUnlock() {
  const button = byId('fr-lock');
  const unlocking = fr.reply.locked;
  if (unlocking && !confirm('Unlock the final stats?\n\nThe game goes back to ready for review. While AI review still has open flags, ' +
                            'the game is left out of the season totals again.')) return;
  button.disabled = true;
  const reply = await tryToast(function () { return postJSON(base() + (unlocking ? '/unlock' : '/lock'), { watching: fr.watch.kind }); });
  if (!reply) { drawBar(); return; }
  fr.reply = reply;
  toast(unlocking ? 'Unlocked: the game is ready for review again.' : 'Final stats locked: the game counts in the season totals.', 'good');
  draw();
}

video.addEventListener('timeupdate', function () {
  if (fr.clipTo !== null && video.currentTime >= fr.clipTo) { video.pause(); fr.clipTo = null; }
});
// A jump the coach makes himself (the video's own bar) lets the video play on past the clip.
video.addEventListener('seeked', function () { if (fr.ourSeek) fr.ourSeek = false; else fr.clipTo = null; });
byId('fr-use-mine').addEventListener('click', function () { const m = momentsOf()[fr.at]; if (m) decide(m, 'mine', this); });
byId('fr-use-ai').addEventListener('click', function () { const m = momentsOf()[fr.at]; if (m) decide(m, 'ai', this); });
byId('fr-next').addEventListener('click', nextDifference);
byId('fr-prev').addEventListener('click', function () { if (momentsOf().length) go(Math.max(0, fr.at - 1)); });
byId('fr-lock').addEventListener('click', lockOrUnlock);

start().catch(function (problem) { toast(problem.message, 'bad'); empty(problem.message); });
