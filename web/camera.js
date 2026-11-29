/* Camera (pipeline step 5, Reviewed). The game video with a playback bar (play/pause, 5-second jumps, frame steps,
   previous/next shot, speed, a track you click or drag to scrub, the shots as markers on it) and the review queue:
   Accept, fix in place (made or miss, 2/3/FT, period), Reject (delete; the Tag screen's undo brings it back).
   Fix and + Made / + Miss open the Tag screen (tag.html) at this moment: the one place a shot's spot and jersey are
   set; it comes back here. Made and missed shots only. Talks to /api/tag/<game>/... and /api/review/<game>. */

renderHeader('camera');

const cam = { stem: urlParam('game'), setup: null, shots: [], review: null, current: null, boxesAt: null, scrubbing: false };
const video = byId('video');
const FRAME = 1 / 30;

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

/* ---- start ---- */

async function start() {
  if (!cam.stem) { notReady('Open a game first: Home › a game › Reviewed.'); return; }
  byId('back-link').href = 'game.html?game=' + enc(cam.stem);
  byId('link-stats').href = 'stats.html?game=' + enc(cam.stem);
  try {
    cam.setup = await api(tagBase() + '/setup');
  } catch (problem) {
    notReady(problem.message + ' Camera review needs the game processed (step 3) first.');
    return;
  }
  const info = cam.setup.info || {};
  byId('back-link').textContent = '← ' + (info.opponent ? 'vs ' + info.opponent : cam.stem);
  byId('cam-line').textContent = 'Camera · ' + (info.opponent || cam.stem) + (info.date ? ' · ' + info.date : '') + ' · Step 5 of 6 · Accept, fix in place, or Fix to open shot tagging';
  showPeriods();
  video.src = cam.setup.watch.url;
  await reload();
  // Show the first shot to review straight away, before the video has loaded (the seek waits for it).
  if (!cam.current && cam.shots.length) { cam.current = firstPending() || cam.shots[0]; drawList(); drawCard(); }
  const t = parseFloat(urlParam('t'));
  const wanted = Number(urlParam('shot'));
  video.addEventListener('loadedmetadata', function () {
    const shot = cam.shots.find(function (s) { return s.id === wanted; });
    if (shot) select(shot, true); else if (!isNaN(t)) seek(t); else if (cam.shots.length) select(firstPending() || cam.shots[0], true);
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
  cam.review = review;
  if (cam.current) cam.current = cam.shots.find(function (s) { return s.id === cam.current.id; }) || null;
  drawList();
  drawSuggestions();
  drawMarks();
  drawCard();
  drawDone();
}

function firstPending() { return cam.shots.find(isPending); }

/* ---- the video and the playback bar ---- */

function seek(seconds) {
  video.currentTime = Math.min(Math.max(0, seconds), video.duration || seconds);
}
function togglePlay() { if (video.paused) video.play().catch(function () {}); else video.pause(); }
function step(seconds) { video.pause(); seek(video.currentTime + seconds); }

function drawHead() {
  const duration = video.duration || 0;
  const share = duration ? (video.currentTime / duration) * 100 : 0;
  byId('played').style.width = share + '%';
  byId('head').style.left = share + '%';
  byId('clock').textContent = (cam.current ? periodWords(cam.current) + ' · ' : '') + clock(video.currentTime) + ' / ' + clock(duration);
  byId('play').textContent = video.paused ? '▶' : '❚❚';
  byId('cam-state').textContent = video.paused ? '● Paused' + (cam.current ? ' · shooter highlighted' : '') : 'Playing';
  byId('cam-frame').textContent = 'Frame ' + Math.round(video.currentTime / FRAME).toLocaleString('en-US');
}

function drawMarks() {
  const duration = video.duration || 0;
  const holder = byId('marks');
  if (!duration) { holder.replaceChildren(); return; }
  holder.replaceChildren.apply(holder, cam.shots.map(function (shot) {
    const kind = isPending(shot) ? 'pending' : shot.made ? 'made' : 'miss';
    return el('button', { type: 'button', class: 'mk ' + kind + (cam.current && cam.current.id === shot.id ? ' on' : ''),
                          style: 'left: ' + (shotTime(shot) / duration * 100) + '%', title: clock(shotTime(shot)) + ' · ' + shotWords(shot),
                          onclick: function (event) { event.stopPropagation(); select(shot, true); } });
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

video.addEventListener('timeupdate', drawHead);
video.addEventListener('play', drawHead);
video.addEventListener('pause', function () { drawHead(); fetchBoxes(); });
video.addEventListener('seeked', function () { drawHead(); if (video.paused) fetchBoxes(); });
video.addEventListener('loadedmetadata', function () { drawHead(); drawMarks(); });

byId('play').addEventListener('click', togglePlay);
byId('back5').addEventListener('click', function () { seek(video.currentTime - 5); });
byId('fwd5').addEventListener('click', function () { seek(video.currentTime + 5); });
byId('frame-back').addEventListener('click', function () { step(-FRAME); });
byId('frame-fwd').addEventListener('click', function () { step(FRAME); });
byId('prev-shot').addEventListener('click', function () { nextShot(-1); });
byId('next-shot').addEventListener('click', function () { nextShot(1); });
byId('speed').addEventListener('change', function () { video.playbackRate = Number(this.value); });

function nextShot(direction) {
  const now = video.currentTime;
  const list = direction > 0 ? cam.shots.filter(function (s) { return shotTime(s) > now + 0.25; })
                             : cam.shots.filter(function (s) { return shotTime(s) < now - 0.25; }).reverse();
  if (list.length) select(list[0], true);
}

document.addEventListener('keydown', function (event) {
  if (event.target.closest('input, select, textarea') || event.ctrlKey || event.metaKey || event.altKey) return;
  const key = event.key;
  const actions = {
    ' ': togglePlay, ArrowLeft: function () { seek(video.currentTime - 5); }, ArrowRight: function () { seek(video.currentTime + 5); },
    ',': function () { step(-FRAME); }, '.': function () { step(FRAME); }, n: function () { nextShot(1); }, p: function () { nextShot(-1); },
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
  if (!cam.setup || !video.videoWidth) { holder.replaceChildren(); return; }
  const at = video.currentTime;
  cam.boxesAt = at;
  let reply;
  try { reply = await api(tagBase() + '/boxes?t=' + at.toFixed(2) + '&watching=' + enc(watching())); } catch (problem) { holder.replaceChildren(); return; }
  if (cam.boxesAt !== at || !video.paused) return;
  const rect = video.getBoundingClientRect();
  const scale = Math.min(rect.width / cam.setup.picture.width, rect.height / cam.setup.picture.height);
  const host = byId('stage').getBoundingClientRect();
  const offX = rect.left - host.left + (rect.width - cam.setup.picture.width * scale) / 2;
  const offY = rect.top - host.top + (rect.height - cam.setup.picture.height * scale) / 2;
  const near = cam.current && Math.abs(shotTime(cam.current) - at) < 1.5 ? cam.current : null;
  holder.replaceChildren.apply(holder, reply.players.map(function (player) {
    const b = player.box;
    const shooter = near && ((near.tag != null && near.tag === player.tag) || (near.tag == null && near.team === player.team && String(near.number) === String(player.number)));
    return el('div', { class: 'bx' + (shooter ? ' shooter' : ''),
                       style: 'left:' + (offX + b[0] * scale) + 'px;top:' + (offY + b[1] * scale) + 'px;width:' + ((b[2] - b[0]) * scale) + 'px;height:' + ((b[3] - b[1]) * scale) + 'px' },
              el('span', {}, '#' + (player.number || '?') + (shooter ? ' · shooter' : '')));
  }));
}

/* ---- the queue ---- */

function select(shot, go) {
  cam.current = shot;
  if (go) { video.pause(); seek(shotTime(shot)); }
  drawList(); drawMarks(); drawCard(); drawHead();
  history.replaceState(null, '', withParams('camera.html', { game: cam.stem, shot: String(shot.id) }));
}

function drawList() {
  const holder = byId('q-items');
  holder.replaceChildren.apply(holder, cam.shots.map(function (shot) {
    const pending = isPending(shot);
    return el('div', { class: 'q-item' + (cam.current && cam.current.id === shot.id ? ' on' : ''), onclick: function () { select(shot, true); } }, [
      el('span', { class: 'sq ' + (pending ? 'pending' : shot.made ? 'made' : '') }),
      el('div', {}, [el('div', {}, shotWords(shot)), el('div', { class: 'sub' }, [periodWords(shot), clock(shotTime(shot))].filter(Boolean).join(' · '))]),
      el('span', { class: 'sub' }, pending ? 'Pending' : shot.source === 'coach' ? 'Tagged' : 'Accepted')]);
  }));
  if (!cam.shots.length) holder.appendChild(el('div', { class: 'hint', style: 'padding: 10px 16px' }, 'No shots yet. Pause at a shot and press + Made or + Miss.'));
  const pending = cam.review ? cam.review.counts.pending : 0;
  byId('q-count').textContent = pending ? pending + ' to review' : cam.shots.length + ' shots';
  byId('q-count').className = 'chip ' + (pending ? 'chip-red' : 'chip-green');
}

function setOn(id, value) {
  for (const button of byId(id).children) button.classList.toggle('on', button.dataset.v === value);
}

function drawCard() {
  const shot = cam.current;
  ['accept', 'fix', 'reject'].forEach(function (id) { byId(id).disabled = !shot; });
  if (!shot) {
    byId('q-what').textContent = cam.shots.length ? 'Choose a shot' : 'No shots tagged';
    byId('q-sub').textContent = '';
    byId('caption').textContent = '';
    return;
  }
  const pending = isPending(shot);
  byId('q-eyebrow').textContent = pending ? 'Suggestion · waiting for you' : shot.source === 'coach' ? 'Tagged by you' : 'Accepted';
  byId('q-what').textContent = (shot.made ? 'Made · ' : 'Miss · ') + kindOf(shot) + ' · #' + (shot.number || '?') + (shot.name ? ' ' + shot.name : '');
  byId('q-sub').textContent = [periodWords(shot), clock(shotTime(shot)), shot.where, shot.team ? shot.team + ' team' : ''].filter(Boolean).join(' · ');
  byId('caption').textContent = [periodWords(shot), clock(shotTime(shot)), shot.made ? 'Made' : 'Miss', kindOf(shot)].filter(Boolean).join(' · ');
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
  if (!cam.current) return;
  if (!isPending(cam.current)) { nextShot(1); return; }
  const reply = await tryToast(function () { return postJSON('/api/review/' + enc(cam.stem) + '/accept', { id: cam.current.id, on: true }); });
  if (!reply) return;
  cam.review = reply;
  drawList(); drawMarks(); drawCard(); drawDone();
  const next = firstPending();
  if (next) select(next, true);
}

function tagLink(extra) {
  return withParams('tag.html', Object.assign({ game: cam.stem, t: video.currentTime.toFixed(2), from: 'camera' }, extra || {}));
}
function fix() { if (cam.current) location.href = tagLink({ shot: String(cam.current.id), t: String(shotTime(cam.current).toFixed(2)) }); }

async function reject() {
  if (!cam.current) return;
  const words = shotWords(cam.current);
  const done = await tryToast(function () { return deleteJSON(tagBase() + '/shots/' + cam.current.id); });
  if (done === undefined) return;
  toast('Rejected: ' + words + '. Undo is on the Tag screen.', 'good');
  cam.current = null;
  await reload();
  const next = firstPending();
  if (next) select(next, true);
}

byId('accept').addEventListener('click', accept);
byId('fix').addEventListener('click', fix);
byId('reject').addEventListener('click', reject);
byId('add-made').addEventListener('click', function () { location.href = tagLink({ made: '1' }); });
byId('add-miss').addEventListener('click', function () { location.href = tagLink({ made: '0' }); });

/* ---- the models' suggestions (suggestions.py): accept as made or missed, or reject ---- */

function drawSuggestions() {
  const waiting = (cam.review && cam.review.suggestions) || [];
  byId('s-box').hidden = !waiting.length;
  const holder = byId('s-items');
  holder.replaceChildren.apply(holder, waiting.map(function (s) {
    const sure = Math.round((s.confidence || 0) * 100);
    const go = function () { seek(s.time_s); };
    return el('div', { class: 's-item' }, [
      el('div', { onclick: go, style: 'cursor: pointer' }, [el('div', {}, s.words),
        el('div', { class: 'sub small muted' }, clock(s.time_s) + ' · ' + sure + '% sure')]),
      s.kind !== 'shot' ? el('div', { class: 'acts' }, [
        el('button', { type: 'button', class: 'btn btn-accept', title: 'It happened like that', onclick: function () { decide(s, 'accept'); } }, 'Accept'),
        el('button', { type: 'button', class: 'btn btn-outline', title: 'It did not happen', onclick: function () { decide(s, 'reject'); } }, 'Reject')]) :
      el('div', { class: 'acts' }, [
        el('button', { type: 'button', class: 'btn btn-accept' + (s.made === true ? ' guess' : ''), title: 'Accept it as a made shot', onclick: function () { decide(s, 'accept', true); } }, 'Made'),
        el('button', { type: 'button', class: 'btn btn-outline' + (s.made === false ? ' guess' : ''), title: 'Accept it as a missed shot', onclick: function () { decide(s, 'accept', false); } }, 'Missed'),
        el('button', { type: 'button', class: 'btn btn-outline', title: 'Not a shot', onclick: function () { decide(s, 'reject'); } }, 'Reject')])]);
  }));
}

async function decide(suggestion, action, made) {
  const body = { key: suggestion.key, action: action };
  if (made !== undefined) body.made = made;
  const reply = await tryToast(function () { return postJSON('/api/review/' + enc(cam.stem) + '/suggestion', body); });
  if (!reply) return;
  toast(action === 'reject' ? 'Rejected: ' + suggestion.words
        : suggestion.kind !== 'shot' ? 'Confirmed: ' + suggestion.words : 'Added as a ' + (made ? 'made' : 'missed') + ' shot', 'good');
  await reload();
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
  button.className = 'btn ' + (review.done ? 'btn-outline' : 'btn-red');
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

start().catch(function (problem) { notReady(problem.message); });
