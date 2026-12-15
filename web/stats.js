/* Game stats, the first of a game's tabs (pipeline step 6). GET /api/stats/games for the game picker,
   GET /api/stats/<game> for one game, GET /api/stats/season/<id> for the season totals (stats.html?scope=season; the
   season's numbers are on Home now). Two views, switched by Box score / Shot chart under the page head, which swaps
   only the middle of the page, kept in the address (stats.html?game=<stem>&view=shots):

   Box score   as the design draws it: the points of each quarter and the final for both teams; our box score on the
               left, theirs on the right over the opponent's roster & colours card (GET /api/stats/<game>/opponent,
               saved with PUT /api/teams/<id>); the play-by-play under them. Clicking a player opens the Shot chart on
               that player's shots.
   Shot chart  five tiles (FG, 2PT, 3PT, FT, eFG%) of exactly the shots that pass the filters, the filters as rows of
               pills, the court (made dots and missed crosses, or the zones by FG%), and the clip panel: the shot that
               was clicked, Open in Game Footage, and the playlist with Previous and Next. In the season
               scope the shots of the season's counted games are put on one court, with a pill per game.

   Clicking a shot plays its clip from 4 seconds before to 2 after. Every number comes from the replies; a number the
   data does not give is a dash. */

renderHeader('stats');

// The season names, for the back link ("← Games · 2026-27").
let seasonNames = {};

const SVG = 'http://www.w3.org/2000/svg';
const BEFORE = 4, AFTER = 2;
const NONE = '\u2014';            // a number the data does not give
const TO = '\u2013';              // made-attempted, us-them
// The lines to draw when no game gives a court (a season with no tagged shots yet): a drawing, not a measurement.
const COURT_DRAWN = { length_ft: 84, width_ft: 50, lane_ft: 12, free_throw_ft: 19, three_point_ft: 19.75 };

// tab: the view of the page ('box' or 'shots'). view: how the court is drawn ('shots' or 'zones').
// view: how the court is drawn ('shots', 'zones', or 'heat': the heat map, the court shaded zone by zone by FG%).
const st = { data: null, tab: urlParam('view') === 'shots' || urlParam('view') === 'heat' ? 'shots' : 'box', team: 'us', player: '', game: '', type: '', half: '',
             result: '', view: urlParam('view') === 'heat' ? 'heat' : 'shots', zone: '', picked: null, ourName: '', videoProblem: false };
// What the court and the tiles are drawn from: one game's shots, or the shots of the season's counted games.
const cur = { rows: [], court: COURT_DRAWN, games: [], skipped: [], note: '' };

function enc(text) { return encodeURIComponent(text); }
function pctWords(value) { return value === null || value === undefined ? NONE : Math.round(value * 100) + '%'; }
function clock(seconds) { seconds = Math.max(0, seconds || 0); return Math.floor(seconds / 60) + ':' + String(Math.floor(seconds % 60)).padStart(2, '0'); }
function kindOf(row) { return row.kind === 'free throw' ? 'FT' : (row.worth || 2) + 'PT'; }
function isFree(row) { return row.kind === 'free throw'; }
function periodWords(p) { return /^\d$/.test(p) ? 'Q' + p : (p || ''); }
function shotAt(row) { return row.watch_time !== null && row.watch_time !== undefined ? row.watch_time : row.time_s; }
function isShot(row) { return !row.row_kind || row.row_kind === 'shot'; }
function whoWords(row) { return '#' + (row.number || '?') + (row.name ? ' ' + row.name : ''); }
function spotWords(row) { return isFree(row) ? '' : (row.zone ? row.zone.toLowerCase() : 'spot not set'); }
function eventWords(row) {
  if (String(row.event_key || '').indexOf('footage:') === 0) {         // marked on Game Footage: one player, one thing
    return { steal: 'Steal', turnover: 'Turnover', assist: 'Assist', rebound: 'Rebound' }[row.row_kind] + ' by #' + (row.from_number || '?');
  }
  const from = '#' + (row.from_number || '?'), to = '#' + (row.to_number || '?');
  const words = { pass: 'Pass ' + from + ' to ' + to, turnover: 'Turnover by ' + from, steal: 'Steal by ' + to + ' from ' + from,
                  assist: 'Assist ' + from + ' to ' + to }[row.row_kind] || row.row_kind;
  return words + (row.confirmed ? '' : ' (from tracking)');
}

function rowWords(row) {
  if (!isShot(row)) return eventWords(row);
  return (row.made ? 'Made ' : 'Missed ') + kindOf(row) + (row.zone && row.zone !== 'Free throws' ? ' ' + row.zone.toLowerCase() : '') +
         ' · ' + whoWords(row) + ' · ' + periodWords(row.period);
}
// The clip panel's headline: MADE · 3PT LEFT WING · #3 NAME · Q3 · VIDEO 46:09. The time is the video's: the
// data has no game clock.
function headline(row) {
  return [row.made ? 'Made' : 'Miss', (kindOf(row) + ' ' + spotWords(row)).trim(), whoWords(row),
          periodWords(row.period), 'video ' + clock(shotAt(row))].filter(Boolean).join(' · ');
}
function stemOf(row) { return row.stem || (st.data ? st.data.stem : ''); }
// Game Footage opens a few seconds before the shot with its mark lit: the one place a shot is watched in the whole
// game and its spot, jersey number or make/miss is changed.
function footageLink(row) {
  const at = Math.max(0, shotAt(row) - BEFORE);
  return withParams('footage.html', { game: stemOf(row), t: at.toFixed(2), mark: isShot(row) ? String(row.id) : null });
}

// The season the screen is about (the sidebar's picker, remembered) and what it shows: one game, or the season totals.
// stats.html?scope=season opens the season (the older stats.html?view=season still does).
const scope = { season: null, mode: urlParam('scope') === 'season' || urlParam('view') === 'season' ? 'season' : 'game', games: [],
                totals: null, shots: null };

async function start() {
  const listed = await api('/api/stats/games');
  scope.games = listed.games;
  api('/api/seasons').then(function (reply) {
    reply.seasons.forEach(function (row) { seasonNames[row.id] = row.name; });
    if (st.data) drawGameHead();
  }).catch(function () {});
  scope.season = await pickedSeason();
  // A link to one game (?game=) opens that game's season. A training video is no season's game, and neither is a
  // game the list does not know (a training video that is only on Google Drive so far): the picker shows it for as
  // long as it is the game asked for, and never another game in its place.
  const linked = scope.games.find(function (g) { return g.stem === urlParam('game'); });
  if (urlParam('game') && !linked) scope.games.push({ stem: urlParam('game'), title: urlParam('game'), shots: 0, season_id: null, film: true });
  if (linked && !linked.film && linked.season_id !== scope.season) {
    scope.season = linked.season_id;
    rememberSeason(scope.season);
    document.querySelectorAll('select.season-pick').forEach(function (select) { select.value = scope.season; });
    showSideRecord(scope.season);
  }
  byId('game-pick').addEventListener('change', function () { pauseClips(); load(this.value); });
  onSeasonPicked(function (id) { scope.season = id; fillGames(); show().catch(function (problem) { empty(problem.message); }); });
  // Our name is the school's and the mascot's from the settings (the same words the sidebar and Camera show).
  if (!STATIC) {
    api('/api/branding').then(function (info) {
      st.ourName = [info.school_name, info.mascot].filter(Boolean).join(' ');
      // The box score cards say the mascot large and the school under it, as the design does.
      st.ourShort = info.mascot || info.school_name || '';
      st.ourSchool = info.mascot ? info.school_name || '' : '';
      if (st.data) drawGameHead();
      drawAll();
    }).catch(function () {});
  }
  fillGames();
  await show();
}

// The game picker: the chosen season's games only (a test clip only when a link asked for it).
function fillGames() {
  const pick = byId('game-pick');
  const fromUrl = urlParam('game');
  const games = scope.games.filter(function (g) {
    return g.film ? g.stem === fromUrl : g.season_id === scope.season && (!g.test_clip || g.stem === fromUrl);
  });
  const wanted = (games.find(function (g) { return g.stem === fromUrl; }) || games.find(function (g) { return g.shots; }) || games[0] || {}).stem;
  pick.replaceChildren.apply(pick, games.map(function (g) {
    return el('option', { value: g.stem, selected: g.stem === wanted }, g.title + (g.shots ? ' · ' + g.shots + ' shots' : ''));
  }));
}

// The address says what is on the screen, so a link opens the same game (or season) in the same view.
function address() {
  const view = st.tab === 'shots' ? (st.view === 'heat' ? 'heat' : 'shots') : null;
  const stem = byId('game-pick').value;
  history.replaceState(null, '', withParams('stats.html', scope.mode === 'season' ? { scope: 'season', view: view }
    : { game: stem, view: view, early: st.data && st.data.stem === stem && st.data.early ? '1' : null }));
}

// Which parts of the page show: by scope (game or season), by view (Box score or Shot chart), or only a message.
function layout(problem) {
  const season = scope.mode === 'season', shots = st.tab === 'shots', ok = !problem;
  byId('st-page').dataset.view = st.tab;
  byId('st-page').dataset.scope = scope.mode;
  byId('st-empty').hidden = ok;
  byId('st-season').hidden = !(ok && season && !shots);
  byId('st-tiles').hidden = !(ok && shots);
  byId('st-filters').hidden = !(ok && shots);
  // Box score: the roster column and the middle (score, tables). Shot chart: the court and the clip panel.
  byId('gs-box').hidden = !(ok && !season && !shots);
  byId('st-main').hidden = !(ok && shots);
  byId('g-game').hidden = !season;
  byId('game-pick').hidden = season;
  // Three buttons, two views of the page: Heat map is the Shot chart view with the court shaded by zone.
  const lit = st.tab === 'shots' ? (heatDrawn() ? 'heat' : 'shots') : st.tab;
  for (const b of byId('view-tabs').querySelectorAll('button')) {
    b.classList.toggle('on', b.dataset.view === lit);
    if (b.dataset.view === lit) b.setAttribute('aria-current', 'page'); else b.removeAttribute('aria-current');
  }
  // The five tabs are one game's: in the season scope there is no single game, so they go.
  const stem = byId('game-pick').value;
  byId('game-tabs').hidden = season || !stem;
  if (!season && stem) fillGameTabs(stem, 'stats');
}

async function show() {
  pauseClips();
  if (scope.mode === 'season') { await showSeason(); return; }
  if (!byId('game-pick').value) {
    st.data = null;
    byId('st-score').replaceChildren();
    byId('st-line').textContent = '';
    address();
    empty('No game with a video in this season yet. Pick another season, or add a game in Settings.');
    return;
  }
  await load(byId('game-pick').value);
}

function madeTried(part) {
  part = part || {};
  if (!part.tried) return NONE;
  return part.made + '/' + part.tried + (part.pct === null || part.pct === undefined ? '' : ' · ' + part.pct + '%');
}
function oneDecimal(value) { return value === null || value === undefined ? NONE : String(value); }
function gameWords(game) { return game.opponent ? 'vs ' + game.opponent : game.stem; }
function gameAndDate(game) { return gameWords(game) + (game.date ? ' (' + game.date + ')' : ''); }

// Season totals: GET /api/stats/season/<id>. Only that season's games are added up.
async function showSeason() {
  const box = byId('st-season');
  const asked = scope.season;
  st.data = null;
  st.player = ''; st.game = ''; st.zone = ''; st.picked = null;
  cur.rows = []; cur.court = COURT_DRAWN; cur.games = []; cur.skipped = []; cur.note = 'Adding up the season...';
  byId('st-early').hidden = true;
  box.replaceChildren(el('div', { class: 'hint' }, 'Adding up the season...'));
  layout();
  address();
  drawAll();
  let d;
  try {
    d = scope.totals && scope.totals.season.id === asked ? scope.totals : await api('/api/stats/season/' + enc(asked));
  } catch (problem) {
    if (scope.mode !== 'season' || scope.season !== asked) return;
    box.replaceChildren(el('div', { class: 'callout callout-red' }, problem.message));
    if (st.tab === 'shots') empty(problem.message);
    return;
  }
  if (scope.mode !== 'season' || scope.season !== asked) return;     // the coach moved on while it was adding up
  scope.totals = d;
  byId('st-early').hidden = true;
  const name = d.season.id === 'unassigned' ? 'No season' : 'Season ' + seasonName(d.season.name);
  cur.season = name;
  byId('st-line').textContent = 'Season totals · ' + name + ' · ' + plural(d.games_count, 'game') + ' with a video · this season only';
  byId('st-score').title = 'The season record, from the final scores typed in';
  byId('st-score').replaceChildren(
    el('div', { class: 'side us' }, [el('span', { class: 'name' }, 'Record'), el('span', { class: 'sub' }, 'typed final scores')]),
    el('div', { class: 'points' }, d.record.text || NONE));
  const tagged = d.tagged_points || 0;
  const strip = el('div', { class: 'st-strip', style: 'margin: 0 0 14px' }, [
    ['Points per game', oneDecimal(d.points_per_game)], ['Allowed per game', oneDecimal(d.allowed_per_game)],
    ['Field goals', madeTried(d.field_goals)], ['Threes', madeTried(d.threes)], ['Free throws', madeTried(d.free_throws)],
    ['Tagged points', String(tagged)]].map(function (pair) { return el('span', {}, [pair[0] + ' ', el('b', {}, pair[1])]); }));
  const head = el('tr', {}, ['#', 'Player', 'GP', 'PTS', 'PPG', 'FG', '3PT', 'FT', 'Distance / game'].map(function (h) { return el('th', {}, h); }));
  const rows = d.players.map(function (p) {
    const feet = p.distance_per_game_ft;
    const flagged = jerseyOutOfRange(p.number);
    return el('tr', {}, [el('td', { class: flagged ? 'jersey-flag' : null, title: flagged ? JERSEY_FLAG_WORDS : null }, p.number), el('td', {}, p.name || el('span', { class: 'muted' }, 'Not on the roster')),
      el('td', {}, String(p.games)), el('td', {}, String(p.points)), el('td', {}, oneDecimal(p.points_per_game)),
      el('td', {}, madeTried(p.field_goals)), el('td', {}, madeTried(p.threes)), el('td', {}, madeTried(p.free_throws)),
      el('td', {}, feet ? (feet >= 528 ? (feet / 5280).toFixed(1) + ' mi' : feet + ' ft') : NONE)]);
  });
  rows.push(el('tr', { class: 'tot' }, [el('td', {}, ''), el('td', {}, 'Team'), el('td', {}, String(d.games_count)), el('td', {}, String(tagged)),
    el('td', {}, d.games_count ? (tagged / d.games_count).toFixed(1) : NONE), el('td', {}, madeTried(d.field_goals)),
    el('td', {}, madeTried(d.threes)), el('td', {}, madeTried(d.free_throws)), el('td', {}, '')]));
  const counted = d.games.length
    ? 'Games counted: ' + d.games.map(gameAndDate).join(' · ')
    : 'No game with a video in this season yet.';
  // (a null among the children would be written out as the word "null": they are left out)
  box.replaceChildren.apply(box, [
    el('div', { class: 'card-head middle' }, [el('h2', { class: 'card-title-small' }, name + ' totals'),
      d.season.id !== 'unassigned' ? el('a', { class: 'card-link-right', href: withParams('players.html', { season: d.season.id }) }, 'Players page →') : null]),
    strip,
    el('div', { class: 'table-wrap' }, el('table', { class: 'table box', style: 'width: 100%' }, [el('thead', {}, head), el('tbody', {}, rows)])),
    el('div', { class: 'small muted', style: 'margin-top: 10px' }, counted),
    d.early && d.early.count ? el('div', { class: 'small muted', id: 'st-early-count', title: d.early.games.map(gameAndDate).join(' · ') },
      plural(d.early.count, 'game') + ' with early stats, not counted') : null,
    d.provisional ? el('div', { class: 'small muted' }, 'Some courts were marked with stand-in clicks, so shot positions are rough.') : null].filter(Boolean));
  if (st.tab !== 'shots') { cur.note = ''; return; }
  const got = await seasonShots(d);
  if (!got || scope.mode !== 'season' || scope.season !== asked) return;
  cur.rows = got.rows; cur.court = got.court || COURT_DRAWN; cur.games = got.games; cur.skipped = got.skipped; cur.note = '';
  drawAll();
}

// The season's shot chart: the shots of every counted game that has tagged shots (GET /api/stats/<game>, one game
// at a time), put on one court. A game with early stats is not counted, as in the season totals.
async function seasonShots(d) {
  const asked = d.season.id;
  if (scope.shots && scope.shots.id === asked) return scope.shots;
  const wanted = d.games.filter(function (game) {
    const listed = scope.games.find(function (g) { return g.stem === game.stem; });
    return listed && listed.shots > 0;
  });
  const got = { id: asked, rows: [], court: null, games: [], skipped: [] };
  for (let i = 0; i < wanted.length; i++) {
    if (scope.mode !== 'season' || scope.season !== asked || st.tab !== 'shots') return null;
    cur.note = 'Loading game ' + (i + 1) + ' of ' + wanted.length + '...';
    drawCourtHead();
    let reply;
    try { reply = await api('/api/stats/' + enc(wanted[i].stem)); } catch (problem) { got.skipped.push(gameWords(wanted[i])); continue; }
    const twice = wanted.filter(function (game) { return gameWords(game) === gameWords(wanted[i]); }).length > 1;
    got.games.push({ stem: reply.stem, words: gameWords(wanted[i]) + (twice && wanted[i].date ? ' ' + fmtDate(wanted[i].date) : ''), reply: reply });
  }
  // Courts differ in width: the widest one is drawn, and a shot keeps its distance from the middle of the court.
  got.games.forEach(function (game) { if (!got.court || game.reply.court.width_ft > got.court.width_ft) got.court = game.reply.court; });
  got.games.forEach(function (game) {
    const shift = (got.court.width_ft - game.reply.court.width_ft) / 2;
    game.reply.shots.forEach(function (row) {
      got.rows.push(Object.assign({}, row, { stem: game.stem, game: game.words, watch_url: game.reply.watch.url,
                                             across: row.across === null || row.across === undefined ? null : row.across + shift }));
    });
    delete game.reply;
  });
  scope.shots = got;
  return got;
}

function empty(text) {
  byId('st-early').hidden = true;
  byId('st-draft').hidden = true;
  byId('st-empty-text').textContent = text;
  layout(true);
}

async function load(stem) {
  let d;
  try {
    d = await api('/api/stats/' + enc(stem));
  } catch (problem) {
    if (scope.mode !== 'game' || byId('game-pick').value !== stem) return;
    st.data = null;
    byId('st-score').replaceChildren();          // not the score of the game shown before
    byId('st-line').textContent = '';
    address();
    empty(problem.message + ' Stats come from the shots you mark on Game Footage.');
    return;
  }
  if (scope.mode !== 'game' || byId('game-pick').value !== stem) return;      // the coach moved on while it loaded
  st.data = d;
  // A training video: its own name in the picker, and no roster & colors card (its players are not the coach's).
  const option = Array.from(byId('game-pick').options).find(function (o) { return o.value === stem; });
  if (option && d.film) option.textContent = d.title + (d.shots.length ? ' · ' + d.shots.length + ' shots' : '');
  byId('opp-card').hidden = !!d.film;
  st.editingScores = false;
  st.player = ''; st.game = ''; st.zone = ''; st.picked = null;
  cur.rows = d.shots.map(function (row) { return Object.assign({ stem: d.stem, watch_url: d.watch.url }, row); });
  cur.court = d.court; cur.games = []; cur.skipped = []; cur.note = '';
  // Early stats (stats.html?game=<stem>&early=1): the yellow banner, and the flag kept in the address.
  const early = d.early;
  byId('st-early').textContent = early ? early.words : '';
  byId('st-early').hidden = !early;
  address();
  layout();
  drawGameHead();
  loadOpponent(stem);
  aimVideo();
  drawAll();
  drawDraft(stem);
}

// The gate: until every AI Review flag of this game is resolved, these numbers are a draft (and the season totals
// on Home leave the game out). GET /api/ai-review/<stem> works the flags out afresh.
function drawDraft(stem) {
  const box = byId('st-draft');
  box.hidden = true;
  if (STATIC || (st.data && st.data.no_video)) return;
  api('/api/ai-review/' + enc(stem)).then(function (reply) {
    if (!st.data || st.data.stem !== stem || !reply.open) return;
    box.replaceChildren(el('b', {}, 'Draft: ' + plural(reply.open, 'flag') + ' left. '),
      'Your marks and the model disagree in ' + (reply.open === 1 ? 'one place' : reply.open + ' places') + '. Final stats wait until each one is resolved. ',
      el('a', { href: withParams('review.html', { game: stem }) }, 'Resolve them in AI Review →'));
    box.hidden = false;
  }).catch(function () {});
}

// The score in the page head. The final score typed in when there is one (a side nobody typed shows a dash);
// else the points of the tagged shots, said so; else no score at all.
function drawGameHead() {
  const d = st.data, score = d.score || {}, info = d.info || {};
  const known = function (value) { return value !== null && value !== undefined; };
  let us = null, them = null, from = 'No score yet';
  if (known(score.typed_us) || known(score.typed_them)) { us = score.typed_us; them = score.typed_them; from = 'Final score'; }
  else if (d.shots.length) { us = score.us; them = score.them; from = 'Tagged points so far'; }
  const squad = info.squad ? info.squad.charAt(0).toUpperCase() + info.squad.slice(1) + ' squad' : '';
  const points = function (value) { return el('span', { class: known(value) ? null : 'none' }, known(value) ? String(value) : NONE); };
  byId('st-score').title = from === 'Final score'
    ? 'The final score typed in' + (d.shots.length ? '. The shots tagged so far add up to ' + score.us + TO + score.them : '')
    : from === 'No score yet' ? 'No score has been given for this game yet' : 'The points of the shots tagged so far, not the final score';
  byId('st-score').replaceChildren(
    el('div', { class: 'side us' }, [el('span', { class: 'name' }, st.ourName || 'Our team'), el('span', { class: 'sub' }, [squad, from].filter(Boolean).join(' · '))]),
    el('div', { class: 'points' }, [points(us), el('span', { class: 'dash' }, TO), points(them)]),
    el('div', { class: 'side' }, [el('span', { class: 'name' }, d.film ? 'Opponent' : info.opponent || 'Opponent'), el('span', { class: 'sub' }, fmtDate(info.date))]));
  // The line under the title, as the design writes it: vs Opponent · 17 Nov 2026 · Home, then how many shots are tagged.
  const where = info.home === true ? 'Home' : info.home === false ? 'Away' : '';
  byId('st-line').textContent = [d.title, fmtDate(info.date), where,
    d.no_video ? (d.film ? 'Training Film · not on this computer yet' : 'No video yet')
               : (d.film ? 'Training Film · ' : '') + plural(d.shots.length, d.from === 'footage' ? 'marked shot' : 'tagged shot')].filter(Boolean).join(' · ');
  if (d.film) {
    byId('back-link').textContent = '← Training Film';
    byId('back-link').href = 'random.html';
    return;
  }
  const season = scope.season && scope.season !== ALL_VIDEOS ? scope.season : null;
  byId('back-link').textContent = '← Games' + (season && seasonNames[season] ? ' · ' + seasonNames[season] : '');
  byId('back-link').href = withParams('games.html', { season: season });
}

// A roster number (or a line of the box score): that player's shot spots, makes and misses, on the Shot chart.
function showPlayerShots(number) {
  st.player = number;
  st.picked = null;
  if (st.tab !== 'shots') {
    st.tab = 'shots';
    pauseClips();
    address(); layout(); aimVideo();
  }
  drawAll();
}

// The shots on the screen. Box score: the chosen team and player. Shot chart: every filter.
function filtered() {
  const every = st.tab === 'shots';
  return cur.rows.filter(function (row) {
    if ((st.team === 'us') !== !!row.us) return false;
    if (st.player && (row.number || '?') !== st.player) return false;
    if (!every) return true;
    return (!st.game || row.stem === st.game) && (!st.type || kindOf(row) === st.type) && (!st.half || row.half === st.half) &&
           (!st.result || (st.result === 'made') === row.made);
  });
}
// The zones are a way to draw the Shot chart view; Box score always shows the shots themselves.
function zonesDrawn() { return (st.view === 'zones' || st.view === 'heat') && st.tab === 'shots'; }
function heatDrawn() { return st.view === 'heat' && st.tab === 'shots'; }
// The zone a shot counts in: the heat map's own zones (worked out from the spot), else the server's words.
function zoneOfRow(row) { return heatDrawn() ? heatZoneOfRow(row) : row.zone; }
function placedOf(rows) { return rows.filter(function (row) { return !isFree(row) && row.across !== null && row.across !== undefined; }); }

// The players with a shot, for the Player pills: the chosen team's (and the chosen game's, in the season scope).
function shooters() {
  const seen = {};
  cur.rows.forEach(function (row) {
    if ((st.team === 'us') !== !!row.us || (st.game && row.stem !== st.game)) return;
    const number = row.number || '?';
    seen[number] = seen[number] || { number: number, name: '' };
    if (!seen[number].name && row.name) seen[number].name = row.name;
  });
  const order = function (p) { return /^\d+$/.test(p.number) ? Number(p.number) : 999; };
  return Object.keys(seen).map(function (key) { return seen[key]; }).sort(function (a, b) { return order(a) - order(b); });
}
// Opponents' numbers from different games are different players: no Player pills for "Them" over a whole season.
function playersMixed() { return scope.mode === 'season' && st.team === 'them' && !st.game; }

// The playlist: the shots that pass the filters (or the clicked zone's), in game order.
function playlist() {
  let rows = filtered();
  if (zonesDrawn() && st.zone) rows = rows.filter(function (row) { return zoneOfRow(row) === st.zone; });
  const order = function (row) { return cur.games.findIndex(function (g) { return g.stem === row.stem; }); };
  return rows.slice().sort(function (a, b) { return (order(a) - order(b)) || (shotAt(a) - shotAt(b)); });
}

// A chosen game, player, zone or shot that is no longer on the screen is let go.
function tidy() {
  if (st.game && !cur.games.some(function (g) { return g.stem === st.game; })) st.game = '';
  if (st.tab === 'shots' && st.player && (playersMixed() || !shooters().some(function (p) { return p.number === st.player; }))) st.player = '';
  if (!zonesDrawn()) st.zone = '';
  if (st.zone && !placedOf(filtered()).some(function (row) { return zoneOfRow(row) === st.zone; })) st.zone = '';
  if (st.picked && (st.tab === 'shots' ? playlist() : filtered()).indexOf(st.picked) < 0) {
    st.picked = null;
    byId('panel-video').pause();
  }
}

function drawAll() {
  tidy();
  drawFilters(); drawTiles(); drawCourt(); drawCourtHead(); drawLegend(); drawPanel(); drawCaption();
  if (st.data) { drawQuarters(); drawBoxes(); drawPbp(); }
}

/* ---- Shot chart: the tiles and the filters ---- */

function madeOf(list) { return list.filter(function (row) { return row.made; }).length; }
function setTile(id, value, small) {
  const tile = byId(id);
  tile.querySelector('.tile-value').textContent = value === null ? NONE : value;
  tile.querySelector('.tile-value').classList.toggle('none', value === null);
  tile.querySelector('.st-tile-pct').textContent = value === null ? '' : (small || '');
}
// FG, 2PT, 3PT, FT and eFG% of exactly the shots that pass the filters. No attempts: a dash.
function drawTiles() {
  const rows = filtered();
  const fg = rows.filter(function (row) { return !isFree(row); });
  const threes = fg.filter(function (row) { return row.worth === 3; });
  const twos = fg.filter(function (row) { return row.worth !== 3; });
  const fts = rows.filter(isFree);
  [['tile-fg', fg], ['tile-2pt', twos], ['tile-3pt', threes], ['tile-ft', fts]].forEach(function (pair) {
    const list = pair[1];
    setTile(pair[0], list.length ? madeOf(list) + TO + list.length : null, list.length ? Math.round(madeOf(list) / list.length * 100) + '%' : '');
  });
  setTile('tile-efg', fg.length ? ((madeOf(fg) + 0.5 * madeOf(threes)) / fg.length * 100).toFixed(1) + '%' : null, '');
}

const SEGS = { 'f-view': 'view', 'f-game': 'game', 'f-team': 'team', 'f-type': 'type', 'f-half': 'half',
               'f-result': 'result', 'f-player': 'player' };

function drawFilters() {
  // Game (season scope): the whole season, or one of its games with tagged shots.
  const games = byId('f-game');
  games.replaceChildren.apply(games, [el('button', { type: 'button', 'data-v': '' }, 'Season')].concat(cur.games.map(function (game) {
    return el('button', { type: 'button', 'data-v': game.stem }, game.words);
  })));
  // Player: All, then one pill per player with a shot (number, and the name when it is known).
  const players = byId('f-player');
  byId('g-player').hidden = playersMixed();
  players.replaceChildren.apply(players, [el('button', { type: 'button', 'data-v': '' }, 'All')].concat(shooters().map(function (p) {
    return el('button', { type: 'button', 'data-v': p.number }, [el('b', {}, p.number === '?' ? 'No number' : p.number), p.name || '']);
  })));
  for (const id in SEGS) for (const b of byId(id).querySelectorAll('button')) b.classList.toggle('on', b.dataset.v === st[SEGS[id]]);
}

function clearFilters() { st.game = ''; st.type = ''; st.half = ''; st.result = ''; st.player = ''; st.zone = ''; drawAll(); }

/* ---- the court ---- */

function teamWords() {
  if (st.team === 'us') return st.ourName || 'Our team';
  return scope.mode === 'season' ? 'Opponents' : ((st.data && st.data.info.opponent) || 'Opponent');
}

function drawCourt() {
  const svg = byId('court');
  const size = cur.court;
  const width = size.width_ft, half = size.length_ft / 2, scale = 480 / width;
  const x = function (a) { return 10 + a * scale; }, y = function (b) { return 10 + b * scale; };
  const bottom = y(half);
  svg.setAttribute('viewBox', '0 0 500 ' + Math.round(bottom + 10));
  svg.replaceChildren();
  function shape(tag, attrs, text, parent) {
    const node = document.createElementNS(SVG, tag);
    for (const name in attrs) node.setAttribute(name, attrs[name]);
    if (text !== undefined && text !== null) node.textContent = text;
    (parent || svg).appendChild(node);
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
  const placed = placedOf(rows);
  if (heatDrawn()) {
    drawHeat(svg, shape, size, placed, x, y, scale);
  } else if (zonesDrawn()) {
    zonesOf(placed).forEach(function (zone) {
      const p = zone.pct || 0;
      const fill = p >= 0.5 ? '#22c55e' : p >= 0.33 ? '#f5c518' : '#d81e27';
      const on = st.zone === zone.zone;
      const g = shape('g', { class: 'zone', 'data-zone': zone.zone });
      shape('circle', { cx: x(zone.across), cy: y(zone.from_baseline), r: 22 + Math.min(zone.attempts, 10) * 2, fill: fill, opacity: on ? 0.5 : 0.28,
                        stroke: on ? '#ffffff' : 'none', 'stroke-width': 2 }, null, g);
      shape('text', { x: x(zone.across), y: y(zone.from_baseline) - 2, 'text-anchor': 'middle', 'font-size': 17, 'font-weight': 800, fill: '#fff', 'font-family': 'Barlow, sans-serif' }, pctWords(zone.pct), g);
      shape('text', { x: x(zone.across), y: y(zone.from_baseline) + 15, 'text-anchor': 'middle', 'font-size': 11, fill: '#ddd', 'font-family': 'Barlow, sans-serif' }, zone.made + '/' + zone.attempts + ' ' + zone.zone.toLowerCase(), g);
      shape('title', {}, zone.zone + ': ' + zone.made + ' of ' + zone.attempts + (st.tab === 'shots' ? '. Click for a playlist of these shots' : ''), g);
      g.addEventListener('click', function () { st.zone = st.zone === zone.zone ? '' : zone.zone; drawAll(); });
    });
  } else {
    placed.filter(function (row) { return !row.made; }).forEach(function (row) {
      const cx = x(row.across), cy = y(row.from_baseline);
      const g = shape('g', { class: 'mark', 'data-shot': row.id });
      shape('circle', { cx: cx, cy: cy, r: 10, fill: 'transparent' }, null, g);
      shape('path', { d: 'M' + (cx - 6) + ' ' + (cy - 6) + 'l12 12m0-12l-12 12', stroke: '#a1a1aa', 'stroke-width': 2.5, 'stroke-linecap': 'round' }, null, g);
      shape('title', {}, rowWords(row), g);
      g.addEventListener('click', function () { pick(row, true); });
    });
    placed.filter(function (row) { return row.made; }).forEach(function (row) {
      const dot = shape('circle', { class: 'mark', 'data-shot': row.id, cx: x(row.across), cy: y(row.from_baseline), r: row.worth === 3 ? 8 : 7, fill: '#22c55e', stroke: '#fff', 'stroke-width': 1.5 });
      shape('title', {}, rowWords(row), dot);
      dot.addEventListener('click', function () { pick(row, true); });
    });
    // The shot that was clicked: a red ring round it.
    if (st.picked && placed.indexOf(st.picked) >= 0) {
      shape('circle', { cx: x(st.picked.across), cy: y(st.picked.from_baseline), r: 13, fill: 'none', stroke: '#d81e27', 'stroke-width': 3, 'pointer-events': 'none' });
    }
  }
  drawCourtEmpty(rows, placed);
  drawHeatTable(placed);
  // What is not on the drawing, in words.
  const fts = rows.filter(isFree).length, lost = rows.length - fts - placed.length;
  const notes = [];
  if (lost) notes.push(plural(lost, 'shot') + ' with no spot on the court ' + (lost === 1 ? 'is' : 'are') + ' not drawn' + (st.tab === 'shots' ? ' (in the playlist all the same)' : ''));
  if (fts) notes.push(plural(fts, 'free throw') + ' not drawn');
  if (cur.skipped.length) notes.push('Could not be read: ' + cur.skipped.join(', '));
  if (scope.mode === 'season' && cur.games.length) notes.push('Shots from ' + plural(cur.games.length, 'counted game') + ' with tagged shots');
  notes.push('Both ends are folded onto one half, hoop at the top');
  byId('st-note').textContent = notes.join('. ') + '.';
}

// Nothing to draw: say why, and what to do about it.
function drawCourtEmpty(rows, placed) {
  const box = byId('court-empty');
  box.hidden = placed.length > 0;
  if (placed.length) return;
  let big, why = '', action = null;
  const stem = byId('game-pick').value;
  if (cur.note) {
    big = cur.note;
  } else if (!cur.rows.length && scope.mode === 'season') {
    const early = scope.totals && scope.totals.early ? scope.totals.early.count : 0;
    big = 'No tagged shots in this season yet';
    why = 'A game counts here once its shots are marked on Game Footage. Open a game from Home, mark its shots, and they land on this court.' +
          (early ? ' ' + plural(early, 'game') + ' with early stats ' + (early === 1 ? 'is' : 'are') + ' not counted yet.' : '');
    action = el('a', { class: 'btn btn-red btn-sm', href: 'home.html' }, 'Open Home');
  } else if (!cur.rows.length) {
    big = 'No shots marked yet';
    why = 'Watch this game on Game Footage and mark each shot from the keyboard. They land on this court.';
    action = el('a', { class: 'btn btn-red btn-sm', id: 'empty-camera', href: withParams('footage.html', { game: stem }) }, 'Mark shots on Game Footage');
  } else if (!rows.length) {
    big = 'No shot matches';
    if (st.tab === 'shots') {
      why = 'No tagged shot passes these filters.';
      action = el('button', { class: 'btn btn-outline btn-sm', type: 'button', onclick: clearFilters }, 'Clear the filters');
    } else if (st.player) {
      why = '#' + st.player + ' has no tagged shot in this game.';
      action = el('button', { class: 'btn btn-outline btn-sm', type: 'button', onclick: function () { st.player = ''; drawAll(); } }, 'Show the whole team');
    } else {
      why = st.team === 'us' ? 'No shot of ours is tagged in this game yet.' : 'No shot of theirs is tagged in this game yet.';
    }
  } else {
    const fts = rows.filter(isFree).length, lost = rows.length - fts;
    big = 'Nothing to draw here';
    why = [lost ? plural(lost, 'shot') + ' with no spot on the court yet' : '', fts ? plural(fts, 'free throw') : ''].filter(Boolean).join(' and ') + '.' +
          (lost ? (st.tab === 'shots' ? ' Pick one in the playlist and press Fix spot / # to set where it was taken.'
                                      : ' Open Shot chart, pick one in the playlist and press Fix spot / # to set where it was taken.') : '');
  }
  box.replaceChildren.apply(box, [el('div', { class: 'big' }, big), why ? el('div', { class: 'why' }, why) : null, action].filter(Boolean));
}

// The line over the court. Shot chart: WHO · HALF COURT · N FIELD-GOAL ATTEMPTS. Box score: who is showing, and
// that player's (or the team's) shooting.
function drawCourtHead() {
  const rows = filtered();
  const fg = rows.filter(function (row) { return !isFree(row); });
  if (st.tab === 'shots') {
    const game = cur.games.find(function (g) { return g.stem === st.game; });
    byId('court-title').textContent = cur.note || [teamWords(), scope.mode === 'season' ? (game ? game.words : cur.season) : null, 'Half court',
                                                   plural(fg.length, 'field-goal attempt')].filter(Boolean).join(' · ');
    byId('st-strip').replaceChildren();
    byId('court-hint').textContent = 'Click a shot for its clip · Click a zone for a playlist';
    return;
  }
  byId('court-title').textContent = 'Shot chart + clip';
  byId('court-hint').textContent = '';
  const threes = fg.filter(function (row) { return row.worth === 3; }), fts = rows.filter(isFree);
  const points = rows.reduce(function (sum, row) { return sum + (row.made ? (isFree(row) ? 1 : (row.worth || 2)) : 0); }, 0);
  const shooter = st.player && st.data ? st.data.box[st.team].players.find(function (p) { return p.number === st.player; }) : null;
  const who = st.player ? '#' + st.player + (shooter && shooter.name ? ' ' + shooter.name : '') : 'the whole team';
  byId('st-strip').replaceChildren('Showing: ', el('b', {}, who), ' · ' + plural(points, 'tagged point') + ' · ' + madeOf(fg) + TO + fg.length + ' FG · ' +
                                   madeOf(threes) + TO + threes.length + ' 3P · ' + madeOf(fts) + TO + fts.length + ' FT');
}

function drawLegend() {
  const key = function (mark, words) { return el('span', { class: 'key' }, [mark, words]); };
  const parts = heatDrawn() ? heatLegend() : zonesDrawn()
    ? [key(el('span', { class: 'shade', style: 'background: #22c55e' }), 'FG 50% or better'), key(el('span', { class: 'shade', style: 'background: #f5c518' }), '33% or better'),
       key(el('span', { class: 'shade', style: 'background: #d81e27' }), 'below 33%'), el('span', {}, 'Zone view shades the court by FG% · label is FG%, then made/attempts')]
    : [key(el('span', { class: 'dot' }), 'Made'), key(el('span', { class: 'cross' }, '\u2715'), 'Missed (X)'), key(el('span', { class: 'ring' }), 'Selected play'),
       st.tab === 'shots' ? el('span', {}, 'Zone view shades the court by FG%') : null];
  byId('st-legend').replaceChildren.apply(byId('st-legend'), parts.filter(Boolean));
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

/* ---- the heat map: the half court split into fixed zones, each shaded by its FG% ---- */

// The zones, in the order the table lists them (inside out). The same idea as the server's words for a spot
// (shots.area_name): the rim, the paint, the baseline strips, the elbows and the top of the key inside the arc; the
// corners, the wings and the top outside it. Left and right are the shooter's own, facing the hoop at the top.
const HEAT_ZONES = [['rim', 'At the rim'], ['paint', 'Paint'], ['lb', 'Left baseline'], ['rb', 'Right baseline'],
                    ['le', 'Left elbow'], ['re', 'Right elbow'], ['key', 'Top of the key'],
                    ['lc', 'Left corner 3'], ['rc', 'Right corner 3'], ['lw', 'Left wing 3'], ['rw', 'Right wing 3'], ['top', 'Top 3']];
const HEAT_NAMES = {};
HEAT_ZONES.forEach(function (zone) { HEAT_NAMES[zone[0]] = zone[1]; });
// FG% in five steps of one colour, dark (cold) to light (hot): red for us, blue for them, as everywhere in the app.
// The lightness climbs step by step, so the order reads without the colour too. [fill, the label's ink on it].
const HEAT_STEPS = [0, 0.25, 0.35, 0.45, 0.55];
const HEAT_WORDS = ['under 25%', '25–34%', '35–44%', '45–54%', '55% or better'];
const HEAT_RAMPS = { us: [['#4a1216', '#ffffff'], ['#7a1a20', '#ffffff'], ['#ad222b', '#ffffff'], ['#de4a52', '#ffffff'], ['#f7a8ac', '#15171c']],
                     them: [['#0f2f5c', '#ffffff'], ['#164a91', '#ffffff'], ['#2370cd', '#ffffff'], ['#519ced', '#15171c'], ['#a9cff8', '#15171c']] };
const HEAT_NONE = '#17171a';          // a zone nobody shot from: the court's own dark, with its name only

// Which zone a spot is in. across: feet from the left sideline; fromBaseline: feet from the baseline under the hoop.
function heatZoneAt(across, fromBaseline, size) {
  const width = size.width_ft, lane = size.lane_ft || 12, ft = size.free_throw_ft || 19, three = size.three_point_ft || 19.75;
  const hoopY = 5.25, forward = fromBaseline - hoopY, sideways = across - width / 2, side = sideways < 0 ? 'l' : 'r';
  const fromHoop = Math.hypot(forward, sideways);
  const outside = (fromBaseline <= hoopY ? Math.abs(sideways) : fromHoop) - three;
  if (fromHoop < 4) return 'rim';
  if (Math.abs(sideways) <= lane / 2 && fromBaseline <= ft) return 'paint';
  if (forward < 5) return side + (outside > 0 ? 'c' : 'b');
  const straight = Math.abs(sideways) < 0.45 * forward;
  if (outside <= 0) return straight ? 'key' : side + 'e';
  return straight ? 'top' : side + 'w';
}
function heatZoneOfRow(row) { return row.across === null || row.across === undefined ? '' : heatZoneAt(row.across, row.from_baseline, cur.court); }

// {zone id: {made, attempts, points, pct}} for the shots with a spot.
function heatStats(placed) {
  const found = {};
  placed.forEach(function (row) {
    const id = heatZoneOfRow(row);
    const z = found[id] = found[id] || { made: 0, attempts: 0, points: 0 };
    z.attempts += 1;
    if (row.made) { z.made += 1; z.points += row.worth || 2; }
  });
  for (const id in found) found[id].pct = found[id].made / found[id].attempts;
  return found;
}
function heatStep(pct) { let step = 0; HEAT_STEPS.forEach(function (from, at) { if (pct >= from) step = at; }); return step; }

// The court painted zone by zone: one small square per half foot, coloured by the zone it is in, so the zones'
// edges follow the real lines (the arc, the lane) without any geometry to keep in step. A thin dark seam separates
// two zones; the court's lines are drawn again on top; each zone carries its FG% and made/attempts.
function drawHeat(svg, shape, size, placed, x, y, scale) {
  const width = size.width_ft, half = size.length_ft / 2, cell = 0.5;
  const stats = heatStats(placed), ramp = HEAT_RAMPS[st.team === 'us' ? 'us' : 'them'];
  const cols = Math.round(width / cell), rowsN = Math.round(half / cell);
  const grid = [], middle = {};
  const fills = shape('g', { class: 'heat-fills' });
  for (let r = 0; r < rowsN; r += 1) {
    grid.push([]);
    let runStart = 0;
    for (let c = 0; c <= cols; c += 1) {
      const id = c < cols ? heatZoneAt((c + 0.5) * cell, (r + 0.5) * cell, size) : null;
      if (c < cols) {
        grid[r].push(id);
        const m = middle[id] = middle[id] || { a: 0, b: 0, n: 0 };
        m.a += (c + 0.5) * cell; m.b += (r + 0.5) * cell; m.n += 1;
      }
      // one rectangle per run of the same zone along the row
      if (c > 0 && id !== grid[r][runStart]) {
        const zone = grid[r][runStart], z = stats[zone];
        shape('rect', { x: x(runStart * cell), y: y(r * cell), width: (c - runStart) * cell * scale + 0.4, height: cell * scale + 0.4,
                        fill: z ? ramp[heatStep(z.pct)][0] : HEAT_NONE, 'data-zone': zone, class: 'zone' }, null, fills);
        runStart = c;
      }
    }
  }
  // the seams: a dark line wherever two zones meet
  let seams = '';
  for (let r = 0; r < rowsN; r += 1) {
    for (let c = 0; c < cols; c += 1) {
      if (c + 1 < cols && grid[r][c] !== grid[r][c + 1]) seams += 'M' + x((c + 1) * cell) + ' ' + y(r * cell) + 'v' + cell * scale;
      if (r + 1 < rowsN && grid[r][c] !== grid[r + 1][c]) seams += 'M' + x(c * cell) + ' ' + y((r + 1) * cell) + 'h' + cell * scale;
    }
  }
  shape('path', { d: seams, fill: 'none', stroke: '#0c0c0e', 'stroke-width': 2, 'stroke-linecap': 'square', 'pointer-events': 'none' });
  // the court's lines again, quietly, over the colours
  const ink = { fill: 'none', stroke: 'rgba(255,255,255,0.38)', 'stroke-width': 1.5, 'pointer-events': 'none' };
  const hoopY = 5.25, lane = size.lane_ft || 12, ftLine = size.free_throw_ft || 19, three = size.three_point_ft || 19.75;
  shape('rect', Object.assign({ x: x(width / 2 - lane / 2), y: 10, width: lane * scale, height: ftLine * scale }, ink));
  const left = x(width / 2 - three), right = x(width / 2 + three), radius = three * scale;
  shape('path', Object.assign({ d: 'M' + left + ' 10 L' + left + ' ' + y(hoopY) + ' A ' + radius + ' ' + radius + ' 0 0 0 ' + right + ' ' + y(hoopY) + ' L' + right + ' 10' }, ink));
  shape('rect', Object.assign({ x: 10, y: 10, width: 480, height: y(half) - 10 }, ink));
  shape('circle', { cx: x(width / 2), cy: y(hoopY), r: 0.75 * scale + 2, fill: 'none', stroke: '#ff7a1a', 'stroke-width': 2, 'pointer-events': 'none' });
  // the labels, and the outline of the zone whose shots are in the playlist
  HEAT_ZONES.forEach(function (zone) {
    const id = zone[0], m = middle[id], z = stats[id];
    if (!m) return;
    // The rim's own numbers sit just under the hoop, clear of the ring; the paint's a little lower, clear of them.
    const cx = x(m.a / m.n), cy = id === 'rim' ? y(hoopY + 2.2) : id === 'paint' ? y(ftLine - 5) : y(m.b / m.n);
    const ink2 = z ? ramp[heatStep(z.pct)][1] : '#8b8b92';
    const g = shape('g', { 'pointer-events': 'none' });
    if (z) {
      shape('text', { x: cx, y: cy, 'text-anchor': 'middle', 'font-size': id === 'rim' ? 13 : 17, 'font-weight': 800, fill: ink2, 'font-family': 'Barlow, sans-serif' }, pctWords(z.pct), g);
      shape('text', { x: cx, y: cy + (id === 'rim' ? 11 : 14), 'text-anchor': 'middle', 'font-size': id === 'rim' ? 9.5 : 11, 'font-weight': 600, fill: ink2, 'font-family': 'Barlow, sans-serif' }, z.made + '/' + z.attempts, g);
    } else if (id !== 'rim') {
      shape('text', { x: cx, y: cy + 4, 'text-anchor': 'middle', 'font-size': 10.5, fill: ink2, 'font-family': 'Barlow, sans-serif' }, 'no shots', g);
    }
  });
  fills.querySelectorAll('rect').forEach(function (rect) {
    const id = rect.dataset.zone, z = stats[id];
    const title = document.createElementNS(SVG, 'title');
    title.textContent = HEAT_NAMES[id] + ': ' + (z ? z.made + ' of ' + z.attempts + ' (' + pctWords(z.pct) + '), ' + plural(z.points, 'point') + '. Click for a playlist of these shots' : 'no shots from here');
    rect.appendChild(title);
    if (st.zone && st.zone !== id) rect.setAttribute('opacity', 0.45);
    rect.addEventListener('click', function () { if (!z) return; st.zone = st.zone === id ? '' : id; drawAll(); });
  });
}

function heatLegend() {
  const ramp = HEAT_RAMPS[st.team === 'us' ? 'us' : 'them'];
  const key = function (mark, words) { return el('span', { class: 'key' }, [mark, words]); };
  return [el('span', {}, 'FG% by zone:')].concat(HEAT_WORDS.map(function (words, at) {
    return key(el('span', { class: 'heat-chip', style: 'background: ' + ramp[at][0] }), words);
  })).concat([key(el('span', { class: 'heat-chip', style: 'background: ' + HEAT_NONE + '; border: 1px solid #3a3a40' }), 'no shots'),
              el('span', {}, 'Each zone: FG%, then made/attempts · click a zone for its shots')]);
}

// The same numbers as a table under the court (the heat map's table view): every zone with a shot, inside out, then
// all of them together. Follows the filters: the team, one player, one game or the season.
function drawHeatTable(placed) {
  const holder = byId('st-heat');
  holder.hidden = !heatDrawn() || !placed.length;
  if (holder.hidden) return;
  const stats = heatStats(placed), total = placed.length;
  const who = st.player ? '#' + st.player : teamWords();
  const row = function (name, z, id) {
    const on = id && st.zone === id;
    return el('tr', { class: (id ? 'pick' : 'total') + (on ? ' on' : ''), title: id ? 'Click for a playlist of these shots' : null,
                      onclick: id ? function () { st.zone = on ? '' : id; drawAll(); } : null },
      [el('td', {}, name), el('td', { class: 'num' }, z.made + TO + z.attempts), el('td', { class: 'num' }, pctWords(z.attempts ? z.made / z.attempts : null)),
       el('td', { class: 'num' }, String(z.points)), el('td', { class: 'num' }, Math.round(100 * z.attempts / total) + '%')]);
  };
  const all = { made: 0, attempts: 0, points: 0 };
  const lines = HEAT_ZONES.filter(function (zone) { return stats[zone[0]]; }).map(function (zone) {
    const z = stats[zone[0]];
    all.made += z.made; all.attempts += z.attempts; all.points += z.points;
    return row(zone[1], z, zone[0]);
  });
  holder.replaceChildren(
    el('div', { class: 'st-heat-title' }, 'Shooting by zone · ' + who + (scope.mode === 'season' && !st.game ? ' · season' : '')),
    el('table', { class: 'st-heat-table' }, [
      el('thead', {}, el('tr', {}, ['Zone', 'Made' + TO + 'Att', 'FG%', 'Points', 'Share of shots'].map(function (h, at) { return el('th', { class: at ? 'num' : null }, h); }))),
      el('tbody', {}, lines.concat([row('All zones', all, '')]))]));
}

/* ---- the clip ---- */

// A shot was clicked (on the court, in the playlist, in the play-by-play): mark it, say what it is, play its clip.
// Shot chart plays it in the clip panel; Box score plays it large over the page.
function pick(row, play) {
  st.picked = row;
  drawAll();
  if (!play) return;
  if (st.tab === 'shots') playIn(byId('panel-video'), row); else playClip(row);
}

// Play one row's clip in a video: from 4 seconds before to 2 after. The video is the row's own game's.
function playIn(video, row) {
  const url = row.watch_url || (st.data ? st.data.watch.url : '');
  const at = shotAt(row);
  video.clipFrom = Math.max(0, at - BEFORE);
  video.clipTo = at + AFTER;
  const go = function () { video.currentTime = video.clipFrom; video.play().catch(function () {}); };
  if (video.dataset.url !== url) { aim(video, url); video.addEventListener('loadedmetadata', go, { once: true }); }
  else if (video.readyState >= 1) go();
  else video.addEventListener('loadedmetadata', go, { once: true });
}
function aim(video, url) {
  if (!url || video.dataset.url === url) return;
  video.dataset.url = url;
  if (video.id === 'panel-video') st.videoProblem = false;
  video.src = url;
}
// One game: its video is made ready as the page opens, so the first click plays at once.
function aimVideo() { if (st.data) aim(byId(st.tab === 'shots' ? 'panel-video' : 'clip-video'), st.data.watch.url); }
function replay(video) { if (video.clipFrom === undefined) return; video.currentTime = video.clipFrom; video.play().catch(function () {}); }
function stopAtEnd() { if (this.clipTo !== undefined && this.currentTime >= this.clipTo) this.pause(); }
function pauseClips() { byId('panel-video').pause(); byId('clip-video').pause(); }

function playClip(row) {
  byId('clip-cap').textContent = rowWords(row) + ' · ' + clock(shotAt(row));
  byId('clip-camera').href = footageLink(row);
  byId('clip').hidden = false;
  playIn(byId('clip-video'), row);
}
byId('clip-video').addEventListener('timeupdate', stopAtEnd);
byId('panel-video').addEventListener('timeupdate', stopAtEnd);
byId('panel-video').addEventListener('error', function () { st.videoProblem = true; drawPanel(); });
byId('panel-video').addEventListener('click', function () { if (this.paused) { if (this.currentTime >= this.clipTo) replay(this); else this.play().catch(function () {}); } else this.pause(); });
byId('clip-again').addEventListener('click', function () { replay(byId('clip-video')); });
byId('clip-replay').addEventListener('click', function () { replay(byId('panel-video')); });
function closeClip() { byId('clip-video').pause(); byId('clip').hidden = true; }
byId('clip-close').addEventListener('click', closeClip);
byId('clip').addEventListener('click', function (event) { if (event.target === this) closeClip(); });
document.addEventListener('keydown', function (event) { if (event.key === 'Escape') closeClip(); });

// Shot chart: the clip panel. The chosen shot's headline and its two links, then the playlist.
function drawPanel() {
  const list = playlist(), row = st.picked, at = list.indexOf(row);
  byId('clip-idle').hidden = !!row && !st.videoProblem;
  byId('clip-idle').textContent = st.videoProblem && row ? 'The video of this game did not load here. Open in Game Footage to watch the shot.'
    : 'Click a shot on the court, or one in the list, to watch it here.';
  byId('clip-head').textContent = row ? headline(row) : (list.length ? 'No shot chosen yet.' : '');
  byId('clip-head').classList.toggle('idle', !row);
  byId('clip-window').replaceChildren.apply(byId('clip-window'), row
    ? ['Clip ', el('b', {}, clock(Math.max(0, shotAt(row) - BEFORE)) + ' ' + TO + ' ' + clock(shotAt(row) + AFTER)), ' of the video · 4s before the shot, 2s after'] : []);
  byId('clip-actions').hidden = !row;
  if (row) byId('clip-open').href = footageLink(row);
  // PLAYLIST · LEFT WING · 11 SHOTS
  const title = byId('pl-title');
  title.replaceChildren.apply(title, ['Playlist · ' + (st.zone ? (HEAT_NAMES[st.zone] || st.zone) + ' · ' : '') + plural(list.length, 'shot'),
    st.zone ? el('button', { type: 'button', onclick: function () { st.zone = ''; drawAll(); } }, 'All shots')
            : (zonesDrawn() && list.length ? el('span', {}, 'Click a zone to load') : null)].filter(Boolean));
  const holder = byId('playlist'), scrolled = holder.scrollTop;
  holder.replaceChildren.apply(holder, list.length ? list.map(function (shot) {
    return el('button', { type: 'button', class: 'pl-row' + (shot === row ? ' on' : ''), 'data-shot': shot.id, onclick: function () { pick(shot, true); } }, [
      el('span', { class: 'pip' + (shot.made ? ' made' : '') }),
      el('span', { class: 'what' }, (shot.made ? 'MADE' : 'MISS') + ' · ' + (kindOf(shot) + ' ' + spotWords(shot)).trim()),
      el('span', { class: 'who' }, [whoWords(shot), periodWords(shot.period), clock(shotAt(shot)), shot.game].filter(Boolean).join(' · '))]);
  }) : [el('div', { class: 'pl-none' }, cur.note || (cur.rows.length ? 'No shot passes these filters.'
    : scope.mode === 'season' ? 'No tagged shots in this season\'s counted games yet.' : 'No shots marked yet. They come from your marks on Game Footage.'))]);
  // Keep the list where it was, and the chosen shot in sight.
  holder.scrollTop = scrolled;
  const on = holder.querySelector('.pl-row.on');
  if (on) {
    const top = on.offsetTop - holder.offsetTop;
    if (top < holder.scrollTop || top + on.offsetHeight > holder.scrollTop + holder.clientHeight) holder.scrollTop = top - (holder.clientHeight - on.offsetHeight) / 2;
  }
  byId('pl-prev').disabled = !list.length || at === 0;
  byId('pl-next').disabled = !list.length || at === list.length - 1;
  byId('pl-count').textContent = at >= 0 ? (at + 1) + ' of ' + list.length : (list.length ? plural(list.length, 'shot') : '');
}
// Previous / Next in the playlist (with no shot chosen yet, both start at the first one).
function step(by) {
  const list = playlist();
  if (!list.length) return;
  const at = list.indexOf(st.picked);
  pick(list[at < 0 ? 0 : Math.min(list.length - 1, Math.max(0, at + by))], true);
}
byId('pl-prev').addEventListener('click', function () { step(-1); });
byId('pl-next').addEventListener('click', function () { step(1); });

// Box score: the caption under the court for the shot that was clicked, and its clip.
function drawCaption() {
  const row = st.picked, words = byId('cap-words');
  words.classList.toggle('idle', !row);
  words.textContent = row
    ? [periodWords(row.period), 'video ' + clock(shotAt(row)), whoWords(row) + (row.made ? ' made ' : ' missed ') + kindOf(row) + (spotWords(row) ? ' (' + spotWords(row) + ')' : '')].filter(Boolean).join(' · ')
    : (placedOf(filtered()).length ? 'Click a shot to watch it: 4 seconds before, 2 after.' : '');
  byId('st-caption').hidden = st.tab === 'shots' || !words.textContent;
  byId('cap-watch').hidden = !row;
  byId('cap-camera').hidden = !row;
  if (row) byId('cap-camera').href = footageLink(row);
}
byId('cap-watch').addEventListener('click', function () { if (st.picked) playClip(st.picked); });

/* ---- Box score: the points of each quarter ---- */

// Two rows, us then them: Q1 to Q4 (and OT when a shot was tagged or a score typed there), then the final. A quarter
// typed in on this card wins over the tagged shots; the final is the score typed in when there is one, else the
// tagged points; a side nobody knows is a dash. "Edit scores" turns every number into a box (st.editingScores).
function finalOf(side) {
  const score = st.data.score || {};
  const typed = side === 'us' ? score.typed_us : score.typed_them;
  if (typed !== null && typed !== undefined) return typed;
  return st.data.shots.length ? (side === 'us' ? score.us : score.them) : null;
}
function quarterWords(period) { return /^\d$/.test(period) ? 'Q' + period : period; }
function typedQuarter(side, period) {
  const typed = st.data.typed_quarters || {};
  const value = (typed[side] || {})[period];
  return value === null || value === undefined ? null : value;
}
function periodsShown() {
  const q = st.data.quarters || { periods: ['1', '2', '3', '4'] };
  const periods = q.periods.slice();
  const typed = st.data.typed_quarters || {};
  ['OT', 'OT2', 'OT3'].forEach(function (period) {
    if (periods.indexOf(period) < 0 && (typed.us && typed.us[period] !== undefined || typed.them && typed.them[period] !== undefined)) periods.push(period);
  });
  if (st.editingScores && periods.indexOf('OT') < 0) periods.push('OT');      // room to type an overtime
  return periods;
}
function drawQuarters() {
  const q = st.data.quarters || { periods: ['1', '2', '3', '4'], us: {}, them: {} };
  const info = st.data.info || {}, tagged = st.data.shots.length > 0;
  const periods = periodsShown();
  const editing = !!st.editingScores && !STATIC;
  const holder = byId('gs-quarters');
  holder.style.setProperty('--q', periods.length);
  function box(side, period, value) {
    return el('input', { class: 'gs-q-input', type: 'number', min: 0, max: 300, inputmode: 'numeric', 'data-side': side, 'data-period': period,
                         value: value === null || value === undefined ? '' : value,
                         'aria-label': (side === 'us' ? 'Our ' : 'Their ') + (period === 'final' ? 'final score' : quarterWords(period) + ' points') });
  }
  function row(side, name, who) {
    const final = finalOf(side);
    const score = st.data.score || {};
    return el('div', { class: 'gs-q-row', 'data-side': side }, [
      el('span', { class: 'gs-q-team' }, [el('span', { class: 'gs-q-name' }, name), el('span', { class: 'gs-q-who' }, who)])]
      .concat(periods.map(function (period) {
        const typed = typedQuarter(side, period);
        const fromShots = tagged && q[side] && q[side][period] !== undefined ? q[side][period] : null;
        if (editing) return el('span', { class: 'gs-q-pts' }, box(side, period, typed));
        const value = typed !== null ? typed : fromShots;
        return el('span', { class: 'gs-q-pts' + (value === null ? ' gs-q-none' : ''), title: typed !== null ? 'Typed in' : value !== null ? 'From the tagged shots' : null },
                  value === null ? NONE : String(value));
      }))
      .concat([editing ? el('span', { class: 'gs-q-final' }, box(side, 'final', side === 'us' ? score.typed_us : score.typed_them))
        : el('span', { class: 'gs-q-final' + (side === 'us' ? ' us' : '') + (final === null ? ' gs-q-none' : '') }, final === null ? NONE : String(final))]));
  }
  const score = st.data.score || {};
  const typed = (score.typed_us !== null && score.typed_us !== undefined) || (score.typed_them !== null && score.typed_them !== undefined);
  let note = '';
  if (editing) note = 'Type the points of each quarter and the final. Leave a box empty to use the tagged shots (or a dash).';
  else if (typed && tagged && (score.us !== score.typed_us || score.them !== score.typed_them)) {
    note = 'The quarters add up the tagged shots (' + score.us + TO + score.them + ') unless typed in; the final is the score typed in.';
  } else if (!typed && tagged) note = 'From the tagged shots: no final score has been typed in yet.';
  const edit = STATIC || (st.data.film && st.data.no_video) ? el('span', {}, '') : editing
    ? el('span', { class: 'gs-q-actions' }, [
        el('button', { class: 'gs-btn red', type: 'button', id: 'q-save', onclick: function () { saveScores(this); } }, 'Save'),
        el('button', { class: 'gs-btn', type: 'button', id: 'q-cancel', onclick: function () { st.editingScores = false; drawQuarters(); } }, 'Cancel')])
    : el('button', { class: 'gs-btn gs-q-edit', type: 'button', id: 'q-edit', title: 'Type the points of each quarter and the final score',
                     onclick: function () { st.editingScores = true; drawQuarters(); const first = holder.querySelector('input'); if (first) first.focus(); } }, 'Edit scores');
  holder.replaceChildren.apply(holder, [
    el('div', { class: 'gs-q-row head' }, [el('span', { class: 'gs-q-headline' }, ['Box score', edit])].concat(periods.map(function (p) { return el('span', {}, quarterWords(p)); }), [el('span', {}, 'Final')])),
    row('us', st.ourShort || st.ourName || 'Our team', st.ourSchool || 'Us'),
    row('them', st.data.film ? 'Opponent' : info.opponent || 'Opponent', 'Opponent')].concat(note ? [el('div', { class: 'gs-q-note' }, note)] : []));
  if (editing) {
    holder.querySelectorAll('input').forEach(function (input) {
      input.addEventListener('keydown', function (event) {
        if (event.key === 'Enter') saveScores(holder.querySelector('#q-save'));
        if (event.key === 'Escape') { st.editingScores = false; drawQuarters(); }
      });
    });
  }
}

// Save the typed quarters and final: on the game (PUT /api/games/<stem>/info, which the schedule follows), or, for a
// game with no video yet, on its line of the schedule (PUT /api/seasons/<id>/schedule/<fixture>).
async function saveScores(button) {
  const quarters = { us: {}, them: {} };
  const finals = {};
  byId('gs-quarters').querySelectorAll('input').forEach(function (input) {
    const value = input.value.trim();
    if (input.dataset.period === 'final') finals[input.dataset.side] = value === '' ? null : Number(value);
    else if (value !== '') quarters[input.dataset.side][input.dataset.period] = Number(value);
  });
  if ((finals.us === null) !== (finals.them === null)) { toast('Type both final scores, or leave both empty.', 'bad'); return; }
  const body = { quarters: quarters, score_us: finals.us, score_them: finals.them };
  const d = st.data;
  const path = d.no_video ? '/api/seasons/' + enc(d.fixture.season_id) + '/schedule/' + enc(d.fixture.id) : '/api/games/' + enc(d.stem) + '/info';
  if (button) button.disabled = true;
  const reply = await tryToast(function () { return putJSON(path, body); });
  if (button) button.disabled = false;
  if (!reply) return;
  st.editingScores = false;
  toast('Scores saved.', 'good');
  await load(d.stem);
}

/* ---- Box score: the two teams' players ---- */

// One card per team, as the design draws it: the name and the points, then #, Player, PTS, FG, 3P, FT for each
// player on the roster (saved on Home for us, on the card below for them) and each player who did something, and the
// Team line. A player with no name reads "Unknown". A click on a line opens
// the Shot chart on that player's shots.
function boxCard(side) {
  const box = st.data.box[side];
  const film = !!st.data.film;       // a training video: two teams and jersey numbers only, no roster names
  const name = side === 'us' ? (st.ourShort || st.ourName || 'Our team') : (film ? 'Opponent' : st.data.info.opponent || 'Opponent');
  const line = function (cells, cls, extra) { return el('div', Object.assign({ class: 'gs-line' + (cls ? ' ' + cls : '') }, extra || {}), cells); };
  const players = box.players;                                  // the roster's players, then anyone else with a tagged shot
  const shot = players.some(function (p) { return p.fga || p.fta; });
  const parts = [
    el('div', { class: 'gs-box-head' }, [el('span', { class: 'gs-box-name' }, name), el('span', { class: 'gs-box-pts' }, shot ? String(box.totals.pts) : NONE)]),
    line(['#', 'Player', 'PTS', 'FG', '3P', 'FT'].map(function (h) { return el('span', {}, h); }), 'head')];
  players.forEach(function (p) {
    const known = p.number && p.number !== '?';
    const flagged = known && jerseyOutOfRange(p.number);
    parts.push(line([el('span', { class: 'no' + (flagged ? ' jersey-flag' : ''), title: flagged ? JERSEY_FLAG_WORDS : null }, known ? p.number : '?'),
      el('span', { class: 'nm' + (p.name ? '' : ' unknown') }, p.name || (film && known ? '' : known ? 'Unknown' : 'Number not read')),
      el('span', { class: 'pts' }, String(p.pts)), el('span', {}, p.fgm + TO + p.fga), el('span', {}, p.tpm + TO + p.tpa), el('span', {}, p.ftm + TO + p.fta)],
      'player', { title: 'Show this player\'s shots on the Shot chart', onclick: function () { st.team = side; showPlayerShots(p.number); } }));
  });
  if (!players.length) {
    parts.push(el('div', { class: 'gs-box-empty' }, film ? 'No jersey numbers yet: they show here once the model has read them, or once you mark shots.'
      : side === 'us' ? 'No players yet: add the roster on Home (Edit roster).'
      : 'No shots marked for this team yet. Type their numbers in the roster card below.'));
  }
  const t = box.totals;
  parts.push(line([el('span', {}), el('span', {}, 'Team'), el('span', {}, shot ? String(t.pts) : NONE),
    el('span', {}, shot ? t.fgm + TO + t.fga : NONE), el('span', {}, shot ? t.tpm + TO + t.tpa : NONE),
    el('span', {}, shot ? t.ftm + TO + t.fta : NONE)], 'team'));
  if (st.data.from === 'footage') {
    // Marked on Game Footage: every player's rebounds, assists, steals and turnovers, then the team's.
    const marked = players.filter(function (p) { return p.reb || p.ast || p.stl || p.to; });
    parts.push(el('div', { class: 'gs-box-note' }, [el('b', {}, 'REB ' + (t.reb || 0) + ' · AST ' + (t.ast || 0) + ' · STL ' + (t.stl || 0) + ' · TO ' + (t.to || 0)), '. ',
      marked.map(function (p) { return '#' + p.number + ' ' + [p.reb ? p.reb + ' REB' : '', p.ast ? p.ast + ' AST' : '', p.stl ? p.stl + ' STL' : '', p.to ? p.to + ' TO' : ''].filter(Boolean).join(' '); }).join(' · '),
      marked.length ? '. ' : '', 'From Game Footage.']));
  } else if (side === 'us' && st.data.tracking && st.data.tracking.events > 0 && st.data.tracking.words) {
    parts.push(el('div', { class: 'gs-box-note' }, 'AST ' + t.ast + ' · TO ' + t.to + ' · STL ' + t.stl + '. ' + st.data.tracking.words));
  }
  return parts;
}
function drawBoxes() {
  byId('gs-us').replaceChildren.apply(byId('gs-us'), boxCard('us'));
  byId('gs-them').replaceChildren.apply(byId('gs-them'), boxCard('them'));
}

/* ---- Box score: the opponent's roster & colours ---- */

// The design's eight jersey swatches. The names are what is saved (library.JERSEY_COLOURS).
const JERSEYS = [['white', 'White', '#f4f4f5'], ['black', 'Black', '#141414'], ['red', 'Red', '#c8202a'], ['navy', 'Navy', '#1e2b4a'],
                 ['gray', 'Gray', '#8b8b92'], ['royal', 'Royal', '#2f55c8'], ['green', 'Green', '#1f7a43'], ['gold', 'Gold', '#d4a62a']];
const MIN_SLOTS = 14;
const opp = { stem: '', team: null, jersey: '', ourJersey: '', slots: [] };

// What the card needs, read afresh for each game: the team (its saved roster and colours) and the game it was
// carried over from.
async function loadOpponent(stem) {
  let reply;
  try { reply = await api('/api/stats/' + enc(stem) + '/opponent'); } catch (problem) { reply = { team: null, problem: problem.message }; }
  if (!st.data || st.data.stem !== stem) return;
  opp.stem = stem;
  opp.team = reply.team;
  opp.jersey = reply.team ? reply.team.jersey : '';
  opp.ourJersey = reply.team ? reply.team.our_jersey : '';
  const roster = reply.team ? reply.team.roster : {};
  opp.slots = Object.keys(roster).sort(function (a, b) { return Number(a) - Number(b); }).map(function (number) { return { number: number, name: roster[number] }; });
  while (opp.slots.length < MIN_SLOTS) opp.slots.push({ number: '', name: '' });
  drawOpponent(reply);
}

function oppShort(name) { return (name || '').split(/\s+/)[0] || 'Opponent'; }
function drawOpponent(reply) {
  const team = opp.team;
  byId('opp-title').textContent = (team ? oppShort(team.name) : 'Opponent') + ' roster & colors';
  byId('opp-why').textContent = 'Jersey numbers give the model a reference when it reads numbers.' + (team ? ' Saved to every game vs ' + team.name + '.' : '');
  for (const id of ['opp-colours', 'opp-roster', 'opp-foot']) byId(id).hidden = !team;
  byId('opp-none').hidden = !!team;
  byId('opp-run').hidden = !!(st.data && st.data.no_video);      // nothing to send to Colab before the video is in
  if (!team) {
    byId('opp-carried').hidden = true;
    byId('opp-none').replaceChildren(reply.problem ? reply.problem
      : 'This game has no opponent yet. Name the opponent on the ', el('a', { href: withParams('game.html', { game: st.data.stem }) }, 'Pipeline tab'),
      reply.problem ? '' : ', then their roster and colors are kept here for every game against them.');
    return;
  }
  const filled = opp.slots.filter(function (slot) { return slot.number; });
  const named = filled.filter(function (slot) { return slot.name; });
  const carried = byId('opp-carried');
  if (reply.last_game && filled.length) {
    carried.textContent = 'Carried over from your last game vs ' + team.name + ' (' + fmtDate(reply.last_game.date) + '): ' +
      plural(filled.length, 'number') + ', ' + plural(named.length, 'name') + '. Edit them or fill the open slots.';
    carried.hidden = false;
  } else if (!filled.length) {
    carried.textContent = reply.last_game ? 'Nothing saved from your last game vs ' + team.name + ' (' + fmtDate(reply.last_game.date) + '). Type the numbers you know.'
      : 'First game vs ' + team.name + ' on record. Type the numbers you know; the next game against them starts with them.';
    carried.hidden = false;
  } else carried.hidden = true;
  drawSwatches('jersey-them', 'jersey');
  drawSwatches('jersey-us', 'ourJersey');
  drawSlots();
}

function drawSwatches(id, key) {
  const holder = byId(id);
  holder.replaceChildren.apply(holder, JERSEYS.map(function (colour) {
    const on = opp[key] === colour[0];
    return el('button', { type: 'button', class: 'gs-swatch' + (on ? ' on' : ''), role: 'radio', 'aria-checked': on ? 'true' : 'false', 'data-colour': colour[0],
                          title: on ? colour[1] + ' (click again to clear)' : colour[1],
                          onclick: function () { opp[key] = on ? '' : colour[0]; drawSwatches(id, key); } },
      [el('span', { class: 'dot', style: 'background:' + colour[2] }), el('span', { class: 'word' }, colour[1])]);
  }));
}

function drawSlots() {
  const holder = byId('opp-slots');
  holder.replaceChildren.apply(holder, opp.slots.map(function (slot) {
    const number = el('input', { class: 'num', placeholder: '#', inputmode: 'numeric', maxlength: '3', value: slot.number, 'aria-label': 'Jersey number' });
    const name = el('input', { class: 'name', placeholder: 'Name (optional)', maxlength: '40', value: slot.name, 'aria-label': 'Name' });
    const flag = function () { const out = jerseyOutOfRange(slot.number); number.classList.toggle('jersey-flag', out); number.title = out ? JERSEY_FLAG_WORDS : ''; };
    number.addEventListener('input', function () { slot.number = number.value.replace(/\D/g, ''); if (number.value !== slot.number) number.value = slot.number; flag(); countSlots(); });
    flag();
    name.addEventListener('input', function () { slot.name = name.value; });
    return el('div', { class: 'gs-slot' }, [number, name]);
  }));
  countSlots();
}
function countSlots() {
  const filled = opp.slots.filter(function (slot) { return slot.number; }).length;
  byId('opp-count').textContent = filled + ' of ' + opp.slots.length + ' slots filled';
  byId('opp-remind').hidden = filled > 0 || !opp.team;        // the reminder before Colab: their jersey numbers
}

// {number: name} from the slots. A number twice is a problem the coach has to fix (the server says the same).
function rosterOfSlots() {
  const roster = {};
  for (const slot of opp.slots) {
    if (!slot.number) continue;
    const number = String(Number(slot.number));
    if (number in roster) throw new Error('Number ' + number + ' is listed twice.');
    roster[number] = slot.name.trim();
  }
  return roster;
}

async function saveOpponent() {
  if (!opp.team) return false;
  let roster;
  try { roster = rosterOfSlots(); } catch (problem) { toast(problem.message, 'bad'); return false; }
  try {
    await putJSON('/api/teams/' + enc(opp.team.id), { roster: roster, jersey: opp.jersey, our_jersey: opp.ourJersey });
  } catch (problem) { toast(problem.message, 'bad'); return false; }
  toast(opp.team.name + ': roster and colors saved.', 'good');
  return true;
}

byId('opp-add').addEventListener('click', function () {
  opp.slots.push({ number: '', name: '' });
  drawSlots();
  const inputs = byId('opp-slots').querySelectorAll('input.num');
  inputs[inputs.length - 1].focus();
});
byId('opp-save').addEventListener('click', async function () {
  this.disabled = true;
  if (await saveOpponent()) { const stem = opp.stem; await load(stem); }
  this.disabled = false;
});
// Saves, then sends the game to Colab (the shared question first: app.js sendGameToColab), so the jersey numbers are
// read against the roster.
byId('opp-run').addEventListener('click', async function () {
  const button = this;
  button.disabled = true;
  try {
    if (!(await saveOpponent())) return;
    let marked = false;
    try { marked = !!(await api('/api/game/' + enc(opp.stem) + '/court')).ready; } catch (problem) { marked = false; }
    await sendGameToColab({ stem: opp.stem, title: st.data ? st.data.title : opp.stem, court_marked: marked });
  } finally { button.disabled = false; }
});

function drawPbp() {
  const list = st.data.play_by_play;
  const them = st.data.info.opponent || 'Opponent';
  const rows = list.map(function (row) {
    const shot = isShot(row) ? cur.rows.find(function (other) { return other.id === row.id; }) : null;
    const words = isShot(row) ? whoWords(row) + (row.made ? ' made ' : ' missed ') + kindOf(row) : eventWords(row);
    return el('button', { type: 'button', class: 'pbp-row' + (shot && shot === st.picked ? ' on' : ''), title: (row.us ? 'Us' : them) + ': ' + rowWords(row) + '. Click to watch',
                          onclick: function () { if (shot && filtered().indexOf(shot) >= 0) pick(shot, false); playClip(row); } }, [
      el('span', { class: 'when' }, (row.period ? periodWords(row.period) + ' ' : '') + clock(shotAt(row))),
      el('span', {}, [el('span', { class: 'muted' }, (row.us ? 'Us' : 'Them') + ' · '), words]),
      el('span', { class: 'sc', title: 'The score from the tagged shots' }, row.score_us + TO + row.score_them)]);
  });
  byId('pbp-title').textContent = 'Play by play · ' + list.length;
  byId('tab-pbp').replaceChildren(rows.length ? el('div', { class: 'pbp-list' }, rows)
    : el('div', { class: 'small muted pbp-none' }, st.data.no_video ? 'No video yet: the plays come once the game is in and marked.' : 'No shots tagged yet.'));
}

/* ---- the switches ---- */

// Box score · Shot chart: the same game (or season), the other view.
byId('view-tabs').addEventListener('click', function (event) {
  const b = event.target.closest('button');
  if (!b) return;
  // Heat map is the Shot chart view with the court shaded by zone: the same page, the other drawing.
  const wanted = b.dataset.view, tab = wanted === 'heat' ? 'shots' : wanted;
  const view = wanted === 'heat' ? 'heat' : (st.view === 'heat' ? 'shots' : st.view);
  if (tab === st.tab && view === st.view) return;
  st.tab = tab; st.view = view; st.zone = '';
  pauseClips();
  if (scope.mode === 'game' && st.data && st.data.stem === byId('game-pick').value) { address(); layout(); aimVideo(); drawAll(); return; }
  show().catch(function (problem) { empty(problem.message); });
});

function wireSeg(id, key) {
  byId(id).addEventListener('click', function (event) {
    const b = event.target.closest('button');
    if (!b) return;
    st[key] = b.dataset.v;
    if (key === 'team') st.player = '';
    if (key === 'team' || key === 'game' || key === 'view') st.zone = '';
    if (key === 'view') { address(); layout(); }       // Heat map has its own button at the top and its own address
    drawAll();
  });
}
for (const id in SEGS) wireSeg(id, SEGS[id]);

start().catch(function (problem) { empty(problem.message); });
