/* AI Review, the tab after Game Footage (?game=<stem>). The coach's own calls lined up with the AI's shots and
   plays (src/ai_review.py), worked out on this computer: GET /api/ai-review/<stem>?watching= gives the flags, each
   with a short reason, what the coach marked and what the AI says; POST /api/ai-review/<stem>/resolve {key,
   choice: mine | model | reopen} settles one; POST .../resolve-all {kind} says "mine is right" for every open flag
   of one kind (the AI's steals, turnovers and assists come many at a time).
   The coach's calls are the marks made on Game Footage (reply.source "footage"; a game from before has tagged
   shots, "tags"). The coach steps through the flags (Next open), watches each one (4 seconds before, 2 after) and
   settles it. The AI decides nothing: "The AI is right" makes only the one change the flag names (it changes or
   adds a mark, so Game Stats follows). This is also where the AI's own shots, steals, turnovers and assists are
   accepted or turned down. Final stats wait for the last flag. */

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
    setup = await api('/api/footage/' + enc(ai.stem));
  } catch (problem) {
    empty(problem.message);
    return;
  }
  if (!setup.has_video) { empty('This game has no video yet. Once it is in, mark it on Game Footage; the differences with the AI show up here.'); return; }
  const info = setup.info || {};
  ai.watch = setup.watch;
  ai.title = setup.title;
  video.src = setup.watch.url;
  byId('ai-line').textContent = setup.title + (info.date ? ' · ' + fmtDate(info.date) : '') + ' · your marks lined up with the AI, on this computer';
  document.title = 'AI Review · ' + setup.title + ' · Hoops Tracker';
  if (setup.film) { byId('back-link').textContent = '← Training Film'; byId('back-link').href = 'random.html'; }
  else if (info.season_id) byId('back-link').href = withParams('games.html', { season: info.season_id });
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
                              : el('a', { href: withParams('final.html', { game: ai.stem }) }, 'Every flag is settled · lock on Final Review →'));
  drawBulk();
  drawList();
  drawTrack();
  drawNow();
}

// The AI's own plays come many at a time, and most are not real: one button turns down every open one of a kind.
function drawBulk() {
  const holder = byId('ai-bulk');
  const kinds = [['ai_turnover', 'turnovers'], ['ai_steal', 'steals'], ['ai_assist', 'assists']].filter(function (kind) { return (ai.reply.counts[kind[0]] || 0) > 1; });
  holder.hidden = !kinds.length;
  holder.replaceChildren.apply(holder, kinds.map(function (kind) {
    const count = ai.reply.counts[kind[0]];
    return el('button', { class: 'ai-btn', type: 'button', title: 'Turn down every one of the AI\'s ' + kind[1] + ' still open: none of them goes into your marks',
      onclick: async function () {
        if (!confirm('Turn down all ' + count + ' ' + kind[1] + ' only the AI saw?\n\nNone of them goes into your marks. Each one can be opened again.')) return;
        this.disabled = true;
        const reply = await tryToast(function () { return postJSON('/api/ai-review/' + enc(ai.stem) + '/resolve-all', { kind: kind[0], watching: ai.watch.kind }); });
        if (!reply) { this.disabled = false; return; }
        ai.reply = reply;
        fillGameTabs(ai.stem, 'ai');
        toast('Turned down ' + count + ' ' + kind[1] + '.', 'good');
        draw();
      } }, 'None of the ' + count + ' ' + kind[1]);
  }));
}

function mineWords() { return ai.reply && ai.reply.source === 'tags' ? 'tag' : 'mark'; }

function drawList() {
  const list = byId('ai-list');
  if (!flagsOf().length) {
    list.replaceChildren(el('div', { class: 'hint' }, 'Nothing to settle: no disagreements.'));
    return;
  }
  list.replaceChildren.apply(list, flagsOf().map(function (flag, index) {
    return el('button', { type: 'button', class: 'ai-row' + (index === ai.at ? ' on' : '') + (flag.resolved ? ' done' : ''), onclick: function () { go(index); } }, [
      el('span', { class: 'when' }, flag.clock),
      el('span', {}, [el('div', { class: 'kind' }, flag.kind_words + (flag.resolved ? ' · resolved' : '')), el('div', { class: 'what' }, flag.words)]),
      el('span', { class: 'small muted' }, flag.resolved ? (flag.resolved.choice === 'model' ? 'AI' : 'Yours') : '')]);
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
  // Game Footage at this moment: the one place a mark is made, changed (take it away and mark it again) or removed.
  const footage = withParams('footage.html', { game: ai.stem, t: Math.max(0, watchAt(flag) - BEFORE).toFixed(2), mark: flag.shot_id === null ? null : String(flag.shot_id) });
  const onlyAi = flag.kind === 'missing_tag' || flag.kind.indexOf('ai_') === 0;      // something only the AI saw
  const actions = [];
  if (flag.resolved) {
    actions.push(el('span', { class: 'small' }, 'Settled: ' + (flag.resolved.choice === 'model' ? 'the AI was right' : onlyAi ? 'not in the game' : 'your ' + mineWords() + ' was right') + ' · '),
                 el('button', { class: 'btn btn-outline btn-sm', type: 'button', onclick: function () { settle(flag, 'reopen', this); } }, 'Open it again'));
  } else {
    actions.push(el('button', { class: 'btn btn-red btn-sm', type: 'button', title: onlyAi ? 'It did not happen: nothing is added to your marks' : 'Keep yours as it is',
                                onclick: function () { settle(flag, 'mine', this); } }, onlyAi ? 'No, leave it out' : 'Mine is right'));
    if (flag.fix) actions.push(el('button', { class: 'btn btn-outline btn-sm', type: 'button', title: onlyAi ? 'Add it to your marks as the AI says' : 'Change yours to what the AI says',
                                              onclick: function () { settle(flag, 'model', this); } }, onlyAi ? 'Yes, add it' : 'AI is right'));
    if (ai.reply.source !== 'tags') actions.push(el('a', { class: 'btn btn-outline btn-sm', href: footage, title: 'Open Game Footage at this moment to mark it yourself' }, 'Open in Game Footage'));
  }
  actions.push(el('button', { class: 'btn btn-outline btn-sm push', type: 'button', onclick: function () { play(flag); } }, 'Replay'));
  holder.replaceChildren(
    el('div', { class: 'reason' }, flag.clock + ' · ' + flag.words),
    el('div', { class: 'ai-compare' }, [el('div', {}, [el('b', {}, 'Your ' + mineWords()), flag.mine]), el('div', {}, [el('b', {}, 'The AI'), flag.model])]),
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
  const onlyAi = flag.kind === 'missing_tag' || flag.kind.indexOf('ai_') === 0;
  toast(choice === 'reopen' ? 'Flag opened again.' : choice === 'model' ? (onlyAi ? 'Added to your marks.' : 'Changed to the AI\'s call.') : (onlyAi ? 'Left out.' : 'Kept yours.'), 'good');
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
