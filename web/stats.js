/* Court-first Stats (pipeline step 6). GET /api/stats/games for the game picker, GET /api/stats/<game> for the rest.
   The court (about two-thirds of the width) carries the shot chart: made dots and missed crosses, or the zones by FG%;
   filters by team, player (the roster beside the court), half and result. Clicking a shot plays its clip from 4 seconds
   before to 2 after. Under it a slim box score; the play-by-play and the opponent's box score are tabs. */

renderHeader('stats');

const st = { data: null, team: 'us', player: '', half: '', result: '', view: 'shots', clipEnd: null };
const SVG = 'http://www.w3.org/2000/svg';
const BEFORE = 4, AFTER = 2;

function enc(text) { return encodeURIComponent(text); }
function pctWords(value) { return value === null || value === undefined ? '–' : Math.round(value * 100) + '%'; }
function clock(seconds) { seconds = Math.max(0, seconds || 0); return Math.floor(seconds / 60) + ':' + String(Math.floor(seconds % 60)).padStart(2, '0'); }
function kindOf(row) { return row.kind === 'free throw' ? 'FT' : (row.worth || 2) + 'PT'; }
function periodWords(p) { return /^\d$/.test(p) ? 'Q' + p : p; }
function eventWords(row) {
  const from = '#' + (row.from_number || '?'), to = '#' + (row.to_number || '?');
  const words = { pass: 'Pass ' + from + ' to ' + to, turnover: 'Turnover by ' + from, steal: 'Steal by ' + to + ' from ' + from,
                  assist: 'Assist ' + from + ' to ' + to }[row.row_kind] || row.row_kind;
  return words + (row.confirmed ? '' : ' (from tracking)');
}

function rowWords(row) {
  if (row.row_kind && row.row_kind !== 'shot') return eventWords(row);
  return (row.made ? 'Made ' : 'Missed ') + kindOf(row) + (row.zone && row.zone !== 'Free throws' ? ' ' + row.zone.toLowerCase() : '') +
         ' · #' + (row.number || '?') + (row.name ? ' ' + row.name : '') + ' · ' + periodWords(row.period);
}

// The season the screen is about (the sidebar's picker, remembered) and what it shows: one game, or the season totals.
const scope = { season: null, mode: urlParam('view') === 'season' ? 'season' : 'game', games: [] };

async function start() {
  const choices = await seasonChoices();
  const listed = await api('/api/stats/games');
  scope.games = listed.games;
  scope.season = await pickedSeason();
  // A link to one game (?game=) opens that game's season.
  const linked = scope.games.find(function (g) { return g.stem === urlParam('game'); });
  if (linked && linked.season_id !== scope.season) {
    scope.season = linked.season_id;
    rememberSeason(scope.season);
    document.querySelectorAll('select.season-pick').forEach(function (select) { select.value = scope.season; });
    showSideRecord(scope.season);
  }
  const head = document.querySelector('.st-head');
  head.insertBefore(seasonSelect(choices, scope.season, { id: 'stats-season-pick' }), byId('game-pick'));
  const scopeSeg = el('div', { class: 'seg', id: 'f-scope', role: 'group', 'aria-label': 'Show' }, [
    el('button', { type: 'button', 'data-v': 'game', class: scope.mode === 'game' ? 'on' : null }, 'One game'),
    el('button', { type: 'button', 'data-v': 'season', class: scope.mode === 'season' ? 'on' : null }, 'Season totals')]);
  head.insertBefore(scopeSeg, byId('game-pick'));
  scopeSeg.addEventListener('click', function (event) {
    const b = event.target.closest('button');
    if (!b) return;
    for (const other of this.children) other.classList.toggle('on', other === b);
    scope.mode = b.dataset.v;
    show().catch(function (problem) { empty(problem.message); });
  });
  byId('game-pick').addEventListener('change', function () { load(this.value); });
  onSeasonPicked(function (id) { scope.season = id; fillGames(); show().catch(function (problem) { empty(problem.message); }); });
  fillGames();
  await show();
}

// The game picker: the chosen season's games only (a test clip only when a link asked for it).
function fillGames() {
  const pick = byId('game-pick');
  const fromUrl = urlParam('game');
  const games = scope.games.filter(function (g) { return g.season_id === scope.season && (!g.test_clip || g.stem === fromUrl); });
  const wanted = (games.find(function (g) { return g.stem === fromUrl; }) || games.find(function (g) { return g.shots; }) || games[0] || {}).stem;
  pick.replaceChildren.apply(pick, games.map(function (g) {
    return el('option', { value: g.stem, selected: g.stem === wanted }, g.title + (g.shots ? ' · ' + g.shots + ' shots' : ''));
  }));
}

async function show() {
  const pick = byId('game-pick');
  pick.hidden = scope.mode === 'season';
  if (scope.mode === 'season') { await showSeason(); return; }
  byId('st-season').hidden = true;
  if (!pick.value) {
    byId('st-score').replaceChildren();
    byId('st-line').textContent = 'Court-first · tagged shots';
    empty('No game with a video in this season yet. Pick another season, or add a game in Settings.');
    return;
  }
  await load(pick.value);
}

function madeTried(part) {
  part = part || {};
  if (!part.tried) return '–';
  return part.made + '/' + part.tried + (part.pct === null || part.pct === undefined ? '' : ' · ' + part.pct + '%');
}
function oneDecimal(value) { return value === null || value === undefined ? '–' : String(value); }

// Season totals: GET /api/stats/season/<id>. Only that season's games are added up.
async function showSeason() {
  const box = byId('st-season');
  byId('st-empty').hidden = true;
  byId('st-main').hidden = true;
  byId('st-tables').hidden = true;
  box.hidden = false;
  box.replaceChildren(el('div', { class: 'hint' }, 'Adding up the season...'));
  history.replaceState(null, '', withParams('stats.html', { view: 'season' }));
  const asked = scope.season;
  let d;
  try {
    d = await api('/api/stats/season/' + enc(asked));
  } catch (problem) {
    box.replaceChildren(el('div', { class: 'callout callout-red' }, problem.message));
    return;
  }
  if (scope.mode !== 'season' || scope.season !== asked) return;     // the coach moved on while it was adding up
  byId('st-early').hidden = true;
  const name = d.season.id === 'unassigned' ? 'No season' : 'Season ' + seasonName(d.season.name);
  byId('st-line').textContent = 'Season totals · ' + name + ' · ' + plural(d.games_count, 'game') + ' with a video · this season only';
  byId('st-score').replaceChildren(el('div', { class: 'who' }, ['Record', el('span', { class: 'small muted' }, 'typed final scores')]),
                                   el('span', { class: 'n' }, d.record.text || '0–0'));
  const tagged = d.tagged_points || 0;
  const strip = el('div', { class: 'st-strip', style: 'margin: 0 0 14px' }, [
    ['Points per game', oneDecimal(d.points_per_game)], ['Allowed per game', oneDecimal(d.allowed_per_game)],
    ['Field goals', madeTried(d.field_goals)], ['Threes', madeTried(d.threes)], ['Free throws', madeTried(d.free_throws)],
    ['Tagged points', String(tagged)]].map(function (pair) { return el('span', {}, [pair[0] + ' ', el('b', {}, pair[1])]); }));
  const head = el('tr', {}, ['#', 'Player', 'GP', 'PTS', 'PPG', 'FG', '3PT', 'FT', 'Distance / game'].map(function (h) { return el('th', {}, h); }));
  const rows = d.players.map(function (p) {
    const feet = p.distance_per_game_ft;
    return el('tr', {}, [el('td', {}, p.number), el('td', {}, p.name || el('span', { class: 'muted' }, 'Not on the roster')),
      el('td', {}, String(p.games)), el('td', {}, String(p.points)), el('td', {}, oneDecimal(p.points_per_game)),
      el('td', {}, madeTried(p.field_goals)), el('td', {}, madeTried(p.threes)), el('td', {}, madeTried(p.free_throws)),
      el('td', {}, feet ? (feet >= 528 ? (feet / 5280).toFixed(1) + ' mi' : feet + ' ft') : '–')]);
  });
  rows.push(el('tr', { class: 'tot' }, [el('td', {}, ''), el('td', {}, 'Team'), el('td', {}, String(d.games_count)), el('td', {}, String(tagged)),
    el('td', {}, d.games_count ? (tagged / d.games_count).toFixed(1) : '–'), el('td', {}, madeTried(d.field_goals)),
    el('td', {}, madeTried(d.threes)), el('td', {}, madeTried(d.free_throws)), el('td', {}, '')]));
  const counted = d.games.length
    ? 'Games counted: ' + d.games.map(function (g) { return (g.opponent ? 'vs ' + g.opponent : g.stem) + (g.date ? ' (' + g.date + ')' : ''); }).join(' · ')
    : 'No game with a video in this season yet.';
  box.replaceChildren(
    el('div', { class: 'card-head middle' }, [el('h2', { class: 'card-title-small' }, name + ' totals'),
      d.season.id !== 'unassigned' ? el('a', { class: 'card-link-right', href: withParams('players.html', { season: d.season.id }) }, 'Players page →') : null]),
    strip,
    el('div', { class: 'table-wrap' }, el('table', { class: 'table box', style: 'width: 100%' }, [el('thead', {}, head), el('tbody', {}, rows)])),
    el('div', { class: 'small muted', style: 'margin-top: 10px' }, counted),
    d.early && d.early.count ? el('div', { class: 'small muted', id: 'st-early-count',
      title: d.early.games.map(function (g) { return (g.opponent ? 'vs ' + g.opponent : g.stem) + (g.date ? ' (' + g.date + ')' : ''); }).join(' · ') },
      plural(d.early.count, 'game') + ' with early stats, not counted') : null,
    d.provisional ? el('div', { class: 'small muted' }, 'Some courts were marked with stand-in clicks, so shot positions are rough.') : null);
}

function empty(text) {
  byId('st-early').hidden = true;
  byId('st-season').hidden = true;
  byId('st-empty-text').textContent = text;
  byId('st-empty').hidden = false;
  byId('st-main').hidden = true;
  byId('st-tables').hidden = true;
}

async function load(stem) {
  history.replaceState(null, '', withParams('stats.html', { game: stem }));
  try {
    st.data = await api('/api/stats/' + enc(stem));
  } catch (problem) {
    empty(problem.message + ' Stats come from the shots tagged on Camera, after the game is processed.');
    return;
  }
  byId('st-empty').hidden = true;
  byId('st-season').hidden = true;
  byId('st-main').hidden = false;
  // Early stats (stats.html?game=<stem>&early=1): the yellow banner, and the flag kept in the address.
  const early = st.data.early;
  byId('st-early').textContent = early ? early.words : '';
  byId('st-early').hidden = !early;
  if (early) history.replaceState(null, '', withParams('stats.html', { game: stem, early: '1' }));
  byId('st-tables').hidden = false;
  st.player = '';
  const d = st.data;
  byId('st-line').textContent = 'Court-first · ' + d.title + (d.info.date ? ' · ' + d.info.date : '') + ' · from ' + d.shots.length + ' tagged shots';
  const typed = d.score.typed_us !== null && d.score.typed_us !== undefined && d.score.typed_them !== null && d.score.typed_them !== undefined;
  byId('st-score').replaceChildren(
    el('div', { class: 'who' }, ['Us', el('span', { class: 'small muted' }, typed ? 'Final' : 'Tagged points')]),
    el('span', { class: 'n' }, String(typed ? d.score.typed_us : d.score.us)), el('span', { class: 'n muted' }, '–'),
    el('span', { class: 'n' }, String(typed ? d.score.typed_them : d.score.them)),
    el('div', { class: 'who them' }, [d.info.opponent || 'Opponent', el('span', { class: 'small muted' }, d.info.date || '')]));
  byId('clip-video').src = d.watch.url;
  byId('clip-camera').href = 'camera.html?game=' + enc(d.stem);
  drawAll();
}

function filtered() {
  return st.data.shots.filter(function (row) {
    return (st.team === 'us' ? row.us : !row.us) && (!st.player || row.number === st.player) && (!st.half || row.half === st.half) &&
           (!st.result || (st.result === 'made') === row.made);
  });
}

function drawAll() { drawCourt(); drawStrip(); drawRoster(); drawBox(); drawPbp(); drawOpp(); }

/* ---- the court ---- */

function drawCourt() {
  const svg = byId('court');
  const size = st.data.court;
  const width = size.width_ft, half = size.length_ft / 2, scale = 480 / width;
  const x = function (a) { return 10 + a * scale; }, y = function (b) { return 10 + b * scale; };
  const bottom = y(half);
  svg.setAttribute('viewBox', '0 0 500 ' + Math.round(bottom + 10));
  svg.replaceChildren();
  function shape(tag, attrs, text) {
    const node = document.createElementNS(SVG, tag);
    for (const name in attrs) node.setAttribute(name, attrs[name]);
    if (text !== undefined) node.textContent = text;
    svg.appendChild(node);
    return node;
  }
  const ink = { fill: 'none', stroke: 'rgba(255,255,255,0.55)', 'stroke-width': 2 };
  const line = function (tag, attrs) { return shape(tag, Object.assign({}, ink, attrs)); };
  const hoopY = 5.25, lane = size.lane_ft || 12, ft = size.free_throw_ft || 19, three = size.three_point_ft || 19.75;
  shape('rect', { x: 10, y: 10, width: 480, height: bottom - 10, fill: '#1b1712' });
  line('rect', { x: 10, y: 10, width: 480, height: bottom - 10 });
  line('rect', { x: x(width / 2 - lane / 2), y: 10, width: lane * scale, height: ft * scale });
  line('circle', { cx: x(width / 2), cy: y(ft), r: 6 * scale });
  const left = x(width / 2 - three), right = x(width / 2 + three), r = three * scale;
  line('path', { d: 'M' + left + ' 10 L' + left + ' ' + y(hoopY) + ' A ' + r + ' ' + r + ' 0 0 0 ' + right + ' ' + y(hoopY) + ' L' + right + ' 10' });
  line('line', { x1: x(width / 2 - 3), y1: y(4), x2: x(width / 2 + 3), y2: y(4), 'stroke-width': 3 });
  line('circle', { cx: x(width / 2), cy: y(hoopY), r: 0.75 * scale + 2, stroke: '#ff7a1a' });
  line('path', { d: 'M' + x(width / 2 - 6) + ' ' + bottom + ' A ' + 6 * scale + ' ' + 6 * scale + ' 0 0 1 ' + x(width / 2 + 6) + ' ' + bottom });
  const rows = filtered();
  const placed = rows.filter(function (row) { return row.kind !== 'free throw' && row.across !== null; });
  if (st.view === 'zones') {
    zonesOf(placed).forEach(function (zone) {
      const p = zone.pct || 0;
      const fill = p >= 0.5 ? '#22c55e' : p >= 0.33 ? '#f5c518' : '#d81e27';
      shape('circle', { cx: x(zone.across), cy: y(zone.from_baseline), r: 22 + Math.min(zone.attempts, 10) * 2, fill: fill, opacity: 0.28 });
      shape('text', { x: x(zone.across), y: y(zone.from_baseline) - 2, 'text-anchor': 'middle', 'font-size': 17, 'font-weight': 800, fill: '#fff', 'font-family': 'Barlow, sans-serif' }, pctWords(zone.pct));
      shape('text', { x: x(zone.across), y: y(zone.from_baseline) + 15, 'text-anchor': 'middle', 'font-size': 11, fill: '#ddd', 'font-family': 'Barlow, sans-serif' }, zone.made + '/' + zone.attempts + ' ' + zone.zone.toLowerCase());
    });
  } else {
    placed.filter(function (row) { return !row.made; }).forEach(function (row) {
      const cx = x(row.across), cy = y(row.from_baseline);
      const g = shape('g', { class: 'mark' });
      g.appendChild(Object.assign(document.createElementNS(SVG, 'circle'), {}));
      g.firstChild.setAttribute('cx', cx); g.firstChild.setAttribute('cy', cy); g.firstChild.setAttribute('r', 10); g.firstChild.setAttribute('fill', 'transparent');
      const cross = document.createElementNS(SVG, 'path');
      cross.setAttribute('d', 'M' + (cx - 6) + ' ' + (cy - 6) + 'l12 12m0-12l-12 12');
      cross.setAttribute('stroke', '#a1a1aa'); cross.setAttribute('stroke-width', 2.5); cross.setAttribute('stroke-linecap', 'round');
      g.appendChild(cross);
      const title = document.createElementNS(SVG, 'title'); title.textContent = rowWords(row); g.appendChild(title);
      g.addEventListener('click', function () { playClip(row); });
    });
    placed.filter(function (row) { return row.made; }).forEach(function (row) {
      const dot = shape('circle', { class: 'mark', cx: x(row.across), cy: y(row.from_baseline), r: row.worth === 3 ? 8 : 7, fill: '#22c55e', stroke: '#fff', 'stroke-width': 1.5 });
      const title = document.createElementNS(SVG, 'title'); title.textContent = rowWords(row); dot.appendChild(title);
      dot.addEventListener('click', function () { playClip(row); });
    });
  }
  if (!placed.length) {
    shape('text', { x: 250, y: Math.round(bottom * 0.6), 'text-anchor': 'middle', 'font-size': 18, fill: '#8a8a93', 'font-weight': 600, 'font-family': 'Barlow, sans-serif' },
          st.data.shots.length ? 'No shot matches these filters' : 'No shots tagged yet: review them on Camera');
  }
}

function zonesOf(rows) {
  const found = {};
  rows.forEach(function (row) {
    if (!row.zone) return;
    const z = found[row.zone] = found[row.zone] || { zone: row.zone, made: 0, attempts: 0, a: 0, b: 0 };
    z.attempts += 1; z.made += row.made ? 1 : 0; z.a += row.across; z.b += row.from_baseline;
  });
  return Object.keys(found).map(function (key) {
    const z = found[key];
    return { zone: z.zone, made: z.made, attempts: z.attempts, pct: z.attempts ? z.made / z.attempts : null, across: z.a / z.attempts, from_baseline: z.b / z.attempts };
  });
}

function drawStrip() {
  const rows = filtered();
  const fg = rows.filter(function (r) { return r.kind !== 'free throw'; });
  const threes = fg.filter(function (r) { return r.worth === 3; });
  const fts = rows.filter(function (r) { return r.kind === 'free throw'; });
  function line(label, list) {
    const made = list.filter(function (r) { return r.made; }).length;
    return el('span', {}, [label + ' ', el('b', {}, made + '/' + list.length), ' ' + pctWords(list.length ? made / list.length : null)]);
  }
  const pts = rows.reduce(function (sum, r) { return sum + (r.made ? (r.kind === 'free throw' ? 1 : r.worth) : 0); }, 0);
  const parts = [el('span', {}, ['PTS ', el('b', {}, String(pts))]), line('FG', fg), line('3PT', threes), line('FT', fts)];
  if (st.player) parts.push(el('span', {}, ['Showing ', el('b', {}, '#' + st.player)]));
  byId('st-strip').replaceChildren.apply(byId('st-strip'), parts);
}

/* ---- the clip ---- */

function playClip(row) {
  const video = byId('clip-video');
  const at = row.watch_time !== null && row.watch_time !== undefined ? row.watch_time : row.time_s;
  st.clipStart = Math.max(0, at - BEFORE);
  st.clipEnd = at + AFTER;
  byId('clip-cap').textContent = rowWords(row) + ' · ' + clock(at);
  byId('clip-camera').href = row.row_kind && row.row_kind !== 'shot'
    ? withParams('camera.html', { game: st.data.stem, t: String(Math.floor(at)) })
    : withParams('camera.html', { game: st.data.stem, shot: String(row.id) });
  byId('clip').hidden = false;
  function go() { video.currentTime = st.clipStart; video.play().catch(function () {}); }
  if (video.readyState >= 1) go(); else video.addEventListener('loadedmetadata', go, { once: true });
}
byId('clip-video').addEventListener('timeupdate', function () { if (st.clipEnd !== null && this.currentTime >= st.clipEnd) this.pause(); });
byId('clip-again').addEventListener('click', function () { const v = byId('clip-video'); v.currentTime = st.clipStart || 0; v.play().catch(function () {}); });
function closeClip() { byId('clip-video').pause(); byId('clip').hidden = true; }
byId('clip-close').addEventListener('click', closeClip);
byId('clip').addEventListener('click', function (event) { if (event.target === this) closeClip(); });
document.addEventListener('keydown', function (event) { if (event.key === 'Escape') closeClip(); });

/* ---- the roster beside the court ---- */

function drawRoster() {
  const box = st.data.box[st.team];
  byId('roster-title').textContent = st.team === 'us' ? 'Our roster' : (st.data.info.opponent || 'Opponent');
  const holder = byId('roster');
  const all = el('div', { class: 'pl' + (st.player ? '' : ' on'), onclick: function () { st.player = ''; drawAll(); } }, [
    el('span', { class: 'num' }, 'All'), el('div', {}, [el('div', { class: 'nm' }, 'Whole team'), el('div', { class: 'ln' }, box.totals.fgm + '-' + box.totals.fga + ' FG · ' + box.totals.tpm + '-' + box.totals.tpa + ' 3P')]),
    el('div', { class: 'pts' }, [String(box.totals.pts), el('span', {}, 'PTS')])]);
  holder.replaceChildren.apply(holder, [all].concat(box.players.map(function (p) {
    return el('div', { class: 'pl' + (st.player === p.number ? ' on' : ''), onclick: function () { st.player = st.player === p.number ? '' : p.number; drawAll(); } }, [
      el('span', { class: 'num' }, '#' + p.number), el('div', {}, [el('div', { class: 'nm' }, p.name || 'No. ' + p.number), el('div', { class: 'ln' }, p.fgm + '-' + p.fga + ' FG · ' + p.tpm + '-' + p.tpa + ' 3P')]),
      el('div', { class: 'pts' }, [String(p.pts), el('span', {}, 'PTS')])]);
  })));
}

/* ---- the tables ---- */

function boxTable(box) {
  const tracked = st.data.tracking && st.data.tracking.events > 0;
  const titles = { AST: st.data.tracking ? st.data.tracking.words : '', TO: st.data.tracking ? st.data.tracking.words : '', STL: st.data.tracking ? st.data.tracking.words : '' };
  const head = el('tr', {}, ['Player', 'PTS', 'FG', 'FG%', '3P', '3P%', 'FT', 'FT%'].concat(tracked ? ['AST', 'TO', 'STL'] : [])
    .map(function (h) { return el('th', { title: titles[h] || null }, h); }));
  function tr(p, total) {
    const cells = [el('td', {}, total ? 'Totals' : '#' + p.number + (p.name ? ' ' + p.name : '')), el('td', {}, String(p.pts)),
      el('td', {}, p.fgm + '-' + p.fga), el('td', {}, pctWords(p.fg_pct)), el('td', {}, p.tpm + '-' + p.tpa), el('td', {}, pctWords(p.tp_pct)),
      el('td', {}, p.ftm + '-' + p.fta), el('td', {}, pctWords(p.ft_pct))];
    if (tracked) cells.push(el('td', {}, String(p.ast || 0)), el('td', {}, String(p.to || 0)), el('td', {}, String(p.stl || 0)));
    return el('tr', { class: total ? 'tot' : null }, cells);
  }
  const rows = box.players.filter(function (p) { return p.fga || p.fta || p.ast || p.to || p.stl; }).map(function (p) { return tr(p, false); });
  const note = tracked && st.data.tracking.words ? el('div', { class: 'small muted' }, st.data.tracking.words) : null;
  return el('div', {}, [el('div', { class: 'table-wrap' }, el('table', { class: 'table box' }, [el('thead', {}, head), el('tbody', {}, rows.concat([tr(box.totals, true)]))])), note]);
}
function drawBox() { byId('tab-box').replaceChildren(boxTable(st.data.box.us)); }
function drawOpp() { byId('tab-opp').replaceChildren(boxTable(st.data.box.them)); }
function drawPbp() {
  const rows = st.data.play_by_play.map(function (row) {
    return el('tr', { onclick: function () { playClip(row); }, title: 'Watch this shot' }, [
      el('td', {}, (row.period ? periodWords(row.period) + ' ' : '') + clock(row.watch_time != null ? row.watch_time : row.time_s)),
      el('td', {}, (row.us ? 'Us' : (st.data.info.opponent || 'Opponent'))),
      el('td', {}, rowWords(row)), el('td', {}, row.score_us + '–' + row.score_them)]);
  });
  byId('tab-pbp').replaceChildren(el('div', { class: 'table-wrap' }, el('table', { class: 'table box pbp' }, [
    el('thead', {}, el('tr', {}, ['Time', 'Team', 'Play', 'Score'].map(function (h) { return el('th', {}, h); }))),
    el('tbody', {}, rows.length ? rows : [el('tr', {}, el('td', { colspan: 4 }, 'No shots tagged yet.'))])])));
}

byId('tabs').addEventListener('click', function (event) {
  const b = event.target.closest('button');
  if (!b) return;
  for (const other of this.children) other.classList.toggle('on', other === b);
  ['box', 'pbp', 'opp'].forEach(function (tab) { byId('tab-' + tab).hidden = tab !== b.dataset.tab; });
});

function wireSeg(id, key) {
  byId(id).addEventListener('click', function (event) {
    const b = event.target.closest('button');
    if (!b) return;
    for (const other of this.children) other.classList.toggle('on', other === b);
    st[key] = b.dataset.v;
    if (key === 'team') st.player = '';
    drawAll();
  });
}
wireSeg('f-team', 'team'); wireSeg('f-half', 'half'); wireSeg('f-result', 'result'); wireSeg('f-view', 'view');

start().catch(function (problem) { empty(problem.message); });
