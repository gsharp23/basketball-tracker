/* Game Footage (footage.html?game=<stem>): watch the whole game and mark it from the keyboard. GET /api/footage/<stem>
   for the video, the rosters and the marks; every change is saved at once with PUT /api/footage/<stem> (src/footage.py
   checks each mark). The marks become the game's numbers on Game Stats and are kept as training labels.

   Marking, as the keys go:
     2, 3 or F   a shot (F: free throw). The video pauses. Then M (made) or X (missed), then the jersey number and
                 Enter. A 2 or a 3 then shows the court picture: click where it was taken, or Enter to skip.
     S T A R     steal, turnover, assist, rebound: the video pauses, then the jersey number and Enter.
     Tab         switch the team being marked (Us / Them), also in the middle of a mark.
     Z           undo the last mark.   Q  next quarter.   Space  play or pause.   ← →  5 seconds.   Esc  cancel.
   The video carries on by itself after a mark if it was playing. A click on a mark in the list jumps to it. */

renderHeader('footage');

const FT_KINDS = { S: 'steal', T: 'turnover', A: 'assist', R: 'rebound' };
const FT_WORDS = { steal: 'Steal', turnover: 'Turnover', assist: 'Assist', rebound: 'Rebound' };
const ft = { stem: urlParam('game') || '', data: null, marks: [], team: 'us', period: '1', pending: null, wasPlaying: false,
             saving: null, undo: [] };

function ftVideo() { return byId('ft-video'); }
function ftClock(seconds) { seconds = Math.max(0, seconds || 0); return Math.floor(seconds / 60) + ':' + String(Math.floor(seconds % 60)).padStart(2, '0'); }
function ftPeriodWords(period) { return /^\d$/.test(period) ? 'Q' + period : period; }
function ftNameOf(team, number) {
  const names = team === 'us' ? (ft.data.roster || {}) : (ft.data.their_roster || {});
  return number && names[number] ? names[number] : '';
}

async function ftStart() {
  if (!ft.stem) { byId('ft-line').textContent = 'No game chosen: open a game from Home.'; return; }
  fillGameTabs(ft.stem, 'footage');
  let data;
  try { data = await api('/api/footage/' + encodeURIComponent(ft.stem)); } catch (problem) { byId('ft-line').textContent = problem.message; return; }
  ft.data = data;
  ft.marks = data.marks.slice();
  if (ft.marks.length) ft.period = ft.marks[ft.marks.length - 1].period;
  byId('ft-title').textContent = 'Game footage · ' + data.title;
  document.title = 'Game Footage · ' + data.title + ' · Hoops Tracker';
  const info = data.info || {};
  byId('ft-line').textContent = [info.date ? fmtDate(info.date) : '', data.has_video ? 'Press 2, 3 or F for a shot · S T A R for the rest' : 'No video yet'].filter(Boolean).join(' · ');
  if (!data.has_video) {
    ftVideo().hidden = true;
    byId('ft-none').hidden = false;
    byId('ft-none').textContent = 'This game has no video yet. Once it is in, watch it here and mark it from the keyboard.';
  } else {
    ftVideo().src = data.watch.url;
  }
  drawPeriods();
  drawTeam();
  drawCourtPicture();
  drawPrompt();
  drawMarks();
}

/* ---- the bar: quarter and team ---- */

function drawPeriods() {
  const holder = byId('ft-period');
  holder.replaceChildren.apply(holder, ft.data.periods.slice(0, 5).map(function (period) {
    return el('button', { type: 'button', class: period === ft.period ? 'on' : null, onclick: function () { ft.period = period; drawPeriods(); drawPrompt(); } }, ftPeriodWords(period));
  }));
}
function nextPeriod() {
  const periods = ft.data.periods;
  ft.period = periods[Math.min(periods.indexOf(ft.period) + 1, periods.length - 1)];
  drawPeriods();
}

function drawTeam() {
  byId('ft-team').querySelectorAll('button').forEach(function (button) {
    const on = button.dataset.team === ft.team;
    button.classList.toggle('on', on);
    button.classList.toggle('us', on && ft.team === 'us');
  });
}
function switchTeam() {
  ft.team = ft.team === 'us' ? 'them' : 'us';
  if (ft.pending) ft.pending.team = ft.team;
  drawTeam();
  drawPrompt();
}
byId('ft-team').addEventListener('click', function (event) {
  const button = event.target.closest('button');
  if (!button || button.dataset.team === ft.team) return;
  switchTeam();
});

/* ---- the mark being made ---- */

function begin(mark) {
  const video = ftVideo();
  ft.wasPlaying = !video.paused;
  video.pause();
  ft.pending = Object.assign({ time_s: Math.round(video.currentTime * 100) / 100, team: ft.team, period: ft.period, number: '' }, mark);
  ft.pending.stage = mark.kind === 'shot' ? 'result' : 'number';
  drawPrompt();
}

function cancel() {
  ft.pending = null;
  byId('ft-court-holder').hidden = true;
  drawPrompt();
}

function teamWord(team) { return team === 'us' ? 'Us' : 'Them'; }

// The legend beside the video: the group of keys the mark is waiting for is lit (a shot to start, then made or
// missed, then the number), so the next key is always in sight.
function drawLegend() {
  const p = ft.pending;
  const stage = !p ? 'start' : p.stage === 'result' ? 'result' : 'number';
  document.querySelectorAll('#ft-legend .ft-key-group').forEach(function (group) {
    const on = group.dataset.stage === stage;
    group.querySelectorAll('.ft-key-row').forEach(function (row) { row.classList.toggle('next', on); });
  });
}

function drawPrompt() {
  const box = byId('ft-prompt');
  const p = ft.pending;
  drawLegend();
  box.classList.toggle('waiting', !!p);
  byId('ft-court-holder').hidden = !(p && p.stage === 'spot');
  if (!p) {
    box.replaceChildren(ft.data && ft.data.has_video ? ftPeriodWords(ft.period) + ' · marking for ' + teamWord(ft.team) + '. Press 2, 3 or F for a shot, or S, T, A, R.' : '');
    return;
  }
  const what = p.kind === 'shot' ? (p.worth === 1 ? 'Free throw' : p.worth + '-pointer') : FT_WORDS[p.kind];
  const head = teamWord(p.team) + ' · ' + what + ' at ' + ftClock(p.time_s) + ' · ' + ftPeriodWords(p.period) + (p.kind === 'shot' && p.made !== undefined ? (p.made ? ' · made' : ' · missed') : '') + ' — ';
  if (p.stage === 'result') box.replaceChildren(head, el('kbd', {}, 'M'), ' made or ', el('kbd', {}, 'X'), ' missed?');
  else if (p.stage === 'number') {
    const high = jerseyOutOfRange(p.number);      // above the league's highest jersey number: amber, to look again
    box.replaceChildren(head, 'jersey number', el('span', { class: 'ft-number' + (high ? ' jersey-flag' : ''), title: high ? JERSEY_FLAG_WORDS : null }, p.number || '#'),
      ' then ', el('kbd', {}, 'Enter'), high ? ' · above ' + MAX_JERSEY + ', check the number' : ' (Enter alone: number not seen)');
  }
  else box.replaceChildren(head, '#' + (p.number || '?') + ' · click the spot on the court, or ', el('kbd', {}, 'Enter'), ' to skip');
}

function finish(spot) {
  const p = ft.pending;
  if (!p) return;
  const mark = { kind: p.kind, time_s: p.time_s, period: p.period, team: p.team, number: p.number, made: p.kind === 'shot' ? p.made : null,
                 worth: p.kind === 'shot' ? p.worth : null, spot: spot || null };
  ft.pending = null;
  byId('ft-court-holder').hidden = true;
  ft.marks.push(mark);
  ft.undo.push(mark);
  save();
  drawPrompt();
  drawMarks();
  if (ft.wasPlaying) ftVideo().play().catch(function () {});
}

function numberDone() {
  const p = ft.pending;
  if (p.kind === 'shot' && p.worth !== 1) { p.stage = 'spot'; drawPrompt(); return; }
  finish(null);
}

/* ---- the keys ---- */

document.addEventListener('keydown', function (event) {
  if (!ft.data || !ft.data.has_video) return;
  const target = event.target;
  if (target && (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA' || target.tagName === 'SELECT')) return;
  if (event.ctrlKey || event.metaKey || event.altKey) return;
  const key = event.key;
  const upper = key.length === 1 ? key.toUpperCase() : key;
  const p = ft.pending;
  if (key === 'Tab') { event.preventDefault(); switchTeam(); return; }
  if (key === 'Escape') { if (p) { event.preventDefault(); cancel(); } return; }
  if (p && p.stage === 'result') {
    if (upper === 'M' || upper === 'X') { event.preventDefault(); p.made = upper === 'M'; p.stage = 'number'; drawPrompt(); }
    return;
  }
  if (p && p.stage === 'number') {
    if (/^\d$/.test(key)) { event.preventDefault(); if (p.number.length < 2) p.number += key; drawPrompt(); return; }
    if (key === 'Backspace') { event.preventDefault(); p.number = p.number.slice(0, -1); drawPrompt(); return; }
    if (key === 'Enter') { event.preventDefault(); numberDone(); }
    return;
  }
  if (p && p.stage === 'spot') {
    if (key === 'Enter') { event.preventDefault(); finish(null); }
    return;
  }
  // Nothing being marked: the keys that start a mark, and the player's keys.
  if (key === '2' || key === '3') { event.preventDefault(); begin({ kind: 'shot', worth: Number(key) }); return; }
  if (upper === 'F') { event.preventDefault(); begin({ kind: 'shot', worth: 1 }); return; }
  if (FT_KINDS[upper]) { event.preventDefault(); begin({ kind: FT_KINDS[upper] }); return; }
  if (upper === 'Z') { event.preventDefault(); undoLast(); return; }
  if (upper === 'Q') { event.preventDefault(); nextPeriod(); drawPrompt(); return; }
  const video = ftVideo();
  if (key === ' ') { event.preventDefault(); if (video.paused) video.play().catch(function () {}); else video.pause(); return; }
  if (key === 'ArrowLeft') { event.preventDefault(); video.currentTime = Math.max(0, video.currentTime - 5); return; }
  if (key === 'ArrowRight') { event.preventDefault(); video.currentTime = video.currentTime + 5; }
});

function undoLast() {
  const last = ft.undo.pop() || ft.marks[ft.marks.length - 1];
  if (!last) { toast('Nothing to undo.', ''); return; }
  ft.marks = ft.marks.filter(function (mark) { return mark !== last; });
  toast('Took away: ' + markWords(last) + '.', '');
  save();
  drawMarks();
}

/* ---- the court picture: one half court, 10 pixels a foot, the hoop at the top ---- */

function drawCourtPicture() {
  const svg = byId('ft-court');
  const court = ft.data.court || {};
  const width = court.width_ft || 50;
  const lane = court.lane_ft || 12, freeThrow = court.free_throw_ft || 19, three = court.three_point_ft || 19.75;
  const s = 500 / width;
  const hoopX = width / 2 * s, hoopY = 5.25 * s;
  svg.setAttribute('viewBox', '0 0 500 ' + Math.round(47 * s));
  const parts = [
    '<rect class="line" x="1" y="1" width="498" height="' + (47 * s - 2) + '"></rect>',
    '<rect class="line" x="' + (hoopX - lane / 2 * s) + '" y="1" width="' + lane * s + '" height="' + freeThrow * s + '"></rect>',
    '<circle class="line" cx="' + hoopX + '" cy="' + freeThrow * s + '" r="' + 6 * s + '"></circle>',
    '<circle class="line" cx="' + hoopX + '" cy="' + hoopY + '" r="' + 0.75 * s + '"></circle>',
    '<line class="line" x1="' + (hoopX - 3 * s) + '" y1="' + 4 * s + '" x2="' + (hoopX + 3 * s) + '" y2="' + 4 * s + '"></line>'];
  // The three-point line: straight from the baseline where the arc meets the corner lines, then the arc.
  const corner = Math.min(three, width / 2 - 3);
  const meet = Math.sqrt(Math.max(0, three * three - corner * corner));
  parts.push('<path class="line" d="M ' + (hoopX - corner * s) + ' 1 L ' + (hoopX - corner * s) + ' ' + (hoopY + meet * s) +
             ' A ' + three * s + ' ' + three * s + ' 0 0 0 ' + (hoopX + corner * s) + ' ' + (hoopY + meet * s) + ' L ' + (hoopX + corner * s) + ' 1"></path>');
  parts.push('<circle class="dot" id="ft-dot" r="7" cx="-20" cy="-20"></circle>');
  svg.innerHTML = parts.join('');
  svg.onclick = function (event) {
    if (!ft.pending || ft.pending.stage !== 'spot') return;
    const box = svg.getBoundingClientRect();
    const scale = 500 / box.width;
    const x = (event.clientX - box.left) * scale, y = (event.clientY - box.top) * scale;
    const dot = byId('ft-dot');
    dot.setAttribute('cx', x); dot.setAttribute('cy', y);
    finish({ across: Math.round(x / s * 10) / 10, from_baseline: Math.round(y / s * 10) / 10 });
  };
}

/* ---- the list, the score, the counts ---- */

function markWords(mark) {
  const who = '#' + (mark.number || '?') + (ftNameOf(mark.team, mark.number) ? ' ' + ftNameOf(mark.team, mark.number) : '');
  if (mark.kind === 'shot') {
    const what = mark.worth === 1 ? 'free throw' : mark.worth + 'PT';
    return (mark.made ? 'Made ' : 'Missed ') + what + ' · ' + who + (mark.spot ? '' : mark.worth === 1 ? '' : ' · no spot');
  }
  return FT_WORDS[mark.kind] + ' · ' + who;
}

function pointsOf(team) {
  return ft.marks.reduce(function (sum, mark) { return sum + (mark.kind === 'shot' && mark.made && mark.team === team ? mark.worth : 0); }, 0);
}

function drawMarks() {
  const sorted = ft.marks.slice().sort(function (a, b) { return a.time_s - b.time_s; });
  const list = byId('ft-list');
  byId('ft-list-title').textContent = 'Marks · ' + sorted.length;
  list.replaceChildren.apply(list, sorted.length ? sorted.slice().reverse().map(function (mark) {
    const remove = el('button', { class: 'x', type: 'button', title: 'Take this mark away', 'aria-label': 'Take this mark away',
                                  onclick: function (event) { event.stopPropagation(); ft.marks = ft.marks.filter(function (m) { return m !== mark; }); save(); drawMarks(); } }, '×');
    return el('div', { class: 'ft-row', role: 'button', tabindex: '-1', title: 'Jump to ' + ftClock(mark.time_s),
                       onclick: function () { const video = ftVideo(); video.currentTime = Math.max(0, mark.time_s - 3); video.play().catch(function () {}); } }, [
      el('span', { class: 'when' }, ftPeriodWords(mark.period) + ' ' + ftClock(mark.time_s)),
      el('span', { class: mark.team === 'us' ? 'us-mark' : 'them' }, [(mark.team === 'us' ? 'Us · ' : 'Them · ') + markWords(mark),
        jerseyOutOfRange(mark.number) ? el('span', { class: 'jersey-flag ft-check', title: JERSEY_FLAG_WORDS }, 'check #') : null]),
      remove]);
  }) : [el('div', { class: 'ft-empty' }, 'No marks yet. Play the game and press 2, 3 or F when a shot goes up.')]);
  const us = pointsOf('us'), them = pointsOf('them');
  byId('ft-score').replaceChildren(el('span', { class: 'us' }, String(us)), ' – ', String(them));
  const count = function (kind, team) { return ft.marks.filter(function (mark) { return mark.kind === kind && mark.team === team; }).length; };
  const shotsOf = function (team) { const shots = ft.marks.filter(function (mark) { return mark.kind === 'shot' && mark.team === team && mark.worth !== 1; }); return shots.filter(function (m) { return m.made; }).length + '/' + shots.length; };
  byId('ft-counts').replaceChildren(
    el('span', {}, ['Us FG ', el('b', {}, shotsOf('us')), ' · REB ', el('b', {}, String(count('rebound', 'us'))), ' · AST ', el('b', {}, String(count('assist', 'us'))),
                    ' · STL ', el('b', {}, String(count('steal', 'us'))), ' · TO ', el('b', {}, String(count('turnover', 'us')))]),
    el('span', {}, ['Them FG ', el('b', {}, shotsOf('them')), ' · REB ', el('b', {}, String(count('rebound', 'them'))), ' · TO ', el('b', {}, String(count('turnover', 'them')))]));
}

/* ---- saving: every change at once, one save at a time ---- */

async function save() {
  const saved = byId('ft-saved');
  saved.textContent = 'Saving...';
  saved.classList.remove('bad');
  const sending = ft.marks.slice();
  const before = ft.saving || Promise.resolve();
  ft.saving = before.then(async function () {
    try {
      const reply = await putJSON('/api/footage/' + encodeURIComponent(ft.stem), { marks: sending });
      // The server gives each new mark its id: keep the ids so the next save does not add them twice.
      if (sending.length === ft.marks.length) {
        reply.marks.forEach(function (row) {
          const mine = ft.marks.find(function (mark) { return !mark.id && mark.time_s === row.time_s && mark.kind === row.kind && mark.team === row.team && mark.number === row.number; });
          if (mine) mine.id = row.id;
        });
      }
      saved.textContent = 'Saved · goes into Game Stats';
    } catch (problem) {
      saved.textContent = 'Not saved: ' + problem.message;
      saved.classList.add('bad');
    }
  });
  return ft.saving;
}

ftStart().catch(function (problem) { toast(problem.message, 'bad'); byId('ft-line').textContent = problem.message; });
