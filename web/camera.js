/* Shot review (01c in the design; it was Camera; pipeline step 5, Reviewed). The page head (title, the score, the six
   game tabs), the game video with a playback bar (a track you click or drag with one dot per shot or suggestion,
   5-second jumps, frame steps, previous/next shot, speed, full screen, the side-panel button) and the review queue:
   the current shot or suggestion with Accept, Fix and Reject, the fix in place chips (made or miss, 2/3/FT, period),
   + Made / + Miss, then every shot and every waiting suggestion (shots, turnovers, steals, assists) in game order,
   each with its own buttons. Fix and + Made / + Miss open the Tags tab (tag.html) at this moment: the one place a
   shot's spot and jersey are set; it comes back here. "Mark the game reviewed" is step 5 done (review_done.json,
   which pipeline.py reads). Talks to /api/tag/<game>/... and /api/review/<game>. The look is in camera.css. */

renderHeader('camera');

const cam = { stem: urlParam('game'), setup: null, shots: [], points: {}, review: null, current: null, sug: null,
              boxesAt: null, boxesDrawn: null, scrubbing: false, fps: null, shooterShown: false, ourName: '' };
const video = byId('video');
const FRAME = 1 / 30;               // one frame step when the video's own frame rate is not known
const NO_SCORE = '\u2014';     // a long dash: a score nobody has given yet (never a made-up number)

function enc(text) { return encodeURIComponent(text); }
function tagBase() { return '/api/tag/' + enc(cam.stem); }
function watching() { return cam.setup ? cam.setup.watch.kind : 'game'; }
function clock(seconds) {
  seconds = Math.max(0, seconds || 0);
  const h = Math.floor(seconds / 3600), m = Math.floor(seconds / 60) % 60, s = Math.floor(seconds % 60);
  return (h ? h + ':' + String(m).padStart(2, '0') : m) + ':' + String(s).padStart(2, '0');
}
function shotTime(shot) { return shot.watch_time != null ? shot.watch_time : shot.time_s; }
function isPending(shot) { return cam.review && cam.review.pending.indexOf(shot.id) >= 0; }
function kindOf(shot) { return shot.kind === 'free throw' ? 'FT' : (shot.worth || 2) + 'PT'; }
function shotWords(shot) {
  return (shot.made ? 'Made ' : 'Miss ') + kindOf(shot) + (shot.where ? ' ' + shot.where : '') + ' · #' + (shot.number || '?') + (shot.name ? ' ' + shot.name : '');
}
function periodWords(shot) { return shot.period ? (/^\d$/.test(shot.period) ? 'Q' + shot.period : shot.period) : ''; }
function sureWords(thing) { return thing.confidence != null ? Math.round(thing.confidence * 100) + '%' : ''; }
function frameStep() { return cam.fps ? 1 / cam.fps : FRAME; }

/* ---- the queue as one list: every shot and every waiting suggestion, in game order ---- */

function waiting() { return (cam.review && cam.review.suggestions) || []; }
function items() {
  const list = cam.shots.map(function (shot) { return { shot: shot, time: shotTime(shot) }; })
    .concat(waiting().map(function (sug) { return { sug: sug, time: sug.time_s }; }));
  return list.sort(function (a, b) { return a.time - b.time; });
}
function itemPending(item) { return item.sug ? true : isPending(item.shot); }
function itemIsCurrent(item) {
  return item.sug ? !!cam.sug && cam.sug.key === item.sug.key : !!cam.current && cam.current.id === item.shot.id;
}
function itemWords(item) { return item.sug ? item.sug.words : shotWords(item.shot); }
// 'pending' (waiting for the coach), 'made' or 'miss': the colour of its dot on the track and in the list.
function itemKind(item) { return itemPending(item) ? 'pending' : item.shot.made ? 'made' : 'miss'; }
function pick(item, go) { if (item.sug) selectSuggestion(item.sug, go); else select(item.shot, go); }
// The next one waiting for the coach: the first after `after` seconds, else the first of all.
function nextPending(after) {
  const left = items().filter(itemPending);
  return left.find(function (item) { return after != null && item.time > after; }) || left[0] || null;
}
function toReview() { return cam.review ? cam.review.counts.pending + (cam.review.counts.suggestions || 0) : 0; }

/* ---- start ---- */

async function start() {
  if (!cam.stem) { notReady('Open a game first: Games › a game › Shot Review.'); return; }
  byId('back-link').href = 'game.html?game=' + enc(cam.stem);
  fillGameTabs(cam.stem, 'review');
  drawScore();
  try {
    cam.setup = await api(tagBase() + '/setup');
  } catch (problem) {
    notReady(problem.message + ' Shot Review needs the game processed (step 3) first.');
    return;
  }
  const info = cam.setup.info || {};
  byId('back-link').textContent = '← ' + (info.opponent ? 'vs ' + info.opponent : cam.stem);
  const line = (info.opponent || cam.stem) + (info.date ? ' · ' + info.date : '') + ' · Step 5 of 6 · Accept, or Fix opens Tags';
  byId('cam-line').textContent = line;
  byId('cam-line').title = line;
  showPeriods();
  ourName();
  video.src = cam.setup.watch.url;
  await reload();
  // Show the first one to review straight away, before the video has loaded (the seek waits for it).
  const first = nextPending() || items()[0];
  if (!cam.current && !cam.sug && first) { cam.current = first.shot || null; cam.sug = first.sug || null; drawList(); drawMarks(); drawCard(); }
  const t = parseFloat(urlParam('t'));
  const wanted = Number(urlParam('shot'));
  const wantedKey = urlParam('sug');
  video.addEventListener('loadedmetadata', function () {
    const shot = cam.shots.find(function (s) { return s.id === wanted; });
    const sug = waiting().find(function (s) { return s.key === wantedKey; });
    const open = nextPending() || items()[0];
    if (shot) select(shot, true); else if (sug) selectSuggestion(sug, true); else if (!isNaN(t)) seek(t); else if (open) pick(open, true);
    drawMarks();
  }, { once: true });
}

function notReady(text) {
  byId('not-ready-text').textContent = text;
  byId('not-ready').hidden = false;
  byId('cam').hidden = true;
}

async function reload() {
  const [list, review] = await Promise.all([api(tagBase() + '/shots?watching=' + enc(watching())), api('/api/review/' + enc(cam.stem))]);
  cam.shots = list.shots.slice().sort(function (a, b) { return shotTime(a) - shotTime(b); });
  cam.points = list.points || {};
  cam.review = review;
  if (cam.current) cam.current = cam.shots.find(function (s) { return s.id === cam.current.id; }) || null;
  if (cam.sug) cam.sug = waiting().find(function (s) { return s.key === cam.sug.key; }) || null;
  learnFrameRate();
  drawList();
  drawMarks();
  drawCard();
  drawDone();
  drawScore();
  drawHead();
}

// The video's frames per second, worked out from a shot or a suggestion (each has its frame and its time). Only
// for the game video itself; another view of the game may run at another rate, so the 1/30 step stays there.
function learnFrameRate() {
  if (watching() !== 'game') { cam.fps = null; return; }
  const known = cam.shots.concat(waiting()).filter(function (one) { return one.frame > 0 && one.time_s > 5; })
    .map(function (one) { return one.frame / one.time_s; }).sort(function (a, b) { return a - b; });
  const middle = known.length ? known[Math.floor(known.length / 2)] : 0;
  cam.fps = middle >= 5 && middle <= 240 ? middle : null;
}

/* ---- the page head: the score of the game ---- */

// Our name is the school's and the mascot's from the settings (the same words the sidebar shows).
function ourName() {
  if (STATIC) return;
  api('/api/branding').then(function (info) {
    cam.ourName = [info.school_name, info.mascot].filter(Boolean).join('\n');      // two lines, as the design
    drawScore();
  }).catch(function () {});
}

// The score the coach gave the game; when there is none, the points of the shots tagged so far (said so under the
// name); when there is neither, a dash on both sides.
function drawScore() {
  const setup = cam.setup || {};
  const info = setup.info || {};
  const teams = setup.teams || [];
  const ours = teams.find(function (team) { return team.ours; });
  const theirs = teams.find(function (team) { return !team.ours; });
  let us = info.score_us, them = info.score_them, from = 'Final score';
  if (us == null && them == null) {
    if (cam.shots.length && setup.our_team && setup.their_team) {
      us = cam.points[setup.our_team]; them = cam.points[setup.their_team]; from = 'Tagged shots so far';
    } else from = 'No score yet';
  }
  const squad = info.squad ? info.squad.charAt(0).toUpperCase() + info.squad.slice(1) + ' squad' : '';
  byId('score-us-name').textContent = cam.ourName || (ours && ours.name) || 'Our team';
  byId('score-them-name').textContent = info.opponent || (theirs && theirs.name) || 'Opponent';
  byId('score-us').textContent = us == null ? NO_SCORE : String(us);
  byId('score-us').className = us == null ? 'none' : '';
  byId('score-them').textContent = them == null ? NO_SCORE : String(them);
  byId('score-them').className = them == null ? 'none' : '';
  byId('score-us-sub').textContent = [squad, from].filter(Boolean).join(' · ');
  byId('head-score').title = from === 'Final score' ? 'The score of this game' : from === 'No score yet'
    ? 'No score has been given for this game yet' : 'The points of the shots tagged so far, not the final score';
}

/* ---- the video and the playback bar ---- */

function seek(seconds) {
  video.currentTime = Math.min(Math.max(0, seconds), video.duration || seconds);
}
function togglePlay() { if (video.paused) video.play().catch(function () {}); else video.pause(); }
function step(seconds) { video.pause(); seek(video.currentTime + seconds); }

function drawHead() {
  const duration = video.duration || 0;
  const share = duration ? (video.currentTime / duration) * 100 : 0;
  const period = cam.current ? periodWords(cam.current) : '';
  byId('played').style.width = share + '%';
  byId('head').style.left = share + '%';
  byId('clock').textContent = (period ? period + ' · ' : '') + clock(video.currentTime) + ' / ' + clock(duration);
  byId('play').textContent = video.paused ? '▶' : '❚❚';
  byId('score-them-sub').textContent = (period ? period + ' · ' : '') + clock(video.currentTime) + ' in the video';
  if (!video.readyState) return;      // still "Loading the video…"
  const speed = video.playbackRate !== 1 ? ' · ' + video.playbackRate + '×' : '';
  byId('cam-state').textContent = video.paused ? 'Paused' + (cam.shooterShown ? ' · shooter highlighted' : '') : 'Playing' + speed;
  byId('cam-state').className = 'sr-state' + (video.paused ? '' : ' playing');
  byId('cam-frame').textContent = 'Frame ' + Math.round(video.currentTime / frameStep()).toLocaleString('en-US')
    + (cam.fps ? ' / ' + Math.round(cam.fps) + ' per sec' : '');
}

function drawMarks() {
  const duration = video.duration || 0;
  const holder = byId('marks');
  if (!duration) { holder.replaceChildren(); return; }
  holder.replaceChildren.apply(holder, items().map(function (item) {
    return el('button', { type: 'button', class: 'mk ' + itemKind(item) + (itemIsCurrent(item) ? ' on' : ''),
                          style: 'left: ' + (item.time / duration * 100) + '%', title: clock(item.time) + ' · ' + itemWords(item),
                          'aria-label': clock(item.time) + ' · ' + itemWords(item),
                          onpointerdown: function (event) { event.stopPropagation(); },
                          onclick: function (event) { event.stopPropagation(); pick(item, true); } });
  }));
}

function scrubTo(event) {
  const rect = byId('track').getBoundingClientRect();
  const share = Math.min(1, Math.max(0, (event.clientX - rect.left) / rect.width));
  if (video.duration) seek(share * video.duration);
}
byId('track').addEventListener('pointerdown', function (event) {
  cam.scrubbing = true; video.pause(); scrubTo(event); byId('track').setPointerCapture(event.pointerId);
});
byId('track').addEventListener('pointermove', function (event) { if (cam.scrubbing) scrubTo(event); });
byId('track').addEventListener('pointerup', function () { cam.scrubbing = false; });
byId('track').addEventListener('pointercancel', function () { cam.scrubbing = false; });

function clearBoxes() { byId('boxes').replaceChildren(); cam.shooterShown = false; cam.boxesDrawn = null; }

video.addEventListener('timeupdate', drawHead);
video.addEventListener('play', function () { clearBoxes(); drawHead(); });
video.addEventListener('pause', function () { drawHead(); fetchBoxes(); });
video.addEventListener('seeked', function () { drawHead(); if (video.paused) fetchBoxes(); });
video.addEventListener('ratechange', drawHead);
video.addEventListener('loadedmetadata', function () { drawHead(); drawMarks(); });

byId('play').addEventListener('click', togglePlay);
byId('back5').addEventListener('click', function () { seek(video.currentTime - 5); });
byId('fwd5').addEventListener('click', function () { seek(video.currentTime + 5); });
byId('frame-back').addEventListener('click', function () { step(-frameStep()); });
byId('frame-fwd').addEventListener('click', function () { step(frameStep()); });
byId('prev-shot').addEventListener('click', function () { nextShot(-1); });
byId('next-shot').addEventListener('click', function () { nextShot(1); });
byId('speed').addEventListener('click', function (event) {
  const button = event.target.closest('button');
  if (!button) return;
  video.playbackRate = Number(button.dataset.v);
  setOn('speed', button.dataset.v);
});

// The previous or next one in the queue (a shot or a waiting suggestion), from where the video is now.
function nextShot(direction) {
  const now = video.currentTime;
  const list = direction > 0 ? items().filter(function (item) { return item.time > now + 0.25; })
                             : items().filter(function (item) { return item.time < now - 0.25; }).reverse();
  if (list.length) pick(list[0], true);
}

document.addEventListener('keydown', function (event) {
  if (event.target.closest('input, select, textarea') || event.ctrlKey || event.metaKey || event.altKey) return;
  const key = event.key;
  const actions = {
    ' ': togglePlay, ArrowLeft: function () { seek(video.currentTime - 5); }, ArrowRight: function () { seek(video.currentTime + 5); },
    ',': function () { step(-frameStep()); }, '.': function () { step(frameStep()); }, n: function () { nextShot(1); }, p: function () { nextShot(-1); },
    a: accept, f: fix, r: reject,
  };
  const action = actions[key] || actions[key.toLowerCase()];
  if (!action) return;
  event.preventDefault();
  action();
});

/* ---- the shooter highlighted on the paused frame ---- */

async function fetchBoxes() {
  const holder = byId('boxes');
  if (!cam.setup || !video.videoWidth) { clearBoxes(); return; }
  const at = video.currentTime;
  cam.boxesAt = at;
  // The boxes of another moment never sit on this picture while the new ones are on their way (a frame step keeps them).
  if (cam.boxesDrawn == null || Math.abs(at - cam.boxesDrawn) > 0.5) { clearBoxes(); drawHead(); }
  let reply;
  try { reply = await api(tagBase() + '/boxes?t=' + at.toFixed(2) + '&watching=' + enc(watching())); } catch (problem) { clearBoxes(); drawHead(); return; }
  if (cam.boxesAt !== at || !video.paused) return;
  const rect = video.getBoundingClientRect();
  const scale = Math.min(rect.width / cam.setup.picture.width, rect.height / cam.setup.picture.height);
  const host = byId('stage').getBoundingClientRect();
  const offX = rect.left - host.left + (rect.width - cam.setup.picture.width * scale) / 2;
  const offY = rect.top - host.top + (rect.height - cam.setup.picture.height * scale) / 2;
  const near = cam.current && Math.abs(shotTime(cam.current) - at) < 1.5 ? cam.current : null;
  let shown = false;
  holder.replaceChildren.apply(holder, reply.players.map(function (player) {
    const b = player.box;
    const shooter = near && ((near.tag != null && near.tag === player.tag) || (near.tag == null && near.team === player.team && String(near.number) === String(player.number)));
    if (shooter) shown = true;
    return el('div', { class: 'bx' + (shooter ? ' shooter' : ''),
                       style: 'left:' + (offX + b[0] * scale) + 'px;top:' + (offY + b[1] * scale) + 'px;width:' + ((b[2] - b[0]) * scale) + 'px;height:' + ((b[3] - b[1]) * scale) + 'px' },
              el('span', {}, '#' + (player.number || '?') + (shooter ? ' · shooter' : '')));
  }));
  cam.shooterShown = shown;
  cam.boxesDrawn = at;
  drawHead();
}

/* ---- the queue ---- */

function select(shot, go) {
  cam.current = shot;
  cam.sug = null;
  if (go) { video.pause(); seek(shotTime(shot)); }
  drawList(); drawMarks(); drawCard(); drawHead();
  history.replaceState(null, '', withParams('camera.html', { game: cam.stem, shot: String(shot.id) }));
}

// A suggestion the coach has not decided yet becomes the current one: the video goes to its moment.
function selectSuggestion(sug, go) {
  cam.sug = sug;
  cam.current = null;
  if (go) { video.pause(); seek(sug.time_s); }
  drawList(); drawMarks(); drawCard(); drawHead();
  history.replaceState(null, '', withParams('camera.html', { game: cam.stem, sug: sug.key }));
}

// One row of the list, as the design draws it: the dot and the words, then the time, the state and the buttons.
function row(on, kind, words, meta, buttons, onPick) {
  return el('div', { class: 'sr-row' + (on ? ' on' : ''), onclick: onPick }, [
    el('div', { class: 'sr-row-top' }, [el('span', { class: 'sr-dot ' + kind }), el('span', { class: 'sr-row-words' }, words)]),
    el('div', { class: 'sr-row-meta' }, meta.concat(buttons && buttons.length ? [el('span', { class: 'sr-acts' }, buttons)] : []))]);
}
function act(words, title, red, onPress, guess) {
  return el('button', { type: 'button', class: 'sr-act' + (red ? ' sr-act-red' : '') + (guess ? ' guess' : ''), title: title,
                        onclick: function (event) { event.stopPropagation(); onPress(); } }, words);
}

// A shot in the list. One the model proposed that waits for the coach has Accept and Reject in its row.
function shotRow(shot) {
  const pending = isPending(shot);
  const sure = sureWords(shot);
  const buttons = pending ? [act('Accept', 'Accept it as it is', true, function () { acceptShot(shot); }),
                             act('Reject', 'It is not right: take it out', false, function () { rejectShot(shot); })] : [];
  return row(cam.current && cam.current.id === shot.id, pending ? 'pending' : shot.made ? 'made' : 'miss', shotWords(shot), [
    el('span', { class: 'sr-row-time' }, [periodWords(shot), clock(shotTime(shot))].filter(Boolean).join(' · ')),
    el('span', { class: 'sr-row-state' + (pending ? '' : ' done') }, pending ? 'Pending' + (sure ? ' · ' + sure : '') : shot.source === 'coach' ? 'Tagged' : 'Accepted')],
    buttons, function () { select(shot, true); });
}

// A model's suggestion (suggestions.py) in the list: a turnover, steal or assist is accepted or rejected; a shot is
// accepted as made or as missed (the model's own guess outlined), or rejected.
function suggestionRow(s) {
  const decideWith = function (action, made) { return function () { decide(s, action, made); }; };
  const buttons = s.kind !== 'shot' ? [
    act('Accept', 'It happened like that', true, decideWith('accept')),
    act('Reject', 'It did not happen', false, decideWith('reject'))] : [
    act('Made', 'Accept it as a made shot', false, decideWith('accept', true), s.made === true),
    act('Missed', 'Accept it as a missed shot', false, decideWith('accept', false), s.made === false),
    act('Reject', 'Not a shot', false, decideWith('reject'))];
  return row(cam.sug && cam.sug.key === s.key, 'pending', s.words, [
    el('span', { class: 'sr-row-time' }, clock(s.time_s)),
    el('span', { class: 'sr-row-state' }, 'Pending · ' + sureWords(s))], buttons, function () { selectSuggestion(s, true); });
}

function drawList() {
  const holder = byId('q-items');
  const list = items();
  holder.replaceChildren.apply(holder, list.map(function (item) { return item.sug ? suggestionRow(item.sug) : shotRow(item.shot); }));
  if (!list.length) holder.appendChild(el('div', { class: 'sr-empty' }, 'No shots yet. Pause at a shot and press + Made or + Miss.'));
  keepInSight(holder.querySelector('.sr-row.on'));
  const left = toReview();
  byId('q-count').textContent = left ? left + ' to review' : plural(cam.shots.length, 'shot');
  byId('q-count').className = 'sr-pill' + (left ? '' : ' clear');
  drawSuggestions();
}

// Keep the current row in sight in the queue (the queue scrolls under the current card, which stays on top; the page
// itself never moves).
function keepInSight(on) {
  const scroller = byId('q-items').closest('.sr-q-body');
  if (!on || !scroller) return;
  const box = scroller.getBoundingClientRect(), place = on.getBoundingClientRect();
  const top = box.top + (getComputedStyle(byId('q-card')).position === 'sticky' ? byId('q-card').offsetHeight : 0);
  if (place.top < top) scroller.scrollTop -= top - place.top;
  else if (place.bottom > box.bottom) scroller.scrollTop += Math.min(place.bottom - box.bottom, place.top - top);
}

function setOn(id, value) {
  for (const button of byId(id).children) button.classList.toggle('on', button.dataset.v === value);
}
// The fix in place chips change a shot that is in the list; they are off for a suggestion nobody accepted yet.
function setChips(on) {
  ['ed-made', 'ed-kind', 'ed-period'].forEach(function (id) { for (const button of byId(id).children) button.disabled = !on; });
}

function drawCard() {
  const shot = cam.current, sug = cam.sug;
  ['accept', 'fix', 'reject'].forEach(function (id) { byId(id).disabled = !shot && !sug; });
  setChips(!!shot);
  byId('accept').textContent = 'Accept';
  byId('q-fix-label').textContent = 'Fix in place:';
  if (!shot) { setOn('ed-made', ''); setOn('ed-kind', ''); setOn('ed-period', ''); }
  if (sug) {
    const sure = sureWords(sug);
    byId('q-eyebrow').textContent = 'Current suggestion' + (sure ? ' · ' + sure : '');
    byId('q-what').textContent = sug.words;
    byId('q-sub').textContent = 'Model guess · ' + clock(sug.time_s) + ' · ' + (sug.kind !== 'shot' ? 'Accept confirms it.'
      : sug.made == null ? 'It could not tell if this one went in: press Made or Missed in the list.'
      : 'Accept takes it as ' + (sug.made ? 'made' : 'missed') + '.') + ' Fix opens Tags at this moment.';
    byId('q-fix-label').textContent = 'Fix in place, once it is accepted:';
    byId('caption').textContent = clock(sug.time_s) + ' · ' + sug.words;
    return;
  }
  if (!shot) {
    byId('q-eyebrow').textContent = 'Current shot';
    byId('q-what').textContent = items().length ? 'Choose a shot' : 'No shots tagged';
    byId('q-sub').textContent = '';
    byId('caption').textContent = '';
    return;
  }
  const pending = isPending(shot);
  const sure = sureWords(shot);
  byId('q-eyebrow').textContent = pending ? 'Current suggestion' + (sure ? ' · ' + sure : ' · waiting for you')
    : shot.source === 'coach' ? 'Current shot · tagged by you' : 'Current shot · accepted';
  byId('q-what').textContent = (shot.made ? 'Made · ' : 'Miss · ') + kindOf(shot) + ' · #' + (shot.number || '?') + (shot.name ? ' ' + shot.name : '');
  byId('q-sub').textContent = [pending && shot.source !== 'coach' ? 'Model guess' : '', periodWords(shot), clock(shotTime(shot)), shot.where, shot.team ? shot.team + ' team' : ''].filter(Boolean).join(' · ');
  byId('caption').textContent = [periodWords(shot), clock(shotTime(shot)), shot.made ? 'Made' : 'Miss', kindOf(shot) + (shot.where ? ' ' + shot.where : '')].filter(Boolean).join(' · ');
  byId('accept').textContent = pending ? 'Accept' : 'Accepted ✓';
  setOn('ed-made', shot.made ? '1' : '0');
  setOn('ed-kind', shot.kind === 'free throw' ? 'ft' : String(shot.worth || 2));
  setOn('ed-period', String(shot.period || '1'));
}

function showPeriods() {
  const holder = byId('ed-period');
  const periods = (cam.setup && cam.setup.periods) || ['1', '2', '3', '4'];
  holder.replaceChildren.apply(holder, periods.map(function (p) {
    const value = typeof p === 'object' ? String(p.value || p.id || p[0]) : String(p);
    const label = typeof p === 'object' ? String(p.label || p.name || value) : (/^\d$/.test(value) ? 'Q' + value : value);
    return el('button', { type: 'button', 'data-v': value }, label);
  }));
}

async function change(changes) {
  if (!cam.current) return;
  const shot = await tryToast(function () { return putJSON(tagBase() + '/shots/' + cam.current.id, { changes: changes, watching: watching() }); });
  if (!shot) return;
  toast('Saved: ' + shotWords(shot), 'good');
  await reload();
}

byId('ed-made').addEventListener('click', function (event) { const b = event.target.closest('button'); if (b) change({ made: b.dataset.v === '1' }); });
byId('ed-kind').addEventListener('click', function (event) {
  const b = event.target.closest('button');
  if (!b) return;
  change(b.dataset.v === 'ft' ? { kind: 'free throw', worth: null } : { kind: 'field goal', worth: Number(b.dataset.v) });
});
byId('ed-period').addEventListener('click', function (event) { const b = event.target.closest('button'); if (b) change({ period: b.dataset.v }); });

async function accept() {
  if (cam.sug) { await decide(cam.sug, 'accept'); return; }
  if (!cam.current) return;
  if (!isPending(cam.current)) { nextShot(1); return; }
  await acceptShot(cam.current);
}

// Accept a shot the model proposed (from the card, the A key or its row). When it was the current one, on to the next.
async function acceptShot(shot) {
  const at = shotTime(shot);
  const wasCurrent = !!cam.current && cam.current.id === shot.id;
  const reply = await tryToast(function () { return postJSON('/api/review/' + enc(cam.stem) + '/accept', { id: shot.id, on: true }); });
  if (!reply) return;
  cam.review = reply;
  drawList(); drawMarks(); drawCard(); drawDone();
  const next = wasCurrent ? nextPending(at) : null;
  if (next) pick(next, true);
}

function tagLink(extra) {
  return withParams('tag.html', Object.assign({ game: cam.stem, t: video.currentTime.toFixed(2), from: 'camera' }, extra || {}));
}
// Fix: shot tagging at the moment of the current one. For a shot its editor opens there; for a suggestion the
// coach tags what really happened (a shot tagged at that moment takes the suggestion off the list).
function fix() {
  if (cam.sug) location.href = tagLink({ t: cam.sug.time_s.toFixed(2) });
  else if (cam.current) location.href = tagLink({ shot: String(cam.current.id), t: String(shotTime(cam.current).toFixed(2)) });
}

async function reject() {
  if (cam.sug) { await decide(cam.sug, 'reject'); return; }
  if (!cam.current) return;
  await rejectShot(cam.current);
}

// Reject a shot: it is taken out of the game's shots (Undo last on the Tags tab brings it back).
async function rejectShot(shot) {
  const words = shotWords(shot);
  const at = shotTime(shot);
  const wasCurrent = !!cam.current && cam.current.id === shot.id;
  const done = await tryToast(function () { return deleteJSON(tagBase() + '/shots/' + shot.id); });
  if (done === undefined) return;
  toast('Rejected: ' + words + '. Undo is on the Tags tab.', 'good');
  if (wasCurrent) cam.current = null;
  await reload();
  const next = wasCurrent ? nextPending(at) : null;
  if (next) pick(next, true);
}

byId('accept').addEventListener('click', accept);
byId('fix').addEventListener('click', fix);
byId('reject').addEventListener('click', reject);
byId('add-made').addEventListener('click', function () { location.href = tagLink({ made: '1' }); });
byId('add-miss').addEventListener('click', function () { location.href = tagLink({ made: '0' }); });
// The Tags tab opens shot tagging where the video is now.
byId('game-tabs').addEventListener('click', function (event) {
  const link = event.target.closest('#gtab-tags');
  if (link) link.href = withParams('tag.html', { game: cam.stem, t: video.currentTime ? video.currentTime.toFixed(2) : null });
});

/* ---- the models' suggestions (suggestions.py): accept as made or missed, or reject ---- */

// The suggestions themselves are rows of the list (suggestionRow); here: Reject the rest, and how many were dealt with.
function drawSuggestions() {
  const counts = (cam.review && cam.review.counts) || {};
  const left = waiting().length, took = counts.suggestions_accepted || 0, out = counts.suggestions_rejected || 0;
  byId('s-box').hidden = !left;
  byId('s-items').hidden = !(left || took || out);
  byId('s-items').textContent = 'Suggested by the ball track: ' + left + ' waiting · ' + took + ' accepted · ' + out + ' rejected';
}

async function decide(suggestion, action, made) {
  const body = { key: suggestion.key, action: action };
  if (made !== undefined) body.made = made;
  const reply = await tryToast(function () { return postJSON('/api/review/' + enc(cam.stem) + '/suggestion', body); });
  if (!reply) return;
  toast(action === 'reject' ? 'Rejected: ' + suggestion.words
        : suggestion.kind !== 'shot' ? 'Confirmed: ' + suggestion.words
        : 'Added as a ' + ((made === undefined ? suggestion.made : made) ? 'made' : 'missed') + ' shot', 'good');
  const wasCurrent = !!cam.sug && cam.sug.key === suggestion.key;
  await reload();
  // The one just decided was the current one: on to the next that is waiting.
  const next = wasCurrent ? nextPending(suggestion.time_s) : null;
  if (next) pick(next, true);
}

byId('s-reject-rest').addEventListener('click', async function () {
  const reply = await tryToast(function () { return postJSON('/api/review/' + enc(cam.stem) + '/suggestion', { action: 'reject_rest' }); });
  if (!reply) return;
  toast('Rejected the suggestions that were left.', 'good');
  await reload();
});

/* ---- done ---- */

function drawDone() {
  const review = cam.review;
  if (!review) return;
  const button = byId('mark-done');
  button.textContent = review.done ? 'Reviewed ✓ · undo' : 'Mark the game reviewed';
  button.className = 'sr-done' + (review.done ? ' undo' : '');
  button.disabled = !review.done && (review.counts.pending > 0 || (review.counts.suggestions || 0) > 0);
  byId('done-words').textContent = review.done
    ? 'Step 5 done' + (review.done_at ? ' · ' + review.done_at : '') + ' · ' + review.counts.made + ' made, ' + review.counts.missed + ' missed'
    : review.counts.pending ? review.counts.pending + ' still waiting: accept, fix or reject them first.'
    : review.counts.suggestions ? review.counts.suggestions + ' suggestions still waiting: accept or reject them first.'
    : review.counts.shots + ' shots · nothing waiting';
}

byId('mark-done').addEventListener('click', async function () {
  const reply = await tryToast(function () { return postJSON('/api/review/' + enc(cam.stem) + '/done', { done: !cam.review.done }); });
  if (!reply) return;
  cam.review = reply;
  drawDone();
  toast(reply.done ? 'Step 5 done: the game is reviewed.' : 'Marked as not reviewed.', 'good');
});

window.addEventListener('resize', function () { if (video.paused) fetchBoxes(); });

/* ---- full screen and the side panel ---- */

// Full screen shows the video with its boxes and caption (Esc comes back).
byId('full-screen').addEventListener('click', function () {
  if (document.fullscreenElement) document.exitFullscreen().catch(function () {});
  else if (byId('stage').requestFullscreen) byId('stage').requestFullscreen().catch(function () {});
});
document.addEventListener('fullscreenchange', function () { if (video.paused) fetchBoxes(); });

// The side-panel button in the queue's head hides the review queue so the video takes the whole card; the same
// button beside Full screen brings it back. Remembered between visits.
function showPanel(shown) {
  remember('shot-review-panel', shown ? '1' : '0');
  byId('cam').classList.toggle('sr-no-panel', !shown);
  byId('panel-show').hidden = shown;
  if (video.paused) fetchBoxes();
}
byId('panel-hide').addEventListener('click', function () { showPanel(false); });
byId('panel-show').addEventListener('click', function () { showPanel(true); });
if (remembered('shot-review-panel') === '0') showPanel(false);

start().catch(function (problem) { notReady(problem.message); });
