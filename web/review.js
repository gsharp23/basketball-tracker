/* AI Review, the fifth tab of a game (?game=<stem>). The hand tags checked against the models (src/ai_review.py),
   worked out on this computer: GET /api/ai-review/<stem>?watching= gives the flags, each with a short reason, what the
   coach tagged and what the model says; POST /api/ai-review/<stem>/resolve {key, choice: mine | model | reopen}.
   The coach steps through the flags (Next open), watches each one (4 seconds before, 2 after) and resolves it. The
   AI decides nothing: "Model is right" makes only the one change the flag names. Final stats wait for the last flag. */

renderHeader('review');

const BEFORE = 4, AFTER = 2;
const ai = { stem: urlParam('game') || '', watch: { url: '', kind: 'game' }, reply: null, at: -1, clipTo: null, ourSeek: false };
const video = byId('video');

function enc(text) { return encodeURIComponent(text); }
function flagsOf() { return ai.reply ? ai.reply.flags : []; }
function watchAt(flag) { return flag.watch_time !== undefined && flag.watch_time !== null ? flag.watch_time : flag.time_s; }

async function start() {
  if (!ai.stem) { empty('Open a game first: Games › a game › AI Review.'); return; }
  fillGameTabs(ai.stem, 'ai');
  let setup;
  try {
    setup = await api('/api/tag/' + enc(ai.stem) + '/setup');
  } catch (problem) {
    empty(problem.message + ' AI Review needs the game processed (step 3) first.');
    return;
  }
  const info = setup.info || {};
  ai.watch = setup.watch;
  video.src = setup.watch.url;
  byId('ai-line').textContent = (info.opponent ? 'vs ' + info.opponent : ai.stem) + (info.date ? ' · ' + fmtDate(info.date) : '') +
    ' · your tags compared with the model, on this computer';
  document.title = 'AI Review · ' + (info.opponent ? 'vs ' + info.opponent : ai.stem) + ' · Hoops Tracker';
  if (info.season_id) byId('back-link').href = withParams('games.html', { season: info.season_id });
  await load();
}

async function load() {
  ai.reply = await api('/api/ai-review/' + enc(ai.stem) + '?watching=' + enc(ai.watch.kind));
  draw();
}

function empty(text) {
  byId('ai-empty-text').textContent = text;
  byId('ai-empty').hidden = false;
  byId('ai-grid').hidden = true;
  byId('ai-summary').hidden = true;
}

function draw() {
  const r = ai.reply;
  byId('ai-words').textContent = r.summary;
  const kinds = byId('ai-kinds');
  const words = {};
  r.flags.forEach(function (flag) { if (!flag.resolved) words[flag.kind_words] = (words[flag.kind_words] || 0) + 1; });
  kinds.replaceChildren.apply(kinds, Object.keys(words).map(function (w) { return el('span', { class: 'chip chip-yellow' }, w + ' · ' + words[w]); }));
  const gate = byId('ai-gate');
  gate.className = 'ai-gate ' + (r.open ? 'open' : 'done');
  gate.replaceChildren(r.open ? 'Stats are a draft: ' + plural(r.open, 'flag') + ' left'
                              : el('a', { href: withParams('stats.html', { game: ai.stem }) }, 'Stats are final · Game Stats →'));
  drawList();
  drawTrack();
  drawNow();
}

function drawList() {
  const list = byId('ai-list');
  if (!flagsOf().length) {
    list.replaceChildren(el('div', { class: 'hint' }, 'Nothing to check: no disagreements.'));
    return;
  }
  list.replaceChildren.apply(list, flagsOf().map(function (flag, index) {
    return el('button', { type: 'button', class: 'ai-row' + (index === ai.at ? ' on' : '') + (flag.resolved ? ' done' : ''), onclick: function () { go(index); } }, [
      el('span', { class: 'when' }, flag.clock),
      el('span', {}, [el('div', { class: 'kind' }, flag.kind_words + (flag.resolved ? ' · resolved' : '')), el('div', { class: 'what' }, flag.words)]),
      el('span', { class: 'small muted' }, flag.resolved ? (flag.resolved.choice === 'model' ? 'Model' : 'Yours') : '')]);
  }));
}

// The timeline under the video: one dot per flag where it happens (a red ring open, grey resolved).
function drawTrack() {
  const track = byId('ai-track');
  track.querySelectorAll('.ai-dot').forEach(function (dot) { dot.remove(); });
  const length = video.duration || Math.max.apply(null, [1].concat(flagsOf().map(watchAt))) * 1.05;
  flagsOf().forEach(function (flag, index) {
    track.appendChild(el('button', { type: 'button', class: 'ai-dot' + (flag.resolved ? ' done' : '') + (index === ai.at ? ' on' : ''),
                                     style: 'left: ' + Math.min(100, 100 * watchAt(flag) / length) + '%', title: flag.clock + ' · ' + flag.words,
                                     'aria-label': flag.clock + ' ' + flag.kind_words, onclick: function () { go(index); } }));
  });
}

// The flag being looked at: the reason, what you tagged and what the model says, and the three ways to settle it.
function drawNow() {
  const holder = byId('ai-now');
  const flag = flagsOf()[ai.at];
  if (!flag) {
    holder.replaceChildren(el('span', { class: 'muted' }, ai.reply && ai.reply.open ? 'Press "Next open" to step through the flags.' : 'Every flag is resolved.'));
    return;
  }
  const tags = withParams('tag.html', { game: ai.stem, t: watchAt(flag).toFixed(2), shot: flag.shot_id === null ? null : String(flag.shot_id), from: 'review' });
  const actions = [];
  if (flag.resolved) {
    actions.push(el('span', { class: 'small' }, 'Resolved: ' + (flag.resolved.choice === 'model' ? 'the model was right' : 'your tag was right') + ' · '),
                 el('button', { class: 'btn btn-outline btn-sm', type: 'button', onclick: function () { settle(flag, 'reopen', this); } }, 'Open it again'));
  } else {
    actions.push(el('button', { class: 'btn btn-red btn-sm', type: 'button', onclick: function () { settle(flag, 'mine', this); } }, 'My tag is right'));
    if (flag.fix) actions.push(el('button', { class: 'btn btn-outline btn-sm', type: 'button', onclick: function () { settle(flag, 'model', this); } }, 'Model is right'));
    actions.push(el('a', { class: 'btn btn-outline btn-sm', href: tags, title: 'Fix it by hand on the Tags tab' }, 'Fix in Tags'));
  }
  actions.push(el('button', { class: 'btn btn-outline btn-sm push', type: 'button', onclick: function () { play(flag); } }, 'Replay'));
  holder.replaceChildren(
    el('div', { class: 'reason' }, flag.clock + ' · ' + flag.words),
    el('div', { class: 'ai-compare' }, [el('div', {}, [el('b', {}, 'Your tag'), flag.mine]), el('div', {}, [el('b', {}, 'The model'), flag.model])]),
    el('div', { class: 'ai-actions' }, actions));
}

function go(index) {
  ai.at = index;
  drawList(); drawTrack(); drawNow();
  const row = byId('ai-list').children[index];
  if (row && row.scrollIntoView) row.scrollIntoView({ block: 'nearest' });
  play(flagsOf()[index]);
}

function play(flag) {
  if (!flag || !video.src) return;
  const at = watchAt(flag);
  ai.clipTo = at + AFTER;
  ai.ourSeek = true;
  video.currentTime = Math.max(0, at - BEFORE);
  video.play().catch(function () {});
}

async function settle(flag, choice, button) {
  button.disabled = true;
  const reply = await tryToast(function () { return postJSON('/api/ai-review/' + enc(ai.stem) + '/resolve', { key: flag.key, choice: choice, watching: ai.watch.kind }); });
  button.disabled = false;
  if (!reply) return;
  ai.reply = reply;
  fillGameTabs(ai.stem, 'ai');
  toast(choice === 'reopen' ? 'Flag opened again.' : choice === 'model' ? 'Changed to the model\'s call.' : 'Kept your tag.', 'good');
  draw();
  if (choice !== 'reopen') nextOpen();
}

function nextOpen() {
  const flags = flagsOf();
  for (let step = 1; step <= flags.length; step++) {
    const index = (ai.at + step + flags.length) % flags.length;
    if (!flags[index].resolved) { go(index); return; }
  }
  ai.at = -1;
  draw();
}

video.addEventListener('timeupdate', function () {
  if (ai.clipTo !== null && video.currentTime >= ai.clipTo) { video.pause(); ai.clipTo = null; }
  if (video.duration) byId('ai-played').style.width = (100 * video.currentTime / video.duration) + '%';
});
video.addEventListener('loadedmetadata', drawTrack);
// A jump the coach makes himself (the video's own bar) lets the video play on past the clip.
video.addEventListener('seeked', function () { if (ai.ourSeek) ai.ourSeek = false; else ai.clipTo = null; });
byId('ai-next').addEventListener('click', nextOpen);
byId('ai-prev').addEventListener('click', function () { if (flagsOf().length) go(Math.max(0, ai.at - 1)); });

start().catch(function (problem) { toast(problem.message, 'bad'); empty(problem.message); });
